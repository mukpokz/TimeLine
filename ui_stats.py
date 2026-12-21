from collections import Counter
from datetime import date
from math import ceil

from PySide6.QtCharts import QBarSeries, QBarSet, QChart, QChartView, QPieSeries, QValueAxis
from PySide6.QtCore import QMargins, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QProgressBar, QSizePolicy, QVBoxLayout, QWidget

from ui_common import ElidedLabel, label, panel
from ui_forms import scroll_page


def chart_view(series, description):
    chart = QChart()
    chart.addSeries(series)
    chart.legend().hide()
    chart.setBackgroundVisible(False)
    chart.setMargins(QMargins(0, 0, 0, 0))
    view = QChartView(chart)
    view.setAccessibleName(description)
    view.setRenderHint(QPainter.RenderHint.Antialiasing)
    view.setMinimumHeight(180)
    view.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
    return view


def summary(tasks, done):
    total = len(tasks)
    today = date.today().isoformat()
    overdue = sum(task["status"] != "Выполнена" and task["due_date"] < today for task in tasks)
    card, body = panel(18, 8)
    row = QGridLayout()
    row.setHorizontalSpacing(32)
    row.setVerticalSpacing(8)
    row.addWidget(label(f"Выполнено {done} из {total}", "section"), 0, 0)
    percent = f"{done / total:.0%}"
    if 0 < done < total:
        percent = {"0%": "<1%", "100%": ">99%"}.get(percent, percent)
    row.addWidget(label(percent, "section"), 0, 1)
    progress = QProgressBar()
    progress.setAccessibleName("Доля выполненных задач")
    progress.setRange(0, total)
    progress.setValue(done)
    progress.setTextVisible(False)
    progress.setFixedHeight(8)
    progress.setStyleSheet("QProgressBar {background: #EAE5DC; border: none; border-radius: 4px;}"
                           "QProgressBar::chunk {background: #35684D; border-radius: 4px;}")
    row.addWidget(progress, 1, 0, 1, 2)
    row.setColumnStretch(0, 2)
    row.addWidget(label("Осталось", "muted"), 0, 2)
    remaining = label(str(total - done), "brandTitle")
    remaining.setAccessibleName(f"Осталось задач: {total - done}")
    row.addWidget(remaining, 1, 2)
    row.addWidget(label("Из них просрочено", "muted"), 0, 3)
    late = label(str(overdue), "brandTitle")
    late.setAccessibleName(f"Просрочено: {overdue}")
    if overdue:
        late.setStyleSheet("color: #9C3028;")
    row.addWidget(late, 1, 3)
    row.setColumnStretch(2, 1)
    row.setColumnStretch(3, 1)
    body.addLayout(row)
    return card


def status_chart(counts):
    card, body = panel(18, 12)
    body.addWidget(label("Задачи по статусам", "section"))
    values = {"Новые": counts["Новая"], "В работе": counts["В работе"], "Выполненные": counts["Выполнена"]}
    bars = QBarSet("Задачи")
    bars.append(list(values.values()))
    bars.setColor(QColor("#45423D"))
    series = QBarSeries()
    series.append(bars)
    description = " · ".join(f"{name}: {value}" for name, value in values.items())
    view = chart_view(series, description)
    peak = max(values.values())
    steps = min(4, peak)
    upper = ceil(peak / steps) * steps
    axis = QValueAxis()
    axis.setRange(0, upper)
    axis.setTickCount(steps + 1)
    axis.setLabelFormat("%d")
    axis.setLabelsColor(QColor("#514D46"))
    axis.setLineVisible(False)
    axis.setGridLinePen(QPen(QColor("#EAE5DC")))
    view.chart().addAxis(axis, Qt.AlignmentFlag.AlignLeft)
    series.attachAxis(axis)
    body.addWidget(view, 1)
    legend = QGridLayout()
    legend.setContentsMargins(18 + view.fontMetrics().horizontalAdvance(str(upper)), 0, 8, 0)
    legend.setHorizontalSpacing(0)
    for column, (name, value) in enumerate(values.items()):
        legend.setColumnStretch(column, 1)
        legend.addWidget(label(str(value), "section"), 0, column, Qt.AlignmentFlag.AlignCenter)
        legend.addWidget(label(name, "muted"), 1, column, Qt.AlignmentFlag.AlignCenter)
    body.addLayout(legend)
    return card


def subject_chart(tasks):
    card, body = panel(18, 12)
    body.addWidget(label("Задачи по предметам", "section"))
    subjects = Counter(task["subject"] for task in tasks)
    records = subjects.most_common()
    extra = ""
    if len(records) > 6:
        extra = "\n".join(f"{name}: {count}" for name, count in records[5:])
        records = records[:5] + [("Другие предметы", sum(count for name, count in records[5:]))]
    colors = ["#373735", "#69867B", "#C09153", "#8F716A", "#8693A7", "#D2C2A9"]
    pie = QPieSeries()
    pie.setHoleSize(0.55)
    pie.setPieSize(0.92)
    legend = QGridLayout()
    legend.setColumnStretch(0, 1)
    legend.setVerticalSpacing(7)
    for index, (name, value) in enumerate(records):
        segment = pie.append(f"{name}: {value}", value)
        segment.setColor(QColor(colors[index]))
        item = ElidedLabel(name)
        item.setStyleSheet(f"border-left: 6px solid {colors[index]}; padding-left: 8px;")
        if index == 5 and extra:
            item.setToolTip(extra)
            item.setAccessibleDescription(extra)
        legend.addWidget(item, index, 0)
        legend.addWidget(label(str(value), "taskTitle"), index, 1, Qt.AlignmentFlag.AlignRight)
    description = " · ".join(f"{name}: {count}" for name, count in subjects.items())
    body.addWidget(chart_view(pie, description), 1)
    body.addLayout(legend)
    return card


class StatisticsPage(QWidget):
    def __init__(self, planner):
        super().__init__()
        tasks = planner.list_tasks()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(label("Статистика", "heading"))
        if not tasks:
            empty, content = panel()
            content.addWidget(label("Добавьте задачу в разделе «Мои задачи», чтобы увидеть статистику.", "muted", True),
                              alignment=Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(empty, 1)
            return
        counts = Counter(task["status"] for task in tasks)
        layout.addWidget(summary(tasks, counts["Выполнена"]))
        charts = QWidget()
        row = QHBoxLayout(charts)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        row.addWidget(status_chart(counts), 1)
        row.addWidget(subject_chart(tasks), 1)
        layout.addWidget(scroll_page(charts), 1)
