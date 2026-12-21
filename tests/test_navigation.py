from PySide6.QtWidgets import QPushButton
from ui_tasks import TaskWindow, TaskFormDialog
from ui_analysis import AnalysisDialog
from ui_settings import SettingsPage


def test_sections_share_one_window_and_no_duplicate_ai_button(planner_factory, app):
    planner = planner_factory()
    planner.register('student', 'Учеба2026!', 'Учеба2026!')
    planner.login('student', 'Учеба2026!')
    window = TaskWindow(planner)
    window.resize(1440, 900)
    window.show()
    window.open_analysis()
    page = window.pages.currentWidget()
    assert isinstance(page, AnalysisDialog)
    assert not page.isWindow()
    assert page.window() is window
    assert not page.settings_button.isVisible()
    assert len([b for b in window.findChildren(QPushButton) if b.text() == 'ИИ-план учёбы']) == 1
    assert not page.parameters.isVisible()
    page.parameters_button.click()
    assert page.parameters.isVisible()
    assert not page.table.isColumnHidden(2)
    window.settings_nav.click()
    settings = window.pages.currentWidget()
    assert isinstance(settings, SettingsPage)
    assert not settings.isWindow()
    assert settings.tabs.currentIndex() == 0
    window.open_mail()
    assert window.pages.currentWidget() is settings
    assert settings.tabs.currentIndex() == 1
    assert len([b for b in window.findChildren(QPushButton) if b.text() == 'Настройки']) == 1
    assert len({name for _, name in window.navigation}) == len(window.navigation)
    window.show_tasks_page()
    assert window.pages.currentWidget() is window.tasks_page
    window.close()


def test_embedded_form_saves_and_returns_to_tasks(planner_factory, app):
    planner = planner_factory()
    planner.register('student', 'Учеба2026!', 'Учеба2026!')
    planner.login('student', 'Учеба2026!')
    window = TaskWindow(planner)
    window.add_task()
    page = window.pages.currentWidget()
    assert isinstance(page, TaskFormDialog)
    assert not page.isWindow()
    page.title.setText('Проверка новой навигации')
    page.subject.setText('Python')
    page.submit.click()
    assert window.pages.currentWidget() is window.tasks_page
    assert planner.list_tasks()[0]['title'] == 'Проверка новой навигации'
    assert window.table.rowCount() == 1
    window.close()
