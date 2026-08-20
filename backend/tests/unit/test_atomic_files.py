from pathlib import Path

import pytest

from artifex.core.files import (
    atomic_text_writer,
    atomic_write_bytes,
    atomic_write_text,
)


@pytest.mark.parametrize(
    ("writer", "new_content", "old_content"),
    [
        (atomic_write_text, "new text", "old text"),
        (atomic_write_bytes, b"new bytes", b"old bytes"),
    ],
)
def test_atomic_write_cleans_temporary_file_when_replace_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    writer,
    new_content,
    old_content,
) -> None:
    target = tmp_path / "nested" / "result.bin"
    target.parent.mkdir()
    if isinstance(old_content, bytes):
        target.write_bytes(old_content)
    else:
        target.write_text(old_content, encoding="utf-8")

    def fail_replace(_source: Path, _destination: Path) -> None:
        raise OSError("replace failed")

    monkeypatch.setattr("artifex.core.files.os.replace", fail_replace)

    with pytest.raises(OSError, match="replace failed"):
        writer(target, new_content)

    if isinstance(old_content, bytes):
        assert target.read_bytes() == old_content
    else:
        assert target.read_text(encoding="utf-8") == old_content
    assert list(target.parent.glob(f".{target.name}.*.tmp")) == []


def test_atomic_writes_create_parent_and_replace_content(tmp_path: Path) -> None:
    text_path = tmp_path / "text" / "result.txt"
    bytes_path = tmp_path / "bytes" / "result.bin"

    atomic_write_text(text_path, "content\n")
    atomic_write_bytes(bytes_path, b"content")

    assert text_path.read_text(encoding="utf-8") == "content\n"
    assert bytes_path.read_bytes() == b"content"
    assert list(tmp_path.rglob("*.tmp")) == []


def test_atomic_writer_cleans_temporary_file_when_body_fails(tmp_path: Path) -> None:
    target = tmp_path / "result.txt"

    with pytest.raises(RuntimeError, match="render failed"):
        with atomic_text_writer(target) as stream:
            stream.write("partial")
            raise RuntimeError("render failed")

    assert not target.exists()
    assert list(tmp_path.glob(f".{target.name}.*.tmp")) == []
