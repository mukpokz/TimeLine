from datetime import date, datetime, timezone

from ai_planning import generate_recommendation
from ai_service import AIError, active_model
from decisions import rank_tasks
from demo_cases import ai_test_cases


def run_three_cases():
    today = date.today()
    records = []
    for case in ai_test_cases(today):
        ranked = rank_tasks(case["tasks"], today=today)
        snapshot = {"date": today.isoformat(), "available_minutes": case["minutes"],
                    "weights": [50, 30, 20], "tasks": ranked}
        record = {"case": case["name"], "snapshot": snapshot, "model": active_model(),
                  "timestamp_utc": datetime.now(timezone.utc).isoformat(), "passed": False}
        try:
            result = generate_recommendation(snapshot)
            record["result"] = result
            record["passed"] = True
        except AIError as error:
            record["error"] = str(error)
        records.append(record)
    return records
