import json
from unittest.mock import Mock

import pytest
from PySide6.QtWidgets import QLabel

import ai_planning
import ai_service
import cloud_service
import ui_analysis
from demo_cases import ai_test_cases
from ui_tasks import TaskDetailDialog, TaskWindow


def answer(payload):
    best = payload["tasks"][0]["id"]
    return json.dumps({"recommended_task_id": best, "reason": "Высший балл", "warnings": [],
                       "steps": [{"task_id": best, "action": "Подготовить материал", "minutes": 10},
                                 {"task_id": best, "action": "Проверить результат", "minutes": 5}]})


@pytest.fixture(autouse=True)
def cloud(monkeypatch):
    monkeypatch.setattr(cloud_service, "enabled", lambda: True)
    monkeypatch.setattr(cloud_service, "connected", lambda: True)
    monkeypatch.setattr(cloud_service, "plan_task", Mock(return_value=" 1. Собрать данные "))
    monkeypatch.setattr(cloud_service, "plan_session", Mock(side_effect=answer))
    for module in (ai_service, ai_planning, ui_analysis):
        for method in ("get_api_key", "get_model"):
            monkeypatch.setattr(module, method, lambda: pytest.fail("В облаке не нужны локальные ключи и модели"))


@pytest.fixture
def planner():
    tasks = ai_test_cases()[0]["tasks"]
    tasks[0].update(password="private", token="private", email="private@example.com")
    return Mock(**{"list_tasks.return_value": tasks, "list_analyses.return_value": [],
                   "get_task.return_value": tasks[0], "get_task_attachments.return_value": [],
                   "start_ai_request.return_value": 7, "finish_ai_request.return_value": True,
                   "current_user.return_value": {"full_name": "", "username": "student", "role": "user"}})


def send(dialog, app):
    dialog.start_request()
    assert dialog.worker.wait(3000)
    app.processEvents()
    assert dialog.worker is None


def test_task_checks_files_and_sends_originals():
    files = [("документ.txt", "text/plain", "Напишите вывод".encode())]
    with pytest.raises(ai_service.AIError):
        ai_service.generate_plan("Доклад", "", [("пустой.txt", "text/plain", b"")])
    cloud_service.plan_task.assert_not_called()
    assert ai_service.generate_plan("Доклад", "", files) == "1. Собрать данные"
    cloud_service.plan_task.assert_called_once_with("Доклад", "", files)


@pytest.mark.parametrize("text", [" ", None, "ошибка\x00", "x" * 12001])
def test_task_rejects_invalid_output(text):
    cloud_service.plan_task.return_value = text
    with pytest.raises(ai_service.AIError):
        ai_service.generate_plan("Доклад", "")


def test_task_rejects_rephrased_repetition_even_with_different_tips():
    cloud_service.plan_task.return_value = (
        "1. Составьте список из трёх ключевых понятий, которые нужно объяснить аудитории.\n"
        "   Подсказка: пример первичного ключа.\n"
        "2) Составьте список из трех основных понятий, которые нужно объяснить аудитории!\n"
        "   Подсказка: пример внешнего ключа."
    )
    with pytest.raises(ai_service.AIError, match="повторил"):
        ai_service.generate_plan("Доклад", "Первичные и внешние ключи")
    cloud_service.plan_task.assert_called_once()


def test_task_keeps_steps_with_distinct_conditions():
    text = "\n".join(f"{i}. Сравните результат запроса на таблице студентов при условии {condition}"
                     for i, condition in enumerate(["x > 2", "x < 2", "x < 3"], 1))
    cloud_service.plan_task.return_value = text
    assert ai_service.generate_plan("SQL", "") == text


def test_settings_hidden_and_unverified_email_blocks_requests(app, planner, monkeypatch):
    monkeypatch.setattr(cloud_service, "connected", lambda: False)
    window = TaskWindow(planner)
    assert window.settings_nav.isHidden()
    window.open_settings()
    assert window.pages.currentWidget() is window.tasks_page
    session = ui_analysis.AnalysisDialog(planner)
    validation = ui_analysis.ValidationDialog()
    task = TaskDetailDialog(planner, 1)
    for dialog in (session, validation):
        assert dialog.settings_button.isHidden()
        dialog.settings()
    session.start_request()
    task.start_request()
    validation.start()
    for dialog in (task, session, validation):
        assert dialog.worker is None and "Личный профиль" in dialog.message.text()
    with pytest.raises(ai_service.AIError, match="Личный профиль"):
        ai_service.generate_plan("Доклад", "")
    planner.start_ai_request.assert_not_called()
    cloud_service.plan_task.assert_not_called()
    cloud_service.plan_session.assert_not_called()


def test_session_and_task_use_only_selected_data(app, planner):
    session = ui_analysis.AnalysisDialog(planner)
    assert "Сервер TimeLine" in session.message.text()
    send(session, app)
    assert session.result["total_minutes"] == 15
    assert session.result_model == cloud_service.MODEL
    payload = cloud_service.plan_session.call_args.args[0]
    assert planner.start_ai_request.call_args.args == ("session", dict(payload, model=cloud_service.MODEL))
    assert "private" not in str(payload)
    session.save_result()
    assert planner.save_analysis.call_args.args[0] == payload
    task = TaskDetailDialog(planner, 1)
    assert any("Сервер TimeLine" in label.text() for label in task.findChildren(QLabel))
    send(task, app)
    assert task.plan.toPlainText() == "1. Собрать данные"
    assert planner.start_ai_request.call_args.args[1]["model"] == cloud_service.MODEL
    assert "private" not in str(planner.start_ai_request.call_args)
    assert "private" not in str(cloud_service.plan_task.call_args)


def test_cloud_errors_do_not_leak_internal_details_to_history(app, planner):
    cloud_service.plan_session.side_effect = ValueError("private")
    session = ui_analysis.AnalysisDialog(planner)
    send(session, app)
    assert planner.finish_ai_request.call_args.args[:2] == (7, "failed")
    assert "private" not in str(planner.finish_ai_request.call_args)
    cloud_service.plan_task.side_effect = cloud_service.CloudError("Лимит исчерпан")
    task = TaskDetailDialog(planner, 1)
    send(task, app)
    assert "Лимит исчерпан" in task.message.text()


def test_checks_use_cloud_model_and_reject_wrong_rank_and_timing(app, tmp_path):
    dialog = ui_analysis.ValidationDialog()
    dialog.results_path = tmp_path / "checks.json"
    dialog.start()
    assert dialog.worker.wait(3000)
    app.processEvents()
    records = dialog.read_records(dialog.results_path)
    assert len(records) == 3
    assert all(row["passed"] and row["model"] == cloud_service.MODEL for row in records)
    snapshot = records[0]["snapshot"]
    wrong = json.loads(answer(snapshot))
    wrong["steps"][0]["minutes"] = 481
    cloud_service.plan_session.side_effect = [json.dumps(wrong), json.dumps(dict(wrong, recommended_task_id=-1)), "{"]
    for message in ("время", "рейтинг", "некорректный"):
        with pytest.raises(ai_service.AIError, match=message):
            ai_planning.generate_recommendation(snapshot)
