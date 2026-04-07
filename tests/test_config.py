import pytest

from config import ConfigError, load_config


def test_load_config_success(monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "token")
    monkeypatch.setenv("ADMIN_IDS", "1, 2,3")
    monkeypatch.setenv("PARSER_INTERVAL", "15")

    config = load_config()

    assert config.BOT_TOKEN == "token"
    assert config.ADMIN_IDS == ["1", "2", "3"]
    assert config.PARSER_INTERVAL == 15


def test_load_config_requires_token(monkeypatch):
    monkeypatch.delenv("BOT_TOKEN", raising=False)
    monkeypatch.setenv("PARSER_INTERVAL", "15")

    with pytest.raises(ConfigError):
        load_config()


def test_load_config_rejects_non_positive_interval(monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "token")
    monkeypatch.setenv("PARSER_INTERVAL", "0")

    with pytest.raises(ConfigError):
        load_config()
