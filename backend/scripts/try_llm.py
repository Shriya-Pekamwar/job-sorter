"""Sends one anonymized sample email to Claude: python -m scripts.try_llm"""

from datetime import date

from app.classify.llm import LlmClassifier

SAMPLE = {
    "sender": "Jordan Rivera <jordan.rivera@example.com>",
    "subject": "Interview invitation - Data Analyst at Globex",
    "body": (
        "Hi,\n\nThank you for applying to the Data Analyst role at Globex. We were impressed by your "
        "background and would like to invite you to a 30-minute video interview.\n\n"
        "Please pick a time that works for you by Friday: https://scheduling.example.com/globex/interview\n\n"
        "Best,\nJordan Rivera\nTalent Acquisition, Globex"
    ),
}


def main() -> None:
    result, logs = LlmClassifier().classify(**SAMPLE, today=date.today())
    for i, log in enumerate(logs, 1):
        print(
            f"call {i}: valid={log.valid} tokens={log.input_tokens} in / {log.output_tokens} out "
            f"latency={log.latency_ms}ms error={log.error}"
        )
    print(result.model_dump_json(indent=2) if result else "No valid classification")


if __name__ == "__main__":
    main()
