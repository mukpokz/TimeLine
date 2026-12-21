import json

import pytest
from PySide6.QtWidgets import QFileDialog, QMessageBox

from ui_common import STYLE, local_time
from ui_reports import ReportsPage


@pytest.fixture
def student(planner_factory, app):
    planner = planner_factory()
    planner.register("student", "Учёба123!", "Учёба123!", "Студент", "test@example.org")
    planner.login("student", "Учёба123!")
    planner.add_task("Подготовить доклад", "Физика", "", "2026-12-23")
    return planner


def test_report_file_format_and_extension(student, tmp_path, monkeypatch):
    page = ReportsPage(student)
    assert page.analysis.isHidden() and page.file_format.currentData() == "pdf"
    assert "Подготовить доклад" in page.preview.toPlainText()

    def save_dialog(parent, title, name, filters):
        assert name.endswith("." + extension)
        assert filters == f"{extension.upper()} (*.{extension})"
        return str(tmp_path / "Отчёт 21.12.2026"), filters

    monkeypatch.setattr(QFileDialog, "getSaveFileName", save_dialog)
    for extension in ("pdf", "txt", "csv", "json"):
        page.file_format.setCurrentIndex(page.file_format.findData(extension))
        page.export_button.click()
        data = (tmp_path / ("Отчёт 21.12.2026." + extension)).read_bytes()
        if extension == "pdf":
            assert data.startswith(b"%PDF-")
        elif extension == "json":
            assert json.loads(data)["tasks"][0]["title"] == "Подготовить доклад"
        else:
            assert "Подготовить доклад" in data.decode("utf-8-sig")
    assert len(student.list_history("Экспортирован отчёт", "Отчёты")) == 4


def test_csv_overwrite_can_be_cancelled(student, tmp_path, monkeypatch):
    page = ReportsPage(student)
    page.file_format.setCurrentIndex(page.file_format.findData("csv"))
    target = tmp_path / "Задачи.csv"
    target.write_text("Исходный файл", encoding="utf-8")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(target.with_suffix(".pdf")), "CSV (*.csv)"))
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
    page.export_button.click()
    assert target.read_text(encoding="utf-8") == "Исходный файл"
    assert not target.with_suffix(".pdf").exists()
    assert not student.list_history("Экспортирован отчёт", "Отчёты")


def test_pick_saved_plan_and_expand_mail(student, app, monkeypatch):
    task = student.list_tasks()[0]
    snapshot = {"tasks": [task], "available_minutes": 30}
    result = {"recommended_task_id": task["id"], "reason": "Близкий срок", "warnings": [],
              "total_minutes": 20, "steps": [{"task_id": task["id"], "minutes": 20, "action": "Собрать формулы"}]}
    number = student.save_analysis(snapshot, result, "test")
    page = ReportsPage(student)
    page.setStyleSheet(STYLE)
    page.resize(824, 680)
    page.show()
    assert page.analysis.isVisible() and not page.recipient.isVisible()
    assert "Собрать формулы" not in page.preview.toPlainText()
    page.analysis.setCurrentIndex(page.analysis.findData(number))
    assert local_time(student.list_analyses()[0]["created_at"]) in page.analysis.currentText()
    assert "Собрать формулы" in page.preview.toPlainText()
    assert "ИИ-план" in page.summary.text()
    sent = []
    monkeypatch.setattr("ui_reports.send_mail", lambda *args: sent.append(args))
    page.mail_button.click()
    app.processEvents()
    assert page.recipient.isVisible() and page.recipient.text() == "test@example.org"
    assert page.send_button.isVisible() and page.width() == 824
    page.recipient.setText("ошибка")
    page.send_button.click()
    assert "адрес" in page.message.text() and page.worker is None and not sent
    page.mail_button.click()
    assert not page.recipient.isVisible() and not page.send_button.isVisible()
    assert not page.message.isVisible()
    page.analysis.setCurrentIndex(0)
    assert "Собрать формулы" not in page.preview.toPlainText()
    page.close()
