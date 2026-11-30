"""Match classified emails to applications and keep application statuses correct.

Rules (see CLAUDE.md "Matching rules"):
- Confirmation: a new application, unless the same company (and role, if both known) already has one
  whose applied_at is within DUPLICATE_DAYS of the email. Then it is a duplicate and is merged.
- Update (rejection / interview / assessment / offer): match the company's open applications by role.
  Several candidates -> needs_review, never guess. No open one but a matching closed one -> link only.
  Nothing at all -> create an "inferred" application (they applied without a confirmation email).
- Statuses only move forward; rejected and withdrawn are final.

The caller commits. Functions only add and flush, so they work inside the test session's savepoint.
"""

import re
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.classify.text import company_key, normalize_text
from app.enums import Group, Signal, Status
from app.models import Application, Email, Event

DUPLICATE_DAYS = 3
ROLE_OVERLAP = 0.6
# Open = still in play. OFFER is included so a later email about an offer (a follow-up, or the offer
# being withdrawn) joins that application instead of creating an inferred duplicate.
OPEN_STATUSES = (Status.WAITING, Status.IN_PROGRESS, Status.OFFER, Status.PROBABLY_GHOSTED)
CLOSED_STATUSES = (Status.REJECTED, Status.WITHDRAWN)
_ROLE_STOP_WORDS = {"a", "an", "the", "of", "and", "for", "to", "in"}


# --- helpers ---------------------------------------------------------------------------------


def _role_words(role: str | None) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9+#]+", normalize_text(role or "")) if w not in _ROLE_STOP_WORDS}


def roles_match(a: str | None, b: str | None) -> bool:
    """True when both roles are known and at least 60% of the shorter title's words are in the other."""
    wa, wb = _role_words(a), _role_words(b)
    if not wa or not wb:
        return False
    return len(wa & wb) / min(len(wa), len(wb)) >= ROLE_OVERLAP


def next_status(current: str, signal: str) -> str:
    """The status after `signal`. Only moves forward; rejected and withdrawn never change."""
    if current in CLOSED_STATUSES:
        return current
    if signal == Signal.REJECTED:
        return Status.REJECTED
    if signal == Signal.OFFER:
        return Status.OFFER
    if signal in (Signal.INTERVIEW, Signal.ASSESSMENT):
        # waiting -> in_progress, and a ghosted application revives. in_progress/offer stay.
        return Status.IN_PROGRESS if current in (Status.WAITING, Status.PROBABLY_GHOSTED) else current
    return current  # applied / none never change an existing status


def _record(session: Session, app: Application, email: Email, new_status: str | None = None) -> None:
    """Add an Event for the email, advance last_activity_at and (optionally) the status."""
    session.add(Event(application=app, email_id=email.id, signal=email.signal, occurred_at=email.received_at))
    if email.received_at > app.last_activity_at:
        app.last_activity_at = email.received_at
    if new_status is not None:
        app.status = new_status
    if not app.role and email.role:
        app.role, app.role_norm = email.role, normalize_text(email.role)


def _new_application(email: Email, key: str, *, inferred: bool) -> Application:
    return Application(
        company=email.company,
        company_norm=key,
        role=email.role,
        role_norm=normalize_text(email.role) if email.role else None,
        status=Status.WAITING,
        inferred=inferred,
        applied_at=None if inferred else email.received_at,
        last_activity_at=email.received_at,
    )


def _link(session: Session, email: Email, app: Application) -> Application:
    email.application = app
    session.flush()
    return app


# --- main entry point ------------------------------------------------------------------------


def apply_email(session: Session, email: Email) -> Application | None:
    """Apply one classified email to the applications. Returns the application it belongs to, or None.

    None means: not an application email (noise, not_job, signal none), no company (flagged
    needs_review), or ambiguous (flagged needs_review, nothing linked).
    """
    if email.group in (Group.NOISE, Group.NOT_JOB) or email.signal == Signal.NONE:
        return None
    session.add(email)
    session.flush()  # the Event needs email.id
    if email.application_id is not None:  # already applied: re-running must not duplicate anything
        return email.application

    key = company_key(email.company)
    if not key:
        email.needs_review = True
        return None

    if email.signal == Signal.APPLIED:
        return _apply_confirmation(session, email, key)
    return _apply_update(session, email, key)


def _apply_confirmation(session: Session, email: Email, key: str) -> Application:
    window = timedelta(days=DUPLICATE_DAYS)
    same_company = session.scalars(
        select(Application).where(Application.company_norm == key, Application.applied_at.is_not(None))
    ).all()
    duplicates = [
        a
        for a in same_company
        if abs(a.applied_at - email.received_at) <= window
        and (not a.role or not email.role or roles_match(a.role, email.role))
    ]
    if duplicates:
        # Same application confirmed twice: merge, learn the role if we did not have it.
        original = min(duplicates, key=lambda a: abs(a.applied_at - email.received_at))
        if not original.role and email.role:
            original.role, original.role_norm = email.role, normalize_text(email.role)
        return _link(session, email, original)

    app = _new_application(email, key, inferred=False)
    session.add(app)
    _record(session, app, email)
    return _link(session, email, app)


def _apply_update(session: Session, email: Email, key: str) -> Application | None:
    same_company = session.scalars(select(Application).where(Application.company_norm == key)).all()

    def candidates(statuses: tuple[str, ...]) -> list[Application]:
        pool = [a for a in same_company if a.status in statuses]
        if not email.role:
            return pool  # no role in the email: every application of the company is a candidate
        by_role = [a for a in pool if roles_match(a.role, email.role)]
        return by_role or [a for a in pool if not a.role]

    open_candidates = candidates(OPEN_STATUSES)
    if len(open_candidates) > 1:
        email.needs_review = True  # never guess which application it is
        return None
    if open_candidates:
        app = open_candidates[0]
        _record(session, app, email, next_status(app.status, email.signal))
        return _link(session, email, app)

    closed = candidates(CLOSED_STATUSES)
    if len(closed) > 1:
        email.needs_review = True
        return None
    if closed:
        return _link(session, email, closed[0])  # e.g. a second copy of a rejection: change nothing

    app = _new_application(email, key, inferred=True)
    session.add(app)
    _record(session, app, email, next_status(Status.WAITING, email.signal))
    return _link(session, email, app)


# --- ghosting --------------------------------------------------------------------------------


def mark_ghosted(session: Session, now: datetime, days: int) -> int:
    """Mark waiting applications with no activity for more than `days` as probably_ghosted."""
    cutoff = now - timedelta(days=days)
    changed = 0
    waiting = session.scalars(select(Application).where(Application.status == Status.WAITING)).all()
    for app in waiting:
        last = app.last_activity_at or app.applied_at
        if last is not None and last < cutoff:
            app.status = Status.PROBABLY_GHOSTED
            session.add(
                Event(application=app, signal=Signal.NONE, occurred_at=now, note=f"No activity for {days}+ days")
            )
            changed += 1
    session.flush()
    return changed
