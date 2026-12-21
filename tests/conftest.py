import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import gc
import pytest
import psycopg
from psycopg import sql
from uuid import uuid4
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QApplication
from planner import Planner
from keyring.errors import NoKeyringError
import ai_settings
import mail_service
import cloud_service


@pytest.fixture(autouse=True)
def isolate_cloud(monkeypatch):
    monkeypatch.setattr(cloud_service, "SERVER_URL", "")
    cloud_service.clear_session()
    yield
    cloud_service.clear_session()


@pytest.fixture(autouse=True)
def isolate_mail(monkeypatch):
    def offline(*args, **kwargs):
        raise AssertionError("В тестах разрешена только имитация SMTP.")

    for name in ("SMTP_USER", "SMTP_PASSWORD", "SMTP_HOST", "SMTP_PORT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(mail_service, "settings", dict(host="smtp.gmail.com", port="465", email="", password=""))
    monkeypatch.setattr(mail_service.smtplib, "SMTP_SSL", offline)


@pytest.fixture(autouse=True)
def isolate_ai_credentials(monkeypatch):
    def unavailable():
        raise NoKeyringError()

    monkeypatch.setattr(ai_settings, "connection_vault", unavailable)
    monkeypatch.setattr(ai_settings, "_session_key", "")
    monkeypatch.setattr(ai_settings, "_session_model", "")
    for variable in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GEMINI_MODEL"):
        monkeypatch.delenv(variable, raising=False)
    ai_settings.saved_connection.cache_clear()
    yield
    ai_settings.saved_connection.cache_clear()


@pytest.fixture
def postgres_schema():
    dsn = os.environ.get("TIMELINE_TEST_DSN")
    if not dsn:
        pytest.fail("Задайте TIMELINE_TEST_DSN для отдельной тестовой базы PostgreSQL.")
    schema = "test_" + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as db:
        db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            yield dsn, schema
        finally:
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.fixture
def planner_factory(postgres_schema):
    def make_planner():
        return Planner(*postgres_schema)
    return make_planner

@pytest.fixture(scope='session')
def app():
    instance = QApplication.instance() or QApplication([])
    yield instance
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

@pytest.fixture(autouse=True)
def cleanup_windows():
    yield
    instance = QApplication.instance()
    if instance is not None:
        for widget in instance.topLevelWidgets():
            if widget.parent() is None and widget.windowType() in (Qt.WindowType.Window, Qt.WindowType.Dialog):
                widget.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        gc.collect()
