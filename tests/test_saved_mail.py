from email import policy
from email.parser import BytesParser
from unittest.mock import Mock

import pytest

import ai_settings
import mail_service as mail
import mail_templates
from main import MainWindow
from ui_settings import MailSettingsPage


ADDRESS = "student@example.org"
PASSWORD = "abcd efgh ijkl mnop"


@pytest.fixture
def vault(monkeypatch):
    entries = {}
    storage = Mock()
    storage.get_password.side_effect = lambda service, name: entries.get((service, name))
    storage.set_password.side_effect = lambda service, name, value: entries.update({(service, name): value})
    storage.delete_password.side_effect = lambda service, name: entries.pop((service, name))
    monkeypatch.setattr(ai_settings, "connection_vault", lambda: storage)
    return entries


def test_sender_survives_restart_and_is_private(app, planner_factory, vault):
    planner = planner_factory()
    password = "Учёба123!"
    planner.register("first", password, password, email=ADDRESS)
    planner.register("second", password, password)
    planner.login("first", password)
    first = MainWindow(planner)
    first.show_tasks()
    first.tasks.open_mail()
    form = first.tasks.pages.currentWidget().mail
    form.email.setText(ADDRESS)
    form.password.setText(PASSWORD)
    assert form.remember.isChecked() and form.save()
    assert form.credentials.isHidden() and not form.password.text()
    assert len(vault) == 1
    first.tasks.logout()
    assert not mail.settings["email"] and not mail.settings["password"]
    first.close()
    other = planner_factory()
    window = MainWindow(other)
    other.login("second", password)
    window.show_tasks()
    assert not mail.settings["password"]
    window.tasks.logout()
    other.login("first", password)
    window.show_tasks()
    window.tasks.open_mail()
    form = window.tasks.pages.currentWidget().mail
    assert form.email.text() == ADDRESS and form.email.isReadOnly()
    assert not form.password.text()
    assert mail.settings["password"] == PASSWORD.replace(" ", "")
    form.edit_button.click()
    form.email.setText("someone@example.org")
    assert not form.save()
    form.forget_button.click()
    assert not vault and not mail.settings["password"]
    window.close()


def test_reset_uses_only_saved_sender_for_account(app, planner_factory, vault, monkeypatch):
    user = planner_factory()
    user.register("first", "Учёба123!", "Учёба123!", email=ADDRESS)
    profile = user.login("first", "Учёба123!")["mail_profile"]
    mail.restore_sender(profile)
    mail.configure(ADDRESS, PASSWORD, True)
    user.logout()
    mail.clear_sender()
    delivery = Mock()
    monkeypatch.setattr(mail, "send_mail", delivery)
    mail.send_reset(user, ADDRESS)
    recipient, subject, text, _, config, html = delivery.call_args.args
    assert recipient == config["email"] == ADDRESS
    assert config["password"] == PASSWORD.replace(" ", "")
    assert "10 минут" in text and "10 минут" in html
    assert not mail.settings["password"] and not mail.settings["email"]
    assert not MailSettingsPage().email.text()


def test_temporary_sender_cannot_receive_someone_elses_code(planner_factory, monkeypatch):
    user = planner_factory()
    user.register("first", "Учёба123!", "Учёба123!", email=ADDRESS)
    delivery = Mock()
    monkeypatch.setattr(mail, "send_mail", delivery)
    mail.configure("another@example.org", PASSWORD)
    with pytest.raises(mail.MailError, match="своего аккаунта"):
        mail.send_reset(user, ADDRESS)
    delivery.assert_not_called()
    mail.configure(ADDRESS, PASSWORD)
    mail.send_reset(user, ADDRESS)
    delivery.assert_called_once()


def test_remember_off_deletes_stored_sender(vault):
    mail.restore_sender("profile")
    mail.configure(ADDRESS, PASSWORD, True)
    mail.configure(ADDRESS, "", False)
    assert not vault and mail.settings["password"]
    mail.restore_sender("profile")
    assert not mail.settings["password"]


def test_unavailable_vault_falls_back_to_session(app):
    mail.restore_sender("profile")
    page = MailSettingsPage(workspace=True)
    page.email.setText(ADDRESS)
    page.password.setText(PASSWORD)
    assert not page.save()
    assert "до выхода" in page.message.text()
    assert mail.settings["password"]
    mail.clear_sender()
    assert not mail.settings["password"]


def test_short_password_is_not_saved(vault):
    mail.restore_sender("profile")
    with pytest.raises(mail.MailError, match="16"):
        mail.configure(ADDRESS, "abc", True)
    assert not vault and not mail.settings["password"]


@pytest.mark.parametrize("kind", ["report", "code", "test"])
def test_mail_formats_and_pdf(monkeypatch, kind):
    server = Mock()
    server.send_message.return_value = {}
    smtp = Mock()
    smtp.return_value.__enter__ = Mock(return_value=server)
    smtp.return_value.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(mail.smtplib, "SMTP_SSL", smtp)
    mail.configure(ADDRESS, PASSWORD)
    attachment = None
    if kind == "report":
        data = {"tasks": [{"status": "Выполнена"}, {"status": "Новая"}], "date": "10.12.2026", "analysis": None}
        subject, text, html = mail_templates.report(data)
        attachment = ("TimeLine.pdf", b"%PDF-test")
        assert "50%" in html and "1 из 2" in text
    elif kind == "code":
        subject, text, html = mail_templates.recovery("012345")
        assert "012345" in text and "012345" in html and "012345" not in subject
    else:
        subject, text, html = mail_templates.confirmation()
    assert all(style not in html for style in ("display:none", "opacity:0", "max-height:0", "visibility:hidden"))
    assert "TimeLine" in subject and "TimeLine" in html
    mail.send_mail(ADDRESS, subject, text, attachment, html=html)
    raw = server.send_message.call_args.args[0].as_bytes()
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    assert not msg.defects and msg["From"].addresses[0].display_name == "TimeLine"
    assert msg.get_body(("plain",)).get_content().strip() == text
    assert msg.get_body(("html",)).get_content().strip() == html
    assert PASSWORD.replace(" ", "").encode() not in raw
    assert [p.get_payload(decode=True) for p in msg.iter_attachments()] == ([b"%PDF-test"] if attachment else [])


def test_report_without_tasks_has_no_percentage():
    subject, text, html = mail_templates.report({"date": "01.01.2027", "tasks": [], "analysis": None})
    assert "Задач пока нет" in text
    assert "ещё не было задач" in html
    assert "из 0" not in html


def test_temporary_password_overrides_revoked_one_for_recovery(planner_factory, vault, monkeypatch):
    planner = planner_factory()
    planner.register("first", "Учёба123!", "Учёба123!", email=ADDRESS)
    profile = planner.login("first", "Учёба123!")["mail_profile"]
    mail.restore_sender(profile)
    mail.configure(ADDRESS, PASSWORD, True)
    planner.logout()
    mail.clear_sender()
    delivery = Mock()
    monkeypatch.setattr(mail, "send_mail", delivery)
    mail.configure(ADDRESS, "newp assw orda bcde")
    mail.send_reset(planner, ADDRESS)
    assert delivery.call_args.args[4]["password"] == "newpasswordabcde"
    assert mail.saved_sender(profile)["password"] == PASSWORD.replace(" ", "")
