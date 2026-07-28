import logging
from pathlib import Path
from unittest.mock import patch

import pytest
from loguru import logger
from pydantic import ValidationError

from artifex.core.logging import LOG_FORMAT, configure_logging
from artifex.core.settings import LoggingSettings


@pytest.fixture(autouse=True)
def restore_console_logging() -> None:
    yield
    configure_logging(
        LoggingSettings(
            _env_file=None,
            log_file_enabled=False,
        )
    )


def test_logging_settings_use_safe_persistence_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ARTIFEX_LOG_FILE_ENABLED")

    settings = LoggingSettings(_env_file=None)

    assert settings.log_level == "INFO"
    assert settings.log_file_enabled is True
    assert settings.log_file_path == Path("runtime/logs/artifex.log")
    assert settings.log_rotation == "100 MB"
    assert settings.log_retention == "30 days"
    assert settings.log_compression == "zip"
    assert settings.log_enqueue is True


def test_logging_settings_read_environment(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    log_path = tmp_path / "custom.log"
    monkeypatch.setenv("ARTIFEX_LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("ARTIFEX_LOG_FILE_ENABLED", "false")
    monkeypatch.setenv("ARTIFEX_LOG_FILE_PATH", str(log_path))
    monkeypatch.setenv("ARTIFEX_LOG_ROTATION", "25 MB")
    monkeypatch.setenv("ARTIFEX_LOG_RETENTION", "7 days")
    monkeypatch.setenv("ARTIFEX_LOG_COMPRESSION", "gz")
    monkeypatch.setenv("ARTIFEX_LOG_ENQUEUE", "false")

    settings = LoggingSettings(_env_file=None)

    assert settings.log_level == "DEBUG"
    assert settings.log_file_enabled is False
    assert settings.log_file_path == log_path
    assert settings.log_rotation == "25 MB"
    assert settings.log_retention == "7 days"
    assert settings.log_compression == "gz"
    assert settings.log_enqueue is False


def test_logging_settings_reject_unsupported_level() -> None:
    with pytest.raises(ValidationError):
        LoggingSettings(_env_file=None, log_level="VERBOSE")


def test_configure_logging_persists_loguru_and_standard_logging(
    tmp_path: Path,
) -> None:
    log_path = tmp_path / "nested" / "artifex.log"
    configure_logging(
        LoggingSettings(
            _env_file=None,
            log_file_enabled=True,
            log_file_path=log_path,
            log_enqueue=False,
        )
    )

    logger.info("application log")
    logging.getLogger("uvicorn.access").warning("access log")

    content = log_path.read_text(encoding="utf-8")
    assert "application log" in content
    assert "access log" in content
    assert "\x1b[" not in content


def test_configure_logging_keeps_console_when_file_is_disabled(
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    log_path = tmp_path / "disabled.log"
    configure_logging(
        LoggingSettings(
            _env_file=None,
            log_file_enabled=False,
            log_file_path=log_path,
        )
    )

    logger.warning("console only")

    assert "console only" in capsys.readouterr().err
    assert not log_path.exists()


def test_configure_logging_fails_when_log_directory_cannot_be_created(
    tmp_path: Path,
) -> None:
    settings = LoggingSettings(
        _env_file=None,
        log_file_enabled=True,
        log_file_path=tmp_path / "artifex.log",
    )

    with (
        patch(
            "artifex.core.logging.Path.mkdir",
            side_effect=PermissionError("read-only filesystem"),
        ),
        pytest.raises(PermissionError, match="read-only filesystem"),
    ):
        configure_logging(settings)


def test_configure_logging_applies_rolling_file_policy(
    tmp_path: Path,
) -> None:
    settings = LoggingSettings(
        _env_file=None,
        log_file_enabled=True,
        log_file_path=tmp_path / "artifex.log",
        log_rotation="10 MB",
        log_retention="14 days",
        log_compression="gz",
        log_enqueue=False,
    )

    with patch("artifex.core.logging.logger.add") as add:
        configure_logging(settings)

    assert add.call_count == 2
    file_call = add.call_args_list[1]
    assert file_call.args == (settings.log_file_path,)
    assert file_call.kwargs == {
        "level": "INFO",
        "format": LOG_FORMAT,
        "rotation": "10 MB",
        "retention": "14 days",
        "compression": "gz",
        "enqueue": False,
        "encoding": "utf-8",
        "colorize": False,
        "backtrace": True,
        "diagnose": False,
    }
