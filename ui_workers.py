from PySide6.QtCore import QThread,Signal
from ai_service import AIError
from mail_service import MailError
from cloud_service import CloudError
from planner import ValidationError, StorageError, AccessError


class RequestWorker(QThread):
    completed=Signal(object)
    failed=Signal(str)

    def __init__(self, parent, operation, completed, failed, finished):
        super().__init__(parent)
        self.operation = operation
        self.completed.connect(completed)
        self.failed.connect(failed)
        self.finished.connect(finished)
        self.finished.connect(self.deleteLater)

    def run(self):
        try:
            self.completed.emit(self.operation())
        except (AIError, MailError, CloudError, ValidationError, StorageError, AccessError) as error:
            self.failed.emit(str(error))
        except Exception:
            self.failed.emit("Запрос не удалось выполнить. Проверьте настройки и повторите попытку.")
