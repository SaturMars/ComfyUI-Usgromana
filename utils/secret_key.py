# --- START OF FILE utils/secret_key.py ---
"""Resolve the JWT signing secret so that sessions survive a host restart.

Precedence (first non-empty value wins):

1. environment variable named by ``secret_key_env`` (default ``SECRET_KEY``);
2. ``secret_key`` written directly into ``config.json``;
3. a secret file (``secret_key_file``, default ``users/.usgromana_secret``),
   generated on first start with a mode-0600 write.

Only when none of those work does the extension fall back to a throw-away
in-memory key, which invalidates every JWT on the next start (pre-2.1 behaviour).
"""
import os
import secrets
import warnings

DEFAULT_SECRET_FILE = os.path.join("users", ".usgromana_secret")

# HS256 needs a decent key; 32 hex chars (16 bytes) is the floor we accept from
# an operator-provided file, and we generate 64 hex chars (32 bytes).
MIN_SECRET_LENGTH = 32
GENERATED_SECRET_BYTES = 32

_READ_ATTEMPTS = 5
_READ_DELAY_SECONDS = 0.01


def _warn(message: str) -> None:
    warnings.warn(f"[Usgromana] {message}")


def read_secret_file(path: str) -> str | None:
    """Return the secret stored in ``path``, or ``None`` when unusable."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            value = f.read().strip()
    except FileNotFoundError:
        return None
    except OSError as e:
        _warn(f"Could not read the JWT secret file {path}: {e}")
        return None

    if not value:
        return None
    if len(value) < MIN_SECRET_LENGTH:
        _warn(
            f"Ignoring the JWT secret file {path}: it holds fewer than "
            f"{MIN_SECRET_LENGTH} characters."
        )
        return None
    return value


def _read_secret_file_retrying(path: str) -> str | None:
    """Read ``path`` a few times; another process may still be writing it."""
    for attempt in range(_READ_ATTEMPTS):
        value = read_secret_file(path)
        if value:
            return value
        if attempt < _READ_ATTEMPTS - 1:
            import time

            time.sleep(_READ_DELAY_SECONDS)
    return None


def _write_secret_file(path: str, value: str) -> bool:
    """Create ``path`` exclusively with restrictive permissions.

    Returns ``True`` when this process wrote the file, ``False`` when the file
    already exists (a concurrent start won the race).
    """
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)

    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    except OSError as e:
        _warn(f"Could not create the JWT secret file {path}: {e}")
        return False

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(value + "\n")
            f.flush()
            os.fsync(f.fileno())
    except OSError as e:
        _warn(f"Could not write the JWT secret file {path}: {e}")
        try:
            os.remove(path)
        except OSError:
            pass
        return False

    # Best effort: os.open's mode is masked by the umask on POSIX and ignored
    # where ACLs decide access (Windows), so tighten the file again.
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return True


def _replace_secret_file(path: str, value: str) -> bool:
    """Overwrite an existing but unusable secret file (e.g. truncated to 0 bytes)."""
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)

    tmp_path = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write(value + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except OSError as e:
        _warn(f"Could not repair the JWT secret file {path}: {e}")
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        return False

    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return True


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
        if _write_secret_file(file_path, generated):
            print(f"[Usgromana] JWT secret: created {file_path}.")
            return generated

        if os.path.exists(file_path):
            # Another process created it first, or the file is unusable.
            stored = _read_secret_file_retrying(file_path)
            if stored:
                print(f"[Usgromana] JWT secret: loaded from {file_path}.")
                return stored
            if _replace_secret_file(file_path, generated):
                print(f"[Usgromana] JWT secret: repaired {file_path}.")
                return generated

    _warn(
        "No usable JWT secret (environment variable, config.json 'secret_key' or "
        "secret file). Using a random key: every user and API token will be "
        "logged out when ComfyUI restarts."
    )
    return secrets.token_hex(GENERATED_SECRET_BYTES)
# --- END OF FILE utils/secret_key.py ---
