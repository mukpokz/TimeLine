from PySide6.QtCore import Signal,Qt
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QCheckBox

import cloud_service
from planner import ValidationError,AccessError,StorageError
from ui_forms import text_field,form_field,scroll_page
from ui_common import confirm_action, label,button,panel,feedback
from ui_verification import RequestPage, EmailCode


class ProfilePage(RequestPage):
    updated=Signal()

    def __init__(self,planner):
        super().__init__()
        self.planner=planner
        self.cloud = cloud_service.enabled()
        user=planner.current_user()
        self.account_login = user["username"]
        self.saved_name=user["full_name"] or user["username"]
        self.saved_email=user["email"]
        root=QVBoxLayout(self)
        root.setContentsMargins(24,22,24,20)
        root.addWidget(label("Личный профиль","heading"))
        content=QWidget()
        columns=QHBoxLayout(content)
        columns.setContentsMargins(0,8,0,0)
        columns.setSpacing(12)
        card,layout=panel(16,12)
        layout.addWidget(label("Данные аккаунта","section"))
        role="Администратор" if user["role"]=="admin" else "Пользователь"
        layout.addWidget(label(role, "small", True))
        login = text_field()
        login.setText(self.account_login)
        login.setReadOnly(True)
        layout.addWidget(form_field("Логин для входа", login))
        self.name=text_field()
        self.email=text_field()
        self.name.setMaxLength(100)
        self.email.setMaxLength(254)
        self.name.setText(self.saved_name)
        self.email.setText(self.saved_email)
        layout.addWidget(form_field("Имя в профиле", self.name))
        layout.addWidget(form_field("Почта",self.email))
        self.hint = label("Изменение имени не меняет логин. Для входа подойдут логин или почта.", "small", True)
        layout.addWidget(self.hint)
        self.message=label("","muted",True)
        self.message.hide()
        layout.addWidget(self.message)
        layout.addWidget(self.mail_hint)
        self.email.textChanged.connect(self.mail_hint.hide)
        self.verification = EmailCode(self, "activate")
        self.verification.active.connect(self.verifying)
        self.verification.verified.connect(self.confirmed)
        layout.addWidget(self.verification)
        self.activate = button("Подтвердить почту", self.activate_email, True)
        layout.addWidget(self.activate)
        self.edit=button("Редактировать профиль",self.enable_edit)
        self.save=button("Сохранить",self.save_profile,True)
        self.cancel=button("Отменить",self.cancel_edit)
        actions=QHBoxLayout()
        actions.addWidget(self.cancel)
        actions.addWidget(self.save)
        self.set_editing(False)
        layout.addWidget(self.edit)
        layout.addLayout(actions)
        columns.addWidget(card,1,Qt.AlignmentFlag.AlignTop)
        password_card,layout=panel(16,12)
        layout.addWidget(label("Смена пароля","section"))
        self.current=text_field("Текущий пароль",True)
        self.password=text_field("Новый пароль",True)
        self.confirm=text_field("Повторите новый пароль",True)
        for caption,field in (("Текущий пароль",self.current),("Новый пароль",self.password),("Повтор пароля",self.confirm)):
            layout.addWidget(form_field(caption,field))
        self.reveal_passwords=QCheckBox("Показать пароли")
        self.reveal_passwords.toggled.connect(self.show_passwords)
        layout.addWidget(self.reveal_passwords)
        layout.addWidget(label("От 8 символов, заглавная и строчная буквы, цифра и спецсимвол.","small",True))
        self.password_message=label("","muted",True)
        self.password_message.hide()
        layout.addWidget(self.password_message)
        self.change_button = button("Изменить пароль", self.change_password)
        self.current.returnPressed.connect(self.password.setFocus)
        self.password.returnPressed.connect(self.confirm.setFocus)
        self.confirm.returnPressed.connect(self.change_password)
        layout.addWidget(self.change_button)
        columns.addWidget(password_card,1,Qt.AlignmentFlag.AlignTop)
        root.addWidget(scroll_page(content),1)

    def enable_edit(self):
        self.set_editing(True)
        feedback(self.message)
        self.name.setFocus()

    def set_editing(self,editing):
        for field in (self.name, self.email):
            field.setReadOnly(not editing)
        self.edit.setVisible(not editing)
        for item in (self.save, self.cancel):
            item.setVisible(editing)
        self.save.setEnabled(editing)
        self.activate.setText("Подтвердить почту" if self.saved_email else "Добавить почту")
        self.activate.setVisible(self.cloud and not editing and not cloud_service.connected())

    def activate_email(self):
        if not self.saved_email:
            self.enable_edit()
            self.email.setFocus()
            feedback(self.message, "Укажите почту и нажмите «Сохранить».")
            return
        self.verification.start(self.saved_email)

    def verifying(self, active):
        self.hint.setHidden(active)
        self.name.setEnabled(not active)
        self.email.setEnabled(not active)
        if active:
            for item in (self.edit, self.activate, self.cancel, self.save):
                item.hide()
        else:
            self.set_editing(not self.name.isReadOnly())

    def cancel_edit(self):
        self.name.setText(self.saved_name)
        self.email.setText(self.saved_email)
        self.set_editing(False)
        feedback(self.message)
        self.edit.setFocus()

    def confirm_discard(self):
        profile_changed = not self.name.isReadOnly() and (self.name.text(), self.email.text()) != (self.saved_name, self.saved_email)
        password_entered = any(field.text() for field in (self.current, self.password, self.confirm))
        if not profile_changed and not password_entered:
            return True
        message = "Изменения профиля ещё не сохранены."
        if password_entered:
            message = "Пароль ещё не сохранён. Для сохранения нажмите «Изменить пароль»."
        return confirm_action(self, "Несохранённые изменения", message + " Уйти со страницы?")

    def save_profile(self):
        if self.worker is not None or self.verification.challenge:
            return
        email = self.email.text().strip()
        if self.cloud and email != self.saved_email:
            if not self.name.text().strip():
                feedback(self.message, "Введите имя.", "error")
                self.name.setFocus()
                return
            self.verification.start(email)
            return
        self.confirmed(email, "")

    def confirmed(self, email, token):
        editing = not self.name.isReadOnly()
        if self.cloud and (email != self.email.text().strip() or (email != self.saved_email and not token)):
            feedback(self.message, "Подтвердите адрес почты ещё раз.", "error")
            return
        try:
            if self.cloud:
                user = self.planner.current_user()
                if user["username"] != self.account_login or user["email"] != self.saved_email:
                    raise AccessError("Данные профиля изменились. Откройте профиль заново.")
            if editing:
                self.planner.update_profile(self.name.text(), email)
            message = "Профиль сохранён."
            if self.cloud and token:
                if editing:
                    user = self.planner.current_user()
                if user["username"] != self.account_login or user["email"] != email:
                    raise AccessError("Данные профиля изменились. Откройте профиль заново.")
                saved = cloud_service.bind(user, token)
                message = "Почта подтверждена. ИИ и отправка отчётов доступны."
                if not saved:
                    message = "Почта подтверждена только на этот сеанс. При следующем входе запросите новый код."
        except (ValidationError,AccessError,StorageError) as error:
            feedback(self.message,str(error),"error")
            return
        self.saved_name=self.name.text().strip()
        self.saved_email=self.email.text().strip()
        self.name.setText(self.saved_name)
        self.email.setText(self.saved_email)
        self.set_editing(False)
        feedback(self.message,message,"success")
        self.updated.emit()

    def show_passwords(self,checked):
        for field in (self.current,self.password,self.confirm):
            field.setEchoMode(field.EchoMode.Normal if checked else field.EchoMode.Password)

    def change_password(self):
        try:
            self.planner.change_password(self.current.text(),self.password.text(),self.confirm.text())
        except (ValidationError,AccessError,StorageError) as error:
            feedback(self.password_message,str(error),"error")
            return
        for field in (self.current,self.password,self.confirm):
            field.clear()
        self.reveal_passwords.setChecked(False)
        feedback(self.password_message, f"Пароль сохранён. Для входа используйте логин «{self.account_login}» и новый пароль.", "success")
