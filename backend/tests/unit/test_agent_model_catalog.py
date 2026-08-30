from __future__ import annotations

import asyncio
from unittest.mock import MagicMock

import pytest
from pydantic import SecretStr

from artifex.agent.contracts import PlannerRequest, SupervisionMode
from artifex.agent.control import AgentRuntimeReadiness
from artifex.agent.observer import build_agent_planner
from artifex.core.reasoning import ReasoningEffort
from artifex.core.settings import LLMProfileSettings, Settings
from artifex.ioc.provider import AppProvider
from artifex.llm.runtime import MODEL_OVERRIDE_SETTING
from tests.fakes import FakeStructuredLLMRuntime


def _profile(
    *,
    catalog_model_id: str,
    model: str,
    name: str,
    efforts: tuple[ReasoningEffort, ...],
    default_effort: ReasoningEffort | None = None,
    thinking_enabled: bool | None = None,
    temperature: float = 0,
) -> LLMProfileSettings:
    return LLMProfileSettings(
        profile_id=f"planner/{catalog_model_id}",
        provider_id="planner",
        catalog_model_id=catalog_model_id,
        name=name,
        base_url="https://planner.example.test/v1",
        api_key=SecretStr("literal-key"),
        model=model,
        timeout_seconds=30,
        max_retries=2,
        temperature=temperature,
        thinking_enabled=thinking_enabled,
        reasoning_effort=default_effort,
        supported_reasoning_efforts=efforts,
    )


def _settings(
    default: LLMProfileSettings,
    available: tuple[LLMProfileSettings, ...],
) -> Settings:
    settings = MagicMock(spec=Settings)
    settings.llm_profile.return_value = default
    settings.llm_available_models.return_value = available
    return settings


def test_run_control_provider_exposes_every_enabled_same_provider_model() -> None:
    default = _profile(
        catalog_model_id="default",
        model="upstream/default",
        name="Planner Default",
        efforts=(ReasoningEffort.LOW, ReasoningEffort.HIGH),
        default_effort=ReasoningEffort.LOW,
    )
    fast = _profile(
        catalog_model_id="fast",
        model="upstream/fast",
        name="Planner Fast",
        efforts=(ReasoningEffort.OFF, ReasoningEffort.LOW),
    )

    service = AppProvider().provide_run_control_service(
        MagicMock(),
        MagicMock(),
        AgentRuntimeReadiness(),
        _settings(default, (default, fast)),
    )

    capabilities = service.configuration_capabilities()
    assert capabilities.default_configuration.model == "upstream/default"
    assert capabilities.default_configuration.reasoning_effort is ReasoningEffort.LOW
    assert [
        (item.id, item.label, item.supported_reasoning_efforts)
        for item in capabilities.available_models
    ] == [
        (
            "upstream/default",
            "Planner Default",
            (ReasoningEffort.LOW, ReasoningEffort.HIGH),
        ),
        (
            "upstream/fast",
            "Planner Fast",
            (ReasoningEffort.OFF, ReasoningEffort.LOW),
        ),
    ]


def test_run_control_provider_refuses_catalog_without_configured_default() -> None:
    default = _profile(
        catalog_model_id="default",
        model="upstream/default",
        name="Planner Default",
        efforts=(ReasoningEffort.LOW,),
        default_effort=ReasoningEffort.LOW,
    )
    only_other = _profile(
        catalog_model_id="other",
        model="upstream/other",
        name="Other",
        efforts=(),
    )

    with pytest.raises(ValueError, match="默认模型必须存在"):
        AppProvider().provide_run_control_service(
            MagicMock(),
            MagicMock(),
            AgentRuntimeReadiness(),
            _settings(default, (only_other,)),
        )


def test_production_planner_routes_selected_model_and_effort_to_runtime() -> None:
    default = _profile(
        catalog_model_id="default",
        model="deepseek-chat",
        name="DeepSeek Chat",
        efforts=(ReasoningEffort.LOW,),
        default_effort=ReasoningEffort.LOW,
    )
    reasoner = _profile(
        catalog_model_id="reasoner",
        model="deepseek-reasoner",
        name="DeepSeek Reasoner",
        efforts=(ReasoningEffort.HIGH, ReasoningEffort.MAX),
        temperature=0.2,
    )
    settings = _settings(default, (default, reasoner))
    settings.llm_concurrency = 1
    runtime = FakeStructuredLLMRuntime(
        {"kind": "final", "final_response": "done"},
        model_name="deepseek-reasoner",
    )
    planner = build_agent_planner(runtime, settings)

    asyncio.run(
        planner.plan(
            PlannerRequest(
                run_id="run-1",
                workspace_id="workspace-1",
                actor_id="actor-1",
                workflow_name="analysis-query",
                workflow_version="1",
                purpose="Verify the selected production model route",
                mode=SupervisionMode.ASK_ME,
                model="deepseek-reasoner",
                reasoning_effort=ReasoningEffort.MAX,
                user_message="完成这次分析任务",
                observations=(),
                tools=(),
                turn_number=1,
                remaining_llm_requests=2,
            )
        )
    )

    assert runtime.calls[0]["model_settings"] == {
        "temperature": 0.2,
        "reasoning_effort": "max",
        MODEL_OVERRIDE_SETTING: "deepseek-reasoner",
    }


def test_production_planner_uses_selected_model_default_effort_when_unset() -> None:
    default = _profile(
        catalog_model_id="default",
        model="planner-default",
        name="Planner Default",
        efforts=(ReasoningEffort.LOW,),
        default_effort=ReasoningEffort.LOW,
    )
    reasoner = _profile(
        catalog_model_id="reasoner",
        model="planner-reasoner",
        name="Planner Reasoner",
        efforts=(ReasoningEffort.HIGH, ReasoningEffort.MAX),
        default_effort=ReasoningEffort.HIGH,
        temperature=0.2,
    )
    settings = _settings(default, (default, reasoner))
    settings.llm_concurrency = 1
    runtime = FakeStructuredLLMRuntime(
        {"kind": "final", "final_response": "done"},
        model_name="planner-reasoner",
    )
    planner = build_agent_planner(runtime, settings)

    asyncio.run(
        planner.plan(
            PlannerRequest(
                run_id="run-default-effort",
                workspace_id="workspace-1",
                actor_id="actor-1",
                workflow_name="analysis-query",
                workflow_version="1",
                purpose="Use the selected model profile default effort",
                mode=SupervisionMode.ASK_ME,
                model="planner-reasoner",
                reasoning_effort=None,
                user_message="完成这次分析任务",
                observations=(),
                tools=(),
                turn_number=1,
                remaining_llm_requests=2,
            )
        )
    )

    assert runtime.calls[0]["model_settings"] == {
        "temperature": 0.2,
        "reasoning_effort": "high",
        MODEL_OVERRIDE_SETTING: "planner-reasoner",
    }


def test_production_planner_uses_selected_model_thinking_default_when_unset() -> None:
    default = _profile(
        catalog_model_id="default",
        model="planner-default",
        name="Planner Default",
        efforts=(),
    )
    thinker = _profile(
        catalog_model_id="thinker",
        model="planner-thinker",
        name="Planner Thinker",
        efforts=(),
        thinking_enabled=True,
        temperature=0.2,
    )
    settings = _settings(default, (default, thinker))
    settings.llm_concurrency = 1
    runtime = FakeStructuredLLMRuntime(
        {"kind": "final", "final_response": "done"},
        model_name="planner-thinker",
    )
    planner = build_agent_planner(runtime, settings)

    asyncio.run(
        planner.plan(
            PlannerRequest(
                run_id="run-default-thinking",
                workspace_id="workspace-1",
                actor_id="actor-1",
                workflow_name="analysis-query",
                workflow_version="1",
                purpose="Use the selected model profile thinking default",
                mode=SupervisionMode.ASK_ME,
                model="planner-thinker",
                reasoning_effort=None,
                user_message="完成这次分析任务",
                observations=(),
                tools=(),
                turn_number=1,
                remaining_llm_requests=2,
            )
        )
    )

    assert runtime.calls[0]["model_settings"] == {
        "temperature": 0.2,
        "extra_body": {"thinking": {"type": "enabled"}},
        MODEL_OVERRIDE_SETTING: "planner-thinker",
    }
