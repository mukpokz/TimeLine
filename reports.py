import csv
from datetime import datetime
import html
import json
from pathlib import Path
import tempfile

from PySide6.QtGui import QTextDocument,QPageSize
from PySide6.QtPrintSupport import QPrinter

from ai_planning import format_recommendation
from ai_service import AIError


def session_text(record):
    try:
        return format_recommendation(record["result"], record["snapshot"])
    except (AIError, KeyError, ValueError, IndexError, AttributeError, TypeError):
        raise ValueError("Не удалось прочитать сохранённый план. Выберите другой план или текущие задачи.") from None


def make_report(planner,analysis_id=None):
    user=planner.current_user()
    payload={"name":user["full_name"] or user["username"],"date":datetime.now().strftime("%d.%m.%Y %H:%M"),
             "tasks":planner.list_tasks(),"analysis":None}
    if analysis_id is not None:
        payload["analysis"]=planner.get_analysis(analysis_id)
    return payload


def report_text(payload):
    lines=["TimeLine · Учебные задачи",payload["name"],payload["date"],""]
    for task in payload["tasks"]:
        lines.append(task["title"])
        lines.append(task["subject"]+" · Срок "+task["due_date"]+" · "+task["status"])
        if task["description"]:
            lines.append(task["description"])
        if task["ai_plan"]:
            lines.extend(["План выполнения",task["ai_plan"]])
        lines.append("")
    if not payload["tasks"]:
        lines.append("Учебные задачи пока не добавлены.")
    if payload["analysis"]:
        record=payload["analysis"]
        lines.extend(["План учебной сессии",session_text(record)])
    return "\n".join(lines)


def report_html(payload):
    parts=["<html><body style='font-family:Arial;font-size:11pt;color:#242424'>",
           "<p style='color:#514D46'>TimeLine</p>",
           "<h1 style='font-size:20pt'>Учебные задачи</h1>",
           "<p>"+html.escape(payload["name"])+" · "+html.escape(payload["date"])+"</p>"]
    for task in payload["tasks"]:
        parts.append("<hr><h2 style='font-size:13pt'>"+html.escape(task["title"])+"</h2>")
        deadline=datetime.strptime(task["due_date"],"%Y-%m-%d").strftime("%d.%m.%Y")
        details=f"{task['subject']} · Срок {deadline} · {task['status']}"
        parts.append("<p style='color:#514D46'>"+html.escape(details)+"</p>")
        if task["description"]:
            parts.append("<p>"+html.escape(task["description"]).replace("\n","<br>")+"</p>")
        if task["ai_plan"]:
            parts.append("<p><b>План выполнения</b><br>"+html.escape(task["ai_plan"]).replace("\n","<br>")+"</p>")
    if not payload["tasks"]:
        parts.append("<p>Учебные задачи пока не добавлены.</p>")
    if payload["analysis"]:
        record=payload["analysis"]
        plan=session_text(record)
        parts.append("<hr><h2>План учебной сессии</h2><p>"+html.escape(plan).replace("\n","<br>")+"</p>")
    return "".join(parts)+"</body></html>"


def export_report(payload,destination,format_name):
    if format_name not in ("pdf", "json", "csv", "txt"):
        raise ValueError("Неизвестный формат отчёта.")
    target=Path(destination)
    handle=tempfile.NamedTemporaryFile(dir=target.parent,prefix=".timeline-",suffix="."+format_name,delete=False)
    temporary=Path(handle.name)
    handle.close()
    try:
        if format_name=="pdf":
            doc=QTextDocument()
            doc.setHtml(report_html(payload))
            printer=QPrinter(QPrinter.PrinterMode.HighResolution)
            printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
            printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
            printer.setOutputFileName(str(temporary))
            doc.print_(printer)
            if not temporary.read_bytes().startswith(b"%PDF-"):
                raise OSError("Не удалось сформировать PDF.")
        elif format_name=="json":
            temporary.write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding="utf-8")
        elif format_name=="csv":
            with temporary.open("w",encoding="utf-8-sig",newline="") as stream:
                writer=csv.writer(stream)
                writer.writerow(["Задача","Предмет","Описание","Срок","Статус","Важность","Сложность","План выполнения"])
                for task in payload["tasks"]:
                    values=[task[key] for key in ("title","subject","description","due_date","status","importance","difficulty","ai_plan")]
                    writer.writerow(["'"+v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@")) else v for v in values])
                if payload["analysis"]:
                    writer.writerow(["План учебной сессии","","","","","","",session_text(payload["analysis"])])
        else:
            temporary.write_text(report_text(payload),encoding="utf-8")
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return target
