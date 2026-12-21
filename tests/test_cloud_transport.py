import base64
from functools import partial
from io import BytesIO
import json
from unittest.mock import Mock
from zipfile import ZipFile

import httpx
import pytest

import ai_service
import cloud_service as cloud
from attachments import DOCX_MIME, MAX_FILE_BYTES


URL = "https://script.google.com/macros/s/timeline_test-1/exec"
REDIRECT = "https://script.googleusercontent.com/macros/echo?key=test"
TOKEN = "test-session-only"
PDF = b"%PDF-1.4\n%%EOF"


@pytest.fixture
def transport(monkeypatch):
    requests = []
    responses = []

    def handler(request):
        requests.append(request)
        value = responses.pop(0)
        if isinstance(value, Exception):
            raise value
        return value

    client = partial(httpx.Client, transport=httpx.MockTransport(handler))
    monkeypatch.setattr(httpx, "Client", client)
    monkeypatch.setattr(cloud, "SERVER_URL", URL)
    monkeypatch.setattr(cloud, "_account", "test-profile")
    monkeypatch.setattr(cloud, "_token", TOKEN)
    monkeypatch.setattr(cloud, "_email", "student@example.org")
    monkeypatch.setattr(cloud, "_pending", {})
    monkeypatch.setattr(cloud, "_resets", {})
    return requests, responses


@pytest.mark.parametrize("status", [302, 303])
def test_google_redirect_is_get_without_credentials(transport, status):
    requests, replies = transport
    replies.append(httpx.Response(status, headers={"Location": REDIRECT}))
    replies.append(httpx.Response(200, json={"ok": True, "value": "готово"}))
    assert cloud.plan_session({"tasks": []}) == "готово"
    first, second = requests
    assert first.method == "POST" and str(first.url) == URL
    assert json.loads(first.content) == {"action": "session", "token": TOKEN, "email": "student@example.org", "data": {"tasks": []}}
    assert second.method == "GET" and str(second.url) == REDIRECT and not second.content
    assert TOKEN not in str(second.headers)


@pytest.mark.parametrize("endpoint", ["http://script.google.com/macros/s/test/exec", URL + "?token=test",
                                       "https://other.example.org/macros/s/test/exec", ""])
def test_invalid_server_url_rejected_before_transfer(monkeypatch, transport, endpoint):
    monkeypatch.setattr(cloud, "SERVER_URL", endpoint)
    with pytest.raises(cloud.CloudError):
        cloud._exchange({"token": TOKEN})
    assert not transport[0]


@pytest.mark.parametrize("status,url", [(302, "https://script.googleusercontent.com.example.org/result"),
                                         (303, "http://script.googleusercontent.com/result"),
                                         (307, REDIRECT), (308, REDIRECT)])
def test_redirect_must_not_replay_post(transport, status, url):
    requests, replies = transport
    replies.append(httpx.Response(status, headers={"Location": url}))
    with pytest.raises(cloud.CloudError):
        cloud.plan_session({})
    assert len(requests) == 1


@pytest.mark.parametrize("reply", [httpx.ReadTimeout("private"), httpx.Response(503, text="private"),
                                  httpx.Response(200, text="<html>private</html>"),
                                  httpx.Response(200, json=["private"]),
                                  httpx.Response(200, json={"ok": True, "value": " "}),
                                  httpx.Response(200, json={"ok": 1, "value": "private"}),
                                  httpx.Response(200, json={"ok": False, "error": "private"})])
def test_unknown_service_failure_is_sanitized(transport, reply):
    transport[1].append(reply)
    with pytest.raises(cloud.CloudError) as error:
        cloud.plan_session({})
    assert "private" not in str(error.value) and TOKEN not in str(error.value)
    assert cloud.connected()


@pytest.mark.parametrize("code", ["auth", "forbidden", "limit", "recipient"])
def test_only_revoked_access_removes_saved_token(monkeypatch, transport, code):
    vault = Mock()
    monkeypatch.setattr(cloud.ai_settings, "connection_vault", lambda: vault)
    transport[1].append(httpx.Response(200, json={"ok": False, "error": code}))
    with pytest.raises(cloud.CloudError) as error:
        cloud.plan_session({})
    assert str(error.value) == cloud.ERRORS[code]
    if code in ("auth", "forbidden"):
        assert not cloud.connected()
        vault.delete_password.assert_called_once_with("TimeLine", "test-profile")
    else:
        assert cloud.connected()
        vault.delete_password.assert_not_called()


def test_gemini_request_uses_text_for_docx_and_base64_for_files(transport):
    requests, replies = transport
    doc = BytesIO()
    with ZipFile(doc, "w") as archive:
        archive.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                         '<w:p><w:t>Сделать вывод</w:t></w:p></w:document>')
        archive.writestr("private.xml", "private")
    image = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jDbgAAAAASUVORK5CYII=")
    files = [("текст.docx", DOCX_MIME, doc.getvalue()), ("фото.png", "image/png", image),
             ("задача.pdf", "application/pdf", PDF)]
    replies.append(httpx.Response(200, json={"ok": True, "value": "1. Проверить условия"}))
    assert ai_service.generate_plan("Задача", "Проверка", files) == "1. Проверить условия"
    body = json.loads(requests[0].content)
    assert body["action"] == "task" and body["token"] == TOKEN
    document, photo, pdf = body["data"]["attachments"]
    assert document == {"name": "текст.docx", "mime": "text/plain", "text": "Сделать вывод"}
    assert base64.b64decode(photo["base64"]) == image
    assert base64.b64decode(pdf["base64"]) == PDF


@pytest.mark.parametrize("analysis", [None, {"text": "private"}])
def test_pdf_report_sends_only_file_recipient_and_summary(transport, analysis):
    requests, replies = transport
    replies.append(httpx.Response(200, json={"ok": True, "value": "sent"}))
    payload = {"tasks": [{"title": "private", "status": "В работе"}, {"status": "Выполнена"}],
               "analysis": analysis, "name": "private"}
    assert cloud.send_report("student@example.org", PDF, payload) == "sent"
    assert json.loads(requests[0].content) == {
        "action": "report", "token": TOKEN, "email": "student@example.org",
        "data": {"recipient": "student@example.org", "total": 2, "done": 1, "hasPlan": bool(analysis),
                 "pdf": base64.b64encode(PDF).decode("ascii")},
    }


def test_no_post_without_valid_pdf_and_session(transport):
    payload = {"tasks": [], "analysis": None}
    for bad in (b"not a pdf", b"%PDF-" + b"x" * MAX_FILE_BYTES):
        with pytest.raises(cloud.CloudError):
            cloud.send_report("student@example.org", bad, payload)
    cloud.clear_session()
    with pytest.raises(cloud.CloudError):
        cloud.send_report("student@example.org", PDF, payload)
    with pytest.raises(cloud.CloudError):
        cloud.plan_task("Задача", "")
    assert not transport[0]


@pytest.mark.parametrize("code", ["ai_busy", "ai_network", "ai_timeout", "ai_limit", "ai_config"])
def test_specific_gemini_failure_preserves_login(transport, code):
    requests, replies = transport
    replies.append(httpx.Response(200, json={"ok": False, "error": code}))
    with pytest.raises(cloud.CloudError) as error:
        cloud.plan_session({})
    assert str(error.value) == cloud.ERRORS[code]
    assert "Gemini" in str(error.value)
    assert cloud.connected() and len(requests) == 1
