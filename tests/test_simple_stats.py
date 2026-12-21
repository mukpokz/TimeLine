from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from PySide6.QtCharts import QChartView, QPieSeries
from PySide6.QtWidgets import QLabel, QProgressBar, QScrollArea

from ui_common import STYLE
from ui_stats import StatisticsPage


def task(subject, status="Новая", days=0):
    due = date.today() + timedelta(days=days)
    return {"subject": subject, "status": status, "due_date": due.isoformat()}


def stats(app, tasks):
    page = StatisticsPage(SimpleNamespace(list_tasks=lambda: tasks))
    page.setStyleSheet(STYLE)
    page.resize(824, 680)
    page.show()
    app.processEvents()
    return page


def test_progress_and_overdue_exclude_done_and_today(app):
    page = stats(app, [task("Python", "Выполнена", -2), task("Базы данных", "В работе", -1),
                       task("Python"), task("Сети", days=1)])
    labels = page.findChildren(QLabel)
    assert "Выполнено 1 из 4" in [item.text() for item in labels]
    assert "25%" in [item.text() for item in labels]
    totals = {item.accessibleName(): item.text() for item in labels if item.accessibleName()}
    assert totals["Осталось задач: 3"] == "3"
    assert totals["Просрочено: 1"] == "1"
    progress = page.findChild(QProgressBar)
    assert (progress.value(), progress.maximum()) == (1, 4)
    charts = page.findChildren(QChartView)
    assert len(charts) == 2
    assert any(view.accessibleName() == "Новые: 2 · В работе: 1 · Выполненные: 1" for view in charts)


def test_stats_no_tasks_shows_first_step(app):
    page = stats(app, [])
    assert not page.findChildren(QChartView)
    assert any("Мои задачи" in item.text() for item in page.findChildren(QLabel))


@pytest.mark.parametrize("count", [6, 8])
def test_subject_chart_preserves_totals_and_names_at_both_sizes(app, count):
    names = ["Предмет" * 10 + str(index) for index in range(count)]
    page = stats(app, [task(name, "Выполнена", -1) for name in names])
    pie = next(view for view in page.findChildren(QChartView) if isinstance(view.chart().series()[0], QPieSeries))
    slices = pie.chart().series()[0].slices()
    assert len(slices) == 6 and sum(part.value() for part in slices) == count
    assert all(name in pie.accessibleName() for name in names)
    if count == 6:
        assert names[-1] in slices[-1].label()
    else:
        other = next(item for item in page.findChildren(QLabel) if item.text() == "Другие предметы")
        assert all(name in other.toolTip() for name in names[5:])
    assert any(item.text() == "100%" for item in page.findChildren(QLabel))
    assert any(item.accessibleName() == "Просрочено: 0" for item in page.findChildren(QLabel))
    for width, height in [(824, 680), (1214, 900)]:
        page.resize(width, height)
        app.processEvents()
        area = page.findChild(QScrollArea)
        assert area.horizontalScrollBar().maximum() == area.verticalScrollBar().maximum() == 0
