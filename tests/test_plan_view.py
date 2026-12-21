from unittest.mock import Mock

from PySide6.QtWidgets import QMessageBox

import cloud_service
from ai_service import AIError
from demo_cases import ai_test_cases
from ui_analysis import AnalysisDialog


def make_page(monkeypatch):
    monkeypatch.setattr(cloud_service, "enabled", lambda: True)
    monkeypatch.setattr(cloud_service, "connected", lambda: True)
    db = Mock()
    db.list_tasks.return_value = ai_test_cases()[0]["tasks"]
    db.list_analyses.return_value = []
    db.start_ai_request.side_effect = [1, 2]
    db.finish_ai_request.return_value = True
    page = AnalysisDialog(db)
    page.show()
    return page


def request(page, app):
    page.generate_button.click()
    assert page.worker.wait(3000)
    app.processEvents()
    assert page.worker is None


def test_timeline_and_previous_plan_after_failure(app, monkeypatch):
    page = make_page(monkeypatch)
    first, second = page.snapshot["tasks"][:2]
    plan = {"recommended_task_id": first["id"], "total_minutes": 35, "warnings": [],
            "reason": "Ближайший срок",
            "steps": [{"task_id": first["id"], "minutes": 10, "action": "Прочитайте задание"},
                      {"task_id": first["id"], "minutes": 15, "action": "Запишите тезисы"},
                      {"task_id": second["id"], "minutes": 10, "action": "Сравните < и >"}]}
    page.generator = Mock(side_effect=[plan, AIError("Нет связи")])
    request(page, app)
    text = page.plan.toPlainText()
    for part in ("0–10 мин", "10–25 мин", "25–35 мин", first["title"], second["title"], "Сравните < и >"):
        assert part in text
    page.back_button.click()
    page.set_time(90)
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    request(page, app)
    assert page.generate_button.text() == "Повторить запрос"
    assert "К плану" in page.message.text()
    page.view_button.click()
    assert page.plan.toPlainText() == text and page.save_button.isVisible()
    page.save_button.click()
    snapshot, result, model, request_id = page.planner.save_analysis.call_args.args
    assert request_id == 1 and snapshot["available_minutes"] == 60 and result == plan


def test_failure_without_plan_keeps_ranking(app, monkeypatch):
    page = make_page(monkeypatch)
    page.generator = Mock(side_effect=AIError("Нет связи"))
    request(page, app)
    assert page.table.isVisible() and page.generate_button.isEnabled()
    assert "первой задачи" in page.message.text()
    assert not page.view_button.isVisible() and not page.save_button.isVisible()
    page.set_time(30)
    assert page.generate_button.text() == "Составить план"
