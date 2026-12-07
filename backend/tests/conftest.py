import os

import pytest
from sqlalchemy.orm import Session

from app import models  # noqa: F401  (registers every model on Base.metadata)
from app.config import settings
from app.db import Base, make_engine


def ensure_db_reachable(engine) -> None:
    """Skip (default, for local runs) or fail (REQUIRE_DB=1, for CI) if the database is unreachable.

    In CI a missing database must not turn every DB test into a silent skip and a green run.
    """
    try:
        engine.connect().close()
    except Exception as exc:
        engine.dispose()
        if os.environ.get("REQUIRE_DB") == "1":
            pytest.fail(f"REQUIRE_DB=1 but test Postgres is unreachable: {type(exc).__name__}")
        pytest.skip("test Postgres not available (docker compose up -d)")


@pytest.fixture(scope="session")
def engine():
    """Engine for the jobs_test database with a fresh schema (see ensure_db_reachable)."""
    engine = make_engine(settings.test_database_url)
    ensure_db_reachable(engine)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def session(engine):
    """A Session inside an outer transaction that is rolled back after each test.

    With join_transaction_mode="create_savepoint", session.commit() only releases a savepoint,
    so code under test can commit freely and nothing persists between tests.
    """
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()
