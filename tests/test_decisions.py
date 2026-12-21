from datetime import date

import pytest

from decisions import rank_tasks, urgency_score


TODAY = date(2026, 11, 10)


def task(number, deadline, importance, difficulty, status="Новая"):
    return {"id": number, "title": "Задание " + str(number), "subject": "Python",
            "description": "Учебное задание", "due_date": deadline,
            "importance": importance, "difficulty": difficulty, "status": status}


def test_known_weighted_comparison():
    tasks = [task(1, "2026-11-11", 4, 3), task(2, "2026-11-16", 5, 4),
             task(3, "2026-11-20", 3, 2)]
    result = rank_tasks(tasks, (50, 30, 20), TODAY)
    assert [row["id"] for row in result] == [1, 2, 3]
    assert [row["score"] for row in result] == [86, 76, 46]
    assert result[0]["contributions"] == [50, 24, 12]


def test_equal_deadlines_use_other_criteria():
    tasks = [task(1, "2026-11-14", 2, 2), task(2, "2026-11-14", 5, 5),
             task(3, "2026-11-14", 3, 2)]
    result = rank_tasks(tasks, today=TODAY)
    assert [row["id"] for row in result] == [2, 3, 1]
    assert [row["score"] for row in result] == [80, 56, 50]


def test_completed_tasks_excluded_and_weights_change_choice():
    tasks = [task(1, "2026-11-09", 5, 5, "Выполнена"),
             task(2, "2026-11-12", 2, 2), task(3, "2026-11-18", 5, 4)]
    result = rank_tasks(tasks, today=TODAY)
    assert [row["id"] for row in result] == [3, 2]
    assert [row["score"] for row in result] == [66, 60]
    result = rank_tasks(tasks, (100, 0, 0), TODAY)
    assert result[0]["id"] == 2


@pytest.mark.parametrize("deadline,expected", [
    ("2026-11-09", 5), ("2026-11-10", 5), ("2026-11-11", 5),
    ("2026-11-12", 4), ("2026-11-13", 4), ("2026-11-14", 3),
    ("2026-11-17", 3), ("2026-11-18", 2), ("2026-11-24", 2),
    ("2026-11-25", 1),
])
def test_urgency_boundaries(deadline, expected):
    assert urgency_score(deadline, TODAY) == expected


def test_invalid_weights_and_inputs():
    with pytest.raises(ValueError):
        rank_tasks([], (30, 30, 30), TODAY)
    with pytest.raises(ValueError):
        rank_tasks([], (-10, 60, 50), TODAY)
    with pytest.raises(ValueError):
        rank_tasks([task(1, "2026-11-11", 6, 2)], today=TODAY)
    assert rank_tasks([], today=TODAY) == []


def test_tie_uses_earlier_deadline_then_id():
    tasks = [task(8, "2026-11-11", 3, 3), task(2, "2026-11-10", 3, 3),
             task(1, "2026-11-10", 3, 3)]
    result = rank_tasks(tasks, today=TODAY)
    assert [row["id"] for row in result] == [1, 2, 8]
