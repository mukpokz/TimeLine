from pathlib import Path
import json
import os
import subprocess
import sys

root = Path(__file__).resolve().parents[1]


def prepare_database(config_file):
    if os.environ.get("TIMELINE_DSN") or not config_file.exists():
        return
    try:
        config = json.loads(config_file.read_text(encoding="utf-8"))
        if not isinstance(config, dict) or not isinstance(config.get("dsn"), str) or not config["dsn"].strip():
            raise ValueError
        control = config.get("pg_ctl")
        data = config.get("pgdata")
        if not control and not data:
            return
        if not all(isinstance(value, str) and value.strip() for value in (control, data)):
            raise ValueError
    except (OSError, ValueError):
        raise RuntimeError("Проверьте параметры dsn и пути PostgreSQL в data/connection.json.") from None
    try:
        status = subprocess.run([control, "status", "-D", data], capture_output=True, timeout=10)
        if status.returncode:
            log = str(Path(data).parent / "postgres.log")
            subprocess.run([control, "start", "-D", data, "-l", log, "-w", "-t", "25"],
                           capture_output=True, timeout=35, check=True)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise RuntimeError("Не удалось запустить PostgreSQL. Проверьте пути pg_ctl и pgdata, а также журнал postgres.log.") from None


def main():
    try:
        prepare_database(root / "data/connection.json")
        if "--demo" in sys.argv[1:]:
            result = subprocess.run([sys.executable, str(root / "tools/prepare_demo.py")], capture_output=True)
            if result.returncode:
                raise RuntimeError("Не удалось подготовить примеры. Проверьте настройки подключения и права пользователя PostgreSQL.")
    except RuntimeError as error:
        from PySide6.QtWidgets import QApplication, QMessageBox
        app = QApplication(sys.argv[:1])
        QMessageBox.critical(None, "Запуск TimeLine", str(error))
        return 1
    os.execv(sys.executable, [sys.executable, str(root / "main.py")])


if __name__ == "__main__":
    sys.exit(main())
