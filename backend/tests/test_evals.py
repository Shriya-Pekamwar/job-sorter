"""Tests for evals/run_evals.py. No network: Claude is never called (a fake stands in where needed)."""

import json
from types import SimpleNamespace

import pytest

from app.enums import Group, Signal
from evals import run_evals
from evals.run_evals import DEFAULT_DATASET, REQUIRED_FIELDS, load_dataset, main, parse_sender

CONFIRM = {
    "id": "t-confirm",
    "sender": "Example Careers <careers@example.com>",
    "subject": "Thank you for applying to Example Co",
    "body": "We received your application for the Data Analyst position.",
    "expected_group": "update",
    "expected_signal": "applied",
}
REJECT = {
    "id": "t-reject",
    "sender": "no-reply@example.org",
    "subject": "Your application",
    "body": "We regret to inform you that we will not be moving forward with your application.",
    "expected_group": "update",
    "expected_signal": "rejected",
}
UNCLEAR = {
    "id": "t-unclear",
    "sender": "friend@example.net",
    "subject": "Lunch?",
    "body": "Are you free on Thursday?",
    "expected_group": "not_job",
    "expected_signal": "none",
}


def write_dataset(tmp_path, rows):
    path = tmp_path / "dataset.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return path


@pytest.fixture
def no_llm(monkeypatch):
    """Fail the test if anything tries to build the Claude classifier."""

    def boom():
        raise AssertionError("LLM must not be used without --llm")

    monkeypatch.setattr(run_evals, "make_llm", boom)


def test_parse_sender():
    assert parse_sender("Example Careers <Careers@Example.com>") == ("Example Careers", "careers@example.com")
    assert parse_sender('"Team, Hiring" <jobs@example.com>') == ("Team, Hiring", "jobs@example.com")
    assert parse_sender("careers@example.com") == ("", "careers@example.com")


def test_counts_on_tiny_dataset(tmp_path, capsys, no_llm):
    path = write_dataset(tmp_path, [CONFIRM, REJECT, UNCLEAR])
    outcomes, _ = run_evals.evaluate(load_dataset(path))
    assert [o.source for o in outcomes] == ["rules", "rules", "undecided"]

    assert main(["--dataset", str(path)]) == 0
    out = capsys.readouterr().out
    assert "Emails:            3" in out
    assert "Rule coverage:     2/3" in out
    assert "Rule accuracy:     2/2 (100.0%)" in out
    assert "Overall accuracy:  2/3" in out
    assert "not_job      0/1" in out
    assert "[undecided] t-unclear: expected (not_job, none), got undecided" in out
    assert UNCLEAR["body"] not in out and CONFIRM["body"] not in out  # ids only, never bodies


def test_wrong_rule_result_fails(tmp_path, capsys, no_llm):
    wrong = {**REJECT, "id": "t-mislabeled", "expected_signal": "applied"}
    path = write_dataset(tmp_path, [CONFIRM, wrong])
    assert main(["--dataset", str(path)]) == 1
    out = capsys.readouterr().out
    assert "[rules] t-mislabeled: expected (update, applied), got (update, rejected)" in out
    assert "FAIL" in out
    # A lower threshold lets the same result pass.
    assert main(["--dataset", str(path), "--min-rule-accuracy", "0.5"]) == 0


def test_llm_not_used_by_default(tmp_path, no_llm):
    path = write_dataset(tmp_path, [UNCLEAR])
    assert main(["--dataset", str(path)]) == 0  # no_llm would raise if make_llm were called


def test_llm_used_only_for_undecided(tmp_path, capsys, monkeypatch):
    calls = []

    class FakeLlm:
        def classify(self, *, sender, subject, body, today):
            calls.append(subject)
            log = SimpleNamespace(input_tokens=10, output_tokens=5)
            return SimpleNamespace(group="not_job", signal="none"), [log]

    monkeypatch.setattr(run_evals, "make_llm", FakeLlm)
    path = write_dataset(tmp_path, [CONFIRM, UNCLEAR])
    assert main(["--dataset", str(path), "--llm"]) == 0
    assert calls == ["Lunch?"]
    out = capsys.readouterr().out
    assert "Overall accuracy:  2/2" in out
    assert "1 calls for 1 emails, 10 in / 5 out tokens" in out


def test_real_dataset_is_valid():
    lines = [line for line in DEFAULT_DATASET.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert lines, "dataset is empty"
    ids = set()
    for line_no, line in enumerate(lines, start=1):
        row = json.loads(line)
        for field in REQUIRED_FIELDS:
            assert isinstance(row.get(field), str) and row[field].strip(), f"line {line_no}: bad {field}"
        assert row["expected_group"] in Group.ALL, f"line {line_no}: unknown group"
        assert row["expected_signal"] in Signal.ALL, f"line {line_no}: unknown signal"
        assert row["id"] not in ids, f"line {line_no}: duplicate id {row['id']}"
        ids.add(row["id"])
