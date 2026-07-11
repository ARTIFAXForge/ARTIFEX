from __future__ import annotations

import inspect
import logging
import sys

from loguru import logger


LOG_FORMAT = (
    "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
    "<level>{level: <8}</level> | "
    "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
    "<level>{message}</level>"
)


class InterceptHandler(logging.Handler):
    """将标准 logging 记录转发到 loguru，用于统一第三方库（如 uvicorn）的日志格式。"""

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
            level, record.getMessage()
        )


def configure_logging() -> None:
    """
    统一命令行日志输出。

    移除 loguru 默认 sink 并显式指定格式，再接管标准 logging
    （包括 uvicorn 自身及其 access log）转发到 loguru，使所有
    命令行输出共享同一套格式与目标。
    """
    logger.remove()
    logger.add(
        sys.stderr,
        format=LOG_FORMAT,
        diagnose=False,
    )

    logging.basicConfig(
        handlers=[InterceptHandler()],
        level=logging.INFO,
        force=True,
    )

    # uvicorn 等库会在应用被导入前就为自己的 logger
    # 挂载 handler 并关闭 propagate，需要清理后重新接管。
    for name in logging.root.manager.loggerDict:
        stdlib_logger = logging.getLogger(name)
        stdlib_logger.handlers = []
        stdlib_logger.propagate = True


__all__ = ["configure_logging"]