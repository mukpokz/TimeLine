import json
import re

import cloud_service
from ai_service import AIError, STEP_GUIDE, check_actions, make_client, request_cloud, request_text
from ai_settings import get_api_key, get_model


MAX_SESSION_TASKS = 10


def plan_schema(min_steps, max_minutes):
    step = {
        "task_id": {"type": "integer"},
        "minutes": {"type": "integer", "minimum": 1, "maximum": max_minutes},
        "action": {"type": "string"},
        "tip": {"type": "string"},
    }
    fields = {
        "recommended_task_id": {"type": "integer"},
        "reason": {"type": "string"},
        "steps": {"type": "array", "minItems": min_steps, "maxItems": 6,
                  "items": {"type": "object", "required": list(step), "properties": step}},
        "warnings": {"type": "array", "maxItems": 5, "items": {"type": "string"}},
    }
    return {"type": "object", "required": list(fields), "properties": fields}


def session_tasks(snapshot):
    if not snapshot.get("tasks"):
        raise AIError("Добавьте хотя бы одну незавершённую задачу.")
    minutes = snapshot.get("available_minutes")
    if type(minutes) is not int or not 15 <= minutes <= 480:
        raise AIError("Укажите доступное время от 15 до 480 минут.")
    return snapshot["tasks"][:MAX_SESSION_TASKS]


def readable(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or "\x00" in value:
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def validate_recommendation(result, snapshot):
    if not isinstance(result, dict):
        raise AIError("ИИ вернул непонятный формат плана. Повторите запрос.")
    ids = [task["id"] for task in session_tasks(snapshot)]
    recommended = result.get("recommended_task_id")
    if type(recommended) is not int or recommended != ids[0]:
        raise AIError("Рекомендация ИИ расходится с рассчитанным рейтингом. Повторите запрос.")
    reason = result.get("reason")
    if not readable(reason, 1500):
        raise AIError("ИИ не объяснил рекомендацию. Повторите запрос.")
    steps = result.get("steps")
    if not isinstance(steps, list) or not 1 <= len(steps) <= 8:
        raise AIError("ИИ не составил понятный список шагов. Повторите запрос.")
    total = 0
    clean_steps = []
    for step in steps:
        if not isinstance(step, dict) or type(step.get("task_id")) is not int or step["task_id"] not in ids:
            raise AIError("В плане ИИ появилась неизвестная задача. Повторите запрос.")
        minutes = step.get("minutes")
        if type(minutes) is not int or minutes < 1:
            raise AIError("ИИ неверно указал время шага. Повторите запрос.")
        action = step.get("action")
        if not readable(action, 600):
            raise AIError("ИИ не описал действие для одного из шагов. Повторите запрос.")
        total += minutes
        item = {"task_id": step["task_id"], "minutes": minutes, "action": action.strip()}
        if "tip" in step:
            if not readable(step["tip"], 400):
                raise AIError("Не удалось прочитать подсказку к шагу. Повторите запрос.")
            item["tip"] = step["tip"].strip()
        clean_steps.append(item)
    if total > snapshot["available_minutes"]:
        raise AIError("План ИИ превышает доступное время. Увеличьте время или повторите запрос.")
    if clean_steps[0]["task_id"] != recommended:
        raise AIError("Первый шаг ИИ не соответствует лучшей задаче. Повторите запрос.")
    warnings = result.get("warnings", [])
    if not isinstance(warnings, list) or len(warnings) > 5:
        raise AIError("ИИ вернул непонятный формат ограничений.")
    for warning in warnings:
        if not readable(warning, 600):
            raise AIError("ИИ вернул непонятный текст ограничения.")
    return {"recommended_task_id": recommended, "reason": reason.strip(),
            "steps": clean_steps, "warnings": warnings, "total_minutes": total}


def recommendation_payload(snapshot):
    fields = ("id", "title", "subject", "description", "due_date",
              "urgency", "importance", "difficulty", "score", "contributions")
    tasks = []
    for task in session_tasks(snapshot):
        tasks.append({field: task[field] for field in fields})
    return {"date": snapshot["date"], "available_minutes": snapshot["available_minutes"],
            "weights": snapshot["weights"], "tasks": tasks}


def local_recommendation(payload):
    from google.genai import types

    api_key = get_api_key()
    if not api_key:
        raise AIError("Откройте «Настройки» → «Gemini» и введите API-ключ или задайте GEMINI_API_KEY.")
    minutes = payload["available_minutes"]
    min_steps = 4 if minutes >= 60 else 2
    max_minutes = (minutes + 2) // 3 if minutes >= 60 else minutes
    instructions = STEP_GUIDE + (
        "Распредели available_minutes между задачами. Не обязательно охватывать все. "
        "Не меняй рассчитанный рейтинг. recommended_task_id и task_id первого шага равны id первой задачи. "
        "В reason кратко объясни выбор через балл и срок относительно другой задачи, если она есть. Учитывай date. "
        "Сверь action и tip с предметом и описанием своего task_id. Не переноси термины из других задач. "
        "Выдели время на практику. Упоминай файлы и программирование только по условию задачи. "
        "В warnings укажи конкретный риск и способ его снизить либо верни пустой список. "
        f"Дай от {min_steps} до 6 шагов. Каждый до {max_minutes} минут, вместе не более {minutes}."
    )
    config = types.GenerateContentConfig(
        system_instruction=instructions, response_mime_type="application/json",
        response_json_schema=plan_schema(min_steps, max_minutes), max_output_tokens=4096,
    )
    contents = json.dumps(payload, ensure_ascii=False)
    return request_text(make_client, api_key, get_model(), contents, config)


def generate_recommendation(snapshot):
    payload = recommendation_payload(snapshot)
    if cloud_service.enabled():
        text = request_cloud(cloud_service.plan_session, payload)
    else:
        text = local_recommendation(payload)
    try:
        result = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I))
    except (ValueError, TypeError, RecursionError):
        raise AIError("Gemini вернул неполный или некорректный ответ. Повторите запрос.") from None
    result = validate_recommendation(result, snapshot)
    check_actions(step["action"] for step in result["steps"])
    return result


def format_recommendation(result, snapshot):
    names = {task["id"]: task["title"] for task in snapshot["tasks"]}
    lines = ["Рекомендация Gemini", "", result["reason"], "", "План учебной сессии"]
    for index, step in enumerate(result["steps"], 1):
        title = names[step["task_id"]]
        lines.extend([f"{index}. {title} ({step['minutes']} мин)", step["action"]])
        if step.get("tip"):
            lines.append("Подсказка: " + step["tip"])
        lines.append("")
    lines.append(f"Всего: {result['total_minutes']} из {snapshot['available_minutes']} минут.")
    if result["warnings"]:
        lines.extend(["", "Ограничения и риски"])
        lines.extend(result["warnings"])
    lines.extend(["", "Оценки времени приблизительны. Проверьте план перед выполнением."])
    return "\n".join(lines)
