from datetime import UTC, datetime

import pytest

from app.classify.rules import RuleResult, classify_rules
from app.enums import Group, Signal
from app.sources.imap import RawEmail


def make(subject="", body="", sender_email="careers@acme-example.com", sender_name="Acme Careers") -> RawEmail:
    return RawEmail(
        message_id="<t@example.com>",
        sender_name=sender_name,
        sender_email=sender_email,
        subject=subject,
        received_at=datetime(2026, 9, 1, tzinfo=UTC),
        body=body,
    )


def classify(*args, **kwargs) -> RuleResult | None:
    return classify_rules(make(*args, **kwargs))


# --- rejection ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        "We regret to inform you that we will not be moving forward with your application.",
        "Unfortunately, we have decided to move forward with other candidates.",
        "After careful review, we've decided to pursue other candidates whose experience more closely matches.",
        "Thank you for your time. We are unable to move forward with your candidacy at this time.",
        "Your application was not selected for further consideration.",
        "The position has been filled.",
        "We won't be moving forward with your application.",
        "We will not be proceeding with your application.",
    ],
)
def test_rejection_phrases(body):
    r = classify("Update on your application", body)
    assert r is not None
    assert (r.group, r.signal, r.rule) == (Group.UPDATE, Signal.REJECTED, "rejection")


def test_rejection_beats_thank_you_for_applying():
    r = classify(
        "Your application to Acme",
        "Thank you for applying to Acme. We appreciate your interest. Unfortunately, we have decided to "
        "move forward with other candidates for the Data Analyst position.",
    )
    assert r is not None
    assert r.signal == Signal.REJECTED
    assert r.group == Group.UPDATE
    assert r.company == "Acme"
    assert r.role == "Data Analyst"


def test_rejection_in_subject_beats_thank_you_in_body():
    r = classify("We will not be moving forward with your application", "Thank you for applying to Acme.")
    assert r is not None and r.signal == Signal.REJECTED


def test_rejection_beats_interview_words():
    r = classify("Application update", "Thanks for interviewing with us. We will not be moving forward with you.")
    assert r is not None and r.signal == Signal.REJECTED


def test_hedged_rejection_in_confirmation_boilerplate_is_not_a_rejection():
    r = classify(
        "Thank you for applying",
        "We received your application. If we decide not to move forward with other candidates or if we are "
        "unable to move forward, we will let you know.",
    )
    assert r is not None and r.signal == Signal.APPLIED


# --- offer ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        "Congratulations! We are pleased to offer you the position of Data Analyst.",
        "We are excited to extend an offer of employment to you.",
        "Please find your offer letter attached.",
        "I'm delighted to offer you the role.",
    ],
)
def test_offer_phrases(body):
    r = classify("Your offer from Acme", body)
    assert r is not None
    assert (r.group, r.signal, r.rule) == (Group.NEEDS_YOU, Signal.OFFER, "offer")


def test_offer_is_not_triggered_by_marketing_word():
    assert classify("Special offer inside", "Get 20% off our special offers this week.") is None


# --- assessment -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        "Please complete the online assessment within 5 days.",
        "As the next step, take our coding challenge.",
        "Attached is a take-home assignment for the role.",
        "We would like to invite you to complete an assessment.",
    ],
)
def test_assessment_phrases(body):
    r = classify("Next steps", body)
    assert r is not None
    assert (r.group, r.signal, r.rule) == (Group.NEEDS_YOU, Signal.ASSESSMENT, "assessment")


def test_assessment_from_test_platform_sender():
    r = classify("You have been invited", "Open the link.", sender_email="no-reply@hackerrank.com", sender_name="")
    assert r is not None and r.signal == Signal.ASSESSMENT


def test_platform_marketing_without_assessment_subject_is_not_assessment():
    assert classify("Our spring product update", "Hello.", sender_email="news@hackerrank.com", sender_name="") is None


# --- interview ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        "We would like to schedule an interview with you next week.",
        "I'd like to invite you to a video interview.",
        "Your interview is scheduled for Tuesday at 10am.",
        "Please select a time that works for you.",
        "Book a time here: https://calendly.com/recruiter-example/30min",
        "We'd love to speak with you about the role.",
    ],
)
def test_interview_phrases(body):
    r = classify("Next steps with Acme", body)
    assert r is not None
    assert (r.group, r.signal, r.rule) == (Group.NEEDS_YOU, Signal.INTERVIEW, "interview")


def test_interview_beats_thank_you_for_applying():
    r = classify(
        "Interview invitation - Data Analyst",
        "Thank you for applying to Acme. We would like to schedule an interview.",
    )
    assert r is not None and r.signal == Signal.INTERVIEW


def test_hedged_interview_in_confirmation_is_just_a_confirmation():
    r = classify(
        "Thank you for applying to Acme",
        "We received your application. If your qualifications match, we may contact you to schedule an interview.",
    )
    assert r is not None
    assert (r.group, r.signal) == (Group.UPDATE, Signal.APPLIED)


# --- confirmation ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("subject", "body"),
    [
        ("Thank you for applying to Acme", ""),
        ("Application received", "We have received your application for the Data Analyst role."),
        ("Thanks for applying!", "Your application has been submitted."),
        ("Your application was sent to Acme", ""),
        ("Confirmation", "We received your application and will review it."),
    ],
)
def test_confirmation_phrases(subject, body):
    r = classify(subject, body)
    assert r is not None
    assert (r.group, r.signal, r.rule) == (Group.UPDATE, Signal.APPLIED, "confirmation")


# --- noise ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "subject",
    [
        "Job alert: Data Analyst in Boston",
        "Data Analyst: Acme and 9 more new jobs",
        "Jobs for you this week",
        "Join our talent community",
        "Acme Careers Newsletter - September",
        "Register for our virtual hiring event",
        "Career fair this Thursday",
    ],
)
def test_noise_subjects(subject):
    r = classify(subject, "Some text about jobs and applying.")
    assert r is not None
    assert (r.group, r.signal) == (Group.NOISE, Signal.NONE)


def test_noise_sender():
    r = classify("Data Analyst", "Top picks.", sender_email="jobalerts-noreply@linkedin.example", sender_name="")
    assert r is not None and r.group == Group.NOISE


def test_generic_alerts_sender_outside_job_boards_is_undecided():
    # A bank's alerts@ is not job noise: the rules stay out of it and Claude decides.
    assert classify("Your credit card application", "Your card ships soon.", sender_email="alerts@bank.example") is None
    assert classify("Saturday open day", "See you there.", sender_email="events@museum.example") is None


@pytest.mark.parametrize("sender_email", ["alert@indeed.com", "alerts@ziprecruiter.com", "events@glassdoor.com"])
def test_generic_alerts_sender_at_job_board_is_noise(sender_email):
    r = classify("Data Analyst", "Top picks.", sender_email=sender_email, sender_name="")
    assert r is not None and (r.group, r.signal) == (Group.NOISE, Signal.NONE)


def test_noise_footer_phrase_only_when_nothing_else_matches():
    r = classify("Roles at Acme", "Some picks. You are receiving this job alert because you signed up.")
    assert r is not None and (r.group, r.rule) == (Group.NOISE, "noise_weak")


def test_confirmation_with_alert_footer_is_still_a_confirmation():
    r = classify(
        "Thank you for applying",
        "We received your application. Manage your job alerts in settings.",
    )
    assert r is not None and r.signal == Signal.APPLIED


def test_rejection_beats_noise_subject():
    r = classify("Newsletter: update on your application", "We will not be moving forward with your application.")
    assert r is not None and r.signal == Signal.REJECTED


def test_noise_has_no_company_or_role():
    r = classify("Job alert: Data Analyst at Acme", "")
    assert r is not None and r.company is None and r.role is None


# --- unsure -> None -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("subject", "body"),
    [
        ("Update on your application", "There is an update. Please log in to the portal to see your status."),
        ("Quick question", "Hi, are you open to chatting about a role on my team?"),
        ("Your order has shipped", "Your package is on its way."),
        ("", ""),
    ],
)
def test_unsure_returns_none(subject, body):
    assert classify(subject, body) is None


# --- company and role on results ------------------------------------------------------------


def test_result_carries_company_and_role():
    r = classify(
        "Thank you for applying to Initech",
        "We received your application for the Business Analyst position.",
        sender_email="no-reply@us.greenhouse-mail.io",
        sender_name="Initech",
    )
    assert r is not None
    assert (r.company, r.role) == ("Initech", "Business Analyst")


def test_ats_sender_is_not_the_company():
    r = classify(
        "Update on your application",
        "We will not be moving forward with your application.",
        sender_email="jobs-noreply@linkedin.com",
        sender_name="LinkedIn",
    )
    assert r is not None and r.company is None


def test_case_and_curly_quotes_do_not_matter():
    r = classify("UPDATE", "WE REGRET TO INFORM YOU that we won’t be moving forward with your application.")
    assert r is not None and r.signal == Signal.REJECTED


def test_rule_result_is_immutable():
    r = classify("Thank you for applying", "")
    with pytest.raises(AttributeError):
        r.group = "x"  # type: ignore[misc]
