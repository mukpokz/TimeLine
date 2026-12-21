import pytest

from planner import Planner, ValidationError, AccessError

PASSWORD = "Учеба2026!"


@pytest.fixture
def users(planner_factory):
    admin = planner_factory()
    admin.register("admin", PASSWORD, PASSWORD)
    admin.login("admin", PASSWORD)
    alice = planner_factory()
    alice.register("alice", PASSWORD, PASSWORD)
    alice.login("alice", PASSWORD)
    bob = planner_factory()
    bob.register("bob", PASSWORD, PASSWORD)
    bob.login("bob", PASSWORD)
    return admin, alice, bob


def add(planner, title="Доклад", subject="Базы данных", due_date="2026-11-05", status="Новая"):
    return planner.add_task(title, subject, "Подготовить материал", due_date, status)


def test_bootstrap_role_and_unicode_password(users):
    admin, alice, _ = users
    assert admin.current_user()["role"] == "admin"
    assert alice.current_user()["role"] == "user"
    alice.logout()
    assert alice.login("ALICE", PASSWORD)["username"] == "alice"


@pytest.mark.parametrize("password", ["abc", "lower123!", "UPPER123!", "NoDigits!!", "NoSpecial123", "Abc123  "])
def test_weak_passwords_rejected(planner_factory, password):
    planner = planner_factory()
    with pytest.raises(ValidationError):
        planner.register("student", password, password)
    assert planner.is_first_run()


def test_duplicate_login_confirmation_and_bad_credentials(users):
    _, alice, _ = users
    with pytest.raises(ValidationError):
        alice.register(" ALICE ", PASSWORD, PASSWORD)
    with pytest.raises(ValidationError):
        alice.register("new_user", PASSWORD, "Other123!")
    alice.logout()
    with pytest.raises(AccessError):
        alice.login("alice", "Wrong123!")
    with pytest.raises(AccessError):
        alice.list_tasks()


def test_password_not_saved_as_plaintext_and_salts_differ(users):
    admin, _, _ = users
    with admin.connection() as db:
        rows = db.execute("SELECT password_hash, salt FROM users").fetchall()
    assert len({row["password_hash"] for row in rows}) == 3
    assert len({row["salt"] for row in rows}) == 3
    assert all(PASSWORD not in str(row) for row in rows)


def test_crud_persistence_and_explicit_plan_save(users):
    _, alice, _ = users
    task_id = add(alice)
    assert alice.get_task(task_id)["ai_plan"] == ""
    alice.update_task(task_id, "Презентация", "Python", "10 слайдов", "2026-11-08", "В работе")
    alice.save_plan(task_id, "1. Собрать материал\n2. Оформить слайды")
    reopened = Planner(alice.dsn, alice.schema)
    reopened.login("alice", PASSWORD)
    task = reopened.get_task(task_id)
    assert (task["title"], task["status"], task["ai_plan"]) == (
        "Презентация", "В работе", "1. Собрать материал\n2. Оформить слайды")
    reopened.set_status(task_id, "Выполнена")
    assert reopened.get_task(task_id)["status"] == "Выполнена"
    reopened.delete_task(task_id)
    assert reopened.list_tasks() == []


def test_other_users_and_admin_cannot_access_private_tasks(users):
    admin, alice, bob = users
    task_id = add(alice)
    for other in (admin, bob):
        assert other.list_tasks() == []
        for action in (
            lambda: other.get_task(task_id),
            lambda: other.update_task(task_id, "Чужое", "Python", "", "2026-11-06", "Новая"),
            lambda: other.set_status(task_id, "Выполнена"),
            lambda: other.save_plan(task_id, "Чужой план"),
            lambda: other.delete_task(task_id),
        ):
            with pytest.raises(AccessError):
                action()
    assert alice.get_task(task_id)["title"] == "Доклад"


def test_search_filters_sorting_and_sql_input(users):
    _, alice, bob = users
    add(alice, "Подготовить ДОКЛАД", "История", "2026-12-02")
    add(alice, "Тест по Python", "Python", "2026-11-04", "В работе")
    add(alice, "Повторить SQL", "Базы данных", "2026-11-02", "Выполнена")
    add(bob, "Чужой доклад", "История", "2026-11-01")
    assert [t["title"] for t in alice.list_tasks(search="доклад")] == ["Подготовить ДОКЛАД"]
    assert len(alice.list_tasks(subject="Python", status="В работе")) == 1
    assert alice.list_tasks(subject="Python", status="Новая") == []
    assert [t["due_date"] for t in alice.list_tasks()] == ["2026-11-02", "2026-11-04", "2026-12-02"]
    assert alice.list_tasks(descending=True)[0]["due_date"] == "2026-12-02"
    assert alice.list_tasks(search="' OR 1=1 --") == []


@pytest.mark.parametrize("args", [
    (" ", "Python", "", "2026-11-01", "Новая"),
    ("Тест", "", "", "2026-11-01", "Новая"),
    ("Тест", "Python", "", "2026-02-30", "Новая"),
    ("Тест", "Python", "", "2026-11-01", "Любой"),
])
def test_invalid_tasks_are_not_saved(users, args):
    _, alice, _ = users
    with pytest.raises(ValidationError):
        alice.add_task(*args)
    assert alice.list_tasks() == []


def test_admin_permissions_and_role_changes(users):
    admin, alice, _ = users
    alice_id = alice.current_user()["id"]
    with pytest.raises(AccessError):
        alice.list_users()
    with pytest.raises(AccessError):
        alice.change_role(admin.current_user()["id"], "user")
    with pytest.raises(AccessError):
        alice.set_blocked(admin.current_user()["id"], True)
    admin.change_role(alice_id, "admin")
    assert len(alice.list_users()) == 3
    admin.change_role(alice_id, "user")
    with pytest.raises(AccessError):
        alice.list_users()
    with pytest.raises(ValidationError):
        admin.change_role(alice_id, "owner")


def test_block_revokes_existing_session_and_can_be_reversed(users):
    admin, alice, _ = users
    alice_id = alice.current_user()["id"]
    task_id = add(alice)
    admin.set_blocked(alice_id, True)
    with pytest.raises(AccessError):
        alice.get_task(task_id)
    with pytest.raises(AccessError):
        alice.login("alice", PASSWORD)
    admin.set_blocked(alice_id, False)
    alice.login("alice", PASSWORD)
    assert alice.get_task(task_id)["title"] == "Доклад"


def test_admin_cannot_lock_itself_out(users):
    admin, _, _ = users
    own_id = admin.current_user()["id"]
    with pytest.raises(ValidationError):
        admin.set_blocked(own_id, True)
    with pytest.raises(ValidationError):
        admin.change_role(own_id, "user")
    assert admin.current_user()["role"] == "admin"
