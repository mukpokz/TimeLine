from pathlib import Path
import tempfile

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextOption
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QComboBox, QFileDialog, QTextBrowser

from mail_service import send_mail
import cloud_service
import mail_templates
from planner import AccessError,StorageError
from reports import make_report,report_html,export_report
from ui_common import confirm_action, SPAM_HINT, label, button, panel, field_block, feedback, local_time, icon
from ui_forms import text_field
from ui_workers import RequestWorker
from validation import valid_email


class ReportsPage(QWidget):
    def __init__(self,planner):
        super().__init__()
        self.planner=planner
        user=planner.current_user()
        self.owner=user["id"]
        self.worker=None
        self.payload=None
        layout=QVBoxLayout(self)
        layout.setContentsMargins(24,22,24,20)
        layout.setSpacing(12)
        layout.addWidget(label("Отчёты","heading"))
        card,tools=panel(14,10)
        layout.addWidget(card)
        row=QHBoxLayout()
        row.setSpacing(10)
        tools.addLayout(row)
        self.analysis=QComboBox(self)
        self.analysis.addItem("Не добавлять",None)
        self.analysis.setToolTip("Выбранный план добавится после списка текущих задач.")
        for record in planner.list_analyses():
            self.analysis.addItem(f"№{record['id']} · {local_time(record['created_at'])}",record["id"])
        if self.analysis.count()>1:
            row.addLayout(field_block("ИИ-план учёбы",self.analysis),2)
        else:
            self.analysis.hide()
        self.file_format=QComboBox()
        for name,extension in (("PDF · документ","pdf"),("CSV · таблица","csv"),
                               ("TXT · текст","txt"),("JSON · данные","json")):
            self.file_format.addItem(name,extension)
        self.file_format.setMinimumWidth(164)
        self.file_format.setMaximumWidth(240)
        row.addLayout(field_block("Формат файла",self.file_format),1)
        if self.analysis.count()==1:
            row.addStretch(1)
        self.export_button=button("Сохранить файл",self.export,True)
        self.mail_button=button("PDF по почте",self.toggle_mail)
        self.mail_button.setCheckable(True)
        row.addWidget(self.export_button,0,Qt.AlignmentFlag.AlignBottom)
        row.addWidget(self.mail_button,0,Qt.AlignmentFlag.AlignBottom)
        self.mail_fields=QWidget()
        mail=QHBoxLayout(self.mail_fields)
        mail.setContentsMargins(0,0,0,0)
        mail.setSpacing(10)
        self.recipient=text_field("name@example.org")
        self.recipient.setText(user["email"])
        mail.addLayout(field_block("Адрес получателя",self.recipient),1)
        self.send_button=button("Отправить отчёт",self.send)
        mail.addWidget(self.send_button,0,Qt.AlignmentFlag.AlignBottom)
        tools.addWidget(self.mail_fields)
        if cloud_service.enabled():
            note=label("TimeLine отправит PDF через Google. По умолчанию указан ваш адрес.", "small")
            note.setWordWrap(True)
            note.hide()
            self.mail_button.toggled.connect(note.setVisible)
            tools.addWidget(note)
        self.message=label("","muted",True)
        tools.addWidget(self.message)
        self.toggle_mail(False)
        self.recipient.textEdited.connect(self.clear_feedback)
        self.file_format.currentIndexChanged.connect(self.clear_feedback)
        preview_card,preview_layout=panel(14,10)
        header=QHBoxLayout()
        header.addWidget(label("Предпросмотр","section"))
        header.addStretch()
        self.summary=label("","small")
        header.addWidget(self.summary)
        preview_layout.addLayout(header)
        self.preview=QTextBrowser()
        self.preview.setAccessibleName("Предпросмотр отчёта")
        self.preview.setOpenExternalLinks(False)
        self.preview.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.preview.setStyleSheet("QTextBrowser { border: 1px solid transparent; padding: 0; }"
                                   "QTextBrowser:focus { border-color: #928779; }")
        preview_layout.addWidget(self.preview,1)
        layout.addWidget(preview_card,1)
        self.analysis.currentIndexChanged.connect(self.build)
        self.build()

    def clear_feedback(self):
        if self.payload and self.worker is None:
            feedback(self.message)

    def toggle_mail(self,expanded):
        self.clear_feedback()
        self.mail_fields.setVisible(expanded)
        self.mail_button.setIcon(icon("chevron" if expanded else "chevron-right"))
        if expanded:
            self.recipient.setFocus()
            self.recipient.selectAll()

    def clear_report(self, message):
        self.payload=None
        self.preview.clear()
        self.summary.clear()
        self.export_button.setEnabled(False)
        self.send_button.setEnabled(False)
        feedback(self.message,message,"error")

    def can_export(self):
        try:
            if self.planner.current_user()["id"] != self.owner:
                raise AccessError("Сеанс изменился. Откройте отчёты заново.")
        except (AccessError,StorageError) as error:
            self.clear_report(str(error))
            self.recipient.clear()
            return False
        return True

    def build(self):
        if not self.can_export():
            return
        try:
            self.payload=make_report(self.planner,self.analysis.currentData())
            self.preview.setHtml(report_html(self.payload))
            details=f"Задач: {len(self.payload['tasks'])}"
            if self.payload["analysis"]:
                details+=" · ИИ-план в конце отчёта"
            self.summary.setText(details)
            feedback(self.message)
        except (AccessError,StorageError,ValueError) as error:
            self.clear_report(str(error))
        self.export_button.setEnabled(self.payload is not None)
        self.send_button.setEnabled(self.payload is not None and self.worker is None)

    def export(self):
        if not self.payload or not self.can_export():
            return
        extension=self.file_format.currentData()
        filename,_=QFileDialog.getSaveFileName(self,"Сохранить отчёт","TimeLine_отчёт."+extension,
                                               f"{extension.upper()} (*.{extension})")
        if not filename:
            return
        target=Path(filename)
        suffix=target.suffix.lower()
        if suffix!="."+extension:
            if suffix in (".pdf",".csv",".txt",".json"):
                target=target.with_suffix("."+extension)
            else:
                target=target.with_name(target.name+"."+extension)
            if target.exists():
                if not confirm_action(self, "Замена файла","Заменить файл «"+target.name+"»?"):
                    return
        if not self.can_export():
            return
        try:
            export_report(self.payload,target,extension)
        except (OSError,ValueError):
            feedback(self.message,"Не удалось сохранить файл. Проверьте папку и доступ к файлу.","error")
            return
        name=self.message.fontMetrics().elidedText(target.name,Qt.TextElideMode.ElideMiddle,480)
        feedback(self.message,"Файл сохранён: "+name,"success")
        try:
            self.planner.record_action("Отчёты","Экспортирован отчёт",target.name)
        except (AccessError,StorageError):
            feedback(self.message,"Файл сохранён. Не удалось добавить запись в историю.","notice")

    def set_sending(self, busy):
        for field in (self.analysis, self.mail_button, self.recipient):
            field.setEnabled(not busy)
        for button in (self.export_button, self.send_button):
            button.setEnabled(not busy and self.payload is not None)

    def send(self):
        if not self.payload or self.worker is not None or not self.can_export():
            return
        if cloud_service.enabled() and not cloud_service.connected():
            feedback(self.message,"Откройте «Личный профиль» и подтвердите почту.","error")
            return
        if not valid_email(self.recipient.text().strip()):
            feedback(self.message,"Проверьте адрес получателя.","error")
            self.recipient.setFocus()
            return
        try:
            with tempfile.TemporaryDirectory() as folder:
                pdf=export_report(self.payload,Path(folder)/"TimeLine.pdf","pdf").read_bytes()
        except (OSError,ValueError):
            feedback(self.message,"Не удалось подготовить PDF. Письмо не отправлено.","error")
            return
        email=self.recipient.text().strip()
        self.set_sending(True)
        feedback(self.message,"Отправляем PDF…")
        if cloud_service.enabled():
            payload=self.payload
            operation = lambda: cloud_service.send_report(email, pdf, payload)
        else:
            subject,text,html=mail_templates.report(self.payload)
            operation = lambda: send_mail(email, subject, text, ("TimeLine.pdf", pdf), None, html)
        self.worker = RequestWorker(self, operation, self.sent, self.failed, self.finish)
        self.worker.start()

    def failed(self,message):
        feedback(self.message,message,"error")

    def sent(self):
        email=self.recipient.text().strip()
        feedback(self.message,"Отчёт отправлен. " + SPAM_HINT,"success")
        try:
            self.planner.record_action("Отчёты","Отправлен отчёт",email)
        except (AccessError,StorageError):
            feedback(self.message,"Отчёт отправлен. Не удалось добавить запись в историю. " + SPAM_HINT,"notice")

    def finish(self):
        self.worker=None
        self.set_sending(False)
