"""Reading Gmail for Station: over IMAP with an app password, or over the Gmail API with a read-only sign-in.

Both mailboxes offer the same surface: search(gmail query) -> [MailRef], fetch(ref) -> email.message.Message,
and use as a context manager. Standard library only, and it does not import station.
"""
import base64, email, email.message, hashlib, imaplib, json, os, re, secrets, tempfile, time
import urllib.error, urllib.parse, urllib.request, webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import NamedTuple

SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"  # tests point this at a fake server
SIGN_IN_AGAIN = "sign in again: python station.py gmail-login"
REDIRECT_READ_SECONDS = 10  # a browser that connects to the loopback server but sends nothing must not stall sign-in


class MailRef(NamedTuple):
    """A message found by search: enough to skip it if seen, and to fetch it if not."""
    key: str         # backend handle passed back to fetch(): IMAP sequence number or Gmail message id
    message_id: str  # Message-ID header, or "<address>:<key>" when the header is missing
    thread: str      # Gmail thread id in decimal (IMAP X-GM-THRID form; the API's hex id converted)


class SignInNeeded(Exception):
    """The saved token can't be refreshed; str() is SIGN_IN_AGAIN."""

    def __init__(self):
        super().__init__(SIGN_IN_AGAIN)


def _imap_quoted(query):
    return '"' + query.replace("\\", "\\\\").replace('"', '\\"') + '"'


class ImapMailbox:
    """Gmail over IMAP with an app password, INBOX opened read-only."""

    def __init__(self, address, password):
        self.address = address
        self._imap = imaplib.IMAP4_SSL("imap.gmail.com")
        self._imap.login(address, password)
        self._imap.select("INBOX", readonly=True)  # with BODY.PEEK in fetch, mail is never marked read

    def search(self, query):
        _, data = self._imap.search(None, "X-GM-RAW", _imap_quoted(query))
        return [self._ref(num) for num in data[0].split()]

    def _ref(self, num):
        _, head = self._imap.fetch(num, "(X-GM-THRID BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)])")
        key = num.decode()
        message_id = (email.message_from_bytes(head[0][1]).get("Message-ID") or f"{self.address}:{key}").strip()
        thread = re.search(rb"X-GM-THRID (\d+)", head[0][0])
        return MailRef(key, message_id, thread[1].decode() if thread else message_id)

    def fetch(self, ref):
        _, raw = self._imap.fetch(ref.key, "(BODY.PEEK[])")
        return email.message_from_bytes(raw[0][1])

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._imap.logout()


class GmailMailbox:
    """Gmail over the REST API with a saved read-only OAuth token, refreshed when needed."""

    def __init__(self, token_path, client_path):
        self._path = token_path
        self._client = _client(client_path)
        with open(token_path, encoding="utf-8") as f:
            self._token = json.load(f)
        self.address = self._token["address"]

    def search(self, query):
        ids, page = [], {}
        while True:
            got = self._get("messages", {"q": query, **page})
            ids += [m["id"] for m in got.get("messages", [])]
            if not got.get("nextPageToken"):
                return [self._ref(i) for i in ids]
            page = {"pageToken": got["nextPageToken"]}

    def _ref(self, gmail_id):
        got = self._get(f"messages/{gmail_id}", {"format": "metadata", "metadataHeaders": "Message-ID"})
        headers = {h["name"].lower(): h["value"] for h in got.get("payload", {}).get("headers", [])}
        message_id = (headers.get("message-id") or f"{self.address}:{gmail_id}").strip()
        return MailRef(gmail_id, message_id, str(int(got["threadId"], 16)))  # IMAP's X-GM-THRID is the same number

    def fetch(self, ref):
        raw = self._get(f"messages/{ref.key}", {"format": "raw"})["raw"]
        return email.message_from_bytes(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def _get(self, path, params):
        if time.time() > self._token["expires_at"] - 60:
            self._refresh()
        status, body = _api_get(self._token["access_token"], path, params)
        if status == 401:  # revoked before it expired: one refresh decides between carrying on and signing in again
            self._refresh()
            status, body = _api_get(self._token["access_token"], path, params)
        if status != 200:
            raise _api_error(status, body)
        return body

    def _refresh(self):
        try:
            got = _post_token(self._client, {"grant_type": "refresh_token", "refresh_token": self._token["refresh_token"]})
        except urllib.error.HTTPError as e:
            if e.code in (400, 401):  # invalid_grant and friends: revoked, expired or the client was replaced
                raise SignInNeeded() from None
            raise
        self._token = _token_record(self.address, got, self._token["refresh_token"])
        _save_token(self._path, self._token)


def token_files(token_dir):
    """{address: path} for each saved sign-in; the accounts read with GMAIL_AUTH=oauth."""
    try:
        names = sorted(os.listdir(token_dir))
    except FileNotFoundError:
        return {}
    return {n[:-len(".json")]: os.path.join(token_dir, n) for n in names if n.endswith(".json")}


def login(client_path, token_dir):
    """The one-time browser sign-in: consent, code on a loopback address, token saved. Returns the address."""
    client = _client(client_path)
    verifier, challenge = _pkce()
    state = secrets.token_urlsafe(16)
    redirect_uri, code = _wait_for_code(state, lambda uri: _open(_consent_url(client, uri, state, challenge)))
    try:
        got = _post_token(client, {"grant_type": "authorization_code", "code": code, "code_verifier": verifier,
                                   "redirect_uri": redirect_uri})
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Google refused the sign-in code ({_token_error(e)}): check {client_path} is the Desktop "
                           "app client, then run python station.py gmail-login again") from None
    if not got.get("refresh_token"):
        raise RuntimeError("Google sent no refresh token: remove Station at https://myaccount.google.com/permissions, "
                           "then run python station.py gmail-login again")
    status, profile = _api_get(got["access_token"], "profile", {})
    if status != 200:
        raise _api_error(status, profile)
    address = profile["emailAddress"]
    _save_token(os.path.join(token_dir, f"{address}.json"), _token_record(address, got, got["refresh_token"]))
    return address


def _consent_url(client, redirect_uri, state, challenge):
    return client["auth_uri"] + "?" + urllib.parse.urlencode({
        "client_id": client["client_id"], "redirect_uri": redirect_uri, "response_type": "code", "scope": SCOPE,
        "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
        "access_type": "offline", "prompt": "consent"})  # without both, signing in again returns no refresh token


def _open(url):
    print(f"Opening Google's sign-in page. If no browser opens, open this link:\n{url}", flush=True)
    webbrowser.open(url)  # often does nothing on Termux; the printed link still reaches the loopback server


def _client(path):
    """The installed block of the Desktop app client JSON downloaded from Google Cloud."""
    no_client = RuntimeError(f"No OAuth client at {path}: download the Desktop app client JSON "
                             "(README, Gmail without an app password) or set GOOGLE_CLIENT_FILE")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        raise no_client from None
    if not isinstance(data, dict) or not data:
        raise no_client
    if "installed" not in data:  # e.g. a Web application client, which can't use a loopback redirect
        raise RuntimeError(f"{path} is not a Desktop app client: create one of type Desktop app")
    block = data["installed"]
    if not isinstance(block, dict) or not {"client_id", "auth_uri", "token_uri"} <= block.keys():
        raise no_client
    return block


def _pkce():
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def _wait_for_code(state, open_consent, timeout=300):
    """Listens on 127.0.0.1 at a free port, calls open_consent(redirect_uri), and returns (redirect_uri, code)
    from the first redirect back from Google."""
    reply = {}

    class Redirect(BaseHTTPRequestHandler):
        timeout = REDIRECT_READ_SECONDS

        def do_GET(self):
            # a request with no query, such as the browser's favicon, leaves reply empty and the wait goes on
            reply.update(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
            signed_in = reply.get("state") == state and "code" in reply
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"Station: signed in. You can close this tab." if signed_in else
                             b"Station: the sign-in did not work. The terminal says why and what to do.")

        def log_message(self, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), Redirect) as server:
        redirect_uri = f"http://127.0.0.1:{server.server_port}/"
        open_consent(redirect_uri)
        deadline = time.time() + timeout
        while not reply and time.time() < deadline:
            server.timeout = max(0.1, deadline - time.time())
            server.handle_request()
    if not reply:
        raise RuntimeError(f"No sign-in came back within {timeout // 60} minutes: run python station.py gmail-login again")
    if reply.get("state") != state:
        raise RuntimeError("The sign-in reply did not match this login: run python station.py gmail-login again")
    if "error" in reply:
        raise RuntimeError(f"Google refused the sign-in ({reply['error']}): check the account is a test user of the "
                           "Google Cloud app, then run python station.py gmail-login again")
    if "code" not in reply:
        raise RuntimeError("Google's reply had no sign-in code: run python station.py gmail-login again")
    return redirect_uri, reply["code"]


def _post_token(client, fields):
    """A form POST to the client's token endpoint; raises urllib.error.HTTPError when Google refuses."""
    form = {"client_id": client["client_id"], **({"client_secret": client["client_secret"]} if "client_secret" in client else {}),
            **fields}
    req = urllib.request.Request(client["token_uri"], urllib.parse.urlencode(form).encode(),
                                 {"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def _token_error(e):
    """Google's error and error_description from a refused token request, or the HTTP status if it sent none."""
    try:
        body = json.loads(e.read() or b"{}")
    except ValueError:
        body = {}
    return ": ".join(filter(None, [body.get("error"), body.get("error_description")])) or f"HTTP {e.code}"


def _api_get(access_token, path, params):
    """(status, JSON body) of a GET on the Gmail API; errors are returned, not raised."""
    url = f"{GMAIL_API}/{path}" + (f"?{urllib.parse.urlencode(params)}" if params else "")
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {access_token}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}


def _api_error(status, body):
    """Google's own message, e.g. "Gmail API has not been used in project ...", so the fix is visible."""
    return RuntimeError(f"Gmail API {status}: {(body.get('error') or {}).get('message', 'no details')}")


def _token_record(address, got, refresh_token):
    """The saved sign-in; the client id and secret stay in the client file."""
    return {"address": address, "refresh_token": got.get("refresh_token") or refresh_token,
            "access_token": got["access_token"], "expires_at": int(time.time()) + int(got.get("expires_in", 3600))}


def _save_token(path, token):
    """Atomic write, readable only by you where the OS honours file modes."""
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    os.chmod(folder, 0o700)  # also when the folder was made earlier, or copied from another machine
    fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")  # mkstemp creates the file with mode 0o600
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(token, f)
    os.replace(tmp, path)
