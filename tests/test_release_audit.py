import csv
import re

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog, QMessageBox
import mail_service
from main import MainWindow
from reports import export_report, make_report
from ui_auth import AuthWindow
from ui_history import HistoryPage
from ui_reports import ReportsPage
from ui_settings import MailSettingsPage


@pytest.fixture
def user(planner_factory):
    planner = planner_factory()
    planner.register("test", "Пароль123!", "Пароль123!", "Имя", "student@example.org")
    planner.login("test", "Пароль123!")
    return planner


def test_csv_includes_selected_session_and_escapes_spaces(user, app, tmp_path):
    number = user.add_task("Задача", "SQL", " \t=1+1", "2026-12-22")
    snapshot = {"tasks": [user.get_task(number)], "available_minutes": 30}
    result = {"recommended_task_id": number, "reason": "Близкий срок", "warnings": [],
              "total_minutes": 20, "steps": [{"task_id": number, "minutes": 20, "action": "Изучить JOIN"}]}
    saved = user.save_analysis(snapshot, result, "test")
    report = make_report(user, saved)
    report["tasks"][0]["description"] = "\t =1+1"
    path = export_report(report, tmp_path / "План.csv", "csv")
    with path.open(encoding="utf-8-sig") as fh:
        rows = list(csv.reader(fh))
    assert "Изучить JOIN" in path.read_text(encoding="utf-8-sig")
    assert rows[1][2].startswith("'")
    assert all(len(row) == len(rows[0]) for row in rows)


def test_bad_saved_session_keeps_other_reports_available(user, app):
    user.save_analysis({"tasks": []}, {}, "old")
    report = ReportsPage(user)
    report.analysis.blockSignals(True)
    report.analysis.setCurrentIndex(1)
    report.build()
    assert not report.export_button.isEnabled()
    assert report.message.text() and not report.preview.toPlainText()
    report.analysis.setCurrentIndex(0)
    report.build()
    assert report.export_button.isEnabled()
    history = HistoryPage(user)
    history.table.selectRow(0)
    assert "reason" not in history.details.toPlainText()


def test_export_cannot_overwrite_other_file_without_consent(user, app, tmp_path, monkeypatch):
    target = tmp_path / "отчёт.csv"
    target.write_text("Оригинал", encoding="utf-8")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(target.with_suffix(".pdf")), "CSV (*.csv)"))
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.No)
    ReportsPage(user).export()
    assert target.read_text(encoding="utf-8") == "Оригинал"


def test_old_report_and_history_cannot_follow_session(user, app, tmp_path, monkeypatch):
    user.add_task("Личная запись", "SQL", "", "2026-12-22")
    report = ReportsPage(user)
    history = HistoryPage(user)
    user.logout()
    history.refresh()
    assert history.table.rowCount() == 0 and not history.details.toPlainText()
    user.register("other", "Пароль123!", "Пароль123!")
    user.login("other","Пароль123!")
    target=tmp_path / "чужой.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(target), "JSON (*.json)"))
    report.export()
    assert not target.exists()
    assert not report.preview.toPlainText()


def test_no_visible_password_after_changing_auth_screen(user, app):
    user.logout()
    window = AuthWindow(user)
    window.password.setText("старый")
    window.show_password.setChecked(True)
    window.show_reset()
    window.show_login()
    assert not window.password.text() and not window.show_password.isChecked()
    window.register()
    window.registration.full_name.setText("Имя")
    window.registration.email.setText("private@example.org")
    window.show_login()
    window.register()
    assert window.registration.email.text() == ""
    assert window.registration.full_name.text() == ""


def test_mail_password_not_redisplayed_or_reused_for_another_sender(user, app, monkeypatch):
    monkeypatch.setattr(mail_service,"settings",dict(mail_service.settings))
    mail_service.configure("demo@example.org","abcd efgh ijkl mnop")
    page = MailSettingsPage()
    assert not page.password.text()
    page.email.setText("another@example.org")
    assert not page.save()
    assert mail_service.settings["email"] == "demo@example.org"


def test_real_logout_removes_personal_form_data(user, app, monkeypatch):
    monkeypatch.setattr(mail_service,"settings",dict(mail_service.settings))
    mail_service.configure("demo@example.org","abcd efgh ijkl mnop")
    window = MainWindow(user)
    window.auth.username.setText("private@example.org")
    window.auth.reset_form.email.setText("private@example.org")
    window.show_tasks()
    window.tasks.logout()
    assert not window.auth.username.text() and not window.auth.reset_form.email.text()
    assert not mail_service.settings["password"]
    window.close()


def test_profile_displays_normalized_fields(user, app):
    from ui_profile import ProfilePage
    page = ProfilePage(user)
    page.enable_edit()
    page.name.setText("  Масуд  ")
    page.email.setText("  student@example.org  ")
    page.save_profile()
    assert page.name.text() == user.current_user()["full_name"]
    assert page.email.text() == user.current_user()["email"]


def test_empty_login_does_not_try_database(user,app,monkeypatch):
    user.logout()
    def unexpected(*args):
        pytest.fail("Пустая форма не должна обращаться к базе")
    monkeypatch.setattr(user,"login",unexpected)
    window=AuthWindow(user)
    window.login()
    assert "Введите" in window.error.text()


def wait_for_callback(page):
    for _ in range(300):
        if page.worker is None:
            return
        QTest.qWait(10)
    pytest.fail("Не получен ответ фонового запроса")


def test_report_pdf_through_ui_without_network(user, app, monkeypatch):
    outbox = []
    monkeypatch.setattr("ui_reports.send_mail", lambda *args: outbox.append(args))
    page = ReportsPage(user)
    page.send_button.click()
    wait_for_callback(page)
    assert len(outbox) == 1 and outbox[0][0] == "student@example.org"
    name, data = outbox[0][3]
    assert name == "TimeLine.pdf" and data.startswith(b"%PDF-")
    assert page.send_button.isEnabled() and "отправлен" in page.message.text()
    assert len(user.list_history("Отправлен отчёт", "Отчёты")) == 1


def test_report_failure_allows_retry(user, app, monkeypatch):
    def unavailable(*args):
        raise mail_service.MailError("Сервер недоступен.")

    monkeypatch.setattr("ui_reports.send_mail", unavailable)
    page = ReportsPage(user)
    page.send_button.click()
    wait_for_callback(page)
    assert "недоступен" in page.message.text()
    assert page.send_button.isEnabled() and page.recipient.isEnabled()
    assert not user.list_history("Отправлен отчёт", "Отчёты")


def test_reset_via_login_page_with_local_mailbox(user, app, monkeypatch):
    mailbox = []
    monkeypatch.setattr(mail_service, "send_mail", lambda *args: mailbox.append(args))
    user.logout()
    window = AuthWindow(user)
    window.username.setText("student@example.org")
    window.show_reset()
    page = window.reset_form
    page.send_button.click()
    wait_for_callback(page)
    assert len(mailbox) == 1 and mailbox[0][0] == "student@example.org"
    page.code.setText(re.search(r"\d{6}", mailbox[0][2]).group())
    page.password.setText("Проверка456!")
    page.confirm.setText(page.password.text())
    page.submit.click()
    assert window.pages.currentWidget() is window.login_page
    assert not page.code.text() and not page.password.text()
    window.password.setText("Проверка456!")
    window.submit.click()
    assert user.current_user()["username"] == "test"


def test_deadline_header_toggles_order(user, app):
    user.add_task("Вторая", "SQL", "", "2027-01-03")
    user.add_task("Первая", "SQL", "", "2026-12-22")
    window = MainWindow(user)
    window.show_tasks()
    board = window.tasks
    assert board.table.item(0, 0).data(Qt.ItemDataRole.AccessibleTextRole) == "Первая"
    board.table.horizontalHeader().sectionClicked.emit(2)
    assert board.descending and "↓" in board.table.horizontalHeaderItem(2).text()
    assert board.table.item(0, 0).data(Qt.ItemDataRole.AccessibleTextRole) == "Вторая"
    board.table.horizontalHeader().sectionClicked.emit(2)
    assert board.table.item(0, 0).data(Qt.ItemDataRole.AccessibleTextRole) == "Первая"
    assert "↑" in board.table.horizontalHeaderItem(2).text()
    window.close()


def test_revoked_session_leaves_child_page(user, planner_factory, app):
    import ai_settings
    from planner import AccessError

    window = MainWindow(user)
    window.show_tasks()
    window.tasks.open_reports()
    ai_settings.set_api_key("temporary")
    other = planner_factory()
    other.login("test", "Пароль123!")
    other.change_password("Пароль123!", "Другой123!", "Другой123!")
    with pytest.raises(AccessError):
        user.current_user()
    window.check_session()
    assert window.tasks is None and window.stack.currentWidget() is window.auth
    assert not ai_settings.get_api_key()
    window.close()


def test_broken_connection_config_and_env_override(tmp_path, monkeypatch):
    from tools.start_local import prepare_database

    path = tmp_path / "connection.json"
    monkeypatch.delenv("TIMELINE_DSN", raising=False)
    for data in ("[", "[]", "{}", '{"dsn":"local","pgdata":5}'):
        path.write_text(data)
        with pytest.raises(RuntimeError, match="connection.json"):
            prepare_database(path)
    monkeypatch.setenv("TIMELINE_DSN", "host=localhost dbname=test")
    prepare_database(path)
