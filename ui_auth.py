from PySide6.QtCore import Signal,Qt
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QCheckBox,QFrame,QStackedWidget

import cloud_service
from planner import ValidationError,AccessError,StorageError,password_errors
from ui_common import label,button,panel,logo_widget,feedback
from ui_forms import text_field,form_field,scroll_page
from ui_verification import RequestPage, EmailCode, valid_code
from mail_service import clear_sender, send_reset
from validation import valid_email


def validate_password(password, confirmation):
    if password != confirmation:
        raise ValidationError("Пароли не совпадают.")
    errors = password_errors(password)
    if errors:
        raise ValidationError("Пароль: " + ", ".join(errors) + ".")


class RegisterPage(RequestPage):
    registered=Signal(str)
    cancelled=Signal()

    def __init__(self,planner):
        super().__init__()
        self.planner=planner
        self.cloud = cloud_service.enabled()
        self.session_only = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(10)
        outer.addWidget(label("Создать аккаунт","heading"))
        self.details = QWidget()
        outer.addWidget(self.details)
        content=QVBoxLayout(self.details)
        content.setContentsMargins(0,0,0,0)
        content.setSpacing(10)
        self.full_name=text_field("Ваше имя")
        self.full_name.setMaxLength(100)
        self.email=text_field("name@gmail.com")
        self.email.setMaxLength(254)
        self.username=text_field("student_01")
        self.username.setMaxLength(32)
        self.password=text_field("Не менее 8 символов",True)
        self.confirm=text_field("Введите пароль ещё раз",True)
        identity=QHBoxLayout()
        identity.setSpacing(12)
        identity.addWidget(form_field("Имя",self.full_name))
        identity.addWidget(form_field("Логин",self.username))
        content.addLayout(identity)
        for caption,field in (("Почта",self.email),("Пароль",self.password),("Повтор пароля",self.confirm)):
            content.addWidget(form_field(caption,field))
        self.show_password=QCheckBox("Показать пароль")
        self.show_password.toggled.connect(self.toggle_password)
        content.addWidget(self.show_password)
        self.password_rules="От 8 символов: заглавная и строчная буквы, цифра и спецсимвол. Можно использовать кириллицу."
        self.feedback=label(self.password_rules,"small",True)
        self.feedback.setMinimumHeight(38)
        content.addWidget(self.feedback)
        self.error=label("","error",True)
        self.error.hide()
        self.message = self.error
        outer.addWidget(self.error)
        outer.addWidget(self.mail_hint)
        self.email.textChanged.connect(self.mail_hint.hide)
        self.submit=button("Получить код на почту" if self.cloud else "Создать аккаунт",self.save,True)
        outer.addWidget(self.submit)
        self.verification = EmailCode(self, "register")
        self.verification.active.connect(self.details.setHidden)
        self.verification.active.connect(self.submit.setHidden)
        self.verification.verified.connect(self.create_account)
        outer.addWidget(self.verification)
        self.back=button("Уже есть аккаунт? Войти",self.cancelled.emit)
        self.back.setObjectName("ghost")
        outer.addWidget(self.back)
        self.password.textChanged.connect(self.check_password)
        self.confirm.returnPressed.connect(self.save)
        fields = (self.full_name, self.username, self.email, self.password, self.confirm)
        for field, next_field in zip(fields, fields[1:]):
            field.returnPressed.connect(next_field.setFocus)
            QWidget.setTabOrder(field, next_field)

    def toggle_password(self,checked):
        for field in (self.password,self.confirm):
            field.setEchoMode(field.EchoMode.Normal if checked else field.EchoMode.Password)

    def check_password(self):
        errors=password_errors(self.password.text())
        if not self.password.text():
            feedback(self.feedback,self.password_rules,"small")
        elif errors:
            feedback(self.feedback,"Ещё нужно: "+", ".join(errors)+".","small")
        else:
            feedback(self.feedback,"Пароль соответствует требованиям.","success")

    def clear_secrets(self):
        self.verification.clear()
        self.password.clear()
        self.confirm.clear()
        self.show_password.setChecked(False)
        feedback(self.error)

    def save(self):
        if self.worker is not None or self.verification.challenge:
            return
        try:
            if not self.full_name.text().strip():
                self.full_name.setFocus()
                raise ValidationError("Введите имя.")
            if not valid_email(self.email.text().strip()):
                self.email.setFocus()
                raise ValidationError("Введите корректный адрес почты.")
            if self.cloud:
                username = self.username.text().strip()
                if not 3 <= len(username) <= 32 or not all(c.isalnum() or c in "_.-" for c in username):
                    self.username.setFocus()
                    raise ValidationError("Логин: 3–32 символа, буквы, цифры, точка, дефис или подчёркивание.")
                validate_password(self.password.text(), self.confirm.text())
                self.show_password.setChecked(False)
                self.verification.start(self.email.text().strip())
                return
        except ValidationError as error:
            feedback(self.error, str(error), "error")
            return
        self.create_account(self.email.text().strip(), "")

    def create_account(self, email, token):
        if self.cloud and (not token or self.email.text().strip() != email):
            feedback(self.error, "Подтвердите адрес почты ещё раз.", "error")
            return
        try:
            user_id = self.planner.register(self.username.text(),self.password.text(),self.confirm.text(),self.full_name.text(),email)
        except (ValidationError,StorageError) as error:
            feedback(self.error,str(error),"error")
            return
        if self.cloud:
            try:
                self.session_only = not cloud_service.remember(self.planner.mail_profile(user_id), email, token)
            except (AccessError, StorageError):
                self.session_only = True
        username=self.username.text().strip()
        self.clear_secrets()
        self.registered.emit(username)


class ResetPage(RequestPage):
    mail_requested=Signal()
    cancelled=Signal()
    completed=Signal()

    def __init__(self,planner):
        super().__init__()
        self.planner=planner
        self.cloud = cloud_service.enabled()
        self.challenge = ""
        layout=QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(10)
        layout.addWidget(label("Восстановить пароль","heading"))
        layout.addWidget(label("Восстановление доступно для аккаунтов на этом компьютере. Укажите почту из профиля.","muted",True))
        self.email=text_field("Адрес вашей почты")
        self.email.setMaxLength(254)
        self.email.textChanged.connect(self.email_changed)
        self.code=text_field("6 цифр из письма")
        self.code.setMaxLength(6)
        self.password=text_field("Новый пароль",True)
        self.confirm=text_field("Повторите новый пароль",True)
        layout.addWidget(form_field("1. Почта аккаунта",self.email))
        self.send_button=button("Получить код",self.send_code)
        self.mail_button=button("Настройки почты",self.mail_requested.emit)
        self.mail_button.setObjectName("ghost")
        self.mail_button.setHidden(self.cloud)
        actions=QHBoxLayout()
        actions.addWidget(self.send_button)
        actions.addWidget(self.mail_button)
        layout.addLayout(actions)
        layout.addWidget(self.mail_hint)
        for title,field in (("2. Код из письма",self.code),("Новый пароль",self.password),("Повтор пароля",self.confirm)):
            layout.addWidget(form_field(title,field))
        self.message=label("","muted",True)
        self.message.hide()
        layout.addWidget(self.message)
        self.submit=button("Сохранить новый пароль",self.reset,True)
        layout.addWidget(self.submit)
        self.back=button("Вернуться ко входу",self.cancelled.emit)
        self.back.setObjectName("ghost")
        layout.addWidget(self.back)
        self.email.returnPressed.connect(self.send_code)
        self.code.returnPressed.connect(self.password.setFocus)
        self.password.returnPressed.connect(self.confirm.setFocus)
        self.confirm.returnPressed.connect(self.reset)

    def email_changed(self):
        self.mail_hint.hide()
        if self.cloud and self.challenge:
            cloud_service.forget_reset(self.planner)
            self.challenge = ""
            self.code.clear()
            feedback(self.message)

    def send_code(self):
        if self.worker is not None:
            return
        if not valid_email(self.email.text().strip()):
            feedback(self.message,"Проверьте адрес почты.","error")
            self.email.setFocus()
            return
        email=self.email.text().strip()
        if self.cloud and not email.isascii():
            feedback(self.message, "Для получения кода укажите адрес почты на латинице.", "error")
            self.email.setFocus()
            return
        send = cloud_service.begin_reset if self.cloud else send_reset
        self.request(lambda: send(self.planner, email), self.code_sent, "Отправляем код…")

    def code_sent(self,message):
        if self.cloud:
            self.challenge = message
            self.code.clear()
            message = "Если аккаунт найден на этом компьютере, код придёт на почту. Срок действия кода 10 минут."
        feedback(self.message,message,"success")
        self.mail_hint.show()
        self.code.setFocus()

    def clear_secrets(self):
        self.mail_hint.hide()
        if self.cloud:
            cloud_service.forget_reset(self.planner)
        self.challenge = ""
        for field in (self.password, self.confirm, self.code):
            field.clear()

    def reset(self):
        if self.worker is not None:
            return
        if not valid_email(self.email.text().strip()):
            self.email.setFocus()
            feedback(self.message,"Введите почту аккаунта.","error")
            return
        if self.cloud and not self.challenge:
            feedback(self.message, "Сначала получите код на эту почту.", "error")
            self.send_button.setFocus()
            return
        if not valid_code(self.code.text()):
            self.code.setFocus()
            feedback(self.message,"Введите шесть цифр из письма.","error")
            return
        try:
            if self.cloud:
                validate_password(self.password.text(), self.confirm.text())
                args = (self.planner, self.email.text().strip(), self.challenge, self.code.text(),
                        self.password.text(), self.confirm.text())
                self.request(lambda: cloud_service.finish_reset(*args), self.reset_done, "Проверяем код…")
                return
            self.planner.reset_password(self.email.text(),self.code.text(),self.password.text(),self.confirm.text())
        except (ValidationError,StorageError) as error:
            feedback(self.message,str(error),"error")
            return
        self.reset_done(None)

    def reset_done(self, result):
        self.clear_secrets()
        self.completed.emit()


class AuthWindow(QWidget):
    authenticated=Signal()

    def __init__(self,planner):
        super().__init__()
        self.planner=planner
        self.setObjectName("page")
        outer=QHBoxLayout(self)
        outer.setContentsMargins(24,24,24,24)
        outer.setSpacing(26)
        brand=QFrame()
        brand.setObjectName("brand")
        brand.setMinimumWidth(300)
        content=QVBoxLayout(brand)
        content.setContentsMargins(36,36,36,32)
        content.addWidget(logo_widget(200))
        content.addStretch()
        content.addWidget(label("Учёба\nпо вашему плану","brandHero"))
        content.addSpacing(14)
        content.addWidget(label("Задачи, сроки и помощь ИИ в одном пространстве.","brandMuted",True))
        content.addStretch()
        content.addWidget(label("Ескендиров Масуд и Беркиндиев Даурен\nИС-24, Б-1","small",True))
        outer.addWidget(brand,4)
        self.pages=QStackedWidget()
        outer.addWidget(self.pages,5)
        login=QWidget()
        form=QVBoxLayout(login)
        form.setContentsMargins(0,0,0,0)
        form.setSpacing(12)
        form.addWidget(label("Войти в TimeLine","heading"))
        form.addWidget(label("Аккаунты и задачи хранятся на этом компьютере.", "small", True))
        self.username=text_field("Логин или адрес почты")
        self.username.setMaxLength(254)
        self.password=text_field("Ваш пароль",True)
        form.addWidget(form_field("Логин или почта",self.username))
        form.addWidget(form_field("Пароль",self.password))
        self.show_password=QCheckBox("Показать пароль")
        self.show_password.toggled.connect(lambda state:self.password.setEchoMode(self.password.EchoMode.Normal if state else self.password.EchoMode.Password))
        options=QHBoxLayout()
        options.addWidget(self.show_password)
        options.addStretch()
        reset=button("Забыли пароль?",self.show_reset)
        reset.setObjectName("ghost")
        options.addWidget(reset)
        form.addLayout(options)
        self.error=label("","error",True)
        self.error.hide()
        form.addWidget(self.error)
        self.submit=button("Войти",self.login,True)
        form.addWidget(self.submit)
        self.register_button=button("Создать аккаунт",self.register)
        form.addWidget(self.register_button)
        self.login_page=self.add_form(login)
        self.registration=RegisterPage(planner)
        self.registration.cancelled.connect(self.show_login)
        self.registration.registered.connect(self.registered)
        self.register_page=self.add_form(self.registration)
        self.reset_form=ResetPage(planner)
        self.reset_form.mail_requested.connect(self.show_mail)
        self.reset_form.cancelled.connect(self.show_login)
        self.reset_form.completed.connect(self.password_reset)
        self.reset_page=self.add_form(self.reset_form)
        self.mail_form=None
        self.mail_page=None
        self.password.returnPressed.connect(self.login)
        self.username.returnPressed.connect(self.password.setFocus)

    def add_form(self,form):
        page=QWidget()
        page_layout=QVBoxLayout(page)
        page_layout.setContentsMargins(0,8,0,8)
        page_layout.addStretch()
        card,layout=panel(28,0)
        card.setMinimumWidth(410)
        card.setMaximumWidth(500)
        layout.addWidget(form)
        page_layout.addWidget(card,alignment=Qt.AlignmentFlag.AlignHCenter)
        page_layout.addStretch()
        scroll=scroll_page(page)
        self.pages.addWidget(scroll)
        return scroll

    def login(self):
        if not self.username.text().strip() or not self.password.text():
            feedback(self.error,"Введите логин или почту и пароль.","error")
            field=self.username if not self.username.text().strip() else self.password
            field.setFocus()
            return
        try:
            self.planner.login(self.username.text(),self.password.text())
        except (AccessError,StorageError) as error:
            feedback(self.error,str(error),"error")
            self.password.setFocus()
            self.password.selectAll()
            return
        self.clear_login()
        self.authenticated.emit()

    def clear_login(self):
        self.password.clear()
        self.show_password.setChecked(False)
        feedback(self.error)

    def register(self):
        self.clear_login()
        self.registration.clear_secrets()
        self.pages.setCurrentWidget(self.register_page)
        self.register_page.verticalScrollBar().setValue(0)
        self.registration.full_name.setFocus()

    def show_login(self):
        if any(form is not None and form.worker is not None for form in (self.registration, self.reset_form, self.mail_form)):
            return
        if self.mail_form is not None:
            clear_sender()
        self.registration.clear_secrets()
        self.reset_form.clear_secrets()
        for field in (self.registration.username, self.registration.email, self.registration.full_name, self.reset_form.email):
            field.clear()
        feedback(self.reset_form.message)
        if self.mail_form is not None:
            self.mail_form.password.clear()
            self.mail_form.email.clear()
            feedback(self.mail_form.message)
        self.pages.setCurrentWidget(self.login_page)
        self.login_page.verticalScrollBar().setValue(0)
        self.password.setFocus()

    def registered(self,username):
        self.username.setText(username)
        message = "Аккаунт создан. Введите пароль для входа."
        if self.registration.session_only:
            message += " При следующем запуске может потребоваться подтверждение почты в профиле."
        feedback(self.error, message, "success")
        self.show_login()

    def show_reset(self):
        self.clear_login()
        if valid_email(self.username.text().strip()):
            self.reset_form.email.setText(self.username.text().strip())
        self.pages.setCurrentWidget(self.reset_page)
        self.reset_page.verticalScrollBar().setValue(0)
        self.reset_form.email.setFocus()

    def password_reset(self):
        self.username.setText(self.reset_form.email.text().strip())
        feedback(self.error,"Пароль обновлён. Войдите с новым паролем.","success")
        self.show_login()

    def return_from_mail(self):
        self.mail_form.password.clear()
        self.mail_form.email.clear()
        feedback(self.mail_form.message)
        self.pages.setCurrentWidget(self.reset_page)
        self.reset_form.send_button.setFocus()

    def show_mail(self):
        if self.reset_form.cloud:
            return
        from ui_settings import MailSettingsPage
        self.clear_login()
        if self.mail_form is None:
            self.mail_form=MailSettingsPage()
            self.mail_form.back_button.setText("К восстановлению пароля")
            self.mail_form.back.connect(self.return_from_mail)
            self.mail_page=self.add_form(self.mail_form)
        self.mail_form.refresh()
        self.pages.setCurrentWidget(self.mail_page)
        self.mail_page.verticalScrollBar().setValue(0)
