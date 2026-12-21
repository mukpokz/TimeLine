import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import threading
import time

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from ai_service import AIError
from planner import Planner
from ui_auth import AuthWindow, RegisterPage
from ui_tasks import TaskWindow, TaskFormDialog, TaskDetailDialog



@pytest.fixture
def planner(planner_factory, app):
    service = planner_factory()
    service.register("student", "Учеба2026!", "Учеба2026!")
    service.login("student", "Учеба2026!")
    return service


def wait_for(app, condition):
    deadline = time.monotonic() + 3
    while not condition() and time.monotonic() < deadline:
        QTest.qWait(10)
    app.processEvents()
    assert condition()


def test_registration_login_and_logout(planner, app):
    planner.logout()
    window = AuthWindow(planner)
    window.register()
    form = window.registration
    form.full_name.setText("Второй студент")
    form.email.setText("second@example.com")
    form.username.setText("second")
    form.password.setText("Учеба2026!")
    form.confirm.setText("different")
    form.submit.click()
    assert "совпадают" in form.error.text()
    form.confirm.setText("Учеба2026!")
    form.submit.click()
    assert window.pages.currentWidget() is window.login_page
    window.username.setText("second")
    window.password.setText("bad")
    window.submit.click()
    assert "Неверный" in window.error.text()
    signals = []
    window.authenticated.connect(lambda: signals.append(True))
    window.password.setText("Учеба2026!")
    window.submit.click()
    assert signals and planner.current_user()["role"] == "user"
    tasks = TaskWindow(planner)
    tasks.logged_out.connect(lambda: signals.append(False))
    tasks.logout()
    assert signals[-1] is False and planner.user_id is None
    window.close()
    tasks.close()


def test_task_form_create_edit_and_filter(planner, app):
    form = TaskFormDialog(planner)
    form.title.setText("Презентация по Python")
    form.subject.setText("Python")
    form.description.setPlainText("Подготовить 5 слайдов")
    form.submit.click()
    task = planner.list_tasks()[0]
    edit = TaskFormDialog(planner, task["id"])
    edit.title.setText("Доклад по Python")
    edit.status.setCurrentText("В работе")
    edit.submit.click()
    window = TaskWindow(planner)
    assert window.table.rowCount() == 1
    window.search.setText("ДОКЛАД")
    assert window.table.rowCount() == 1
    window.search.setText("ничего")
    assert window.table.rowCount() == 0
    assert planner.get_task(task["id"])["status"] == "В работе"
    window.close()


def test_delete_requires_confirmation(planner, app, monkeypatch):
    task_id = planner.add_task("Доклад", "История", "", "2026-11-01")
    window = TaskWindow(planner)
    window.table.selectRow(0)
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.No)
    window.delete_selected()
    assert planner.get_task(task_id)
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes)
    window.delete_selected()
    assert planner.list_tasks() == []
    window.close()


def test_ai_keeps_ui_responsive_and_requires_manual_save(planner, app):
    task_id = planner.add_task("Презентация", "БД", "5 слайдов", "2026-11-01")
    release = threading.Event()
    def generator(title, description):
        assert title == "Презентация" and description == "5 слайдов"
        release.wait(2)
        return "1. Собрать материал\n2. Сделать слайды"
    dialog = TaskDetailDialog(planner, task_id, generator=generator)
    dialog.show()
    beats = []
    QTimer.singleShot(20, lambda: beats.append(True))
    dialog.generate_button.click()
    assert not dialog.generate_button.isEnabled()
    dialog.reject()
    assert dialog.isVisible()  
    wait_for(app, lambda: bool(beats))
    assert planner.get_task(task_id)["ai_plan"] == ""
    release.set()
    wait_for(app, lambda: dialog.worker is None)
    assert "Собрать материал" in dialog.plan.toPlainText()
    assert planner.get_task(task_id)["ai_plan"] == ""
    dialog.plan.append("3. Проверить")
    dialog.save_button.click()
    assert planner.get_task(task_id)["ai_plan"].endswith("3. Проверить")
    dialog.close()


def test_ai_failure_does_not_replace_existing_plan(planner, app):
    task_id = planner.add_task("Доклад", "История", "", "2026-11-01")
    planner.save_plan(task_id, "Мой сохранённый план")
    def generator(title, description):
        raise AIError("Нет интернета")
    dialog = TaskDetailDialog(planner, task_id, generator=generator)
    dialog.generate_button.click()
    wait_for(app, lambda: dialog.worker is None)
    assert "интернета" in dialog.message.text()
    assert dialog.plan.toPlainText() == "Мой сохранённый план"
    assert planner.get_task(task_id)["ai_plan"] == "Мой сохранённый план"
    dialog.close()


def test_window_expires_when_account_is_blocked(planner, app):
    admin = planner
    other = Planner(planner.dsn, planner.schema)
    user_id = other.register("second", "Учеба2026!", "Учеба2026!")
    other.login("second", "Учеба2026!")
    window = TaskWindow(other)
    expired = []
    window.logged_out.connect(lambda: expired.append(True))
    admin.set_blocked(user_id, True)
    window.refresh()
    assert expired and window.table.rowCount() == 0
    window.close()


def test_summary_counts_all_own_tasks_while_table_is_filtered(planner, app):
    first = planner.add_task("Доклад", "История", "", "2026-11-01", "В работе")
    planner.add_task("Тест", "Python", "", "2026-11-02", "Выполнена")
    window = TaskWindow(planner)
    assert [item.text() for item in window.counters] == ["Все  2", "Новые  0", "В работе  1", "Выполненные  1"]
    window.search.setText("доклад")
    assert window.table.rowCount() == 1
    assert [item.text() for item in window.counters] == ["Все  2", "Новые  0", "В работе  1", "Выполненные  1"]
    planner.set_status(first, "Выполнена")
    window.refresh()
    assert [item.text() for item in window.counters] == ["Все  2", "Новые  0", "В работе  0", "Выполненные  2"]
    window.close()
