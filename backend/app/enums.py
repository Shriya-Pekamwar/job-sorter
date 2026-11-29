"""Plain string constants (stored as text in Postgres). Each class has an ALL tuple of its values."""


class Group:
    NEEDS_YOU = "needs_you"  # interview, assessment, offer
    UPDATE = "update"  # confirmation, rejection, status note
    OPPORTUNITY = "opportunity"  # a person reaching out about a role
    NOISE = "noise"  # job alerts, talent community, newsletters, hiring events
    NOT_JOB = "not_job"  # unrelated
    ALL = (NEEDS_YOU, UPDATE, OPPORTUNITY, NOISE, NOT_JOB)


class Signal:
    APPLIED = "applied"
    REJECTED = "rejected"
    INTERVIEW = "interview"
    ASSESSMENT = "assessment"
    OFFER = "offer"
    NONE = "none"
    ALL = (APPLIED, REJECTED, INTERVIEW, ASSESSMENT, OFFER, NONE)


class Status:
    WAITING = "waiting"
    IN_PROGRESS = "in_progress"
    OFFER = "offer"
    REJECTED = "rejected"  # final
    WITHDRAWN = "withdrawn"  # final
    PROBABLY_GHOSTED = "probably_ghosted"
    ALL = (WAITING, IN_PROGRESS, OFFER, REJECTED, WITHDRAWN, PROBABLY_GHOSTED)


class ClassifiedBy:
    RULES = "rules"
    LLM = "llm"
    USER = "user"  # set or corrected by the user
    ALL = (RULES, LLM, USER)
