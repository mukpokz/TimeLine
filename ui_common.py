from pathlib import Path
from datetime import datetime, timezone
import re
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QIcon, QTextLayout, QTextOption
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import (
    QLabel, QMessageBox, QPushButton, QTableWidget, QAbstractItemView, QHeaderView,
    QFrame, QVBoxLayout, QHBoxLayout, QSizePolicy,
)

SPAM_HINT = "Если письмо не пришло, проверьте папку «Спам»."

STYLE = """
QWidget { font-family: 'Golos Text'; font-size: 15px; color: #242424; background: transparent; }
QMainWindow, QDialog, QWidget#page { background: #F3EFE7; }
QFrame#surface { background: #FFFCF7; border: 1px solid #DCD6CC; border-radius: 12px; }
QFrame#sidebar, QScrollArea#sidebarScroll { background: #292929; border: none; }
QFrame#brand { background: #EAE5DC; border: none; }
QFrame#brand { border-radius: 12px; }
QLabel#heading { font-size: 30px; font-weight: 700; }
QLabel#section { font-size: 17px; font-weight: 600; }
QLabel#taskTitle { font-size: 15px; font-weight: 600; }
QLabel#eyebrow { font-size: 12px; font-weight: 500; color: #514D46; }
QLabel#navCaption { font-size: 12px; font-weight: 600; color: #D7D0C5; }
QLabel#muted, QLabel#brandMuted { color: #514D46; }
QLabel#small { color: #514D46; font-size: 13px; }
QLabel#error { color: #9C3028; }
QLabel#success { color: #285B3C; }
QLabel#notice { color: #795017; }
QLabel#recommendation { background: #EAE5DC; color: #292929; border-radius: 8px; padding: 10px 12px; font-weight: 600; }
QLabel#brandTitle { color: #292929; font-size: 23px; font-weight: 600; }
QLabel#brandHero { color: #292929; font-size: 32px; font-weight: 600; }
QLabel#brandMark { color: #FFFCF7; background: #292929; border-radius: 8px; font-size: 17px; font-weight: 600; }
QFrame#accountDivider { background: #DCD6CC; border: none; }
QLabel#accountAvatar { background: #292929; color: #FFFCF7; border-radius: 8px; font-size: 17px; font-weight: 600; }
QLabel#accountName { font-weight: 600; }
QLabel#accountRole { color: #514D46; font-size: 12px; }
QPushButton#accountProfile, QPushButton#accountLogout {
    background: transparent; border: 1px solid transparent; border-radius: 8px;
    padding: 4px 6px; text-align: left;
}
QPushButton#accountProfile:hover { background: #F3EFE7; }
QPushButton#accountProfile:focus, QPushButton#accountLogout:focus { border-color: #514D46; }
QPushButton#accountLogout { color: #9C3028; font-size: 13px; }
QPushButton#accountLogout:hover { background: #F4E8DF; }
QPushButton#statusFilter { color: #514D46; font-size: 14px; font-weight: 500; border-color: transparent; padding: 6px 12px; }
QPushButton#statusFilter:hover { background: #F0EBE2; }
QPushButton#statusFilter:checked { background: #292929; color: #FFFCF7; }
QPushButton#statusFilter:focus { border: 2px solid #8F877B; padding: 5px 11px; }
QLabel#planTag { font-size: 12px; font-weight: 500; color: #514D46; background: #EAE5DC; padding: 2px 6px; border-radius: 4px; }
QLabel#statusNew { color: #292929; background: #EAE5DC; border-radius: 7px; padding: 3px 10px; font-size: 13px; }
QLabel#statusWorking { color: #795017; background: #F4EAD5; border-radius: 7px; padding: 3px 10px; font-size: 13px; }
QLabel#statusDone { color: #285B3C; background: #E9F0E8; border-radius: 7px; padding: 3px 10px; font-size: 13px; }
QLineEdit, QTextEdit, QTextBrowser, QComboBox, QDateEdit, QSpinBox {
    background: #FFFCF7; border: 1px solid #928779; border-radius: 8px;
    padding: 9px 11px; min-height: 22px; selection-background-color: #E7E0D5; selection-color: #292929;
}
QLineEdit, QTextEdit { placeholder-text-color: #6E685F; }
QLineEdit#authField { padding: 10px 12px; min-height: 0; }
QLineEdit#authField:focus { padding: 9px 11px; border: 2px solid #292929; }
QLineEdit:focus, QTextEdit:focus, QTextBrowser:focus, QComboBox:focus, QDateEdit:focus, QSpinBox:focus { border: 2px solid #292929; padding: 8px 10px; }
QLineEdit:read-only { background: #F3EFE7; }
QTextEdit#description { background: #F7F3EB; min-height: 48px; max-height: 76px; }
QTextEdit#taskDescription { min-height: 60px; }
QTextEdit#taskPlan { min-height: 92px; }
QListWidget#attachments { background: #F7F3EB; border: 1px solid #DCD6CC; border-radius: 6px; }
QListWidget#attachments::item { padding: 5px 8px; }
QListWidget#attachments::item:selected { background: #E7E0D5; color: #292929; }
QComboBox { padding-right: 5px; }
QComboBox:focus { padding-right: 4px; }
QComboBox::drop-down { width: 26px; border: none; }
QComboBox::down-arrow, QDateEdit::down-arrow { image: url("__ASSETS__/chevron.svg"); width: 12px; height: 12px; }
QComboBox QAbstractItemView { background: #FFFCF7; color: #292929; selection-background-color: #E7E0D5; selection-color: #292929; }
QDateEdit::drop-down { border: none; width: 26px; }
QDateEdit, QSpinBox { max-height: 22px; }
QSpinBox { padding-right: 27px; qproperty-alignment: AlignCenter; }
QSpinBox:focus { padding-right: 26px; }
QSpinBox::up-button, QSpinBox::down-button { subcontrol-origin: padding; width: 24px; border: none; background: transparent; }
QSpinBox::up-button { subcontrol-position: top right; }
QSpinBox::down-button { subcontrol-position: bottom right; }
QSpinBox::up-button:hover, QSpinBox::down-button:hover { background: #E7E0D5; }
QSpinBox::up-arrow { image: url("__ASSETS__/chevron-up.svg"); width: 11px; height: 11px; }
QSpinBox::down-arrow { image: url("__ASSETS__/chevron.svg"); width: 11px; height: 11px; }
QPushButton { background: #FFFCF7; border: 1px solid #928779; border-radius: 8px; padding: 8px 13px; font-weight: 600; }
QPushButton:hover { background: #E7E0D5; border-color: #514D46; }
QPushButton:focus { border: 2px solid #292929; padding: 7px 12px; }
QPushButton#primary { background: #292929; border-color: #292929; color: #FFFCF7; }
QPushButton#primary:hover { background: #41403D; }
QPushButton#primary:focus { border-color: #BCAF9A; }
QPushButton#primary:pressed { background: #171717; }
QPushButton#danger { color: #9C3028; background: #F5E6DF; border-color: transparent; }
QPushButton#danger:hover { background: #EFDBD2; }
QPushButton#danger:focus { border-color: #9C3028; }
QPushButton#ghost { border: 1px solid transparent; background: transparent; color: #514D46; }
QPushButton#ghost:hover { background: #EAE5DC; color: #292929; }
QPushButton#ghost:focus { border-color: #514D46; }
QPushButton#ghost:disabled { color: #7B7165; background: transparent; }
QPushButton#nav, QPushButton#navActive { text-align: left; border: 1px solid transparent; background: transparent; color: #EDE7DD; padding: 7px 10px; font-weight: 500; }
QPushButton#nav:hover { background: #413F3C; color: #FFFCF7; }
QPushButton#nav:focus { border-color: #D7D0C5; }
QPushButton#navActive { background: #F3EFE7; color: #292929; font-weight: 600; }
QPushButton#navActive:focus { background: #DED5C4; border-color: #BCAF9A; }
QPushButton:disabled, QPushButton#primary:disabled, QPushButton#danger:disabled { color: #6E675F; background: #EAE5DC; border-color: #DCD6CC; }
QTableWidget { background: #FFFCF7; alternate-background-color: #FCF8F1; border: 1px solid #DCD6CC; selection-background-color: #E7E0D5; }
QTableWidget:focus { border-color: #514D46; }
QTableWidget::item { padding: 8px 10px; border-bottom: 1px solid #DCD6CC; }
QTableWidget::item:selected { background: #E7E0D5; color: #292929; }
QTableWidget::item:hover { background: #F0EBE2; }
QHeaderView { background: #EAE5DC; }
QHeaderView::section { background: #EAE5DC; color: #514D46; border: none; padding: 10px; font-size: 13px; font-weight: 600; }
QScrollBar:vertical { width: 10px; background: #F3EFE7; margin: 0; }
QScrollBar::handle:vertical { background: #8F877B; border-radius: 4px; min-height: 32px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QCheckBox { spacing: 8px; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid #8F877B; border-radius: 4px; background: #FFFCF7; }
QCheckBox::indicator:checked { background: #292929; image: url("__ASSETS__/check-light.svg"); }
QCheckBox:focus { outline: 1px solid #514D46; }
QTabWidget#serviceTabs::pane { border: 1px solid #DCD6CC; border-radius: 8px; }
QTabWidget#serviceTabs QTabBar::tab { color: #514D46; padding: 10px 18px; margin-right: 5px; border-radius: 7px; }
QTabWidget#serviceTabs QTabBar::tab:selected { background: #292929; color: #FFFCF7; }
QTabWidget#serviceTabs QTabBar::tab:!selected:hover { background: #EAE5DC; }
QMenuBar, QMenu { background: #F3EFE7; }
QToolTip { color: #292929; background: #FFFCF7; border: 1px solid #8F877B; padding: 6px; }
"""
STYLE = STYLE.replace("__ASSETS__", (Path(__file__).resolve().parent / "assets").as_posix())


def local_time(utc_text):
    try:
        value = datetime.fromisoformat(utc_text)
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone().strftime("%d.%m.%Y %H:%M")
    except (TypeError, ValueError, OverflowError, OSError):
        return "Дата неизвестна"


def label(text, name="", wrap=False):
    item = QLabel(text)
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setObjectName(name)
    item.setWordWrap(wrap)
    return item


def wrapped_label(text, name=""):
    visible = re.sub(r"(\S{18})(?=\S)", r"\1" + "\u200b", text)
    item = label(visible, name, True)
    item.setAccessibleName(text)
    return item


BUTTON_ICONS = {
    "Мои задачи": "list", "ИИ-план учёбы": "sparkles", "Админ-панель": "shield",
    "Примеры задач": "folder", "О приложении": "info", "Настройки": "gear", "Настройки ИИ": "gear",
    "Выйти": "logout", "Новая задача": "plus", "Открыть": "view",
    "Статистика":"chart", "История":"history", "Отчёты":"report", "Настройки почты":"gear",
    "Изменить": "edit", "Завершить": "check", "Удалить": "trash",
    "Сохранить анализ": "save", "Сохранить план": "save", "Составить ИИ-план": "sparkles",
    "Составить с ИИ": "sparkles", "Добавить задачу": "plus", "Сохранить изменения": "save",
}


def button(text, callback, primary=False):
    item = QPushButton(text)
    if primary:
        item.setObjectName("primary")
    item.setCursor(Qt.CursorShape.PointingHandCursor)
    item.setMinimumHeight(44)
    if text in BUTTON_ICONS:
        suffix = "-light" if primary else ""
        item.setIcon(icon(BUTTON_ICONS[text] + suffix))
        item.setIconSize(QSize(18, 18))
    item.clicked.connect(callback)
    return item


def panel(margin=24, spacing=16):

    frame = QFrame()
    frame.setObjectName("surface")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(margin, margin, margin, margin)
    layout.setSpacing(spacing)
    return frame, layout


def field_block(title, widget):
    layout = QVBoxLayout()
    layout.setSpacing(6)
    caption = label(title, "small", True)
    caption.setBuddy(widget)
    widget.setAccessibleName(title)
    layout.addWidget(caption)
    layout.addWidget(widget)
    return layout


def confirm_action(parent, title, message):
    buttons = QMessageBox.StandardButton
    answer = QMessageBox.question(parent, title, message, buttons.Yes | buttons.No, buttons.No)
    return answer == buttons.Yes


def feedback(item, text="", kind="muted"):
    item.setObjectName(kind)
    item.setText(text)
    item.style().unpolish(item)
    item.style().polish(item)
    item.setVisible(bool(text))


def status_badge(status):
    names = {"Новая": "statusNew", "В работе": "statusWorking", "Выполнена": "statusDone"}
    item = label(status, names.get(status, "statusNew"))
    item.setAlignment(Qt.AlignmentFlag.AlignCenter)
    item.setMinimumHeight(28)
    return item


def status_cell(status):
    frame = QFrame()
    layout = QHBoxLayout(frame)
    layout.setContentsMargins(8, 8, 8, 8)
    layout.addWidget(status_badge(status), alignment=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    frame.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    frame.setAccessibleName(status)
    return frame


def table(headers):
    item = QTableWidget(0, len(headers))
    item.setHorizontalHeaderLabels(headers)
    item.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    item.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    item.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    item.verticalHeader().hide()
    item.verticalHeader().setDefaultSectionSize(68)
    item.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    item.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    item.horizontalHeader().setHighlightSections(False)
    item.setShowGrid(False)
    item.setWordWrap(False)
    item.setTabKeyNavigation(False)
    item.setAlternatingRowColors(True)
    return item


def icon(name):
    return QIcon(str(Path(__file__).resolve().parent / "assets" / (name + ".svg")))


def logo_widget(width=164, light=False):
    name = "logo-light.svg" if light else "logo.svg"
    item = QSvgWidget(str(Path(__file__).resolve().parent / "assets" / name))
    item.setAccessibleName("TimeLine")
    item.setFixedSize(width, round(width / 4.8))
    return item


class ElidedLabel(QLabel):
    def __init__(self, text, name="", parent=None, *, lines=1):
        super().__init__(parent)
        self.preview_lines = lines
        self.setIndent(0)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setObjectName(name)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.set_full_text(text)

    def set_full_text(self, text):
        self.full_text = text
        self.setToolTip(text)
        self.setAccessibleName(text)
        self.update_preview()

    def update_preview(self):
        text = " ".join(self.full_text.split())
        width = max(1, self.contentsRect().width() - 2 * self.margin() - 2)
        font = self.fontMetrics()
        if self.preview_lines == 1 or font.horizontalAdvance(text) <= width:
            self.set_preview_text(font.elidedText(text, Qt.TextElideMode.ElideRight, width))
            return
        layout = QTextLayout(text, self.font())
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(option)
        layout.beginLayout()
        line = layout.createLine()
        line.setLineWidth(width)
        split = (line.textStart() + line.textLength()) * 2
        layout.endLayout()
        encoded = text.encode("utf-16-le")
        first = encoded[:split].decode("utf-16-le").rstrip()
        rest = encoded[split:].decode("utf-16-le").lstrip()
        last = font.elidedText(rest, Qt.TextElideMode.ElideRight, width)
        self.set_preview_text(first + "\n" + last if last else first)

    def set_preview_text(self, text):
        self.setText(text)
        if self.preview_lines > 1:
            font = self.fontMetrics()
            self.setMinimumHeight(font.height() + text.count("\n") * font.lineSpacing() + 2 * self.margin())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_preview()


def task_cell(task):
    frame = QFrame()
    box = QVBoxLayout(frame)
    box.setContentsMargins(10, 8, 10, 8)
    box.setSpacing(8)
    box.setAlignment(Qt.AlignmentFlag.AlignVCenter)
    title_row = QHBoxLayout()
    title_row.setSpacing(8)
    title = ElidedLabel(task["title"], "taskTitle", lines=2)
    title_row.addWidget(title, 1)
    if task.get("ai_plan"):
        title_row.addWidget(label("План", "planTag"), 0, Qt.AlignmentFlag.AlignTop)
    box.addLayout(title_row)
    if task["description"]:
        box.addWidget(ElidedLabel(task["description"], "small"))
    frame.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    return frame

