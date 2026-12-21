from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QComboBox, QTableWidgetItem

from planner import ValidationError, AccessError, StorageError
from ui_common import confirm_action, label, button, table, panel, field_block, feedback

ROLE_NAMES = {"user": "Пользователь", "admin": "Администратор"}


class AdminDialog(QDialog):
    def __init__(self, planner, parent=None):
        super().__init__(parent)
        self.planner = planner
        self.setWindowTitle("Админ-панель")
        self.setMinimumSize(900, 620)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(label("Аккаунты", "heading"))
        layout.addWidget(label("Управление ролями и доступом к TimeLine.", "muted"))
        card, content = panel(14, 12)
        layout.addWidget(card, 1)
        self.table = table(["Логин", "Роль", "Состояние"])
        self.table.setAccessibleName("Аккаунты TimeLine")
        self.table.verticalHeader().setDefaultSectionSize(48)
        content.addWidget(self.table, 1)
        actions = QHBoxLayout()
        self.role = QComboBox()
        self.role.setMinimumWidth(180)
        for value, name in ROLE_NAMES.items():
            self.role.addItem(name, value)
        actions.addLayout(field_block("Роль выбранного аккаунта", self.role))
        self.change_button = button("Сохранить роль", self.change_role)
        actions.addWidget(self.change_button, 0, Qt.AlignmentFlag.AlignBottom)
        actions.addStretch()
        self.block_button = button("Заблокировать", self.toggle_block)
        self.block_button.setObjectName("danger")
        actions.addWidget(self.block_button, 0, Qt.AlignmentFlag.AlignBottom)
        content.addLayout(actions)
        self.message = label("Выберите аккаунт в таблице.", "muted", True)
        content.addWidget(self.message)
        footer = QHBoxLayout()
        footer.addStretch()
        footer.addWidget(button("Закрыть", self.reject))
        layout.addLayout(footer)
        self.table.itemSelectionChanged.connect(self.select_account)
        self.role.currentIndexChanged.connect(self.update_role_button)
        self.refresh()

    def refresh(self):
        self.users = self.planner.list_users()
        self.table.setRowCount(len(self.users))
        for row, user in enumerate(self.users):
            for column, text in enumerate((user["username"], ROLE_NAMES[user["role"]], "Заблокирован" if user["blocked"] else "Активен")):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                item.setData(Qt.ItemDataRole.UserRole, user["id"])
                self.table.setItem(row, column, item)
        self.select_account()

    def selected(self):
        rows = self.table.selectionModel().selectedRows()
        return self.users[rows[0].row()] if rows else None

    def select_account(self):
        user = self.selected()
        editable = user is not None and user["id"] != self.planner.user_id
        for item in (self.role, self.block_button):
            item.setEnabled(editable)
        message = "Выберите аккаунт в таблице."
        if user is not None:
            self.role.setCurrentIndex(self.role.findData(user["role"]))
            self.block_button.setText("Разблокировать" if user["blocked"] else "Заблокировать")
            message = f"Выбран аккаунт «{user['username']}»." if editable else "Ваш аккаунт. Управлять можно правами других пользователей."
        feedback(self.message, message, "small")
        self.update_role_button()

    def update_role_button(self):
        user = self.selected()
        self.change_button.setEnabled(self.role.isEnabled() and user is not None
                                      and self.role.currentData() != user["role"])

    def change_role(self):
        user = self.selected()
        if user is not None and self.change_button.isEnabled():
            self.save_change(self.planner.change_role, user["id"], self.role.currentData(), "Роль сохранена.")

    def toggle_block(self):
        user = self.selected()
        if user is None or not self.block_button.isEnabled():
            return
        action = "Разблокировать" if user["blocked"] else "Заблокировать"
        effect = "Пользователь снова сможет войти." if user["blocked"] else "Пользователь потеряет доступ к входу."
        if confirm_action(self, "Доступ к аккаунту", f"{action} аккаунт «{user['username']}»?\n{effect}"):
            self.save_change(self.planner.set_blocked, user["id"], not user["blocked"], "Доступ к аккаунту обновлён.")

    def save_change(self, change, user_id, value, message):
        try:
            change(user_id, value)
            self.refresh()
            feedback(self.message, message, "success")
        except (ValidationError, AccessError, StorageError) as error:
            feedback(self.message, str(error), "error")
