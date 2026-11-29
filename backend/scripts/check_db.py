"""Confirms the app can reach Postgres: python -m scripts.check_db"""

from sqlalchemy import text

from app.db import engine


def main() -> None:
    with engine.connect() as conn:
        version = conn.execute(text("select version()")).scalar_one()
    print("Connected: " + version.split(",")[0])


if __name__ == "__main__":
    main()
