"""Workspace-facing service for the evaluation page's three acceptance buttons.

The service owns everything the request path needs: what the frozen dataset
offers (phases, case counts, thresholds, limitations), which models a run may
pick, and creating / reading run rows.  The LLM calls themselves happen in
:class:`~artifex.evaluation.acceptance.worker.EvaluationAcceptanceWorker`.
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy.exc import IntegrityError

from artifex.core.settings import LLMScenarioName, Settings
from artifex.evaluation.acceptance.runner import (
    AcceptanceModelNotAllowedError,
    _sanitized_profile,
    resolve_acceptance_profile,
)
from artifex.evaluation.acceptance.scoring import PHASE_METRICS
from artifex.evaluation.semantic_acceptance import (
    POLICY_VERSION,
    load_frozen_manifest,
)
from artifex.evaluation.input_limits import MAX_EVALUATION_ACCEPTANCE_CONCURRENCY
from artifex.identity.types import WorkspaceContext
from artifex.models.evaluation import (
    EvaluationAcceptancePhase,
    EvaluationAcceptanceRun,
    EvaluationAcceptanceRunStatus,
)
from artifex.storage.postgres.evaluation_acceptance import (
    EvaluationAcceptanceRepository,
    EvaluationAcceptanceRunPage,
)


SAMPLE_LIMITS: tuple[int, ...] = (10, 20, 50)
PHASE_LABELS: dict[str, str] = {
    "jd": "JD 解析",
    "resume": "简历解析",
    "matching": "人岗匹配",
}
PHASE_DESCRIPTIONS: dict[str, str] = {
    "jd": "调用生产 JD 抽取器逐条解析冻结的岗位描述，再用冻结语义评分器判分。",
    "resume": "调用生产简历抽取器逐条解析冻结的简历文本，再用冻结语义评分器判分。",
    "matching": (
        "先用生产简历抽取器解析样本关联的简历，再按显式技能锚点命中数确定性分档；"
        "匹配判定本身不调用模型。"
    ),
}
# manifest.counts 里各阶段样本数的键。
_PHASE_MANIFEST_COUNTS: dict[str, str] = {
    "jd": "jd_cases",
    "resume": "resume_cases",
    "matching": "matching_cases",
}


class AcceptanceDatasetUnavailableError(RuntimeError):
    """The frozen dataset directory cannot be read or is not a valid package."""


class AcceptanceRunActiveError(RuntimeError):
    def __init__(self, phase: str, run_id: str) -> None:
        super().__init__(
            "同一时间只能运行一项评测；"
            f"{PHASE_LABELS.get(phase, phase)}已在排队或运行中"
        )
        self.phase = phase
        self.run_id = run_id


class AcceptanceSampleLimitError(ValueError):
    pass


class AcceptanceConcurrencyError(ValueError):
    pass


class AcceptanceRunNotFoundError(LookupError):
    pass


@dataclass(frozen=True, slots=True)
class AcceptanceModelOption:
    id: str
    label: str


@dataclass(frozen=True, slots=True)
class AcceptancePhaseCapability:
    phase: str
    label: str
    description: str
    total_cases: int
    metric_name: str
    threshold: float
    profile_scenario: str
    default_model: str | None
    default_concurrency: int
    available_models: tuple[AcceptanceModelOption, ...]
    active_run_id: str | None
    # The evaluation page may intentionally combine phase-specific frozen
    # packages (for example, the resume PDF/OCR smoke set with the competition
    # JD and matching set).  Keep the package identity on each phase so a run
    # is auditable without guessing from the global header.
    dataset_id: str | None = None
    dataset_version: str | None = None


@dataclass(frozen=True, slots=True)
class AcceptanceCapabilities:
    dataset_available: bool
    dataset_id: str | None
    dataset_version: str | None
    data_nature: str | None
    policy_version: str
    sample_limits: tuple[int, ...]
    max_concurrency: int
    limitations: tuple[str, ...]
    unavailable_reason: str | None
    phases: tuple[AcceptancePhaseCapability, ...]


@dataclass(frozen=True, slots=True)
class CreateAcceptanceRunCommand:
    workspace: WorkspaceContext
    phase: str
    sample_limit: int | None = None
    model: str | None = None
    concurrency: int | None = None
    requested_by: str | None = None


@dataclass(frozen=True, slots=True)
class ListAcceptanceRunsQuery:
    workspace: WorkspaceContext
    page: int = 1
    page_size: int = 20
    phase: str | None = None


@dataclass(frozen=True, slots=True)
class GetAcceptanceRunQuery:
    workspace: WorkspaceContext
    run_id: str


@dataclass(frozen=True, slots=True)
class _FrozenDataset:
    manifest: dict[str, Any]
    thresholds: dict[str, float]
    taxonomy_sha256: str

    @property
    def dataset_id(self) -> str:
        return str(self.manifest.get("dataset_id") or "")

    @property
    def dataset_version(self) -> str:
        return str(self.manifest.get("dataset_version") or "")

    def case_count(self, phase: str) -> int:
        counts = self.manifest.get("counts")
        if not isinstance(counts, dict):
            raise AcceptanceDatasetUnavailableError("manifest.counts 缺失")
        raw = counts.get(_PHASE_MANIFEST_COUNTS[phase])
        if not isinstance(raw, int) or raw < 0:
            raise AcceptanceDatasetUnavailableError(
                f"manifest.counts.{_PHASE_MANIFEST_COUNTS[phase]} 缺失或不合法"
            )
        return raw

    @property
    def limitations(self) -> tuple[str, ...]:
        raw = self.manifest.get("limitations")
        if not isinstance(raw, list):
            return ()
        return tuple(str(item) for item in raw if str(item).strip())


def acceptance_dataset_dir_for_phase(settings: Settings, phase: str) -> Path:
    """Resolve the frozen package used by one acceptance phase.

    JD and matching deliberately keep the competition package.  Only the
    resume phase accepts an override, and an absent/empty override falls back
    to the historical global setting for backwards-compatible deployments.
    """

    if phase == EvaluationAcceptancePhase.RESUME.value:
        override = getattr(settings, "evaluation_acceptance_resume_dataset_dir", None)
        if isinstance(override, (str, Path)) and str(override).strip():
            return Path(override).expanduser()
    return Path(settings.evaluation_acceptance_dataset_dir).expanduser()


def _load_frozen_dataset(dataset_dir: Path) -> _FrozenDataset:
    manifest_path = dataset_dir / "manifest.json"
    try:
        manifest, thresholds = load_frozen_manifest(dataset_dir)
    except FileNotFoundError as error:
        raise AcceptanceDatasetUnavailableError(
            f"冻结验收数据集不存在: {manifest_path}"
        ) from error
    except (OSError, TypeError, ValueError) as error:
        raise AcceptanceDatasetUnavailableError(
            f"冻结验收数据集清单无法读取或验证: {error}"
        ) from error
    taxonomy_sha = None
    for entry in manifest.get("files") or []:
        if isinstance(entry, dict) and entry.get("path") == "taxonomy.json":
            taxonomy_sha = str(entry.get("sha256") or "") or None
            break
    if taxonomy_sha is None:
        taxonomy_path = dataset_dir / "taxonomy.json"
        try:
            taxonomy_sha = sha256(taxonomy_path.read_bytes()).hexdigest()
        except OSError as error:
            raise AcceptanceDatasetUnavailableError(
                f"冻结同义词表无法读取: {taxonomy_path}"
            ) from error
    return _FrozenDataset(
        manifest=manifest,
        thresholds=thresholds,
        taxonomy_sha256=taxonomy_sha,
    )


class EvaluationAcceptanceService:
    def __init__(
        self,
        repository: EvaluationAcceptanceRepository,
        settings: Settings,
    ) -> None:
        self._repository = repository
        self._settings = settings

    @property
    def dataset_dir(self) -> Path:
        return Path(self._settings.evaluation_acceptance_dataset_dir).expanduser()

    def dataset_dir_for_phase(self, phase: str) -> Path:
        return acceptance_dataset_dir_for_phase(self._settings, phase)

    @property
    def runs_path(self) -> Path:
        return Path(self._settings.evaluation_acceptance_runs_path).expanduser()

    def scenario_for(self, phase: str) -> LLMScenarioName:
        """Which configured LLM scenario a phase's extractor runs under.

        Matching derives its predictions from the resume extractor, so its
        selectable models are the resume scenario's models.
        """
        if phase == EvaluationAcceptancePhase.JD.value:
            return self._settings.evaluation_acceptance_jd_profile_scenario
        return self._settings.evaluation_acceptance_resume_profile_scenario

    def default_concurrency_for(self, phase: str) -> int:
        if phase == EvaluationAcceptancePhase.JD.value:
            return self._settings.evaluation_acceptance_jd_concurrency
        return self._settings.evaluation_acceptance_resume_concurrency

    def _model_options(
        self,
        scenario: LLMScenarioName,
    ) -> tuple[str | None, tuple[AcceptanceModelOption, ...]]:
        try:
            default = self._settings.llm_profile(scenario)
            available = self._settings.llm_available_models(scenario)
        except ValueError:
            return None, ()
        options: list[AcceptanceModelOption] = []
        seen: set[str] = set()
        for profile in (default, *available):
            if profile.model in seen:
                continue
            seen.add(profile.model)
            options.append(
                AcceptanceModelOption(
                    id=profile.model,
                    label=profile.name or profile.model,
                )
            )
        return default.model, tuple(options)

    async def capabilities(self, workspace: WorkspaceContext) -> AcceptanceCapabilities:
        try:
            dataset = _load_frozen_dataset(self.dataset_dir)
        except AcceptanceDatasetUnavailableError as error:
            return AcceptanceCapabilities(
                dataset_available=False,
                dataset_id=None,
                dataset_version=None,
                data_nature=None,
                policy_version=POLICY_VERSION,
                sample_limits=SAMPLE_LIMITS,
                max_concurrency=MAX_EVALUATION_ACCEPTANCE_CONCURRENCY,
                limitations=(),
                unavailable_reason=str(error),
                phases=(),
            )
        phase_datasets: dict[str, _FrozenDataset] = {}
        try:
            for phase in EvaluationAcceptancePhase:
                phase_datasets[phase.value] = _load_frozen_dataset(
                    self.dataset_dir_for_phase(phase.value)
                )
        except AcceptanceDatasetUnavailableError as error:
            return AcceptanceCapabilities(
                dataset_available=False,
                dataset_id=None,
                dataset_version=None,
                data_nature=None,
                policy_version=POLICY_VERSION,
                sample_limits=SAMPLE_LIMITS,
                max_concurrency=MAX_EVALUATION_ACCEPTANCE_CONCURRENCY,
                limitations=(),
                unavailable_reason=str(error),
                phases=(),
            )
        active = await self._repository.list_active_run_ids(
            workspace_id=workspace.workspace_id
        )
        phases: list[AcceptancePhaseCapability] = []
        for phase in EvaluationAcceptancePhase:
            scenario = self.scenario_for(phase.value)
            default_model, models = self._model_options(scenario)
            metric_name = PHASE_METRICS[phase.value]
            phase_dataset = phase_datasets[phase.value]
            phases.append(
                AcceptancePhaseCapability(
                    phase=phase.value,
                    label=PHASE_LABELS[phase.value],
                    description=PHASE_DESCRIPTIONS[phase.value],
                    total_cases=phase_dataset.case_count(phase.value),
                    metric_name=metric_name,
                    threshold=float(phase_dataset.thresholds[metric_name]),
                    profile_scenario=scenario,
                    default_model=default_model,
                    default_concurrency=self.default_concurrency_for(phase.value),
                    available_models=models,
                    active_run_id=active.get(phase.value),
                    dataset_id=phase_dataset.dataset_id or None,
                    dataset_version=phase_dataset.dataset_version or None,
                )
            )
        raw_nature = dataset.manifest.get("data_nature")
        return AcceptanceCapabilities(
            dataset_available=True,
            dataset_id=dataset.dataset_id or None,
            dataset_version=dataset.dataset_version or None,
            data_nature=str(raw_nature) if raw_nature else None,
            policy_version=POLICY_VERSION,
            sample_limits=SAMPLE_LIMITS,
            max_concurrency=MAX_EVALUATION_ACCEPTANCE_CONCURRENCY,
            limitations=dataset.limitations,
            unavailable_reason=None,
            phases=tuple(phases),
        )

    async def create_run(
        self,
        command: CreateAcceptanceRunCommand,
    ) -> EvaluationAcceptanceRun:
        phase = str(command.phase)
        if phase not in PHASE_METRICS:
            raise AcceptanceSampleLimitError(f"未知的评测阶段: {phase}")
        dataset = _load_frozen_dataset(self.dataset_dir_for_phase(phase))
        total = dataset.case_count(phase)
        if total < 1:
            raise AcceptanceDatasetUnavailableError(
                f"{PHASE_LABELS[phase]} 在冻结数据集里没有样本"
            )
        sample_limit = command.sample_limit
        if sample_limit is not None and (sample_limit < 1 or sample_limit > total):
            raise AcceptanceSampleLimitError(
                f"样本数必须在 1 到 {total} 之间，或留空表示全量"
            )
        concurrency = (
            self.default_concurrency_for(phase)
            if command.concurrency is None
            else command.concurrency
        )
        if concurrency < 1 or concurrency > MAX_EVALUATION_ACCEPTANCE_CONCURRENCY:
            raise AcceptanceConcurrencyError(
                "评测并发数必须在 1 到 "
                f"{MAX_EVALUATION_ACCEPTANCE_CONCURRENCY} 之间"
            )
        scenario = self.scenario_for(phase)
        # Raises AcceptanceModelNotAllowedError for anything outside the allow-list
        # and ValueError when the scenario itself cannot be resolved.
        profile = resolve_acceptance_profile(self._settings, scenario, command.model)
        workspace_id = command.workspace.workspace_id
        active = await self._repository.find_active(
            workspace_id=workspace_id,
        )
        if active is not None:
            raise AcceptanceRunActiveError(active.phase, active.run_id)

        run_id = f"eval_acc_{uuid4().hex[:16]}"
        case_count = total if sample_limit is None else min(sample_limit, total)
        progress: dict[str, dict[str, int]] = {
            phase: {"finished": 0, "total": case_count, "succeeded": 0, "failed": 0}
        }
        if phase == EvaluationAcceptancePhase.MATCHING.value:
            # Matching cannot be derived without the resume extraction of the same
            # run; the runner extracts exactly the resumes the sampled matching
            # cases reference (one resume per matching case in the frozen set).
            progress = {
                "resume": {
                    "finished": 0,
                    "total": case_count,
                    "succeeded": 0,
                    "failed": 0,
                },
                **progress,
            }
        total_cases = sum(item["total"] for item in progress.values())
        metric_name = PHASE_METRICS[phase]
        run_dir = (self.runs_path / workspace_id / run_id).resolve()
        run = EvaluationAcceptanceRun(
            workspace_id=workspace_id,
            run_id=run_id,
            phase=phase,
            status=EvaluationAcceptanceRunStatus.PENDING.value,
            sample_limit=sample_limit,
            concurrency=concurrency,
            is_sampled=sample_limit is not None and sample_limit < total,
            total_cases=total_cases,
            completed_cases=0,
            failed_cases=0,
            progress=progress,
            profile_scenario=scenario,
            requested_model=(command.model.strip() if command.model else None),
            effective_model=profile.model,
            dataset_id=dataset.dataset_id,
            dataset_version=dataset.dataset_version,
            taxonomy_sha256=dataset.taxonomy_sha256,
            run_dir=str(run_dir),
            primary_metric=metric_name,
            metric_policy_version=POLICY_VERSION,
            metrics={},
            thresholds={metric_name: float(dataset.thresholds[metric_name])},
            passed=None,
            report=None,
            prediction_sha256={},
            llm_profile=_sanitized_profile(profile),
            error_message=None,
            attempt_count=0,
            requested_by=command.requested_by,
        )
        self._repository.add(run)
        try:
            await self._repository.flush()
        except IntegrityError as error:
            # The partial unique index closes the race between two request
            # transactions that both observed no active run before inserting.
            await self._repository.rollback()
            active = await self._repository.find_active(workspace_id=workspace_id)
            if active is None:
                raise
            raise AcceptanceRunActiveError(active.phase, active.run_id) from error
        return run

    async def list_runs(
        self,
        query: ListAcceptanceRunsQuery,
    ) -> EvaluationAcceptanceRunPage:
        return await self._repository.list_runs(
            workspace_id=query.workspace.workspace_id,
            page=query.page,
            page_size=query.page_size,
            phase=query.phase,
        )

    async def get_run(self, query: GetAcceptanceRunQuery) -> EvaluationAcceptanceRun:
        run = await self._repository.get(
            workspace_id=query.workspace.workspace_id,
            run_id=query.run_id,
        )
        if run is None:
            raise AcceptanceRunNotFoundError(query.run_id)
        return run

    def limitations(self, phase: str | None = None) -> tuple[str, ...]:
        """Manifest limitations for the result page; empty when the dataset is gone."""
        try:
            dataset_dir = self.dataset_dir if phase is None else self.dataset_dir_for_phase(phase)
            return _load_frozen_dataset(dataset_dir).limitations
        except AcceptanceDatasetUnavailableError:
            return ()


__all__ = [
    "PHASE_DESCRIPTIONS",
    "PHASE_LABELS",
    "SAMPLE_LIMITS",
    "AcceptanceCapabilities",
    "AcceptanceConcurrencyError",
    "AcceptanceDatasetUnavailableError",
    "AcceptanceModelNotAllowedError",
    "AcceptanceModelOption",
    "AcceptancePhaseCapability",
    "AcceptanceRunActiveError",
    "AcceptanceRunNotFoundError",
    "AcceptanceSampleLimitError",
    "CreateAcceptanceRunCommand",
    "EvaluationAcceptanceService",
    "GetAcceptanceRunQuery",
    "ListAcceptanceRunsQuery",
    "acceptance_dataset_dir_for_phase",
]
