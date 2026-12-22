import json
from html import escape
from datetime import date, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QTextOption
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QSpinBox, QLineEdit, QCheckBox,
    QTextBrowser, QTextEdit, QTableWidgetItem, QHeaderView, QComboBox, QWidget,
)

import cloud_service
from ai_planning import (
    generate_recommendation, format_recommendation, recommendation_payload,
    validate_recommendation, MAX_SESSION_TASKS,
)
from ai_service import AIError, VERIFY_EMAIL, active_model
from ai_settings import (
    CredentialError, forget_connection, get_api_key, get_model, save_connection,
    saved_connection, set_api_key, set_model,
)
from ai_validation import run_three_cases
from decisions import DEFAULT_WEIGHTS, rank_tasks, explain_best, validate_weights
from planner import AccessError, StorageError, ValidationError
from ui_workers import RequestWorker
from ui_common import confirm_action, label, button, table, field_block, panel, feedback, ElidedLabel, local_time


class ApiSettingsDialog(QDialog):
    def __init__(self, parent=None, embedded=False):
        super().__init__(parent)
        self.embedded = embedded
        if embedded:
            self.setWindowFlags(Qt.WindowType.Widget)
        self.setWindowTitle("TimeLine - Настройки ИИ")
        self.resize(600, 400)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        layout.addWidget(label("Gemini", "heading"))
        layout.addWidget(label("Составляет план для одной задачи или всей учебной сессии.", "muted", True))
        card, fields = panel(20, 12)
        card.setMaximumWidth(640)
        layout.addWidget(card)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        fields.addLayout(field_block("API-ключ", self.key))
        self.reveal = QCheckBox("Показать ключ")
        self.reveal.toggled.connect(self.show_key)
        options = QHBoxLayout()
        options.addWidget(self.reveal)
        options.addStretch()
        link = button("Получить ключ ↗", self.open_key_page)
        link.setObjectName("ghost")
        options.addWidget(link)
        fields.addLayout(options)
        self.remember = QCheckBox("Хранить ключ на этом устройстве")
        self.remember.setChecked(bool(saved_connection()) or not get_api_key())
        fields.addWidget(self.remember)
        self.message = label("", "small", True)
        fields.addWidget(self.message)
        actions = QHBoxLayout()
        self.forget_button = button("Удалить ключ", self.forget)
        self.forget_button.setObjectName("ghost")
        actions.addWidget(self.forget_button)
        actions.addStretch()
        if not embedded:
            actions.addWidget(button("Закрыть", self.reject))
        actions.addWidget(button("Применить", self.save, True))
        fields.addLayout(actions)
        self.update_connection_status()

    def reject(self):
        if not self.embedded:
            super().reject()

    def open_key_page(self):
        url = "https://aistudio.google.com/api-keys"
        if not QDesktopServices.openUrl(QUrl(url)):
            self.message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            feedback(self.message, "Откройте ссылку в браузере: " + url, "notice")

    def show_key(self, checked):
        mode = QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        self.key.setEchoMode(mode)

    def update_connection_status(self):
        stored = bool(saved_connection())
        configured = bool(get_api_key())
        self.key.setPlaceholderText("Вставьте новый ключ для замены" if configured else "Вставьте ключ из Google AI Studio")
        self.forget_button.setEnabled(configured)
        if stored:
            feedback(self.message, "Ключ сохранён на этом устройстве. Повторно вводить его не нужно.", "success")
        elif configured:
            feedback(self.message, "Gemini настроен для текущего сеанса.")
        else:
            feedback(self.message, "Ключ пока не задан.")

    def forget(self):
        try:
            if saved_connection():
                forget_connection()
            else:
                set_api_key("")
                set_model("")
        except CredentialError as error:
            feedback(self.message, str(error), "error")
            return
        self.key.clear()
        self.reveal.setChecked(False)
        self.remember.setChecked(not get_api_key())
        self.update_connection_status()
        if get_api_key():
            feedback(self.message, "Остался ключ из переменной окружения. Удалите его в настройках системы.", "notice")
            self.forget_button.setEnabled(False)

    def save(self):
        stored = saved_connection()
        key = self.key.text().strip() or stored.get("key") or get_api_key()
        model = get_model()
        if not key or not key.isascii() or not key.isprintable() or " " in key:
            feedback(self.message, "Введите API-ключ Gemini без пробелов.", "error")
            self.key.setFocus()
            return
        remember = self.remember.isChecked()
        try:
            if stored and not remember:
                forget_connection()
            set_api_key(key)
            set_model(model)
            self.reveal.setChecked(False)
            if remember:
                save_connection(key, stored.get("model") or model)
        except CredentialError as error:
            feedback(self.message, str(error), "error")
            return
        if self.embedded:
            self.key.clear()
            self.update_connection_status()
        else:
            self.accept()


def plan_html(result, snapshot):
    names = {task["id"]: task["title"] for task in snapshot["tasks"]}
    lines = []
    last_task = None
    elapsed = 0
    for step in result["steps"]:
        if step["task_id"] != last_task:
            last_task = step["task_id"]
            lines.append(f'<p style="margin-top:16px;margin-bottom:6px;font-size:16px"><b>{escape(names[last_task])}</b></p>')
        end = elapsed + step["minutes"]
        lines.append(f'<p style="margin:8px 0"><span style="color:#285B3C"><b>{elapsed}–{end}&nbsp;мин</b></span>'
                     f' &nbsp; {escape(step["action"])}</p>')
        if step.get("tip"):
            lines.append('<p style="margin:0 0 12px;color:#514D46"><b>Подсказка.</b> '
                         + escape(step["tip"]) + '</p>')
        elapsed = end
    lines.append('<p style="margin-top:20px"><b>Почему такой порядок</b><br>' + escape(result["reason"]) + '</p>')
    if result["warnings"]:
        lines.append('<p style="color:#795017"><b>Что учесть</b><br>' + '<br>'.join(escape(w) for w in result["warnings"]) + '</p>')
    lines.append('<p style="color:#514D46">Время отсчитывается от начала занятия и указано примерно.</p>')
    return "".join(lines)


class ValidationDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.worker = None
        self.records = []
        self.results_path = Path(__file__).resolve().parent / "docs" / "ai_validation.json"
        self.saved_path = Path(__file__).resolve().parent / "docs" / "ai_validation_summary.json"
        self.setWindowTitle("TimeLine - Три проверки ИИ")
        self.resize(900, 640)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(14)
        heading = QHBoxLayout()
        heading.addWidget(label("Проверка Gemini", "heading"), 1)
        self.close_button = button("Закрыть", self.reject)
        heading.addWidget(self.close_button)
        layout.addLayout(heading)
        card, body = panel(14, 10)
        layout.addWidget(card, 1)
        cases = QHBoxLayout()
        self.case_buttons = []
        for index, name in enumerate(("Ближайший срок", "Одинаковые сроки", "Короткая сессия")):
            jump = button(name, lambda checked, n=index: self.results.scrollToAnchor(f"case{n}"))
            jump.setEnabled(False)
            self.case_buttons.append(jump)
            cases.addWidget(jump)
        body.addLayout(cases)
        self.results = QTextBrowser()
        self.results.setStyleSheet("QTextBrowser {border: none; padding: 0;}")
        self.results.setAccessibleName("Данные и ответы трёх проверок Gemini")
        self.results.setReadOnly(True)
        self.results.setAcceptRichText(False)
        self.results.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.results.setPlaceholderText("Здесь появятся исходные данные, рейтинг и полученные ответы.")
        body.addWidget(self.results, 1)
        self.message = label("Откройте сохранённые результаты или запустите проверку.", "small", True)
        layout.addWidget(self.message)
        actions = QHBoxLayout()
        self.settings_button = button("Настройки ИИ", self.settings)
        actions.addWidget(self.settings_button)
        if cloud_service.enabled():
            self.settings_button.hide()
            body.addWidget(label("Для проверки сервер TimeLine передаст в Gemini три учебных примера.", "small", True))
        self.saved_button = button("Сохранённые результаты", self.load_saved)
        actions.addWidget(self.saved_button)
        self.attempt_button = button("Последняя ошибка", self.load_attempt)
        self.attempt_button.setVisible(self.attempt_path().is_file())
        actions.addWidget(self.attempt_button)
        actions.addStretch()
        self.run_button = button("Запустить 3 запроса", self.start, True)
        actions.addWidget(self.run_button)
        layout.addLayout(actions)

    def settings(self):
        if not cloud_service.enabled():
            ApiSettingsDialog(self).exec()

    def enable_actions(self, enabled):
        for control in (self.run_button, self.close_button, self.settings_button, self.saved_button, self.attempt_button):
            control.setEnabled(enabled)

    def start(self):
        if self.worker is not None:
            return
        if cloud_service.enabled():
            if not cloud_service.connected():
                feedback(self.message, VERIFY_EMAIL, "notice")
                return
        elif not get_api_key():
            self.settings()
            if not get_api_key():
                return
        self.enable_actions(False)
        self.message.setText("Выполняются три API-запроса. Дождитесь завершения.")
        self.worker = RequestWorker(self, run_three_cases,
                                    self.receive, self.message.setText, self.finish_request)
        self.worker.start()

    def receive(self, records, save=True):
        lines = []
        passed = 0
        for index, record in enumerate(records):
            state = "Успешно" if record["passed"] else "Ошибка"
            snapshot = record["snapshot"]
            weights = snapshot["weights"]
            if index:
                lines.append("<hr>")
            lines.append(f'<p style="font-size:17px"><a name="case{index}"></a><b>{escape(record["case"])}</b> · {state}</p>')
            when = local_time(record.get("timestamp_utc")) if record.get("timestamp_utc") else snapshot["date"]
            lines.append(f'<p style="color:#514D46">{escape(record["model"])} · {escape(when)} · Доступно {snapshot["available_minutes"]:d} мин</p>')
            if "source_run" in record:
                lines.append("<p>Ответ из запуска " + escape(str(record["source_run"])) + "</p>")
            lines.append(f'<p>Веса критериев: срочность {weights[0]}%, важность {weights[1]}%, сложность {weights[2]}%.</p>')
            lines.append('<table width="97%" cellspacing="4"><tr bgcolor="#EAE5DC"><th align="left">Задача</th>'
                         '<th>Срок</th><th>Срочность</th><th>Важность</th><th>Сложность</th><th>Баллы</th></tr>')
            for task in snapshot["tasks"]:
                day = date.fromisoformat(task["due_date"]).strftime("%d.%m.%Y")
                lines.append(f'<tr><td>{escape(task["title"])}</td><td align="center">{day}</td>')
                for key in ("urgency", "importance", "difficulty", "score"):
                    lines.append(f'<td align="center">{task[key]:g}</td>')
                lines.append("</tr>")
            lines.append("</table>")
            if record["passed"]:
                passed += 1
                lines.append(f'<p><b>План на {record["result"]["total_minutes"]} мин</b></p>')
                lines.append(plan_html(record["result"], snapshot))
            else:
                lines.append('<p style="color:#9C3028">' + escape(record["error"]) + '</p>')
        self.results.setHtml("".join(lines))
        for jump in self.case_buttons:
            jump.setEnabled(True)
        self.records = records
        if not save:
            self.message.setText(f"Архив · Успешно {passed} из 3. Повторные запросы не отправлялись.")
            return
        complete = len(records) == 3 and passed == 3
        destination = self.results_path if complete else self.attempt_path()
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=destination.parent, delete=False) as temporary:
                temporary_path = Path(temporary.name)
            try:
                temporary_path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
                temporary_path.replace(destination)
            finally:
                temporary_path.unlink(missing_ok=True)
            detail = "Успешный прогон сохранён." if complete else "Попытка сохранена отдельно."
            self.attempt_button.setVisible(self.attempt_path().is_file())
            self.message.setText(f"Успешно: {passed} из 3. {detail}")
        except OSError:
            self.message.setText("Успешно: " + str(passed) + " из 3. Не удалось записать файл результатов.")

    def attempt_path(self):
        return self.results_path.with_name("ai_validation_last_attempt.json")

    def read_records(self, path):
        try:
            records = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(records, list) or len(records) != 3:
                return []
            for record in records:
                if type(record["passed"]) is not bool:
                    return []
                snapshot = record["snapshot"]
                validate_weights(snapshot["weights"])
                if record["passed"]:
                    record["result"] = validate_recommendation(record["result"], snapshot)
            return records
        except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, AIError, RecursionError):
            return []

    def load_saved(self):
        archives = self.results_path.parent.glob("ai_validation_[0-9]*.json")
        complete = []
        for path in [self.results_path, self.saved_path, *archives]:
            records = self.read_records(path)
            if not records or not all(row["passed"] for row in records):
                continue
            try:
                last = records[-1]
                stamp = last.get("timestamp_utc") or last["snapshot"]["date"]
                complete.append((datetime.fromisoformat(stamp).timestamp(), records))
            except (KeyError, ValueError, TypeError, OverflowError, OSError):
                continue
        for _, records in sorted(complete, key=lambda item: item[0], reverse=True):
            try:
                self.receive(records, False)
                return
            except (ValueError, KeyError, TypeError):
                continue
        self.message.setText("Сохранённая сводка трёх успешных проверок не найдена или повреждена.")

    def load_attempt(self):
        records = self.read_records(self.attempt_path())
        try:
            if records:
                self.receive(records, False)
                return
        except (ValueError, KeyError, TypeError):
            pass
        self.message.setText("Сохранённых ошибок проверки пока нет.")

    def finish_request(self):
        self.worker = None
        self.enable_actions(True)

    def reject(self):
        if self.worker is None:
            super().reject()

    def closeEvent(self, event):
        event.setAccepted(self.worker is None)


class AnalysisDialog(QDialog):
    def __init__(self, planner, parent=None, generator=None):
        super().__init__(parent)
        self.planner = planner
        self.generator = generator or generate_recommendation
        self.worker = None
        self.snapshot = None
        self.result_snapshot = None
        self.result = None
        self.request_id = None
        self.pending_model = ""
        self.saved_notice = ""
        self.setWindowTitle("TimeLine - ИИ-план учебной сессии")
        self.setMinimumSize(980, 620)
        self.resize(1180, 760)
        self.archive = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        header = QHBoxLayout()
        header.addWidget(label("ИИ-план учёбы", "heading"))
        header.addStretch()
        self.history = QComboBox()
        self.history.setAccessibleName("Сохранённые планы учёбы")
        self.history.setMinimumWidth(255)
        self.history.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.history_button = button("Открыть", self.load_history)
        self.history_button.setAccessibleName("Открыть сохранённый план учёбы")
        self.history.currentIndexChanged.connect(self.update_history_button)
        header.addWidget(self.history)
        header.addWidget(self.history_button)
        self.settings_button = button("Настройки ИИ", self.settings)
        self.validation_button = button("Проверка ИИ", self.validation)
        self.validation_button.setObjectName("ghost")
        header.addWidget(self.settings_button)
        if cloud_service.enabled():
            self.settings_button.hide()
        header.addWidget(self.validation_button)
        layout.addLayout(header)

        self.time_card, time_layout = panel(14, 8)
        controls = QHBoxLayout()
        controls.setSpacing(6)
        controls.addWidget(label("Время на учёбу", "taskTitle"))
        controls.addSpacing(6)
        self.minutes = QSpinBox()
        self.minutes.setRange(15, 480)
        self.minutes.setSingleStep(15)
        self.minutes.setValue(60)
        self.minutes.setSuffix(" мин")
        self.minutes.setFixedWidth(124)
        self.minutes.setAccessibleName("Время на учёбу в минутах")
        self.minutes.setToolTip("От 15 до 480 минут")
        self.time_buttons = {}
        for duration in (30, 60, 90):
            preset = button(f"{duration} мин", lambda checked, value=duration: self.set_time(value))
            preset.setCheckable(True)
            preset.setObjectName("statusFilter")
            self.time_buttons[duration] = preset
            controls.addWidget(preset)
        self.custom_time = button("Своё время", self.edit_time)
        self.custom_time.setToolTip("Укажите от 15 до 480 минут")
        controls.addWidget(self.custom_time)
        controls.addWidget(self.minutes)
        self.minutes.valueChanged.connect(self.update_presets)
        self.set_time(60)
        self.minutes.setKeyboardTracking(False)
        controls.addStretch()
        self.generate_button = button("Составить план", self.start_request, True)
        self.generate_button.setToolTip("Gemini предложит конкретные шаги и оценит время каждого шага.")
        self.cancel_button = button("Отменить запрос", self.cancel_request)
        self.cancel_button.hide()
        controls.addWidget(self.generate_button)
        controls.addWidget(self.cancel_button)
        time_layout.addLayout(controls)
        layout.addWidget(self.time_card)
        self.message = label("", "small", True)
        layout.addWidget(self.message)

        self.ranking_card, ranking = panel(14, 10)
        title = QHBoxLayout()
        title.addWidget(label("Приоритет задач", "section"))
        title.addStretch()
        self.parameters_button = button("Настроить веса", self.toggle_parameters)
        self.parameters_button.setCheckable(True)
        self.parameters_button.setToolTip("Изменить вклад срочности, важности и сложности")
        title.addWidget(self.parameters_button)
        self.current_button = button("Текущие задачи", self.refresh)
        self.current_button.hide()
        title.addWidget(self.current_button)
        self.view_button = button("К плану", self.show_plan)
        title.addWidget(self.view_button)
        ranking.addLayout(title)
        self.parameters = QWidget()
        weights_row = QHBoxLayout(self.parameters)
        weights_row.setContentsMargins(0, 0, 0, 0)
        weights_row.setSpacing(10)
        self.weight_boxes = []
        for caption, initial in zip(("Срочность", "Важность", "Сложность"), DEFAULT_WEIGHTS):
            field = QSpinBox()
            field.setRange(0, 100)
            field.setSuffix(" %")
            field.setValue(initial)
            self.weight_boxes.append(field)
            weights_row.addLayout(field_block(caption, field))
        self.reset_button = button("Сбросить", self.reset_weights)
        self.reset_button.setObjectName("ghost")
        self.reset_button.setToolTip("Вернуть веса 50%, 30% и 20%")
        self.recalculate_button = button("Пересчитать", self.refresh)
        for item in (self.reset_button, self.recalculate_button):
            weights_row.addWidget(item, 0, Qt.AlignmentFlag.AlignBottom)
        ranking.addWidget(self.parameters)
        self.parameters.hide()
        self.explanation = ElidedLabel("", "recommendation", lines=2)
        ranking.addWidget(self.explanation)
        self.table = table(["Задача", "Срок", "Срочность", "Важность", "Сложность", "Баллы"])
        self.table.setAccessibleName("Рейтинг незавершённых задач")
        header = self.table.horizontalHeader()
        for column, width in ((1, 120), (2, 104), (3, 100), (4, 108), (5, 80)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(column, width)
            self.table.horizontalHeaderItem(column).setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.table.setWordWrap(True)
        self.table.setStyleSheet("QTableWidget::item { padding: 4px 10px; }")
        self.table.verticalHeader().setMinimumSectionSize(48)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.setMinimumHeight(134)
        self.table.setSelectionMode(self.table.SelectionMode.NoSelection)
        ranking.addWidget(self.table, 1)
        self.method_details = label("", "small", True)
        ranking.addWidget(self.method_details)
        layout.addWidget(self.ranking_card, 1)

        self.plan_card, plan_layout = panel(16, 10)
        actions = QHBoxLayout()
        self.plan_title = label("", "section", True)
        actions.addWidget(self.plan_title, 1)
        self.back_button = button("К приоритетам", self.show_ranking)
        actions.addWidget(self.back_button)
        self.save_button = button("Сохранить план", self.save_result, True)
        self.save_button.hide()
        actions.addWidget(self.save_button)
        plan_layout.addLayout(actions)
        self.plan = QTextEdit()
        self.plan.setAccessibleName("План Gemini по минутам от начала занятия")
        self.plan.setReadOnly(True)
        self.plan.setAcceptRichText(False)
        self.plan.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.plan.setStyleSheet("QTextEdit {border: none; padding: 0;} QTextEdit:focus {border: 1px solid #928779;}")
        plan_layout.addWidget(self.plan, 1)
        layout.addWidget(self.plan_card, 1)
        self.plan_card.hide()
        self.view_button.hide()
        self.close_button = button("К задачам", self.reject)
        layout.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignRight)
        for field in (*self.weight_boxes, self.minutes):
            field.valueChanged.connect(self.parameters_changed)
        self.refresh()
        self.refresh_history()

    def set_time(self, value):
        self.minutes.setValue(value)
        self.minutes.setVisible(value not in self.time_buttons)
        self.custom_time.setVisible(value in self.time_buttons)
        self.update_presets()

    def edit_time(self):
        self.custom_time.hide()
        self.minutes.show()
        self.minutes.setFocus()
        self.minutes.selectAll()

    def update_presets(self):
        for minutes, preset in self.time_buttons.items():
            preset.setChecked(minutes == self.minutes.value())

    def reset_weights(self):
        for field, default in zip(self.weight_boxes, DEFAULT_WEIGHTS):
            field.setValue(default)
        self.parameters_changed()

    def parameters_changed(self):
        self.generate_button.setText("Составить план")
        weights = [field.value() for field in self.weight_boxes]
        valid = sum(weights) == 100
        has_tasks = bool(self.snapshot and self.snapshot["tasks"])
        self.parameters_button.setEnabled(valid or not self.parameters_button.isChecked())
        self.generate_button.setEnabled(valid and has_tasks and self.worker is None)
        self.recalculate_button.setEnabled(valid and self.worker is None)
        if not valid:
            feedback(self.message, f"Сумма весов сейчас {sum(weights)}%. Нужно 100%.", "error")
        elif not has_tasks:
            feedback(self.message, "Добавьте задание в разделе «Мои задачи» или верните выполненное в работу.", "small")
        elif weights != list(self.snapshot["weights"]):
            feedback(self.message, "Веса изменены. Нажмите «Пересчитать», чтобы обновить таблицу.", "notice")
        elif self.archive:
            day = date.fromisoformat(self.snapshot["date"]).strftime("%d.%m.%Y")
            feedback(self.message, f"Рейтинг из сохранённого плана на {day}. Для нового расчёта откройте текущие задачи.", "notice")
        elif self.snapshot["available_minutes"] != self.minutes.value() and self.plan.toPlainText():
            feedback(self.message, "Время изменено. Прежний план доступен по кнопке «К плану».", "notice")
        else:
            count = len(self.snapshot["tasks"])
            route = "Сервер TimeLine передаст в Gemini" if cloud_service.enabled() else "В Gemini уйдут"
            feedback(self.message, "TimeLine считает баллы и расставляет приоритеты. Gemini предлагает шаги и распределяет время.\n"
                     f"{route} время, названия, описания, предметы, сроки и оценки задач ({min(count, MAX_SESSION_TASKS)} из {count}).", "small")

    def toggle_parameters(self):
        expanded = self.parameters_button.isChecked()
        if self.archive:
            self.parameters_button.setText("Скрыть оценки" if expanded else "Показать оценки")
        else:
            self.parameters_button.setText("Скрыть веса" if expanded else "Настроить веса")
        self.parameters.setVisible(expanded and not self.archive)
        for field in self.weight_boxes:
            field.setReadOnly(self.archive)
        for column in (2, 3, 4):
            self.table.setColumnHidden(column, not expanded)
        if self.snapshot and self.snapshot["tasks"]:
            best = self.snapshot["tasks"][0]
            u, i, d = self.snapshot["weights"]
            if expanded:
                formula = f"{best['urgency']} × {u} + {best['importance']} × {i} + {best['difficulty']} × {d}"
                self.method_details.setText(f"Первая задача: ({formula}) / 5 = {best['score']:g} из 100. Оценки от 1 до 5.")
            else:
                self.method_details.setText(f"Веса критериев: срочность {u}%, важность {i}%, сложность {d}%.")
        else:
            self.method_details.setText("«Настроить веса» позволяет менять приоритет срочных, важных и сложных задач.")

    def show_ranking(self):
        self.toggle_parameters()
        self.plan_card.hide()
        self.time_card.setVisible(not self.archive)
        self.current_button.setVisible(self.archive)
        self.view_button.setVisible(bool(self.plan.toPlainText()))
        self.ranking_card.show()
        self.parameters_changed()

    def show_plan(self):
        self.time_card.hide()
        self.ranking_card.hide()
        self.plan_card.show()
        self.save_button.setVisible(self.result is not None)
        feedback(self.message, "План ещё не сохранён." if self.result is not None else self.saved_notice, "small")

    def render_plan(self, result, snapshot):
        self.plan_title.setText(f"План от Gemini · {result['total_minutes']} из {snapshot['available_minutes']} мин")
        self.plan.setHtml(plan_html(result, snapshot))
        self.show_plan()

    def settings(self):
        if not cloud_service.enabled():
            ApiSettingsDialog(self).exec()

    def validation(self):
        ValidationDialog(self).exec()

    def refresh_history(self):
        self.history.clear()
        self.history.addItem("Сохранённые планы", None)
        try:
            for item in self.planner.list_analyses():
                self.history.addItem(f"План №{item['id']} · {local_time(item['created_at'])}", item["id"])
        except (AccessError, StorageError) as error:
            feedback(self.message, str(error), "error")
        self.history.setVisible(self.history.count() > 1)
        self.history_button.setVisible(self.history.count() > 1)
        self.update_history_button()

    def update_history_button(self):
        self.history_button.setEnabled(self.history.currentData() is not None and self.worker is None)

    def fill_ranking(self, snapshot):
        ranked = snapshot["tasks"]
        caption = explain_best(ranked, snapshot["weights"])
        self.table.setVisible(bool(ranked))
        self.explanation.setAlignment(Qt.AlignmentFlag.AlignVCenter if ranked else Qt.AlignmentFlag.AlignCenter)
        self.table.setRowCount(len(ranked))
        for row, task in enumerate(ranked):
            deadline = date.fromisoformat(task["due_date"]).strftime("%d.%m.%Y")
            values = (task["title"], deadline, task["urgency"], task["importance"], task["difficulty"], f"{task['score']:g}")
            tooltip = (f"{task['title']}\nСрочность {task['urgency']}/5 · "
                       f"Важность {task['importance']}/5 · Сложность {task['difficulty']}/5")
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if column:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if row == 0:
                    item.setBackground(QColor("#E7E0D5"))
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                item.setToolTip(tooltip)
                self.table.setItem(row, column, item)
        if ranked:
            best = ranked[0]
            note = f"Начните с задачи «{best['title']}» · {best['score']:g} из 100"
            if len(ranked) > 1 and best["score"] == ranked[1]["score"]:
                note += " · Срок ближе" if best["due_date"] < ranked[1]["due_date"] else " · При равных сроках выбираем добавленную раньше"
            self.explanation.set_full_text(note)
        else:
            self.explanation.set_full_text("Нет незавершённых задач.")
        self.explanation.setToolTip(caption)

    def confirm_discard(self):
        if self.result is None:
            return True
        return confirm_action(self, "Несохранённый план", "Продолжить без сохранения текущего плана?")

    def current_snapshot(self):
        weights = [field.value() for field in self.weight_boxes]
        today = date.today()
        try:
            ranked = rank_tasks(self.planner.list_tasks(), weights, today)
        except (ValueError, AccessError, StorageError) as error:
            feedback(self.message, str(error), "error")
            self.generate_button.setEnabled(False)
            return None
        return {"date": today.isoformat(), "available_minutes": self.minutes.value(),
                "weights": weights, "tasks": ranked}

    def refresh(self):
        if self.worker is not None:
            return False
        snapshot = self.current_snapshot()
        if snapshot is None or not self.confirm_discard():
            return False
        self.snapshot = snapshot
        self.archive = False
        self.fill_ranking(self.snapshot)
        self.result = None
        self.request_id = None
        self.result_snapshot = None
        self.save_button.hide()
        self.history.setCurrentIndex(0)
        self.plan.clear()
        self.show_ranking()
        return True

    def set_busy(self, busy):
        controls = (*self.weight_boxes, *self.time_buttons.values(), self.minutes, self.recalculate_button, self.close_button,
                    self.generate_button, self.settings_button, self.validation_button, self.history,
                    self.parameters_button, self.reset_button, self.custom_time, self.view_button, self.back_button)
        for control in controls:
            control.setEnabled(not busy)
        self.update_history_button()
        self.save_button.setVisible(not busy and self.result is not None)
        self.generate_button.setVisible(not busy)
        self.cancel_button.setVisible(busy)
        self.cancel_button.setEnabled(busy)

    def start_request(self):
        if self.worker is not None:
            return
        if cloud_service.enabled():
            if not cloud_service.connected():
                feedback(self.message, VERIFY_EMAIL, "notice")
                return
        elif not get_api_key():
            feedback(self.message, "Добавьте API-ключ в разделе «Настройки» → «Gemini».", "notice")
            return
        current = self.current_snapshot()
        if current is None:
            return
        if not current["tasks"]:
            feedback(self.message, "Нет незавершённых задач для нового плана.", "notice")
            return
        if not self.confirm_discard():
            return
        self.pending_ranking = current
        self.pending_snapshot = recommendation_payload(current)
        self.pending_model = active_model()
        request = dict(self.pending_snapshot, model=self.pending_model)
        try:
            self.request_id = self.planner.start_ai_request("session", request)
        except (AccessError, StorageError, ValidationError) as error:
            feedback(self.message, str(error), "error")
            return
        self.worker = RequestWorker(self, lambda: self.generator(self.pending_snapshot),
                                    self.receive, self.request_failed, self.finish_request)
        self.set_busy(True)
        feedback(self.message, "Gemini составляет план…")
        self.worker.start()

    def receive(self, result):
        if self.request_id is None:
            return
        text = format_recommendation(result, self.pending_snapshot)
        try:
            if not self.planner.finish_ai_request(self.request_id, "success", text):
                return
        except (AccessError, StorageError, ValidationError) as error:
            feedback(self.message, str(error), "error")
            return
        self.snapshot = self.pending_ranking
        self.fill_ranking(self.snapshot)
        self.history.setCurrentIndex(0)
        self.result = result
        self.result_id = self.request_id
        self.result_model = self.pending_model
        self.result_snapshot = self.pending_snapshot
        self.archive = False
        self.render_plan(result, self.result_snapshot)

    def request_failed(self, message):
        if self.request_id is None:
            return
        try:
            self.planner.finish_ai_request(self.request_id, "failed", message)
        except (AccessError, StorageError, ValidationError) as error:
            message = str(error)
        self.generate_button.setText("Повторить запрос")
        if self.plan.toPlainText() and self.plan_card.isHidden():
            message += " Предыдущий план доступен по кнопке «К плану»."
        elif not self.plan.toPlainText():
            message += " Можно начать с первой задачи в таблице."
        feedback(self.message, message, "error")

    def cancel_request(self):
        if self.worker is None or self.request_id is None:
            return
        try:
            if not self.planner.finish_ai_request(self.request_id, "cancelled"):
                return
        except (AccessError, StorageError, ValidationError) as error:
            feedback(self.message, str(error), "error")
            return
        self.request_id = None
        self.cancel_button.setEnabled(False)
        feedback(self.message, "Результат отменённого запроса будет отброшен.")

    def finish_request(self):
        self.worker = None
        self.request_id = None
        self.set_busy(False)

    def save_result(self):
        if self.result is None or self.worker is not None:
            return
        try:
            number = self.planner.save_analysis(self.result_snapshot, self.result, self.result_model, self.result_id)
        except (AccessError, StorageError, ValidationError) as error:
            feedback(self.message, str(error), "error")
            return
        self.save_button.hide()
        self.result = None
        self.request_id = None
        self.saved_notice = f"План №{number} сохранён. Его можно добавить в отчёт."
        feedback(self.message, self.saved_notice, "success")
        self.refresh_history()

    def load_history(self):
        analysis_id = self.history.currentData()
        if analysis_id is None or self.worker is not None:
            return
        try:
            record = self.planner.get_analysis(analysis_id)
            snapshot = record["snapshot"]
            validate_weights(snapshot["weights"])
            result = validate_recommendation(record["result"], snapshot)
            day = date.fromisoformat(snapshot["date"]).strftime("%d.%m.%Y")
            for task in snapshot["tasks"]:
                date.fromisoformat(task["due_date"])
                if not isinstance(task["title"], str):
                    raise ValueError
            if not self.confirm_discard():
                return
            self.fill_ranking(snapshot)
        except (AccessError, StorageError) as error:
            feedback(self.message, str(error), "error")
            return
        except (KeyError, ValueError, TypeError, AttributeError, IndexError, AIError):
            feedback(self.message, "Сохранённый план повреждён. Выберите другую запись.", "error")
            return
        self.snapshot = snapshot
        for field, value in zip(self.weight_boxes, snapshot["weights"]):
            field.setValue(value)
        self.set_time(snapshot["available_minutes"])
        self.parameters_button.setEnabled(True)
        self.result = None
        self.archive = True
        self.saved_notice = f"Сохранённый план №{analysis_id} · Данные на {day} · {record['model']}"
        self.render_plan(result, snapshot)

    def reject(self):
        if self.worker is None and self.confirm_discard():
            self.result = None
            super().reject()

    def closeEvent(self, event):
        self.reject()
        event.setAccepted(not self.isVisible())
