"""Text helpers for email bodies (standard library only)."""

import re
import unicodedata
from html.parser import HTMLParser

_SKIP = {"script", "style", "head", "title"}
_BLOCK = {
    "p", "div", "br", "tr", "li", "ul", "ol", "table", "h1", "h2", "h3", "h4", "h5", "h6",
    "blockquote", "section", "article", "header", "footer", "hr",
}  # fmt: skip


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in _SKIP:
            self._skip_depth += 1
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP:
            self._skip_depth = max(0, self._skip_depth - 1)
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    """Convert an HTML email body to readable plain text.

    Drops scripts and styles, turns block elements into line breaks, decodes entities and
    collapses whitespace. Never raises on malformed HTML.
    """
    if not html:
        return ""
    parser = _TextExtractor()
    try:
        parser.feed(html)
        parser.close()
    except Exception:  # noqa: BLE001 - malformed markup must not stop a scan
        pass
    text = "".join(parser.parts).replace("\xa0", " ")
    lines = (re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in text.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


# --- Company and role extraction -------------------------------------------------------------

_LEGAL_SUFFIXES = {
    "inc", "incorporated", "llc", "ltd", "limited", "corp", "corporation", "co", "company",
    "gmbh", "plc", "lp", "llp", "sa", "ag", "bv", "pty",
}  # fmt: skip


def normalize_text(text: str) -> str:
    """Lowercase, straighten quotes and collapse whitespace (for phrase matching)."""
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", text.lower()).strip()


def company_key(name: str | None) -> str:
    """Normalize a company name for matching: 'The Acme Co., Inc.' -> 'acme'.

    Lowercases, strips accents and punctuation, drops a leading 'the' and trailing legal suffixes.
    """
    if not name:
        return ""
    s = unicodedata.normalize("NFKD", name)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[^a-z0-9 ]+", " ", s.lower().replace("&", " and "))
    words = s.split()
    if len(words) > 1 and words[0] == "the":
        words = words[1:]
    while len(words) > 1 and words[-1] in _LEGAL_SUFFIXES:
        words.pop()
    return " ".join(words)


# Applicant-tracking systems, job boards and mail services: they send on behalf of the real company.
ATS_DOMAINS = frozenset(
    {
        "greenhouse.io", "greenhouse-mail.io", "lever.co", "myworkday.com", "myworkdayjobs.com",
        "workday.com", "icims.com", "smartrecruiters.com", "ashbyhq.com", "workable.com", "jobvite.com",
        "taleo.net", "oraclecloud.com", "successfactors.com", "successfactors.eu", "bamboohr.com",
        "breezy.hr", "recruitee.com", "jazzhr.com", "applytojob.com", "teamtailor.com", "eightfold.ai",
        "paylocity.com", "ultipro.com", "dayforce.com", "brassring.com", "hirevue.com", "rippling.com",
        "linkedin.com", "indeed.com", "indeedemail.com", "glassdoor.com", "ziprecruiter.com",
        "monster.com", "handshake.com", "joinhandshake.com", "wellfound.com", "dice.com", "simplyhired.com",
    }
)  # fmt: skip
_ATS_NAMES = {
    key
    for key in (
        "greenhouse", "lever", "workday", "icims", "smartrecruiters", "ashby", "workable", "jobvite", "taleo",
        "successfactors", "bamboohr", "linkedin", "indeed", "glassdoor", "ziprecruiter", "monster",
        "handshake", "wellfound", "dice", "hirevue", "teamtailor", "recruitee", "breezy", "jazzhr",
    )
}  # fmt: skip
_FREE_MAIL = {
    "gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "yahoo.com", "icloud.com",
    "me.com", "aol.com", "proton.me", "protonmail.com", "msn.com",
}  # fmt: skip
_GENERIC_COMPANY = {
    "us", "we", "you", "our", "team", "the team", "this", "this company", "company", "the company", "hr",
    "recruiting", "careers", "jobs", "talent", "your", "a", "an", "the", "hiring", "noreply", "no reply",
}  # fmt: skip
_SENDER_SUFFIX = re.compile(
    r"\s+(?:careers?|recruiting|recruitment|recruiters?|talent(?:\s+acquisition)?|jobs?|hr|human\s+resources|"
    r"hiring(?:\s+team)?|people(?:\s+team)?|team|notifications?|applications?|no[- ]?reply|noreply)\s*$",
    re.IGNORECASE,
)
_MULTI_TLD_SECOND = {"co", "com", "org", "net", "ac", "gov"}


def _email_domain(email: str) -> str:
    return email.rsplit("@", 1)[-1].strip().lower() if "@" in email else ""


def is_ats_sender(sender_email: str) -> bool:
    """True when the sender is an ATS, job board or similar (so its domain is not the employer)."""
    domain = _email_domain(sender_email)
    return any(domain == d or domain.endswith("." + d) for d in ATS_DOMAINS)


def _clean_company(raw: str | None) -> str | None:
    if not raw:
        return None
    name = raw.strip(" \t\r\n.,;:!-–—|\"'")
    name = re.sub(r"^(?:the)\s+", "", name, flags=re.IGNORECASE)
    for _ in range(2):  # "Acme Recruiting Team" -> "Acme"
        name = _SENDER_SUFFIX.sub("", name).strip(" .,;:!-–—|")
    name = re.sub(r"\s+via\s+.+$", "", name, flags=re.IGNORECASE).strip()
    if not name or len(name) > 60 or len(name.split()) > 6:
        return None
    lowered = name.lower()
    if lowered in _GENERIC_COMPANY or company_key(name) in _ATS_NAMES:
        return None
    if not re.search(r"[A-Za-z]", name):
        return None
    return name


_CAP = r"[A-Z0-9][\w&'’\-]*(?:\.[\w&'’\-]+)*"
_COMPANY = rf"(?P<c>{_CAP}(?:\s+{_CAP}|\s+(?:of|and|the|for)\s+{_CAP}){{0,5}})"

_COMPANY_SUBJECT_PATTERNS = [
    # First: a company right after "at" beats a capitalized phrase after "to" ("Application to Data Analyst at Globex").
    re.compile(rf"\s(?i:at)\s+(?=[A-Za-z]){_COMPANY}"),
    re.compile(
        r"(?i:application|applying|applied|apply|interest|interviewing|candidacy)\s+"
        rf"(?i:to|at|with|in)\s+(?:(?i:the)\s+)?{_COMPANY}"
    ),
    re.compile(rf"(?i:sent to|submitted to|received by)\s+{_COMPANY}"),
    re.compile(rf"(?i:update|message|news|greetings|thanks|thank you|hello)\s+(?i:from)\s+(?:(?i:the)\s+)?{_COMPANY}"),
]
_COMPANY_BODY_PATTERNS = [
    re.compile(rf"(?i:position|role|opportunity|opening)\s+(?i:at|with)\s+{_COMPANY}"),
    re.compile(
        r"(?i:thank you for|thanks for)\s+(?i:applying|your interest|your application)\s+"
        rf"(?i:to|in|at|with)\s+{_COMPANY}"
    ),
    re.compile(rf"(?i:application)\s+(?i:to|at|with)\s+{_COMPANY}"),
    re.compile(rf"(?i:joining|join)\s+{_COMPANY}"),
    re.compile(
        rf"\bThe\s+(?P<c>{_CAP}(?:\s+{_CAP}){{0,3}}?)\s+(?:Recruiting|Talent|Hiring|People|Careers|Recruitment)\b"
    ),
]  # fmt: skip


def _company_from_sender(sender_name: str, sender_email: str) -> str | None:
    ats = is_ats_sender(sender_email)
    name = (sender_name or "").strip()
    if name:
        stripped = _SENDER_SUFFIX.sub("", name).strip()
        had_suffix = stripped != name
        cleaned = _clean_company(name)
        # "Acme Careers" is clearly a company; on an ATS the display name is the employer.
        if cleaned and (had_suffix or ats):
            return cleaned
    domain = _email_domain(sender_email)
    if ats or not domain or domain in _FREE_MAIL:
        return None
    parts = domain.split(".")
    if len(parts) >= 3 and parts[-2] in _MULTI_TLD_SECOND and len(parts[-1]) == 2:
        label = parts[-3]
    elif len(parts) >= 2:
        label = parts[-2]
    else:
        return None
    return _clean_company(label.replace("-", " ").title())


def guess_company(subject: str, sender_name: str = "", sender_email: str = "", body: str = "") -> str | None:
    """Best guess at the employer's name, or None.

    Order: patterns in the subject, patterns in the start of the body, then the sender (display name,
    then domain). ATS and job-board senders (Greenhouse, LinkedIn, ...) are never treated as the company.
    """
    for pattern in _COMPANY_SUBJECT_PATTERNS:
        if m := pattern.search(subject or ""):
            if company := _clean_company(m.group("c")):
                return company
    for pattern in _COMPANY_BODY_PATTERNS:
        if m := pattern.search((body or "")[:3000]):
            if company := _clean_company(m.group("c")):
                return company
    return _company_from_sender(sender_name, sender_email)


_ROLE_WORD = r"[A-Za-z0-9/&+.'’#\-]+"
_ROLE = rf"(?P<r>[A-Za-z][A-Za-z0-9/&+.'’#\-]*(?:\s+{_ROLE_WORD}|\s+\([\w ]+\)){{0,7}}?)"
_ROLE_END = r"(?=\s+(?i:position|role|opening|job|opportunity|at|with|here)\b|\s[-–—|]\s|\s*[,.(:!|\[]|\s*$)"
_ROLE_PATTERNS = [
    re.compile(
        r"(?i:application|applying|applied|apply|interview|interviewing|interest|candidacy)\s+"
        rf"(?i:for|as)\s+(?:(?i:the|an?)\s+)?{_ROLE}{_ROLE_END}"
    ),
    re.compile(rf"(?i:position|role|job|opening)\s*(?i:of|:|title:?)\s*{_ROLE}{_ROLE_END}"),
    re.compile(rf"(?i:for|as)\s+(?i:the|an?)\s+{_ROLE}\s+(?i:position|role|opening)\b"),
]
_ROLE_AT_COMPANY = re.compile(rf"^{_ROLE}\s+(?i:at)\s+[A-Z0-9]")
_ROLE_STOP_WORDS = {"application", "update", "thank", "thanks", "your", "interview", "status", "regarding", "re"}
_GENERIC_ROLE = {"this", "the", "a", "an", "our", "position", "role", "job", "opening", "opportunity", "it"}


def _clean_role(raw: str | None) -> str | None:
    if not raw:
        return None
    role = re.sub(
        r"\s*[\(\[]?\s*(?:(?:job|req(?:uisition)?)\s*)?(?:id\s*)?[#:]?\s*[A-Za-z]{0,3}-?\d{3,}[\)\]]?\s*$",
        "",
        raw.strip(" \t\r\n.,;:!-–—|"),
        flags=re.IGNORECASE,
    ).strip(" .,;:-–—|")
    if len(role) < 3 or len(role) > 80:
        return None
    words = role.lower().split()
    if role.lower() in _GENERIC_ROLE or words[0] in _GENERIC_ROLE or any(w in _ROLE_STOP_WORDS for w in words):
        return None
    return role


def guess_role(subject: str, body: str = "") -> str | None:
    """Best guess at the job title from phrases like 'application for the X position' or 'X at Acme'."""
    for text in (subject or "", (body or "")[:3000]):
        for pattern in _ROLE_PATTERNS:
            if m := pattern.search(text):
                if role := _clean_role(m.group("r")):
                    return role
    if m := _ROLE_AT_COMPANY.search((subject or "").strip()):
        return _clean_role(m.group("r"))
    return None
