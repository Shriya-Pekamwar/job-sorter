import pytest

from app.classify.text import company_key, guess_company, guess_role, is_ats_sender, normalize_text


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Acme", "ACME, Inc."),
        ("The Acme Company", "acme"),
        ("Acme Corp.", "Acme Corporation"),
        ("Café Müller GmbH", "Cafe Muller"),
    ],
)
def test_company_key_treats_variants_as_equal(a, b):
    assert company_key(a) == company_key(b)


def test_company_key_values():
    assert company_key("AT&T Inc.") == "at and t"
    assert company_key("  ") == ""
    assert company_key(None) == ""
    assert company_key("Co") == "co"  # a name that is only a suffix is kept
    assert company_key("Acme") != company_key("Acme Labs")


def test_normalize_text():
    assert normalize_text("  It’s   A\nTEST ") == "it's a test"


@pytest.mark.parametrize(
    ("email", "expected"),
    [
        ("no-reply@greenhouse.io", True),
        ("no-reply@us.greenhouse-mail.io", True),
        ("jobs-noreply@linkedin.com", True),
        ("x@mail.myworkday.com", True),
        ("careers@acme-example.com", False),
        ("x@notlinkedin.com", False),
        ("", False),
    ],
)
def test_is_ats_sender(email, expected):
    assert is_ats_sender(email) is expected


@pytest.mark.parametrize(
    ("subject", "name", "email", "body", "expected"),
    [
        ("Thank you for applying to Acme Corp", "", "x@greenhouse.io", "", "Acme Corp"),
        ("Your application was sent to Globex", "LinkedIn", "jobs-noreply@linkedin.com", "", "Globex"),
        ("Data Analyst at Hooli", "", "x@lever.co", "", "Hooli"),
        ("Application to Data Analyst at Globex", "", "noreply@myworkday.com", "", "Globex"),
        ("Update from Initech", "", "x@icims.com", "", "Initech"),
        ("Update on your application", "Initech", "no-reply@greenhouse.io", "", "Initech"),
        ("Update on your application", "Acme Recruiting Team", "x@mail.acme-example.com", "", "Acme"),
        ("Update on your application", "Acme via Greenhouse", "x@greenhouse.io", "", "Acme"),
        ("Update on your application", "Jane Doe", "jane@umbrella-example.com", "", "Umbrella Example"),
        ("Update on your application", "Jane Doe", "jane@bigco.co.uk", "", "Bigco"),
        (
            "Application received",
            "",
            "x@gmail.com",
            "Thank you for applying for the Analyst role at Acme Labs. We",
            "Acme Labs",
        ),
        ("Application received", "", "x@gmail.com", "Best,\nThe Globex Recruiting Team", "Globex"),
    ],
)
def test_guess_company(subject, name, email, body, expected):
    assert guess_company(subject, name, email, body) == expected


@pytest.mark.parametrize(
    ("subject", "name", "email"),
    [
        ("Update on your application", "LinkedIn", "jobs-noreply@linkedin.com"),
        ("Update on your application", "Greenhouse", "no-reply@greenhouse.io"),
        ("Update on your application", "Jane Doe", "jane@gmail.com"),
        ("Update", "", ""),
    ],
)
def test_guess_company_ignores_ats_and_free_mail(subject, name, email):
    assert guess_company(subject, name, email, "") is None


@pytest.mark.parametrize(
    ("subject", "body", "expected"),
    [
        ("Your application for Senior Software Engineer (R-12345)", "", "Senior Software Engineer"),
        ("Thank you for applying for the Data Analyst position at Acme", "", "Data Analyst"),
        ("Data Analyst at Hooli", "", "Data Analyst"),
        ("Application update", "Position: Product Manager, Growth", "Product Manager"),
        ("Hello", "We reviewed your application for the Marketing Intern role. Thanks", "Marketing Intern"),
        ("Hello", "You applied as a Backend Engineer - Payments (Req #48213) at Acme", "Backend Engineer"),
        ("Application", "", None),
        ("Your application at Acme", "", None),
        ("Thank you for applying", "Thanks for your interest in this position.", None),
        ("", "", None),
    ],
)
def test_guess_role(subject, body, expected):
    assert guess_role(subject, body) == expected
