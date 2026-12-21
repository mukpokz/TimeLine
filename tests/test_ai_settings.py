import json

import pytest
from PySide6.QtWidgets import QLineEdit
from keyring.errors import NoKeyringError

import ai_settings
from ui_analysis import ApiSettingsDialog


class TestVault:
    __test__ = False

    def __init__(self):
        self.entries = {}

    def get_password(self, service, account):
        return self.entries.get((service, account))

    def set_password(self, service, account, value):
        self.entries[service, account] = value

    def delete_password(self, service, account):
        del self.entries[service, account]


def test_settings_save_restore_and_forget(app, monkeypatch):
    vault = TestVault()
    monkeypatch.setattr(ai_settings, 'connection_vault', lambda: vault)
    monkeypatch.setattr(ai_settings, '_session_key', '')
    monkeypatch.setattr(ai_settings, '_session_model', '')
    for variable in ('GEMINI_API_KEY', 'GOOGLE_API_KEY', 'GEMINI_MODEL'):
        monkeypatch.delenv(variable, raising=False)
    ai_settings.saved_connection.cache_clear()
    try:
        dialog = ApiSettingsDialog()
        assert dialog.remember.isChecked()
        assert dialog.findChildren(QLineEdit) == [dialog.key]
        dialog.key.setText('synthetic-key')
        dialog.save()
        assert len(vault.entries) == 1
        assert json.loads(next(iter(vault.entries.values())))['model'] == ai_settings.DEFAULT_MODEL

        ai_settings.set_api_key('')
        ai_settings.set_model('')
        ai_settings.saved_connection.cache_clear()
        assert ai_settings.get_api_key() == 'synthetic-key'
        assert ai_settings.get_model() == ai_settings.DEFAULT_MODEL
        second = ApiSettingsDialog()
        assert second.key.text() == ''
        assert 'для замены' in second.key.placeholderText()
        second.forget()
        assert not vault.entries
        assert not ai_settings.get_api_key()
        assert 'Google AI Studio' in second.key.placeholderText()
    finally:
        ai_settings.saved_connection.cache_clear()


@pytest.mark.parametrize("override", ["", "environment-model"])
def test_automatic_model_when_replacing_key(app, monkeypatch, override):
    vault = TestVault()
    monkeypatch.setattr(ai_settings, "connection_vault", lambda: vault)
    ai_settings.save_connection("old-key", "stored-model")
    monkeypatch.setenv("GEMINI_MODEL", override)
    page = ApiSettingsDialog(embedded=True)
    assert page.findChildren(QLineEdit) == [page.key]
    assert page.key.text() == ""
    page.key.setText("replacement-key")
    page.save()
    assert page.key.text() == ""
    assert ai_settings.get_model() == (override or "stored-model")
    ai_settings.set_api_key("")
    ai_settings.set_model("")
    monkeypatch.delenv("GEMINI_MODEL")
    assert ai_settings.get_model() == "stored-model"
    assert ai_settings.get_api_key() == "replacement-key"


def test_unavailable_vault_allows_session_key(app, monkeypatch):
    def unavailable():
        raise NoKeyringError()

    monkeypatch.setattr(ai_settings, 'connection_vault', unavailable)
    monkeypatch.setattr(ai_settings, '_session_key', '')
    monkeypatch.setattr(ai_settings, '_session_model', '')
    for variable in ('GEMINI_API_KEY', 'GOOGLE_API_KEY'):
        monkeypatch.delenv(variable, raising=False)
    ai_settings.saved_connection.cache_clear()
    try:
        dialog = ApiSettingsDialog()
        dialog.key.setText('session-key')
        dialog.save()
        assert 'Системное хранилище недоступно' in dialog.message.text()
        assert ai_settings.get_api_key() == 'session-key'
        dialog.remember.setChecked(False)
        dialog.save()
        assert dialog.result() == dialog.DialogCode.Accepted
    finally:
        ai_settings.saved_connection.cache_clear()
