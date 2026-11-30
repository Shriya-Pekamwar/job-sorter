from datetime import UTC, datetime, timedelta
from itertools import count

import pytest

from app.enums import ClassifiedBy, Group, Signal, Status
from app.models import Application, Email, LlmCall
from app.stats import build_summary

NOW = datetime(2026, 10, 1, 12, 0, tzinfo=UTC)
_ids = count(1)


def application(company, status, days_ago=10, role="Analyst") -> Application:
    at = NOW - timedelta(days=days_ago)
    return Application(
        company=company, company_norm=company.lower(), role=role, status=status, applied_at=at, last_activity_at=at
    )


def email(group, signal=Signal.NONE, days_ago=1, app=None, needs_review=False) -> Email:
    return Email(
        message_id=f"<s{next(_ids)}@example.com>",
        received_at=NOW - timedelta(days=days_ago),
        group=group,
        signal=signal,
        classified_by=ClassifiedBy.RULES,
        application=app,
        needs_review=needs_review,
    )


@pytest.fixture
def dataset(session):
    acme = application("Acme", Status.WAITING, days_ago=3)
    globex = application("Globex", Status.IN_PROGRESS, days_ago=5)
    initech = application("Initech", Status.REJECTED)
    hooli = application("Hooli", Status.REJECTED, days_ago=2)
    umbrella = application("Umbrella", Status.PROBABLY_GHOSTED, days_ago=40)
    interview = email(Group.NEEDS_YOU, Signal.INTERVIEW, days_ago=2, app=globex)
    unlinked = email(Group.NEEDS_YOU, Signal.ASSESSMENT, days_ago=1, needs_review=True)
    session.add_all(
        [
            acme, globex, initech, hooli, umbrella, interview, unlinked,
            email(Group.NEEDS_YOU, Signal.INTERVIEW, days_ago=4, app=initech),  # app rejected: hidden
            email(Group.NEEDS_YOU, Signal.OFFER, days_ago=45),  # older than 30 days: hidden
            email(Group.NOISE), email(Group.NOISE), email(Group.NOISE, needs_review=True),
            email(Group.UPDATE, Signal.APPLIED, app=acme),
            LlmCall(model="m", input_tokens=1_000, output_tokens=200, latency_ms=5, valid=True),
            LlmCall(model="m", input_tokens=500, output_tokens=0, latency_ms=5, valid=False, error="api_error"),
        ]
    )  # fmt: skip
    session.flush()
    return {"interview": interview, "unlinked": unlinked, "acme": acme, "globex": globex, "hooli": hooli}


def test_counts(session, dataset):
    s = build_summary(session, now=NOW, input_usd_per_mtok=1.0, output_usd_per_mtok=5.0)

    assert s.status_counts == {
        Status.WAITING: 1,
        Status.IN_PROGRESS: 1,
        Status.OFFER: 0,
        Status.REJECTED: 2,
        Status.WITHDRAWN: 0,
        Status.PROBABLY_GHOSTED: 1,
    }
    assert s.total_applications == 5
    assert s.noise_count == 3
    assert s.needs_review_count == 2


def test_needs_you_hides_closed_and_old_and_is_newest_first(session, dataset):
    s = build_summary(session, now=NOW)
    assert s.needs_you == [dataset["unlinked"], dataset["interview"]]


def test_in_play_and_rejected_lists(session, dataset):
    s = build_summary(session, now=NOW)
    assert s.in_play == [dataset["acme"], dataset["globex"]]  # most recent activity first
    assert [a.company for a in s.rejected] == ["Hooli", "Initech"]


def test_llm_usage_and_cost(session, dataset):
    s = build_summary(session, now=NOW, input_usd_per_mtok=1.0, output_usd_per_mtok=5.0)
    assert (s.llm_calls, s.llm_input_tokens, s.llm_output_tokens) == (2, 1_500, 200)
    assert s.llm_cost_usd == pytest.approx((1_500 * 1.0 + 200 * 5.0) / 1_000_000)


def test_empty_database(session):
    s = build_summary(session, now=NOW, input_usd_per_mtok=1.0, output_usd_per_mtok=5.0)
    assert s.total_applications == 0 and s.needs_you == [] and s.llm_calls == 0 and s.llm_cost_usd == 0
