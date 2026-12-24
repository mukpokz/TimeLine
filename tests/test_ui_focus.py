"""Путь от списка задач до календаря на отдельной схеме PostgreSQL."""
from datetime import date, timedelta

import pytest
from PySide6.QtWidgets import QFileDialog, QMessageBox, QPushButton

import ui_focus
from focus import FocusTimer
from ui_common import STYLE
from ui_tasks import TaskWindow


@pytest.fixture
def workspace(planner_factory, app):
    db = planner_factory()
    db.register("student", "Учёба123!", "Учёба123!")
    db.login("student", "Учёба123!")
    win = TaskWindow(db)
    win.setStyleSheet(STYLE)
    win.resize(1050, 680)
    win.show()
    app.processEvents()
    return win


def due(n):
    return (date.today() + timedelta(days=n)).isoformat()


def test_empty_and_filters(workspace, app):
    win = workspace
    win.focus_nav.click()
    page = win.focus_page
    assert not page.start.isEnabled() and not page.export.isEnabled()
    assert page.add.isVisible()
    win.planner.add_task("Просрочено", "Анализ", "", due(-1))
    win.planner.add_task("Новый отчёт", "Физика", "", due(2))
    win.planner.add_task("Архив", "Физика", "", due(2), "Выполнена")
    page.reload()
    page.filters[2].click()
    assert page.list.count() == 1 and page.selected["title"] == "Новый отчёт"
    page.filters[0].click()
    assert page.selected is None and not page.complete.isEnabled()
    page.filters["late"].click()
    assert page.selected["title"] == "Просрочено"
    page.filters[None].click()
    assert page.list.count() == 2
    app.processEvents()
    assert win.width() <= 1050 and win.height() <= 680


def test_timer_navigation_history_and_consent(workspace, monkeypatch):
    win = workspace
    db = win.planner
    db.add_task("Задание", "История", "", due(0))
    win.open_focus()
    page = win.focus_page
    now = [0]
    monkeypatch.setattr(ui_focus, "FocusTimer", lambda s: FocusTimer(s, clock=lambda: now[0]))
    page.presets[15].click()
    page.start.click()
    win.tasks_nav.click()
    now[0] = 60
    win.focus_nav.click()
    assert win.focus_page is page
    page.start.click()
    assert page.session.paused and page.session.remaining() == 840
    now[0] += 90
    page.start.click()
    now[0] += 840
    page.update_time()
    page.update_time()
    assert not page.tick.isActive()
    log = db.list_history(kind="Фокус")
    assert len(log) == 1 and log[0]["details"] == "Задание" and "15 мин" in log[0]["action"]
    assert db.list_tasks()[0]["status"] == "Новая"
    for answer, status in [(QMessageBox.StandardButton.No, "Новая"),
                           (QMessageBox.StandardButton.Yes, "Выполнена")]:
        monkeypatch.setattr(QMessageBox, "question", lambda *a: answer)
        page.complete.click()
        assert db.list_tasks()[0]["status"] == status
    assert page.list.count() == 0 and page.session is None


def test_calendar_is_personal_and_all_active(workspace, tmp_path, monkeypatch):
    win = workspace
    db = win.planner
    db.add_task("Лекция", "Базы данных", "Скрытая заметка", due(1))
    db.add_task("Проект", "Архитектура", "", due(10))
    db.add_task("Архив", "Физика", "", due(2), "Выполнена")
    db.register("other", "Учёба123!", "Учёба123!")
    db.login("other", "Учёба123!")
    db.add_task("Чужая запись", "Физика", "", due(1))
    db.login("student", "Учёба123!")
    win.open_focus()
    page = win.focus_page
    page.filters[1].click()
    assert page.list.count() == 1
    path = tmp_path / "Сроки"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
    page.export.click()
    saved = path.with_suffix(".ics")
    result = saved.read_text(encoding="utf-8")
    assert result.count("BEGIN:VEVENT") == 2
    assert "Лекция" in result and "Проект" in result
    assert all(x not in result for x in ("Чужая запись", "Архив", "Скрытая заметка"))
    saved.write_text("Мой файл", encoding="utf-8")
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.No)
    page.export.click()
    assert saved.read_text(encoding="utf-8") == "Мой файл"


def test_open_selected_and_keep_session(workspace, monkeypatch):
    win = workspace
    db = win.planner
    db.add_task("Доклад", "Практика", "", due(0))
    db.add_task("Слайды", "Проект", "", due(4))
    win.refresh()
    win.table.selectRow(1)
    next(b for b in win.tasks_page.findChildren(QPushButton) if b.text() == "Начать занятие").click()
    page = win.focus_page
    assert page.selected["title"] == "Слайды"
    page.start.click()
    timer = page.session
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.No)
    page.filters[0].click()
    assert page.session is timer and page.selected["title"] == "Слайды"
    db.set_status(page.selected["id"], "Выполнена")
    win.tasks_nav.click()
    assert page.session is None and not page.tick.isActive()
    win.focus_nav.click()
    assert page.selected["title"] == "Доклад"
