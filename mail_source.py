"""Reading Gmail for Station: over IMAP with an app password, or over the Gmail API with a read-only sign-in.

Both mailboxes offer the same surface: search(gmail query) -> [MailRef], fetch(ref) -> email.message.Message,
and use as a context manager. Standard library only, and it does not import station.
"""
import email, email.message, imaplib, re
from typing import NamedTuple


class MailRef(NamedTuple):
    """A message found by search: enough to skip it if seen, and to fetch it if not."""
    key: str         # backend handle passed back to fetch(): IMAP sequence number or Gmail message id
    message_id: str  # Message-ID header, or "<address>:<key>" when the header is missing
    thread: str      # Gmail thread id in decimal (IMAP X-GM-THRID form; the API's hex id converted)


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
