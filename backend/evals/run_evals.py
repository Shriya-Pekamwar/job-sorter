"""Evaluate the classifiers against the labeled dataset (evals/dataset.jsonl).

    uv run python -m evals.run_evals            # rules only, no network
    uv run python -m evals.run_evals --llm      # undecided emails go to Claude

Each email is tried with the rules first; only if they return None (and --llm is set) is Claude
called. Exit code 1 if rule accuracy is below --min-rule-accuracy.

Only ids are printed, never email bodies. The anthropic client is imported only with --llm.
"""

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.classify.rules import classify_rules
from app.enums import Group
from app.sources.imap import RawEmail

DEFAULT_DATASET = Path(__file__).parent / "dataset.jsonl"
RECEIVED_AT = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)  # fixed so runs are reproducible
REQUIRED_FIELDS = ("id", "sender", "subject", "body", "expected_group", "expected_signal")
_NAME_ADDR = re.compile(r"^\s*(.*?)\s*<([^<>]+)>\s*$")

RULES, LLM, UNDECIDED = "rules", "llm", "undecided"


@dataclass(frozen=True)
class Outcome:
    id: str
    expected: tuple[str, str]  # (group, signal)
    got: tuple[str, str] | None  # None = undecided
    source: str  # rules | llm | undecided

    @property
    def correct(self) -> bool:
        return self.got == self.expected


def load_dataset(path: Path) -> list[dict]:
    rows = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        row = json.loads(line)
        missing = [f for f in REQUIRED_FIELDS if f not in row]
        if missing:
            raise ValueError(f"{path}:{line_no}: missing fields {missing}")
        rows.append(row)
    return rows


def parse_sender(sender: str) -> tuple[str, str]:
    """'Name <addr>' -> (name, addr); a bare address -> ('', addr). Address is lowercased like the IMAP reader."""
    match = _NAME_ADDR.match(sender)
    if match:
        return match.group(1).strip('"').strip(), match.group(2).strip().lower()
    return "", sender.strip().lower()


def to_raw_email(row: dict) -> RawEmail:
    name, address = parse_sender(row["sender"])
    return RawEmail(
        message_id=f"<eval-{row['id']}@local>",
        sender_name=name,
        sender_email=address,
        subject=row["subject"],
        received_at=RECEIVED_AT,
        body=row["body"],
    )


def make_llm():
    """Build the Claude classifier. Imported here so a rules-only run never loads anthropic."""
    from app.classify.llm import LlmClassifier

    return LlmClassifier()


def evaluate(rows: list[dict], llm=None) -> tuple[list[Outcome], Counter]:
    """Returns one Outcome per row and LLM usage totals (emails, calls, input/output tokens)."""
    outcomes: list[Outcome] = []
    usage: Counter = Counter()
    for row in rows:
        expected = (row["expected_group"], row["expected_signal"])
        rule = classify_rules(to_raw_email(row))
        if rule is not None:
            outcomes.append(Outcome(row["id"], expected, (rule.group, rule.signal), RULES))
            continue
        if llm is None:
            outcomes.append(Outcome(row["id"], expected, None, UNDECIDED))
            continue
        result, logs = llm.classify(
            sender=row["sender"], subject=row["subject"], body=row["body"], today=RECEIVED_AT.date()
        )
        usage["emails"] += 1
        usage["calls"] += len(logs)
        usage["input_tokens"] += sum(log.input_tokens for log in logs)
        usage["output_tokens"] += sum(log.output_tokens for log in logs)
        if result is None:  # invalid output twice: counts as undecided
            outcomes.append(Outcome(row["id"], expected, None, UNDECIDED))
        else:
            outcomes.append(Outcome(row["id"], expected, (result.group, result.signal), LLM))
    return outcomes, usage


def rule_accuracy(outcomes: list[Outcome]) -> float | None:
    decided = [o for o in outcomes if o.source == RULES]
    return sum(o.correct for o in decided) / len(decided) if decided else None


def _pct(numerator: int, denominator: int) -> str:
    return f"{numerator}/{denominator} ({numerator / denominator:.1%})" if denominator else "n/a"


def report(outcomes: list[Outcome], usage: Counter, llm_enabled: bool) -> None:
    total = len(outcomes)
    by_rules = [o for o in outcomes if o.source == RULES]
    by_llm = [o for o in outcomes if o.source == LLM]
    undecided = [o for o in outcomes if o.source == UNDECIDED]

    print(f"Emails:            {total}")
    print(f"Rule coverage:     {_pct(len(by_rules), total)}")
    print(f"Rule accuracy:     {_pct(sum(o.correct for o in by_rules), len(by_rules))}")
    if llm_enabled:
        print(f"LLM decided:       {len(by_llm)}  accuracy {_pct(sum(o.correct for o in by_llm), len(by_llm))}")
        print(
            f"LLM usage:         {usage['calls']} calls for {usage['emails']} emails, "
            f"{usage['input_tokens']} in / {usage['output_tokens']} out tokens"
        )
    print(f"Undecided:         {len(undecided)}")
    print(f"Overall accuracy:  {_pct(sum(o.correct for o in outcomes), total)}  (undecided counts as wrong)")

    print("\nRecall per expected group (group correct; undecided is a miss):")
    for group in Group.ALL:
        members = [o for o in outcomes if o.expected[0] == group]
        if members:
            hits = sum(o.got is not None and o.got[0] == group for o in members)
            print(f"  {group:<12} {_pct(hits, len(members))}")

    mistakes = [o for o in outcomes if not o.correct]
    print(f"\nMistakes ({len(mistakes)}):")
    for o in mistakes:
        got = f"({o.got[0]}, {o.got[1]})" if o.got else "undecided"
        print(f"  [{o.source}] {o.id}: expected ({o.expected[0]}, {o.expected[1]}), got {got}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate the classifiers on the labeled dataset.")
    parser.add_argument(
        "--dataset", type=Path, default=DEFAULT_DATASET, help="JSONL file (default: evals/dataset.jsonl)"
    )
    parser.add_argument("--llm", action="store_true", help="send emails the rules cannot decide to Claude")
    parser.add_argument("--min-rule-accuracy", type=float, default=0.95, help="fail below this (default 0.95)")
    args = parser.parse_args(argv)

    rows = load_dataset(args.dataset)
    llm = make_llm() if args.llm else None
    outcomes, usage = evaluate(rows, llm)
    report(outcomes, usage, llm_enabled=llm is not None)

    accuracy = rule_accuracy(outcomes)
    if accuracy is not None and accuracy < args.min_rule_accuracy:
        print(f"\nFAIL: rule accuracy {accuracy:.1%} is below {args.min_rule_accuracy:.1%}")
        return 1
    print(f"\nOK: rule accuracy meets the {args.min_rule_accuracy:.1%} threshold")
    return 0


if __name__ == "__main__":
    sys.exit(main())
