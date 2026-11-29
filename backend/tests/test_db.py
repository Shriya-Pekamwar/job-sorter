from sqlalchemy import text

from app.db import make_engine, session_scope


def test_make_engine_uses_given_url():
    eng = make_engine("sqlite://")
    with eng.connect() as conn:
        assert conn.execute(text("select 1")).scalar() == 1


def test_session_scope_rolls_back_on_error():
    import pytest

    with pytest.raises(ValueError), session_scope():
        raise ValueError("boom")
