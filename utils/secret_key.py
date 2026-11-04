# --- START OF FILE utils/secret_key.py ---
"""Resolve the JWT signing secret so that sessions survive a host restart.

Precedence (first non-empty value wins):

1. environment variable named by ``secret_key_env`` (default ``SECRET_KEY``);
2. ``secret_key`` written directly into ``config.json``;
3. ``secret_key_file`` (default ``secret.json`` in the extension root)::

       {"secret_key": ""}

   The file ships empty; the first start fills in a generated key, so the value
   stays the same across restarts. It is git-ignored.

Only when none of those work does the extension fall back to a throw-away
in-memory key, which invalidates every JWT on the next start (pre-2.1 behaviour).
"""
import json
import os
import secrets
import warnings

# A bare file name with no separator: it resolves to the extension root on every
# platform, so a config value copied between OSes cannot break path resolution.
DEFAULT_SECRET_FILE = "secret.json"
SECRET_FIELD = "secret_key"

# HS256 needs a decent key; 32 hex chars (16 bytes) is the floor we accept from
# an operator-provided file, and we generate 64 hex chars (32 bytes).
MIN_SECRET_LENGTH = 32
GENERATED_SECRET_BYTES = 32

_READ_ATTEMPTS = 5
_READ_DELAY_SECONDS = 0.01


def _warn(message: str) -> None:
    warnings.warn(f"[Usgromana] {message}")


def _read_json_object(path: str) -> dict | None:
    """Load ``path`` as a JSON object; ``None`` when missing or not an object."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return None
    except OSError as e:
        _warn(f"Could not read {path}: {e}")
        return None
    except json.JSONDecodeError as e:
        _warn(f"{path} is not valid JSON ({e}); it will be rewritten.")
        return None

    if not isinstance(data, dict):
        _warn(f"{path} must contain a JSON object; it will be rewritten.")
        return None
    return data


def read_secret_file(path: str) -> str | None:
    """Return the secret stored in ``path``, or ``None`` when unusable.

    A missing field (or the pristine empty template) returns ``None`` without a
    warning: that is the normal "generate one now" state, not corruption.
    """
    data = _read_json_object(path)
    if data is None:
        return None

    value = data.get(SECRET_FIELD)
    if not isinstance(value, str) or not value.strip():
        return None

    value = value.strip()
    if len(value) < MIN_SECRET_LENGTH:
        _warn(
            f"Ignoring {path}: '{SECRET_FIELD}' holds fewer than "
            f"{MIN_SECRET_LENGTH} characters."
        )
        return None
    return value


def _read_secret_file_retrying(path: str) -> str | None:
    """Read ``path`` a few times; another process may still be writing it."""
    import time

    for attempt in range(_READ_ATTEMPTS):
        value = read_secret_file(path)
        if value:
            return value
        if attempt < _READ_ATTEMPTS - 1:
            time.sleep(_READ_DELAY_SECONDS)
    return None


def _template_payload(secret: str) -> dict:
    """The file body: a single key, matching the shape shipped in ``secret.json``."""
    return {SECRET_FIELD: secret}


def _write_json_exclusive(path: str, payload: dict) -> bool:
    """Create ``path`` exclusively with restrictive permissions.

    Returns ``True`` when this process wrote the file, ``False`` when the file
    already exists (a concurrent start won the race, or it is the template copy).
    """
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)

    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    except OSError as e:
        _warn(f"Could not create {path}: {e}")
        return False

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=4)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
    except OSError as e:
        _warn(f"Could not write {path}: {e}")
        try:
            os.remove(path)
        except OSError:
            pass
        return False

    _chmod_owner_only(path)
    return True


def _replace_json_file(path: str, payload: dict) -> bool:
    """Overwrite an existing but unusable file (empty template, corrupt JSON)."""
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)

    tmp_path = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=4)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except OSError as e:
        _warn(f"Could not repair {path}: {e}")
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        return False

    _chmod_owner_only(path)
    return True


def _chmod_owner_only(path: str) -> None:
    """Best effort: os.open's mode is masked by the umask on POSIX and ignored
    where ACLs decide access (Windows), so tighten the file again."""
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def resolve_secret_file_path(config_data: dict, base_dir: str) -> str | None:
    """Resolve ``secret_key_file`` relative to ``base_dir``; ``""`` disables it."""
    configured = config_data.get("secret_key_file", DEFAULT_SECRET_FILE)
    if not configured:
        return None
    if os.path.isabs(configured):
        return os.path.normpath(configured)
    return os.path.normpath(os.path.join(base_dir, configured))


def resolve_secret_key(config_data: dict, base_dir: str) -> str:
    """Return the JWT signing secret, persisting one to disk when needed."""
    env_name = config_data.get("secret_key_env", "SECRET_KEY")
    env_value = os.getenv(env_name) if env_name else None
    if env_value:
        print(f"[Usgromana] JWT secret: using environment variable {env_name}.")
        return env_value

    inline_value = config_data.get("secret_key")
    if isinstance(inline_value, str) and inline_value.strip():
        print("[Usgromana] JWT secret: using config.json 'secret_key'.")
        return inline_value.strip()

    file_path = resolve_secret_file_path(config_data, base_dir)
    if file_path:
        stored = read_secret_file(file_path)
        if stored:
            print(f"[Usgromana] JWT secret: loaded from {file_path}.")
            return stored

        generated = secrets.token_hex(GENERATED_SECRET_BYTES)
        payload = _template_payload(generated)

        if _write_json_exclusive(file_path, payload):
            print(f"[Usgromana] JWT secret: created {file_path}.")
            return generated

        if os.path.exists(file_path):
            # Another process created it first, it holds the empty template, or
            # its JSON is corrupt.
            stored = _read_secret_file_retrying(file_path)
            if stored:
                print(f"[Usgromana] JWT secret: loaded from {file_path}.")
                return stored
            if _replace_json_file(file_path, payload):
                print(f"[Usgromana] JWT secret: repaired {file_path}.")
                return generated

    _warn(
        "No usable JWT secret (environment variable, config.json 'secret_key' or "
        "the secret file). Using a random key: every user and API token will be "
        "logged out when ComfyUI restarts."
    )
    return secrets.token_hex(GENERATED_SECRET_BYTES)
# --- END OF FILE utils/secret_key.py ---
