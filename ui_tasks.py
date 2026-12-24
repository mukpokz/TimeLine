from pathlib import Path

from PySide6.QtCore import Qt, QDate, Signal, QItemSelectionModel
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QWidget, QDialog, QVBoxLayout, QHBoxLayout, QLineEdit, QLayout, QPushButton, QCompleter,
    QTextEdit, QDateEdit, QComboBox, QTableWidgetItem, QMessageBox, QFrame, QHeaderView,
    QSpinBox, QScrollArea, QStackedWidget, QAbstractItemView, QFileDialog, QListWidget,
)

import cloud_service
from ai_service import generate_plan, AIError, VERIFY_EMAIL, active_model
from attachments import MAX_FILES, AttachmentError, read_attachment
from planner import STATUSES, ValidationError, AccessError, StorageError
from ui_common import confirm_action, label, button, table, panel, field_block, status_badge, status_cell, logo_widget, task_cell, icon, ElidedLabel, feedback, wrapped_label
from ui_admin import AdminDialog
from ui_forms import scroll_page
from ui_workers import RequestWorker


class TaskTextEdit(QTextEdit):
    def sizeHint(self):
        return self.minimumSizeHint()


class TaskFormDialog(QDialog):
    def __init__(self, planner, task_id=None, parent=None):
        super().__init__(parent)
        self.planner, self.task_id = planner, task_id
        editing = task_id is not None
        caption = "Редактирование задачи" if editing else "Новая задача"
        self.setWindowTitle(caption)
        self.setMinimumSize(680, 620)
        self.resize(760, 720)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(label(caption, "heading"))
        card, form = panel(16, 10)
        self.scroll = scroll_page(card)
        layout.addWidget(self.scroll, 1)
        self.title = QLineEdit()
        self.title.setMaxLength(200)
        self.title.setPlaceholderText("Например, подготовить презентацию")
        self.subject = QLineEdit()
        self.subject.setMaxLength(80)
        self.subject.setPlaceholderText("Например, базы данных")
        self.description = TaskTextEdit()
        self.description.setObjectName("taskDescription")
        self.description.setAcceptRichText(False)
        self.description.setPlaceholderText("Что нужно сделать?")
        self.description.setTabChangesFocus(True)
        self.description.setMinimumHeight(80)
        self.due_date = QDateEdit(QDate.currentDate())
        self.due_date.setCalendarPopup(True)
        self.due_date.setDisplayFormat("dd.MM.yyyy")
        self.attachments = planner.get_task_attachments(task_id) if editing else []
        form.addLayout(field_block("Название задачи *", self.title))
        row = QHBoxLayout()
        row.setSpacing(20)
        row.addLayout(field_block("Предмет *", self.subject), 1)
        row.addLayout(field_block("Срок выполнения", self.due_date), 1)
        form.addLayout(row)
        form.addLayout(field_block("Описание", self.description), 1)
        self.priority_button = button("Приоритет и статус", self.toggle_priority)
        self.priority_button.setCheckable(True)
        self.priority_summary = label("", "small", True)
        priority = QHBoxLayout()
        priority.setSpacing(12)
        priority.addWidget(self.priority_button)
        priority.addWidget(self.priority_summary, 1)
        form.addLayout(priority)
        self.priority_fields = QWidget()
        self.importance = QSpinBox()
        self.difficulty = QSpinBox()
        for field in (self.importance, self.difficulty):
            field.setRange(1, 5)
            field.setValue(3)
        self.status = QComboBox()
        self.status.addItems(STATUSES)
        scores = QHBoxLayout(self.priority_fields)
        scores.setContentsMargins(0, 0, 0, 0)
        scores.setSpacing(16)
        scores.addLayout(field_block("Важность · от 1 до 5", self.importance), 1)
        scores.addLayout(field_block("Сложность · от 1 до 5", self.difficulty), 1)
        scores.addLayout(field_block("Статус", self.status), 2)
        form.addWidget(self.priority_fields)
        file_actions = QHBoxLayout()
        file_actions.setSpacing(12)
        self.attach_button = button("Прикрепить файлы", self.add_attachments)
        file_actions.addWidget(self.attach_button)
        file_actions.addWidget(label("JPG, PNG, PDF, TXT, DOCX · до 3 файлов по 4 МБ", "small", True), 1)
        self.remove_file = button("Убрать файл", self.remove_attachment)
        file_actions.addWidget(self.remove_file)
        form.addLayout(file_actions)
        self.files = QListWidget()
        self.files.setObjectName("attachments")
        self.files.setAccessibleName("Вложения задачи")
        self.files.currentRowChanged.connect(lambda row: self.remove_file.setEnabled(row >= 0))
        form.addWidget(self.files)
        self.error = label("", "error", True)
        self.error.hide()
        layout.addWidget(self.error)
        actions = QHBoxLayout()
        actions.addWidget(label("* Обязательные поля", "small"))
        actions.addStretch()
        actions.addWidget(button("Отменить", self.reject))
        self.submit = button("Сохранить изменения" if editing else "Добавить задачу", self.save, True)
        actions.addWidget(self.submit)
        layout.addLayout(actions)
        layout.addStretch()
        if editing:
            task = planner.get_task(task_id)
            self.initial_task = task
            self.title.setText(task["title"])
            self.subject.setText(task["subject"])
            self.title.setCursorPosition(0)
            self.subject.setCursorPosition(0)
            self.description.setPlainText(task["description"])
            self.due_date.setDate(QDate.fromString(task["due_date"], "yyyy-MM-dd"))
            self.status.setCurrentText(task["status"])
            self.importance.setValue(task["importance"])
            self.difficulty.setValue(task["difficulty"])
        self.priority_button.setChecked(editing)
        self.toggle_priority(editing)
        self.update_attachments()
        self.initial_values = self.values()
        self.title.returnPressed.connect(self.subject.setFocus)
        for item in self.findChildren(QPushButton):
            item.setAutoDefault(False)
        save_shortcut = QShortcut(QKeySequence("Ctrl+Return"), self)
        save_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        save_shortcut.setAutoRepeat(False)
        save_shortcut.activated.connect(self.save)
        self.submit.setToolTip(save_shortcut.key().toString(QKeySequence.SequenceFormat.NativeText))

    def fit_form(self):
        self.attach_button.setMinimumWidth(self.priority_button.sizeHint().width())
        self.scroll.setMaximumHeight(self.scroll.widget().minimumSizeHint().height() + 48)

    def showEvent(self, event):
        super().showEvent(event)
        self.fit_form()

    def set_subjects(self, subjects):
        if subjects:
            completer = QCompleter(subjects, self.subject)
            completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            completer.setFilterMode(Qt.MatchFlag.MatchContains)
            completer.popup().setStyleSheet("background: #FFFCF7; color: #292929; selection-background-color: #E7E0D5; selection-color: #292929;")
            self.subject.setCompleter(completer)

    def toggle_priority(self, expanded):
        self.priority_fields.setVisible(expanded)
        self.priority_button.setIcon(icon("chevron" if expanded else "chevron-right"))
        summary = f"Важность {self.importance.value()}/5  ·  Сложность {self.difficulty.value()}/5  ·  {self.status.currentText()}"
        self.priority_summary.setText("" if expanded else summary)
        self.priority_button.setAccessibleDescription("Свернуть параметры" if expanded else summary)
        self.fit_form()

    def update_attachments(self):
        self.files.clear()
        self.files.addItems([name for name, _, _ in self.attachments])
        self.files.setFixedHeight(len(self.attachments) * 30 + 4)
        self.files.setVisible(bool(self.attachments))
        self.remove_file.setVisible(bool(self.attachments))
        self.attach_button.setEnabled(len(self.attachments) < MAX_FILES)
        if self.attachments:
            self.files.setCurrentRow(len(self.attachments) - 1)
        self.fit_form()

    def add_attachments(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Прикрепить файлы", "", "Фото и документы (*.jpg *.jpeg *.png *.pdf *.txt *.docx)",
        )
        if not paths:
            return
        if len(self.attachments) + len(paths) > MAX_FILES:
            feedback(self.error, f"К задаче можно прикрепить не более {MAX_FILES} файлов.", "error")
            return
        try:
            added = self.attachments + [read_attachment(path) for path in paths]
        except AttachmentError as error:
            feedback(self.error, str(error), "error")
            return
        self.attachments = added
        self.update_attachments()
        feedback(self.error)

    def remove_attachment(self):
        row = self.files.currentRow()
        if row >= 0:
            del self.attachments[row]
            self.update_attachments()
            feedback(self.error)

    def values(self):
        return (self.title.text(), self.subject.text(), self.description.toPlainText(),
                self.due_date.date().toString("yyyy-MM-dd"), self.status.currentText(),
                self.importance.value(), self.difficulty.value(), tuple(self.attachments))

    def confirm_discard(self):
        if self.values() == self.initial_values:
            return True
        return confirm_action(self, "Несохранённая задача", "Закрыть форму без сохранения изменений?")

    def reject(self):
        if self.confirm_discard():
            self.initial_values = self.values()
            super().reject()

    def save(self):
        values = self.values()
        try:
            if self.task_id is None:
                self.task_id = self.planner.add_task(*values)
            else:
                self.planner.update_task(self.task_id, *values, expected_task=self.initial_task,
                                         expected_attachments=self.initial_values[-1])
        except (ValidationError, AccessError, StorageError) as error:
            feedback(self.error, str(error), "error")
            if not self.title.text().strip():
                self.title.setFocus()
            elif not self.subject.text().strip():
                self.subject.setFocus()
            return
        self.initial_values = values
        self.accept()


class TaskDetailDialog(QDialog):
    def __init__(self, planner, task_id, parent=None, generator=None):
        super().__init__(parent)
        self.planner, self.task_id = planner, task_id
        self.generator = generator or generate_plan
        self.worker = None
        self.active_request_id = None
        self.plan_request_id = None
        self.request_cancelled = False
        self.task = planner.get_task(task_id)
        self.attachments = planner.get_task_attachments(task_id)
        self.saved_plan = self.task["ai_plan"]
        self.setWindowTitle("Просмотр задачи")
        self.setMinimumSize(800, 620)
        self.resize(900, 730)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        body = QWidget()
        layout.addWidget(scroll_page(body), 1)
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(10)
        body_layout.addWidget(wrapped_label(self.task["title"], "heading"))
        date = QDate.fromString(self.task["due_date"], "yyyy-MM-dd").toString("dd.MM.yyyy")
        metadata = QHBoxLayout()
        metadata.addWidget(wrapped_label(f"{self.task['subject']}  ·  Срок {date}", "muted"), 1)
        metadata.addWidget(status_badge(self.task["status"]))
        body_layout.addLayout(metadata)
        body_layout.addWidget(label(f"Важность {self.task['importance']}/5  ·  Сложность {self.task['difficulty']}/5", "small"))
        description_card, description_layout = panel(14, 6)
        description_layout.addWidget(label("Что нужно сделать", "section"))
        description = QTextEdit()
        description.setObjectName("description")
        description.setReadOnly(True)
        description.setAccessibleName("Описание задачи")
        description.setPlainText(self.task["description"] or "Описание не добавлено.")
        description_layout.addWidget(description)
        if self.attachments:
            file_row = QHBoxLayout()
            self.files = QComboBox()
            self.files.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            self.files.setMinimumContentsLength(12)
            self.files.addItems([name for name, _, _ in self.attachments])
            self.files.setToolTip(self.files.currentText())
            self.files.currentTextChanged.connect(self.files.setToolTip)
            for index, (name, _, _) in enumerate(self.attachments):
                self.files.setItemData(index, name, Qt.ItemDataRole.ToolTipRole)
            file_title = label("Вложение", "small")
            file_title.setBuddy(self.files)
            file_row.addWidget(file_title)
            file_row.addWidget(self.files, 1)
            file_row.addWidget(button("Сохранить файл", self.save_attachment))
            description_layout.addLayout(file_row)
        body_layout.addWidget(description_card)
        plan_card, plan_layout = panel(14, 8)
        plan_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        body_layout.addWidget(plan_card, 1)
        plan_header = QHBoxLayout()
        plan_title = QVBoxLayout()
        plan_title.addWidget(label("План выполнения", "section"))
        plan_title.addWidget(label("План можно редактировать перед сохранением.", "small", True))
        plan_header.addLayout(plan_title, 1)
        self.generate_button = button("Составить с ИИ", self.start_request)
        plan_header.addWidget(self.generate_button)
        plan_layout.addLayout(plan_header)
        self.plan = TaskTextEdit()
        self.plan.setObjectName("taskPlan")
        self.plan.setAccessibleName("План выполнения задачи")
        self.plan.setAcceptRichText(False)
        self.plan.setPlaceholderText("Запишите шаги сами или попросите ИИ предложить план.")
        self.plan.setPlainText(self.saved_plan)
        self.plan.setMinimumHeight(112)
        plan_layout.addWidget(self.plan, 1)
        route = "Сервер TimeLine передаст в Gemini" if cloud_service.enabled() else "Gemini получит"
        fields = "название, описание и вложения" if self.attachments else "название и описание"
        notice = f"{route} {fields} задачи."
        notice += " ИИ может пропустить условие. Сверьте шаги с заданием."
        plan_layout.addWidget(label(notice, "small", True))
        self.message = label("", "muted", True)
        self.message.hide()
        layout.addWidget(self.message)
        actions = QHBoxLayout()
        actions.addStretch()
        self.save_button = button("Сохранить план", self.save_plan, True)
        self.close_button = button("Закрыть", self.reject)
        self.cancel_button = button("Отменить запрос", self.cancel_request)
        self.cancel_button.hide()
        actions.addWidget(self.cancel_button)
        actions.addWidget(self.close_button)
        actions.addWidget(self.save_button)
        layout.addLayout(actions)
        self.plan.textChanged.connect(self.plan_changed)
        self.plan_changed()

    def has_unsaved_plan(self):
        return self.plan.toPlainText().strip() != self.saved_plan.strip()

    def request_plan_from_ai(self):
        title = self.task["title"]
        description = self.task["description"]
        try:
            if self.attachments:
                return self.generator(title, description, self.attachments)
            return self.generator(title, description)
        except AIError:
            raise
        except Exception:
            raise AIError("Не удалось получить план от ИИ. Проверьте подключение и повторите запрос.") from None

    def plan_changed(self):
        self.save_button.setEnabled(self.has_unsaved_plan() and self.worker is None)

    def save_attachment(self):
        name, _, data = self.attachments[self.files.currentIndex()]
        destination, _ = QFileDialog.getSaveFileName(self, "Сохранить вложение", name)
        if not destination:
            return
        try:
            if self.planner.get_task_attachments(self.task_id) != self.attachments:
                feedback(self.message, "Вложения изменились. Откройте задачу заново.", "error")
                return
            Path(destination).write_bytes(data)
        except (AccessError, StorageError) as error:
            feedback(self.message, str(error), "error")
        except OSError:
            feedback(self.message, "Не удалось сохранить вложение по выбранному пути.", "error")
        else:
            feedback(self.message, "Вложение сохранено.", "success")

    def start_request(self):
        if self.worker is not None:
            return
        if cloud_service.enabled() and not cloud_service.connected():
            feedback(self.message, VERIFY_EMAIL, "notice")
            return
        if self.has_unsaved_plan():
            if not confirm_action(self, "Новый план", "Заменить несохранённый текст новым ответом ИИ?"):
                return
        try:
            current = self.planner.get_task(self.task_id)
            files = self.planner.get_task_attachments(self.task_id)
            if current != self.task or files != self.attachments:
                feedback(self.message, "Задача или вложения изменились. Откройте задачу заново перед отправкой.", "error")
                return
            self.active_request_id = self.planner.start_ai_request("task", {
                "task_id": self.task_id,
                "model": active_model(),
                "title": self.task["title"],
                "description": self.task["description"],
                "attachments": [name for name, _, _ in files],
            })
        except (AccessError, StorageError, ValidationError) as error:
            feedback(self.message, str(error), "error")
            return
        self.request_cancelled = False
        self.worker = RequestWorker(self, self.request_plan_from_ai,
                                    self.receive_plan, self.request_failed, self.finish_request)
        self.generate_button.setEnabled(False)
        self.save_button.setEnabled(False)
        self.close_button.setEnabled(False)
        self.cancel_button.show()
        self.cancel_button.setEnabled(True)
        self.plan.setReadOnly(True)
        feedback(self.message, "ИИ составляет план…")
        self.worker.start()

    def cancel_request(self):
        if self.worker is None or self.request_cancelled:
            return
        if self.record_outcome("cancelled"):
            self.request_cancelled = True
            self.cancel_button.setEnabled(False)
            feedback(self.message, "Запрос отменён. Ответ не будет применён.")

    def record_outcome(self, status, text=""):
        try:
            return self.planner.finish_ai_request(self.active_request_id, status, text)
        except (AccessError, StorageError, ValidationError) as error:
            feedback(self.message, str(error), "error")
            return False

    def request_failed(self, message):
        if not self.request_cancelled and self.record_outcome("failed", message):
            feedback(self.message, message, "error")

    def receive_plan(self, text):
        if self.request_cancelled or not self.record_outcome("success", text):
            return
        try:
            if self.planner.get_task(self.task_id) != self.task or self.planner.get_task_attachments(self.task_id) != self.attachments:
                feedback(self.message, "Задача изменилась. Откройте её заново и повторите запрос.", "error")
                return
        except (AccessError, StorageError) as error:
            feedback(self.message, str(error), "error")
            return
        self.plan_request_id = self.active_request_id
        self.plan.setPlainText(text)
        feedback(self.message, "План получен. Проверьте текст и нажмите «Сохранить план».", "success")

    def finish_request(self):
        self.worker = None
        self.active_request_id = None
        self.generate_button.setEnabled(True)
        self.close_button.setEnabled(True)
        self.cancel_button.hide()
        self.plan.setReadOnly(False)
        self.plan_changed()

    def save_plan(self):
        try:
            self.planner.save_plan(self.task_id, self.plan.toPlainText(), ai_request_id=self.plan_request_id,
                                   expected_task=self.task, expected_attachments=tuple(self.attachments))
        except (ValidationError, AccessError, StorageError) as error:
            feedback(self.message, str(error), "error")
            return
        self.saved_plan = self.plan.toPlainText().strip()
        self.task["ai_plan"] = self.saved_plan
        self.plan_request_id = None
        feedback(self.message, "План сохранён.", "success")
        self.plan_changed()

    def confirm_discard(self):
        if not self.has_unsaved_plan():
            return True
        return confirm_action(self, "Несохранённый план", "Закрыть задачу без сохранения плана?")

    def reject(self):
        if self.worker is not None:
            feedback(self.message, "Дождитесь завершения запроса к ИИ перед закрытием окна.")
            return
        if self.confirm_discard():
            super().reject()

    def closeEvent(self, event):
        self.reject()
        event.setAccepted(self.result() == QDialog.DialogCode.Rejected and not self.isVisible())


class TaskWindow(QWidget):
    logged_out = Signal()

    def __init__(self, planner):
        super().__init__()
        self.planner = planner
        self.resetting_filters = False
        self.descending = False
        self.batch_mode = False
        self.setObjectName("page")
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(14, 18, 14, 14)
        side.setSpacing(3)
        side.addWidget(logo_widget(154, light=True))
        side.addSpacing(12)
        self.tasks_nav = button("Мои задачи", self.show_tasks_page)
        self.focus_page = None
        self.focus_nav = button("Фокус", lambda: self.open_focus())
        self.analysis_nav = button("ИИ-план учёбы", self.open_analysis)
        self.stats_nav = button("Статистика", self.open_stats)
        self.history_nav = button("История", self.open_history)
        self.reports_nav = button("Отчёты", self.open_reports)
        self.admin_button = button("Админ-панель", self.open_admin)
        self.settings_nav = button("Настройки", self.open_settings)
        self.about_nav = button("О приложении", self.about)
        study_links = [(self.tasks_nav, "list"), (self.focus_nav, "focus"), (self.analysis_nav, "sparkles")]
        results = [(self.stats_nav, "chart"), (self.history_nav, "history"), (self.reports_nav, "report")]
        service_links = [(self.admin_button, "shield"), (self.settings_nav, "gear"), (self.about_nav, "info")]
        self.navigation = study_links + results + service_links
        for caption, links in (("УЧЁБА", study_links), ("РЕЗУЛЬТАТЫ", results), ("СЕРВИС", service_links)):
            if caption == "СЕРВИС":
                side.addStretch(1)
            if caption != "УЧЁБА":
                side.addSpacing(8)
            side.addWidget(label(caption, "navCaption"))
            for item, _ in links:
                item.setMinimumHeight(40)
                side.addWidget(item)
        if cloud_service.enabled():
            self.settings_nav.hide()
        self.select_navigation(self.tasks_nav)
        side.addSpacing(8)
        card, account_layout = panel(8, 5)
        self.profile_button = button("", self.open_profile)
        self.profile_button.setObjectName("accountProfile")
        self.profile_button.setAccessibleName("Личный профиль")
        self.profile_button.setMinimumHeight(54)
        person = QHBoxLayout(self.profile_button)
        person.setContentsMargins(6, 5, 6, 5)
        person.setSpacing(9)
        self.avatar = label("", "accountAvatar")
        self.avatar.setFixedSize(36, 36)
        self.avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.account = ElidedLabel("", "accountName")
        self.account_role = label("", "accountRole")
        identity = QVBoxLayout()
        identity.setSpacing(2)
        identity.addWidget(self.account)
        identity.addWidget(self.account_role)
        arrow = label("")
        arrow.setPixmap(icon("chevron-right").pixmap(12, 12))
        for item in (self.avatar, self.account, self.account_role, arrow):
            item.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        person.addWidget(self.avatar)
        person.addLayout(identity, 1)
        person.addWidget(arrow)
        account_layout.addWidget(self.profile_button)
        divider = QFrame()
        divider.setObjectName("accountDivider")
        divider.setFixedHeight(1)
        account_layout.addWidget(divider)
        logout = button("Выйти из аккаунта", self.logout)
        logout.setObjectName("accountLogout")
        logout.setIcon(icon("logout-danger"))
        account_layout.addWidget(logout)
        side.addWidget(card)
        side_scroll = QScrollArea()
        side_scroll.setObjectName("sidebarScroll")
        side_scroll.setWidgetResizable(True)
        side_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        side_scroll.setWidget(sidebar)
        side_scroll.setFixedWidth(226)
        side_scroll.setAccessibleName("Навигация TimeLine")
        root.addWidget(side_scroll)
        self.pages = QStackedWidget()
        self.pages.setObjectName("page")
        root.addWidget(self.pages, 1)
        self.tasks_page = QWidget()
        content = self.tasks_page
        self.pages.addWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        header = QHBoxLayout()
        title = QVBoxLayout()
        title.setSpacing(4)
        title.addWidget(label("Мои задачи", "heading"))
        self.deadline_summary = label("", "small", True)
        title.addWidget(self.deadline_summary)
        header.addLayout(title, 1)
        focus = button("Начать занятие", lambda: self.open_focus(self.selected_id()))
        focus.setIcon(icon("focus"))
        header.addWidget(focus)
        header.addWidget(button("Новая задача", self.add_task, True))
        layout.addLayout(header)
        card, card_layout = panel(14, 10)
        layout.addWidget(card, 1)
        self.toolbar = QWidget()
        controls = QVBoxLayout(self.toolbar)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(12)
        tabs = QHBoxLayout()
        tabs.setSpacing(6)
        self.counters = []
        for caption in ("Все", "Новые", "В работе", "Выполненные"):
            tab = button(caption, self.fill_table)
            tab.setObjectName("statusFilter")
            tab.setProperty("caption", caption)
            tab.setCheckable(True)
            tab.setAutoExclusive(True)
            tab.setMinimumHeight(36)
            self.counters.append(tab)
            tabs.addWidget(tab)
        self.counters[0].setChecked(True)
        tabs.addStretch()
        self.select_button = button("Выбрать", self.toggle_selection)
        self.select_button.setToolTip("Выбрать несколько задач")
        self.select_button.setMinimumHeight(36)
        tabs.addWidget(self.select_button)
        controls.addLayout(tabs)
        filters = QHBoxLayout()
        filters.setSpacing(10)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Поиск по названию")
        self.search.setAccessibleName("Поиск по названию")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icon("search"), QLineEdit.ActionPosition.LeadingPosition)
        self.subject = QComboBox()
        self.subject.setAccessibleName("Предмет")
        self.subject.setMinimumWidth(220)
        self.subject.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.subject.setMinimumContentsLength(10)
        filters.addWidget(self.search, 2)
        filters.addWidget(self.subject, 1)
        self.clear_filters = button("Сбросить", self.reset_filters)
        self.clear_filters.setAccessibleName("Сбросить поиск и фильтры")
        self.clear_filters.setObjectName("ghost")
        filters.addWidget(self.clear_filters)
        controls.addLayout(filters)
        card_layout.addWidget(self.toolbar)
        self.table = table(["Задача", "Предмет", "Срок", "Статус"])
        self.table.setStyleSheet("QTableWidget::item { padding: 0; }")
        self.table.setAccessibleName("Список учебных задач")
        header = self.table.horizontalHeader()
        header.setSectionsClickable(True)
        header.sectionClicked.connect(self.sort_by_date)
        sort_key = QKeySequence("Ctrl+Shift+D")
        sort_shortcut = QShortcut(sort_key, content)
        sort_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        sort_shortcut.activated.connect(self.sort_by_date)
        self.table.horizontalHeaderItem(2).setToolTip("Изменить порядок по сроку · " + sort_key.toString(QKeySequence.NativeText))
        self.table.verticalHeader().setDefaultSectionSize(84)
        for column, width in ((1, 134), (2, 130), (3, 127)):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(column, width)
        self.table.cellDoubleClicked.connect(lambda row, column: self.open_selected())
        card_layout.addWidget(self.table, 1)
        empty = QWidget()
        empty_layout = QVBoxLayout(empty)
        empty_layout.addStretch()
        self.empty_title = label("", "section", True)
        self.empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.empty_title)
        self.empty_message = label("", "muted", True)
        self.empty_message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.empty_message)
        self.example_button = button("Загрузить примеры", self.load_examples)
        empty_layout.addWidget(self.example_button, alignment=Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addStretch()
        self.empty_state = empty
        card_layout.addWidget(empty, 1)
        self.summary = label("", "small", True)
        self.summary.setMinimumHeight(44)
        self.list_summary = ""
        actions = QHBoxLayout()
        actions.addWidget(self.summary, 1)
        self.open_button = button("Открыть", self.open_selected)
        self.edit_button = button("Изменить", self.edit_selected)
        self.delete_button = button("Удалить", self.delete_selected)
        self.delete_button.setObjectName("danger")
        self.done_button = button("Завершить", self.mark_done)
        for item in (self.open_button, self.edit_button, self.done_button):
            actions.addWidget(item)
        actions.addWidget(self.delete_button)
        card_layout.addLayout(actions)
        self.search.textChanged.connect(self.fill_table)
        self.subject.currentIndexChanged.connect(self.fill_table)
        self.subject.currentTextChanged.connect(self.subject.setToolTip)
        self.table.itemSelectionChanged.connect(self.update_buttons)
        for key, action in ((QKeySequence("Ctrl+N"), self.add_task), (QKeySequence.StandardKey.Find, self.search.setFocus)):
            shortcut = QShortcut(key, content)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(action)
        open_shortcut = QShortcut(QKeySequence("Return"), self.table)
        open_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        open_shortcut.activated.connect(self.open_selected)
        self.refresh()

    def handle_error(self, error):
        feedback(self.summary, str(error), "error")
        if self.planner.user_id is None:
            self.table.setRowCount(0)
            self.logged_out.emit()
        elif self.pages.currentWidget() is not self.tasks_page:
            QMessageBox.warning(self, "Раздел недоступен", str(error))

    def refresh(self):
        try:
            user = self.planner.current_user()
            display_name = user["full_name"].strip() or user["username"]
            self.account.set_full_text(display_name)
            self.avatar.setText(display_name[0].upper())
            self.account_role.setText("Администратор" if user["role"] == "admin" else "Пользователь")
            self.profile_button.setToolTip(f"Личный профиль: {display_name}")
            self.admin_button.setVisible(user["role"] == "admin")
            all_tasks = self.planner.list_tasks()
            if self.focus_page and self.focus_page.session:
                key = self.focus_page.selected["id"]
                if not any(t["id"] == key and t["status"] != "Выполнена" for t in all_tasks):
                    self.focus_page.reset()
            today = QDate.currentDate().toString("yyyy-MM-dd")
            active = [task for task in all_tasks if task["status"] != "Выполнена"]
            overdue = sum(task["due_date"] < today for task in active)
            due_today = sum(task["due_date"] == today for task in active)
            deadline_text = f"На сегодня: {due_today}  ·  Просрочено: {overdue}"
            if not all_tasks:
                deadline_text = "Создайте первую задачу или загрузите примеры."
            elif not active:
                deadline_text = "Все задачи завершены."
            elif not due_today and not overdue:
                first = QDate.fromString(active[0]["due_date"], "yyyy-MM-dd")
                deadline_text = "Ближайший срок " + first.toString("dd.MM.yyyy")
            feedback(self.deadline_summary, deadline_text, "notice" if overdue else "small")
            self.total = len(all_tasks)
            if not self.total:
                if self.batch_mode:
                    self.toggle_selection()
                self.resetting_filters = True
                self.search.clear()
                self.descending = False
                self.counters[0].setChecked(True)
                self.resetting_filters = False
            self.toolbar.setVisible(bool(self.total))
            for tab, status in zip(self.counters, ("", *STATUSES)):
                count = sum(task["status"] == status for task in all_tasks) if status else self.total
                tab.setText(f"{tab.property('caption')}  {count}")
            old = self.subject.currentData()
            self.subject.blockSignals(True)
            self.subject.clear()
            self.subject.addItem("Все предметы", "")
            for name in sorted({task["subject"] for task in all_tasks}):
                self.subject.addItem(name, name)
                self.subject.setItemData(self.subject.count() - 1, name, Qt.ItemDataRole.ToolTipRole)
            self.subject.setCurrentIndex(max(0, self.subject.findData(old)))
            self.subject.blockSignals(False)
            self.subject.setToolTip(self.subject.currentText())
            return self.fill_table(loaded=all_tasks)
        except (AccessError, StorageError) as error:
            self.handle_error(error)

    def sort_by_date(self, column=2):
        if column == 2:
            self.descending = not self.descending
            self.fill_table()

    def fill_table(self, _=None, *, loaded=None):
        if self.resetting_filters:
            return
        self.table.horizontalHeaderItem(2).setText("Срок ↓" if self.descending else "Срок ↑")
        status = next(name for tab, name in zip(self.counters, ("", *STATUSES)) if tab.isChecked())
        selected_ids = set(self.selected_ids())
        subject = self.subject.currentData() or ""
        search = self.search.text().strip()
        if loaded is not None and not (search or subject or status):
            tasks = loaded[::-1] if self.descending else loaded
        else:
            try:
                tasks = self.planner.list_tasks(search, subject, status, self.descending)
            except (AccessError, StorageError) as error:
                self.handle_error(error)
                return
        selection = self.table.selectionModel()
        selection.blockSignals(True)
        self.table.setRowCount(0)
        self.table.setRowCount(len(tasks))
        today = QDate.currentDate()
        for row, task in enumerate(tasks):
            deadline = QDate.fromString(task["due_date"], "yyyy-MM-dd")
            date_text = deadline.toString("dd.MM.yyyy")
            due_note = ""
            if task["status"] != "Выполнена":
                if deadline < today:
                    due_note = "Просрочено"
                elif deadline == today:
                    due_note = "Сегодня"
                elif deadline == today.addDays(1):
                    due_note = "Завтра"
            for column, text in enumerate((task["title"], task["subject"], date_text, task["status"])):
                item = QTableWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, task["id"])
                item.setToolTip(text)
                if column == 0 and task["description"]:
                    item.setToolTip(text + "\n\n" + task["description"])
                item.setData(Qt.ItemDataRole.AccessibleTextRole, text)
                if column == 2 and due_note:
                    item.setData(Qt.ItemDataRole.AccessibleTextRole, due_note + ", " + date_text)
                item.setText("")
                self.table.setItem(row, column, item)
            subject = ElidedLabel(task["subject"], lines=2)
            subject.setMargin(9)
            subject.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self.table.setCellWidget(row, 1, subject)
            deadline_text = due_note + "\n" + date_text if due_note else date_text
            deadline_label = label(deadline_text, "error" if due_note == "Просрочено" else "notice" if due_note else "")
            deadline_label.setMargin(9)
            deadline_label.setToolTip(deadline_text)
            deadline_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self.table.setCellWidget(row, 2, deadline_label)
            self.table.setCellWidget(row, 3, status_cell(task["status"]))
            self.table.setCellWidget(row, 0, task_cell(task))
            if task["id"] in selected_ids:
                if self.batch_mode:
                    selection.select(self.table.model().index(row, 0),
                                     QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
                else:
                    self.table.selectRow(row)
        selection.blockSignals(False)
        total = self.total
        self.table.setVisible(bool(tasks))
        self.empty_state.setVisible(not tasks)
        self.empty_title.setText("Задач пока нет" if total == 0 else "Задачи не найдены")
        self.empty_message.setText("Для старта достаточно названия и предмета. Срок можно изменить позже."
                                   if total == 0 else "Попробуйте изменить запрос или сбросить фильтры.")
        self.example_button.setVisible(total == 0)
        self.clear_filters.setVisible(bool(self.search.text() or self.subject.currentIndex() > 0 or status or self.descending))
        self.list_summary = f"Показано {len(tasks)} из {total}"
        self.update_buttons()
        return True

    def reset_filters(self):
        self.resetting_filters = True
        self.search.clear()
        self.subject.setCurrentIndex(0)
        self.counters[0].setChecked(True)
        self.descending = False
        self.resetting_filters = False
        self.fill_table()
        self.search.setFocus()

    def update_buttons(self):
        rows = self.table.selectionModel().selectedRows()
        self.select_button.setEnabled(self.batch_mode or self.table.rowCount() > 0)
        for item in (self.open_button, self.edit_button):
            item.setVisible(bool(rows) and not self.batch_mode)
            item.setEnabled(bool(rows) and not self.batch_mode)
        self.delete_button.setVisible(bool(rows))
        self.delete_button.setEnabled(bool(rows))
        pending = any(
            self.table.item(row.row(), 3).data(Qt.ItemDataRole.AccessibleTextRole) != "Выполнена"
            for row in rows if self.table.item(row.row(), 3) is not None
        )
        self.reopen = bool(rows) and not pending and not self.batch_mode
        self.done_button.setEnabled(pending or self.reopen)
        self.done_button.setVisible(pending or self.reopen)
        self.done_button.setText("В работу" if self.reopen else "Завершить")
        self.done_button.setIcon(icon("history" if self.reopen else "check"))
        if self.batch_mode:
            feedback(self.summary, f"Выбрано: {len(rows)}" if rows else "Нажмите на нужные строки", "small")
        else:
            text = self.list_summary
            if not rows and self.table.rowCount():
                text += "    ·    Двойной щелчок открывает задачу"
            feedback(self.summary, text if self.total else "", "small")

    def toggle_selection(self):
        self.batch_mode = not self.batch_mode
        self.table.clearSelection()
        if self.batch_mode:
            self.table.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
            self.select_button.setText("Отменить выбор")
            self.select_button.setToolTip("Вернуться к выбору одной задачи")
            self.table.setFocus()
        else:
            self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            self.select_button.setText("Выбрать")
            self.select_button.setToolTip("Выбрать несколько задач")
        self.update_buttons()

    def selected_ids(self):
        return [index.data(Qt.ItemDataRole.UserRole) for index in self.table.selectionModel().selectedRows()]

    def selected_id(self):
        ids = self.selected_ids()
        return ids[0] if len(ids) == 1 and not self.batch_mode else None

    def can_navigate(self):
        current = self.pages.currentWidget()
        if getattr(current, "worker", None) is not None:
            feedback(current.message, "Дождитесь завершения текущего запроса.", "notice")
            return False
        confirm_discard = getattr(current, "confirm_discard", None)
        return confirm_discard is None or confirm_discard()

    def select_navigation(self, selected):
        for item, name in self.navigation:
            active = item is selected
            item.setObjectName("navActive" if active else "nav")
            item.setIcon(icon(name + ("" if active else "-light")))
            item.style().unpolish(item)
            item.style().polish(item)

    def switch_page(self, page, navigation=None):
        previous = self.pages.currentWidget()
        self.pages.setCurrentWidget(page)
        self.select_navigation(navigation)
        if previous is not page and previous is not self.tasks_page and previous is not self.focus_page:
            self.pages.removeWidget(previous)
            previous.deleteLater()

    def show_tasks_page(self):
        if self.can_navigate():
            self.return_to_tasks()

    def return_to_tasks(self, result=None):
        page = self.pages.currentWidget()
        saved = isinstance(page, TaskFormDialog) and result == QDialog.DialogCode.Accepted
        self.switch_page(self.tasks_page, self.tasks_nav)
        if not self.refresh() or not saved:
            return
        if self.batch_mode:
            self.toggle_selection()
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item.data(Qt.ItemDataRole.UserRole) == page.task_id:
                self.table.selectRow(row)
                self.table.scrollToItem(item)
                feedback(self.summary, "Задача сохранена", "success")
                return
        feedback(self.summary, "Сохранено. Задача скрыта фильтрами.", "success")

    def show_page(self, page_class, navigation, *args):
        if not self.can_navigate():
            return
        try:
            self.planner.current_user()
            page = page_class(*args)
        except (AccessError, StorageError) as error:
            self.handle_error(error)
            return
        page.setParent(self.pages)
        page.setWindowFlags(Qt.WindowType.Widget)
        page.setMinimumSize(0, 0)
        page.setObjectName("page")
        self.pages.addWidget(page)
        if isinstance(page, QDialog):
            page.finished.connect(self.return_to_tasks)
            for item in page.findChildren(QPushButton):
                if item.text() == "Закрыть":
                    item.setText("К задачам")
        self.switch_page(page, navigation)
        if isinstance(page, TaskFormDialog):
            page.set_subjects([self.subject.itemText(index) for index in range(1, self.subject.count())])
            page.title.setFocus()
        return page

    def add_task(self):
        self.show_page(TaskFormDialog, self.tasks_nav, self.planner)

    def open_selected(self):
        self.open_selected_page(TaskDetailDialog)

    def edit_selected(self):
        self.open_selected_page(TaskFormDialog)

    def open_selected_page(self, page_class):
        task_id = self.selected_id()
        if task_id is not None:
            self.show_page(page_class, self.tasks_nav, self.planner, task_id)

    def delete_selected(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        ids = [row.data(Qt.ItemDataRole.UserRole) for row in rows]
        if len(rows) == 1:
            title = rows[0].data(Qt.ItemDataRole.AccessibleTextRole)
            message = f"Удалить «{title}» вместе с планом и вложениями?"
        else:
            message = f"Удалить выбранные задачи ({len(rows)}) вместе с их планами и вложениями?"
        if not confirm_action(self, "Подтвердите удаление", message):
            return
        try:
            self.planner.delete_tasks(ids)
            self.table.clearSelection()
            if self.refresh():
                feedback(self.summary, f"Удалено задач: {len(ids)}", "success")
        except (AccessError, StorageError, ValidationError) as error:
            self.handle_error(error)

    def mark_done(self):
        ids = self.selected_ids()
        if ids:
            try:
                reopen = self.reopen
                self.planner.set_task_statuses(ids, "В работе" if reopen else "Выполнена")
                self.table.clearSelection()
                if self.refresh():
                    result = "Задача снова в работе" if reopen else f"Завершено задач: {len(ids)}"
                    feedback(self.summary, result, "success")
            except (AccessError, StorageError, ValidationError) as error:
                self.handle_error(error)

    def open_admin(self):
        self.show_page(AdminDialog, self.admin_button, self.planner)

    def open_profile(self):
        from ui_profile import ProfilePage
        page = self.show_page(ProfilePage, None, self.planner)
        if page is not None:
            page.updated.connect(self.refresh)

    def open_history(self):
        from ui_history import HistoryPage
        self.show_page(HistoryPage, self.history_nav, self.planner)

    def open_reports(self):
        from ui_reports import ReportsPage
        self.show_page(ReportsPage, self.reports_nav, self.planner)

    def open_stats(self):
        from ui_stats import StatisticsPage
        self.show_page(StatisticsPage, self.stats_nav, self.planner)

    def open_mail(self):
        self.open_settings(tab=1)

    def open_analysis(self):
        from ui_analysis import AnalysisDialog
        page = self.show_page(AnalysisDialog, self.analysis_nav, self.planner)
        if page is not None:
            page.settings_button.hide()
            page.close_button.hide()
            page.settings = self.open_ai_settings
            page.validation = self.open_validation
            page.validation_button.clicked.disconnect()
            page.validation_button.clicked.connect(self.open_validation)

    def open_validation(self):
        from ui_analysis import ValidationDialog
        page = self.show_page(ValidationDialog, self.analysis_nav)
        if page is not None:
            page.close_button.setText("К ИИ-плану")
            page.finished.disconnect(self.return_to_tasks)
            page.finished.connect(self.open_analysis)
            page.settings_button.hide()
            page.settings = self.open_ai_settings
            page.load_saved()

    def open_ai_settings(self):
        self.open_settings(tab=0)

    def open_settings(self, *, tab=None):
        if cloud_service.enabled():
            return
        from ui_settings import SettingsPage

        page = self.pages.currentWidget()
        if not isinstance(page, SettingsPage):
            page = self.show_page(SettingsPage, self.settings_nav)
        if page is not None and tab is not None:
            page.tabs.setCurrentIndex(tab)

    def load_examples(self):
        from demo_data import load_examples
        try:
            count = load_examples(self.planner)
            self.refresh()
            self.summary.setText(f"Добавлено примеров: {count}." if count else "Примеры загружаются только в пустой список задач.")
        except (AccessError, StorageError) as error:
            self.handle_error(error)

    def logout(self):
        if not self.can_navigate():
            return
        self.planner.logout()
        self.logged_out.emit()

    def about(self):
        page = self.show_page(QWidget, self.about_nav)
        if page is None:
            return
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(label("О TimeLine", "heading"))
        layout.addWidget(label("Учебный планировщик с ИИ", "section"))
        layout.addWidget(label("Сравнивайте приоритеты, планируйте неделю и занимайтесь с таймером в разделе «Фокус».", "muted", True))
        card, content = panel(20, 12)
        card.setMaximumWidth(620)
        content.addWidget(label("Как работает приложение", "section"))
        content.addWidget(label("1. Добавьте задания и сроки.\n2. Откройте раздел «ИИ-план учёбы».\n3. Укажите время, получите и сохраните план.", "muted", True))
        content.addWidget(label("Python · PySide6 · PostgreSQL · Gemini", "small"))
        layout.addWidget(card)
        layout.addStretch()
        layout.addWidget(label("Ескендиров Масуд и Беркиндиев Даурен\nИС-24, Б-1", "small"))

    def open_focus(self, task_id=None):
        if not self.can_navigate():
            return
        from ui_focus import FocusPage
        try:
            if self.focus_page is None:
                self.focus_page = FocusPage(self.planner, self.focus_nav, self.add_task, self.handle_error)
                self.pages.addWidget(self.focus_page)
            if task_id is not None:
                self.focus_page.filter = None
            self.focus_page.reload()
            if task_id is not None:
                for index, task in enumerate(self.focus_page.rows):
                    if task["id"] == task_id:
                        self.focus_page.list.setCurrentRow(index)
                        break
                else:
                    self.focus_page.subtitle.set_full_text("Задача уже выполнена. Выберите другое задание.")
            self.switch_page(self.focus_page, self.focus_nav)
        except (AccessError, StorageError, ValidationError) as error:
            self.handle_error(error)
