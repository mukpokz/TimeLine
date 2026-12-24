import json
from datetime import date

from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtGui import QKeySequence, QShortcut, QTextOption
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLineEdit, QComboBox, QTableWidgetItem, QHeaderView,
    QStackedWidget, QTextEdit,
)

from reports import session_text
from planner import AccessError, StorageError
from ui_common import table, label, button, panel, feedback, icon, local_time, task_cell


def record_title(record):
    text = record["details"]
    if record["action"] == "Сохранён анализ":
        return "План учёбы №" + text
    if record["kind"] == "ИИ" and text.startswith("{"):
        try:
            saved = json.loads(text)
            tasks = saved.get("request", {}).get("tasks")
            title = tasks[0]["title"] if tasks else saved.get("title")
            return str(title or "План учёбы")
        except (ValueError, KeyError, TypeError, AttributeError):
            return "Данные недоступны"
    return text


class HistoryPage(QWidget):
    def __init__(self, planner):
        super().__init__()
        self.planner = planner
        self.owner = planner.user_id
        self.rows = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        header = QHBoxLayout()
        header.addWidget(label("История", "heading"), 1)
        self.refresh_button = button("Обновить", self.refresh)
        self.refresh_button.setObjectName("ghost")
        self.back_button = button("К списку", self.show_list)
        self.back_button.setShortcut(QKeySequence("Esc"))
        header.addWidget(self.refresh_button)
        header.addWidget(self.back_button)
        layout.addLayout(header)
        self.pages = QStackedWidget()
        layout.addWidget(self.pages, 1)
        card, body = panel(14, 10)
        self.pages.addWidget(card)
        tools = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setAccessibleName("Поиск в истории")
        self.search.setPlaceholderText("Поиск по названию, действию или ответу")
        self.search.addAction(icon("search"), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setClearButtonEnabled(True)
        self.setFocusProxy(self.search)
        self.kind = QComboBox()
        self.kind.setAccessibleName("Раздел истории")
        self.kind.setMinimumWidth(160)
        self.kind.addItem("Все разделы", "")
        for text in ("Задачи", "ИИ", "Аккаунт", "Отчёты", "Фокус"):
            self.kind.addItem(text, text)
        self.clear_filters = button("Сбросить", self.reset_filters)
        self.clear_filters.setObjectName("ghost")
        tools.addWidget(self.search, 1)
        tools.addWidget(self.kind)
        tools.addWidget(self.clear_filters)
        body.addLayout(tools)
        self.table = table(["Событие", "Раздел", "Дата и время"])
        self.table.setAccessibleName("Журнал действий")
        self.table.setStyleSheet("QTableWidget::item { padding: 0 10px; }")
        self.table.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        self.table.verticalHeader().setMinimumSectionSize(60)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header = self.table.horizontalHeader()
        for column in (1, 2):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        body.addWidget(self.table, 1)
        self.empty = label("", "muted", True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body.addWidget(self.empty, 1)
        self.message = label("", "small", True)
        body.addWidget(self.message)
        record_card, record_body = panel(18, 10)
        self.pages.addWidget(record_card)
        self.details_title = label("", "section", True)
        self.timestamp = label("", "small")
        record_body.addWidget(self.details_title)
        record_body.addWidget(self.timestamp)
        self.details = QTextEdit()
        self.details.setAccessibleName("Подробности записи в истории")
        self.details.setReadOnly(True)
        self.details.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.details.setStyleSheet("QTextEdit { border: none; padding: 0; }")
        record_body.addWidget(self.details, 1)
        self.table.itemSelectionChanged.connect(self.show_details)
        self.table.cellClicked.connect(self.open_record)
        for key in ("Return", "Enter"):
            open_shortcut = QShortcut(QKeySequence(key), self.table)
            open_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            open_shortcut.activated.connect(self.open_record)
        self.search.textChanged.connect(self.refresh)
        self.kind.currentIndexChanged.connect(self.refresh)
        find = QShortcut(QKeySequence.StandardKey.Find, card)
        find.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        find.activated.connect(self.search.setFocus)
        self.refresh()

    def reset_filters(self):
        with QSignalBlocker(self.search), QSignalBlocker(self.kind):
            self.search.clear()
            self.kind.setCurrentIndex(0)
        self.refresh()
        self.search.setFocus()

    def show_list(self):
        if self.pages.currentIndex() == 1:
            self.pages.setCurrentIndex(0)
            self.table.setFocus()
        self.back_button.hide()
        self.refresh_button.show()

    def open_record(self):
        if self.planner.user_id != self.owner:
            self.refresh()
            return
        if not self.table.selectedItems():
            return
        self.pages.setCurrentIndex(1)
        self.refresh_button.hide()
        self.back_button.show()
        self.details.setFocus()

    def show_details(self):
        row = self.table.currentRow()
        if self.planner.user_id != self.owner or not 0 <= row < len(self.rows) or not self.table.selectedItems():
            self.details_title.clear()
            self.timestamp.clear()
            self.details.clear()
            return
        record = self.rows[row]
        action = record["action"]
        self.details_title.setText(record_title(record) if action == "Сохранён анализ" else action)
        self.timestamp.setText(record["kind"] + "   ·   " + local_time(record["saved_at"]))
        text = record["details"]
        try:
            if action == "Сохранён анализ":
                saved = self.planner.get_analysis(int(text))
                text = session_text(saved)
                text += self.source_text(saved["snapshot"], saved["model"])
            elif text.startswith("{") and record["kind"] == "ИИ":
                saved = json.loads(text)
                if action == "Сохранён план задачи":
                    text = f"{saved['title']}\n\n{saved['plan']}"
                    if saved["description"]:
                        text += "\n\nОписание задачи\n" + saved["description"]
                else:
                    text = saved["title"]
                    if saved["result"]:
                        text += "\n\n" + saved["result"]
                    text += self.source_text(saved["request"], saved["request"].get("model"))
        except (AccessError, StorageError) as error:
            text = str(error)
        except (ValueError, KeyError, TypeError, AttributeError, IndexError):
            text = "Не удалось прочитать данные этой записи. Остальная история доступна."
        self.details.setPlainText(text or "Дополнительных данных нет.")

    def source_text(self, request, model):
        lines = []
        if model:
            lines.append("Модель: " + model)
        if "tasks" in request:
            lines.append(f"Доступно {request['available_minutes']} мин")
            weights = request.get("weights", [])
            if len(weights) == 3:
                lines.append(f"Срочность {weights[0]}%, важность {weights[1]}%, сложность {weights[2]}%")
            for task in request["tasks"]:
                data = [task["title"]]
                if "score" in task:
                    data.append(f"{task['score']:g} из 100")
                if task.get("due_date"):
                    data.append("срок " + date.fromisoformat(task["due_date"]).strftime("%d.%m.%Y"))
                lines.append(" · ".join(data))
                if task.get("description"):
                    lines.append(task["description"])
        else:
            if request.get("description"):
                lines.append(request["description"])
            if request.get("attachments"):
                lines.append("Вложения: " + ", ".join(request["attachments"]))
        return "\n\nИсходные данные\n" + "\n".join(lines) if lines else ""

    def refresh(self):
        self.show_list()
        self.table.setRowCount(0)
        self.show_details()
        filtered = bool(self.search.text() or self.kind.currentData())
        self.clear_filters.setVisible(filtered)
        try:
            if self.planner.user_id != self.owner:
                raise AccessError("Сеанс изменился. Откройте историю заново.")
            self.rows = self.planner.list_history(self.search.text(), self.kind.currentData())
        except (AccessError, StorageError) as error:
            self.rows = []
            self.table.hide()
            feedback(self.empty, str(error), "error")
            feedback(self.message)
            return
        self.table.setRowCount(len(self.rows))
        for index, row in enumerate(self.rows):
            title = record_title(row)
            action = row["action"]
            event = QTableWidgetItem()
            event.setData(Qt.ItemDataRole.AccessibleTextRole, action + " " + title)
            self.table.setItem(index, 0, event)
            cell = task_cell({"title": title or action, "description": action if title else ""})
            cell.layout().setContentsMargins(0, 8, 0, 8)
            self.table.setCellWidget(index, 0, cell)
            self.table.setItem(index, 1, QTableWidgetItem(row["kind"]))
            self.table.setItem(index, 2, QTableWidgetItem(local_time(row["saved_at"])))
        self.table.setVisible(bool(self.rows))
        if not self.rows:
            feedback(self.empty, "Ничего не найдено. Измените запрос или сбросьте фильтры." if filtered
                     else "Здесь появятся изменения задач, запросы к ИИ и другие действия.")
        else:
            self.empty.hide()
        feedback(self.message, f"Записей: {len(self.rows)}     ·     Нажмите на строку, чтобы открыть запись." if self.rows else "", "small")
