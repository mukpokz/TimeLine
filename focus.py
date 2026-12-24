"""Локальная работа с учебными сроками без запросов к ИИ и базе."""

from datetime import date, datetime, timedelta, timezone
from math import ceil
from time import monotonic
from uuid import NAMESPACE_URL, uuid5

from decisions import rank_tasks


def build_focus(tasks, today=None):
    """Отдельно покажем просроченные сроки и семь календарных дней с сегодняшнего."""
    today = today or date.today()
    ranked = rank_tasks(tasks, today=today)
    days = [{"date": today + timedelta(days=i), "count": 0, "tasks": []} for i in range(7)]
    overdue = []
    for task in ranked:
        offset = task["days_left"]
        if offset < 0:
            overdue.append(task)
        elif offset < 7:
            days[offset]["tasks"].append(task)
            days[offset]["count"] += 1
    return {"ranked": ranked, "days": days, "overdue": overdue}


class FocusTimer:
    """Обновления экрана могут запаздывать. Остаток определяет время до конца."""

    def __init__(self, seconds, clock=monotonic):
        if type(seconds) is not int or seconds <= 0:
            raise ValueError("Продолжительность должна быть целым числом секунд больше нуля.")
        self._clock = clock
        self._end = clock() + seconds
        self._frozen = None

    @property
    def paused(self):
        return self._frozen is not None

    @property
    def finished(self):
        return self.remaining() == 0

    def remaining(self):
        seconds = self._frozen if self.paused else self._end - self._clock()
        return max(0, ceil(seconds))

    def pause(self):
        if not self.paused:
            seconds = self._end - self._clock()
            if seconds > 0:
                self._frozen = seconds

    def resume(self):
        if self.paused:
            self._end = self._clock() + self._frozen
            self._frozen = None


def _escape(value):
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    value = "".join(c for c in value if c in "\t\n" or (c >= " " and c != "\x7f"))
    return (value.replace("\\", "\\\\").replace("\n", "\\n")
            .replace(",", "\\,").replace(";", "\\;"))


def _fold(line):
    """В iCalendar предел длины строки измеряется в байтах UTF-8."""
    part = bytearray()
    for char in line:
        encoded = char.encode("utf-8")
        if len(part) + len(encoded) > 75:
            yield bytes(part)
            part = bytearray(b" ")
        part.extend(encoded)
    yield bytes(part)


def calendar_bytes(tasks, profile=""):
    """Один срок — один день без привязки к часовому поясу и блокировки времени."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//TimeLine//Study deadlines//RU"]
    for task in tasks:
        if task["status"] == "Выполнена":
            continue
        due = date.fromisoformat(task["due_date"])
        # При переносе срока идентификатор задачи остаётся прежним.
        uid = uuid5(NAMESPACE_URL, f"timeline:{profile}:{task.get('owner_id', '')}:{task['id']}")
        lines.extend([
            "BEGIN:VEVENT",
            f"UID:{uid}@timeline.local",
            f"DTSTAMP:{stamp}",
            "DTSTART;VALUE=DATE:" + due.isoformat().replace("-", ""),
        ])
        # Конечная дата исключается. Событие с DATE без DTEND уже длится один день.
        if due < date.max:
            end = due + timedelta(days=1)
            lines.append("DTEND;VALUE=DATE:" + end.isoformat().replace("-", ""))
        lines.extend([
            "SUMMARY:" + _escape(task["title"] + " · " + task["subject"]),
            "TRANSP:TRANSPARENT",
            "END:VEVENT",
        ])
    lines.append("END:VCALENDAR")
    return b"".join(part + b"\r\n" for line in lines for part in _fold(line))
