from datetime import date, timedelta


def ai_test_cases(today=None):
    if today is None:
        today = date.today()

    def item(number, title, subject, description, offset, importance, difficulty, status="Новая"):
        return {"id": number, "title": title, "subject": subject, "description": description,
                "due_date": (today + timedelta(days=offset)).isoformat(), "importance": importance,
                "difficulty": difficulty, "status": status, "ai_plan": ""}

    return [
        {"name": "Ближайший срок", "minutes": 45, "tasks": [
            item(1, "Подготовить доклад", "Базы данных", "Доклад на 5 минут о первичных ключах.", 1, 4, 3),
            item(2, "Написать SQL-запросы", "Базы данных", "Пять запросов с JOIN и GROUP BY.", 6, 5, 4),
            item(3, "Повторить производные", "Математика", "Правила и десять учебных примеров.", 10, 3, 2),
        ]},
        {"name": "Одинаковые сроки", "minutes": 90, "tasks": [
            item(1, "Оформить титульный лист", "Практика", "Проверить ФИО, группу и название работы.", 4, 2, 2),
            item(2, "Начать курсовой проект", "Python", "Продумать PostgreSQL и форму добавления записи.", 4, 5, 5),
            item(3, "Выучить термины", "Английский язык", "Двадцать терминов по компьютерным сетям.", 4, 3, 2),
        ]},
        {"name": "Короткая учебная сессия", "minutes": 30, "tasks": [
            item(1, "Сдать выполненный отчёт", "Практика", "Работа уже завершена.", -1, 5, 5, "Выполнена"),
            item(2, "Проверить конспект", "История", "Уточнить даты в готовом конспекте.", 2, 2, 2),
            item(3, "Начать лабораторную по сети", "Компьютерные сети", "Нарисовать схему и выбрать адреса подсетей.", 8, 5, 4),
        ]},
    ]
