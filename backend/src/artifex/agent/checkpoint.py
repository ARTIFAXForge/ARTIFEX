"""Lease-fenced LangGraph checkpoints with authoritative-head recovery.

The LangGraph root graph always uses the logical empty checkpoint namespace.
This adapter maps that logical namespace to one physical namespace per Run
attempt, and never resolves a checkpoint through the saver's ``latest`` path.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
from collections import defaultdict
from collections.abc import AsyncIterator, Collection, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol, cast

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    DeltaChannelHistory,
    empty_checkpoint,
)
from langgraph.checkpoint.base.id import uuid6
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.agent import AgentRunLeaseRepository
from artifex.storage.postgres.workspace_scope import set_workspace_scope


_NAMESPACE_SEPARATOR = "|"
_SEED_METADATA_KEY = "artifex_seed"
_SEED_SCHEMA_VERSION = "artifex-checkpoint-seed/1.0"
_ROOT_CANDIDATE_WAIT_SECONDS = 5.0
_LANGGRAPH_NULL_TASK_ID = "00000000-0000-0000-0000-000000000000"


class CheckpointContractError(RuntimeError):
    """The caller or injected port violated the checkpoint contract."""


class CheckpointLeaseLostError(CheckpointContractError):
    """The Worker no longer owns the exact active Run lease."""


class CheckpointBootstrapError(CheckpointContractError):
    """An authoritative checkpoint could not be seeded into a new attempt."""


@dataclass(frozen=True, slots=True)
class RunLeaseFence:
    """Detached identity required for every lease-authorized operation."""

    workspace_id: str
    run_id: str
    worker_id: str
    attempt_count: int

    def __post_init__(self) -> None:
        for field_name in ("workspace_id", "run_id", "worker_id"):
            if not getattr(self, field_name):
                raise ValueError(f"{field_name} cannot be empty")
        if self.attempt_count < 1:
            raise ValueError("attempt_count must be positive")


@dataclass(frozen=True, slots=True)
class AuthoritativeCheckpointHead:
    """Exact AgentRun checkpoint-head tuple used for recovery."""

    namespace: str
    checkpoint_id: str
    attempt_count: int
    version: int

    def __post_init__(self) -> None:
        if not self.namespace:
            raise ValueError("checkpoint namespace cannot be empty")
        if not self.checkpoint_id:
            raise ValueError("checkpoint_id cannot be empty")
        if self.attempt_count < 1:
            raise ValueError("checkpoint attempt_count must be positive")
        if self.version < 1:
            raise ValueError("checkpoint head version must be positive")


class RunLeaseCheckpointHeadPort(Protocol):
    """Short-transaction boundary implemented by the future Agent Worker.

    ``hold_run_lease`` keeps the exact lease row locked across a bounded Saver
    write. ``publish_checkpoint_head`` must atomically validate the full fence,
    including ``locked_until > database_now()``, and CAS the expected head
    version. Returning ``None`` means either the lease or CAS was lost.
    """

    def hold_run_lease(
        self,
        fence: RunLeaseFence,
    ) -> AbstractAsyncContextManager[None]: ...

    async def is_run_lease_active(self, fence: RunLeaseFence) -> bool: ...

    async def publish_checkpoint_head(
        self,
        fence: RunLeaseFence,
        *,
        checkpoint_namespace: str,
        checkpoint_id: str,
        expected_head_version: int | None,
    ) -> int | None: ...


class PostgresRunLeaseCheckpointHeadPort:
    """Bridge checkpoint callbacks to independent, fenced SQL transactions."""

    def __init__(self, session_factory: AsyncSessionFactory) -> None:
        self._session_factory = session_factory

    @asynccontextmanager
    async def hold_run_lease(
        self,
        fence: RunLeaseFence,
    ) -> AsyncIterator[None]:
        async with self._session_factory() as session:
            set_workspace_scope(session, fence.workspace_id)
            repository = AgentRunLeaseRepository(session)
            try:
                claim = await repository.validate_run_lease(
                    workspace_id=fence.workspace_id,
                    run_id=fence.run_id,
                    worker_id=fence.worker_id,
                    attempt_count=fence.attempt_count,
                )
                if claim is None:
                    await session.rollback()
                    raise CheckpointLeaseLostError(
                        "the exact Run lease is no longer active"
                    )
                yield
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    async def is_run_lease_active(self, fence: RunLeaseFence) -> bool:
        async with self._session_factory() as session:
            set_workspace_scope(session, fence.workspace_id)
            repository = AgentRunLeaseRepository(session)
            try:
                claim = await repository.validate_run_lease(
                    workspace_id=fence.workspace_id,
                    run_id=fence.run_id,
                    worker_id=fence.worker_id,
                    attempt_count=fence.attempt_count,
                )
                if claim is None:
                    await session.rollback()
                    return False
                await session.commit()
                return True
            except BaseException:
                await session.rollback()
                raise

    async def publish_checkpoint_head(
        self,
        fence: RunLeaseFence,
        *,
        checkpoint_namespace: str,
        checkpoint_id: str,
        expected_head_version: int | None,
    ) -> int | None:
        async with self._session_factory() as session:
            set_workspace_scope(session, fence.workspace_id)
            repository = AgentRunLeaseRepository(session)
            try:
                version = await repository.publish_checkpoint_head(
                    workspace_id=fence.workspace_id,
                    run_id=fence.run_id,
                    worker_id=fence.worker_id,
                    attempt_count=fence.attempt_count,
                    checkpoint_namespace=checkpoint_namespace,
                    checkpoint_id=checkpoint_id,
                    expected_head_version=expected_head_version,
                )
                if version is None:
                    await session.rollback()
                    return None
                await session.commit()
                return version
            except BaseException:
                await session.rollback()
                raise


@dataclass(slots=True)
class _PublishedHeadState:
    version: int | None
    checkpoint_id: str | None
    lock: asyncio.Lock


@dataclass(slots=True)
class _RootCandidateState:
    """Synchronize task writes with an async root checkpoint save."""

    persisted: asyncio.Event
    error: BaseException | None = None


def checkpoint_attempt_namespace(run_id: str, attempt_count: int) -> str:
    """Return the physical namespace owned by one Run attempt."""

    if not run_id:
        raise ValueError("run_id cannot be empty")
    if _NAMESPACE_SEPARATOR in run_id:
        raise ValueError("run_id cannot contain the checkpoint namespace separator")
    if attempt_count < 1:
        raise ValueError("attempt_count must be positive")
    return f"run:{run_id}:attempt:{attempt_count}"


def create_strict_checkpoint_serializer(
    *,
    allowed_modules: Collection[tuple[str, ...]] = (),
) -> JsonPlusSerializer:
    """Create a no-pickle serializer with an explicit constructor allowlist."""

    allowlist = tuple(tuple(part for part in module) for module in allowed_modules)
    return JsonPlusSerializer(
        pickle_fallback=False,
        allowed_json_modules=allowlist,
        allowed_msgpack_modules=allowlist,
    )


class FencedCheckpointAdapter(BaseCheckpointSaver[str]):
    """Attempt-scoped async checkpointer guarded by a Run lease and head CAS.

    The root graph sees ``checkpoint_ns == ""`` because LangGraph normalizes
    root configs to that value. The delegate sees the physical attempt
    namespace. Nested logical namespaces are placed below the attempt prefix.
    """

    def __init__(
        self,
        delegate: BaseCheckpointSaver[str],
        port: RunLeaseCheckpointHeadPort,
        fence: RunLeaseFence,
        *,
        expected_head_version: int | None,
        allowed_modules: Collection[tuple[str, ...]] = (),
    ) -> None:
        if expected_head_version is not None and expected_head_version < 1:
            raise ValueError("expected_head_version must be positive or None")
        super().__init__(
            serde=create_strict_checkpoint_serializer(
                allowed_modules=allowed_modules,
            )
        )
        self._delegate = copy.copy(delegate)
        self._delegate.serde = self.serde
        self._port = port
        self._fence = fence
        self._physical_root_namespace = checkpoint_attempt_namespace(
            fence.run_id,
            fence.attempt_count,
        )
        self._published = _PublishedHeadState(
            version=expected_head_version,
            checkpoint_id=None,
            lock=asyncio.Lock(),
        )
        # LangGraph schedules ``aput`` and ``aput_writes`` independently. A
        # task can therefore try to persist pending writes for the next root
        # checkpoint before that checkpoint's ``aput`` has returned. Keep a
        # short-lived rendezvous so the write waits for the physical row.
        self._root_candidates: dict[str, _RootCandidateState] = {}

    @property
    def physical_root_namespace(self) -> str:
        return self._physical_root_namespace

    @property
    def published_head_version(self) -> int | None:
        return self._published.version

    @property
    def published_checkpoint_id(self) -> str | None:
        return self._published.checkpoint_id

    def with_allowlist(
        self,
        extra_allowlist: Collection[tuple[str, ...]],
    ) -> FencedCheckpointAdapter:
        """Keep LangGraph's schema-derived allowlist strict on the delegate."""

        clone = cast(
            FencedCheckpointAdapter,
            super().with_allowlist(extra_allowlist),
        )
        if clone is self:
            return self
        clone._delegate = copy.copy(self._delegate)
        clone._delegate.serde = clone.serde
        return clone

    async def bootstrap_attempt(
        self,
        source_head: AuthoritativeCheckpointHead | None,
    ) -> RunnableConfig:
        """Materialize and publish one root seed for the current attempt.

        An existing source is fetched by its complete authoritative tuple.
        Its native parent is intentionally reset; provenance records the
        source coordinate, hash, metadata, and previous parent coordinate.
        All channel versions are passed as ``new_versions`` so the delegate
        writes every non-inline channel value into the new namespace.
        """

        async with self._published.lock:
            if self._published.checkpoint_id is not None:
                raise CheckpointBootstrapError(
                    "the current checkpoint attempt is already bootstrapped"
                )
            await self._assert_active_lease()
            source_tuple = await self._load_bootstrap_source(source_head)
            seed_checkpoint, seed_metadata, pending_writes = self._build_seed(
                source_head,
                source_tuple,
            )
            physical_root: RunnableConfig = {
                "configurable": {
                    "thread_id": self._fence.run_id,
                    "checkpoint_ns": self._physical_root_namespace,
                }
            }
            candidate = await self._delegate.aput(
                physical_root,
                seed_checkpoint,
                seed_metadata,
                dict(seed_checkpoint["channel_versions"]),
            )
            candidate_id = self._require_candidate_config(
                candidate,
                expected_physical_namespace=self._physical_root_namespace,
                expected_checkpoint_id=seed_checkpoint["id"],
            )
            await self._copy_pending_writes(candidate, pending_writes)
            await self._publish_root_candidate(candidate_id)
            return self._to_logical_config(candidate)

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        """Fetch only an exact checkpoint; the delegate's latest path is banned."""

        logical = self._parse_config(config, require_checkpoint_id=True)
        self._require_authoritative_root(logical)
        await self._assert_active_lease()
        saved = await self._delegate.aget_tuple(self._to_physical_config(config))
        return self._to_logical_tuple(saved) if saved is not None else None

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        """List only within this Run attempt; global listing is forbidden."""

        if config is None:
            raise CheckpointContractError(
                "checkpoint listing requires an attempt-scoped config"
            )
        self._parse_config(config, require_checkpoint_id=False)
        physical_before = None
        if before is not None:
            self._parse_config(before, require_checkpoint_id=True)
            physical_before = self._to_physical_config(before)
        await self._assert_active_lease()
        async for item in self._delegate.alist(
            self._to_physical_config(config),
            filter=filter,
            before=physical_before,
            limit=limit,
        ):
            yield self._to_logical_tuple(item)

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        logical = self._parse_config(config, require_checkpoint_id=True)
        checkpoint_id = checkpoint.get("id")
        if not isinstance(checkpoint_id, str) or not checkpoint_id:
            raise CheckpointContractError("checkpoint candidate must have an id")

        if logical.namespace:
            await self._assert_active_lease()
            candidate = await self._delegate.aput(
                self._to_physical_config(config),
                checkpoint,
                metadata,
                new_versions,
            )
            self._require_candidate_config(
                candidate,
                expected_physical_namespace=self._physical_namespace(
                    logical.namespace
                ),
                expected_checkpoint_id=checkpoint_id,
            )
            await self._assert_active_lease()
            return self._to_logical_config(candidate)

        async with self._published.lock:
            self._require_authoritative_root(logical)
            await self._assert_active_lease()
            candidate_state = _RootCandidateState(persisted=asyncio.Event())
            self._root_candidates[checkpoint_id] = candidate_state
            try:
                candidate = await self._delegate.aput(
                    self._to_physical_config(config),
                    checkpoint,
                    metadata,
                    new_versions,
                )
                candidate_id = self._require_candidate_config(
                    candidate,
                    expected_physical_namespace=self._physical_root_namespace,
                    expected_checkpoint_id=checkpoint_id,
                )
                candidate_state.persisted.set()
                await self._publish_root_candidate(candidate_id)
                return self._to_logical_config(candidate)
            except BaseException as error:
                candidate_state.error = error
                raise
            finally:
                candidate_state.persisted.set()
                self._root_candidates.pop(checkpoint_id, None)

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        logical = self._parse_config(config, require_checkpoint_id=True)
        if not task_id:
            raise CheckpointContractError("checkpoint write task_id cannot be empty")
        if not logical.namespace:
            await self._await_root_candidate(config, logical.checkpoint_id)
        # The exact RunLease row stays locked while this bounded Saver call
        # writes to its separate connection. A replacement attempt cannot
        # claim the Run between validation and the physical pending write.
        async with self._port.hold_run_lease(self._fence):
            await self._delegate.aput_writes(
                self._to_physical_config(config),
                writes,
                task_id,
                task_path,
            )

    async def _await_root_candidate(
        self,
        config: RunnableConfig,
        checkpoint_id: str | None,
    ) -> None:
        """Wait for an in-flight root ``aput`` before writing task values."""

        if checkpoint_id is None:
            raise CheckpointContractError(
                "root pending writes require an exact checkpoint id"
            )
        if checkpoint_id == self._published.checkpoint_id:
            return
        # The executor may schedule this write just before the corresponding
        # ``aput`` coroutine gets its first turn, so the candidate map can be
        # populated slightly after this method starts. Poll both the map and
        # the exact physical row for a short, bounded hand-off window.
        deadline = asyncio.get_running_loop().time() + _ROOT_CANDIDATE_WAIT_SECONDS
        physical_config = self._to_physical_config(config)
        while True:
            candidate = self._root_candidates.get(checkpoint_id)
            if candidate is not None:
                await candidate.persisted.wait()
                if candidate.error is not None:
                    raise CheckpointContractError(
                        "root checkpoint candidate could not be persisted"
                    ) from candidate.error
                return

            # LangGraph can flush pending writes for an older root checkpoint
            # at graph exit, after a newer root is already authoritative. That
            # older exact row is still valid within this fenced attempt.
            saved = await self._delegate.aget_tuple(physical_config)
            if saved is not None:
                return
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                break
            await asyncio.sleep(min(0.01, remaining))
        raise CheckpointContractError(
            "root checkpoint config is not the current attempt"
        )

    async def aget_delta_channel_history(
        self,
        *,
        config: RunnableConfig,
        channels: Sequence[str],
    ) -> Mapping[str, DeltaChannelHistory]:
        logical = self._parse_config(config, require_checkpoint_id=True)
        self._require_authoritative_root(logical)
        await self._assert_active_lease()
        return await self._delegate.aget_delta_channel_history(
            config=self._to_physical_config(config),
            channels=channels,
        )

    def get_next_version(self, current: str | None, channel: None) -> str:
        return self._delegate.get_next_version(current, channel)

    async def _load_bootstrap_source(
        self,
        source_head: AuthoritativeCheckpointHead | None,
    ) -> CheckpointTuple | None:
        if source_head is None:
            if self._published.version is not None:
                raise CheckpointBootstrapError(
                    "a non-empty authoritative head requires an exact source"
                )
            return None
        expected_source_namespace = checkpoint_attempt_namespace(
            self._fence.run_id,
            source_head.attempt_count,
        )
        if source_head.namespace != expected_source_namespace:
            raise CheckpointBootstrapError(
                "source checkpoint namespace does not match its Run attempt"
            )
        if source_head.attempt_count >= self._fence.attempt_count:
            raise CheckpointBootstrapError(
                "source checkpoint must belong to an older Run attempt"
            )
        if source_head.version != self._published.version:
            raise CheckpointBootstrapError(
                "source checkpoint version does not match the expected head version"
            )
        source_config: RunnableConfig = {
            "configurable": {
                "thread_id": self._fence.run_id,
                "checkpoint_ns": source_head.namespace,
                "checkpoint_id": source_head.checkpoint_id,
            }
        }
        source_tuple = await self._delegate.aget_tuple(source_config)
        if source_tuple is None:
            raise CheckpointBootstrapError(
                "the exact authoritative source checkpoint does not exist"
            )
        coordinate = self._physical_coordinate(source_tuple.config)
        if coordinate != (
            self._fence.run_id,
            source_head.namespace,
            source_head.checkpoint_id,
        ):
            raise CheckpointBootstrapError(
                "the saver returned a different source checkpoint"
            )
        return source_tuple

    def _build_seed(
        self,
        source_head: AuthoritativeCheckpointHead | None,
        source_tuple: CheckpointTuple | None,
    ) -> tuple[Checkpoint, CheckpointMetadata, list[tuple[str, str, Any]]]:
        if source_head is None or source_tuple is None:
            checkpoint = copy.deepcopy(empty_checkpoint())
            metadata: dict[str, Any] = {
                "source": "input",
                "step": -2,
                "parents": {},
                _SEED_METADATA_KEY: {
                    "schema_version": _SEED_SCHEMA_VERSION,
                    "source": None,
                },
            }
            pending_writes: list[tuple[str, str, Any]] = []
        else:
            checkpoint = copy.deepcopy(source_tuple.checkpoint)
            source_parent = (
                self._physical_coordinate_dict(source_tuple.parent_config)
                if source_tuple.parent_config is not None
                else None
            )
            metadata = {
                "source": "fork",
                "step": source_tuple.metadata.get("step", -1),
                "parents": {},
                _SEED_METADATA_KEY: {
                    "schema_version": _SEED_SCHEMA_VERSION,
                    "source": {
                        "namespace": source_head.namespace,
                        "checkpoint_id": source_head.checkpoint_id,
                        "attempt_count": source_head.attempt_count,
                        "head_version": source_head.version,
                        "tuple_sha256": self._checkpoint_tuple_digest(source_tuple),
                    },
                    "source_parent": source_parent,
                    "source_metadata": copy.deepcopy(source_tuple.metadata),
                },
            }
            pending_writes = _normalize_agent_pending_writes(
                copy.deepcopy(source_tuple.pending_writes or [])
            )

        if source_tuple is None:
            checkpoint["id"] = str(uuid6())
        checkpoint["ts"] = datetime.now(UTC).isoformat()
        return (
            cast(Checkpoint, checkpoint),
            cast(CheckpointMetadata, metadata),
            pending_writes,
        )
    async def _copy_pending_writes(
        self,
        seed_config: RunnableConfig,
        pending_writes: Sequence[tuple[str, str, Any]],
    ) -> None:
        grouped: dict[str, list[tuple[str, Any]]] = defaultdict(list)
        for task_id, channel, value in pending_writes:
            if not task_id or not channel:
                raise CheckpointBootstrapError(
                    "source checkpoint contains an invalid pending write"
                )
            grouped[task_id].append((channel, value))
        for task_id, writes in grouped.items():
            await self._delegate.aput_writes(seed_config, writes, task_id)

    async def _publish_root_candidate(self, checkpoint_id: str) -> None:
        expected = self._published.version
        next_version = await self._port.publish_checkpoint_head(
            self._fence,
            checkpoint_namespace=self._physical_root_namespace,
            checkpoint_id=checkpoint_id,
            expected_head_version=expected,
        )
        required_version = 1 if expected is None else expected + 1
        if next_version is None:
            raise CheckpointLeaseLostError(
                "checkpoint head publication lost its lease or CAS"
            )
        if next_version != required_version:
            raise CheckpointContractError(
                "checkpoint head port returned a non-monotonic version"
            )
        self._published.version = next_version
        self._published.checkpoint_id = checkpoint_id

    async def _assert_active_lease(self) -> None:
        if await self._port.is_run_lease_active(self._fence) is not True:
            raise CheckpointLeaseLostError("the exact Run lease is no longer active")

    def _require_authoritative_root(self, coordinate: _LogicalCoordinate) -> None:
        if coordinate.namespace:
            return
        if self._published.checkpoint_id is None:
            raise CheckpointContractError(
                "the current checkpoint attempt has no published seed"
            )
        if coordinate.checkpoint_id != self._published.checkpoint_id:
            raise CheckpointContractError(
                "root checkpoint config is not the current authoritative head"
            )

    def _require_candidate_config(
        self,
        config: RunnableConfig,
        *,
        expected_physical_namespace: str,
        expected_checkpoint_id: str,
    ) -> str:
        coordinate = self._physical_coordinate(config)
        if coordinate != (
            self._fence.run_id,
            expected_physical_namespace,
            expected_checkpoint_id,
        ):
            raise CheckpointContractError(
                "the saver returned an unexpected checkpoint candidate config"
            )
        return coordinate[2]

    def _parse_config(
        self,
        config: RunnableConfig,
        *,
        require_checkpoint_id: bool,
    ) -> _LogicalCoordinate:
        configurable = config.get("configurable")
        if not isinstance(configurable, dict):
            raise CheckpointContractError("checkpoint config is missing configurable")
        thread_id = configurable.get("thread_id")
        if thread_id != self._fence.run_id:
            raise CheckpointContractError(
                "checkpoint thread_id does not match the fenced Run"
            )
        namespace = configurable.get("checkpoint_ns", "")
        if not isinstance(namespace, str):
            raise CheckpointContractError("checkpoint_ns must be a string")
        if namespace == self._physical_root_namespace or namespace.startswith(
            f"{self._physical_root_namespace}{_NAMESPACE_SEPARATOR}"
        ):
            raise CheckpointContractError(
                "LangGraph configs must use logical, not physical, namespaces"
            )
        checkpoint_id = configurable.get("checkpoint_id")
        if require_checkpoint_id and (
            not isinstance(checkpoint_id, str) or not checkpoint_id
        ):
            raise CheckpointContractError(
                "an exact checkpoint_id is required; Saver latest is forbidden"
            )
        if checkpoint_id is not None and not isinstance(checkpoint_id, str):
            raise CheckpointContractError("checkpoint_id must be a string")
        return _LogicalCoordinate(namespace, checkpoint_id)

    def _to_physical_config(self, config: RunnableConfig) -> RunnableConfig:
        coordinate = self._parse_config(config, require_checkpoint_id=False)
        configurable = dict(config.get("configurable", {}))
        configurable["thread_id"] = self._fence.run_id
        configurable["checkpoint_ns"] = self._physical_namespace(
            coordinate.namespace
        )
        return {**config, "configurable": configurable}

    def _to_logical_config(self, config: RunnableConfig) -> RunnableConfig:
        configurable = config.get("configurable")
        if not isinstance(configurable, dict):
            raise CheckpointContractError(
                "the saver returned a config without configurable"
            )
        thread_id = configurable.get("thread_id")
        if thread_id != self._fence.run_id:
            raise CheckpointContractError(
                "the saver returned a checkpoint from another Run"
            )
        namespace = configurable.get("checkpoint_ns")
        if not isinstance(namespace, str):
            raise CheckpointContractError(
                "the saver returned an invalid checkpoint namespace"
            )
        logical_namespace = self._logical_namespace(namespace)
        logical_configurable = dict(configurable)
        logical_configurable["checkpoint_ns"] = logical_namespace
        return {**config, "configurable": logical_configurable}

    def _to_logical_tuple(self, value: CheckpointTuple) -> CheckpointTuple:
        return CheckpointTuple(
            config=self._to_logical_config(value.config),
            checkpoint=value.checkpoint,
            metadata=value.metadata,
            parent_config=(
                self._to_logical_config(value.parent_config)
                if value.parent_config is not None
                else None
            ),
            pending_writes=value.pending_writes,
        )

    def _physical_namespace(self, logical_namespace: str) -> str:
        if not logical_namespace:
            return self._physical_root_namespace
        return (
            f"{self._physical_root_namespace}"
            f"{_NAMESPACE_SEPARATOR}{logical_namespace}"
        )

    def _logical_namespace(self, physical_namespace: str) -> str:
        if physical_namespace == self._physical_root_namespace:
            return ""
        prefix = f"{self._physical_root_namespace}{_NAMESPACE_SEPARATOR}"
        if physical_namespace.startswith(prefix):
            return physical_namespace[len(prefix) :]
        raise CheckpointContractError(
            "the saver returned a checkpoint outside the current attempt"
        )

    def _physical_coordinate(
        self,
        config: RunnableConfig,
    ) -> tuple[str, str, str]:
        configurable = config.get("configurable")
        if not isinstance(configurable, dict):
            raise CheckpointContractError(
                "checkpoint config is missing configurable"
            )
        thread_id = configurable.get("thread_id")
        namespace = configurable.get("checkpoint_ns")
        checkpoint_id = configurable.get("checkpoint_id")
        if not all(isinstance(item, str) and item for item in (
            thread_id,
            namespace,
            checkpoint_id,
        )):
            raise CheckpointContractError(
                "physical checkpoint coordinates must be exact"
            )
        return cast(tuple[str, str, str], (thread_id, namespace, checkpoint_id))

    def _physical_coordinate_dict(
        self,
        config: RunnableConfig,
    ) -> dict[str, str]:
        thread_id, namespace, checkpoint_id = self._physical_coordinate(config)
        return {
            "thread_id": thread_id,
            "namespace": namespace,
            "checkpoint_id": checkpoint_id,
        }

    def _checkpoint_tuple_digest(self, value: CheckpointTuple) -> str:
        digest = hashlib.sha256()
        parts: tuple[Any, ...] = (
            self._physical_coordinate_dict(value.config),
            value.checkpoint,
            value.metadata,
            (
                self._physical_coordinate_dict(value.parent_config)
                if value.parent_config is not None
                else None
            ),
            value.pending_writes or [],
        )
        for part in parts:
            type_tag, payload = self.serde.dumps_typed(part)
            encoded_tag = type_tag.encode("utf-8")
            digest.update(len(encoded_tag).to_bytes(4, "big"))
            digest.update(encoded_tag)
            digest.update(len(payload).to_bytes(8, "big"))
            digest.update(payload)
        return digest.hexdigest()


def _normalize_agent_pending_writes(
    pending_writes: list[tuple[str, str, Any]],
) -> list[tuple[str, str, Any]]:
    """Collapse stale null-task writes for the Agent LastValue channel.

    Older workers added the refreshed authorization snapshot as a Command
    update while resuming an interrupt. If that attempt crashed, the
    checkpoint could carry several NULL_TASK_ID writes for the same
    ``authorization`` channel. LangGraph correctly rejects those values as a
    concurrent LastValue update. The latest snapshot is the only meaningful
    value, so retain its position and discard stale duplicates while keeping
    all other pending writes untouched.
    """

    latest_index: int | None = None
    normalized: list[tuple[str, str, Any]] = []
    for task_id, channel, value in pending_writes:
        if task_id == _LANGGRAPH_NULL_TASK_ID and channel == "authorization":
            if latest_index is None:
                latest_index = len(normalized)
                normalized.append((task_id, channel, value))
            else:
                normalized[latest_index] = (task_id, channel, value)
            continue
        normalized.append((task_id, channel, value))
    return normalized


@dataclass(frozen=True, slots=True)
class _LogicalCoordinate:
    namespace: str
    checkpoint_id: str | None


__all__ = [
    "AuthoritativeCheckpointHead",
    "CheckpointBootstrapError",
    "CheckpointContractError",
    "CheckpointLeaseLostError",
    "FencedCheckpointAdapter",
    "PostgresRunLeaseCheckpointHeadPort",
    "RunLeaseCheckpointHeadPort",
    "RunLeaseFence",
    "checkpoint_attempt_namespace",
    "create_strict_checkpoint_serializer",
]
