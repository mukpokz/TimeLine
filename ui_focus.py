"""Занятие с таймером, сроками и объяснимой очередью задач."""
from PySide6.QtCore import Qt, QTimer, QRectF, QSize, QSaveFile, QIODevice, QFile
from PySide6.QtGui import QPainter, QColor, QPen
from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QVBoxLayout, QListWidget, QListWidgetItem,
    QStyledItemDelegate, QStyle, QMessageBox, QFileDialog, QApplication,
)

from focus import build_focus, FocusTimer, calendar_bytes
from planner import AccessError, StorageError, ValidationError
from ui_common import button, label, panel, icon, ElidedLabel

CENTER = Qt.AlignmentFlag.AlignCenter
WEEK = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")
MONTH = ("января", "февраля", "марта", "апреля", "мая", "июня",
         "июля", "августа", "сентября", "октября", "ноября", "декабря")


def clock_text(seconds):
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def draw_text(p, box, text, size, color, bold=False, align=CENTER):
    font = p.font()
    font.setPixelSize(size)
    font.setBold(bold)
    p.setFont(font)
    p.setPen(QColor(color))
    p.drawText(box, align, p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, int(box.width())))


class Dial(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(164)
        self.seconds = self.total = 1500
        self.state = "ГОТОВ К СТАРТУ"

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        d = min(260, self.width()-16, self.height()-16)
        ring = QRectF((self.width()-d)/2, (self.height()-d)/2, d, d)
        p.setPen(QPen(QColor("#45655E"), 7))
        p.drawEllipse(ring)
        p.setPen(QPen(QColor("#C7F1C6"), 7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(ring, 90*16, -round(5760*self.seconds/self.total))
        draw_text(p, ring.translated(0, -d*.045), clock_text(self.seconds), round(d*.236), "#FFFCF7", True)
        draw_text(p, ring.translated(0, d*.16), self.state, 11, "#C7E1D8", True)
        p.end()


class TaskRow(QStyledItemDelegate):
    """Рисуем только видимые строки, даже если в очереди сотни заданий."""
    def sizeHint(self, option, index):
        return QSize(100, 68)

    def paint(self, p, opt, index):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = opt.rect.adjusted(1, 2, -3, -2)
        selected = opt.state & QStyle.StateFlag.State_Selected
        hover = opt.state & QStyle.StateFlag.State_MouseOver
        p.setPen(QColor("#729D89" if selected else "#E7E2D9"))
        p.setBrush(QColor("#E3F0E7" if selected else "#F4EFE6" if hover else "#FFFCF7"))
        p.drawRoundedRect(r, 10, 10)
        area = r.adjusted(14, 0, -65, 0)
        align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        title, detail, points, late = index.data(Qt.ItemDataRole.UserRole)
        draw_text(p, area.translated(0, -10), title, 15, "#20342F", True, align)
        draw_text(p, area.translated(0, 11), detail, 13, "#A13E2E" if late else "#5D665F", False, align)
        score = r.adjusted(r.width()-55, 15, -12, -15)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#204E42" if selected else "#F0EBE2"))
        p.drawRoundedRect(score, 8, 8)
        draw_text(p, score, points, 15, "#FFFFFF" if selected else "#514D46", True)
        p.restore()


class FocusPage(QWidget):
    def __init__(self, planner, nav, add_task, handle_error):
        super().__init__()
        self.planner, self.nav, self.handle_error = planner, nav, handle_error
        self.session = self.selected = self.filter = None
        self.minutes = 25
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)
        head = QHBoxLayout()
        title = QVBoxLayout()
        title.setSpacing(3)
        title.addWidget(label("Фокус", "heading"))
        self.subtitle = ElidedLabel("", "small")
        title.addWidget(self.subtitle)
        head.addLayout(title, 1)
        self.export = button("В календарь  ·  .ics", self.save_calendar)
        self.export.setIcon(icon("save"))
        self.export.setToolTip("Сохранить сроки всех незавершённых задач")
        head.addWidget(self.export)
        layout.addLayout(head)
        card, week = panel(15, 9)
        layout.addWidget(card)
        controls = QHBoxLayout()
        controls.addWidget(label("Сроки на неделю", "section"), 1)
        self.filters = {}
        for key, text in (("late", "Просрочено"), (None, "Все сроки")):
            b = button(text, lambda checked=False, k=key: self.choose(k))
            b.setObjectName("statusFilter")
            b.setCheckable(True)
            b.setMinimumHeight(32)
            controls.addWidget(b)
            self.filters[key] = b
        week.addLayout(controls)
        strip = QHBoxLayout()
        strip.setSpacing(7)
        for k in range(7):
            b = button("", lambda checked=False, day=k: self.choose(day))
            b.setCheckable(True)
            b.setFixedHeight(65)
            strip.addWidget(b, 1)
            self.filters[k] = b
        week.addLayout(strip)
        body = QHBoxLayout()
        body.setSpacing(14)
        layout.addLayout(body, 1)
        left, queue = panel(16, 8)
        body.addWidget(left, 6)
        row = QHBoxLayout()
        self.heading = label("По приоритету", "section")
        row.addWidget(self.heading, 1)
        row.addWidget(label("Баллы из 100", "small"))
        queue.addLayout(row)
        self.list = QListWidget()
        self.list.setAccessibleName("Очередь задач по приоритету")
        self.list.setStyleSheet("QListWidget { background: transparent; border: none; outline: none; }")
        self.list.setUniformItemSizes(True)
        self.list.setItemDelegate(TaskRow(self.list))
        self.list.setMouseTracking(True)
        self.list.currentRowChanged.connect(self.select)
        queue.addWidget(self.list, 1)
        self.empty = label("", "muted", True)
        self.empty.setAlignment(CENTER)
        queue.addWidget(self.empty, 1)
        self.add = button("Новая задача", add_task)
        queue.addWidget(self.add)
        self.details = label("", "small", True)
        queue.addWidget(self.details)
        right, timer = panel(18, 9)
        body.addWidget(right, 5)
        right.setObjectName("focusPanel")
        right.setStyleSheet("""
            QFrame#focusPanel {background: #1C3B35; border-radius: 15px;}
            QLabel {color: #FFFDF8; background: transparent;}
            QPushButton {background: #2B4D45; color: #F4F9F6; border: 1px solid #496960;
                         padding: 5px 8px; font-size: 14px; border-radius: 9px;}
            QPushButton:hover {background: #395E55;}
            QPushButton:checked, QPushButton#start {background: #C7F1C6; color: #15372A; font-weight: 600;}
            QPushButton#start:hover {background: #DBF9D9;}
            QPushButton:disabled {background: #27483F; color: #98B4AC;}
            QPushButton:focus {border: 2px solid #B7DDA7;}
        """)
        self.current = ElidedLabel("", "section")
        self.current.setAlignment(CENTER)
        timer.addWidget(self.current)
        self.dial = Dial()
        timer.addWidget(self.dial, 1)
        presets = QHBoxLayout()
        self.presets = {}
        for m in (15, 25, 45):
            b = button(f"{m} мин", lambda checked=False, n=m: self.reset(n))
            b.setCheckable(True)
            b.setMinimumHeight(34)
            presets.addWidget(b)
            self.presets[m] = b
        timer.addLayout(presets)
        actions = QHBoxLayout()
        self.start = button("Начать занятие", self.toggle)
        self.start.setObjectName("start")
        actions.addWidget(self.start, 2)
        self.stop = button("Сбросить", lambda: self.reset())
        actions.addWidget(self.stop, 1)
        timer.addLayout(actions)
        self.complete = button("Завершить задачу", self.finish_task)
        self.complete.setIcon(icon("check-light"))
        timer.addWidget(self.complete)
        self.tick = QTimer(self)
        self.tick.setInterval(250)
        self.tick.timeout.connect(self.update_time)

    def reload(self):
        self.data = build_focus(self.planner.list_tasks())
        days = self.data["days"]
        today = days[0]["date"]
        total = len(self.data["ranked"])
        self.subtitle.set_full_text(
            f"{today.day} {MONTH[today.month-1]}   ·   На сегодня {days[0]['count']}   ·   На неделю {sum(d['count'] for d in days)}   ·   Всего активных {total}")
        self.export.setEnabled(total > 0)
        self.filters["late"].setText(f"Просрочено  ·  {len(self.data['overdue'])}")
        for i, day in enumerate(days):
            dt, n = day["date"], day["count"]
            b = self.filters[i]
            caption = "Сегодня" if i == 0 else WEEK[dt.weekday()]
            b.setText(f"{caption}  {dt.day:02}\n{n}")
            b.setAccessibleName(f"{dt.day} {MONTH[dt.month-1]}, заданий {n}")
            b.setToolTip("\n".join(t["title"] for t in day["tasks"][:6]) or "Сроков нет")
            bg = ("#F4F1EB", "#E5F0E9", "#C9E4D6", "#F9DEB7")[min(3, n)]
            b.setStyleSheet("""
                QPushButton {background: %s; color: #203C34; border: 1px solid transparent;
                    font-size: 14px; font-weight: 600; padding: 2px; border-radius: 9px;}
                QPushButton:hover, QPushButton:focus {border-color: #537966;}
                QPushButton:checked {background: #204E42; color: white;}
            """ % bg)
        if self.selected and not any(t["id"] == self.selected["id"] for t in self.data["ranked"]):
            self.selected = self.session = None
        self.choose(self.filter)

    def choose(self, key):
        for k, b in self.filters.items():
            b.setChecked(k == key)
        self.filter = key
        self.rows = (self.data["ranked"] if key is None else self.data["overdue"]
                     if key == "late" else self.data["days"][key]["tasks"])
        self.heading.setText(f"По приоритету  ·  {len(self.rows)}")
        self.list.blockSignals(True)
        self.list.clear()
        index = 0
        for i, t in enumerate(self.rows):
            offset = t["days_left"]
            date = ".".join(t["due_date"].split("-")[::-1])
            when = {0: "Сегодня", 1: "Завтра"}.get(offset, date)
            if offset < 0:
                when = "Просрочено " + date[:5]
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, (t["title"], f"{when}   ·   {t['subject']}", f"{t['score']:g}", offset < 0))
            item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{t['title']}, {when}, {t['subject']}")
            self.list.addItem(item)
            if self.selected and self.selected["id"] == t["id"]:
                index = i
        self.list.setVisible(bool(self.rows))
        self.empty.setVisible(not self.rows)
        self.empty.setText("Задач на этот срок нет.\nВыберите другой день или все сроки." if key is not None
                           else "Активных задач нет.\nДобавьте задание для нового занятия.")
        self.add.setVisible(not self.rows)
        self.list.setCurrentRow(index)
        self.list.blockSignals(False)
        self.select(self.list.currentRow())

    def select(self, index):
        task = self.rows[index] if index >= 0 else None
        if self.session and self.selected and (not task or self.selected["id"] != task["id"]):
            if not self.session.finished:
                answer = QMessageBox.question(self, "Сменить задачу", "Сбросить текущий таймер и сменить задачу?",
                                              defaultButton=QMessageBox.StandardButton.No)
                if answer != QMessageBox.StandardButton.Yes:
                    self.choose(None)
                    return
            self.session = None
        self.selected = task
        self.current.set_full_text(task["title"] if task else "Выберите задачу")
        self.details.setVisible(bool(task))
        if task:
            a, b, c = task["contributions"]
            self.details.setText(f"Срочность {a:g}   ·   Важность {b:g}   ·   Сложность {c:g}")
        self.update_time()

    def reset(self, minutes=None):
        self.session = None
        self.minutes = minutes or self.minutes
        self.update_time()

    def toggle(self):
        if not self.selected:
            return
        if not self.session or self.session.finished:
            self.session = FocusTimer(self.minutes * 60)
        elif self.session.paused:
            self.session.resume()
        else:
            self.session.pause()
        self.update_time()

    def update_time(self):
        timer = self.session
        total = self.minutes * 60
        left = timer.remaining() if timer else total
        if not timer:
            state, action = ("К СТАРТУ" if self.selected else "НЕТ ЗАДАЧ"), "Начать занятие"
        elif not left:
            state, action = "ВРЕМЯ ВЫШЛО", "Ещё занятие"
            if self.tick.isActive():
                self.tick.stop()
                QApplication.alert(self.window())
                try:
                    self.planner.record_action("Фокус", f"Занятие · {self.minutes} мин", self.selected["title"])
                except (StorageError, AccessError) as error:
                    self.subtitle.set_full_text("Занятие не записано в историю")
                    self.handle_error(error)
        elif timer.paused:
            state, action = "ПАУЗА", "Продолжить"
        else:
            state, action = "В ФОКУСЕ", "Пауза"
        if timer and left and not timer.paused:
            if not self.tick.isActive():
                self.tick.start()
        else:
            self.tick.stop()
        self.dial.seconds, self.dial.total, self.dial.state = left, total, state
        self.dial.setAccessibleName(f"{state} {clock_text(left)}")
        self.dial.update()
        self.nav.setText("Фокус" if not timer else "Фокус  ·  " + (clock_text(left) if left else "Готово"))
        self.start.setText(action)
        self.start.setEnabled(bool(self.selected))
        self.stop.setEnabled(bool(timer))
        self.complete.setEnabled(bool(self.selected))
        for m, b in self.presets.items():
            b.setEnabled(not timer or not left)
            b.setChecked(m == self.minutes)

    def finish_task(self):
        if not self.selected:
            return
        text = f"Отметить задачу «{self.selected['title']}» выполненной?"
        if QMessageBox.question(self, "Завершить задачу", text) != QMessageBox.StandardButton.Yes:
            return
        try:
            self.planner.set_status(self.selected["id"], "Выполнена")
            self.reset()
            self.reload()
            self.subtitle.set_full_text("Задача выполнена   ·   Осталось активных " + str(len(self.data["ranked"])))
        except (AccessError, StorageError, ValidationError) as error:
            self.handle_error(error)

    def save_calendar(self):
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить сроки всех активных задач", "TimeLine.ics", "Календарь (*.ics)")
        if not path:
            return
        try:
            user = self.planner.current_user()
            tasks = self.planner.list_tasks()
            data = calendar_bytes(tasks, user["mail_profile"])
            if not path.lower().endswith(".ics"):
                path += ".ics"
                if QFile.exists(path) and QMessageBox.question(
                        self, "Сохранить календарь", "Заменить существующий файл .ics?",
                        defaultButton=QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                    return
            out = QSaveFile(path)
            if not out.open(QIODevice.OpenModeFlag.WriteOnly) or out.write(data) != len(data) or not out.commit():
                raise OSError(out.errorString())
            count = sum(t["status"] != "Выполнена" for t in tasks)
            self.subtitle.set_full_text(f"Календарь сохранён   ·   Событий в файле {count}   ·   Откройте .ics в календаре")
        except (AccessError, StorageError, OSError) as error:
            self.handle_error(error)
