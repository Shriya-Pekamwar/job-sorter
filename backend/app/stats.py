"""Summary queries for the "Your job search" view."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.enums import Group, Status
from app.models import Application, Email, LlmCall

NEEDS_YOU_DAYS = 30
CLOSED = (Status.REJECTED, Status.WITHDRAWN)
IN_PLAY = (Status.WAITING, Status.IN_PROGRESS)


@dataclass
class Summary:
    status_counts: dict[str, int]
    total_applications: int
    noise_count: int
    needs_review_count: int
    needs_you: list[Email] = field(default_factory=list)  # newest first
    in_play: list[Application] = field(default_factory=list)
    rejected: list[Application] = field(default_factory=list)
    llm_calls: int = 0
    llm_input_tokens: int = 0
    llm_output_tokens: int = 0
    llm_cost_usd: float = 0.0


def build_summary(
    session: Session,
    now: datetime | None = None,
    input_usd_per_mtok: float | None = None,
    output_usd_per_mtok: float | None = None,
) -> Summary:
    """Counts and lists for the overview. Prices default to the configured per-million-token prices."""
    settings = get_settings()
    now = now or datetime.now(UTC)
    in_price = settings.llm_input_usd_per_mtok if input_usd_per_mtok is None else input_usd_per_mtok
    out_price = settings.llm_output_usd_per_mtok if output_usd_per_mtok is None else output_usd_per_mtok

    counts = dict.fromkeys(Status.ALL, 0)
    for status, n in session.execute(select(Application.status, func.count()).group_by(Application.status)):
        counts[status] = n

    def count_emails(*where) -> int:
        return session.scalar(select(func.count()).select_from(Email).where(*where)) or 0

    needs_you = session.scalars(
        select(Email)
        .outerjoin(Application, Email.application_id == Application.id)
        .where(
            Email.group == Group.NEEDS_YOU,
            Email.received_at >= now - timedelta(days=NEEDS_YOU_DAYS),
            or_(Email.application_id.is_(None), Application.status.not_in(CLOSED)),
        )
        .order_by(Email.received_at.desc())
    ).all()

    calls, tokens_in, tokens_out = session.execute(
        select(
            func.count(LlmCall.id),
            func.coalesce(func.sum(LlmCall.input_tokens), 0),
            func.coalesce(func.sum(LlmCall.output_tokens), 0),
        )
    ).one()

    return Summary(
        status_counts=counts,
        total_applications=sum(counts.values()),
        noise_count=count_emails(Email.group == Group.NOISE),
        needs_review_count=count_emails(Email.needs_review.is_(True)),
        needs_you=list(needs_you),
        in_play=list(
            session.scalars(
                select(Application).where(Application.status.in_(IN_PLAY)).order_by(Application.last_activity_at.desc())
            )
        ),
        rejected=list(
            session.scalars(
                select(Application)
                .where(Application.status == Status.REJECTED)
                .order_by(Application.last_activity_at.desc())
            )
        ),
        llm_calls=calls,
        llm_input_tokens=tokens_in,
        llm_output_tokens=tokens_out,
        llm_cost_usd=(tokens_in * in_price + tokens_out * out_price) / 1_000_000,
    )
