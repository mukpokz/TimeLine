import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox

from demo_data import load_examples
from ui_admin import AdminDialog
from main import MainWindow


def test_examples_only_for_empty_current_user(planner_factory):
    service = planner_factory()
    service.register("student", "Учеба2026!", "Учеба2026!")
    service.login("student", "Учеба2026!")
    assert load_examples(service) == 10
    assert load_examples(service) == 0
    assert len(service.list_tasks()) == 10
    assert {t["status"] for t in service.list_tasks()} == {"Новая", "В работе", "Выполнена"}


def test_admin_ui_updates_real_accounts(planner_factory, monkeypatch):
    app = QApplication.instance() or QApplication([])
    service = planner_factory()
    service.register("admin", "Учеба2026!", "Учеба2026!")
    service.register("student", "Учеба2026!", "Учеба2026!")
    service.login("admin", "Учеба2026!")
    dialog = AdminDialog(service)
    dialog.table.selectRow(1)
    dialog.role.setCurrentIndex(dialog.role.findData("admin"))
    dialog.change_role()
    assert service.list_users()[1]["role"] == "admin"
    dialog.table.selectRow(1)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    dialog.toggle_block()
    assert service.list_users()[1]["blocked"] == 1
    dialog.close()
    app.processEvents()


def test_main_window_drops_private_view_after_logout(planner_factory):
    app = QApplication.instance() or QApplication([])
    service = planner_factory()
    service.register("admin", "Учеба2026!", "Учеба2026!")
    service.login("admin", "Учеба2026!")
    window = MainWindow(service)
    window.show_tasks()
    assert window.stack.currentWidget() is window.tasks
    window.tasks.logout()
    assert window.tasks is None
    assert window.stack.currentWidget() is window.auth
    assert service.user_id is None
    window.close()
    app.processEvents()
