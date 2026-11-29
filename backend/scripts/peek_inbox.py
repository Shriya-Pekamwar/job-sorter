"""Checks IMAP works: python -m scripts.peek_inbox --days 14"""

import argparse
from datetime import date, timedelta

from app.sources.imap import fetch_job_emails


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=14)
    args = parser.parse_args()

    emails = fetch_job_emails(date.today() - timedelta(days=args.days))
    print(f"Found {len(emails)} possible job emails in the last {args.days} days")
    for e in emails[:10]:
        print(f"- {e.received_at:%Y-%m-%d} | {e.sender_email} | {e.subject[:70]}")


if __name__ == "__main__":
    main()
