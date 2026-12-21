import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import threading
import time
import pytest
from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from ai_settings import set_api_key
from ui_analysis import AnalysisDialog

def test_analysis_ranking_async_save_and_history(planner_factory, app):
    planner = planner_factory()
    planner.register('student', 'Учеба2026!', 'Учеба2026!')
    planner.login('student', 'Учеба2026!')
    planner.add_task('Доклад', 'БД', 'Сделать 5 слайдов', '2026-11-11', 'Новая', 5, 4)
    release = threading.Event()
    def generate(snapshot):
        release.wait(2)
        task_id = snapshot['tasks'][0]['id']
        return {'recommended_task_id': task_id, 'reason': 'Максимальный рейтинг',
                'steps': [{'task_id': task_id, 'minutes': 20, 'action': 'Составить структуру'}],
                'warnings': ['Оценка времени приблизительная'], 'total_minutes': 20}
    dialog = AnalysisDialog(planner, generator=generate)
    dialog.show()
    assert dialog.table.rowCount() == 1
    dialog.weight_boxes[0].setValue(40)
    assert not dialog.refresh()
    assert not dialog.generate_button.isEnabled()
    dialog.weight_boxes[0].setValue(50)
    assert dialog.refresh()
    set_api_key('test-key-for-mock-only')
    beats = []
    QTimer.singleShot(20, lambda: beats.append(True))
    dialog.start_request()
    dialog.reject()
    assert dialog.isVisible()
    QTest.qWait(40)
    assert beats
    assert planner.list_analyses() == []
    release.set()
    deadline = time.monotonic() + 3
    while dialog.worker is not None and time.monotonic() < deadline:
        QTest.qWait(10)
    assert dialog.worker is None
    assert 'Составить структуру' in dialog.plan.toPlainText()
    assert planner.list_analyses() == []
    dialog.save_result()
    assert len(planner.list_analyses()) == 1
    dialog.refresh()
    assert not dialog.plan.toPlainText()
    dialog.history.setCurrentIndex(1)
    dialog.load_history()
    assert 'Составить структуру' in dialog.plan.toPlainText()
    dialog.close()
    set_api_key('')

def test_archived_ai_results_open_without_request(tmp_path, app, monkeypatch):
    import json
    from datetime import date
    import ui_analysis
    from demo_cases import ai_test_cases
    from decisions import rank_tasks
    from ui_analysis import ValidationDialog
    def unexpected_call():
        raise AssertionError('Архив не должен обращаться к API')
    monkeypatch.setattr(ui_analysis, 'run_three_cases', unexpected_call)
    records = []
    for case in ai_test_cases(date(2026, 11, 10)):
        snapshot = {'date': '2026-11-10', 'available_minutes': case['minutes'], 'weights': [50, 30, 20],
                    'tasks': rank_tasks(case['tasks'], today=date(2026, 11, 10))}
        best = snapshot['tasks'][0]['id']
        records.append({'case': case['name'], 'snapshot': snapshot, 'passed': True, 'model': 'test-model',
                        'source_run': 1, 'result': {'recommended_task_id': best, 'reason': 'По рейтингу',
                        'steps': [{'task_id': best, 'minutes': 15, 'action': 'Начать работу'}],
                        'warnings': [], 'total_minutes': 15}})
    dialog = ValidationDialog()
    dialog.saved_path = tmp_path / 'summary.json'
    dialog.results_path = tmp_path / 'new_request.json'
    dialog.load_saved()
    assert 'не найдена' in dialog.message.text()
    dialog.saved_path.write_text(json.dumps(records, ensure_ascii=False))
    dialog.load_saved()
    assert 'Повторные запросы не отправлялись' in dialog.message.text()
    assert 'Короткая учебная сессия' in dialog.results.toPlainText()
    assert not dialog.results_path.exists()
    dialog.close()
