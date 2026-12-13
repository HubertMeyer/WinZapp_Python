import base64
import json
import os
import sys

import pytest

from telegram.credentials import application_credentials
from telegram.session import TelegramSession, tdlib_parameters


def test_frozen_configuration_loads_private_installation_file(tmp_path, monkeypatch):
    import telegram.credentials as credentials

    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "_internal"), raising=False)
    monkeypatch.setattr(credentials, "global_dir", lambda *parts: str(tmp_path.joinpath("global", *parts)))
    for name in ("WINZAPP_TELEGRAM_APP_CONFIG", "WINZAPP_TELEGRAM_API_ID", "WINZAPP_TELEGRAM_API_HASH"):
        monkeypatch.delenv(name, raising=False)
    assert application_credentials() is None
    path = tmp_path / "global" / "telegram" / "application.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"api_id": 1234, "api_hash": "a" * 32}), encoding="utf-8")
    assert application_credentials() == (1234, "a" * 32)
    path.write_text(json.dumps({"api_id": 1234, "api_hash": "obviously invalid"}), encoding="utf-8")
    assert application_credentials() is None


def test_frozen_configuration_keeps_older_installs_working(tmp_path, monkeypatch):
    import telegram.credentials as credentials

    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.setattr(credentials, "global_dir", lambda *parts: str(tmp_path.joinpath("global", *parts)))
    for name in ("WINZAPP_TELEGRAM_APP_CONFIG", "WINZAPP_TELEGRAM_API_ID", "WINZAPP_TELEGRAM_API_HASH"):
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / "telegram" / "application.json"
    path.parent.mkdir()
    path.write_text(json.dumps({"api_id": 1234, "api_hash": "a" * 32}), encoding="utf-8")
    assert application_credentials() == (1234, "a" * 32)


def test_config_file_can_be_selected_at_runtime(tmp_path, monkeypatch):
    monkeypatch.delenv("WINZAPP_TELEGRAM_API_ID", raising=False)
    monkeypatch.delenv("WINZAPP_TELEGRAM_API_HASH", raising=False)
    path = tmp_path / "supplied.json"
    path.write_text(json.dumps({"api_id": 123, "api_hash": "b" * 32}), encoding="utf-8")
    monkeypatch.setenv("WINZAPP_TELEGRAM_APP_CONFIG", str(path))
    assert application_credentials() == (123, "b" * 32)


def test_development_configuration_belongs_to_the_app_environment(monkeypatch):
    monkeypatch.setenv("WINZAPP_TELEGRAM_API_ID", "123")
    monkeypatch.setenv("WINZAPP_TELEGRAM_API_HASH", "a" * 32)
    assert application_credentials() == (123, "a" * 32)


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI only")
def test_session_key_persists_without_plaintext(tmp_path):
    session = TelegramSession(tmp_path)
    first = session.encryption_key()
    assert len(base64.b64decode(first)) == 32
    assert TelegramSession(tmp_path).encryption_key() == first
    assert base64.b64decode(first) not in session.key_file.read_bytes()
    parameters = tdlib_parameters(
        api_id=1234, api_hash="dummy-api-hash", language="pl",
        app_version="test", session=session)
    assert parameters["database_directory"] == str(tmp_path / "telegram" / "db")
    assert parameters["use_secret_chats"] is False


@pytest.mark.parametrize("number", ["1e400", "Infinity", "true", "1234.9", "1.0"])
def test_malformed_app_id_does_not_break_startup(tmp_path, monkeypatch, number):
    import telegram.credentials as credentials
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    for name in ("WINZAPP_TELEGRAM_APP_CONFIG", "WINZAPP_TELEGRAM_API_ID", "WINZAPP_TELEGRAM_API_HASH"):
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / "application.json"
    monkeypatch.setattr(credentials, "global_dir", lambda *parts: str(path))
    path.write_text('{"api_id": ' + number + ', "api_hash": "' + 'a'*32 + '"}', encoding="utf-8")
    assert application_credentials() is None
