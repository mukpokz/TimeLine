from PySide6.QtCore import Signal
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout

import cloud_service
from ui_common import SPAM_HINT, button, feedback, label
from ui_forms import form_field, text_field
from ui_workers import RequestWorker
from validation import valid_email


def valid_code(code):
    return len(code) == 6 and code.isascii() and code.isdigit()


class RequestPage(QWidget):
    def __init__(self):
        super().__init__()
        self.worker = None
        self.mail_hint = label(SPAM_HINT, "small", True)
        self.mail_hint.hide()

    def request(self, operation, callback, status):
        if self.worker is not None:
            return
        self.callback = callback
        self.setEnabled(False)
        feedback(self.message, status)
        self.worker = RequestWorker(self, operation,
                                    self.request_completed, self.request_failed, self.request_finished)
        self.worker.start()

    def request_completed(self, result):
        self.result = result

    def request_failed(self, message):
        self.callback = None
        if message == cloud_service.ERRORS["cooldown"]:
            self.mail_hint.show()
        feedback(self.message, message, "error")

    def request_finished(self):
        self.worker = None
        self.setEnabled(True)
        callback = self.callback
        self.callback = None
        if callback:
            result = self.result
            self.result = None
            callback(result)


class EmailCode(QWidget):
    active = Signal(bool)
    verified = Signal(str, str)

    def __init__(self, page, purpose):
        super().__init__(page)
        self.page = page
        self.purpose = purpose
        self.email = ""
        self.challenge = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.code = text_field("6 цифр")
        self.code.setMaxLength(6)
        self.code.returnPressed.connect(self.check)
        layout.addWidget(form_field("Код из письма", self.code))
        caption = "Подтвердить и создать аккаунт" if purpose == "register" else "Подтвердить почту"
        self.confirm = button(caption, self.check, True)
        layout.addWidget(self.confirm)
        actions = QHBoxLayout()
        self.resend = button("Отправить ещё раз", self.send)
        self.cancel = button("Назад", self.clear)
        actions.addWidget(self.cancel)
        actions.addWidget(self.resend)
        layout.addLayout(actions)
        self.hide()

    def start(self, email):
        if self.page.worker is not None or self.challenge:
            return
        if not valid_email(email):
            feedback(self.page.message, "Укажите корректный адрес почты.", "error")
            return
        if not email.isascii():
            feedback(self.page.message, "Для получения кода укажите адрес почты на латинице.", "error")
            return
        self.email = email
        self.send()

    def send(self):
        email = self.email
        purpose = self.purpose
        self.page.request(lambda: cloud_service.request_code(email, purpose), self.sent, "Отправляем код…")

    def sent(self, challenge):
        self.challenge = challenge
        self.active.emit(True)
        self.show()
        self.page.mail_hint.show()
        self.code.clear()
        self.code.setFocus()
        address = "\u200b".join(self.email[i:i + 24] for i in range(0, len(self.email), 24))
        feedback(self.page.message, f"Код отправлен на {address}.", "success")

    def check(self):
        if not self.challenge or self.page.worker is not None:
            return
        code = self.code.text()
        if not valid_code(code):
            self.code.setFocus()
            feedback(self.page.message, "Введите шесть цифр из письма.", "error")
            return
        args = self.email, self.purpose, self.challenge, code
        self.page.request(lambda: cloud_service.verify_code(*args), self.accept, "Проверяем код…")

    def accept(self, token):
        email = self.email
        self.clear()
        self.verified.emit(email, token)

    def clear(self):
        if self.page.worker is not None:
            return
        self.hide()
        self.page.mail_hint.hide()
        self.code.clear()
        self.email = ""
        self.challenge = ""
        feedback(self.page.message)
        self.active.emit(False)
