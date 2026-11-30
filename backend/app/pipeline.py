"""Scan pipeline: classify each fetched email (rules first, then Claude), save it, match it.

- Emails already saved (same message_id) are skipped.
- An email that could not be classified (no LLM, budget used up, or the call failed) is NOT saved,
  so the next scan tries it again.
- Every Claude attempt is logged to llm_calls. Email bodies are never stored or logged.
- The caller commits.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.classify.rules import classify_rules
from app.enums import ClassifiedBy, Group, Signal
from app.matching import apply_email
from app.models import Email, LlmCall
from app.sources.imap import RawEmail

LOW_CONFIDENCE = 0.6

_SIGNAL_LABELS = {
    Signal.APPLIED: "Applied",
    Signal.REJECTED: "Rejected",
    Signal.INTERVIEW: "Interview",
    Signal.ASSESSMENT: "Assessment",
    Signal.OFFER: "Offer",
}
_GROUP_LABELS = {
    Group.NEEDS_YOU: "Needs you",
    Group.UPDATE: "Update",
    Group.OPPORTUNITY: "Opportunity",
    Group.NOISE: "Noise",
    Group.NOT_JOB: "Not job-related",
}


@dataclass
class ScanStats:
    fetched: int = 0
    already_saved: int = 0
    by_rules: int = 0
    by_llm: int = 0
    left_for_later: int = 0  # no LLM, or the per-scan budget was used up
    llm_failed: int = 0  # Claude was asked but gave no valid answer


def summary_line(email: Email) -> str:
    """A short line built only from classified fields, never from the body: 'Rejected: Data Analyst at Acme'."""
    label = _SIGNAL_LABELS.get(email.signal) or _GROUP_LABELS.get(email.group, "Email")
    if email.role and email.company:
        what = f"{email.role} at {email.company}"
    else:
        what = email.role or email.company or "unknown company"
    return f"{label}: {what}"[:160]


def _sender(raw: RawEmail) -> str:
    return f"{raw.sender_name} <{raw.sender_email}>" if raw.sender_name else raw.sender_email


def _clip(value: str | None, limit: int) -> str | None:
    return value[:limit] if value else value


class Pipeline:
    def __init__(self, session: Session, llm=None, max_llm_emails: int = 200, today: date | None = None):
        """`llm` is anything with LlmClassifier's classify(*, sender, subject, body, today); None = rules only."""
        self.session = session
        self.llm = llm
        self.max_llm_emails = max_llm_emails
        self.today = today or date.today()
        self.stats = ScanStats()
        self._llm_emails_used = 0

    def run(self, raws: Iterable[RawEmail]) -> ScanStats:
        """Process emails oldest first, so a confirmation is matched before its rejection."""
        for raw in sorted(raws, key=lambda r: r.received_at):
            self.process(raw)
        return self.stats

    def process(self, raw: RawEmail) -> Email | None:
        """Classify, save and match one email. Returns the saved Email, or None if skipped or deferred."""
        self.stats.fetched += 1
        if self.session.scalar(select(Email.id).where(Email.message_id == raw.message_id)) is not None:
            self.stats.already_saved += 1
            return None

        rule = classify_rules(raw)
        if rule is not None:
            self.stats.by_rules += 1
            email = self._new_email(raw, rule.group, rule.signal, ClassifiedBy.RULES, rule.company, rule.role)
            return self._save(email, [])

        if self.llm is None or self._llm_emails_used >= self.max_llm_emails:
            self.stats.left_for_later += 1
            return None

        self._llm_emails_used += 1
        result, logs = self.llm.classify(sender=_sender(raw), subject=raw.subject, body=raw.body, today=self.today)
        call_rows = [
            LlmCall(
                message_id=raw.message_id,
                model=log.model,
                input_tokens=log.input_tokens,
                output_tokens=log.output_tokens,
                latency_ms=log.latency_ms,
                valid=log.valid,
                error=log.error,
            )
            for log in logs
        ]
        self.session.add_all(call_rows)
        if result is None:
            self.stats.llm_failed += 1
            self.session.flush()
            return None

        self.stats.by_llm += 1
        email = self._new_email(raw, result.group, result.signal, ClassifiedBy.LLM, result.company, result.role)
        email.needs_review = result.confidence < LOW_CONFIDENCE
        return self._save(email, call_rows)

    def _new_email(
        self, raw: RawEmail, group: str, signal: str, classified_by: str, company: str | None, role: str | None
    ) -> Email:
        return Email(
            message_id=raw.message_id,
            subject=raw.subject[:1000],
            sender=_sender(raw)[:500],
            received_at=raw.received_at,
            group=group,
            signal=signal,
            classified_by=classified_by,
            company=_clip(company, 200),
            role=_clip(role, 300),
            needs_review=False,
        )

    def _save(self, email: Email, call_rows: list[LlmCall]) -> Email:
        self.session.add(email)
        self.session.flush()
        for row in call_rows:
            row.email_id = email.id
        apply_email(self.session, email)
        self.session.flush()
        return email
