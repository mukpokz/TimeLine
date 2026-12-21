import csv
import json
import smtplib

import pytest

import mail_service
from planner import Planner,ValidationError,AccessError
from reports import make_report,export_report
from ui_auth import AuthWindow
from ui_tasks import TaskWindow


PASSWORD="Учеба2026!"
NEW="Другой2026!"


@pytest.fixture
def member(planner_factory):
    service=planner_factory()
    service.register("student",PASSWORD,PASSWORD,"Масуд","student@example.com")
    service.login("student",PASSWORD)
    return service


def test_profile_and_email_uniqueness_survive_reconnect(member):
    member.register("other",PASSWORD,PASSWORD,"Другой","other@example.com")
    with pytest.raises(ValidationError):
        member.update_profile("Изменение","OTHER@example.com")
    assert member.current_user()["full_name"]=="Масуд"
    member.update_profile("Даурен","New@example.com")
    second=Planner(member.dsn,member.schema)
    second.login("new@EXAMPLE.COM",PASSWORD)
    assert second.current_user()["full_name"]=="Даурен"
    with pytest.raises(ValidationError):
        second.register("third",PASSWORD,PASSWORD,"Третий","new@example.com")


def test_password_change_revokes_other_session_but_preserves_current(member):
    other=Planner(member.dsn,member.schema)
    other.login("student",PASSWORD)
    with pytest.raises(ValidationError,match="Старый"):
        member.change_password("wrong",NEW,NEW)
    member.change_password(PASSWORD,NEW,NEW)
    assert member.current_user()["username"]=="student"
    with pytest.raises(AccessError):
        other.list_tasks()
    with pytest.raises(AccessError):
        other.login("student",PASSWORD)
    other.login("student",NEW)


def test_reset_is_hashed_single_use_and_revokes_session(member):
    record=member.create_reset("STUDENT@example.com")
    assert len(record["code"])==6 and record["code"].isdigit()
    with member.connection() as db:
        saved=db.execute("SELECT * FROM password_resets WHERE id=%s",(record["id"],)).fetchone()
    assert saved["code_hash"]!=record["code"]
    with pytest.raises(ValidationError,match="минуту"):
        member.create_reset("student@example.com")
    member.reset_password("student@example.com",record["code"],NEW,NEW)
    with pytest.raises(AccessError):
        member.current_user()
    with pytest.raises(ValidationError,match="недействителен"):
        member.reset_password("student@example.com",record["code"],PASSWORD,PASSWORD)
    member.login("student",NEW)
    assert member.list_history(kind="Аккаунт")[0]["action"]=="Пароль восстановлен"


def test_reset_failure_count_is_committed_and_caps_attempts(member):
    record=member.create_reset("student@example.com")
    wrong="000000" if record["code"]!="000000" else "111111"
    for attempt in range(5):
        with pytest.raises(ValidationError,match="Неверный"):
            member.reset_password("student@example.com",wrong,NEW,NEW)
        with member.connection() as db:
            count=db.execute("SELECT attempts FROM password_resets WHERE id=%s",(record["id"],)).fetchone()["attempts"]
        assert count==attempt+1
    with pytest.raises(ValidationError,match="недействителен"):
        member.reset_password("student@example.com",record["code"],NEW,NEW)
    member.login("student",PASSWORD)


def test_expired_reset_and_unknown_email(member):
    assert member.create_reset("unknown@example.com") is None
    record=member.create_reset("student@example.com")
    with member.connection() as db:
        db.execute("UPDATE password_resets SET expires_at=CURRENT_TIMESTAMP-INTERVAL '1 minute' WHERE id=%s",(record["id"],))
    with pytest.raises(ValidationError,match="недействителен"):
        member.reset_password("student@example.com",record["code"],NEW,NEW)


def test_failed_mail_invalidates_reset(member,monkeypatch):
    def fail(*args):
        raise mail_service.MailError("Нет подключения")
    monkeypatch.setattr(mail_service,"send_mail",fail)
    with pytest.raises(mail_service.MailError):
        mail_service.send_reset(member,"student@example.com")
    with member.connection() as db:
        assert db.execute("SELECT used FROM password_resets").fetchone()["used"]


def test_history_and_reports_are_scoped_to_current_user(member,app,tmp_path):
    number=member.add_task("=Опасная формула","Python","<script>текст</script>","2026-12-01")
    member.save_plan(number,"Шаг один")
    assert member.list_history(search="ФОРМУЛА",kind="Задачи")[0]["action"]=="Создана задача"
    payload=make_report(member)
    for extension in ("pdf","csv","json","txt"):
        path=export_report(payload,tmp_path/("отчёт."+extension),extension)
        assert path.stat().st_size>10
    assert (tmp_path/"отчёт.pdf").read_bytes().startswith(b"%PDF-")
    assert json.loads((tmp_path/"отчёт.json").read_text())["tasks"][0]["ai_plan"]=="Шаг один"
    with (tmp_path/"отчёт.csv").open(encoding="utf-8-sig",newline="") as stream:
        assert list(csv.reader(stream))[1][0].startswith("'=")
    member.register("second",PASSWORD,PASSWORD,"Второй","second@example.com")
    member.login("second",PASSWORD)
    assert make_report(member)["tasks"]==[] and member.list_history()==[]


def test_smtp_transport_attaches_pdf_and_masks_auth_error(monkeypatch):
    sent=[]
    class Server:
        def __init__(self,host,port,**kwargs):
            assert host=="smtp.gmail.com" and port==465
            assert kwargs["timeout"]==20 and kwargs["context"].check_hostname
        def __enter__(self):
            return self
        def __exit__(self,*args):
            return False
        def login(self,email,password):
            assert email=="sender@example.com" and password=="secret"
        def send_message(self,message):
            sent.append(message)
            return {}
    monkeypatch.setattr(smtplib,"SMTP_SSL",Server)
    config={"host":"smtp.gmail.com","port":465,"email":"sender@example.com","password":"secret"}
    mail_service.send_mail("student@example.com","Отчёт","Содержимое",("отчёт.pdf",b"%PDF-test"),config)
    assert list(sent[0].iter_attachments())[0].get_payload(decode=True)==b"%PDF-test"
    def reject(*args,**kwargs):
        raise smtplib.SMTPAuthenticationError(535,b"secret")
    monkeypatch.setattr(smtplib,"SMTP_SSL",reject)
    with pytest.raises(mail_service.MailError,match="отклонил") as error:
        mail_service.send_mail("student@example.com","Отчёт","Текст",config=config)
    assert "secret" not in str(error.value)


def test_gmail_password_normalizes_unicode_spaces(monkeypatch):
    monkeypatch.setattr(mail_service,"settings",dict(mail_service.settings))
    mail_service.configure("sender@example.com","abcd\u00a0efgh\u202fijkl mnop")
    assert mail_service.settings["password"]=="abcdefghijklmnop"
    with pytest.raises(mail_service.MailError,match="латинские"):
        mail_service.configure("sender@example.com","Пароль2026!")


def test_registration_and_every_section_stay_in_one_window(member,app):
    auth=AuthWindow(member)
    auth.resize(1280,800)
    auth.show()
    auth.register()
    app.processEvents()
    assert not auth.registration.isWindow()
    assert auth.pages.currentWidget() is auth.register_page
    fields=(auth.registration.email,auth.registration.password,auth.registration.confirm)
    for field in fields:
        assert field.height()>=44
    window=TaskWindow(member)
    window.resize(1280,800)
    window.show()
    for action in (window.open_profile,window.open_stats,window.open_history,window.open_reports,window.open_mail):
        action()
        app.processEvents()
        assert not window.pages.currentWidget().isWindow()
    window.close()
    auth.close()


def test_password_change_after_editing_display_name(member, app):
    from ui_auth import AuthWindow
    from ui_profile import ProfilePage

    login = "demo_student"
    member.register(login, PASSWORD, PASSWORD)
    member.login(login, PASSWORD)
    profile = ProfilePage(member)
    profile.enable_edit()
    profile.name.setText("student_new_display")
    profile.save_profile()
    profile.current.setText(PASSWORD)
    profile.password.setText("TimeLine2026$")
    profile.confirm.setText("TimeLine2026$")
    profile.change_button.click()
    assert login in profile.password_message.text()
    assert member.current_user()["role"] == "user"

    auth = AuthWindow(Planner(member.dsn, member.schema))
    auth.username.setText("student_new_display")
    auth.password.setText("TimeLine2026$")
    auth.login()
    assert auth.error.text() == "Неверный логин или пароль."
    auth.username.setText(login)
    auth.login()
    assert auth.planner.current_user()["username"] == login
