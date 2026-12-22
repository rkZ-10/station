# Read-only Gmail sign-in (OAuth) beside IMAP app passwords

## Goal

Station can read job alerts and application replies through the Gmail API with a read-only OAuth token
(`GMAIL_AUTH=oauth`). IMAP with app passwords stays the default and keeps working unchanged, so the change can
be offered upstream.

## Out of scope

- Sending mail, labels, marking as read, or any scope beyond `gmail.readonly`.
- Naukri/Instahyre parsers and the `daily` command.
- Publishing, verifying or configuring the Google Cloud app. Creating the OAuth client, enabling the API and
  signing in are done only by the owner (see Verification).
- Migrating `GMAIL_ACCOUNTS` users automatically, or running both backends at once.
- Third-party packages (no google-auth, no requests).

## Acceptance criteria

Every automated check runs in `python test_station.py`, which is offline: fake servers and temporary folders only.

1. **Login flow.** `python station.py gmail-login` builds a consent URL with `response_type=code`,
   `code_challenge_method=S256`, a random `state`, `access_type=offline` and `prompt=consent`, and a
   `redirect_uri` of `http://127.0.0.1:<port>/` on a free port. It opens that URL with `webbrowser.open` and
   also prints it. It accepts exactly one redirect with a matching `state`, exchanges the code together with
   the PKCE verifier, reads the address from `users/me/profile`, saves the token, and prints
   `signed in as <address>`.
   *Test:* `webbrowser.open` is patched to make the redirect request itself. The fake token endpoint asserts
   that `base64url(sha256(code_verifier)) == code_challenge`. The test then asserts the printed line and that
   the token file exists. A second case sends a wrong `state` and asserts that the login fails and no token
   is saved.
2. **Read-only scope.** The consent URL's `scope` is exactly `https://www.googleapis.com/auth/gmail.readonly`.
   Every request Station makes to the Gmail API is a GET on `messages`, `messages/<id>` or `profile`.
   *Test:* assert the parsed `scope` parameter. The fake Gmail API records method and path, and the test
   asserts the set. *Command:* `rg -n "googleapis.com/auth/" *.py` shows only the `gmail.readonly` constant.
3. **One mailbox interface, two backends.** `collect_alerts` and `collect_replies` contain no `imaplib` or
   Gmail-specific code. Both read mail through `ImapMailbox` or `GmailMailbox`, which offer the same
   `search` / `fetch` / context-manager surface. The already-seen `mails` and `replies` checks still skip
   seen mail without downloading its body. An error in one account still leaves the others readable.
   *Tests:*
   - Fake IMAP: alerts and replies are collected. The `X-GM-RAW` argument is byte-identical to today's
     strings: `"from:(...) newer_than:14d"` and `"\"Acme\" after:YYYY/MM/DD -from:jobalerts-noreply@linkedin.com"`.
   - Fake Gmail API: the same alerts and replies are collected, and a second run adds nothing and fetches no
     `format=raw` bodies.
   - Two accounts, one failing: the other account's jobs still arrive, and the status line names the failing
     account.
4. **Configuration.** `GMAIL_AUTH` takes `imap` (the default, also used when unset) or `oauth`. Any other
   value gives the error `GMAIL_AUTH must be imap or oauth, not '<x>'; fix it in .env`. `GOOGLE_CLIENT_FILE`
   defaults to `google_client.json` next to `station.py`. With `oauth`, the accounts are the token files in
   `gmail_tokens/`, and `GMAIL_ACCOUNTS` is ignored. With no token, `collect_alerts` returns
   `skipped: run python station.py gmail-login`. With `imap` and no accounts, it still returns
   `skipped: set GMAIL_ACCOUNTS`.
   *Test:* assert those return values and the error message. `.env.example` documents both keys.
5. **Refresh, and asking to sign in again.**
   - An expired access token is refreshed with `grant_type=refresh_token`, and the new token is saved.
   - A 401 from the API triggers one refresh and one retry.
   - When refresh fails with `invalid_grant` or any 400/401, the collector's status line reads
     `<address>: error: SignInNeeded: sign in again: python station.py gmail-login`. The Server page's
     *Job sources* rows (`/api/stats` → `sources`) include that text for the address, and `brief_facts(c)["problems"]`
     contains it.

   *Tests:* refresh is checked through the fake token endpoint and the file contents. Revocation is checked by
   making the fake endpoint answer `400 {"error":"invalid_grant"}`, then asserting the status line, the
   `/api/stats` JSON and `brief_facts`. No traceback text (`Traceback`) appears in any of them.
6. **Secrets stay out of git.** `.gitignore` gains `google_client*.json` and `gmail_tokens/`. Token files are
   written with mode `0o600` inside a `0o700` folder, where the OS honours modes. Writes are atomic.
   *Command:* `git check-ignore -v google_client.json gmail_tokens/a@example.com.json` matches both paths.
   *Test:* on POSIX only (skipped on Windows), `stat(token).st_mode & 0o777 == 0o600`.
7. **Standard library only.**
   *Command:* `rg -n "^\s*(import|from) " mail_source.py` lists only stdlib modules.
8. **Tests.** `python test_station.py` prints its usual "all checks passed" line and covers criteria 1–6.
9. **README.** The README has a "Gmail without an app password" section with the owner's Google Cloud steps,
   the run-it-on-the-phone note, and the Testing-mode paragraph below. It also has rows for `GMAIL_AUTH` and
   `GOOGLE_CLIENT_FILE` in A3, a `gmail-login` row in the Reference command table, `mail_source.py` in the file
   table, `gmail_tokens/` in the runtime-files line, and a Troubleshooting row for "sign in again".
   *Check:* the reviewer reads it. There is no automated check.

   The Testing-mode paragraph, to use as written:

   > Google expires sign-ins after 7 days while the app is in Testing mode. Publishing it for personal use
   > (unverified, clicking through Google's warning once) should avoid that, but check. Either way, when the
   > sign-in lapses Station says "sign in again: python station.py gmail-login".

   <!-- MARKER: the owner will try publishing during setup and report back; this sentence may be firmed up then. -->

## Design

### Modules touched

| File | Change |
|---|---|
| `mail_source.py` (new) | Both mailbox backends, the OAuth login, and token storage and refresh. It does not import `station`. The name avoids shadowing the standard library's `mailbox` module. |
| `station.py` | `mailboxes()` picks the backend. The collectors move onto it. Adds per-mailbox status, the `gmail-login` CLI, mail rows in `/api/stats`, and a sign-in problem in `brief_facts`. Drops the `imaplib` import. |
| `test_station.py` | Adds a fake IMAP class, a fake Gmail API server and a fake token endpoint. |
| `.env.example`, `.gitignore`, `README.md` | Configuration, ignore rules and documentation. |

### New units in `mail_source.py`, one job each

```python
SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"   # tests point this at a fake server
SIGN_IN_AGAIN = "sign in again: python station.py gmail-login"   # user-facing; the only copy

class MailRef(NamedTuple):
    """A message found by search: enough to skip it if seen, and to fetch it if not."""
    key: str         # backend handle passed back to fetch(): IMAP sequence number or Gmail message id
    message_id: str  # Message-ID header, or "<address>:<key>" when the header is missing
    thread: str      # Gmail thread id in decimal (IMAP X-GM-THRID form; the API's hex id converted)

class SignInNeeded(Exception):
    """The saved token can't be refreshed; str() is SIGN_IN_AGAIN."""

class ImapMailbox:
    """Gmail over IMAP with an app password, INBOX opened read-only (today's behaviour)."""
    def __init__(self, address: str, password: str) -> None   # connects, logs in, selects INBOX readonly
    address: str
    def search(self, query: str) -> list[MailRef]             # X-GM-RAW with the query quoted for IMAP
    def fetch(self, ref: MailRef) -> email.message.Message    # BODY.PEEK[]: never marks mail read
    def __enter__(self) -> "ImapMailbox"
    def __exit__(self, *exc) -> None                          # logout

class GmailMailbox:
    """Gmail over the REST API with a saved read-only OAuth token, refreshed when needed."""
    def __init__(self, token_path: str, client_path: str) -> None  # reads both files; no network
    address: str
    def search(self, query: str) -> list[MailRef]   # messages.list q= (all pages), then messages.get format=metadata
    def fetch(self, ref: MailRef) -> email.message.Message   # messages.get format=raw, base64url-decoded
    def __enter__(self) -> "GmailMailbox"
    def __exit__(self, *exc) -> None

def token_files(token_dir: str) -> dict[str, str]          # {address: path} for each saved token
def login(client_path: str, token_dir: str) -> str          # the one-time browser sign-in; returns the address
```

Private helpers in `mail_source.py`. Their names are fixed; their bodies are up to the developer.

- `_client(path) -> dict`: reads the `installed` block of the Desktop client JSON. If it's missing or wrong, the
  error names the file and the fix: "No OAuth client at <path>: download the Desktop app client JSON
  (README, Gmail without an app password) or set GOOGLE_CLIENT_FILE". If it isn't a Desktop client:
  "<path> is not a Desktop app client: create one of type Desktop app".
- `_pkce() -> tuple[str, str]`: returns `(verifier, challenge)`, using `secrets.token_urlsafe(64)` and an
  unpadded base64url SHA-256 (S256).
- `_wait_for_code(state: str, open_consent: Callable[[str], None], timeout: int = 300) -> tuple[str, str]`: binds
  `http.server` to `127.0.0.1:0`, calls `open_consent(redirect_uri)` once it listens (the consent URL needs the
  port, so the browser can only be opened after binding and before waiting), returns `(redirect_uri, code)`,
  rejects a wrong `state` or a reply with no `code`, and turns a consent-screen `error=` into a readable error.
  The browser tab says "signed in" only for a matching state with a code. Each connection gets
  `REDIRECT_READ_SECONDS` (10) to send its request, so a silent connection can't stall the sign-in.
- `_post_token(client: dict, fields: dict) -> dict`: a form POST to the client's `token_uri`.
- `_save_token(path: str, token: dict) -> None`: writes to a temp file and then calls `os.replace`, using
  `0o600` for the file and `0o700` for the folder.
- `GmailMailbox._get(path: str, params: dict) -> dict`: sends `Authorization: Bearer`. It refreshes when the
  token is within 60 s of `expires_at`, and on a 401 it refreshes once and retries. Any other HTTP error is
  raised as `RuntimeError` carrying Google's `error.message`, for example "Gmail API has not been used in
  project ..." so that the fix is visible.

The token file is `gmail_tokens/<address>.json` and holds `{"address", "refresh_token", "access_token",
"expires_at"}`. The client id and secret stay in the client file and are not copied into the token file.

### New and changed units in `station.py`

```python
GMAIL_TOKENS = os.path.join(HOME, "gmail_tokens")

def google_client_file() -> str                  # GOOGLE_CLIENT_FILE, relative paths resolved against HOME
def gmail_auth() -> str                          # "imap" | "oauth"; the one place that validates GMAIL_AUTH
def mailboxes() -> list[tuple[str, Callable[[], ImapMailbox | GmailMailbox]]]
    # (address, connect) per account; connect() is the only part that touches the network,
    # so it runs inside each account's try. Raises ValueError on a bad GMAIL_AUTH.
def no_mailbox_hint() -> str                     # "skipped: set GMAIL_ACCOUNTS" | "skipped: run python station.py gmail-login"
def read_each_mailbox(c, read: Callable[[ImapMailbox | GmailMailbox], str]) -> list[str]
    # Opens each account, calls read(box), and isolates errors per account. Records
    # meta("mail:<address>", {"at", "ok_at", "err"}) and returns the status parts
    # (read's non-empty return, or "<address>: error: <Type>: <message>").
def mail_status(c) -> list[dict]                 # rows for the Server page from meta "mail:%", in sources_status' shape,
    # only for addresses mailboxes() lists now (none on a bad GMAIL_AUTH), so a deleted token leaves no stale row
def collect_alerts(c) -> str                     # unchanged result format; body uses read_each_mailbox
def collect_replies(c, budget=900) -> str        # unchanged result format; body uses read_each_mailbox
```

- `gmail_accounts()` stays as it is and feeds the IMAP branch of `mailboxes()`.
- `main()` gains one `elif cmd == "gmail-login":` branch, which prints
  `signed in as {mail_source.login(google_client_file(), GMAIL_TOKENS)}`. A `RuntimeError` from the login ends the
  command with `sys.exit(message)`: each message names the fix, so no traceback. A refused code exchange becomes
  such a message too, carrying Google's `error` and `error_description`.
- The module docstring's usage line gains `gmail-login`.
- `/api/stats` changes from `"sources": sources_status(c)` to `"sources": sources_status(c) + mail_status(c)`.
  The rows use the same keys (`name`, `at`, `ok_at`, `err`), so the Server page's JavaScript doesn't change.
  The mailbox rows appear for every user, IMAP and OAuth alike.
- `brief_facts` adds `f"Gmail {row['name']}: {SIGN_IN_AGAIN}"` to `problems` for each `mail_status` row
  whose `err` contains `SIGN_IN_AGAIN`. Other mail errors don't reach the brief, so IMAP users' briefs don't
  change.

### Data flow

**gmail-login**

```
python station.py gmail-login
  -> mail_source.login(client file, gmail_tokens/)
     -> _pkce, state -> _wait_for_code (loopback server) <- browser redirect ?code&state
     -> _post_token(authorization_code + code_verifier) -> GET profile -> _save_token(gmail_tokens/<addr>.json)
  -> print "signed in as <addr>"
```

**collect (cron) or serve's "mail" NET step**

```
-> collect_alerts / collect_replies
   -> read_each_mailbox(c, read)
      -> for (address, connect) in mailboxes():  ImapMailbox(addr, pw) | GmailMailbox(token, client)
         -> read(box): box.search(gmail query) -> [MailRef]; skip refs whose message_id is in mails/replies;
                       box.fetch(ref) -> email.message.Message -> existing job_ids / classify_reply path
      -> meta mail:<address> {at, ok_at, err}
-> status line in meta last_collect / net:mail     (unchanged)
-> /api/stats sources += mail_status               (Server page)
-> brief_facts problems += sign-in lines           (morning brief)
```

The collectors now build plain Gmail queries, and quoting for IMAP happens inside `ImapMailbox.search`:
`'"' + query.replace("\\", "\\\\").replace('"', '\\"') + '"'`. For the replies query, the collector writes
`f'"{name}" after:{since} -from:jobalerts-noreply@linkedin.com'`. Once quoted, this produces exactly today's
IMAP argument; criterion 3 asserts that.

## Reuse

- `gmail_accounts()`: the IMAP account list, including the `GMAIL_USER`/`GMAIL_APP_PASSWORD` fallback.
- `ALERT_QUERY`, `job_ids`, `plain_body`, `decode`, `add_job`, `owner_ok`, `classify_reply`, `JUNK`/`JUNK_FROM`
  and `update_outcome` are unchanged. The collectors keep calling them exactly as they do now.
- `meta(c, key, value)` stores per-mailbox status. Follow the `source:<name>` pattern in `collect_sources`
  (`at`, `ok_at`, `err`).
- `sources_status`'s row shape, and the existing *Job sources* table on the Server page, show the mail rows.
- `brief_facts`' `problems` list carries the brief line. Don't add a hook or a new brief section.
- `env()` and `load_env()` read the two new keys.
- Test patterns from `test_station.py`:
  - fake HTTP servers: `BaseHTTPRequestHandler` plus `ThreadingHTTPServer(("127.0.0.1", 0), ...)` on a daemon
    thread
  - `um.patch.object` for seams
  - module attributes overridden in the way `station.DB` is
  - `tempfile.mkdtemp()` for the token folder and the client file

## Decisions and risks

**Decisions**

- **A new `mail_source.py` module rather than more code in `station.py`.** Both backends and the OAuth flow
  change for one reason: talking to Gmail. That matches how `access.py`, `monitor.py` and `usage.py` sit
  beside `station.py`. A Gmail class inside `station.py` was rejected because it would add about 200 lines to
  a 3,500-line file and couple the login to the server module. The name `mailbox.py` was rejected because it
  would shadow the standard library's `mailbox` module for anything run from the repo folder.
- **Duck-typed backends, no base class.** The two classes share three methods. Python needs no ABC for that,
  and the rule allows an interface only with two real users, which this has. A `Protocol` adds nothing at
  runtime.
- **`search` returns `MailRef` with `message_id` and `thread`, rather than bare message ids.**
  Today the collectors skip seen mail on its Message-ID
  before downloading the body. A bare `search -> ids` would force a full fetch of every match, or Gmail ids as
  keys. Gmail ids would break de-duplication against rows already stored when someone switches backend, and
  the same mail would be re-sorted by the model. Getting the header inside `search` keeps behaviour and keys
  identical.
- **The thread id is stored in decimal.** The Gmail API's hex `threadId` is the same number as IMAP's
  `X-GM-THRID`. Converting it keeps interview-round counting (`len({thread})`) correct across a backend
  switch.
- **Token folder `gmail_tokens/` rather than `gmail_token*.json` files.** "Accounts are whichever addresses
  have a saved token" becomes a directory listing. One ignore line covers it, and the folder can carry `0o700`.
- **`connect` callables from `mailboxes()`.** Constructors that log in must run inside each account's `try`,
  otherwise one bad password stops every account. Lazy connection on the first `search` was rejected because
  it hides network I/O inside a method that looks like a lookup.
- **One `read_each_mailbox` helper.** This is the second copy of a rule that must not drift: per-account error
  isolation and the status text. It also gives one place to record `mail:<address>` status.
- **Status surfaces.** Mailbox status shows in three places. The status line is the existing
  collector return. The Server page reuses the *Job sources* table instead of a new card, with rows for every
  user. The morning brief uses the existing `problems` list.
- **Refresh on a 401, once.** A token revoked before it expires gives a 401. One refresh decides between
  "sign in again" and carrying on. More retries were rejected because they would only delay the message.
- **`prompt=consent` and `access_type=offline` on every login.** Without them, Google returns no refresh token
  when you sign in again, and the saved file would then be unusable.
- **`webbrowser.open` plus printing the URL.** On Termux, `webbrowser` often does nothing. Tapping the printed
  link in the phone's browser still reaches the loopback server, because the browser and Termux share
  `127.0.0.1`. Signing in on the PC and copying `gmail_tokens/` to the phone also works, and the README says so.

**Risks to existing behaviour**

- **Changing the IMAP collectors (S1).** The new fake-IMAP test pins the exact `X-GM-RAW` strings and the
  seen-mail skip. Today no test covers IMAP, so S1 has to add the IMAP test before it moves the code.
- **Extra IMAP fetch item in alerts.** Alerts now fetch `X-GM-THRID` with the Message-ID header, in the same
  request with one extra item. The cost is negligible.
- **`/api/stats` gains rows for everyone.** Mail rows show `new today 0` and `on board –`, because the table's
  JavaScript fills defaults. This is cosmetic.
- **The brief is model-written.** The `problems` fact carries the exact sign-in text, but the model may
  paraphrase it. The criterion therefore checks `brief_facts`, not the generated prose. When the model is down,
  `digest_text` doesn't include problems; the status line and the Server page still show them.
- **Concurrent refresh.** `serve` and a cron `collect` can refresh at the same moment. Atomic `os.replace`
  writes mean the worst case is one wasted refresh, never a corrupt file.
- **Windows file modes.** `0o600` only sets the read-only flag on Windows. The criterion says "where the OS
  allows", and the README says so.
- **Testing-mode expiry.** In Testing, sign-ins lapse after 7 days. Publishing for personal use should avoid
  that; the owner will confirm during setup (see the marker under criterion 9). Either way, criterion 5 makes
  a lapsed sign-in visible rather than silent.

**Costs**

- The Gmail API is free with per-user quota. A collect run costs about 5 units per list call and 5 per get,
  far below the limits. There is no billing and no paid calls.
- Development and tests make no network calls at all.
- Live runs need the owner's Google Cloud client, consent and token, so only the owner runs them.
  Agents never create the client, enable APIs, sign in, or handle `google_client.json` or tokens.

## Test plan

All tests go in `test_station.py`, in its existing assert-script style, in a new section
`# --- Gmail: IMAP and API mailboxes, sign-in, refresh`. The seams are faked as follows.

| Seam | Fake |
|---|---|
| IMAP network | `um.patch.object(mail_source.imaplib, "IMAP4_SSL", FakeImap)`. `FakeImap` records the `search` arguments and serves canned `fetch` responses (header with `X-GM-THRID`, and full body). |
| Gmail API | A `ThreadingHTTPServer` handler serving `profile`, `messages` (with one `nextPageToken` page break) and `messages/<id>` for `format=metadata` and `format=raw`. It records method and path, and answers 401 when the bearer token is stale. `mail_source.GMAIL_API` is pointed at it. |
| Token endpoint | The same fake server under `/token`. The test's client JSON sets `token_uri` to it, so no module patch is needed. Switches select: valid, `invalid_grant`, and PKCE check on. |
| Browser | `um.patch.object(mail_source.webbrowser, "open", fake)`. `fake` parses the URL and makes the redirect GET in a thread, with the right or a wrong `state`. |
| Filesystem | `tempfile.mkdtemp()` for the client file and the token folder. `station.GMAIL_TOKENS` and `GOOGLE_CLIENT_FILE` are pointed there. |
| Clock | Not faked. An `expires_at` in the past forces a refresh. |
| Model | The existing `FakeReply` LLM server, already used for replies. |

Behaviours, each with its own assert and a comment naming it:

1. IMAP: the alerts query string, jobs added, the `mails` row written, and a second run adding nothing.
2. IMAP: the replies query string matches today's escaping. The reply is classified, and its thread is taken
   from `X-GM-THRID`.
3. Gmail API: the same alert produces the same job, and a second run makes no `format=raw` requests.
4. Gmail API: pagination returns messages from both pages.
5. Gmail API: a reply's thread is stored as decimal and equals the IMAP value for the same thread.
6. Login: PKCE verified by the fake endpoint, `scope` exactly read-only, token saved, and
   `signed in as a@example.com` printed (captured with `contextlib.redirect_stdout`).
7. Login with a wrong `state` raises an error and saves no file.
8. An expired access token is refreshed, the file is updated, and the call succeeds.
9. A revoked token (`invalid_grant`) gives the exact status line, the `mail_status` row `err` and the
   `brief_facts` problem, with no `Traceback`.
10. Two accounts where one raises: the other still adds jobs (per-account isolation).
11. `GMAIL_AUTH` set to `oauth` with no tokens gives the hint. A bad value gives the error text.
12. The only Gmail API methods seen are GETs on `profile`, `messages` and `messages/<id>`.
13. On POSIX only, the token file mode is `0o600`.
14. Restore `os.environ` (`GMAIL_AUTH`, `GMAIL_ACCOUNTS`) after the section, so later sections are unaffected.
    Line 273 already pops `GMAIL_ACCOUNTS`.

Delivery in three slices:

- **S1** covers behaviours 1, 2, 10 and 11 (imap only), with all existing asserts green.
- **S2** covers 3–9 and 12–13.
- **S3** covers the docs, `.env.example` and `.gitignore`.

## Verification

| Command | Who runs it | What it shows | Cost |
|---|---|---|---|
| `python test_station.py` | Agent or owner | All existing and new checks pass, offline | Free, no network |
| `rg -n "googleapis.com/auth/" *.py` | Agent | Only the `gmail.readonly` scope string | Free |
| `rg -n "^\s*(import\|from) " mail_source.py` | Agent | Standard library imports only | Free |
| `python -c "import mailbox, mail_source; print(mailbox.__file__)"` from the repo root | Agent | The stdlib `mailbox` still resolves to the standard library | Free |
| `git check-ignore -v google_client.json gmail_tokens/a@example.com.json` | Agent | Both paths are ignored | Free |
| `git diff --cached --name-only` before each commit | Agent | No client JSON, token or `.env` staged | Free |
| `python station.py gmail-login` | **Owner only** | The browser shows consent, then `signed in as <address>` | Free, but needs the owner's Google Cloud client and Google sign-in |
| `GMAIL_AUTH=oauth` in `.env`, then `python station.py collect` | **Owner only** | The JSON report's `alerts` and `replies` show counts with no errors | Free Gmail API quota (a few hundred units); live calls on the owner's mailbox |
| Revoke at https://myaccount.google.com/permissions, then `python station.py collect` | **Owner only, optional** | The `alerts` entry ends with `sign in again: python station.py gmail-login`, and the Server page row shows it | Free |
