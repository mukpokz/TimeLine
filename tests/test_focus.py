from datetime import date
import re

import pytest

from focus import FocusTimer, build_focus, calendar_bytes


TODAY = date(2026, 12, 24)


def task(number, due, **extra):
    row = dict(id=number, title="График", subject="Python", due_date=due,
               status="Новая", importance=4, difficulty=3)
    return {**row, **extra}


def test_week_separates_overdue_and_later_and_skips_completed():
    tasks = [
        task(1, "2026-12-23"), task(2, "2026-12-24"), task(3, "2026-12-25"),
        task(4, "2026-12-30", status="В работе"), task(5, "2026-12-31"),
        task(6, "2026-12-23", status="Выполнена"),
    ]
    view = build_focus(tasks, TODAY)
    assert [t["id"] for t in view["overdue"]] == [1]
    assert [day["count"] for day in view["days"]] == [1, 1, 0, 0, 0, 0, 1]
    assert view["days"][6]["date"] == date(2026, 12, 30)
    assert [t["id"] for t in view["ranked"]] == [1, 2, 3, 4, 5]
    assert view["days"][1]["tasks"][0]["score"] == 86
    assert "score" not in tasks[0]


def test_day_keeps_priority_order_and_full_task_fields():
    view = build_focus([task(1, "2026-12-25"), task(2, "2026-12-25", importance=5,
                        description="Пример")], TODAY)
    first, second = view["days"][1]["tasks"]
    assert first["description"] == "Пример"
    assert [first["score"], second["score"]] == [92, 86]
    assert second["contributions"] == [50, 24, 12]


def test_empty_week_crosses_year():
    view = build_focus([], date(2026, 12, 30))
    assert view["ranked"] == view["overdue"] == []
    assert len(view["days"]) == 7
    assert view["days"][-1]["date"] == date(2027, 1, 5)
    assert all(day["tasks"] == [] and day["count"] == 0 for day in view["days"])


def test_pause_preserves_fractional_seconds_and_ignores_duplicate_clicks():
    now = 100.0
    timer = FocusTimer(60, clock=lambda: now)
    assert timer.remaining() == 60
    now += 12.75
    timer.pause()
    now += 30
    timer.pause()
    assert timer.paused and timer.remaining() == 48
    timer.resume()
    now += 0.25
    timer.resume()
    assert not timer.paused and timer.remaining() == 47
    now += 47
    assert timer.finished and timer.remaining() == 0


def test_overrun_cannot_resume_or_show_negative_time():
    now = 5
    timer = FocusTimer(10, clock=lambda: now)
    now += 300
    timer.pause()
    timer.resume()
    assert timer.finished and not timer.paused and timer.remaining() == 0


@pytest.mark.parametrize("value", [0, -1, True, 1.5])
def test_invalid_duration(value):
    with pytest.raises(ValueError):
        FocusTimer(value)


def test_calendar_export_all_open_tasks_no_private_fields():
    rows = [
        task(1, "2026-12-31", description="Личная заметка", ai_plan="Закрытый план"),
        task(2, "2024-02-29", status="В работе"),
        task(3, "2027-01-02", status="Выполнена"),
    ]
    content = calendar_bytes(rows, profile="Личный ключ").decode()
    assert content.count("BEGIN:VEVENT") == content.count("END:VEVENT") == 2
    assert "DTSTART;VALUE=DATE:20261231\r\nDTEND;VALUE=DATE:20270101" in content
    assert "DTSTART;VALUE=DATE:20240229\r\nDTEND;VALUE=DATE:20240301" in content
    assert "SUMMARY:График · Python" in content
    assert "20270102" not in content
    assert not any(text in content for text in ["Личная заметка", "Закрытый план", "Личный ключ"])
    assert re.search(r"DTSTAMP:\d{8}T\d{6}Z\r\n", content)


def test_calendar_safe_utf8_folding_and_escaping():
    title = "Разбор 📚" * 13 + ", путь\\к;файлу\r\nBEGIN:VEVENT\n"
    data = calendar_bytes([task(1, "2026-12-25", title=title)])
    assert data.endswith(b"END:VCALENDAR\r\n")
    for line in data.split(b"\r\n"):
        assert len(line) <= 75
        assert "\n" not in line.decode("utf-8")
    unfolded = data.replace(b"\r\n ", b"").decode()
    assert unfolded.count("\r\nBEGIN:VEVENT\r\n") == 1
    assert "Разбор 📚" * 13 + r"\, путь\\к\;файлу\nBEGIN:VEVENT\n" in unfolded


def test_calendar_uids_survive_rescheduling_and_distinguish_profiles():
    def uid(profile, row):
        raw = calendar_bytes([row], profile)
        return re.search(rb"UID:([^\r]+)", raw).group(1)
    first = task(1, "2026-12-31")
    key = uid("A", first)
    assert uid("A", task(1, "2027-01-10", title="Новый срок")) == key
    assert uid("B", first) != key
    assert uid("A", task(2, "2026-12-31")) != key


def test_max_date_and_empty_calendar():
    assert b"BEGIN:VEVENT" not in calendar_bytes([])
    data = calendar_bytes([task(1, "9999-12-31")])
    assert b"DTSTART;VALUE=DATE:99991231" in data
    assert b"DTEND" not in data
