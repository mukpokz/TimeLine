import pytest
import psycopg
from psycopg import sql

from planner import Planner, AccessError, ValidationError


def logged_in(make_planner, name="student"):
    app = make_planner()
    app.register(name, "Study2026!", "Study2026!")
    app.login(name, "Study2026!")
    return app


def test_scores_persist_and_old_update_keeps_them(planner_factory):
    app = logged_in(planner_factory)
    number = app.add_task("Доклад", "БД", "Пять минут", "2026-11-20", "Новая", 5, 4)
    app.update_task(number, "Новый доклад", "БД", "", "2026-11-21", "В работе")
    other = planner_factory()
    other.login("student", "Study2026!")
    saved = other.get_task(number)
    assert saved["importance"] == 5 and saved["difficulty"] == 4
    with pytest.raises(ValidationError):
        app.add_task("Ошибка", "БД", "", "2026-11-20", "Новая", 7, 2)


def test_analysis_saved_with_snapshot_and_owner_checks(planner_factory):
    app = logged_in(planner_factory)
    number = app.add_task("Доклад", "БД", "", "2026-11-20")
    snapshot = {"date": "2026-11-10", "tasks": [{"id": number}], "available_minutes": 45}
    result = {"reason": "Проверенный тестовый ответ"}
    analysis_id = app.save_analysis(snapshot, result, "test-fixture")
    stored = app.get_analysis(analysis_id)
    assert stored["snapshot"] == snapshot and stored["result"] == result
    other = logged_in(planner_factory, "second")
    assert other.list_analyses() == []
    with pytest.raises(AccessError):
        other.get_analysis(analysis_id)
    with pytest.raises(AccessError):
        other.save_analysis(snapshot, result, "test-fixture")


def test_old_database_gains_score_columns_without_losing_records(postgres_schema):
    dsn, schema = postgres_schema
    with psycopg.connect(dsn) as db:
        db.execute(sql.SQL("SET LOCAL search_path TO {}").format(sql.Identifier(schema)))
        db.execute("""
            CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT, username_key TEXT UNIQUE,
                               password_hash TEXT, salt TEXT, role TEXT, blocked INTEGER DEFAULT 0);
            CREATE TABLE tasks(id INTEGER PRIMARY KEY, owner_id INTEGER, title TEXT, subject TEXT,
                               description TEXT, due_date TEXT, status TEXT, ai_plan TEXT DEFAULT '');
            INSERT INTO tasks VALUES (1, 10, 'Старое задание', 'Python', '', '2026-11-20', 'Новая', 'Мой план');
        """)
    planner = Planner(dsn, schema)
    with planner.connection() as db:
        row = db.execute("SELECT title, ai_plan, importance, difficulty FROM tasks WHERE id=1").fetchone()
    assert row == {"title": "Старое задание", "ai_plan": "Мой план", "importance": 3, "difficulty": 3}
