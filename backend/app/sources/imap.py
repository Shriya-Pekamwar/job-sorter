"""Read-only IMAP reader.

Safety: the folder is opened with EXAMINE (read-only) and messages are fetched with
mark_seen=False (BODY.PEEK), so nothing is ever marked read, moved, flagged or deleted.
"""

import hashlib
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime

from imap_tools import AND, MailBox, MailMessage

from app.classify.text import html_to_text
from app.config import Settings, get_settings

# Searched server-side (IMAP TEXT = headers + body). Broad on purpose: the classifier decides.
JOB_TERMS = (
    "application",
    "applying",
    "applied",
    "interview",
    "assessment",
    "offer",
    "recruiter",
    "candidacy",
    "position",
    "unfortunately",
    "next steps",
    "thank you for your interest",
)
CHUNK_SIZE = 50


@dataclass(frozen=True)
class RawEmail:
    message_id: str
    sender_name: str
    sender_email: str
    subject: str
    received_at: datetime  # timezone-aware
    body: str  # plain text; HTML converted when there is no text part


def to_raw_email(msg: MailMessage) -> RawEmail:
    """Convert an imap-tools message to a RawEmail."""
    sender = msg.from_values
    sender_name = sender.name if sender else ""
    sender_email = (sender.email if sender else "").lower()

    received_at = msg.date
    if received_at.tzinfo is None:
        received_at = received_at.replace(tzinfo=UTC)

    body = (msg.text or "").strip() or html_to_text(msg.html)

    message_id = (msg.headers.get("message-id") or ("",))[0].strip()
    if not message_id:
        # Stable fallback so re-scans do not create duplicates.
        digest = hashlib.sha1(f"{sender_email}|{msg.subject}|{received_at.isoformat()}".encode()).hexdigest()
        message_id = f"<generated-{digest}@local>"

    return RawEmail(
        message_id=message_id,
        sender_name=sender_name,
        sender_email=sender_email,
        subject=msg.subject or "",
        received_at=received_at,
        body=body,
    )


def search_uids(mailbox, since: date, terms: Iterable[str] = JOB_TERMS) -> list[str]:
    """One server-side search per term since `since`; return the union of UIDs, oldest first."""
    found: set[str] = set()
    for term in terms:
        found.update(mailbox.uids(AND(date_gte=since, text=term), charset="utf-8"))
    return sorted(found, key=int)


def fetch_emails(mailbox, uids: list[str], chunk_size: int = CHUNK_SIZE) -> Iterator[RawEmail]:
    """Fetch messages in chunks without marking them as read."""
    for i in range(0, len(uids), chunk_size):
        chunk = uids[i : i + chunk_size]
        for msg in mailbox.fetch(uid_list=chunk, mark_seen=False, bulk=True):
            yield to_raw_email(msg)


@contextmanager
def open_mailbox(settings: Settings | None = None) -> Iterator[MailBox]:
    """Log in and open the configured folder read-only."""
    settings = settings or get_settings()
    with MailBox(settings.imap_host).login(
        settings.imap_user, settings.imap_password.get_secret_value(), initial_folder=None
    ) as mailbox:
        mailbox.folder.set(settings.imap_folder, readonly=True)
        yield mailbox


def read_emails(since: date, terms: Iterable[str] = JOB_TERMS, settings: Settings | None = None) -> Iterator[RawEmail]:
    """Yield job-related emails received on or after `since`."""
    with open_mailbox(settings) as mailbox:
        uids = search_uids(mailbox, since, terms)
        yield from fetch_emails(mailbox, uids)


def fetch_job_emails(since: date, settings: Settings | None = None) -> list[RawEmail]:
    """Like read_emails, but returns a list (handy for scripts that want a count)."""
    return list(read_emails(since, settings=settings))
