from PySide6.QtCore import Signal,Qt
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QScrollArea,QFrame,QTabWidget,QCheckBox

import mail_service
import mail_templates
from mail_service import configure,MailError,smtp_port
from ui_common import SPAM_HINT,button,label,panel,feedback
from ui_forms import text_field,form_field


class MailSettingsPage(QWidget):
    back=Signal()

    def __init__(self,workspace=False):
        super().__init__()
        self.worker=None
        self.workspace=workspace
        root=QVBoxLayout(self)
        if workspace:
            root.setContentsMargins(24,22,24,20)
        else:
            root.setContentsMargins(0,0,0,0)
        root.setSpacing(12)
        root.setAlignment(Qt.AlignmentFlag.AlignTop)
        root.addWidget(label("Почта Gmail" if workspace else "Почта для восстановления","heading"))
        intro = ("Отправляйте отчёты и получайте коды восстановления." if workspace else
                 "Для разовой отправки кода укажите тот же Gmail, что и в профиле. Пароль не сохранится.")
        root.addWidget(label(intro, "muted", True))
        layout=root
        if workspace:
            card,layout=panel(20,12)
            card.setMaximumWidth(640)
            root.addWidget(card)
        self.email=text_field("name@gmail.com")
        self.email.textChanged.connect(self.update_hint)
        self.password=text_field("Пароль приложения Google",True)
        layout.addWidget(form_field("Адрес отправителя",self.email))
        self.credentials=QWidget()
        fields=QVBoxLayout(self.credentials)
        fields.setContentsMargins(0,0,0,0)
        fields.setSpacing(10)
        fields.addWidget(form_field("Пароль приложения",self.password))
        layout.addWidget(self.credentials)
        fields.addWidget(label("Для отправки писем нужен отдельный пароль из 16 символов. Создайте его в Google с включённой двухэтапной проверкой.","small",True))
        self.remember=QCheckBox("Запомнить почту на этом устройстве")
        if workspace:
            fields.addWidget(self.remember)
        help_button=button("Создать пароль в Google ↗",self.open_help)
        help_button.setObjectName("ghost")
        fields.addWidget(help_button,alignment=Qt.AlignmentFlag.AlignLeft)
        self.message=label("","muted",True)
        layout.addWidget(self.message)
        self.apply_button=button("Применить",self.save,True)
        self.test_button=button("Отправить себе",self.test)
        self.test_button.setToolTip("Отправить проверочное письмо на адрес отправителя")
        self.forget_button=button("Забыть почту",self.forget)
        self.forget_button.setObjectName("ghost")
        self.edit_button=button("Изменить",self.edit)
        actions=QHBoxLayout()
        if workspace:
            actions.addWidget(self.forget_button)
            actions.addStretch()
        actions.addWidget(self.test_button)
        actions.addWidget(self.edit_button)
        actions.addWidget(self.apply_button)
        layout.addLayout(actions)
        self.back_button=button("Вернуться в задачи" if workspace else "Вернуться ко входу",self.back.emit)
        self.back_button.setObjectName("ghost")
        layout.addWidget(self.back_button,alignment=Qt.AlignmentFlag.AlignLeft)
        self.refresh()

    def refresh(self):
        settings=mail_service.settings
        self.email.setText(settings["email"])
        self.password.clear()
        configured=bool(settings["email"] and settings["password"])
        self.update_hint()
        remembered=bool(settings.get("remembered"))
        self.remember.setChecked(remembered or not configured)
        self.forget_button.setVisible(self.workspace and remembered)
        self.set_editing(not (self.workspace and remembered))
        if remembered:
            feedback(self.message,"Почта сохранена. При следующем входе пароль подставится автоматически.","success")
        elif configured:
            feedback(self.message,"Почта настроена для текущего сеанса.","small")
        else:
            feedback(self.message)
        try:
            smtp_port(settings["port"])
        except MailError as error:
            feedback(self.message, str(error), "error")

    def set_editing(self, editing):
        self.email.setReadOnly(not editing)
        self.credentials.setVisible(editing)
        self.apply_button.setVisible(editing)
        self.edit_button.setVisible(not editing)

    def edit(self):
        self.set_editing(True)
        feedback(self.message,"Чтобы заменить пароль, введите новый и нажмите «Применить».","small")
        self.password.setFocus()

    def update_hint(self):
        same=self.email.text().strip()==mail_service.settings["email"]
        known=same and mail_service.settings["password"]
        self.password.setPlaceholderText("Уже задан. Введите новый для замены" if known else "16 символов из Google")

    def forget(self):
        try:
            mail_service.forget_sender()
        except MailError as error:
            feedback(self.message,str(error),"error")
            return
        self.refresh()
        feedback(self.message,"Сохранённая почта удалена с этого устройства.","success")

    def open_help(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        if not QDesktopServices.openUrl(QUrl("https://myaccount.google.com/apppasswords")):
            self.message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            feedback(self.message,"Откройте в браузере myaccount.google.com/apppasswords","notice")

    def save(self):
        try:
            remember=self.workspace and self.remember.isChecked()
            configure(self.email.text(),self.password.text(),remember)
        except MailError as error:
            if not mail_service.settings.get("remembered") and mail_service.settings.get("password"):
                self.remember.setChecked(False)
            feedback(self.message,str(error),"error")
            return False
        self.refresh()
        if not mail_service.settings.get("remembered"):
            feedback(self.message,"Почта настроена для текущего сеанса.","success")
        return True

    def test(self):
        from mail_service import send_mail
        from ui_workers import RequestWorker
        if self.worker is not None or (not self.email.isReadOnly() and not self.save()):
            return
        self.set_busy(True)
        feedback(self.message,"Отправляем тестовое письмо…")
        recipient=mail_service.settings["email"]
        subject,text,html=mail_templates.confirmation()
        self.worker = RequestWorker(self, lambda:send_mail(recipient,subject,text,None,None,html),
                                    self.sent, self.failed, self.finish)
        self.worker.start()

    def sent(self):
        feedback(self.message,"Письмо отправлено на "+self.email.text()+". "+SPAM_HINT,"success")

    def failed(self,message):
        feedback(self.message,message,"error")

    def set_busy(self,busy):
        for widget in (self.email,self.password,self.apply_button,self.test_button,self.back_button,self.remember,self.forget_button,self.edit_button):
            widget.setEnabled(not busy)

    def finish(self):
        self.worker=None
        self.set_busy(False)


class SettingsPage(QWidget):
    def __init__(self):
        super().__init__()
        from ui_analysis import ApiSettingsDialog

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(label("Настройки", "heading"))
        self.tabs = QTabWidget()
        self.tabs.setObjectName("serviceTabs")
        self.ai = ApiSettingsDialog(embedded=True)
        self.mail = MailSettingsPage(workspace=True)
        self.mail.back_button.hide()
        self.message = self.mail.message
        for page, title in ((self.ai, "Gemini"), (self.mail, "Почта Gmail")):
            scroll = QScrollArea()
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setWidgetResizable(True)
            scroll.setWidget(page)
            self.tabs.addTab(scroll, title)
        layout.addWidget(self.tabs)

    @property
    def worker(self):
        return self.mail.worker
