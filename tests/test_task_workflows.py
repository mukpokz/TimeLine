import base64
from io import BytesIO
import json
from zipfile import ZipFile

import httpx
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog, QLabel, QMessageBox

from ai_service import generate_plan
from attachments import AttachmentError, DOCX_MIME, read_attachment
from planner import AccessError, ValidationError
from test_ai import use_transport
from ui_tasks import TaskDetailDialog, TaskFormDialog, TaskWindow


@pytest.fixture
def account(planner_factory):
    planner = planner_factory()
    planner.register("student", "Timeline123!", "Timeline123!")
    planner.login("student", "Timeline123!")
    return planner


def test_form_attachments_persist_and_are_private(account, planner_factory, app, tmp_path, monkeypatch):
    source = tmp_path / "задание.txt"
    source.write_text("Построй график по трём точкам", encoding="utf-8")
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *args: ([str(source)], ""))
    form = TaskFormDialog(account)
    form.add_attachments()
    assert form.files.item(0).text() == source.name
    form.title.setText("График")
    form.subject.setText("Математика")
    form.save()
    number = form.task_id
    source.unlink()
    expected = (source.name, "text/plain", "Построй график по трём точкам".encode())
    assert account.get_task_attachments(number) == [expected]
    second = planner_factory()
    second.register("another", "Timeline123!", "Timeline123!")
    second.login("another", "Timeline123!")
    with pytest.raises(AccessError):
        second.get_task_attachments(number)

    detail = TaskDetailDialog(account, number)
    copied = tmp_path / "copy.txt"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(copied), ""))
    detail.save_attachment()
    assert copied.read_bytes() == expected[2]
    edit = TaskFormDialog(account, number)
    edit.files.setCurrentRow(0)
    edit.remove_attachment()
    edit.save()
    assert account.get_task_attachments(number) == []


def test_invalid_attachment_does_not_create_task(account, tmp_path):
    wrong = tmp_path / "image.png"
    wrong.write_bytes(b"This is plain text.")
    with pytest.raises(AttachmentError):
        read_attachment(wrong)
    with pytest.raises(ValidationError):
        account.add_task("Задание", "БД", "", "2026-12-12",
                         attachments=[(wrong.name, "image/png", wrong.read_bytes())])
    assert account.list_tasks() == []


def test_attachment_text_and_image_reach_gemini(monkeypatch):
    image = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jDbgAAAAASUVORK5CYII=")
    document = BytesIO()
    with ZipFile(document, "w") as package:
        package.writestr("word/document.xml", """<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
        <w:body><w:p><w:r><w:t>Пять слайдов и таблица</w:t></w:r></w:p></w:body></w:document>""")

    def handler(request):
        parts = json.loads(request.content)["contents"][0]["parts"]
        assert any("Пять слайдов и таблица" in part.get("text", "") for part in parts)
        inline = next(part["inlineData"] for part in parts if "inlineData" in part)
        assert inline["mime_type"] == "image/png" and base64.urlsafe_b64decode(inline["data"]) == image
        return httpx.Response(200, json={"candidates": [{"content": {"role": "model", "parts": [
            {"text": "1. Сделать пять слайдов\n2. Построить таблицу\n3. Проверить результат"},
        ]}, "finishReason": "STOP"}]})

    use_transport(monkeypatch, handler)
    response = generate_plan("Доклад", "Опишите факторы", [
        ("правила.docx", DOCX_MIME, document.getvalue()),
        ("образец.png", "image/png", image),
    ])
    assert "пять слайдов" in response


def test_batch_operations_are_atomic_and_owner_scoped(account, planner_factory):
    own = account.add_task("Своя", "БД", "", "2026-12-12", attachments=[("a.txt", "text/plain", b"a")])
    other = planner_factory()
    other.register("another", "Timeline123!", "Timeline123!")
    other.login("another", "Timeline123!")
    foreign = other.add_task("Чужая", "БД", "", "2026-12-12")
    with pytest.raises(AccessError):
        account.set_task_statuses([own, foreign], "Выполнена")
    with pytest.raises(AccessError):
        account.delete_tasks([own, foreign])
    assert account.get_task(own)["status"] == "Новая"
    account.delete_tasks([own, own])
    with account.connection() as db:
        assert not db.execute("SELECT 1 FROM task_attachments WHERE task_id=%s", (own,)).fetchone()
    assert other.get_task(foreign)["status"] == "Новая"


def test_batch_clicks_complete_and_delete_selected_tasks(account, app, monkeypatch):
    ids = [account.add_task(f"Задача {n}", "БД", "", "2026-12-12") for n in range(3)]
    window = TaskWindow(account)
    window.resize(1200, 740)
    window.show()
    window.select_button.click()
    app.processEvents()

    def click_row(row):
        index = window.table.model().index(row, 0)
        point = window.table.visualRect(index).center()
        QTest.mouseClick(window.table.viewport(), Qt.MouseButton.LeftButton, pos=point)

    click_row(0)
    click_row(1)
    assert sorted(window.selected_ids()) == ids[:2]
    window.done_button.click()
    assert [task["status"] for task in account.list_tasks()] == ["Выполнена", "Выполнена", "Новая"]
    click_row(0)
    click_row(1)
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
    window.delete_button.click()
    assert len(account.list_tasks()) == 3
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    window.delete_button.click()
    assert [task["id"] for task in account.list_tasks()] == ids[2:]
    window.close()


def test_plan_hint_fits_the_main_window(account, app):
    account.add_task("Доклад", "БД", "", "2026-12-12")
    window = TaskWindow(account)
    window.resize(1050, 680)
    window.show()
    window.table.selectRow(0)
    window.open_selected()
    app.processEvents()
    detail = window.pages.currentWidget()
    hint = next(widget for widget in detail.findChildren(QLabel) if widget.text().startswith("План можно"))
    assert hint.fontMetrics().horizontalAdvance(hint.text()) <= hint.contentsRect().width()
    window.close()


def test_wrapped_task_title_keeps_description_below_it(account, app):
    title = "Подготовить презентацию по зарубежным распределённым базам данных"
    task_id = account.add_task(title, "Базы данных", "Сделать семь слайдов", "2026-12-12")
    account.save_plan(task_id, "Проверить требования")
    window = TaskWindow(account)
    window.resize(1050, 680)
    window.show()
    app.processEvents()
    cell = window.table.cellWidget(0, 0)
    title_label = cell.findChild(QLabel, "taskTitle")
    description = cell.findChild(QLabel, "small")
    assert "\n" in title_label.text()
    assert title_label.height() >= title_label.fontMetrics().height() + title_label.fontMetrics().lineSpacing()
    assert description.geometry().top() - title_label.geometry().bottom() >= 7
    assert title in window.table.item(0, 0).toolTip()
    window.close()
