"""Rule-based classifier: free and instant. Returns None when unsure (the LLM decides those).

Rules are checked in priority order, and the first match wins:

    1. rejection      "we will not be moving forward"   (wins over "thank you for applying")
    2. noise (strong) job alerts, newsletters, talent communities, events (subject or sender only)
    3. offer          "pleased to offer you the position"
    4. assessment     "complete the online assessment", HackerRank/Codility senders
    5. interview      "we'd like to schedule an interview"
    6. confirmation   "thank you for applying", "we received your application"
    7. noise (weak)   footer phrases such as "manage your job alerts"

Hedged sentences ("if we decide to move forward", "we may contact you for an interview") are ignored
for rejection, offer, assessment and interview, because confirmation boilerplate is full of them.
Email content is untrusted data: this module only reads it, it never acts on it.
"""

import re
from dataclasses import dataclass

from app.classify.text import guess_company, guess_role, is_ats_sender, normalize_text
from app.enums import Group, Signal
from app.sources.imap import RawEmail

BODY_LIMIT = 8000  # characters of body inspected; phrases that matter are near the top


@dataclass(frozen=True)
class RuleResult:
    group: str
    signal: str
    rule: str  # which rule fired, for logs and tests (never the email content)
    company: str | None = None
    role: str | None = None


def _compile(patterns: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile("|".join(f"(?:{p})" for p in patterns))


# All phrase lists are matched against normalize_text() output: lowercase, straight quotes.

REJECTION = _compile((
    r"we regret to inform you",
    r"regret to (?:let you know|advise)",
    r"unfortunately,? (?:we|the company|the team) (?:have decided|will not|won't|are not|are unable to|cannot|can't|did not|have chosen|will be moving forward with other)",
    r"(?:will|would|do|does|can|could) not be (?:moving forward|going forward|proceeding)",
    r"(?:won't|wont|will not|are not|aren't|unable to|cannot|can't) (?:be )?(?:moving|proceed(?:ing)?|go(?:ing)?|move) (?:forward|further) with (?:your|you)",
    r"(?:decided|chosen|elected) (?:not )?to (?:move|go|proceed|pursue|continue) (?:forward )?(?:with )?(?:other|another|different) (?:candidates?|applicants?)",
    r"(?:move|moving|moved|go|going|proceed|proceeding) forward with (?:other|another|different) (?:candidates?|applicants?)",
    r"(?:decided|chosen|elected) not to (?:move forward|proceed|continue|pursue)",
    r"pursu(?:e|ing) (?:other|another|different) (?:candidates?|applicants?)",
    r"not (?:been )?selected (?:for|to)",
    r"have not been selected",
    r"(?:was|were) not selected",
    r"(?:position|role|opening) (?:has been|was|is now) (?:filled|closed|put on hold|cancell?ed)",
    r"filled the (?:position|role)",
    r"unable to (?:offer you|extend (?:you )?an offer|move forward)",
    r"does not (?:match|meet) (?:our|the) (?:current )?(?:needs|requirements)",
))  # fmt: skip

OFFER = _compile((
    r"(?:pleased|excited|happy|delighted|thrilled|glad|proud) to (?:offer|extend)",
    r"(?:extend|extending|extended) (?:you |to you )?(?:an |the |a )?(?:formal |verbal |written )?offer",
    r"offer of employment",
    r"(?:formal|official|verbal|written|job|employment) offer\b",
    r"offer letter",
    r"offer you the (?:position|role|job)",
))  # fmt: skip

ASSESSMENT = _compile((
    r"(?:online|technical|coding|skills?|pre-?employment|cognitive|aptitude|personality|written|virtual) (?:assessment|test|challenge|exercise)",
    r"coding (?:challenge|test|exercise|assignment)",
    r"take[- ]home (?:assignment|exercise|test|challenge|project)",
    r"(?:complete|take|start|begin) (?:the |an |your |a |this )?(?:following )?(?:assessment|test|challenge|assignment)",
    r"assessment (?:link|invitation|invite)",
    r"(?:invited|invite you) to (?:complete|take) (?:an? |the )?(?:assessment|test|challenge)",
    r"(?:hackerrank|codility|codesignal|testgorilla|vervoe|criteria corp)",
    r"case study",
))  # fmt: skip

INTERVIEW = _compile((
    r"(?:schedule|scheduling|arrange|set up|book|booking) (?:an? |your |the |a |some )?(?:first |initial |next |final )?(?:(?:phone|video|virtual|technical|onsite|on-site|final) )?(?:interview|screen|screening)",
    r"(?:invite|inviting|like to invite) you to (?:an? |the )?(?:(?:phone|video|virtual|technical|onsite|on-site|final|first|next) )*(?:interview|round|screen)",
    r"(?:like|love|want|wish) to (?:interview|speak with|talk (?:to|with)|chat with|meet) you",
    r"interview (?:invitation|invite|request|confirmation|details|schedule)",
    r"invitation to (?:an )?interview",
    r"your (?:\w+ )?interview (?:is|has been|was) (?:scheduled|confirmed|booked|set)",
    r"(?:phone|video|virtual|technical|onsite|on-site|panel|final) (?:interview|screen)\b",
    r"(?:next|second|third|final) round",
    r"select a time",
    r"(?:calendly\.com|goodtime\.io|cal\.com|hirevue\.com)",
))  # fmt: skip

CONFIRMATION = _compile((
    r"(?:thank you|thanks) for (?:applying|submitting your application|your application)",
    r"we(?:'ve| have)? received your application",
    r"(?:we(?:'ve| have)) (?:successfully )?received your",
    r"application (?:received|confirmation|submitted)",
    r"your application (?:has been|was|is) (?:successfully )?(?:received|submitted|sent|complete)",
    r"successfully (?:submitted|applied)",
    r"(?:thank you|thanks) for (?:your )?(?:interest|applying) (?:in|to|for) (?:the |our )?(?:[\w ,&/-]{0,60})(?:position|role|opportunity)",
))  # fmt: skip

NOISE_SUBJECT = _compile((
    r"job alerts?",
    r"\bnew jobs?\b",
    r"jobs? (?:for you|you may|you might|matching|similar|near|in )",
    r"recommended (?:jobs?|for you)",
    r"\d+ (?:new |more )?jobs?\b",
    r"\bis hiring\b",
    r"talent (?:community|network|pool)",
    r"(?:join|joined|joining) our .{0,30}(?:community|network|talent)",
    r"newsletter",
    r"\bwebinar\b",
    r"career (?:fair|event|tips|advice)",
    r"(?:hiring|recruiting|networking|open house|virtual) event",
    r"job fair",
    r"weekly (?:digest|roundup|jobs)",
    r"top jobs",
    r"be the first to apply",
))  # fmt: skip

NOISE_SENDER = re.compile(
    r"^(?:job-?alerts?|jobalert|newsletters?|digest|marketing|jobs-listings|recommendations?)\b",
)
# Banks, airlines and shops also send from alerts@ and events@, so these prefixes alone mean noise
# only from a job board or ATS. Elsewhere the subject rules or Claude decide.
GENERIC_NOISE_SENDER = re.compile(r"^(?:alerts?|events?)\b")
ASSESSMENT_SENDER_DOMAINS = ("hackerrank.com", "codility.com", "codesignal.com", "testgorilla.com", "vervoe.com")
ASSESSMENT_SUBJECT = re.compile(r"assessment|challenge|test|invit|exercise")

NOISE_BODY = _compile((
    r"you(?:'re| are) receiving this (?:job )?(?:alert|newsletter)",
    r"(?:manage|edit|update|unsubscribe from|turn off) (?:your |these |this )?(?:job )?alerts?",
    r"(?:you|you've) (?:signed up|subscribed|joined) (?:for|to) (?:our |this )?(?:job alerts?|newsletter|talent community)",
    r"join our talent (?:community|network|pool)",
))  # fmt: skip

_HEDGE = re.compile(r"\b(?:if|should|may|might|whether|in case|in the event|unless)\b")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")


def _assertive(text: str) -> str:
    """Drop sentences containing hedges ("if", "may", "should"...), keeping only firm statements."""
    return " ".join(s for s in _SENTENCE_SPLIT.split(text) if not _HEDGE.search(s))


def _result(email: RawEmail, group: str, signal: str, rule: str) -> RuleResult:
    company = role = None
    if group != Group.NOISE:
        company = guess_company(email.subject, email.sender_name, email.sender_email, email.body)
        role = guess_role(email.subject, email.body)
    return RuleResult(group=group, signal=signal, rule=rule, company=company, role=role)


def classify_rules(email: RawEmail) -> RuleResult | None:
    """Classify with phrase and sender rules, or return None when no rule is confident."""
    subject = normalize_text(email.subject)
    body = normalize_text(email.body[:BODY_LIMIT])
    sender_local, _, sender_domain = email.sender_email.lower().partition("@")
    firm = f"{subject}. {_assertive(body)}"  # subject is never hedged; the body is filtered
    full = f"{subject}. {body}"

    if REJECTION.search(firm):
        return _result(email, Group.UPDATE, Signal.REJECTED, "rejection")

    noise_sender = NOISE_SENDER.match(sender_local) or (
        GENERIC_NOISE_SENDER.match(sender_local) and is_ats_sender(email.sender_email)
    )
    if NOISE_SUBJECT.search(subject) or noise_sender:
        return _result(email, Group.NOISE, Signal.NONE, "noise_strong")

    if OFFER.search(firm):
        return _result(email, Group.NEEDS_YOU, Signal.OFFER, "offer")

    assessment_sender = any(sender_domain == d or sender_domain.endswith("." + d) for d in ASSESSMENT_SENDER_DOMAINS)
    if ASSESSMENT.search(firm) or (assessment_sender and ASSESSMENT_SUBJECT.search(subject)):
        return _result(email, Group.NEEDS_YOU, Signal.ASSESSMENT, "assessment")

    if INTERVIEW.search(firm):
        return _result(email, Group.NEEDS_YOU, Signal.INTERVIEW, "interview")

    if CONFIRMATION.search(full):
        return _result(email, Group.UPDATE, Signal.APPLIED, "confirmation")

    if NOISE_BODY.search(full):
        return _result(email, Group.NOISE, Signal.NONE, "noise_weak")

    return None
