"""Regression tests for restart-stable JWT signing keys.

Before this, an unset SECRET_KEY produced a random key per process, so every
login cookie and every issued API token stopped verifying as soon as the
ComfyUI host restarted.
"""
import json
import os

import pytest

from utils.secret_key import (
    MIN_SECRET_LENGTH,
    SECRET_FIELD,
    resolve_secret_file_path,
    resolve_secret_key,
)

ENV_NAME = "USGROMANA_TEST_SECRET_KEY"


@pytest.fixture(autouse=True)
def _clear_env(monkeypatch):
    monkeypatch.delenv(ENV_NAME, raising=False)


def _config(**overrides):
    config = {"secret_key_env": ENV_NAME, "secret_key_file": "secret.json"}
    config.update(overrides)
    return config


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_secret_file_is_created_then_reused(tmp_path):
    """A second start (fresh resolution) must produce the same key."""
    first = resolve_secret_key(_config(), str(tmp_path))
    secret_file = tmp_path / "secret.json"
    assert secret_file.is_file()
    assert _read(secret_file)[SECRET_FIELD] == first
    assert len(first) >= MIN_SECRET_LENGTH

    second = resolve_secret_key(_config(), str(tmp_path))
    assert second == first


def test_environment_variable_wins_and_creates_no_file(tmp_path):
    os.environ[ENV_NAME] = "e" * 40
    try:
        assert resolve_secret_key(_config(), str(tmp_path)) == "e" * 40
    finally:
        del os.environ[ENV_NAME]
    assert not (tmp_path / "secret.json").exists()


def test_inline_config_secret_wins_over_file(tmp_path):
    (tmp_path / "secret.json").write_text(
        json.dumps({SECRET_FIELD: "f" * 40}), encoding="utf-8"
    )
    assert resolve_secret_key(_config(secret_key="c" * 40), str(tmp_path)) == "c" * 40


def test_short_secret_is_repaired(tmp_path):
    (tmp_path / "secret.json").write_text(
        json.dumps({SECRET_FIELD: "too-short"}), encoding="utf-8"
    )
    key = resolve_secret_key(_config(), str(tmp_path))
    assert len(key) >= MIN_SECRET_LENGTH
    assert _read(tmp_path / "secret.json")[SECRET_FIELD] == key


def test_empty_template_is_filled(tmp_path):
    """The shipped shape is {"secret_key": ""}; the first start must fill it."""
    (tmp_path / "secret.json").write_text(
        json.dumps({SECRET_FIELD: ""}), encoding="utf-8"
    )
    key = resolve_secret_key(_config(), str(tmp_path))
    assert key
    assert _read(tmp_path / "secret.json")[SECRET_FIELD] == key


def test_corrupt_json_is_repaired(tmp_path):
    (tmp_path / "secret.json").write_text("{not json", encoding="utf-8")
    with pytest.warns(UserWarning):
        key = resolve_secret_key(_config(), str(tmp_path))
    assert _read(tmp_path / "secret.json")[SECRET_FIELD] == key


def test_disabling_the_secret_file_falls_back_to_a_random_key(tmp_path):
    config = _config(secret_key_file="")
    assert resolve_secret_file_path(config, str(tmp_path)) is None
    with pytest.warns(UserWarning):
        first = resolve_secret_key(config, str(tmp_path))
        second = resolve_secret_key(config, str(tmp_path))
    assert first != second


def test_token_issued_before_restart_still_verifies(tmp_path):
    """The actual regression: mint a JWT, re-resolve as a new process would."""
    jwt = pytest.importorskip("jwt")

    config = _config()
    token = jwt.encode(
        {"id": "user-1", "username": "alice"},
        resolve_secret_key(config, str(tmp_path)),
        algorithm="HS256",
    )

    # Simulate a host restart: only the on-disk file survives.
    payload = jwt.decode(
        token, resolve_secret_key(config, str(tmp_path)), algorithms=["HS256"]
    )
    assert payload["username"] == "alice"
