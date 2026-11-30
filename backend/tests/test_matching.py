from datetime import UTC, datetime, timedelta
from itertools import count

from sqlalchemy import func, select

from app.enums import ClassifiedBy, Group, Signal, Status
from app.matching import apply_email, mark_ghosted
from app.models import Application, Email, Event

T0 = datetime(2026, 9, 1, 9, 0, tzinfo=UTC)
_ids = count(1)

GROUP_FOR = {
    Signal.APPLIED: Group.UPDATE,
    Signal.REJECTED: Group.UPDATE,
    Signal.INTERVIEW: Group.NEEDS_YOU,
    Signal.ASSESSMENT: Group.NEEDS_YOU,
    Signal.OFFER: Group.NEEDS_YOU,
    Signal.NONE: Group.NOISE,
}


def email(signal, company="Acme", role=None, at=T0, group=None) -> Email:
    return Email(
        message_id=f"<m{next(_ids)}@example.com>",
        subject="test",
        sender="careers@acme-example.com",
        received_at=at,
        group=group or GROUP_FOR[signal],
        signal=signal,
        classified_by=ClassifiedBy.RULES,
        company=company,
        role=role,
    )


def apps(session) -> list[Application]:
    return session.scalars(select(Application).order_by(Application.id)).all()


def count_rows(session, model) -> int:
    return session.scalar(select(func.count()).select_from(model))


def test_confirmation_creates_waiting_application(session):
    e = email(Signal.APPLIED, role="Data Analyst")
    app = apply_email(session, e)

    assert app is not None and apps(session) == [app]
    assert (app.company, app.company_norm, app.role) == ("Acme", "acme", "Data Analyst")
    assert app.status == Status.WAITING
    assert app.inferred is False
    assert app.applied_at == T0 and app.last_activity_at == T0
    assert e.application_id == app.id
    assert [(ev.signal, ev.email_id) for ev in app.events] == [(Signal.APPLIED, e.id)]


def test_duplicate_confirmation_within_3_days_is_merged_and_fills_role(session):
    first = apply_email(session, email(Signal.APPLIED, company="Acme Inc.", role=None))
    second_email = email(Signal.APPLIED, company="ACME", role="Data Analyst", at=T0 + timedelta(days=2))
    second = apply_email(session, second_email)

    assert second is first
    assert len(apps(session)) == 1
    assert first.role == "Data Analyst"
    assert second_email.application_id == first.id


def test_rejection_closes_application(session):
    app = apply_email(session, email(Signal.APPLIED, role="Data Analyst"))
    rejection = email(Signal.REJECTED, role="Data Analyst", at=T0 + timedelta(days=5))

    assert apply_email(session, rejection) is app
    assert app.status == Status.REJECTED
    assert app.last_activity_at == T0 + timedelta(days=5)
    assert [ev.signal for ev in app.events] == [Signal.APPLIED, Signal.REJECTED]


def test_two_roles_rejection_without_role_needs_review(session):
    a = apply_email(session, email(Signal.APPLIED, role="Data Analyst"))
    b = apply_email(session, email(Signal.APPLIED, role="Product Manager", at=T0 + timedelta(days=5)))
    events_before = count_rows(session, Event)
    rejection = email(Signal.REJECTED, role=None, at=T0 + timedelta(days=10))

    assert apply_email(session, rejection) is None
    assert rejection.needs_review is True
    assert rejection.application_id is None
    assert (a.status, b.status) == (Status.WAITING, Status.WAITING)
    assert len(apps(session)) == 2
    assert count_rows(session, Event) == events_before


def test_two_roles_rejection_naming_one_role_rejects_only_that_one(session):
    analyst = apply_email(session, email(Signal.APPLIED, role="Data Analyst"))
    pm = apply_email(session, email(Signal.APPLIED, role="Product Manager", at=T0 + timedelta(days=5)))
    rejection = email(Signal.REJECTED, role="Senior Product Manager", at=T0 + timedelta(days=10))

    assert apply_email(session, rejection) is pm
    assert pm.status == Status.REJECTED
    assert analyst.status == Status.WAITING
    assert rejection.needs_review is False


def test_rejection_without_confirmation_creates_inferred_rejected_application(session):
    rejection = email(Signal.REJECTED, company="Globex", role="Data Analyst")
    app = apply_email(session, rejection)

    assert app is not None and apps(session) == [app]
    assert app.inferred is True
    assert app.applied_at is None
    assert app.status == Status.REJECTED
    assert (app.company_norm, app.role) == ("globex", "Data Analyst")
    assert [ev.signal for ev in app.events] == [Signal.REJECTED]


def test_status_never_moves_backward(session):
    app = apply_email(session, email(Signal.APPLIED, role="Data Analyst"))
    apply_email(session, email(Signal.REJECTED, role="Data Analyst", at=T0 + timedelta(days=5)))
    interview = email(Signal.INTERVIEW, role="Data Analyst", at=T0 + timedelta(days=6))

    assert apply_email(session, interview) is app
    assert app.status == Status.REJECTED
    assert len(apps(session)) == 1


def test_second_copy_of_rejection_creates_no_new_application(session):
    app = apply_email(session, email(Signal.APPLIED, role="Data Analyst"))
    apply_email(session, email(Signal.REJECTED, role="Data Analyst", at=T0 + timedelta(days=5)))
    events_before = count_rows(session, Event)
    copy = email(Signal.REJECTED, role="Data Analyst", at=T0 + timedelta(days=5, minutes=1))

    assert apply_email(session, copy) is app
    assert len(apps(session)) == 1
    assert app.status == Status.REJECTED
    assert count_rows(session, Event) == events_before


def test_ghosting_marks_only_old_waiting_applications(session):
    now = T0 + timedelta(days=30)
    old = apply_email(session, email(Signal.APPLIED, company="Acme"))
    recent = apply_email(session, email(Signal.APPLIED, company="Globex", at=now - timedelta(days=5)))
    old_in_progress = apply_email(session, email(Signal.APPLIED, company="Initech"))
    apply_email(session, email(Signal.INTERVIEW, company="Initech", at=T0 + timedelta(days=1)))
    old_rejected = apply_email(session, email(Signal.APPLIED, company="Hooli"))
    apply_email(session, email(Signal.REJECTED, company="Hooli", at=T0 + timedelta(days=1)))

    assert mark_ghosted(session, now=now, days=21) == 1
    assert old.status == Status.PROBABLY_GHOSTED
    assert recent.status == Status.WAITING
    assert old_in_progress.status == Status.IN_PROGRESS
    assert old_rejected.status == Status.REJECTED
    assert old.events[-1].signal == Signal.NONE and old.events[-1].occurred_at == now
    assert mark_ghosted(session, now=now, days=21) == 0  # already ghosted: not counted again


def test_ghosted_application_revives_on_interview(session):
    app = apply_email(session, email(Signal.APPLIED, role="Data Analyst"))
    mark_ghosted(session, now=T0 + timedelta(days=30), days=21)
    assert app.status == Status.PROBABLY_GHOSTED

    interview = email(Signal.INTERVIEW, role="Data Analyst", at=T0 + timedelta(days=31))
    assert apply_email(session, interview) is app
    assert app.status == Status.IN_PROGRESS
    assert app.last_activity_at == T0 + timedelta(days=31)


def test_noise_and_missing_company_return_none(session):
    noise = email(Signal.NONE, group=Group.NOISE)
    no_company = email(Signal.REJECTED, company=None)

    assert apply_email(session, noise) is None
    assert noise.needs_review is not True
    assert apply_email(session, no_company) is None
    assert no_company.needs_review is True
    assert no_company.application_id is None
    assert apps(session) == []


def test_same_company_and_role_10_days_apart_creates_two_applications(session):
    first = apply_email(session, email(Signal.APPLIED, role="Data Analyst"))
    second = apply_email(session, email(Signal.APPLIED, role="Data Analyst", at=T0 + timedelta(days=10)))

    assert first is not None and second is not None
    assert second is not first
    assert len(apps(session)) == 2
    assert (first.applied_at, second.applied_at) == (T0, T0 + timedelta(days=10))
    assert first.status == second.status == Status.WAITING


def test_applying_the_same_email_twice_changes_nothing(session):
    e = email(Signal.APPLIED, role="Data Analyst")
    first = apply_email(session, e)
    apps_before, events_before = len(apps(session)), count_rows(session, Event)

    assert apply_email(session, e) is first
    assert len(apps(session)) == apps_before == 1
    assert count_rows(session, Event) == events_before == 1
