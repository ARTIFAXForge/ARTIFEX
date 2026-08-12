from __future__ import annotations

import asyncio
from pathlib import Path, PurePosixPath
from uuid import uuid4


class ResumeFileStorage:
    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    @staticmethod
    def object_key(resume_id: str, media_type: str) -> str:
        extension = {
            "application/pdf": ".pdf",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
            "image/jpeg": ".jpg",
            "image/png": ".png",
            "image/tiff": ".tiff",
            "image/webp": ".webp",
            "text/plain": ".txt",
            "text/markdown": ".md",
        }[media_type]
        return f"resumes/{resume_id}/source{extension}"

    async def save(self, object_key: str, content: bytes) -> None:
        path = self._resolve(object_key)
        temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")

        def write() -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_bytes(content)
            temporary.replace(path)

        await asyncio.to_thread(write)

    async def read(self, object_key: str) -> bytes:
        return await asyncio.to_thread(self._resolve(object_key).read_bytes)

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
