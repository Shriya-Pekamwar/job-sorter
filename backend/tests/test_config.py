from app.config import Settings


def test_env_overrides_defaults(monkeypatch):
    monkeypatch.setenv("GHOST_DAYS", "30")
    monkeypatch.setenv("IMAP_PASSWORD", "hunter2")
    s = Settings(_env_file=None)
    assert s.ghost_days == 30
    assert s.imap_password.get_secret_value() == "hunter2"


def test_secrets_are_masked(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-secret")
    s = Settings(_env_file=None)
    assert "sk-ant-secret" not in repr(s)
