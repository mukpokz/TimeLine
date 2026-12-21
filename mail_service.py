from email.message import EmailMessage
from email.utils import formataddr
import json
import os
import smtplib
import ssl

import certifi
from keyring.errors import KeyringError, PasswordDeleteError

import ai_settings
import mail_templates
from validation import valid_email


class MailError(RuntimeError):
    pass


settings = {
    "host": os.environ.get("SMTP_HOST", "smtp.gmail.com"),
    "port": os.environ.get("SMTP_PORT", "465"),
}
vault_errors = (KeyringError, ImportError, OSError, RuntimeError, ValueError)


def clear_sender():
    settings.update(email=os.environ.get("SMTP_USER", ""), password=os.environ.get("SMTP_PASSWORD", ""),
                    profile=None, remembered=False)


clear_sender()


def saved_sender(profile):
    if not profile:
        return {}
    try:
        raw = ai_settings.connection_vault().get_password("TimeLine.Gmail", profile)
        entry = json.loads(raw) if raw else {}
        if isinstance(entry, dict) and valid_email(entry.get("email")):
            password = entry.get("password")
            if isinstance(password, str) and password and password.isascii():
                return {"email": entry["email"], "password": password}
    except vault_errors:
        pass
    return {}


def restore_sender(profile):
    clear_sender()
    settings["profile"] = profile
    account = saved_sender(profile)
    if account:
        settings.update(account, remembered=True)


def forget_sender():
    profile = settings.get("profile")
    if profile and settings.get("remembered"):
        try:
            ai_settings.connection_vault().delete_password("TimeLine.Gmail", profile)
        except PasswordDeleteError:
            if saved_sender(profile):
                raise MailError("Не удалось удалить пароль Gmail с устройства.") from None
        except vault_errors:
            raise MailError("Не удалось удалить пароль. Проверьте доступ к хранилищу устройства.") from None
    clear_sender()
    settings["profile"] = profile


def smtp_port(value):
    try:
        port = int(value)
    except (TypeError, ValueError):
        port = 0
    if not 1 <= port <= 65535:
        raise MailError("Проверьте SMTP_PORT. Допустим порт от 1 до 65535. Для Gmail используется 465.")
    return port


def configure(email, password, remember=False):
    email=email.strip()
    if not valid_email(email):
        raise MailError("Введите Gmail-адрес отправителя.")
    if not email.isascii():
        raise MailError("Укажите адрес Gmail латинскими буквами.")
    password="".join(password.split())
    if not password and email == settings["email"]:
        password=settings["password"]
    if not password:
        raise MailError("Введите пароль приложения Google.")
    if not password.isascii():
        raise MailError("Пароль приложения Google содержит только латинские буквы. Скопируйте его ещё раз.")
    if settings["host"] == "smtp.gmail.com" and len(password) != 16:
        raise MailError("В пароле приложения Google должно быть 16 символов без пробелов.")
    smtp_port(settings["port"])
    profile = settings.get("profile")
    if remember and profile:
        data = json.dumps({"email": email, "password": password})
        try:
            ai_settings.connection_vault().set_password("TimeLine.Gmail", profile, data)
        except vault_errors:
            if settings.get("remembered"):
                raise MailError("Не удалось обновить сохранённую почту. Проверьте доступ к хранилищу.") from None
            settings.update(email=email, password=password)
            raise MailError("Хранилище недоступно. Почта настроена только до выхода из аккаунта.") from None
        settings["remembered"] = True
    elif settings.get("remembered"):
        forget_sender()
    settings.update(email=email, password=password)


def send_mail(recipient, subject, text, attachment=None, config=None, html=None):
    options = dict(config or settings)
    port = smtp_port(options["port"])
    options["password"]="".join(options["password"].split())
    if not valid_email(recipient):
        raise MailError("Введите корректный адрес получателя.")
    if not valid_email(options["email"]) or not options["email"].isascii() or not options["password"]:
        raise MailError("Заполните почту и пароль приложения Google в настройках.")
    message=EmailMessage()
    message["From"]=formataddr(("TimeLine", options["email"]))
    message["To"]=recipient.strip()
    message["Subject"]=subject
    message.set_content(text)
    if html:
        message.add_alternative(html, subtype="html")
    if attachment:
        name, data = attachment
        message.add_attachment(data,maintype="application",subtype="pdf",filename=name)
    try:
        context=ssl.create_default_context(cafile=certifi.where())
        with smtplib.SMTP_SSL(options["host"],port,timeout=20,context=context) as server:
            server.login(options["email"],options["password"])
            rejected=server.send_message(message)
            if rejected:
                raise MailError("Сервер отклонил адрес получателя.")
    except smtplib.SMTPRecipientsRefused:
        raise MailError("Сервер отклонил адрес получателя. Проверьте адрес почты.") from None
    except smtplib.SMTPAuthenticationError:
        raise MailError("Gmail отклонил вход. Проверьте адрес и пароль приложения Google.") from None
    except UnicodeError:
        raise MailError("Проверьте адрес отправителя и пароль приложения Google. В них не должно быть посторонних символов.") from None
    except (smtplib.SMTPException,OSError):
        raise MailError("Не удалось отправить письмо. Проверьте интернет и настройки Gmail.") from None


def send_reset(planner,email):
    record=planner.create_reset(email)
    if record:
        try:
            options = dict(settings)
            if not options["password"]:
                options.update(saved_sender(record.get("mail_profile")))
            elif options.get("profile") or options["email"] != os.environ.get("SMTP_USER"):
                if options["email"].casefold() != record["email"].casefold():
                    raise MailError("Для разовой отправки кода укажите почту своего аккаунта TimeLine.")
            subject, text, html = mail_templates.recovery(record["code"])
            send_mail(record["email"], subject, text, None, options, html)
        except MailError:
            planner.cancel_reset(record["id"])
            raise
    return "Если адрес зарегистрирован, код отправлен. Проверьте почту."
