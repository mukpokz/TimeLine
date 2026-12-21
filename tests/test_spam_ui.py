from unittest.mock import Mock

import pytest

import cloud_service
from ui_auth import RegisterPage, ResetPage
from ui_profile import ProfilePage


@pytest.mark.parametrize("page_type", [RegisterPage, ProfilePage, ResetPage])
def test_spam_hint_on_code_request(app, monkeypatch, page_type):
    monkeypatch.setattr(cloud_service, "enabled", lambda: True)
    db = Mock()
    db.current_user.return_value = dict(username="student", full_name="Студент",
                                        role="user", email="student@example.org")
    page = page_type(db)
    page.show()
    page.request_failed(cloud_service.ERRORS["mail"])
    assert not page.mail_hint.isVisible()
    page.email.setText("student@example.org")
    if page_type is ResetPage:
        page.code_sent("reset")
        assert "Если аккаунт найден" in page.message.text()
    else:
        page.verification.email = page.email.text()
        page.verification.sent("challenge")
    assert page.mail_hint.isVisible() and "«Спам»" in page.mail_hint.text()
    page.request_failed(cloud_service.ERRORS["cooldown"])
    assert page.mail_hint.isVisible()
    assert page.message.text() == cloud_service.ERRORS["cooldown"]
    if page_type is ResetPage:
        page.email.clear()
    else:
        page.verification.cancel.click()
    assert not page.mail_hint.isVisible()
