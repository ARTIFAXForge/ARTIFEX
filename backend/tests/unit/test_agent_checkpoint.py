from __future__ import annotations

import asyncio
import copy
from collections import deque
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, TypedDict, cast

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import Checkpoint, empty_checkpoint
from langgraph.checkpoint.base.id import uuid6
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.pregel._loop import NULL_TASK_ID
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Interrupt, Send, interrupt

from artifex.agent.checkpoint import (
    AuthoritativeCheckpointHead,
    CheckpointBootstrapError,
    CheckpointContractError,
    CheckpointLeaseLostError,
    FencedCheckpointAdapter,
    RunLeaseFence,
    checkpoint_attempt_namespace,
    create_strict_checkpoint_serializer,
)


RUN_ID = "agrun_checkpoint_001"
WORKSPACE_ID = "ws_checkpoint_001"
WORKER_ID = "agent-worker-001"


class FakeCheckpointPort:
    def __init__(self, version: int | None) -> None:
        self.version = version
        self.active = True
        self.active_results: deque[bool] = deque()
        self.lease_checks: list[RunLeaseFence] = []
        self.publications: list[dict[str, Any]] = []
        self.reject_publication = False

    @asynccontextmanager
    async def hold_run_lease(self, fence: RunLeaseFence):
        self.lease_checks.append(fence)
        active = self.active_results.popleft() if self.active_results else self.active
        if not active:
            raise CheckpointLeaseLostError("the exact Run lease is no longer active")
        yield

    async def is_run_lease_active(self, fence: RunLeaseFence) -> bool:
        self.lease_checks.append(fence)
        if self.active_results:
            return self.active_results.popleft()
        return self.active

    async def publish_checkpoint_head(
        self,
        fence: RunLeaseFence,
        *,
        checkpoint_namespace: str,
        checkpoint_id: str,
        expected_head_version: int | None,
    ) -> int | None:
        self.publications.append(
            {
                "fence": fence,
                "checkpoint_namespace": checkpoint_namespace,
                "checkpoint_id": checkpoint_id,
                "expected_head_version": expected_head_version,
            }
        )
        if self.reject_publication or expected_head_version != self.version:
            return None
        self.version = 1 if self.version is None else self.version + 1
        return self.version


def _fence(attempt_count: int) -> RunLeaseFence:
    return RunLeaseFence(
        workspace_id=WORKSPACE_ID,
        run_id=RUN_ID,
        worker_id=WORKER_ID,
        attempt_count=attempt_count,
    )


def _logical_config(checkpoint_id: str | None = None) -> dict[str, Any]:
    configurable: dict[str, Any] = {
        "thread_id": RUN_ID,
        "checkpoint_ns": "",
    }
    if checkpoint_id is not None:
        configurable["checkpoint_id"] = checkpoint_id
    return {"configurable": configurable}


def _physical_config(
    attempt_count: int,
    checkpoint_id: str | None = None,
) -> dict[str, Any]:
    configurable: dict[str, Any] = {
        "thread_id": RUN_ID,
        "checkpoint_ns": checkpoint_attempt_namespace(RUN_ID, attempt_count),
    }
    if checkpoint_id is not None:
        configurable["checkpoint_id"] = checkpoint_id
    return {"configurable": configurable}


async def _empty_adapter(
    *,
    raw: InMemorySaver | None = None,
) -> tuple[FencedCheckpointAdapter, InMemorySaver, FakeCheckpointPort, dict[str, Any]]:
    saver = raw or InMemorySaver()
    port = FakeCheckpointPort(None)
    adapter = FencedCheckpointAdapter(
        saver,
        port,
        _fence(1),
        expected_head_version=None,
    )
    seed_config = await adapter.bootstrap_attempt(None)
    return adapter, saver, port, cast(dict[str, Any], seed_config)


@dataclass
class _UntrustedCheckpointValue:
    value: str


def test_strict_serializer_disables_pickle_and_requires_an_explicit_allowlist() -> None:
    strict = create_strict_checkpoint_serializer()
    encoded = strict.dumps_typed(_UntrustedCheckpointValue("secret"))

    decoded = strict.loads_typed(encoded)

    assert strict.pickle_fallback is False
    assert decoded == {"value": "secret"}
    assert not isinstance(decoded, _UntrustedCheckpointValue)

    allowed = create_strict_checkpoint_serializer(
        allowed_modules=(
            (
                _UntrustedCheckpointValue.__module__,
                _UntrustedCheckpointValue.__name__,
            ),
        )
    )
    allowed_decoded = allowed.loads_typed(
        allowed.dumps_typed(_UntrustedCheckpointValue("allowed"))
    )
    assert allowed_decoded == _UntrustedCheckpointValue("allowed")


def test_adapter_rejects_latest_and_wrong_run_before_touching_the_port() -> None:
    port = FakeCheckpointPort(None)
    adapter = FencedCheckpointAdapter(
        InMemorySaver(),
        port,
        _fence(1),
        expected_head_version=None,
    )

    with pytest.raises(CheckpointContractError, match="latest is forbidden"):
        asyncio.run(adapter.aget_tuple(_logical_config()))
    with pytest.raises(CheckpointContractError, match="fenced Run"):
        asyncio.run(
            adapter.aget_tuple(
                {
                    "configurable": {
                        "thread_id": "another-run",
                        "checkpoint_ns": "",
                        "checkpoint_id": "checkpoint-1",
                    }
                }
            )
        )

    assert not port.lease_checks


def test_bootstrap_copies_full_tuple_and_publishes_only_the_new_seed() -> None:
    async def run() -> None:
        raw = InMemorySaver(serde=create_strict_checkpoint_serializer())
        source_namespace = checkpoint_attempt_namespace(RUN_ID, 1)
        parent = cast(Checkpoint, empty_checkpoint())
        parent["id"] = str(uuid6())
        parent["channel_values"] = {"state": {"turn": 1}}
        parent["channel_versions"] = {"state": "0001"}
        parent_config = await raw.aput(
            _physical_config(1),
            parent,
            {"source": "loop", "step": 3, "parents": {}},
            dict(parent["channel_versions"]),
        )

        source = copy.deepcopy(parent)
        source["id"] = str(uuid6())
        source["ts"] = "2026-08-13T08:00:00+00:00"
        source["channel_values"] = {
            "state": {"turn": 2, "messages": ["resume here"]},
            "primitive": "inline-value",
            "__pregel_tasks": [Send("review", {"action_id": "act_001"})],
        }
        source["channel_versions"] = {
            "state": "0002",
            "primitive": "0001",
            "__pregel_tasks": "0001",
        }
        source["versions_seen"] = {
            "planner": {"state": "0002", "primitive": "0001"}
        }
        source["pending_sends"] = [
            Send("review", {"action_id": "act_pending"})
        ]
        source["updated_channels"] = ["state", "__pregel_tasks"]
        source_config = await raw.aput(
            parent_config,
            source,
            {
                "source": "loop",
                "step": 4,
                "parents": {source_namespace: parent["id"]},
                "run_id": "langgraph-run-001",
            },
            dict(source["channel_versions"]),
        )
        task_1 = "00000000-0000-0000-0000-000000000001"
        task_2 = "00000000-0000-0000-0000-000000000002"
        await raw.aput_writes(
            source_config,
            [
                ("__interrupt__", Interrupt({"question": "continue?"}, "int-1")),
                ("custom", {"pending": True}),
            ],
            task_1,
            "planner",
        )
        await raw.aput_writes(
            source_config,
            [("result", ["one", "two"])],
            task_2,
            "review",
        )
        original = await raw.aget_tuple(source_config)
        assert original is not None

        port = FakeCheckpointPort(7)
        adapter = FencedCheckpointAdapter(
            raw,
            port,
            _fence(2),
            expected_head_version=7,
        )
        logical_seed = await adapter.bootstrap_attempt(
            AuthoritativeCheckpointHead(
                namespace=source_namespace,
                checkpoint_id=source["id"],
                attempt_count=1,
                version=7,
            )
        )

        seed_id = logical_seed["configurable"]["checkpoint_id"]
        assert logical_seed == _logical_config(seed_id)
        # LangGraph task ids are derived from the checkpoint id. Keeping it
        # across namespaces makes the copied pending writes addressable.
        assert seed_id == source["id"]
        assert port.version == 8
        assert port.publications == [
            {
                "fence": _fence(2),
                "checkpoint_namespace": checkpoint_attempt_namespace(RUN_ID, 2),
                "checkpoint_id": seed_id,
                "expected_head_version": 7,
            }
        ]

        seeded = await raw.aget_tuple(_physical_config(2, seed_id))
        assert seeded is not None
        assert seeded.parent_config is None
        for key in (
            "v",
            "channel_values",
            "channel_versions",
            "versions_seen",
            "pending_sends",
            "updated_channels",
        ):
            assert seeded.checkpoint[key] == original.checkpoint[key]
        assert seeded.pending_writes == original.pending_writes
        provenance = seeded.metadata["artifex_seed"]
        assert provenance["source"] == {
            "namespace": source_namespace,
            "checkpoint_id": source["id"],
            "attempt_count": 1,
            "head_version": 7,
            "tuple_sha256": provenance["source"]["tuple_sha256"],
        }
        assert len(provenance["source"]["tuple_sha256"]) == 64
        assert provenance["source_parent"] == {
            "thread_id": RUN_ID,
            "namespace": source_namespace,
            "checkpoint_id": parent["id"],
        }
        assert provenance["source_metadata"] == original.metadata
        assert seeded.metadata["parents"] == {}

        through_adapter = await adapter.aget_tuple(_logical_config(seed_id))
        assert through_adapter is not None
        assert through_adapter.config == _logical_config(seed_id)
        assert through_adapter.parent_config is None

    asyncio.run(run())


def test_bootstrap_fails_closed_for_a_missing_or_non_previous_source() -> None:
    async def run() -> None:
        port = FakeCheckpointPort(4)
        adapter = FencedCheckpointAdapter(
            InMemorySaver(),
            port,
            _fence(2),
            expected_head_version=4,
        )
        source = AuthoritativeCheckpointHead(
            namespace=checkpoint_attempt_namespace(RUN_ID, 1),
            checkpoint_id="missing",
            attempt_count=1,
            version=4,
        )
        with pytest.raises(CheckpointBootstrapError, match="does not exist"):
            await adapter.bootstrap_attempt(source)
        assert not port.publications

        same_attempt = AuthoritativeCheckpointHead(
            namespace=checkpoint_attempt_namespace(RUN_ID, 2),
            checkpoint_id="checkpoint-2",
            attempt_count=2,
            version=4,
        )
        with pytest.raises(CheckpointBootstrapError, match="older Run attempt"):
            await adapter.bootstrap_attempt(same_attempt)
        assert not port.publications

    asyncio.run(run())


def test_aput_maps_root_namespace_and_cas_publishes_in_order() -> None:
    async def run() -> None:
        adapter, raw, port, seed_config = await _empty_adapter()
        saved_seed = await adapter.aget_tuple(seed_config)
        assert saved_seed is not None
        candidate = copy.deepcopy(saved_seed.checkpoint)
        candidate["id"] = str(uuid6())
        candidate["channel_values"] = {"state": {"turn": 1}}
        candidate["channel_versions"] = {"state": "0001"}

        next_config = await adapter.aput(
            seed_config,
            candidate,
            {"source": "loop", "step": 0, "parents": {}},
            dict(candidate["channel_versions"]),
        )

        assert next_config == _logical_config(candidate["id"])
        assert adapter.published_checkpoint_id == candidate["id"]
        assert adapter.published_head_version == 2
        assert port.publications[-1]["expected_head_version"] == 1
        physical = await raw.aget_tuple(_physical_config(1, candidate["id"]))
        assert physical is not None
        assert physical.checkpoint["channel_values"] == {
            "state": {"turn": 1}
        }

    asyncio.run(run())


def test_failed_head_cas_leaves_candidate_unpublished_and_unreadable() -> None:
    async def run() -> None:
        adapter, raw, port, seed_config = await _empty_adapter()
        seed_id = seed_config["configurable"]["checkpoint_id"]
        saved_seed = await adapter.aget_tuple(seed_config)
        assert saved_seed is not None
        candidate = copy.deepcopy(saved_seed.checkpoint)
        candidate["id"] = str(uuid6())
        port.reject_publication = True

        with pytest.raises(CheckpointLeaseLostError, match="publication"):
            await adapter.aput(
                seed_config,
                candidate,
                {"source": "loop", "step": 0, "parents": {}},
                {},
            )

        assert adapter.published_checkpoint_id == seed_id
        assert adapter.published_head_version == 1
        assert await raw.aget_tuple(_physical_config(1, candidate["id"])) is not None
        with pytest.raises(CheckpointContractError, match="authoritative head"):
            await adapter.aget_tuple(_logical_config(candidate["id"]))

    asyncio.run(run())


def test_pending_write_checks_lease_before_and_after_delegate_write() -> None:
    async def run() -> None:
        adapter, raw, port, seed_config = await _empty_adapter()
        seed_id = seed_config["configurable"]["checkpoint_id"]
        port.active_results.append(False)

        with pytest.raises(CheckpointLeaseLostError, match="no longer active"):
            await adapter.aput_writes(
                seed_config,
                [("__interrupt__", Interrupt("pause", "interrupt-1"))],
                "00000000-0000-0000-0000-000000000001",
                "planner",
            )

        physical = await raw.aget_tuple(_physical_config(1, seed_id))
        assert physical is not None
        assert physical.pending_writes == []
        assert adapter.published_checkpoint_id == seed_id
        assert len(port.publications) == 1

    asyncio.run(run())


def test_scoped_list_delta_history_and_version_delegate_without_latest_reads() -> None:
    async def run() -> None:
        adapter, _, port, seed_config = await _empty_adapter()

        listed = [item async for item in adapter.alist(_logical_config())]
        assert len(listed) == 1
        assert listed[0].config == seed_config
        with pytest.raises(CheckpointContractError, match="attempt-scoped"):
            _ = [item async for item in adapter.alist(None)]

        history = await adapter.aget_delta_channel_history(
            config=seed_config,
            channels=[],
        )
        assert history == {}
        assert adapter.get_next_version(None, None).startswith(
            "00000000000000000000000000000001."
        )
        assert port.lease_checks

    asyncio.run(run())


class _GraphState(TypedDict):
    count: int


def test_compiled_root_graph_uses_logical_empty_namespace_over_attempt_storage() -> None:
    async def run() -> None:
        adapter, raw, port, seed_config = await _empty_adapter()
        graph = StateGraph(_GraphState)
        graph.add_node("increment", lambda state: {"count": state["count"] + 1})
        graph.add_edge(START, "increment")
        graph.add_edge("increment", END)
        compiled = graph.compile(checkpointer=adapter)

        result = await compiled.ainvoke({"count": 1}, config=seed_config)

        assert result == {"count": 2}
        assert adapter.published_head_version is not None
        assert adapter.published_head_version > 1
        assert port.publications[-1]["checkpoint_namespace"] == (
            checkpoint_attempt_namespace(RUN_ID, 1)
        )
        assert "" not in raw.storage[RUN_ID]
        assert checkpoint_attempt_namespace(RUN_ID, 1) in raw.storage[RUN_ID]

    asyncio.run(run())


def test_compiled_root_graph_waits_for_async_checkpoint_candidates() -> None:
    """Task writes may race the Postgres checkpointer's async ``aput``."""

    class DelayedSaver(InMemorySaver):
        async def aput(self, *args: Any, **kwargs: Any) -> RunnableConfig:
            await asyncio.sleep(0.02)
            return await super().aput(*args, **kwargs)

    async def run() -> None:
        adapter, _, _, seed_config = await _empty_adapter(raw=DelayedSaver())
        graph = StateGraph(_GraphState)
        graph.add_node("increment", lambda state: {"count": state["count"] + 1})
        graph.add_edge(START, "increment")
        graph.add_edge("increment", END)
        compiled = graph.compile(checkpointer=adapter)

        assert await compiled.ainvoke({"count": 1}, config=seed_config) == {
            "count": 2
        }

    asyncio.run(run())


class _InterruptState(TypedDict, total=False):
    visits: int
    answer: str


class _AuthorizationInterruptState(TypedDict, total=False):
    authorization: dict[str, Any]
    answer: str


def test_cross_namespace_interrupt_resume_uses_copied_pending_write() -> None:
    async def run() -> None:
        raw = InMemorySaver()
        first_port = FakeCheckpointPort(None)
        first_adapter = FencedCheckpointAdapter(
            raw,
            first_port,
            _fence(1),
            expected_head_version=None,
        )
        first_seed = await first_adapter.bootstrap_attempt(None)
        calls = 0

        def pause(state: _InterruptState) -> _InterruptState:
            nonlocal calls
            calls += 1
            answer = interrupt({"question": "continue?"})
            return {"visits": state.get("visits", 0) + 1, "answer": answer}

        def compile_graph(adapter: FencedCheckpointAdapter):
            graph = StateGraph(_InterruptState)
            graph.add_node("pause", pause)
            graph.add_edge(START, "pause")
            graph.add_edge("pause", END)
            return graph.compile(checkpointer=adapter)

        interrupted = await compile_graph(first_adapter).ainvoke(
            {"visits": 0},
            first_seed,
        )
        assert "__interrupt__" in interrupted
        assert calls == 1
        source_id = first_adapter.published_checkpoint_id
        source_version = first_adapter.published_head_version
        assert source_id is not None
        assert source_version is not None

        second_port = FakeCheckpointPort(source_version)
        second_adapter = FencedCheckpointAdapter(
            raw,
            second_port,
            _fence(2),
            expected_head_version=source_version,
        )
        second_seed = await second_adapter.bootstrap_attempt(
            AuthoritativeCheckpointHead(
                namespace=first_adapter.physical_root_namespace,
                checkpoint_id=source_id,
                attempt_count=1,
                version=source_version,
            )
        )

        assert second_seed["configurable"]["checkpoint_id"] == source_id
        resumed = await compile_graph(second_adapter).ainvoke(
            Command(resume="yes"),
            second_seed,
        )
        assert resumed == {"visits": 1, "answer": "yes"}
        assert calls == 2

    asyncio.run(run())


def test_cross_namespace_seed_coalesces_stale_authorization_pending_writes() -> None:
    async def run() -> None:
        class PoisonedSaver(InMemorySaver):
            poison_authorization_writes = False

            async def aget_tuple(self, config):
                checkpoint = await super().aget_tuple(config)
                if checkpoint is None or not self.poison_authorization_writes:
                    return checkpoint
                self.poison_authorization_writes = False
                return checkpoint._replace(
                    pending_writes=[
                        (
                            NULL_TASK_ID,
                            "authorization",
                            {"revision": 2},
                        ),
                        (
                            NULL_TASK_ID,
                            "authorization",
                            {"revision": 3},
                        ),
                        *(checkpoint.pending_writes or ()),
                    ]
                )

        raw = PoisonedSaver()
        first_port = FakeCheckpointPort(None)
        first_adapter = FencedCheckpointAdapter(
            raw,
            first_port,
            _fence(1),
            expected_head_version=None,
        )
        first_seed = await first_adapter.bootstrap_attempt(None)

        def pause(state: _AuthorizationInterruptState):
            answer = interrupt({"question": "continue?"})
            return {"answer": answer}

        def compile_graph(adapter: FencedCheckpointAdapter):
            graph = StateGraph(_AuthorizationInterruptState)
            graph.add_node("pause", pause)
            graph.add_edge(START, "pause")
            graph.add_edge("pause", END)
            return graph.compile(checkpointer=adapter)

        interrupted = await compile_graph(first_adapter).ainvoke(
            {"authorization": {"revision": 1}},
            first_seed,
        )
        assert "__interrupt__" in interrupted
        source_id = first_adapter.published_checkpoint_id
        source_version = first_adapter.published_head_version
        assert source_id is not None
        assert source_version is not None
        raw.poison_authorization_writes = True

        second_port = FakeCheckpointPort(source_version)
        second_adapter = FencedCheckpointAdapter(
            raw,
            second_port,
            _fence(2),
            expected_head_version=source_version,
        )
        second_seed = await second_adapter.bootstrap_attempt(
            AuthoritativeCheckpointHead(
                namespace=first_adapter.physical_root_namespace,
                checkpoint_id=source_id,
                attempt_count=1,
                version=source_version,
            )
        )
        resumed = await compile_graph(second_adapter).ainvoke(
            Command(resume="yes"),
            second_seed,
        )
        assert resumed["answer"] == "yes"
        assert resumed["authorization"] == {"revision": 3}

    asyncio.run(run())
