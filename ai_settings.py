import json
import os
import sys
from functools import lru_cache

from keyring.errors import KeyringError, PasswordDeleteError


DEFAULT_MODEL = "gemini-3.5-flash-lite"
SERVICE_NAME = "TimeLine"
ACCOUNT_NAME = "Gemini"
_session_key = ""
_session_model = ""


class CredentialError(RuntimeError):
    pass


def connection_vault():
    if sys.platform == "darwin":
        from keyring.backends.macOS import Keyring
    elif sys.platform == "win32":
        from keyring.backends.Windows import WinVaultKeyring as Keyring
    else:
        from keyring.backends.SecretService import Keyring
    return Keyring()


@lru_cache(maxsize=1)
def saved_connection():
    try:
        value = connection_vault().get_password(SERVICE_NAME, ACCOUNT_NAME)
        stored = json.loads(value) if value else {}
        if isinstance(stored, dict) and isinstance(stored.get("key"), str) and isinstance(stored.get("model"), str):
            return stored
    except (KeyringError, ImportError, OSError, RuntimeError, ValueError):
        pass
    return {}


def save_connection(key, model):
    try:
        value = json.dumps({"key": key.strip(), "model": model.strip()})
        connection_vault().set_password(SERVICE_NAME, ACCOUNT_NAME, value)
        saved_connection.cache_clear()
    except (KeyringError, ImportError, OSError, RuntimeError):
        raise CredentialError("Системное хранилище недоступно. Ключ действует до выхода из аккаунта.") from None


def forget_connection():
    try:
        connection_vault().delete_password(SERVICE_NAME, ACCOUNT_NAME)
    except PasswordDeleteError:
        if saved_connection():
            raise CredentialError("Не удалось удалить ключ из системного хранилища.") from None
    except (KeyringError, ImportError, OSError, RuntimeError):
        raise CredentialError("Системное хранилище недоступно. Не удалось удалить ключ.") from None
    saved_connection.cache_clear()
    set_api_key("")
    set_model("")


def set_api_key(value):
    global _session_key
    _session_key = value.strip()


def get_api_key():
    return (_session_key or os.environ.get("GEMINI_API_KEY", "").strip()
            or os.environ.get("GOOGLE_API_KEY", "").strip() or saved_connection().get("key", ""))


def set_model(value):
    global _session_model
    _session_model = value.strip()


def get_model():
    return (_session_model or os.environ.get("GEMINI_MODEL", "").strip()
            or saved_connection().get("model") or DEFAULT_MODEL)
