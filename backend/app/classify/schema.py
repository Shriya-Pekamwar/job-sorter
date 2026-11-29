"""The structure Claude must return. Its JSON schema is the input_schema of the forced tool call."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator

# Literals (not Enums) keep the JSON schema flat: plain {"enum": [...]} with no $ref/$defs.
# tests/test_llm.py checks these stay in sync with Group.ALL and Signal.ALL in app/enums.py.
GroupLiteral = Literal["needs_you", "update", "opportunity", "noise", "not_job"]
SignalLiteral = Literal["applied", "rejected", "interview", "assessment", "offer", "none"]


class EmailClassification(BaseModel):
    group: GroupLiteral = Field(description="Which kind of email this is.")
    signal: SignalLiteral = Field(description="What the email says about the user's application.")
    company: str | None = Field(
        default=None,
        description="The employer the email is about. Never a job board or ATS. null if unknown.",
    )
    role: str | None = Field(default=None, description="The job title, if the email names one.")
    deadline: date | None = Field(default=None, description="Date (YYYY-MM-DD) by which the user must act, if any.")
    action_link: str | None = Field(
        default=None,
        description="The http(s) link the user must open to act (assessment, scheduling), if any.",
    )
    summary: str = Field(max_length=160, description="One plain sentence, at most 160 characters.")
    confidence: float = Field(ge=0, le=1, description="How sure you are, from 0 to 1.")

    @field_validator("action_link")
    @classmethod
    def _only_web_links(cls, value: str | None) -> str | None:
        # The email is untrusted: never pass through javascript:, file:, data: or similar.
        if value is None:
            return None
        value = value.strip()
        return value if value.lower().startswith(("http://", "https://")) else None
