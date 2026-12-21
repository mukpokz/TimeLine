import json

from google import genai
from google.genai import types
import httpx
import pytest

import ai_service
from ai_service import AIError, generate_plan


def use_transport(monkeypatch, handler):
    client = genai.Client(api_key="test-key-not-real", http_options=types.HttpOptions(
        client_args={"transport": httpx.MockTransport(handler)},
        timeout=20000, retry_options=types.HttpRetryOptions(attempts=1),
    ))
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setattr(ai_service, "make_client", lambda key: client)


def test_missing_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(AIError, match="API-ключ"):
        generate_plan("Доклад", "5 слайдов")


def test_sdk_success_and_only_selected_task_sent(monkeypatch):
    def handler(request):
        payload = json.loads(request.content)
        content = json.dumps(payload, ensure_ascii=False)
        assert "Доклад" in content and "5 слайдов" in content
        assert "password" not in content and "username" not in content
        return httpx.Response(200, json={"candidates": [{"content": {
            "role": "model", "parts": [{"text": "1. Найти материал\n2. Сделать 5 слайдов"}]
        }, "finishReason": "STOP"}]})
    use_transport(monkeypatch, handler)
    assert generate_plan("Доклад", "5 слайдов") == "1. Найти материал\n2. Сделать 5 слайдов"


@pytest.mark.parametrize("code,word", [(403, "доступ"), (429, "лимит"), (500, "сервис"), (404, "модел")])
def test_sdk_errors_are_readable_and_do_not_leak_secrets(monkeypatch, code, word):
    def handler(request):
        return httpx.Response(code, json={"error": {"code": code, "message": "secret-key-and-provider-details", "status": "ERROR"}})
    use_transport(monkeypatch, handler)
    with pytest.raises(AIError) as error:
        generate_plan("Доклад", "")
    assert word in str(error.value).lower()
    assert "secret-key" not in str(error.value)


@pytest.mark.parametrize("exception", [httpx.ConnectError("no network"), httpx.ReadTimeout("timeout")])
def test_network_failure(monkeypatch, exception):
    def handler(request):
        raise exception
    use_transport(monkeypatch, handler)
    with pytest.raises(AIError, match="интернет|время"):
        generate_plan("Доклад", "")


def test_empty_response(monkeypatch):
    use_transport(monkeypatch, lambda request: httpx.Response(200, json={"candidates": []}))
    with pytest.raises(AIError, match="текст"):
        generate_plan("Доклад", "")
