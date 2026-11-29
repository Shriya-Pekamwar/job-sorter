from datetime import UTC, date, datetime

from imap_tools import MailMessage

from app.sources import imap
from app.sources.imap import RawEmail, fetch_emails, search_uids, to_raw_email

PLAIN = (
    b"From: Jane Recruiter <Jane@Example.com>\r\n"
    b"To: me@example.org\r\n"
    b"Subject: Thank you for applying\r\n"
    b"Message-ID: <abc123@mail.example.com>\r\n"
    b"Date: Tue, 01 Sep 2026 10:30:00 +0000\r\n"
    b"Content-Type: text/plain; charset=utf-8\r\n\r\n"
    b"We received your application for Data Analyst.\r\n"
)

HTML_ONLY = (
    b"From: careers@example.com\r\n"
    b"Subject: Update on your application\r\n"
    b"Message-ID: <html1@mail.example.com>\r\n"
    b"Date: Wed, 02 Sep 2026 08:00:00 -0500\r\n"
    b"Content-Type: text/html; charset=utf-8\r\n\r\n"
    b"<html><style>p{}</style><body><p>Unfortunately, we are moving on.</p><p>Best wishes</p></body></html>"
)

MULTIPART = (
    b"From: hr@example.com\r\n"
    b"Subject: Interview\r\n"
    b"Message-ID: <multi@mail.example.com>\r\n"
    b"Date: Thu, 03 Sep 2026 09:00:00 +0000\r\n"
    b"MIME-Version: 1.0\r\n"
    b'Content-Type: multipart/alternative; boundary="b"\r\n\r\n'
    b"--b\r\nContent-Type: text/plain; charset=utf-8\r\n\r\nPlain version\r\n"
    b"--b\r\nContent-Type: text/html; charset=utf-8\r\n\r\n<p>HTML version</p>\r\n--b--\r\n"
)

NO_HEADERS = b"Subject: Hello\r\nContent-Type: text/plain\r\n\r\nBody only\r\n"


def msg(raw: bytes) -> MailMessage:
    return MailMessage.from_bytes(raw)


def test_plain_text_email():
    e = to_raw_email(msg(PLAIN))
    assert e == RawEmail(
        message_id="<abc123@mail.example.com>",
        sender_name="Jane Recruiter",
        sender_email="jane@example.com",
        subject="Thank you for applying",
        received_at=datetime(2026, 9, 1, 10, 30, tzinfo=UTC),
        body="We received your application for Data Analyst.",
    )


def test_html_only_falls_back_to_text():
    e = to_raw_email(msg(HTML_ONLY))
    assert e.body == "Unfortunately, we are moving on.\n\nBest wishes"
    assert e.received_at.utcoffset().total_seconds() == -5 * 3600


def test_plain_part_preferred_over_html():
    assert to_raw_email(msg(MULTIPART)).body == "Plain version"


def test_missing_headers_get_safe_defaults():
    e = to_raw_email(msg(NO_HEADERS))
    assert e.sender_email == "" and e.sender_name == ""
    assert e.received_at.tzinfo is not None
    assert e.message_id.startswith("<generated-")
    assert e.message_id == to_raw_email(msg(NO_HEADERS)).message_id  # stable across scans


class FakeMailbox:
    """Stands in for imap_tools.MailBox: records calls, never touches the network."""

    def __init__(self, uids_by_term: dict[str, list[str]], messages: dict[str, bytes]):
        self.uids_by_term = uids_by_term
        self.messages = messages
        self.uid_calls: list[tuple[str, str]] = []
        self.fetch_calls: list[dict] = []

    def uids(self, criteria, charset="US-ASCII"):
        self.uid_calls.append((str(criteria), charset))
        for term, uids in self.uids_by_term.items():
            if f'"{term}"' in str(criteria) or f"TEXT {term}" in str(criteria):
                return list(uids)
        return []

    def fetch(self, *, uid_list, mark_seen=True, bulk=False):
        self.fetch_calls.append({"uids": list(uid_list), "mark_seen": mark_seen, "bulk": bulk})
        for uid in uid_list:
            yield msg(self.messages[uid])


def test_search_unions_and_dedupes_uids_in_order():
    box = FakeMailbox({"interview": ["10", "2"], "offer": ["2", "7"]}, {})
    assert search_uids(box, date(2026, 9, 1), terms=("interview", "offer", "nothing")) == ["2", "7", "10"]
    assert len(box.uid_calls) == 3  # one server-side search per term
    assert all("SINCE 1-Sep-2026" in c for c, _ in box.uid_calls)
    assert all(charset == "utf-8" for _, charset in box.uid_calls)


def test_fetch_in_chunks_without_marking_seen():
    uids = [str(i) for i in range(1, 8)]
    box = FakeMailbox({}, {u: PLAIN for u in uids})
    emails = list(fetch_emails(box, uids, chunk_size=3))
    assert len(emails) == 7
    assert [c["uids"] for c in box.fetch_calls] == [["1", "2", "3"], ["4", "5", "6"], ["7"]]
    assert all(c["mark_seen"] is False for c in box.fetch_calls)


def test_fetch_nothing_makes_no_call():
    box = FakeMailbox({}, {})
    assert list(fetch_emails(box, [])) == []
    assert box.fetch_calls == []


def test_default_terms_cover_core_job_vocabulary():
    for term in ("application", "interview", "unfortunately", "offer", "assessment"):
        assert term in imap.JOB_TERMS


def test_fetch_job_emails_returns_list_from_read_emails(monkeypatch):
    sample = to_raw_email(msg(PLAIN))
    calls = []

    def fake_read_emails(since, terms=imap.JOB_TERMS, settings=None):
        calls.append((since, settings))
        yield sample

    monkeypatch.setattr(imap, "read_emails", fake_read_emails)
    result = imap.fetch_job_emails(date(2026, 9, 1))
    assert result == [sample]
    assert isinstance(result, list)
    assert calls == [(date(2026, 9, 1), None)]
