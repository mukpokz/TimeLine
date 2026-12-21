from threading import current_thread, main_thread
from unittest.mock import Mock

import pytest
from PySide6.QtTest import QTest

import cloud_service
from planner import ValidationError
from ui_auth import AuthWindow
from ui_profile import ProfilePage


ADDRESS = "test@example.org"
PASSWORD = "Пример123!"


@pytest.fixture
def planner():
    db = Mock()
    user = dict(username="test", email=ADDRESS, role="user", full_name="Студент", mail_profile="profile")
    db.current_user.return_value = user
    db.register.return_value = 23
    db.mail_profile.return_value = "profile"
    db.update_profile.side_effect = lambda name, email: user.update(full_name=name.strip(), email=email.strip())
    return db


@pytest.fixture
def server(monkeypatch):
    def background(value):
        def run(*args):
            assert current_thread() != main_thread()
            return value
        return run

    def verify(email, purpose, challenge, code):
        assert current_thread() != main_thread()
        if code != "123456":
            raise ValidationError("Код неверный.")
        return "token"

    stub = Mock()
    stub.enabled.return_value = True
    stub.connected.return_value = False
    stub.request_code.side_effect = background("challenge")
    stub.verify_code.side_effect = verify
    stub.begin_reset.side_effect = background("reset")
    stub.finish_reset.side_effect = background(None)
    stub.remember.return_value = True
    stub.bind.return_value = True
    for method in ("enabled", "connected", "request_code", "verify_code", "begin_reset", "finish_reset", "forget_reset", "remember", "bind"):
        monkeypatch.setattr(cloud_service, method, getattr(stub, method))
    return stub


def wait(page):
    for _ in range(300):
        if page.worker is None:
            assert page.isEnabled()
            return
        QTest.qWait(10)
    pytest.fail("Фоновый запрос не завершён.")


def fill(auth):
    auth.register()
    page = auth.registration
    page.full_name.setText("Студент")
    page.username.setText("test")
    page.email.setText(ADDRESS)
    page.password.setText(PASSWORD)
    page.confirm.setText(PASSWORD)
    return page


def enter_code(page, code="123456"):
    page.verification.code.setText(code)
    page.verification.confirm.click()
    wait(page)


def test_registration_requires_email_code(app, server, planner):
    auth = AuthWindow(planner)
    auth.show()
    page = fill(auth)
    page.confirm.setText("другой")
    page.submit.click()
    assert "совпадают" in page.error.text()
    page.confirm.setText(PASSWORD)
    page.username.setText("x")
    page.submit.click()
    server.request_code.assert_not_called()
    page.username.setText("test")
    page.submit.click()
    auth.show_login()
    assert auth.pages.currentWidget() is auth.register_page
    wait(page)
    server.request_code.assert_called_once_with(ADDRESS, "register")
    assert page.verification.isVisible() and not page.details.isVisible()
    enter_code(page, "xyz")
    server.verify_code.assert_not_called()
    enter_code(page, "654321")
    assert "неверный" in page.error.text()
    planner.register.assert_not_called()
    enter_code(page)
    planner.register.assert_called_once_with("test", PASSWORD, PASSWORD, "Студент", ADDRESS)
    planner.mail_profile.assert_called_once_with(23)
    server.remember.assert_called_once_with("profile", ADDRESS, "token")
    assert auth.pages.currentWidget() is auth.login_page and auth.username.text() == "test"
    assert not page.password.text() and not page.verification.code.text() and not page.verification.challenge


def test_resend_and_cancel_clear_private_fields(app, server, planner):
    auth = AuthWindow(planner)
    page = fill(auth)
    page.submit.click()
    wait(page)
    page.verification.code.setText("123456")
    page.verification.resend.click()
    wait(page)
    assert server.request_code.call_count == 2 and not page.verification.code.text()
    page.verification.cancel.click()
    assert not page.verification.challenge and not page.details.isHidden()
    page.back.click()
    assert not page.password.text() and not page.email.text()
    planner.register.assert_not_called()


def test_unavailable_mail_keeps_registration_editable(app, server, planner):
    server.request_code.side_effect = ValidationError("Почта временно недоступна.")
    auth = AuthWindow(planner)
    page = fill(auth)
    page.submit.click()
    wait(page)
    assert "недоступна" in page.message.text()
    assert not page.details.isHidden() and page.email.isEnabled()
    assert page.verification.isHidden() and page.submit.isEnabled()
    planner.register.assert_not_called()


def test_profile_activation_preserves_account(app, server, planner):
    page = ProfilePage(planner)
    page.show()
    assert page.activate.isVisible()
    page.activate.click()
    wait(page)
    server.request_code.assert_called_once_with(ADDRESS, "activate")
    assert not page.email.isEnabled()
    server.connected.return_value = True
    server.bind.return_value = False
    enter_code(page)
    planner.update_profile.assert_not_called()
    planner.change_password.assert_not_called()
    server.bind.assert_called_once_with(planner.current_user(), "token")
    assert not page.activate.isVisible() and "сеанс" in page.message.text()


def test_email_not_saved_before_confirmation(app, server, planner):
    server.connected.return_value = True
    page = ProfilePage(planner)
    page.edit.click()
    page.email.setText("invalid")
    page.save.click()
    page.email.setText("пример@example.org")
    page.save.click()
    assert "латинице" in page.message.text()
    server.request_code.assert_not_called()
    address = "second@example.org"
    page.email.setText(address)
    page.save.click()
    wait(page)
    enter_code(page, "654321")
    assert planner.current_user()["email"] == ADDRESS
    planner.update_profile.assert_not_called()
    server.bind.assert_not_called()
    enter_code(page)
    server.verify_code.assert_called_with(address, "activate", "challenge", "123456")
    assert planner.current_user()["email"] == address and page.email.isReadOnly()
    server.bind.assert_called_once_with(planner.current_user(), "token")
    page.edit.click()
    page.name.setText("Имя")
    page.save.click()
    assert planner.current_user()["full_name"] == "Имя"
    server.request_code.assert_called_once()


def test_stale_profile_cannot_override_new_email(app, server, planner):
    page = ProfilePage(planner)
    page.edit.click()
    page.name.setText("Имя")
    planner.current_user()["email"] = "changed@example.org"
    page.save.click()
    planner.update_profile.assert_not_called()
    assert "заново" in page.message.text()


def test_reset_locks_challenge_to_address(app, server, planner):
    auth = AuthWindow(planner)
    auth.show_reset()
    page = auth.reset_form
    assert page.mail_button.isHidden()
    auth.show_mail()
    assert auth.mail_form is None
    page.email.setText(ADDRESS)
    page.send_button.click()
    wait(page)
    server.begin_reset.assert_called_once_with(planner, ADDRESS)
    page.code.setText("123456")
    page.email.setText("new@example.org")
    server.forget_reset.assert_called_once_with(planner)
    page.submit.click()
    assert not page.code.text() and not page.challenge
    page.send_button.click()
    wait(page)
    page.code.setText("123456")
    page.password.setText(PASSWORD)
    page.submit.click()
    server.finish_reset.assert_not_called()
    page.confirm.setText(PASSWORD)
    page.submit.click()
    wait(page)
    server.finish_reset.assert_called_once_with(planner, "new@example.org", "reset", "123456", PASSWORD, PASSWORD)
    assert auth.pages.currentWidget() is auth.login_page
    assert not page.challenge and not page.code.text() and not page.password.text()
    planner.reset_password.assert_not_called()


def test_local_mode_keeps_previous_flow(app, server, planner, monkeypatch):
    server.enabled.return_value = False
    auth = AuthWindow(planner)
    page = fill(auth)
    page.submit.click()
    planner.register.assert_called_once()
    assert auth.pages.currentWidget() is auth.login_page
    editor = ProfilePage(planner)
    editor.edit.click()
    editor.email.setText("second@example.org")
    editor.save.click()
    planner.update_profile.assert_called_once_with("Студент", "second@example.org")
    assert editor.activate.isHidden()
    monkeypatch.setattr("ui_auth.send_reset", lambda *args: "Код отправлен.")
    auth.show_reset()
    reset = auth.reset_form
    assert not reset.mail_button.isHidden()
    reset.email.setText(ADDRESS)
    reset.send_button.click()
    wait(reset)
    assert "отправлен" in reset.message.text()
    reset.code.setText("123456")
    reset.password.setText(PASSWORD)
    reset.confirm.setText(PASSWORD)
    reset.submit.click()
    planner.reset_password.assert_called_once_with(ADDRESS, "123456", PASSWORD, PASSWORD)
    server.request_code.assert_not_called()
    server.begin_reset.assert_not_called()
    server.remember.assert_not_called()


@pytest.fixture
def exchange(monkeypatch):
    calls = []

    def respond(data):
        assert current_thread() != main_thread()
        calls.append(data)
        if data["action"] == "request_code":
            return "challenge-" + data["purpose"]
        assert data["action"] == "verify_code"
        assert data["challenge"] == "challenge-" + data["purpose"]
        if data["code"] != "123456":
            raise cloud_service.CloudError(cloud_service.ERRORS["wrong"])
        return "token-" + data["purpose"]

    monkeypatch.setattr(cloud_service, "SERVER_URL", "https://example.invalid")
    monkeypatch.setattr(cloud_service, "_exchange", respond)
    cloud_service.clear_session()
    yield calls
    cloud_service.clear_session()


def login(window, email, password):
    window.auth.username.setText(email)
    window.auth.password.setText(password)
    window.auth.submit.click()


def test_pg_verified_registration_login_and_separate_users(app, planner_factory, exchange, monkeypatch):
    from main import MainWindow

    vault = Mock()
    records = {}
    vault.set_password.side_effect = lambda service, key, value: records.update({(service, key): value})
    vault.get_password.side_effect = lambda service, key: records.get((service, key))
    monkeypatch.setattr(cloud_service.ai_settings, "connection_vault", lambda: vault)
    db = planner_factory()
    window = MainWindow(db)
    page = fill(window.auth)
    page.submit.click()
    wait(page)
    enter_code(page, "312456")
    assert db.is_first_run() and not records
    enter_code(page)
    assert not db.is_first_run() and list(records.values()) == ["token-register"]
    assert all(PASSWORD not in str(item) for item in exchange)
    login(window, ADDRESS, PASSWORD)
    assert db.current_user()["email"] == ADDRESS and cloud_service.connected()
    window.tasks.logout()
    assert not cloud_service.connected()
    db.register("other", PASSWORD, PASSWORD, "Второй", "other@example.org")
    login(window, "other", PASSWORD)
    assert not cloud_service.connected()
    window.tasks.logout()
    login(window, "test", PASSWORD)
    assert cloud_service.connected() and len(exchange) == 3
    window.close()


def test_pg_cloud_reset_requires_code_and_expires_previous_login(app, planner_factory, exchange):
    from main import MainWindow
    from planner import AccessError

    old = planner_factory()
    old.register("test", PASSWORD, PASSWORD, "Студент", ADDRESS)
    old.login("test", PASSWORD)
    window = MainWindow(planner_factory())
    window.auth.show_reset()
    page = window.auth.reset_form
    page.email.setText(ADDRESS)
    page.send_button.click()
    wait(page)
    assert page.challenge == "challenge-reset"
    new_password = "Обновить321!"
    page.password.setText(new_password)
    page.confirm.setText(new_password)
    page.code.setText("654321")
    page.submit.click()
    wait(page)
    assert "Неверный код" in page.message.text()
    assert old.current_user()["email"] == ADDRESS
    page.code.setText("123456")
    page.submit.click()
    wait(page)
    assert not page.challenge and not page.password.text()
    assert all(new_password not in str(item) for item in exchange)
    with pytest.raises(AccessError):
        old.current_user()
    login(window, ADDRESS, PASSWORD)
    assert window.tasks is None
    login(window, ADDRESS, new_password)
    assert cloud_service.connected() and window.tasks is not None
    assert len(exchange) == 3
    window.close()


def test_pg_cancelling_reset_discards_pending_challenge(app, planner_factory, exchange):
    db = planner_factory()
    db.register("test", PASSWORD, PASSWORD, "Студент", ADDRESS)
    auth = AuthWindow(db)
    auth.show_reset()
    page = auth.reset_form
    page.email.setText(ADDRESS)
    page.send_button.click()
    wait(page)
    challenge = page.challenge
    assert challenge
    page.back.click()
    assert not page.challenge and auth.pages.currentWidget() is auth.login_page
    with pytest.raises(cloud_service.CloudError):
        cloud_service.finish_reset(db, ADDRESS, challenge, "123456", PASSWORD, PASSWORD)
    assert len(exchange) == 1


def test_pg_activate_existing_profile_then_change_email(app, planner_factory, exchange):
    from main import MainWindow
    from planner import AccessError

    db = planner_factory()
    db.register("test", PASSWORD, PASSWORD, "Студент", ADDRESS)
    window = MainWindow(db)
    login(window, "test", PASSWORD)
    assert not cloud_service.connected()
    window.tasks.open_profile()
    page = window.tasks.pages.currentWidget()
    page.activate.click()
    wait(page)
    enter_code(page)
    assert cloud_service.connected()
    new_address = "changed@example.org"
    page.edit.click()
    page.email.setText(new_address)
    page.save.click()
    wait(page)
    assert db.current_user()["email"] == ADDRESS
    enter_code(page)
    assert db.current_user()["email"] == new_address
    assert cloud_service.connected() and exchange[-1]["email"] == new_address
    window.tasks.logout()
    with pytest.raises(AccessError):
        db.login(ADDRESS, PASSWORD)
    login(window, new_address, PASSWORD)
    assert window.tasks is not None and not cloud_service.connected()
    window.close()


def test_unknown_local_account_does_not_request_an_email(app, planner_factory, exchange):
    db = planner_factory()
    db.register("other", PASSWORD, PASSWORD, "Студент", "other@example.org")
    auth = AuthWindow(db)
    auth.show_reset()
    page = auth.reset_form
    page.email.setText(ADDRESS)
    page.send_button.click()
    wait(page)
    assert not exchange
    assert "на этом компьютере" in page.message.text()
    auth.close()
