from html import escape


def letter(title, content, footer):
    return f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)}</title></head>
<body style="margin:0;background:#eeeae3;color:#292929;font:16px/1.5 Arial,Helvetica,sans-serif">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" bgcolor="#eeeae3">
<tr><td align="center" style="padding:24px 10px">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" bgcolor="#fffcf7"
 style="max-width:520px;border-radius:16px;border:1px solid #dfd9cf;text-align:left">
<tr><td bgcolor="#292929" style="padding:16px 22px;border-radius:15px 15px 0 0;color:#fffcf7">
<b style="border-left:4px solid #f6cf84;padding-left:10px;font-size:21px">TimeLine</b></td></tr>
<tr><td style="padding:24px 22px;font:16px/1.5 Arial,Helvetica,sans-serif;color:#403e3a">
<h1 style="font-size:24px;line-height:1.25;color:#242424;margin:0 0 12px">{escape(title)}</h1>
{content}
<p style="border-top:1px solid #dfd9cf;padding-top:16px;margin:20px 0 0;font-size:14px;color:#625e57;overflow-wrap:anywhere">{escape(footer)}</p>
</td></tr></table></td></tr></table></body></html>"""


def recovery(code):
    title = "Сброс пароля"
    intro = "Введите код в TimeLine и задайте новый пароль."
    info = "Код действует 10 минут."
    footer = "Никому не сообщайте код. Если вы не запрашивали сброс пароля, проигнорируйте это письмо."
    body = f"""{intro}
    <div style="background:#f2ede4;border-radius:10px;text-align:center;padding:15px 0;margin:18px 0;
    font:700 30px/1.3 monospace;letter-spacing:4px;color:#242424">{escape(code)}</div>{info}"""
    return ("Код для сброса пароля TimeLine", "\n\n".join([intro, code, info, footer]),
            letter(title, body, footer))


def confirmation():
    title = "Почта работает!"
    intro = "Тестовое письмо дошло. Теперь можно отправлять отчёты прямо из TimeLine."
    tip = "Откройте «Отчёты», выберите «PDF по почте» и укажите адрес получателя."
    footer = "Удачи в учёбе! Пусть в списке будет побольше выполненных задач."
    body = f"""{intro}
    <div style="padding:18px 20px;margin-top:20px;background:#e5efe6;border-radius:12px;color:#214d32">
    <b>Как отправить первый отчёт</b><br>{tip}</div>"""
    return ("TimeLine · Почта работает", f"{intro}\n\n{tip}\n\n{footer}",
            letter(title, body, footer))


def report(payload):
    tasks = payload["tasks"]
    total = len(tasks)
    done = sum(task["status"] == "Выполнена" for task in tasks)
    percent = round(100 * done / total) if total else 0
    title = "Учебный отчёт готов"
    if payload["analysis"]:
        intro = "В PDF вы найдёте задачи, сроки и план учебной сессии."
    else:
        intro = "В PDF вы найдёте задачи, сроки и отметки о выполнении."
    if not total:
        intro = "На момент подготовки отчёта в списке ещё не было задач."
    info = f"Выполнено {done} из {total} · {percent}%" if total else "Задач пока нет"
    footer = "Дата отчёта · " + payload["date"]
    body = f"""{intro}
    <p style="padding:16px;margin:18px 0;background:#f2ede4;border-radius:10px;color:#285b3c">
    <b>{info}</b></p>Вложение: <b>TimeLine.pdf</b>"""
    return ("TimeLine · Отчёт по учебным задачам", f"{intro}\n\n{info}\nTimeLine.pdf\n\n{footer}",
            letter(title, body, footer))
