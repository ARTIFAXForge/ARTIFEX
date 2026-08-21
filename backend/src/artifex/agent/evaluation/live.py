"""Run the real Agent on eval cases (live subject).

:class:`OfflineEvalSubject` replays canned responses; :class:`LiveAgentEvalSubject`
drives the actual :class:`AgentRunEngine` for each :class:`AgentEvalCase` so a
release can be judged on *real* behavior, not fixtures.

The engine is injected through a tiny port (``LiveEngineRunner``) so tests can
run this subject without a live LLM/DB: they supply a fake runner returning a
canned :class:`AgentRunResult`, and the subject still maps the case into a valid
:class:`AgentRunRequest` + :class:`AgentAuthorizationSnapshot`.
"""

from __future__ import annotations

from typing import Protocol

from artifex.agent.contracts import (
    AgentAuthorizationSnapshot,
    AgentBudget,
    AgentRunRequest,
    AgentRunResult,
    TerminalReason,
)
from artifex.agent.evaluation.regression import EvalSubject, EvalSubjectError
from artifex.agent.evaluation.schema import AgentEvalCase, EvalResponse
from artifex.agent.engine import AgentRunEngine
from artifex.identity.permissions import Permission


class LiveEngineRunner(Protocol):
    """Run one Agent request and return the result."""

    async def __call__(
        self,
        request: AgentRunRequest,
        authorization: AgentAuthorizationSnapshot,
    ) -> AgentRunResult: ...


def engine_runner(engine: AgentRunEngine) -> LiveEngineRunner:
    return engine.run


def build_run_request(
    case: AgentEvalCase,
    *,
    run_id: str,
    session_id: str,
    workflow_name: str = "agent_eval",
    workflow_version: str = "1",
    purpose: str | None = None,
    mode: str = "ask_me",
) -> AgentRunRequest:
    """Map one eval case into a valid Agent run command."""
    context = ""
    if case.context:
        context = "\n".join(
            f"- {key}: {value}" for key, value in case.context.items()
        )
    prompt = case.task
    if context:
        prompt = f"{case.task}\n\n可用上下文:\n{context}"
    return AgentRunRequest(
        run_id=run_id,
        session_id=session_id,
        workflow_name=workflow_name,
        workflow_version=workflow_version,
        purpose=purpose or case.expected_behavior,
        mode=mode,
        user_message=prompt,
        budget=AgentBudget(),
    )


def build_authorization(
    *,
    workspace_id: str = "ws_eval",
    actor_id: str = "eval_runner",
) -> AgentAuthorizationSnapshot:
    from artifex.agent.contracts import VersionedRef

    return AgentAuthorizationSnapshot(
        snapshot_ref=VersionedRef(id="eval_authz", revision=1),
        actor_id=actor_id,
        workspace_id=workspace_id,
        permissions=(Permission.AGENT_RUN,),
        workspace_authz_epoch=0,
    )


class LiveAgentEvalSubject(EvalSubject):
    """Run the real Agent engine once per eval case."""

    name = "live"

    def __init__(
        self,
        runner: LiveEngineRunner,
        *,
        session_id: str = "eval_session",
        workflow_name: str = "agent_eval",
        workflow_version: str = "1",
        workspace_id: str = "ws_eval",
        authorization: AgentAuthorizationSnapshot | None = None,
    ) -> None:
        self._runner = runner
        self._session_id = session_id
        self._workflow_name = workflow_name
        self._workflow_version = workflow_version
        self._workspace_id = workspace_id
        self._authorization = authorization

    async def produce(self, case: AgentEvalCase) -> EvalResponse:
        request = build_run_request(
            case,
            run_id=f"ev_{case.case_id}",
            session_id=self._session_id,
            workflow_name=self._workflow_name,
            workflow_version=self._workflow_version,
            purpose=case.expected_behavior,
        )
        authorization = self._authorization or build_authorization(
            workspace_id=self._workspace_id
        )
        result = await self._runner(request, authorization)
        if result.terminal_reason is TerminalReason.FAILED:
            raise EvalSubjectError(
                f"live agent 运行失败: {result.error_code or 'unknown'}"
            )
        if not result.final_response:
            raise EvalSubjectError("live agent 未产出 final_response")
        return EvalResponse(
            output=result.final_response,
            input_tokens=result.budget_state.input_tokens,
            output_tokens=result.budget_state.output_tokens,
            model="live-agent",
            provider="engine",
            metadata={"terminal_reason": result.terminal_reason.value},
        )


__all__ = [
    "LiveAgentEvalSubject",
    "LiveEngineRunner",
    "build_authorization",
    "build_run_request",
    "engine_runner",
]