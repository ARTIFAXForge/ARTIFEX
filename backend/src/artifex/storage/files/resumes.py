from __future__ import annotations

import asyncio
from pathlib import Path, PurePosixPath

from artifex.core.files import atomic_write_bytes


class ResumeFileStorage:
    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    @staticmethod
    def object_key(resume_id: str, media_type: str) -> str:
        extension = ResumeFileStorage._extension(media_type)
        return f"resumes/{resume_id}/source{extension}"

    @staticmethod
    def version_object_key(resume_id: str, run_no: int, media_type: str) -> str:
        """Return an immutable source key for one resume parse version."""

        if run_no <= 0:
            raise ValueError("简历解析版本号必须大于 0")
        extension = ResumeFileStorage._extension(media_type)
        return f"resumes/{resume_id}/versions/{run_no}/source{extension}"

    @staticmethod
    def page_image_object_key(
        resume_id: str, parse_run_id: str, page_no: int
    ) -> str:
        """Return the preview-image key for one page of one parse run.

        Derived rather than stored: the run already records which pages it
        recovered geometry for, so the key rebuilds from
        ``(resume, run, page)`` without a second table to keep in sync.  Keyed by
        ``parse_run_id`` rather than the ordinal ``run_no`` so a delete-then-
        reparse can never resurrect a previous version's images.
        """

        if not parse_run_id.strip():
            raise ValueError("简历解析运行 ID 不能为空")
        if page_no <= 0:
            raise ValueError("简历页码必须大于 0")
        return f"resumes/{resume_id}/runs/{parse_run_id}/pages/{page_no}.webp"

    @staticmethod
    def _extension(media_type: str) -> str:
        return {
            "application/pdf": ".pdf",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
            "image/jpeg": ".jpg",
            "image/png": ".png",
            "image/tiff": ".tiff",
            "image/webp": ".webp",
            "text/plain": ".txt",
            "text/markdown": ".md",
        }[media_type]

    async def save(self, object_key: str, content: bytes) -> None:
        path = self._resolve(object_key)
        await asyncio.to_thread(atomic_write_bytes, path, content)

    async def read(self, object_key: str) -> bytes:
        return await asyncio.to_thread(self._resolve(object_key).read_bytes)

    async def exists(self, object_key: str) -> bool:
        return await asyncio.to_thread(self._resolve(object_key).is_file)

    async def delete(self, object_key: str) -> None:
        path = self._resolve(object_key)

        def remove() -> None:
            path.unlink(missing_ok=True)
            parent = path.parent
            if parent != self._root and parent.exists() and not any(parent.iterdir()):
                parent.rmdir()

        await asyncio.to_thread(remove)

    def _resolve(self, object_key: str) -> Path:
        pure = PurePosixPath(object_key)
        if pure.is_absolute() or ".." in pure.parts:
            raise ValueError("非法简历对象路径")
        path = self._root.joinpath(*pure.parts).resolve()
        if self._root not in path.parents:
            raise ValueError("简历对象路径超出存储目录")
        return path


__all__ = ["ResumeFileStorage"]
