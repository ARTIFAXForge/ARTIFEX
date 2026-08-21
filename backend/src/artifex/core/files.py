"""Failure-safe atomic file replacement helpers."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import os
from pathlib import Path
from typing import BinaryIO, TextIO
from uuid import uuid4


@contextmanager
def _atomic_target(path: Path) -> Iterator[Path]:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        yield temporary
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def atomic_text_writer(
    path: Path,
    *,
    encoding: str = "utf-8",
    newline: str | None = None,
) -> Iterator[TextIO]:
    with _atomic_target(path) as temporary:
        with temporary.open("w", encoding=encoding, newline=newline) as stream:
            yield stream
            stream.flush()
            os.fsync(stream.fileno())


@contextmanager
def atomic_binary_writer(path: Path) -> Iterator[BinaryIO]:
    with _atomic_target(path) as temporary:
        with temporary.open("wb") as stream:
            yield stream
            stream.flush()
            os.fsync(stream.fileno())


def atomic_write_text(
    path: Path,
    content: str,
    *,
    encoding: str = "utf-8",
    newline: str | None = None,
) -> None:
    with atomic_text_writer(path, encoding=encoding, newline=newline) as stream:
        stream.write(content)


def atomic_write_bytes(path: Path, content: bytes) -> None:
    with atomic_binary_writer(path) as stream:
        stream.write(content)


__all__ = [
    "atomic_binary_writer",
    "atomic_text_writer",
    "atomic_write_bytes",
    "atomic_write_text",
]
