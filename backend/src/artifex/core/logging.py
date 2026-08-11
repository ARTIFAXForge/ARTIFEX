from __future__ import annotations

import inspect
import logging
import re
import sys
from pathlib import Path

from loguru import logger

from artifex.core.settings import LoggingSettings


LOG_FORMAT = (
    "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
    "<level>{level: <8}</level> | "
    "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
    "<level>{message}</level>"
)

_SENSITIVE_QUERY_PARAMETER = re.compile(
    r"(?i)([?&](?:code|authCode|state|access_token|refresh_token|"
    r"secret|client_secret|app_secret)=)[^&\s]*"
)


def redact_log_message(message: str) -> str:
    """Remove OAuth credentials from access and HTTP client log messages."""
    return _SENSITIVE_QUERY_PARAMETER.sub(r"\1<redacted>", message)


class InterceptHandler(logging.Handler):
    """Forward standard-library records to Loguru."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            level: int | str = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno

        frame, depth = inspect.currentframe(), 0
        while frame and (
            depth == 0 or frame.f_code.co_filename == logging.__file__
        ):
            frame = frame.f_back
            depth += 1

        logger.opt(depth=depth, exception=record.exc_info).log(
            level,
            redact_log_message(record.getMessage()),
        )


def configure_logging(settings: LoggingSettings | None = None) -> None:
    """
    Configure console output and optional rolling file persistence.

    Standard-library records, including Uvicorn access logs, are intercepted
    and sent through Loguru so every sink shares the same level and format.
    """
    settings = settings or LoggingSettings()

    logger.remove()
    logger.add(
        sys.stderr,
        level=settings.log_level,
        format=LOG_FORMAT,
        backtrace=True,
        diagnose=False,
    )

    logging.basicConfig(
        handlers=[InterceptHandler()],
        level=getattr(logging, settings.log_level),
        force=True,
    )

    # Uvicorn and other libraries may install handlers before the application
    # is imported. Remove them so records propagate to the root interceptor.
    for name in logging.root.manager.loggerDict:
        stdlib_logger = logging.getLogger(name)
        stdlib_logger.handlers = []
        stdlib_logger.propagate = True

    if not settings.log_file_enabled:
        return

    log_path = Path(settings.log_file_path).expanduser()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logger.add(
        log_path,
        level=settings.log_level,
        format=LOG_FORMAT,
        rotation=settings.log_rotation,
        retention=settings.log_retention,
        compression=settings.log_compression,
        enqueue=settings.log_enqueue,
        encoding="utf-8",
        colorize=False,
        backtrace=True,
        diagnose=False,
    )
    logger.info(
        "File logging enabled: path={}, rotation={}, retention={}, "
        "compression={}",
        log_path.resolve(),
        settings.log_rotation,
        settings.log_retention,
        settings.log_compression,
    )


__all__ = ["configure_logging", "redact_log_message"]
