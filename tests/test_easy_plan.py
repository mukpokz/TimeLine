from datetime import date, timedelta

import pytest
from PySide6.QtTest import QTest

from ai_settings import set_api_key
from ui_common import STYLE
from ui_tasks import TaskWindow


@pytest.fixture
def student(planner_factory, app):
    planner = planner_factory()
    planner.register("student", "Учёба123!", "Учёба123!")
    planner.login("student", "Учёба123!")
    return planner


def open_plan(student, app):
    window = TaskWindow(student)
    window.setStyleSheet(STYLE)
    window.resize(1050, 680)
    window.show()
    window.analysis_nav.click()
    app.processEvents()
    return window, window.pages.currentWidget()


def test_empty_plan_and_time_choices(student, app):
    window, page = open_plan(student, app)
    assert page.validation_button.isVisible()
    assert not page.history.isVisible() and not page.history_button.isVisible()
    assert not page.save_button.isVisible()
    assert not page.generate_button.isEnabled()
    assert page.time_buttons[60].isChecked()
    for duration in (30, 60, 90, 90):
        page.time_buttons[duration].click()
        assert page.minutes.value() == duration
        assert [m for m, button in page.time_buttons.items() if button.isChecked()] == [duration]
    page.minutes.setValue(47)
    assert not any(button.isChecked() for button in page.time_buttons.values())
    assert "Мои задачи" in page.message.text()
    assert not page.generate_button.isEnabled()
    assert "Настроить веса" in page.method_details.text()
    page.parameters_button.click()
    app.processEvents()
    assert page.parameters.isVisible()
    assert window.width() == 1050 and window.height() == 680
    assert page.minimumSizeHint().width() <= page.width()
    assert page.minimumSizeHint().height() <= page.height()
    window.close()


def test_plan_shows_save_after_reply_and_history_after_save(student, app):
    for title in ("Доклад", "Задачи по физике"):
        student.add_task(title, "Физика", "", date.today().isoformat())
    window, page = open_plan(student, app)
    requests = []

    def generate(snapshot):
        requests.append(snapshot)
        steps = [{"task_id": task["id"], "action": "Изучить условие", "minutes": 15}
                 for task in snapshot["tasks"]]
        return {"recommended_task_id": steps[0]["task_id"], "reason": "По рейтингу",
                "steps": steps, "total_minutes": 30, "warnings": []}

    page.generator = generate
    page.time_buttons[30].click()
    page.generate_button.click()
    assert "API-ключ" in page.message.text()
    assert not page.save_button.isVisible() and not requests
    set_api_key("test-key")
    page.generate_button.click()
    assert not page.save_button.isVisible()
    assert not page.time_buttons[90].isEnabled()
    for _ in range(300):
        if page.worker is None:
            break
        QTest.qWait(10)
    assert page.worker is None
    assert len(requests) == 1 and requests[0]["available_minutes"] == 30
    assert "Доклад" in page.plan.toPlainText() and "Задачи по физике" in page.plan.toPlainText()
    assert page.save_button.isVisible() and page.time_buttons[90].isEnabled()
    assert not page.history.isVisible()
    page.save_button.click()
    assert not page.save_button.isVisible()
    assert page.history.isVisible() and page.history_button.isVisible()
    page.parameters_button.click()
    app.processEvents()
    assert window.width() == 1050 and window.height() == 680
    assert page.minimumSizeHint().height() <= page.height()
    page.minutes.setValue(45)
    assert page.refresh()
    page.history.setCurrentIndex(1)
    page.history_button.click()
    assert page.time_buttons[30].isChecked() and page.minutes.value() == 30
    assert "Изучить условие" in page.plan.toPlainText()
    assert not page.save_button.isVisible() and len(requests) == 1
    window.close()


def test_priority_is_readable_and_weights_reset_without_network(student, app):
    first = student.add_task("Доклад", "БД", "", (date.today() + timedelta(days=1)).isoformat(), "Новая", 4, 3)
    second = student.add_task("Списки", "Python", "", (date.today() + timedelta(days=5)).isoformat(), "Новая", 5, 4)
    window, page = open_plan(student, app)
    assert page.table.isVisible() and not page.plan.isVisible()
    assert page.snapshot["tasks"][0]["id"] == first
    page.custom_time.click()
    assert page.minutes.isVisible()
    page.minutes.setValue(47)
    page.parameters_button.click()
    app.processEvents()
    assert all(not page.table.isColumnHidden(column) for column in range(6))
    assert "5 × 50 + 4 × 30 + 3 × 20" in page.method_details.text()
    assert page.table.horizontalScrollBar().maximum() == 0
    page.weight_boxes[0].setValue(20)
    assert not page.generate_button.isEnabled() and not page.recalculate_button.isEnabled()
    page.weight_boxes[1].setValue(60)
    page.recalculate_button.click()
    assert page.snapshot["tasks"][0]["id"] == second
    assert "88 из 100" in page.method_details.text()
    page.reset_button.click()
    page.recalculate_button.click()
    assert page.snapshot["tasks"][0]["id"] == first
    assert page.snapshot["available_minutes"] == 47
    page.time_buttons[30].click()
    assert not page.minutes.isVisible() and page.minutes.value() == 30
    assert not student.list_history(kind="ИИ")
    window.close()


def test_plan_keeps_draft_and_separates_snapshot_from_current_tasks(student, app):
    title = "Теги <b> и <i>"
    student.add_task(title, "HTML", "", date.today().isoformat())
    window, page = open_plan(student, app)
    set_api_key("test-key")

    def generate(snapshot):
        task_id = snapshot["tasks"][0]["id"]
        return {"recommended_task_id": task_id, "reason": "Срок сегодня", "total_minutes": 12,
                "steps": [{"task_id": task_id, "action": "Сравнить <h1> и <h2>", "minutes": 12}],
                "warnings": ["Нужна проверка"]}

    page.generator = generate
    page.custom_time.click()
    page.minutes.setValue(47)
    page.generate_button.click()
    for _ in range(300):
        if page.worker is None:
            break
        QTest.qWait(10)
    assert page.worker is None and page.plan.isVisible() and not page.table.isVisible()
    assert "12 из 47" in page.plan_title.text()
    for part in (title, "<h1>", "Срок сегодня", "Нужна проверка", "примерно"):
        assert part in page.plan.toPlainText()
    page.back_button.click()
    assert page.table.isVisible() and not student.list_analyses()
    page.view_button.click()
    assert page.save_button.isVisible()
    page.save_button.click()
    student.add_task("Второе задание", "HTML", "", date.today().isoformat())
    page.history.setCurrentIndex(1)
    page.history_button.click()
    assert page.plan.isVisible() and not page.save_button.isVisible()
    page.back_button.click()
    assert page.table.rowCount() == 1 and not page.generate_button.isVisible()
    page.parameters_button.click()
    assert all(field.isReadOnly() for field in page.weight_boxes)
    page.current_button.click()
    assert page.table.rowCount() == 2 and page.generate_button.isVisible()
    assert all(not field.isReadOnly() for field in page.weight_boxes)
    assert len(student.list_analyses()) == 1
    window.close()


def test_three_saved_cases_are_accessible_in_place(student, app):
    window, page = open_plan(student, app)
    page.validation_button.click()
    checks = window.pages.currentWidget()
    app.processEvents()
    assert len(checks.records) == 3 and checks.window() is window
    assert "Повторные запросы не отправлялись" in checks.message.text()
    bar = checks.results.verticalScrollBar()
    positions = []
    for jump in checks.case_buttons:
        jump.click()
        app.processEvents()
        positions.append(bar.value())
    assert positions[0] < positions[1] < positions[2]
    checks.close_button.click()
    assert window.pages.currentWidget().generate_button.isVisible()
    assert not student.list_history(kind="ИИ")
    window.close()
