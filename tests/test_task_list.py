from datetime import datetime, timezone

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from ui_auth import AuthWindow
from ui_common import STYLE, local_time
from ui_tasks import TaskWindow


@pytest.fixture
def student(planner_factory, app):
    planner = planner_factory()
    planner.register("student", "Учёба123!", "Учёба123!")
    planner.login("student", "Учёба123!")
    return planner


def board(student, app):
    window = TaskWindow(student)
    window.resize(1050, 680)
    window.setStyleSheet(STYLE)
    window.show()
    app.processEvents()
    return window


def test_filter_tabs_search_subject_and_reset(student, app):
    student.add_task("Доклад", "Английский", "", "2027-01-02")
    student.add_task("Словарь", "Английский", "", "2027-02-01", "В работе")
    student.add_task("Доклад", "БД", "", "2027-02-14", "В работе")
    window = board(student, app)
    assert not window.open_button.isVisible() and not window.delete_button.isVisible()
    window.counters[2].click()
    assert window.table.rowCount() == 2
    window.subject.setCurrentText("БД")
    window.search.setText("док")
    assert window.table.rowCount() == 1
    window.counters[1].click()
    assert window.table.rowCount() == 0 and window.clear_filters.isVisible()
    window.clear_filters.click()
    assert window.table.rowCount() == 3 and window.counters[0].isChecked()
    assert not window.search.text() and window.subject.currentIndex() == 0
    header = window.table.horizontalHeader()
    point = header.viewport().rect().center()
    point.setX(header.sectionViewportPosition(2) + 20)
    QTest.mouseClick(header.viewport(), Qt.MouseButton.LeftButton, pos=point)
    assert window.descending
    assert window.table.item(0, 2).toolTip() == "14.02.2027"
    window.clear_filters.click()
    assert window.table.item(0, 2).toolTip() == "02.01.2027"
    window.close()


def test_complete_then_reopen_from_list(student, app):
    task_id = student.add_task("Словарь", "Английский", "", "2027-02-01")
    window = board(student, app)
    initial = window.table.height()
    window.table.selectRow(0)
    app.processEvents()
    assert window.open_button.isVisible() and window.delete_button.isVisible()
    assert window.table.height() == initial
    window.done_button.click()
    assert student.get_task(task_id)["status"] == "Выполнена"
    window.counters[3].click()
    window.table.selectRow(0)
    assert window.done_button.text() == "В работу"
    window.done_button.click()
    assert student.get_task(task_id)["status"] == "В работе"
    assert not window.done_button.isVisible() and window.table.rowCount() == 0
    window.counters[2].click()
    assert window.table.rowCount() == 1
    window.close()


def test_last_deletion_restores_empty_list(student, app, monkeypatch):
    student.add_task("Одна", "Физика", "", "2027-01-02")
    window = board(student, app)
    window.search.setText("Одна")
    window.counters[1].click()
    window.select_button.click()
    window.table.selectRow(0)
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    window.delete_button.click()
    assert not window.toolbar.isVisible() and window.example_button.isVisible()
    assert not window.batch_mode and not window.search.text()
    window.example_button.click()
    assert window.table.rowCount() == 10 and window.toolbar.isVisible()
    window.close()


def test_reset_mail_returns_to_entered_address(student, app):
    student.logout()
    auth = AuthWindow(student)
    auth.show()
    assert not auth.reset_form.mail_button.isVisible()
    auth.show_reset()
    auth.reset_form.email.setText("student@example.org")
    auth.reset_form.mail_button.click()
    assert auth.pages.currentWidget() is auth.mail_page
    auth.mail_form.password.setText("example")
    auth.mail_form.back_button.click()
    assert auth.pages.currentWidget() is auth.reset_page
    assert auth.reset_form.email.text() == "student@example.org"
    assert auth.mail_form.password.text() == ""
    auth.close()


def test_local_time_matches_device():
    when = datetime(2026, 12, 22, 23, 30, tzinfo=timezone.utc)
    expected = when.astimezone().strftime("%d.%m.%Y %H:%M")
    assert local_time("2026-12-22 23:30:00") == local_time(when.isoformat()) == expected
    assert local_time("повреждённая дата") == "Дата неизвестна"


def test_refresh_reads_unfiltered_list_once_and_sees_new_tasks(student, app, monkeypatch):
    from unittest.mock import Mock

    student.add_task("Доклад", "БД", "", "2027-02-01")
    window = board(student, app)
    read = Mock(wraps=student.list_tasks)
    monkeypatch.setattr(student, "list_tasks", read)
    student.add_task("Практика", "БД", "", "2027-01-01")
    window.refresh()
    read.assert_called_once_with()
    assert window.table.rowCount() == 2
    assert window.table.item(0, 2).toolTip() == "01.01.2027"
    window.sort_by_date()
    window.refresh()
    assert window.table.item(0, 2).toolTip() == "01.02.2027"
    window.search.setText("док")
    window.refresh()
    assert window.table.rowCount() == 1
    window.close()
