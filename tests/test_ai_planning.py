import json
from datetime import date

import httpx
import pytest
from google import genai
from google.genai import types

import ai_planning
from ai_service import AIError
from ai_settings import set_api_key
from decisions import rank_tasks
from demo_cases import ai_test_cases


def snapshot():
    case = ai_test_cases(date(2026, 11, 10))[0]
    return {"date": "2026-11-10", "available_minutes": 45, "weights": [50, 30, 20],
            "tasks": rank_tasks(case["tasks"], today=date(2026, 11, 10))}


def answer():
    return {"recommended_task_id": 1, "reason": "Доклад сдаётся завтра и получил 86 баллов.",
            "steps": [{"task_id": 1, "minutes": 15, "action": "Составить план доклада."},
                      {"task_id": 1, "minutes": 20, "action": "Подобрать пример первичного ключа."}],
            "warnings": ["Оценка времени приблизительна."]}


def test_model_answer_has_valid_task_ids_and_fits_budget():
    result = ai_planning.validate_recommendation(answer(), snapshot())
    assert result["total_minutes"] == 35
    text = ai_planning.format_recommendation(result, snapshot())
    assert "Подготовить доклад" in text and "35 из 45" in text


@pytest.mark.parametrize("change", ["unknown", "wrong_winner", "over_budget", "negative", "empty_reason", "wrong_first"])
def test_invalid_ai_answer_rejected(change):
    result = answer()
    if change == "unknown":
        result["steps"][0]["task_id"] = 999
    if change == "wrong_winner":
        result["recommended_task_id"] = 2
    if change == "over_budget":
        result["steps"][0]["minutes"] = 80
    if change == "negative":
        result["steps"][0]["minutes"] = -5
    if change == "empty_reason":
        result["reason"] = ""
    if change == "wrong_first":
        result["steps"][0]["task_id"] = 2
    with pytest.raises(AIError):
        ai_planning.validate_recommendation(result, snapshot())


def test_real_sdk_payload_has_application_data_and_no_accounts(monkeypatch):
    def handler(request):
        payload = json.loads(request.content)
        contents = payload["contents"][0]["parts"][0]["text"]
        data = json.loads(contents)
        assert data["available_minutes"] == 45
        assert data["tasks"][0]["score"] == 86
        assert "password" not in contents and "username" not in contents
        return httpx.Response(200, json={"candidates": [{"content": {
            "role": "model", "parts": [{"text": json.dumps(answer(), ensure_ascii=False)}]
        }, "finishReason": "STOP"}]})
    client = genai.Client(api_key="test-only-not-a-real-key", http_options=types.HttpOptions(
        client_args={"transport": httpx.MockTransport(handler)}, retry_options=types.HttpRetryOptions(attempts=1)))
    monkeypatch.setenv("GEMINI_API_KEY", "test-only-not-a-real-key")
    monkeypatch.setattr(ai_planning, "make_client", lambda key: client)
    assert ai_planning.generate_recommendation(snapshot())["total_minutes"] == 35


def test_missing_key_is_explicit(monkeypatch):
    set_api_key("")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    with pytest.raises(AIError, match="ключ"):
        ai_planning.generate_recommendation(snapshot())


def test_reject_repeated_action_but_keep_older_plans_readable(monkeypatch):
    previous = answer()
    previous["steps"][1]["action"] = "2. СОСТАВИТЬ  план доклада!"
    assert ai_planning.validate_recommendation(previous, snapshot())["total_minutes"] == 35
    monkeypatch.setattr(ai_planning, "local_recommendation", lambda data: json.dumps(previous))
    with pytest.raises(AIError, match="повторил"):
        ai_planning.generate_recommendation(snapshot())


def test_session_accepts_fenced_json_and_checks_repetition_across_tasks(monkeypatch):
    result = answer()
    monkeypatch.setattr(ai_planning, "local_recommendation", lambda data: "```json\n" + json.dumps(result) + "\n```")
    assert ai_planning.generate_recommendation(snapshot())["total_minutes"] == 35
    result["steps"][0]["action"] = "Составьте список из трёх ключевых понятий, которые нужно объяснить аудитории."
    result["steps"][1].update(task_id=2, action="Составьте список из трех основных понятий, которые нужно объяснить аудитории!")
    assert ai_planning.validate_recommendation(result, snapshot())["total_minutes"] == 35
    with pytest.raises(AIError, match="повторил"):
        ai_planning.generate_recommendation(snapshot())


def test_tips_in_plan_archive_and_report():
    from ui_analysis import plan_html
    source = answer()
    source["steps"][0]["tip"] = "Проверьте запрос WHERE id < 10"
    result = ai_planning.validate_recommendation(source, snapshot())
    assert "WHERE id < 10" in ai_planning.format_recommendation(result, snapshot())
    assert "WHERE id &lt; 10" in plan_html(result, snapshot())
    source["steps"][0]["tip"] = ""
    with pytest.raises(AIError, match="подсказку"):
        ai_planning.validate_recommendation(source, snapshot())
