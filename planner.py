from contextlib import contextmanager
from datetime import date
from pathlib import Path
import hashlib
import hmac
import json
import os
import secrets
import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from attachments import AttachmentError, check_attachments
from validation import valid_email


DATA_FOLDER = Path(__file__).resolve().parent
STATUSES = ("Новая", "В работе", "Выполнена")
PASSWORD_RULES = (
    "Не менее 8 символов; заглавная и строчная буквы, цифра и специальный символ. "
    "Латиница и кириллица разрешены."
)


class ValidationError(ValueError):
    pass


class AccessError(PermissionError):
    pass


class StorageError(RuntimeError):
    pass


def database_dsn():
    configured = os.environ.get("TIMELINE_DSN")
    if configured:
        return configured
    path = DATA_FOLDER / "data/connection.json"
    if not path.exists():
        return "dbname=timeline host=localhost"
    try:
        dsn = json.loads(path.read_text(encoding="utf-8"))["dsn"]
    except (OSError, ValueError, TypeError, KeyError):
        raise StorageError("Не удалось прочитать настройки в data/connection.json.") from None
    if not isinstance(dsn, str) or not dsn.strip():
        raise StorageError("В data/connection.json нужна строка подключения dsn.")
    return dsn


def password_errors(password):
    errors = []
    if len(password) < 8:
        errors.append("не менее 8 символов")
    if len(password) > 128:
        errors.append("не более 128 символов")
    if not any(char.isupper() for char in password):
        errors.append("заглавная буква")
    if not any(char.islower() for char in password):
        errors.append("строчная буква")
    if not any(char.isdigit() for char in password):
        errors.append("цифра")
    if not any(not char.isalnum() and not char.isspace() for char in password):
        errors.append("специальный символ, например ! или #")
    return errors


def hash_password(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), 600_000).hex()


class Planner:
    def __init__(self, dsn=None, schema="public"):
        self.dsn = dsn or database_dsn()
        self.schema = schema
        self.user_id = None
        self.session_version = None
        try:
            schema_sql = (DATA_FOLDER / "database/schema.sql").read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            raise StorageError("Не удалось прочитать схему базы данных database/schema.sql.") from None
        with self.connection() as db:
            db.execute(schema_sql)
            tasks = db.execute("SELECT id, title FROM tasks WHERE title_key IS NULL").fetchall()
            for task in tasks:
                db.execute("UPDATE tasks SET title_key=%s WHERE id=%s", (task["title"].casefold(), task["id"]))

    @contextmanager
    def connection(self):
        try:
            with psycopg.connect(self.dsn, row_factory=dict_row, connect_timeout=4) as db:
                db.execute(sql.SQL("SET LOCAL search_path TO {}").format(sql.Identifier(self.schema)))
                yield db
        except psycopg.errors.UniqueViolation:
            raise
        except psycopg.Error as error:
            raise StorageError("Не удалось выполнить операцию в PostgreSQL. Проверьте подключение к базе.") from error

    def is_first_run(self):
        with self.connection() as db:
            return db.execute("SELECT COUNT(*) AS total FROM users").fetchone()["total"] == 0

    def register(self, username, password, confirmation, full_name="", email=""):
        username = username.strip()
        if not 3 <= len(username) <= 32 or not all(c.isalnum() or c in "_.-" for c in username):
            raise ValidationError("Логин: 3–32 символа, буквы, цифры, точка, дефис или подчёркивание.")
        salt, digest = self._new_password(password, confirmation, separator="; ")
        full_name = full_name.strip()
        email = email.strip()
        if email and not valid_email(email):
            raise ValidationError("Введите корректный адрес электронной почты.")
        if len(full_name) > 100:
            raise ValidationError("Имя должно содержать не более 100 символов.")
        try:
            with self.connection() as db:
                db.execute("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE")
                first = db.execute("SELECT COUNT(*) AS total FROM users").fetchone()["total"] == 0
                cursor = db.execute(
                    "INSERT INTO users(username, username_key, password_hash, salt, role, full_name, email, email_key) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
                    (username, username.casefold(), digest, salt, "admin" if first else "user", full_name or username, email, email.casefold() or None),
                )
                return cursor.fetchone()["id"]
        except psycopg.errors.UniqueViolation:
            raise ValidationError("Этот логин или адрес почты уже зарегистрирован.") from None

    def mail_profile(self, user_id):
        with self.connection() as db:
            row = db.execute("SELECT mail_profile::text FROM users WHERE id=%s", (user_id,)).fetchone()
            if row is None:
                raise AccessError("Аккаунт не найден.")
            return row["mail_profile"]

    def login(self, username, password):
        self.logout()
        if len(password) > 128:
            raise AccessError("Неверный логин или пароль.")
        with self.connection() as db:
            key = username.strip().casefold()
            user = db.execute("SELECT * FROM users WHERE username_key=%s OR email_key=%s", (key,key)).fetchone()
        if user is None or not hmac.compare_digest(hash_password(password, user["salt"]), user["password_hash"]):
            raise AccessError("Неверный логин или пароль.")
        if user["blocked"]:
            raise AccessError("Аккаунт заблокирован. Обратитесь к администратору.")
        self.user_id = user["id"]
        self.session_version = user["session_version"]
        return self.current_user()

    def logout(self):
        self.user_id = None
        self.session_version = None

    def _user(self, db, admin=False, edit=False):
        query = "SELECT id, username, full_name, email, role, blocked, session_version, mail_profile::text FROM users WHERE id=%s"
        if edit:
            query += " FOR UPDATE"
        user = db.execute(query, (self.user_id,)).fetchone()
        if user is None or user["blocked"] or user["session_version"] != self.session_version:
            self.logout()
            raise AccessError("Сеанс завершён. Войдите в аккаунт заново.")
        if admin and user["role"] != "admin":
            raise AccessError("Это действие доступно только администратору.")
        return user

    def current_user(self):
        with self.connection() as db:
            return self._user(db)

    def _task(self, db, task_id, *, edit=False, expected_task=None, expected_attachments=None):
        user = self._user(db)
        query = "SELECT * FROM tasks WHERE id = %s AND owner_id = %s"
        if edit:
            query += " FOR UPDATE"
        row = db.execute(query, (task_id, user["id"])).fetchone()
        if row is None:
            raise AccessError("Задача не найдена или недоступна этому аккаунту.")
        if expected_task is not None and expected_task != row:
            raise ValidationError("Задача была изменена. Откройте её заново, чтобы сохранить изменения.")
        if expected_attachments is not None and list(expected_attachments) != self._attachments(db, row):
            raise ValidationError("Вложения изменились. Откройте задачу заново, чтобы проверить файлы.")
        return row

    def _task_values(self, title, subject, description, due_date, status):
        title, subject, description = title.strip(), subject.strip(), description.strip()
        if not title or not subject:
            raise ValidationError("Заполните название и предмет.")
        if len(title) > 200 or len(subject) > 80 or len(description) > 5000:
            raise ValidationError("Максимум: название — 200, предмет — 80, описание — 5000 символов.")
        try:
            parsed = date.fromisoformat(due_date)
        except (TypeError, ValueError):
            raise ValidationError("Укажите существующую дату в формате ГГГГ-ММ-ДД.") from None
        if status not in STATUSES:
            raise ValidationError("Выберите статус из списка.")
        return title, subject, description, parsed.isoformat(), status

    def _validate_scores(self, importance, difficulty):
        for value in (importance, difficulty):
            if type(value) is not int or value < 1 or value > 5:
                raise ValidationError("Важность и сложность: целые числа от 1 до 5.")

    def _validate_attachments(self, attachments):
        try:
            check_attachments(attachments)
        except AttachmentError as error:
            raise ValidationError(str(error)) from None

    def _replace_task_attachments(self, db, task_id, attachments):
        db.execute("DELETE FROM task_attachments WHERE task_id=%s", (task_id,))
        for position, (name, mime_type, data) in enumerate(attachments, 1):
            db.execute(
                "INSERT INTO task_attachments(task_id, position, filename, mime_type, content) VALUES (%s, %s, %s, %s, %s)",
                (task_id, position, name, mime_type, data),
            )

    def add_task(self, title, subject, description, due_date, status="Новая", importance=3, difficulty=3, attachments=()):
        values = self._task_values(title, subject, description, due_date, status)
        self._validate_scores(importance, difficulty)
        self._validate_attachments(attachments)
        with self.connection() as db:
            user = self._user(db)
            cursor = db.execute(
                "INSERT INTO tasks(title, subject, description, due_date, status, owner_id, importance, difficulty, title_key) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
                (*values, user["id"], importance, difficulty, values[0].casefold()),
            )
            number = cursor.fetchone()["id"]
            if attachments:
                self._replace_task_attachments(db, number, attachments)
            self._event(db,user["id"],"Задачи","Создана задача",values[0])
            return number

    def get_task(self, task_id):
        with self.connection() as db:
            return self._task(db, task_id)

    def get_task_attachments(self, task_id):
        with self.connection() as db:
            return self._attachments(db, self._task(db, task_id))

    def _attachments(self, db, task):
        rows = db.execute("""
            SELECT a.filename, a.mime_type, a.content
            FROM task_attachments a JOIN tasks t ON t.id=a.task_id
            WHERE t.id=%s AND t.owner_id=%s ORDER BY a.position
        """, (task["id"], task["owner_id"])).fetchall()
        return [(row["filename"], row["mime_type"], row["content"]) for row in rows]

    def list_tasks(self, search="", subject="", status="", descending=False):
        with self.connection() as db:
            user = self._user(db)
            rows = db.execute("""
                SELECT * FROM tasks WHERE owner_id=%s AND position(%s IN title_key)>0
                    AND (%s='' OR subject=%s) AND (%s='' OR status=%s)
                ORDER BY due_date,id
            """, (user["id"],search.strip().casefold(),subject,subject,status,status)).fetchall()
        return list(reversed(rows)) if descending else rows

    def update_task(self, task_id, title, subject, description, due_date, status, importance=None, difficulty=None,
                    attachments=None, *, expected_task=None, expected_attachments=None):
        values = self._task_values(title, subject, description, due_date, status)
        if attachments is not None:
            self._validate_attachments(attachments)
        with self.connection() as db:
            task = self._task(db, task_id, edit=True, expected_task=expected_task,
                              expected_attachments=expected_attachments)
            if importance is None:
                importance = task["importance"]
            if difficulty is None:
                difficulty = task["difficulty"]
            self._validate_scores(importance, difficulty)
            changed = db.execute(
                "UPDATE tasks SET title=%s, subject=%s, description=%s, due_date=%s, status=%s, importance=%s, difficulty=%s, title_key=%s WHERE id=%s AND owner_id=%s",
                (*values, importance, difficulty, values[0].casefold(), task_id, task["owner_id"]),
            )
            if not changed.rowcount:
                raise AccessError("Задача не найдена или недоступна этому аккаунту.")
            if attachments is not None and attachments != expected_attachments:
                self._replace_task_attachments(db, task_id, attachments)
            self._event(db,task["owner_id"],"Задачи","Изменена задача",values[0])

    def start_ai_request(self, kind, request):
        if kind not in ("task", "session"):
            raise ValidationError("Неизвестный тип запроса ИИ.")
        with self.connection() as db:
            user = self._user(db)
            if kind == "task":
                self._task(db, request.get("task_id"))
            else:
                self._selected_tasks(db, [task["id"] for task in request["tasks"]])
            row = db.execute(
                "INSERT INTO ai_requests(owner_id, kind, status, request) VALUES (%s,%s,'running',%s) RETURNING id",
                (user["id"], kind, Jsonb(request)),
            ).fetchone()
            return row["id"]

    def finish_ai_request(self, request_id, status, result_text=""):
        if status not in ("success", "failed", "cancelled"):
            raise ValidationError("Неизвестный результат запроса ИИ.")
        with self.connection() as db:
            user = self._user(db)
            changed = db.execute("""
                UPDATE ai_requests SET status=%s, result=%s, finished_at=CURRENT_TIMESTAMP
                WHERE id=%s AND owner_id=%s AND status='running'
            """, (status, result_text, request_id, user["id"]))
            return changed.rowcount == 1

    def _save_ai_request(self, db, owner_id, request_id, kind, task_id=None):
        changed = db.execute("""
            UPDATE ai_requests SET saved_at=CURRENT_TIMESTAMP
            WHERE id=%s AND owner_id=%s AND kind=%s AND status='success' AND saved_at IS NULL
                AND (%s::integer IS NULL OR request->'task_id'=to_jsonb(%s::integer))
        """, (request_id, owner_id, kind, task_id, task_id))
        if changed.rowcount != 1:
            raise AccessError("Ответ ИИ уже сохранён или недоступен.")

    def save_analysis(self, snapshot, result, model, ai_request_id=None):
        with self.connection() as db:
            user = self._user(db)
            self._selected_tasks(db, [task["id"] for task in snapshot["tasks"]])
            if ai_request_id is not None:
                self._save_ai_request(db, user["id"], ai_request_id, "session")
            cursor = db.execute(
                "INSERT INTO analyses(owner_id, snapshot, result, model) VALUES (%s, %s, %s, %s) RETURNING id",
                (user["id"], json.dumps(snapshot, ensure_ascii=False),
                 json.dumps(result, ensure_ascii=False), model),
            )
            number = cursor.fetchone()["id"]
            self._event(db,user["id"],"ИИ","Сохранён анализ",str(number))
            return number

    def list_analyses(self):
        with self.connection() as db:
            user = self._user(db)
            return db.execute(
                "SELECT id, created_at, model FROM analyses WHERE owner_id=%s ORDER BY id DESC",
                (user["id"],),
            ).fetchall()

    def get_analysis(self, analysis_id):
        with self.connection() as db:
            user = self._user(db)
            row = db.execute("SELECT * FROM analyses WHERE id=%s AND owner_id=%s", (analysis_id, user["id"])).fetchone()
            if row is None:
                raise AccessError("Сохранённый анализ не найден или недоступен.")
            try:
                row["snapshot"] = json.loads(row["snapshot"])
                row["result"] = json.loads(row["result"])
            except (TypeError, ValueError):
                raise StorageError("Сохранённый анализ повреждён. Выберите другую запись.") from None
            return row

    def set_status(self, task_id, status):
        self.set_task_statuses([task_id], status)

    def _selected_tasks(self, db, task_ids):
        user = self._user(db)
        numbers = list(dict.fromkeys(task_ids))
        rows = db.execute("""
            SELECT id, owner_id, title, status FROM tasks
            WHERE owner_id=%s AND id=ANY(%s) ORDER BY id FOR UPDATE
        """, (user["id"], numbers)).fetchall()
        if len(rows) != len(numbers):
            raise AccessError("Одна или несколько задач не найдены или недоступны этому аккаунту.")
        return rows

    def set_task_statuses(self, task_ids, status):
        if status not in STATUSES:
            raise ValidationError("Выберите статус из списка.")
        with self.connection() as db:
            for task in self._selected_tasks(db, task_ids):
                if task["status"] != status:
                    db.execute("UPDATE tasks SET status=%s WHERE id=%s AND owner_id=%s",
                               (status, task["id"], task["owner_id"]))
                    self._event(db, task["owner_id"], "Задачи", "Изменён статус", task["title"] + " · " + status)

    def delete_task(self, task_id):
        self.delete_tasks([task_id])

    def delete_tasks(self, task_ids):
        with self.connection() as db:
            for task in self._selected_tasks(db, task_ids):
                db.execute("DELETE FROM tasks WHERE id=%s AND owner_id=%s", (task["id"], task["owner_id"]))
                self._event(db, task["owner_id"], "Задачи", "Удалена задача", task["title"])

    def save_plan(self, task_id, text, ai_request_id=None, *, expected_task=None, expected_attachments=None):
        if len(text) > 12000:
            raise ValidationError("План должен содержать не более 12000 символов.")
        with self.connection() as db:
            task = self._task(db, task_id, edit=True, expected_task=expected_task,
                              expected_attachments=expected_attachments)
            if ai_request_id is not None:
                self._save_ai_request(db, task["owner_id"], ai_request_id, "task", task_id)
            db.execute("UPDATE tasks SET ai_plan=%s WHERE id=%s AND owner_id=%s", (text.strip(), task_id, task["owner_id"]))
            details=json.dumps({"task_id":task_id,"title":task["title"],"description":task["description"],"plan":text.strip()},ensure_ascii=False)
            self._event(db,task["owner_id"],"ИИ","Сохранён план задачи",details)

    def list_users(self):
        with self.connection() as db:
            self._user(db, admin=True)
            return db.execute("SELECT id, username, role, blocked FROM users ORDER BY id").fetchall()

    def change_role(self, user_id, role):
        if role not in ("user", "admin"):
            raise ValidationError("Неизвестная роль.")
        self._update_account(user_id, role=role)

    def set_blocked(self, user_id, blocked):
        self._update_account(user_id, blocked=bool(blocked))

    def _update_account(self, user_id, role=None, blocked=None):
        with self.connection() as db:
            db.execute("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE")
            actor = self._user(db, admin=True)
            target = db.execute("SELECT * FROM users WHERE id=%s", (user_id,)).fetchone()
            if target is None:
                raise ValidationError("Аккаунт не найден.")
            new_role = target["role"] if role is None else role
            new_blocked = target["blocked"] if blocked is None else int(blocked)
            if target["id"] == actor["id"] and (new_role != "admin" or new_blocked):
                raise ValidationError("Нельзя заблокировать себя или убрать собственную роль администратора.")
            if target["role"] == "admin" and not target["blocked"] and (new_role != "admin" or new_blocked):
                count = db.execute("SELECT COUNT(*) AS total FROM users WHERE role='admin' AND blocked=0").fetchone()["total"]
                if count <= 1:
                    raise ValidationError("Должен остаться хотя бы один активный администратор.")
            if new_role == target["role"] and new_blocked == target["blocked"]:
                return
            blocking = new_blocked and not target["blocked"]
            db.execute("UPDATE users SET role=%s, blocked=%s, session_version=session_version+%s WHERE id=%s",
                       (new_role, new_blocked, int(blocking), user_id))
            if blocking:
                self._cancel_codes(db, user_id)
            if role is not None:
                action = "Назначена роль администратора" if role == "admin" else "Назначена роль пользователя"
            else:
                action = "Аккаунт заблокирован" if new_blocked else "Аккаунт разблокирован"
            self._event(db, actor["id"], "Аккаунт", action, target["username"])

    def _event(self, db, owner_id, kind, action, details=""):
        db.execute("INSERT INTO activity(owner_id,kind,action,details) VALUES (%s,%s,%s,%s)",
                   (owner_id,kind,action,details))

    def record_action(self, kind, action, details=""):
        with self.connection() as db:
            user = self._user(db)
            self._event(db,user["id"],kind,action,details)

    def update_profile(self, full_name, email):
        full_name, email = full_name.strip(), email.strip()
        if not full_name or len(full_name)>100:
            raise ValidationError("Введите имя длиной до 100 символов.")
        if not valid_email(email):
            raise ValidationError("Введите корректный адрес электронной почты.")
        try:
            with self.connection() as db:
                user = self._user(db, edit=True)
                db.execute("UPDATE users SET full_name=%s,email=%s,email_key=%s WHERE id=%s",
                           (full_name,email,email.casefold(),user["id"]))
                if user["email"].casefold() != email.casefold():
                    self._cancel_codes(db, user["id"])
                self._event(db,user["id"],"Аккаунт","Обновлён профиль")
        except psycopg.errors.UniqueViolation:
            raise ValidationError("Этот адрес почты уже зарегистрирован.") from None

    def _new_password(self, password, confirmation, separator=", "):
        if password != confirmation:
            raise ValidationError("Пароли не совпадают.")
        errors = password_errors(password)
        if errors:
            raise ValidationError("Пароль: " + separator.join(errors) + ".")
        salt = secrets.token_hex(16)
        return salt, hash_password(password,salt)

    def _cancel_codes(self, db, user_id):
        db.execute("UPDATE password_resets SET used=TRUE WHERE user_id=%s AND NOT used", (user_id,))

    def _save_password(self, db, user_id, salt, digest):
        user = db.execute(
            "UPDATE users SET salt=%s, password_hash=%s, session_version=session_version+1 "
            "WHERE id=%s RETURNING session_version",
            (salt, digest, user_id),
        ).fetchone()
        self._cancel_codes(db, user_id)
        return user["session_version"]

    def change_password(self, current, password, confirmation):
        salt, digest = self._new_password(password,confirmation)
        with self.connection() as db:
            user = self._user(db, edit=True)
            row = db.execute("SELECT password_hash,salt FROM users WHERE id=%s",(user["id"],)).fetchone()
            if not hmac.compare_digest(hash_password(current,row["salt"]),row["password_hash"]):
                raise ValidationError("Старый пароль указан неверно.")
            version = self._save_password(db, user["id"], salt, digest)
            self._event(db, user["id"], "Аккаунт", "Изменён пароль")
        self.session_version = version

    def create_reset(self, email):
        email = email.strip()
        if not valid_email(email):
            raise ValidationError("Введите корректный адрес электронной почты.")
        with self.connection() as db:
            user = db.execute("SELECT id,email,mail_profile::text FROM users WHERE email_key=%s AND blocked=0 FOR UPDATE",(email.casefold(),)).fetchone()
            if user is None:
                return None
            recent = db.execute("""
                SELECT id FROM password_resets WHERE user_id=%s AND NOT used
                AND created_at>CURRENT_TIMESTAMP-INTERVAL '60 seconds' LIMIT 1
            """, (user["id"],)).fetchone()
            if recent:
                raise ValidationError("Повторный код можно запросить через минуту.")
            code = str(secrets.randbelow(1000000)).zfill(6)
            salt = secrets.token_hex(16)
            self._cancel_codes(db, user["id"])
            row = db.execute("INSERT INTO password_resets(user_id,code_hash,salt) VALUES (%s,%s,%s) RETURNING id",
                             (user["id"],hash_password(code,salt),salt)).fetchone()
        return {"id":row["id"],"email":user["email"],"code":code,"mail_profile":user["mail_profile"]}

    def cancel_reset(self, number):
        with self.connection() as db:
            db.execute("UPDATE password_resets SET used=TRUE WHERE id=%s",(number,))

    def reset_password(self, email, code, password, confirmation):
        salt,digest = self._new_password(password,confirmation)
        message = ""
        with self.connection() as db:
            user = db.execute("SELECT id FROM users WHERE email_key=%s AND blocked=0 FOR UPDATE",
                              (email.strip().casefold(),)).fetchone()
            if user is None:
                raise ValidationError("Код недействителен или истёк. Запросите новый.")
            row = db.execute("""
                SELECT *, expires_at>CURRENT_TIMESTAMP AS valid FROM password_resets
                WHERE user_id=%s ORDER BY id DESC LIMIT 1 FOR UPDATE
            """, (user["id"],)).fetchone()
            if row is None or row["used"] or not row["valid"] or row["attempts"]>=5:
                message = "Код недействителен или истёк. Запросите новый."
            elif len(code)!=6 or not code.isdigit() or not hmac.compare_digest(hash_password(code,row["salt"]),row["code_hash"]):
                db.execute("UPDATE password_resets SET attempts=attempts+1 WHERE id=%s",(row["id"],))
                message = "Неверный код подтверждения."
            else:
                self._save_password(db, row["user_id"], salt, digest)
                self._event(db,row["user_id"],"Аккаунт","Пароль восстановлен")
        if message:
            raise ValidationError(message)

    def list_history(self, search="", kind=""):
        with self.connection() as db:
            user=self._user(db)
            rows=db.execute("""
                SELECT id,to_char(created_at AT TIME ZONE 'UTC','YYYY-MM-DD HH24:MI:SS') AS saved_at,
                       kind,action,details
                FROM (
                    SELECT id,created_at,kind,action,details
                    FROM activity WHERE owner_id=%s
                    UNION ALL
                    SELECT id, COALESCE(finished_at, started_at), 'ИИ',
                        CASE WHEN kind='task' THEN 'План задачи' ELSE 'План сессии' END || ' · ' ||
                        CASE status
                            WHEN 'running' THEN 'запрос запущен'
                            WHEN 'failed' THEN 'ошибка'
                            WHEN 'cancelled' THEN 'запрос отменён'
                            ELSE CASE WHEN saved_at IS NULL THEN 'ответ получен, план не сохранён'
                                      ELSE 'ответ получен, план сохранён' END
                        END,
                        jsonb_build_object(
                            'request', request, 'result', result, 'request_id', id,
                            'title', COALESCE(request->>'title', 'Учебная сессия')
                        )::text
                    FROM ai_requests WHERE owner_id=%s
                ) AS history
                WHERE (%s='' OR kind=%s)
                ORDER BY created_at DESC, id DESC
            """,(user["id"],user["id"],kind,kind)).fetchall()
        key=search.strip().casefold()
        return [row for row in rows if key in (row["action"]+" "+row["details"]).casefold()]
