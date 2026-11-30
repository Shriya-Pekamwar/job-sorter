from datetime import UTC, date, datetime, timedelta
from itertools import count

from sqlalchemy import func, select

from app.classify.llm import CallLog
from app.classify.schema import EmailClassification
from app.enums import ClassifiedBy, Group, Signal, Status
from app.models import Application, Email, LlmCall
from app.pipeline import Pipeline, summary_line
from app.sources.imap import RawEmail

T0 = datetime(2026, 9, 1, 9, 0, tzinfo=UTC)
_ids = count(1)


def raw(subject, body, at=T0, sender_email="careers@acme-example.com", sender_name="Acme Careers") -> RawEmail:
    return RawEmail(
        message_id=f"<p{next(_ids)}@example.com>",
        sender_name=sender_name,
        sender_email=sender_email,
        subject=subject,
        received_at=at,
        body=body,
    )


def confirmation(at=T0):
    return raw("Thank you for applying to Acme", "We received your application for the Data Analyst position.", at)


def rejection(at=T0):
    return raw(
        "Your application to Acme",
        "Unfortunately, we have decided to move forward with other candidates for the Data Analyst position.",
        at,
    )


def unclear(at=T0):
    # No rule matches this (see tests/test_rules.py): it needs Claude.
    return raw(
        "Quick question", "Hi, are you open to chatting about a role on my team?", at, "pat@globex-example.com", "Pat"
    )


def classification(**overrides) -> EmailClassification:
    data = {
        "group": "opportunity",
        "signal": "none",
        "company": "Globex",
        "role": "Data Analyst",
        "summary": "A recruiter at Globex asks to chat about a Data Analyst role.",
        "confidence": 0.9,
    }
    return EmailClassification.model_validate({**data, **overrides})


def log(valid=True, error=None) -> CallLog:
    return CallLog("fake-model", 100, 40, 12, valid, error)


class FakeLlm:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls: list[dict] = []

    def classify(self, *, sender, subject, body, today):
        self.calls.append({"sender": sender, "subject": subject, "body": body, "today": today})
        return self.responses.pop(0)


def count_rows(session, model) -> int:
    return session.scalar(select(func.count()).select_from(model))


def test_already_saved_email_is_skipped(session):
    pipeline = Pipeline(session)
    email = confirmation()

    assert pipeline.process(email) is not None
    assert pipeline.process(email) is None
    assert pipeline.stats.already_saved == 1
    assert count_rows(session, Email) == 1
    assert count_rows(session, Application) == 1


def test_rules_are_tried_first_and_llm_is_not_called(session):
    llm = FakeLlm()
    saved = Pipeline(session, llm=llm).process(confirmation())

    assert llm.calls == []
    assert saved.classified_by == ClassifiedBy.RULES
    assert (saved.group, saved.signal, saved.company) == (Group.UPDATE, Signal.APPLIED, "Acme")
    assert saved.application is not None
    assert count_rows(session, LlmCall) == 0


def test_llm_fallback_saves_email_and_logs_call(session):
    llm = FakeLlm((classification(), [log()]))
    pipeline = Pipeline(session, llm=llm, today=date(2026, 9, 2))
    saved = pipeline.process(unclear())

    assert saved is not None and saved.classified_by == ClassifiedBy.LLM
    assert (saved.group, saved.company, saved.needs_review) == (Group.OPPORTUNITY, "Globex", False)
    assert pipeline.stats.by_llm == 1
    assert llm.calls[0]["sender"] == "Pat <pat@globex-example.com>"
    assert llm.calls[0]["today"] == date(2026, 9, 2)
    call = session.scalars(select(LlmCall)).one()
    assert (call.message_id, call.email_id, call.valid) == (saved.message_id, saved.id, True)
    assert (call.input_tokens, call.output_tokens, call.latency_ms) == (100, 40, 12)


def test_budget_limit_leaves_the_rest_for_later_unsaved(session):
    llm = FakeLlm((classification(), [log()]))
    pipeline = Pipeline(session, llm=llm, max_llm_emails=1)
    first, second = unclear(T0), unclear(T0 + timedelta(hours=1))

    pipeline.process(first)
    assert pipeline.process(second) is None
    assert len(llm.calls) == 1
    assert (pipeline.stats.by_llm, pipeline.stats.left_for_later) == (1, 1)
    assert session.scalars(select(Email.message_id)).all() == [first.message_id]


def test_no_llm_leaves_undecided_emails_for_later(session):
    pipeline = Pipeline(session, llm=None)
    assert pipeline.process(unclear()) is None
    assert pipeline.stats.left_for_later == 1
    assert count_rows(session, Email) == 0


def test_failed_llm_call_is_logged_and_email_not_saved(session):
    llm = FakeLlm(
        (None, [log(False, "invalid_output: group: literal_error"), log(False, "api_error: APIConnectionError")])
    )
    pipeline = Pipeline(session, llm=llm)
    email = unclear()

    assert pipeline.process(email) is None
    assert pipeline.stats.llm_failed == 1
    assert count_rows(session, Email) == 0
    calls = session.scalars(select(LlmCall).order_by(LlmCall.id)).all()
    assert [(c.valid, c.email_id, c.message_id) for c in calls] == [(False, None, email.message_id)] * 2
    assert calls[1].error == "api_error: APIConnectionError"


def test_low_confidence_sets_needs_review(session):
    llm = FakeLlm((classification(confidence=0.4), [log()]), (classification(confidence=0.6), [log()]))
    pipeline = Pipeline(session, llm=llm)

    assert pipeline.process(unclear(T0)).needs_review is True
    assert pipeline.process(unclear(T0 + timedelta(hours=1))).needs_review is False  # 0.6 is not "below"


def test_emails_are_processed_oldest_first(session):
    # Given newest first: the confirmation must still be matched before the rejection.
    stats = Pipeline(session).run([rejection(T0 + timedelta(days=7)), confirmation(T0)])

    assert stats.by_rules == 2
    app = session.scalars(select(Application)).one()
    assert app.status == Status.REJECTED
    assert app.inferred is False and app.applied_at == T0


def test_body_is_never_stored(session):
    secret = "UNIQUE-BODY-MARKER"
    email = raw("Thank you for applying to Acme", f"We received your application. {secret}")
    saved = Pipeline(session).process(email)
    stored = [str(v) for v in vars(saved).values()]
    assert not any(secret in v for v in stored)


def test_summary_line_uses_only_classified_fields():
    def email(**kw):
        return Email(group=kw.pop("group", Group.UPDATE), **kw)

    assert summary_line(email(signal=Signal.REJECTED, company="Acme", role="Data Analyst")) == (
        "Rejected: Data Analyst at Acme"
    )
    assert summary_line(email(signal=Signal.INTERVIEW, company="Acme", role=None)) == "Interview: Acme"
    assert summary_line(email(signal=Signal.NONE, group=Group.OPPORTUNITY)) == "Opportunity: unknown company"
