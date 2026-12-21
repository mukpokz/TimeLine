from datetime import date, timedelta
import json
import os
import subprocess
import sys
from threading import Event

from PySide6.QtTest import QTest

from ai_settings import set_api_key
from demo_cases import ai_test_cases
from decisions import rank_tasks
from ui_analysis import AnalysisDialog, ValidationDialog
from ui_history import HistoryPage


def new_task(planner):
    return planner.add_task("Проверка запроса", "Python", "Задание 1",
                            (date.today() + timedelta(days=1)).isoformat())


def test_owner_history_captures_all_request_outcomes(planner_factory, app):
    user = planner_factory()
    user.register("own_requests", "Testpass1!", "Testpass1!")
    user.login("own_requests", "Testpass1!")
    task_id = new_task(user)
    request = {"task_id": task_id, "title": "Проверка запроса", "description": "Задание 1"}
    success = user.start_ai_request("task", request)
    assert user.finish_ai_request(success, "success", "Написать план")
    open_result = user.start_ai_request("task", request)
    assert user.finish_ai_request(open_result, "success", "Несохранённый план")
    failure = user.start_ai_request("task", request)
    assert user.finish_ai_request(failure, "failed", "Истекло время ожидания")
    cancelled = user.start_ai_request("task", request)
    assert user.finish_ai_request(cancelled, "cancelled")
    assert not user.finish_ai_request(cancelled, "success", "Запоздалый ответ")

    stranger = planner_factory()
    stranger.register("other_requests", "Otherpass1!", "Otherpass1!")
    stranger.login("other_requests", "Otherpass1!")
    assert stranger.list_history(kind="ИИ") == []
    assert not stranger.finish_ai_request(success, "failed", "Чужое изменение")

    user.save_plan(task_id, "Мой отредактированный план", success)
    rows = user.list_history("ПРОВЕРКА ЗАПРОСА", kind="ИИ")
    assert len(rows) == 5
    attempts = {item["action"]: json.loads(item["details"]) for item in rows if " · " in item["action"]}
    assert attempts["План задачи · ответ получен, план сохранён"]["result"] == "Написать план"
    assert attempts["План задачи · ответ получен, план не сохранён"]["result"] == "Несохранённый план"
    assert attempts["План задачи · ошибка"]["result"] == "Истекло время ожидания"
    assert attempts["План задачи · запрос отменён"]["result"] == ""

    page = HistoryPage(user)
    index = next(i for i, row in enumerate(page.rows) if "ответ получен, план сохранён" in row["action"])
    page.table.selectRow(index)
    assert "Задание 1" in page.details.toPlainText()
    assert "Написать план" in page.details.toPlainText()


def test_session_cancellation_ignores_response_from_worker(planner_factory, app):
    planner = planner_factory()
    planner.register("session_cancel", "Testpass1!", "Testpass1!")
    planner.login("session_cancel", "Testpass1!")
    new_task(planner)
    wait_for_cancel = Event()

    def generate(snapshot):
        wait_for_cancel.wait(2)
        first = snapshot["tasks"][0]["id"]
        return {"recommended_task_id": first, "reason": "По рейтингу", "total_minutes": 15,
                "steps": [{"task_id": first, "minutes": 15, "action": "Первый шаг"}], "warnings": []}

    set_api_key("test")
    try:
        dialog = AnalysisDialog(planner, generator=generate)
        dialog.start_request()
        dialog.cancel_request()
        wait_for_cancel.set()
        for _ in range(300):
            if dialog.worker is None:
                break
            QTest.qWait(10)
        assert dialog.worker is None
        assert dialog.result is None
        assert not dialog.plan.toPlainText()
        assert planner.list_history(kind="ИИ")[0]["action"] == "План сессии · запрос отменён"
    finally:
        wait_for_cancel.set()
        set_api_key("")


def test_complete_history_includes_earliest_saved_analysis(planner_factory):
    planner = planner_factory()
    planner.register("session_archive", "Testpass1!", "Testpass1!")
    planner.login("session_archive", "Testpass1!")
    ids = [planner.save_analysis({"tasks": []}, {}, "test") for _ in range(22)]
    assert [row["id"] for row in planner.list_analyses()] == ids[::-1]


def test_failed_validation_does_not_replace_successful_archive(tmp_path, app):
    dialog = ValidationDialog()
    dialog.results_path = tmp_path / "successful.json"
    dialog.saved_path = tmp_path / "old.json"
    rows = []
    for case in ai_test_cases():
        tasks = rank_tasks(case["tasks"])
        first = tasks[0]["id"]
        snapshot = {"date": date.today().isoformat(), "available_minutes": case["minutes"],
                    "weights": [50, 30, 20], "tasks": tasks}
        result = {"recommended_task_id": first, "reason": "Успешный план", "total_minutes": 15,
                  "steps": [{"task_id": first, "minutes": 15, "action": "Первый шаг"}], "warnings": []}
        rows.append({"case": case["name"], "model": "test", "snapshot": snapshot,
                     "passed": True, "result": result})
    dialog.receive(rows)
    original = dialog.results_path.read_bytes()
    errors = [dict(row, passed=False, error="Нет сети") for row in rows]
    dialog.receive(errors)
    assert original == dialog.results_path.read_bytes()
    assert dialog.attempt_path().exists()
    dialog.load_saved()
    assert "Успешный план" in dialog.results.toPlainText()
    dialog.load_attempt()
    assert "Нет сети" in dialog.results.toPlainText()


def test_invalid_smtp_port_allows_application_import():
    result = subprocess.run([sys.executable, "-c", """
from PySide6.QtWidgets import QApplication
import main
from ui_settings import MailSettingsPage

app = QApplication([])
page = MailSettingsPage()
assert 'SMTP_PORT' in page.message.text()
"""], env=dict(os.environ, SMTP_PORT="broken"), capture_output=True, timeout=20)
    assert result.returncode == 0, result.stderr.decode()
