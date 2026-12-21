import pytest

import planner
from planner import AccessError, StorageError, ValidationError
from validation import valid_email


PASSWORD = "Учёба2026!"
OTHER = "Практика2026!"
EMAIL = "student@example.com"


@pytest.fixture
def accounts(planner_factory):
    admin = planner_factory()
    admin.register("admin", PASSWORD, PASSWORD)
    admin.login("admin", PASSWORD)
    student = planner_factory()
    student.register("student", PASSWORD, PASSWORD, "Студент", EMAIL)
    student.login("student", PASSWORD)
    return admin, student


def test_unblocking_requires_new_login_and_keeps_data(accounts):
    admin, student = accounts
    owner = student.user_id
    number = student.add_task("Доклад", "История", "", "2026-12-20")
    admin.set_blocked(owner, True)
    admin.set_blocked(owner, False)
    with pytest.raises(AccessError):
        student.list_tasks()
    assert student.user_id is None and student.session_version is None
    student.login(EMAIL, PASSWORD)
    assert student.get_task(number)["title"] == "Доклад"


def test_block_cancels_outstanding_recovery_code(accounts):
    admin, student = accounts
    record = student.create_reset(EMAIL)
    admin.set_blocked(student.user_id, True)
    assert student.create_reset(EMAIL) is None
    admin.set_blocked(student.user_id, False)
    with pytest.raises(ValidationError, match="недействителен"):
        student.reset_password(EMAIL, record["code"], OTHER, OTHER)
    student.login(EMAIL, PASSWORD)


def test_email_change_invalidates_old_code_and_allows_new_reset(accounts):
    _, student = accounts
    old = student.create_reset(EMAIL)
    new_email = "new@example.com"
    student.update_profile("Студент", new_email)
    with pytest.raises(ValidationError, match="недействителен"):
        student.reset_password(new_email, old["code"], OTHER, OTHER)
    assert student.create_reset(EMAIL) is None
    fresh = student.create_reset(new_email)
    student.reset_password(new_email, fresh["code"], OTHER, OTHER)
    student.login(new_email, OTHER)


def test_cancelled_mail_does_not_delay_retry(accounts):
    _, student = accounts
    first = student.create_reset(EMAIL)
    student.cancel_reset(first["id"])
    second = student.create_reset(EMAIL)
    assert first["id"] != second["id"]
    with pytest.raises(ValidationError, match="минуту"):
        student.create_reset(EMAIL)


def test_session_request_checks_ownership_before_writing_history(accounts):
    admin, student = accounts
    other = admin.add_task("Проект", "Python", "", "2026-12-20")
    own = student.add_task("Отчёт", "SQL", "", "2026-12-21")
    with pytest.raises(AccessError):
        student.start_ai_request("session", {"tasks": [{"id": own}, {"id": other}]})
    assert student.list_history(kind="ИИ") == []


def test_mail_address_must_identify_one_recipient():
    assert valid_email("n.student+test@sub.example.com")
    for value in ("a..b@host.org", ".start@test.org", "a@-test.com", "a@b..org",
                  "a@b.com,", "name<user@example.org>", "u@bad_domain.org", "a@a.org\x00"):
        assert not valid_email(value), value


def test_corrupt_local_settings_give_readable_error(tmp_path, monkeypatch):
    monkeypatch.delenv("TIMELINE_DSN", raising=False)
    monkeypatch.setattr(planner, "DATA_FOLDER", tmp_path)
    config = tmp_path / "data" / "connection.json"
    config.parent.mkdir()
    for text in ('{"dsn":', '{}', '{"dsn": []}', '{"dsn": " "}'):
        config.write_text(text, encoding="utf-8")
        with pytest.raises(StorageError, match="connection.json"):
            planner.database_dsn()


def test_admin_actions_are_only_logged_for_the_acting_account(accounts):
    admin, student = accounts
    admin.change_role(student.user_id, "admin")
    admin.change_role(student.user_id, "admin")
    admin.change_role(student.user_id, "user")
    actions = admin.list_history(search="student", kind="Аккаунт")
    assert [row["action"] for row in actions] == ["Назначена роль пользователя", "Назначена роль администратора"]
    assert student.list_history(kind="Аккаунт") == []


def test_stale_form_does_not_overwrite_status_or_plan(accounts, planner_factory):
    _, student = accounts
    second = planner_factory()
    second.login(EMAIL, PASSWORD)
    number = student.add_task("Отчёт", "SQL", "", "2026-12-21")
    original = student.get_task(number)
    second.set_status(number, "Выполнена")
    with pytest.raises(ValidationError, match="изменена"):
        student.update_task(number, "Старое", "SQL", "", "2026-12-21", "Новая", expected_task=original)
    current = student.get_task(number)
    assert current["status"] == "Выполнена" and current["title"] == "Отчёт"
    second.save_plan(number, "Сохранённый план")
    with pytest.raises(ValidationError, match="изменена"):
        student.save_plan(number, "Другой план", expected_task=current)
    assert student.get_task(number)["ai_plan"] == "Сохранённый план"


def test_stale_attachments_are_detected_even_when_filenames_match(accounts):
    _, student = accounts
    old = (("notes.txt", "text/plain", b"before"),)
    new = (("notes.txt", "text/plain", b"after"),)
    number = student.add_task("Отчёт", "SQL", "", "2026-12-21", attachments=old)
    original = student.get_task(number)
    student.update_task(number, "Отчёт", "SQL", "", "2026-12-21", "Новая",
                        attachments=new, expected_task=original, expected_attachments=old)
    with pytest.raises(ValidationError, match="Вложения"):
        student.save_plan(number, "Устаревший план", expected_task=original, expected_attachments=old)
    assert student.get_task_attachments(number) == list(new)
    assert student.get_task(number)["ai_plan"] == ""


def test_corrupt_analysis_has_no_effect_on_other_records(accounts):
    admin, student = accounts
    damaged = student.save_analysis({"tasks": []}, {}, "test")
    intact = student.save_analysis({"tasks": []}, {"reason": "Сохранено"}, "test")
    with student.connection() as db:
        db.execute("UPDATE analyses SET result='{' WHERE id=%s", (damaged,))
    with pytest.raises(AccessError):
        admin.get_analysis(damaged)
    with pytest.raises(StorageError, match="повреждён"):
        student.get_analysis(damaged)
    assert student.get_analysis(intact)["result"] == {"reason": "Сохранено"}
