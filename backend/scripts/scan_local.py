"""Scan the inbox and print your job search: python -m scripts.scan_local --since 2026-09-01"""

import argparse
from datetime import UTC, date, datetime, timedelta

from rich.console import Console
from rich.table import Table

from app.classify.llm import LlmClassifier
from app.config import get_settings
from app.db import session_scope
from app.matching import mark_ghosted
from app.pipeline import Pipeline, summary_line
from app.sources.imap import fetch_job_emails
from app.stats import build_summary


def _day(value: datetime | None) -> str:
    return f"{value:%Y-%m-%d}" if value else "-"


def main() -> None:
    settings = get_settings()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since", type=date.fromisoformat, default=date.today() - timedelta(days=90))
    parser.add_argument("--no-llm", action="store_true", help="rules only; undecided emails wait for a later scan")
    parser.add_argument("--max-llm", type=int, default=settings.llm_max_emails_per_scan)
    args = parser.parse_args()
    console = Console()

    llm = None
    if not args.no_llm:
        if settings.anthropic_api_key.get_secret_value():
            llm = LlmClassifier()
        else:
            console.print("[yellow]ANTHROPIC_API_KEY is not set: running with rules only.[/yellow]")

    console.print(f"Fetching job emails since {args.since} ...")
    emails = fetch_job_emails(args.since)

    with session_scope() as session:
        pipeline = Pipeline(session, llm=llm, max_llm_emails=args.max_llm)
        stats = pipeline.run(emails)  # oldest first
        now = datetime.now(UTC)
        ghosted = mark_ghosted(session, now=now, days=settings.ghost_days)
        summary = build_summary(session, now=now)

        overview = Table(title="Your job search")
        overview.add_column("")
        overview.add_column("Count", justify="right")
        overview.add_row("Applications", str(summary.total_applications))
        for status, n in summary.status_counts.items():
            overview.add_row(f"  {status.replace('_', ' ')}", str(n))
        overview.add_row("Noise emails", str(summary.noise_count))
        overview.add_row("Emails to review", str(summary.needs_review_count))
        console.print(overview)

        needs = Table(title="Needs you (last 30 days)")
        for col in ("Date", "What", "Review?"):
            needs.add_column(col)
        for e in summary.needs_you:
            needs.add_row(_day(e.received_at), summary_line(e), "yes" if e.needs_review else "")
        console.print(needs)

        in_play = Table(title="Still in play")
        for col in ("Company", "Role", "Status", "Applied", "Last activity"):
            in_play.add_column(col)
        for a in summary.in_play:
            in_play.add_row(a.company, a.role or "-", a.status, _day(a.applied_at), _day(a.last_activity_at))
        console.print(in_play)

        rejected = Table(title="Rejected")
        for col in ("Company", "Role", "Date"):
            rejected.add_column(col)
        for a in summary.rejected:
            rejected.add_row(a.company, a.role or "-", _day(a.last_activity_at))
        console.print(rejected)

        console.print(
            f"Scan: {stats.fetched} fetched, {stats.already_saved} already saved, {stats.by_rules} by rules, "
            f"{stats.by_llm} by Claude, {stats.left_for_later} left for later, {stats.llm_failed} Claude failures, "
            f"{ghosted} newly marked probably ghosted"
        )
        console.print(
            f"Claude usage (all time): {summary.llm_calls} calls, {summary.llm_input_tokens} input / "
            f"{summary.llm_output_tokens} output tokens, about ${summary.llm_cost_usd:.4f}"
        )


if __name__ == "__main__":
    main()
