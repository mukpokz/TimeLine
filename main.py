import argparse
from pathlib import Path
import sys
import cloud_service

from PySide6.QtCore import QLocale, QThread, QCoreApplication, QEvent, QTimer
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication, QMainWindow, QStackedWidget, QMessageBox

from planner import Planner, StorageError, AccessError
from mail_service import clear_sender, restore_sender
from ai_settings import set_api_key, set_model
from ui_auth import AuthWindow
from ui_tasks import TaskWindow
from ui_common import STYLE, feedback


class MainWindow(QMainWindow):
    def __init__(self, planner):
        super().__init__()
        self.planner = planner
        self.setWindowTitle("TimeLine - Учебный ИИ-планировщик")
        self.setMinimumSize(1050, 680)
        area = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1440, area.width() - 20), min(900, area.height() - 45))
        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)
        self.auth = AuthWindow(planner)
        self.auth.authenticated.connect(self.show_tasks)
        self.stack.addWidget(self.auth)
        self.tasks = None
        self.session_timer = QTimer(self)
        self.session_timer.timeout.connect(self.check_session)
        self.session_timer.start(500)

    def check_session(self):
        if self.tasks is None or self.planner.user_id is not None:
            return
        if any(worker.isRunning() for worker in self.tasks.findChildren(QThread)):
            return
        self.show_login()
        feedback(self.auth.error, "Сеанс завершён. Войдите снова.", "error")

    def show_tasks(self):
        try:
            user = self.planner.current_user()
            if cloud_service.enabled():
                clear_sender()
                cloud_service.bind(user)
            else:
                restore_sender(user["mail_profile"])
            self.tasks = TaskWindow(self.planner)
        except (StorageError, AccessError) as error:
            self.show_login()
            feedback(self.auth.error, str(error), "error")
            return
        self.tasks.logged_out.connect(self.show_login)
        self.stack.addWidget(self.tasks)
        self.stack.setCurrentWidget(self.tasks)

    def show_login(self):
        self.planner.logout()
        cloud_service.clear_session()
        clear_sender()
        set_api_key("")
        set_model("")
        self.auth.username.clear()
        self.auth.show_login()
        self.auth.clear_login()
        feedback(self.auth.error, "Вы вышли из аккаунта.", "success")
        self.stack.setCurrentWidget(self.auth)
        if self.tasks is not None:
            self.stack.removeWidget(self.tasks)
            self.tasks.deleteLater()
            self.tasks = None

    def closeEvent(self, event):
        if any(worker.isRunning() for worker in self.findChildren(QThread)):
            QMessageBox.information(self, "Выполняется запрос", "Дождитесь завершения запроса перед выходом.")
            event.ignore()
            return
        if self.tasks is not None and not self.tasks.can_navigate():
            event.ignore()
            return
        event.accept()


def main():
    parser = argparse.ArgumentParser(description="Учебный планировщик с ИИ")
    parser.add_argument("--dsn", help="Подключение PostgreSQL")
    args = parser.parse_args()
    app = QApplication(sys.argv[:1])
    for font_path in (Path(__file__).resolve().parent / "assets" / "fonts").glob("*.ttf"):
        QFontDatabase.addApplicationFont(str(font_path))
    app.setFont(QFont("Golos Text", 11))
    QLocale.setDefault(QLocale(QLocale.Language.Russian))
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    app.setApplicationName("TimeLine")
    try:
        planner = Planner(args.dsn)
    except StorageError as error:
        QMessageBox.critical(None, "База данных", str(error) + "\nПроверьте запуск PostgreSQL и параметры подключения в TIMELINE_DSN или data/connection.json.")
        return 1
    window = MainWindow(planner)
    window.show()
    
    def finish_workers():
        for worker in window.findChildren(QThread):
            if worker.isRunning():
                worker.wait()
    app.aboutToQuit.connect(finish_workers)
    result = app.exec()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    return result


if __name__ == "__main__":
    sys.exit(main())
