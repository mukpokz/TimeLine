from threading import Event

import pytest
from PySide6.QtCharts import QChartView, QPieSeries
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog, QLabel, QMessageBox, QScrollArea

from ui_admin import AdminDialog
from ui_common import STYLE
from ui_tasks import TaskDetailDialog, TaskFormDialog, TaskWindow


@pytest.fixture
def account(planner_factory, app):
    planner = planner_factory()
    planner.register("student", "Учёба123!", "Учёба123!")
    planner.login("student", "Учёба123!")
    return planner


def workspace(account, app):
    window = TaskWindow(account)
    window.setStyleSheet(STYLE)
    window.resize(1050, 680)
    window.show()
    app.processEvents()
    return window


def test_single_confirmation_when_discarding_plan(account, app, monkeypatch):
    account.add_task("Лабораторная", "Физика", "", "2026-12-24")
    window = workspace(account, app)
    window.table.selectRow(0)
    window.open_selected()
    detail = window.pages.currentWidget()
    detail.plan.setPlainText("Черновик")
    prompts = []

    def answer(*args):
        prompts.append(args[1])
        return QMessageBox.StandardButton.No if len(prompts) == 1 else QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", answer)
    detail.close_button.click()
    assert window.pages.currentWidget() is detail and detail.isVisible()
    detail.close_button.click()
    assert window.pages.currentWidget() is window.tasks_page
    assert len(prompts) == 2


def test_creation_errors_and_success_visible_with_filters(account, app):
    window = workspace(account, app)
    window.search.setText("Тест")
    window.add_task()
    form = window.pages.currentWidget()
    form.submit.click()
    app.processEvents()
    assert form.error.isVisible() and form.error.text()
    assert not form.findChild(QScrollArea).isAncestorOf(form.error)
    form.title.setText("Доклад")
    form.subject.setText("Математика")
    form.submit.click()
    assert "фильтрами" in window.summary.text()
    assert window.table.rowCount() == 0
    window.reset_filters()
    window.table.selectRow(0)
    window.edit_selected()
    form = window.pages.currentWidget()
    form.title.setText("Реферат")
    form.submit.click()
    assert "сохранена" in window.summary.text()
    assert window.selected_id() == account.list_tasks()[0]["id"]


def test_attachment_limit_before_reading(account, app, monkeypatch):
    form = TaskFormDialog(account)
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *args: (["a.txt"] * 4, ""))
    monkeypatch.setattr("ui_tasks.read_attachment", lambda path: pytest.fail("Лишние файлы не читаются"))
    form.add_attachments()
    assert not form.attachments and "3" in form.error.text()


def test_navigation_does_not_rename_task_matching_button_caption(account, app):
    task_id = account.add_task("Закрыть", "БД", "", "2026-12-24")
    window = workspace(account, app)
    window.table.selectRow(0)
    window.edit_selected()
    form = window.pages.currentWidget()
    assert form.title.text() == "Закрыть"
    form.submit.click()
    assert account.get_task(task_id)["title"] == "Закрыть"


def test_deleted_task_does_not_allow_cached_attachment_export(account, app, monkeypatch, tmp_path):
    task_id = account.add_task("Слайды", "БД", "", "2026-12-24", attachments=[("a.txt", "text/plain", b"text")])
    detail = TaskDetailDialog(account, task_id)
    account.delete_task(task_id)
    output = tmp_path / "a.txt"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(output), ""))
    detail.save_attachment()
    assert not output.exists()
    assert detail.message.objectName() == "error"


def test_changed_task_does_not_send_unseen_text_to_ai(account, app):
    task_id = account.add_task("Слайды", "БД", "", "2026-12-24")
    detail = TaskDetailDialog(account, task_id, generator=lambda *args: "Лишний запрос")
    account.update_task(task_id, "Слайды", "БД", "Новый текст", "2026-12-24", "Новая")
    detail.start_request()
    assert detail.worker is None and "изменились" in detail.message.text()


def test_blocked_mid_request_defers_navigation_and_preserves_saved_plan(account, app, planner_factory):
    student = planner_factory()
    user_id = student.register("member", "Учёба123!", "Учёба123!")
    student.login("member", "Учёба123!")
    task_id = student.add_task("Задание", "БД", "", "2026-12-24")
    student.save_plan(task_id, "Сохранённый план")
    window = workspace(student, app)
    window.table.selectRow(0)
    window.open_selected()
    detail = window.pages.currentWidget()
    release = Event()
    exits = []
    window.logged_out.connect(lambda: exits.append(True))

    def generate(title, description):
        release.wait(3)
        return "Новый ответ"

    detail.generator = generate
    detail.start_request()
    try:
        account.set_blocked(user_id, True)
        window.stats_nav.click()
        window.settings_nav.click()
        window.logout()
        assert not exits and window.pages.currentWidget() is detail
    finally:
        release.set()
        for _ in range(300):
            QTest.qWait(10)
            if detail.worker is None:
                break
    assert detail.worker is None and detail.plan.toPlainText() == "Сохранённый план"
    window.stats_nav.click()
    assert exits
    account.set_blocked(user_id, False)
    student.login("member", "Учёба123!")
    assert student.get_task(task_id)["ai_plan"] == "Сохранённый план"


def test_open_forms_do_not_overwrite_newer_data(account, app):
    task_id = account.add_task("Презентация", "БД", "", "2026-12-24")
    edit = TaskFormDialog(account, task_id)
    detail = TaskDetailDialog(account, task_id)
    account.update_task(task_id, "Исправлено", "БД", "", "2026-12-25", "В работе")
    edit.title.setText("Другая версия")
    edit.submit.click()
    detail.plan.setPlainText("Новый план")
    detail.save_button.click()
    task = account.get_task(task_id)
    assert task["title"] == "Исправлено" and not task["ai_plan"]
    assert edit.error.text() and detail.message.objectName() == "error"


def test_workspace_with_real_theme_and_long_task_names(account, app):
    task_id = account.add_task("Д" * 200, "Предмет" * 11, "Описание задания", "2026-12-24")
    account.save_plan(task_id, "Выполнить задание")
    window = workspace(account, app)
    cell = window.table.cellWidget(0, 0)
    title = cell.findChild(QLabel, "taskTitle")
    description = cell.findChild(QLabel, "small")
    assert description.geometry().top() - title.geometry().bottom() >= 7
    assert description.geometry().bottom() < cell.height()
    window.table.selectRow(0)
    window.open_selected()
    app.processEvents()
    detail = window.pages.currentWidget()
    assert detail.findChild(QScrollArea).horizontalScrollBar().maximum() == 0
    assert detail.plan.geometry().bottom() < detail.plan.parentWidget().height()
    hint = next(item for item in detail.findChildren(QLabel) if item.text().startswith("План можно"))
    assert hint.height() >= hint.heightForWidth(hint.width())


def test_stats_show_six_distinguishable_categories(account, app):
    for index in range(7):
        account.add_task("Реферат", "Ф" * 79 + str(index), "", "2026-12-24")
    window = workspace(account, app)
    window.open_stats()
    app.processEvents()
    stats = window.pages.currentWidget()
    assert stats.findChild(QScrollArea).horizontalScrollBar().maximum() == 0
    charts = stats.findChildren(QChartView)
    pie = next(view.chart().series()[0] for view in charts if isinstance(view.chart().series()[0], QPieSeries))
    assert len({item.color().name() for item in pie.slices()}) == 6
    assert pie.slices()[-1].value() == 2


def test_admin_clearing_selection_disables_account_changes(account, app):
    account.register("second", "Учёба123!", "Учёба123!")
    page = AdminDialog(account)
    page.table.selectRow(1)
    page.role.setCurrentIndex(page.role.findData("admin"))
    assert page.change_button.isEnabled()
    page.table.clearSelection()
    assert not page.block_button.isEnabled()
    assert not page.change_button.isEnabled()
