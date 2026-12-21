import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog, QMessageBox

from ui_common import STYLE
from ui_tasks import TaskWindow


@pytest.fixture
def workspace(planner_factory, app):
    planner = planner_factory()
    planner.register("student", "Учёба123!", "Учёба123!")
    planner.login("student", "Учёба123!")
    planner.add_task("Презентация", "Базы данных", "", "2026-12-24", "В работе", 5, 2)
    window = TaskWindow(planner)
    window.setStyleSheet(STYLE)
    window.resize(1050, 680)
    window.show()
    app.processEvents()
    return window


def test_new_task_defaults_and_keyboard_save(workspace, app):
    workspace.add_task()
    app.processEvents()
    form = workspace.pages.currentWidget()
    assert not form.priority_fields.isVisible()
    assert form.priority_summary.text().count("3/5") == 2
    assert "Новая" in form.priority_summary.text()
    assert form.attach_button.isVisible() and form.scroll.verticalScrollBar().maximum() == 0
    form.title.setText("Доклад")
    QTest.keyClick(form.title, Qt.Key.Key_Return)
    assert form.subject.hasFocus()
    form.subject.setText("Математика")
    form.description.setFocus()
    QTest.keyClick(form.description, Qt.Key.Key_Tab)
    assert form.priority_button.hasFocus()
    QTest.keyClick(form.priority_button, Qt.Key.Key_Space)
    QTest.keyClick(form.priority_button, Qt.Key.Key_Tab)
    assert form.importance.hasFocus()
    QTest.keyClick(form.importance, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    assert workspace.pages.currentWidget() is workspace.tasks_page
    task = workspace.planner.get_task(workspace.selected_id())
    assert (task["title"], task["status"], task["importance"], task["difficulty"]) == ("Доклад", "Новая", 3, 3)


def test_edit_priority_and_attachments_survive_collapse_and_cancelled_exit(workspace, app, monkeypatch, tmp_path):
    workspace.table.selectRow(0)
    workspace.edit_selected()
    app.processEvents()
    form = workspace.pages.currentWidget()
    assert form.priority_fields.isVisible()
    assert form.values()[4:7] == ("В работе", 5, 2)
    form.importance.setValue(4)
    form.difficulty.setValue(1)
    form.status.setCurrentText("Выполнена")
    form.priority_button.click()
    assert "4/5" in form.priority_summary.text() and "Выполнена" in form.priority_summary.text()
    paths = [tmp_path / f"Условие {i}.txt" for i in range(3)]
    for path in paths:
        path.write_text("Вопрос", encoding="utf-8")
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *args: ([str(path) for path in paths], ""))
    form.attach_button.click()
    assert not form.attach_button.isEnabled()
    form.remove_file.click()
    assert form.attach_button.isEnabled()
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
    workspace.tasks_nav.click()
    assert workspace.pages.currentWidget() is form
    assert form.values()[4:7] == ("Выполнена", 4, 1)
    form.submit.click()
    task = workspace.planner.get_task(workspace.selected_id())
    assert (task["status"], task["importance"], task["difficulty"]) == ("Выполнена", 4, 1)
    assert len(workspace.planner.get_task_attachments(task["id"])) == 2


def test_subject_completion_reuses_own_list_without_a_new_query(workspace, monkeypatch):
    monkeypatch.setattr(workspace.planner, "list_tasks", lambda *args: pytest.fail("Лишний запрос списка задач"))
    workspace.add_task()
    form = workspace.pages.currentWidget()
    completer = form.subject.completer()
    assert completer.model().rowCount() == 1
    completer.setCompletionPrefix("ДАНН")
    assert completer.currentCompletion() == "Базы данных"
    form.subject.setText("Новый предмет")
    assert form.subject.text() == "Новый предмет"


def test_completion_survives_switching_between_forms(workspace, app):
    for _ in range(10):
        workspace.add_task()
        form = workspace.pages.currentWidget()
        form.subject.setFocus()
        form.subject.completer().setCompletionPrefix("Баз")
        form.subject.completer().complete()
        app.processEvents()
        popup = form.subject.completer().popup()
        assert popup.isVisible()
        QTest.keyClick(popup, Qt.Key.Key_Escape)
        form.reject()
        QTest.qWait(5)
        assert workspace.pages.currentWidget() is workspace.tasks_page
        assert not app.activePopupWidget()
