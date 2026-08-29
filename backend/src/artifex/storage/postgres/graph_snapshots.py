from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, literal_column, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from artifex.models.graph_snapshot import GraphSnapshot


class GraphSnapshotNotFoundError(LookupError):
    pass


# 列表排序白名单：只暴露有索引或统计意义的列，避免任意列排序拖垮全表。
_ORDERABLE_COLUMNS = {
    "created_at": GraphSnapshot.created_at,
    "job_count": GraphSnapshot.job_count,
    "edge_count": GraphSnapshot.edge_count,
}

# jsonpath 为固定常量，用 literal_column 让 PostgreSQL 把未定型字面量解析成 jsonpath。
_NODE_KIND_PATH = literal_column("'$.nodes[*].labels[0]'")
_REL_TYPE_PATH = literal_column("'$.edges[*].rel_type'")


@dataclass(frozen=True, slots=True)
class GraphSnapshotComposition:
    """快照构成：节点标签与边类型的原始序列，以及 payload 的物理字节数。"""

    node_kinds: tuple[str, ...]
    rel_types: tuple[str, ...]
    payload_bytes: int


class GraphSnapshotRepository:
    """Persist and retrieve graph snapshots in PostgreSQL."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        snapshot: GraphSnapshot,
    ) -> GraphSnapshot:
        self._session.add(snapshot)
        await self._session.flush()
        return snapshot

    async def get(self, snapshot_id: str) -> GraphSnapshot:
        result = await self._session.execute(
            select(GraphSnapshot).where(
                GraphSnapshot.snapshot_id == snapshot_id
            )
        )
        snapshot = result.scalar_one_or_none()
        if snapshot is None:
            raise GraphSnapshotNotFoundError(f"图谱快照不存在: {snapshot_id}")
        return snapshot

    async def get_metadata(self, snapshot_id: str) -> GraphSnapshot:
        """只读元数据：defer 掉 payload，绝不把整份 JSONB 拉进内存。"""
        result = await self._session.execute(
            select(GraphSnapshot)
            .options(defer(GraphSnapshot.payload))
            .where(GraphSnapshot.snapshot_id == snapshot_id)
        )
        snapshot = result.scalar_one_or_none()
        if snapshot is None:
            raise GraphSnapshotNotFoundError(f"图谱快照不存在: {snapshot_id}")
        return snapshot

    async def list(
        self,
        *,
        page: int,
        page_size: int,
        status: str | None = None,
        label_contains: str | None = None,
        created_after: datetime | None = None,
        created_before: datetime | None = None,
        order_by: str = "created_at",
        order: str = "desc",
    ) -> tuple[list[GraphSnapshot], int]:
        filters = []
        if status is not None:
            filters.append(GraphSnapshot.status == status)
        if label_contains:
            filters.append(
                GraphSnapshot.label.ilike(
                    f"%{_escape_like(label_contains)}%",
                    escape="\\",
                )
            )
        if created_after is not None:
            filters.append(GraphSnapshot.created_at >= created_after)
        if created_before is not None:
            filters.append(GraphSnapshot.created_at <= created_before)

        total = await self._session.scalar(
            select(func.count()).select_from(GraphSnapshot).where(*filters)
        )
        column = _ORDERABLE_COLUMNS.get(order_by, GraphSnapshot.created_at)
        descending = order != "asc"
        ordering = (
            (column.desc(), GraphSnapshot.snapshot_id.desc())
            if descending
            else (column.asc(), GraphSnapshot.snapshot_id.asc())
        )
        rows = await self._session.scalars(
            select(GraphSnapshot)
            .options(defer(GraphSnapshot.payload))
            .where(*filters)
            .order_by(*ordering)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(rows.all()), int(total or 0)

    async def get_latest(self) -> GraphSnapshot | None:
        """取最近一份快照，走 ix_graph_snapshots_created_at。"""
        result = await self._session.execute(
            select(GraphSnapshot)
            .options(defer(GraphSnapshot.payload))
            .order_by(
                GraphSnapshot.created_at.desc(),
                GraphSnapshot.snapshot_id.desc(),
            )
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def get_composition(self, snapshot_id: str) -> GraphSnapshotComposition:
        """
        在数据库侧抽出节点标签与边类型序列，只回传标量字符串数组。

        调用方必须先用 ``get_metadata`` 确认快照存在且属于当前 Workspace。
        """
        row = (
            await self._session.execute(
                select(
                    func.jsonb_path_query_array(
                        GraphSnapshot.payload,
                        _NODE_KIND_PATH,
                        type_=JSONB,
                    ),
                    func.jsonb_path_query_array(
                        GraphSnapshot.payload,
                        _REL_TYPE_PATH,
                        type_=JSONB,
                    ),
                    func.pg_column_size(GraphSnapshot.payload),
                ).where(GraphSnapshot.snapshot_id == snapshot_id)
            )
        ).first()
        if row is None:
            raise GraphSnapshotNotFoundError(f"图谱快照不存在: {snapshot_id}")
        return GraphSnapshotComposition(
            node_kinds=_string_tuple(row[0]),
            rel_types=_string_tuple(row[1]),
            payload_bytes=int(row[2] or 0),
        )

    async def delete(self, snapshot_id: str) -> GraphSnapshot:
        snapshot = await self.get_metadata(snapshot_id)
        await self._session.delete(snapshot)
        await self._session.flush()
        return snapshot


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _string_tuple(value: object) -> tuple[str, ...]:
    # 不同驱动对 jsonb 返回值的处理不一致：可能已反序列化，也可能仍是 JSON 文本。
    if isinstance(value, (str, bytes)):
        try:
            value = json.loads(value)
        except ValueError:
            return ()
    if not isinstance(value, list):
        return ()
    return tuple(item for item in value if isinstance(item, str))


__all__ = [
    "GraphSnapshotComposition",
    "GraphSnapshotNotFoundError",
    "GraphSnapshotRepository",
]
