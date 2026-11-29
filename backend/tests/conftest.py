import pytest
from sqlalchemy.orm import Session

from app import models  # noqa: F401  (registers every model on Base.metadata)
from app.config import settings
from app.db import Base, make_engine


@pytest.fixture(scope="session")
def engine():
    """Engine for the jobs_test database with a fresh schema (skipped if Postgres is not running)."""
    engine = make_engine(settings.test_database_url)
    try:
        engine.connect().close()
    except Exception:
        engine.dispose()
        pytest.skip("test Postgres not available (docker compose up -d)")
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
