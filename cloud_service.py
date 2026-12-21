import base64
import hashlib
import os
import re
import secrets

import httpx
from keyring.errors import KeyringError

import ai_settings
from attachments import SIGNATURES, MAX_FILE_BYTES, attachment_text, check_attachments
from planner import ValidationError, password_errors
from validation import valid_email


MODEL = ai_settings.DEFAULT_MODEL
SERVER_URL = os.environ.get("TIMELINE_SERVER_URL", "https://script.google.com/macros/s/AKfycbwo6uVNDF3M9g8KAYmDArfyD3KzEtiq18stVd1Ho1_aQ5SmwTc8btPw5okTNdR5FeQK/exec").strip()
ERRORS = {
    "invalid": "Проверьте адрес, данные и формат вложений.",
    "forbidden": "Этот адрес не входит в список участников TimeLine.",
    "recipient": "Отправьте отчёт на свою почту или на адрес, разрешённый организатором.",
    "auth": "Подтвердите почту в разделе «Профиль» и повторите действие.",
    "expired": "Код недействителен или истёк. Запросите новый.",
    "wrong": "Неверный код. Проверьте последнее письмо от TimeLine.",
    "cooldown": "Подождите минуту перед повторной отправкой кода.",
    "limit": "Достигнут лимит запросов. Повторите попытку позже.",
    "mail": "Не удалось отправить письмо. Попробуйте позже.",
    "ai": "Gemini не вернул подходящий план. Уточните описание задачи и повторите запрос.",
    "ai_repeat": "Gemini повторил шаги. Запросите новый план или уточните описание задачи.",
    "ai_topic": "Подсказка не подходит к предмету. Уточните условие задачи и запросите план ещё раз.",
    "ai_busy": "Gemini временно недоступен. Повторите запрос через минуту.",
    "ai_timeout": "Gemini не успел составить план. Попробуйте ещё раз через минуту.",
    "ai_network": "Сервер TimeLine не смог связаться с Gemini. Попробуйте позже.",
    "ai_config": "Для TimeLine нет доступа к модели Gemini. Сообщите администратору проекта.",
    "ai_limit": "Достигнут лимит Gemini. Подождите перед следующим запросом.",
    "unavailable": "Сервис TimeLine временно недоступен. Повторите попытку позже.",
}
VAULT_ERRORS = (KeyringError, ImportError, OSError, RuntimeError, ValueError)
_token = ""
_account = ""
_email = ""
_pending = {}
_resets = {}


class CloudError(RuntimeError):
    pass


def enabled():
    return bool(SERVER_URL)


def connected():
    return enabled() and bool(_token)


def clear_session():
    global _token, _account, _email
    _token = _account = _email = ""
    _pending.clear()
    _resets.clear()


def _key(profile, email):
    identity = SERVER_URL + "|" + str(profile) + "|" + email.strip().casefold()
    return "Cloud-" + hashlib.sha256(identity.encode()).hexdigest()


def remember(profile, email, token):
    key = _key(profile, email)
    _pending.clear()
    try:
        ai_settings.connection_vault().set_password("TimeLine", key, token)
        return True
    except VAULT_ERRORS:
        _pending[key] = token
        return False


def bind(user, token=None):
    global _token, _account, _email
    email = user["email"] or ""
    _email = email.strip().lower()
    _account = _key(user["mail_profile"], email)
    _token = ""
    if token:
        saved = remember(user["mail_profile"], email, token)
        _token = token
        _pending.clear()
        return saved
    _token = _pending.get(_account, "")
    _pending.clear()
    if not _token and email:
        try:
            _token = ai_settings.connection_vault().get_password("TimeLine", _account) or ""
        except VAULT_ERRORS:
            pass
    return connected()


def _forget(token):
    if token and token == _token:
        try:
            ai_settings.connection_vault().delete_password("TimeLine", _account)
        except VAULT_ERRORS:
            pass
        clear_session()


def _exchange(body):
    if not re.fullmatch(r"https://script\.google\.com/macros/s/[\w-]+/exec", SERVER_URL, re.ASCII):
        raise CloudError("Адрес сервера TimeLine не настроен.")
    try:
        with httpx.Client(timeout=55, trust_env=False, follow_redirects=False) as client:
            response = client.post(SERVER_URL, json=body)
            if response.status_code in (302, 303):
                url = response.headers.get("location", "")
                if not url.startswith("https://script.googleusercontent.com/"):
                    raise CloudError(ERRORS["unavailable"])
                response = client.get(url)
            response.raise_for_status()
            result = response.json()
    except httpx.TimeoutException:
        raise CloudError("Истекло время ожидания ответа TimeLine. Проверьте соединение.") from None
    except httpx.HTTPStatusError as error:
        if error.response.status_code == 429:
            raise CloudError(ERRORS["limit"]) from None
        raise CloudError(ERRORS["unavailable"]) from None
    except (ValueError, httpx.HTTPError, httpx.InvalidURL):
        raise CloudError("Нет ответа от TimeLine. Проверьте интернет и повторите попытку позже.") from None
    if not isinstance(result, dict):
        raise CloudError(ERRORS["unavailable"])
    if result.get("ok") is not True:
        error = str(result.get("error", ""))
        if error in ("auth", "forbidden"):
            _forget(body.get("token"))
        raise CloudError(ERRORS.get(error, ERRORS["unavailable"]))
    value = result.get("value")
    if not isinstance(value, str) or not value.strip():
        raise CloudError(ERRORS["unavailable"])
    return value


def _address(email):
    email = email.strip()
    if not email.isascii() or not valid_email(email):
        raise CloudError("Укажите корректный адрес почты латиницей.")
    return email.lower()


def request_code(email, purpose):
    return _exchange(dict(action="request_code", email=_address(email), purpose=purpose))


def verify_code(email, purpose, challenge, code):
    return _exchange(dict(action="verify_code", email=_address(email), purpose=purpose,
                          challenge=challenge, code=code))


def forget_reset(planner):
    _resets.pop(planner, None)


def begin_reset(planner, email):
    email = _address(email)
    record = planner.create_reset(email)
    if record is None:
        return secrets.token_hex(16)
    try:
        challenge = request_code(email, "reset")
    except CloudError:
        planner.cancel_reset(record["id"])
        raise
    _resets[planner] = (email, challenge, record)
    return challenge


def finish_reset(planner, email, challenge, code, password, confirmation):
    email = _address(email)
    pending = _resets.get(planner)
    if not pending or pending[:2] != (email, challenge):
        raise CloudError(ERRORS["expired"])
    if password != confirmation:
        raise ValidationError("Пароли не совпадают.")
    errors = password_errors(password)
    if errors:
        raise ValidationError("Пароль: " + ", ".join(errors) + ".")
    token = verify_code(email, "reset", challenge, code)
    record = _resets.pop(planner)[2]
    planner.reset_password(email, record["code"], password, confirmation)
    remember(record["mail_profile"], email, token)


def _authorized(action, data):
    if not connected():
        raise CloudError(ERRORS["auth"])
    return _exchange(dict(action=action, token=_token, email=_email, data=data))


def _encoded(data):
    return base64.b64encode(data).decode("ascii")


def plan_task(title, description, attachments=()):
    check_attachments(attachments)
    files = []
    for name, mime, data in attachments:
        if mime in SIGNATURES:
            files.append(dict(name=name, mime=mime, base64=_encoded(data)))
        else:
            files.append(dict(name=name, mime="text/plain", text=attachment_text(mime, data)))
    return _authorized("task", dict(title=title, description=description, attachments=files))


def plan_session(payload):
    return _authorized("session", payload)


def send_report(recipient, pdf, payload):
    if not pdf.startswith(b"%PDF-") or len(pdf) > MAX_FILE_BYTES:
        raise CloudError("Прикрепить можно PDF размером до 4 МБ.")
    tasks = payload["tasks"]
    data = dict(recipient=_address(recipient), pdf=_encoded(pdf), total=len(tasks),
                done=sum(task["status"] == "Выполнена" for task in tasks), hasPlan=bool(payload["analysis"]))
    return _authorized("report", data)
