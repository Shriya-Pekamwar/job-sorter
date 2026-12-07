import pytest

from app.db import make_engine
from tests.conftest import ensure_db_reachable

# Nothing listens on port 1, so connecting fails fast with "connection refused".
UNREACHABLE_URL = "postgresql+psycopg://jobs:jobs@127.0.0.1:1/jobs_test?connect_timeout=2"


def test_unreachable_db_skips_by_default(monkeypatch):
    monkeypatch.delenv("REQUIRE_DB", raising=False)
    with pytest.raises(pytest.skip.Exception):
        ensure_db_reachable(make_engine(UNREACHABLE_URL))


def test_unreachable_db_skips_when_require_db_is_not_1(monkeypatch):
    monkeypatch.setenv("REQUIRE_DB", "0")
    with pytest.raises(pytest.skip.Exception):
        ensure_db_reachable(make_engine(UNREACHABLE_URL))


def test_unreachable_db_fails_when_require_db_is_1(monkeypatch):
    monkeypatch.setenv("REQUIRE_DB", "1")
    with pytest.raises(pytest.fail.Exception, match="REQUIRE_DB=1"):
        ensure_db_reachable(make_engine(UNREACHABLE_URL))
