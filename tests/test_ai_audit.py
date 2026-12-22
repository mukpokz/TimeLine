import json
from datetime import date

import httpx
import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

import ai_planning
import ai_service
from ai_planning import recommendation_payload, validate_recommendation
from ai_service import AIError, generate_plan
from ai_settings import get_api_key, set_api_key
from attachments import AttachmentError, read_attachment
from decisions import rank_tasks
from demo_cases import ai_test_cases
from test_ai import use_transport
from ui_analysis import AnalysisDialog, ApiSettingsDialog, ValidationDialog


def answer(snapshot):
    first = snapshot["tasks"][0]["id"]
    step = {"task_id": first, "minutes": 15, "action": "Составить структуру"}
    return {"recommended_task_id": first, "reason": "Высший балл", "steps": [step],
            "warnings": [], "total_minutes": 15}


@pytest.mark.parametrize("finish", ["MAX_TOKENS", "SAFETY"])
def test_incomplete_output_not_accepted_as_plan(monkeypatch, finish):
    def handler(request):
        candidate = {"finishReason": finish, "content": {"role": "model", "parts": [{"text": "1. Изучить"}]}}
        return httpx.Response(200, json={"candidates": [candidate]})
    use_transport(monkeypatch, handler)
    with pytest.raises(AIError, match="Gemini"):
        generate_plan("Доклад", "")


@pytest.mark.parametrize("code,error", [(503, "временно недоступен"), (200, "некорректный ответ")])
def test_session_schema_and_provider_failure(monkeypatch, code, error):
    def handler(request):
        config = json.loads(request.content)["generationConfig"]
        assert config["responseMimeType"] == "application/json"
        schema = config["responseJsonSchema"]
        assert "steps" in schema["required"]
        assert schema["properties"]["steps"]["items"]["properties"]["minutes"]["minimum"] == 1
        if code == 503:
            return httpx.Response(503, json={"error": {"code": 503, "message": "private", "status": "UNAVAILABLE"}})
        candidate = {"finishReason": "STOP", "content": {"role": "model", "parts": [{"text": "{bad"}]}}
        return httpx.Response(200, json={"candidates": [candidate]})

    use_transport(monkeypatch, handler)
    monkeypatch.setattr(ai_planning, "make_client", ai_service.make_client)
    snapshot = {"date": date.today().isoformat(), "available_minutes": 45,
                "weights": [50, 30, 20], "tasks": rank_tasks(ai_test_cases()[0]["tasks"])}
    with pytest.raises(AIError, match=error):
        ai_planning.generate_recommendation(snapshot)


@pytest.mark.parametrize("name,data", [
    ("a.png", b"\x89PNG\r\n\x1a\n"),
    ("b.jpeg", b"\xff\xd8\xff"),
    ("c.pdf", b"%PDF-1.4"),
    ("d.docx", b"PK"),
])
def test_incomplete_files_rejected(tmp_path, name, data):
    path = tmp_path / name
    path.write_bytes(data)
    with pytest.raises(AttachmentError):
        read_attachment(path)


def test_session_uses_only_first_ten_and_limits_response_ids():
    task = ai_test_cases()[0]["tasks"][0]
    tasks = [dict(task, id=i, ai_plan="old plan", owner_id=87) for i in range(1, 12)]
    snapshot = {"date": date.today().isoformat(), "available_minutes": 45,
                "weights": [50, 30, 20], "tasks": rank_tasks(tasks)}
    data = recommendation_payload(snapshot)
    assert len(data["tasks"]) == 10
    assert not any("owner_id" in row or "ai_plan" in row for row in data["tasks"])
    response = answer(snapshot)
    response["steps"].append({"task_id": 11, "minutes": 5, "action": "Проверить"})
    with pytest.raises(AIError, match="неизвестная"):
        validate_recommendation(response, snapshot)
    response = answer(snapshot)
    response["reason"] = "Ответ\x00"
    with pytest.raises(AIError, match="объяснил"):
        validate_recommendation(response, snapshot)
    with pytest.raises(AIError, match="задач"):
        validate_recommendation(response, dict(snapshot, tasks=[]))


def test_session_key_can_be_forgotten_without_vault(app):
    settings = ApiSettingsDialog(embedded=True)
    settings.remember.setChecked(False)
    settings.save()
    assert "Введите" in settings.message.text()
    settings.key.setText("bad key")
    settings.save()
    assert not get_api_key()
    settings.reveal.setChecked(True)
    settings.key.setText("synthetic-key")
    settings.save()
    assert not settings.reveal.isChecked()
    assert settings.forget_button.isEnabled()
    assert get_api_key() == "synthetic-key"
    settings.forget()
    assert not get_api_key()


def test_corrupt_archive_falls_back_to_valid_copy(tmp_path, app):
    page = ValidationDialog()
    page.results_path = tmp_path / "bad.json"
    records = json.loads(page.saved_path.read_text(encoding="utf-8"))
    records[0]["result"]["steps"][0]["minutes"] = 999
    page.results_path.write_text(json.dumps(records), encoding="utf-8")
    page.load_saved()
    assert "Повторные запросы не отправлялись" in page.message.text()
    assert "999 мин" not in page.results.toPlainText()
    assert "срочность 50%" in page.results.toPlainText()


def wait_for_request(dialog):
    for _ in range(300):
        if dialog.worker is None:
            return
        QTest.qWait(10)
    pytest.fail("Не завершился тестовый запрос")


def test_failed_retry_keeps_unsaved_response_and_original_id(app, planner_factory, monkeypatch):
    planner = planner_factory()
    planner.register("student", "Testing5!", "Testing5!")
    planner.login("student", "Testing5!")
    planner.add_task("Подготовить доклад", "БД", "", date.today().isoformat())
    set_api_key("mock")
    dialog = AnalysisDialog(planner, generator=answer)
    dialog.start_request()
    wait_for_request(dialog)
    draft = dialog.plan.toPlainText()
    assert "Составить структуру" in draft
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
    dialog.weight_boxes[0].setValue(20)
    assert not dialog.generate_button.isEnabled()
    dialog.weight_boxes[1].setValue(60)
    assert dialog.generate_button.isEnabled()
    assert not dialog.refresh()
    assert dialog.snapshot["weights"] == [50, 30, 20]
    assert dialog.plan.toPlainText() == draft

    def fail(snapshot):
        raise AIError("Нет сети")

    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    dialog.generator = fail
    dialog.minutes.setValue(30)
    dialog.start_request()
    wait_for_request(dialog)
    assert dialog.plan.toPlainText() == draft
    assert "Нет сети" in dialog.message.text()
    dialog.save_result()
    assert len(planner.list_analyses()) == 1
    dialog.refresh()
    assert dialog.snapshot["available_minutes"] == 30
    dialog.history.setCurrentIndex(1)
    dialog.load_history()
    assert dialog.snapshot["available_minutes"] == 60
    assert dialog.snapshot["weights"] == [50, 30, 20]
    assert dialog.plan.toPlainText() == draft


def test_validation_displays_newest_complete_run(tmp_path, app):
    page = ValidationDialog()
    records = json.loads(page.saved_path.read_text(encoding="utf-8"))
    page.results_path = tmp_path / "ai_validation.json"
    page.saved_path = tmp_path / "ai_validation_summary.json"

    def write_run(path, day, model):
        for row in records:
            row["timestamp_utc"] = f"2026-12-{day}T19:30:00+00:00"
            row["model"] = model
        path.write_text(json.dumps(records), encoding="utf-8")

    write_run(page.saved_path, 22, "bundled")
    write_run(page.results_path, 20, "older")
    page.load_saved()
    assert page.records[0]["model"] == "bundled"
    write_run(page.results_path, 23, "local")
    page.load_saved()
    assert page.records[0]["model"] == "local"
    records[2]["passed"] = False
    write_run(page.saved_path, 24, "incomplete")
    page.load_saved()
    assert page.records[0]["model"] == "local"
    page.close()
