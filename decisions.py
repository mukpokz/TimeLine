from datetime import date


DEFAULT_WEIGHTS = (50, 30, 20)


def urgency_score(deadline, today=None):
    if today is None:
        today = date.today()
    days = (date.fromisoformat(deadline) - today).days
    if days <= 1:
        return 5
    if days <= 3:
        return 4
    if days <= 7:
        return 3
    if days <= 14:
        return 2
    return 1


def validate_weights(weights):
    if len(weights) != 3:
        raise ValueError("Нужно указать три веса критериев.")
    for value in weights:
        if type(value) is not int or value < 0 or value > 100:
            raise ValueError("Веса должны быть целыми числами от 0 до 100.")
    if sum(weights) != 100:
        raise ValueError("Сумма весов должна быть равна 100%.")


def rank_tasks(tasks, weights=DEFAULT_WEIGHTS, today=None):
    validate_weights(weights)
    if today is None:
        today = date.today()
    result = []
    for task in tasks:
        if task["status"] == "Выполнена":
            continue
        importance = task.get("importance", 3)
        difficulty = task.get("difficulty", 3)
        for value in (importance, difficulty):
            if type(value) is not int or value < 1 or value > 5:
                raise ValueError("Важность и сложность должны быть числами от 1 до 5.")
        urgency = urgency_score(task["due_date"], today)
        scores = (urgency, importance, difficulty)
        contributions = [weight * score / 5 for weight, score in zip(weights, scores)]
        result.append(dict(task, urgency=urgency, importance=importance, difficulty=difficulty,
                           contributions=contributions, score=round(sum(contributions), 2),
                           days_left=(date.fromisoformat(task["due_date"]) - today).days))

    def priority_order(task):
        return -task["score"], task["due_date"], task["id"]

    result.sort(key=priority_order)
    return result


def explain_best(ranked, weights=DEFAULT_WEIGHTS):
    if not ranked:
        return "Нет незавершённых задач для сравнения."
    best = ranked[0]
    parts = best["contributions"]
    return (
        "Первой рекомендуем начать задачу «" + best["title"] + "». "
        "Её рейтинг: " + str(best["score"]) + " из 100. "
        "Вклад срочности: " + str(parts[0]) + ", важности: " + str(parts[1])
        + ", сложности: " + str(parts[2]) + ". "
        "Веса критериев: " + str(weights[0]) + "%, " + str(weights[1]) + "% и "
        + str(weights[2]) + "%. При равных баллах выше стоит ближайший срок, затем меньший ID."
    )
