import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from planner import StorageError
from ui_history import HistoryPage


@pytest.fixture
def student(planner_factory):
    user = planner_factory()
    user.register("journal", "Testpass1!", "Testpass1!")
    user.login("journal", "Testpass1!")
    return user


def test_history_filters_and_reads_long_answer_in_place(student, app):
    number = student.add_task("Схема сети", "Сети", "Соединить компьютеры", "2026-12-28")
    request = {"task_id": number, "title": "Схема сети", "description": "Соединить компьютеры",
               "attachments": ["Условие.pdf"], "model": "test"}
    attempt = student.start_ai_request("task", request)
    result = "1. Нанести маршрутизатор\n" + "Добавить компьютер\n" * 60
    student.finish_ai_request(attempt, "success", result)
    page = HistoryPage(student)
    page.resize(824, 680)
    page.show()
    page.kind.setCurrentIndex(page.kind.findData("ИИ"))
    page.search.setText("МАРШРУТИЗАТОР")
    app.processEvents()
    assert page.table.rowCount() == 1
    rect = page.table.visualItemRect(page.table.item(0, 0))
    QTest.mouseClick(page.table.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
    app.processEvents()
    assert page.details.isVisible() and page.details.height() > 340
    assert not page.table.isVisible() and page.details.isReadOnly()
    text = page.details.toPlainText()
    assert text.index("Нанести маршрутизатор") < text.index("Соединить компьютеры")
    assert "Условие.pdf" in text and page.details.verticalScrollBar().value() == 0
    page.back_button.click()
    assert page.table.currentRow() == 0 and page.table.isVisible()
    assert page.search.text() == "МАРШРУТИЗАТОР" and page.kind.currentData() == "ИИ"
    QTest.keyClick(page.table, Qt.Key.Key_Return)
    assert page.details.isVisible()
    QTest.keyClick(page.details, Qt.Key.Key_Escape)
    QTest.qWait(150)
    assert page.table.isVisible()
    page.search.setText("не найдено")
    assert page.empty.isVisible() and not page.details.toPlainText()
    page.clear_filters.click()
    assert page.search.text() == "" and page.kind.currentData() == ""
    assert page.table.rowCount() == 2 and not page.empty.isVisible()


def test_history_recovers_from_read_failure_and_clears_on_logout(student, app, monkeypatch):
    page = HistoryPage(student)
    page.show()
    assert page.empty.isVisible() and not page.clear_filters.isVisible()
    student.record_action("ИИ", "Сохранён план задачи", "{bad")
    page.refresh_button.click()
    page.table.selectRow(0)
    page.open_record()
    assert "Не удалось прочитать" in page.details.toPlainText()
    with monkeypatch.context() as patch:
        def unavailable(*args):
            raise StorageError("База недоступна")

        patch.setattr(student, "list_history", unavailable)
        page.refresh()
        assert page.empty.text() == "База недоступна"
        assert not page.details.toPlainText() and not page.rows
    page.refresh_button.click()
    assert page.table.isVisible()
    page.table.selectRow(0)
    student.logout()
    page.open_record()
    assert not page.rows and not page.details.toPlainText() and not page.details.isVisible()


def test_saved_session_includes_result_and_original_inputs(student, app):
    number = student.add_task("Доклад", "Базы данных", "Типы ключей", "2026-12-25")
    task = dict(student.get_task(number), score=86)
    snapshot = {"tasks": [task], "available_minutes": 45, "weights": [50, 30, 20]}
    result = {"recommended_task_id": number, "reason": "Ближайший срок", "warnings": [],
              "total_minutes": 25, "steps": [{"task_id": number, "minutes": 25, "action": "Подготовить слайды"}]}
    student.save_analysis(snapshot, result, "test")
    student.delete_tasks([number])
    page = HistoryPage(student)
    page.kind.setCurrentIndex(page.kind.findData("ИИ"))
    page.table.selectRow(0)
    page.open_record()
    text = page.details.toPlainText()
    assert text.index("Подготовить слайды") < text.index("Типы ключей")
    assert "86 из 100" in text and "Срочность 50%" in text
    assert "25 из 45 минут" in text
