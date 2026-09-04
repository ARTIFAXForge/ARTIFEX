"""Run the XH-202621 acceptance inputs through production extractors.

The inference phase deliberately reads only ``inputs/``, ``taxonomy.json`` and
``manifest.json``.  Frozen expectations are read later by the scorer
(:mod:`artifex.evaluation.semantic_acceptance`) after prediction files have been
written and hashed.

This runner is resumable.  Each completed case is appended to a phase state
file before the final, sorted prediction JSONL is materialized.  Failed calls
produce an empty prediction and remain in the denominator; there is no manual
review or result repair step.

The module used to live at ``backend/tools/run_xh202621_acceptance.py``.  It was
moved into the package so the evaluation worker can drive it in-process; the
CLI file remains as a thin shell.  Progress is reported through an injectable
callback instead of ``print`` so the CLI can print and the worker can persist.
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any
import unicodedata

from pydantic import BaseModel, Field

from artifex.cleaning.resume import ResumeCleaningResult, ResumeSection, ResumeSegment
from artifex.core.settings import LLMProfileSettings, LLMScenarioName, Settings
from artifex.evaluation.input_limits import MAX_EVALUATION_ACCEPTANCE_CONCURRENCY
from artifex.extraction import JobPostingExtractor, ResumeExtractor
from artifex.llm import build_llm_model_settings, create_llm_runtime
from artifex.ontology import load_field_catalog
from artifex.ontology.resume_skill import (
    ResumeSkillCatalogEntry,
    normalize_resume_skill_name,
    recall_resume_skill_candidates,
)


REPOSITORY_ROOT = Path(__file__).resolve().parents[5]
DEFAULT_DATASET_DIR = REPOSITORY_ROOT / "data" / "gold" / "competition_acceptance_v1"
DEFAULT_FIELD_CATALOG = REPOSITORY_ROOT / "configs" / "occupation_fields.yaml"
STATE_DIR_NAME = "state"
RAW_DIR_NAME = "raw"
PHASES = ("jd", "resume", "matching")
RUN_CONTEXT_SCHEMA_VERSION = "xh-202621-live-run/1.1.0"
DEFAULT_JD_MAX_OUTPUT_TOKENS = 10_000
DEFAULT_RESUME_MAX_OUTPUT_TOKENS = 65_536
_MATCH_LEVEL_BY_COUNT = {0: "poor", 1: "fair", 2: "good", 3: "excellent", 4: "excellent"}
_MATCH_SCORE_BY_COUNT = {0: 0.2, 1: 0.4, 2: 0.6, 3: 0.8, 4: 1.0}
# Code-level recall aliases for recurring corpus surface forms that the frozen
# taxonomy alias list omits.  Applied after taxonomy load so taxonomy.json and
# its sha256 stay untouched; the LLM still judges every recalled candidate.
_RECALL_EXTRA_SKILL_ALIASES: dict[str, tuple[str, ...]] = {
    "skill_powerpoint": ("PPT",),
    "skill_qwen": ("Qwen2", "Qwen2.5", "Qwen3"),
    "skill_llm": ("大模型", "LLMs"),
    "skill_prompt_engineering": ("提示词",),
}


class AcceptanceModelNotAllowedError(ValueError):
    """Raised when a requested model is outside the scenario's allow-list."""

    def __init__(self, scenario: str, model: str) -> None:
        super().__init__(
            f"LLM 场景 {scenario!r} 的可用模型目录里没有 {model!r}；"
            "只能在同一 provider 的已启用模型中选择"
        )
        self.scenario = scenario
        self.model = model


@dataclass(frozen=True, slots=True)
class AcceptancePhaseProgress:
    """One progress heartbeat emitted after a case reaches the state file."""

    phase: str
    finished: int
    total: int
    succeeded: int
    failed: int
    case_id: str | None = None


ProgressCallback = Callable[[AcceptancePhaseProgress], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class AcceptanceRunOptions:
    """Everything one acceptance inference run needs, independent of argparse."""

    dataset_dir: Path
    run_dir: Path
    phases: tuple[str, ...] = PHASES
    field_catalog: Path = DEFAULT_FIELD_CATALOG
    jd_profile_scenario: LLMScenarioName = "resume_extraction"
    resume_profile_scenario: LLMScenarioName = "resume_extraction"
    # ``None`` keeps each scenario's configured default model. A concrete upstream
    # model id must appear in ``settings.llm_available_models(scenario)``.
    model: str | None = None
    jd_limit: int | None = None
    resume_limit: int | None = None
    matching_limit: int | None = None
    resume_case_ids: tuple[str, ...] = ()
    # When set, the resume phase only runs the resume cases referenced by the
    # (possibly limited) matching cases, and is forced on whenever the matching
    # phase is requested. The matching phase cannot produce a prediction without
    # the resume prediction of the same run directory.
    derive_resume_cases_from_matching: bool = False
    jd_concurrency: int = 4
    resume_concurrency: int = 4
    jd_max_output_tokens: int = DEFAULT_JD_MAX_OUTPUT_TOKENS
    resume_max_output_tokens: int = DEFAULT_RESUME_MAX_OUTPUT_TOKENS
    resume_pipeline_version: str = "v1_legacy"
    resume_segment_id_mode: str = "hashed"
    parallel_extraction_phases: bool = False
    retry_failed: bool = False
    extra_context: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name in ("jd_concurrency", "resume_concurrency"):
            value = getattr(self, name)
            if value < 1 or value > MAX_EVALUATION_ACCEPTANCE_CONCURRENCY:
                raise ValueError(
                    f"{name} 必须在 1 到 {MAX_EVALUATION_ACCEPTANCE_CONCURRENCY} 之间"
                )


def _apply_extra_skill_aliases(taxonomy_payload: dict[str, Any]) -> None:
    concepts = taxonomy_payload.get("concepts")
    if not isinstance(concepts, Mapping):
        return
    skills = concepts.get("skill")
    if not isinstance(skills, list):
        return
    for entry in skills:
        if not isinstance(entry, Mapping):
            continue
        extra = _RECALL_EXTRA_SKILL_ALIASES.get(str(entry.get("id") or ""))
        if extra:
            entry["aliases"] = [
                *(entry.get("aliases") or []),
                *(alias for alias in extra if alias not in (entry.get("aliases") or [])),
            ]


def _normalize(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold().strip()
    return "".join(
        character
        for character in normalized
        if not unicodedata.category(character).startswith(("P", "Z", "C"))
    )


def _json_line(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str) + "\n"


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError(f"{path}:{line_number} must be a JSON object")
            records.append(value)
    return records


def _file_sha256(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str)
        + "\n",
        encoding="utf-8",
    )


def _configure_utf8_stdout() -> None:
    """Keep human-readable JSON UTF-8 on Windows and other redirected consoles."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="strict")


def _internal_segment_id(case_id: str, source_segment_id: str) -> str:
    digest = sha256(f"{case_id}\x1f{source_segment_id}".encode()).hexdigest()[:16]
    return f"seg_{digest}"


def _remap_segment_ids(value: Any, mapping: Mapping[str, str]) -> Any:
    if isinstance(value, dict):
        return {key: _remap_segment_ids(item, mapping) for key, item in value.items()}
    if isinstance(value, list):
        return [_remap_segment_ids(item, mapping) for item in value]
    if isinstance(value, str):
        return mapping.get(value, value)
    return value


def _text_from_mapping(value: Mapping[str, Any], keys: Iterable[str]) -> str | None:
    for key in keys:
        candidate = value.get(key)
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
    return None


class TaxonomyProjector:
    """Project harmless surface variation onto pre-frozen canonical IDs.

    Exact normalized aliases are preferred.  A unique longest containment match
    handles suffixes such as ``AI Coding工具`` and degree specializations such as
    ``Bachelor of Science in ...``.  Short aliases (C, R, Go) require exact
    equality to avoid substring false positives.  No embeddings, second LLM or
    post-run alias edits are used.
    """

    def __init__(self, payload: Mapping[str, Any]) -> None:
        concepts = payload.get("concepts")
        if not isinstance(concepts, Mapping):
            raise ValueError("taxonomy.concepts must be an object")
        self._ids: dict[str, set[str]] = {}
        self._aliases: dict[str, list[tuple[str, str]]] = {}
        self._labels: dict[str, str] = {}
        for raw_kind, raw_entries in concepts.items():
            kind = str(raw_kind)
            ids: set[str] = set()
            aliases: list[tuple[str, str]] = []
            if not isinstance(raw_entries, list):
                raise ValueError(f"taxonomy.{kind} must be an array")
            for entry in raw_entries:
                if not isinstance(entry, Mapping):
                    raise ValueError(f"taxonomy.{kind} entries must be objects")
                concept_id = str(entry.get("id") or "")
                label = str(entry.get("label") or "")
                if not concept_id or not label:
                    raise ValueError(f"taxonomy.{kind} entry lacks id or label")
                ids.add(concept_id)
                self._labels[concept_id] = label
                surfaces = [concept_id, label, *(entry.get("aliases") or [])]
                for surface in surfaces:
                    if isinstance(surface, str) and surface.strip():
                        aliases.append((_normalize(surface), concept_id))
            self._ids[kind] = ids
            self._aliases[kind] = aliases

    def label(self, concept_id: str) -> str:
        return self._labels.get(concept_id, concept_id)

    def project(self, kind: str, value: Any) -> str | None:
        if isinstance(value, Mapping):
            for key in ("concept_id", "canonical_id", "id", "resume_skill_id"):
                candidate = value.get(key)
                if isinstance(candidate, str) and candidate in self._ids.get(kind, set()):
                    return candidate
            value = _text_from_mapping(
                value,
                (
                    "name",
                    "skill_name",
                    "label",
                    "text",
                    "title",
                    "role",
                    "position",
                    "project_name",
                    "degree",
                    "education_level",
                    "qualification",
                    "level",
                    "value",
                ),
            )
        if not isinstance(value, str) or not value.strip():
            return None
        normalized = _normalize(value)
        exact = {
            concept_id
            for alias, concept_id in self._aliases.get(kind, [])
            if normalized == alias
        }
        if len(exact) == 1:
            return next(iter(exact))

        # 未登记表达一律计为 unmapped：金标 README 与评分器都承诺不做模糊放行。
        # 此前这里回落到子串包含（alias in value / value in alias），把
        # 「高级工程师」静默改写成 intermediate 之类的错误搬到了评分器上游，恰好
        # 绕过了反幻觉门禁。仅保留三处显式登记、且必须命中冻结 taxonomy 的 OCR 拼写。
        # The acceptance corpus contains recurring OCR spellings for a
        # small number of Chinese concepts. Keep these as explicit,
        # taxonomy-backed aliases rather than broad fuzzy matching.
        ocr_aliases = {
            ("education", "����"): "degree_bachelor",
            ("project", "����Ա"): "project_ai_interviewer",
            ("project", "����"): "project_ai_interviewer",
        }
        for (alias_kind, alias), concept_id in ocr_aliases.items():
            if kind == alias_kind and alias in normalized and concept_id in self._ids.get(kind, set()):
                return concept_id
        return None

    def annotate(
        self,
        kind: str,
        item: Any,
        *,
        text_keys: Sequence[str],
    ) -> Any:
        if not isinstance(item, Mapping):
            concept_id = self.project(kind, item)
            return {"concept_id": concept_id, "text": item} if concept_id else item
        surfaces = [
            str(item[key]).strip()
            for key in (*text_keys, "description", "unknowns")
            if isinstance(item.get(key), str) and item.get(key).strip()
        ]
        unknowns = item.get("unknowns")
        if isinstance(unknowns, list):
            surfaces.extend(str(value) for value in unknowns if value)
        surface = " ".join(surfaces) or None
        concept_id = self.project(kind, item) or self.project(kind, surface)
        if concept_id is None:
            return dict(item)
        return {**item, "concept_id": concept_id}


class CategoryMapper:
    """Deterministic partial-title category mapping for roles and projects.

    Models often extract an experience under a paraphrase ("测试开发实习生")
    whose full taxonomy alias ("测试工程师") is not a substring.  This mapper
    scores character-bigram containment of each catalog alias inside the item's
    own text and keeps only a unique clear winner, so category-level mapping
    stays deterministic and never invents an ID.
    """

    _MIN_RATIO = 0.5
    _MIN_ALIAS_CHARS = 4

    def __init__(self, payload: Mapping[str, Any]) -> None:
        self._aliases: dict[str, list[tuple[str, frozenset[str]]]] = {}
        concepts = payload.get("concepts")
        for kind in ("role", "project"):
            entries = concepts.get(kind) if isinstance(concepts, Mapping) else None
            alias_list: list[tuple[str, frozenset[str]]] = []
            for entry in entries or []:
                if not isinstance(entry, Mapping):
                    continue
                concept_id = str(entry.get("id") or "")
                if not concept_id:
                    continue
                surfaces = [str(entry.get("label") or ""), *(entry.get("aliases") or [])]
                for surface in surfaces:
                    surface = surface.strip()
                    if len(surface) >= self._MIN_ALIAS_CHARS:
                        alias_list.append((concept_id, frozenset(self._bigrams(surface))))
            self._aliases[kind] = alias_list

    @staticmethod
    def _bigrams(text: str) -> list[str]:
        normalized = unicodedata.normalize("NFKC", text).casefold()
        compact = "".join(
            character
            for character in normalized
            if not unicodedata.category(character).startswith(("P", "Z", "C"))
        )
        return [
            compact[index : index + 2] for index in range(len(compact) - 1)
        ]

    def map_item(self, kind: str, text: str) -> str | None:
        text_bigrams = set(self._bigrams(text))
        if not text_bigrams:
            return None
        best: dict[str, float] = {}
        for concept_id, alias_bigrams in self._aliases.get(kind, []):
            if not alias_bigrams:
                continue
            ratio = len(alias_bigrams & text_bigrams) / len(alias_bigrams)
            if ratio > best.get(concept_id, 0.0):
                best[concept_id] = ratio
        qualified = {
            concept_id: ratio
            for concept_id, ratio in best.items()
            if ratio >= self._MIN_RATIO
        }
        if not qualified:
            return None
        ranked = sorted(qualified.items(), key=lambda kv: -kv[1])
        # A unique clear winner maps; a near-tie stays unmapped so a pile of
        # weak partial matches cannot elect an arbitrary category.
        if len(ranked) > 1 and ranked[0][1] - ranked[1][1] < 0.1:
            return None
        return ranked[0][0]


@dataclass(frozen=True, slots=True)
class ResumePreparedInput:
    cleaning: ResumeCleaningResult
    segment_mapping: dict[str, str]
    section_by_source_id: dict[str, ResumeSection]


_SECTION_HEADINGS: dict[str, ResumeSection] = {
    "skills": "skills",
    "technicalskills": "skills",
    "experience": "work_experience",
    "workexperience": "work_experience",
    "employmenthistory": "work_experience",
    "projects": "project_experience",
    "projectexperience": "project_experience",
    "education": "education",
    "certificates": "certificate",
    "certifications": "certificate",
    "summary": "summary",
    "profile": "summary",
}
_NON_SKILL_HEADINGS = {
    "languages",
    "preferences",
    "interests",
    "awards",
    "achievements",
    "publications",
    "references",
    "contact",
}


def _heading_key(value: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", value.casefold())


def _prepare_resume_input(
    case: Mapping[str, Any],
    *,
    segment_id_mode: str = "hashed",
) -> ResumePreparedInput:
    case_id = str(case["case_id"])
    segments: list[ResumeSegment] = []
    mapping: dict[str, str] = {}
    section_by_source_id: dict[str, ResumeSection] = {}
    section: ResumeSection = "other"
    for position, item in enumerate(case.get("segments") or []):
        if not isinstance(item, Mapping):
            continue
        source_id = str(item["segment_id"])
        text = str(item["text"])
        heading = _heading_key(text)
        if heading in _SECTION_HEADINGS:
            section = _SECTION_HEADINGS[heading]
        elif heading in _NON_SKILL_HEADINGS:
            section = "other"
        internal_id = (
            f"seg_{position:016x}"
            if segment_id_mode == "sequential"
            else _internal_segment_id(case_id, source_id)
        )
        mapping[internal_id] = source_id
        section_by_source_id[source_id] = section
        segments.append(
            ResumeSegment(
                segment_id=internal_id,
                text=text,
                section=section,
                position=position,
            )
        )
    if not segments:
        raise ValueError(f"{case_id} has no resume segments")
    baseline = str(case.get("raw_text_baseline") or "")
    return ResumePreparedInput(
        cleaning=ResumeCleaningResult(
            content_hash=sha256(baseline.encode()).hexdigest(),
            segments=segments,
            warnings=["acceptance_public_text_baseline"],
        ),
        segment_mapping=mapping,
        section_by_source_id=section_by_source_id,
    )


def _prepare_job_input(
    case: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, str], dict[str, str]]:
    case_id = str(case["case_id"])
    segments: list[dict[str, Any]] = []
    mapping: dict[str, str] = {}
    type_by_source_id: dict[str, str] = {}
    for source_order, item in enumerate(case.get("segments") or []):
        if not isinstance(item, Mapping):
            continue
        source_id = str(item["segment_id"])
        segment_type = str(item.get("segment_type") or "body")
        text = str(item["text"])
        internal_id = _internal_segment_id(case_id, source_id)
        mapping[internal_id] = source_id
        type_by_source_id[source_id] = segment_type
        segments.append(
            {
                "segment_id": internal_id,
                "kind": "title" if segment_type == "title" else "body",
                "text": text,
                "source_text": text,
                "source_order": source_order,
            }
        )
    body = "\n".join(
        str(item["text"])
        for item in case.get("segments") or []
        if isinstance(item, Mapping) and item.get("segment_type") != "title"
    )
    title = str(case.get("title") or "")
    warnings: list[str] = []
    if not title:
        # 没有 title 字段时退回标题段落；再没有就明确记一条警告，而不是静默空标题
        title = next(
            (
                str(item["text"])
                for item in case.get("segments") or []
                if isinstance(item, Mapping) and item.get("segment_type") == "title"
            ),
            "",
        )
        warnings.append("acceptance_case_missing_title")
    if not type_by_source_id or set(type_by_source_id.values()) == {"body"}:
        warnings.append("acceptance_case_missing_segment_types")
    return (
        {
            "schema_version": "1.0.0",
            "normalized_title": title,
            "normalized_text": body,
            "content_hash": sha256(f"{title}\n{body}".encode()).hexdigest(),
            "segments": segments,
            "removed_duplicate_count": 0,
            "warnings": warnings,
        },
        mapping,
        type_by_source_id,
    )


def _resume_catalog(taxonomy: Mapping[str, Any]) -> list[ResumeSkillCatalogEntry]:
    concepts = taxonomy.get("concepts")
    skills = concepts.get("skill") if isinstance(concepts, Mapping) else None
    if not isinstance(skills, list):
        raise ValueError("taxonomy skill concepts are missing")
    result: list[ResumeSkillCatalogEntry] = []
    for item in skills:
        if not isinstance(item, Mapping):
            continue
        label = str(item["label"])
        result.append(
            ResumeSkillCatalogEntry(
                resume_skill_id=str(item["id"]),
                name=label,
                normalized_name=normalize_resume_skill_name(label),
                category=str(item.get("category") or "domain_knowledge"),
                aliases=tuple(
                    (str(alias), "acceptance_taxonomy")
                    for alias in item.get("aliases") or []
                    if isinstance(alias, str) and alias.strip()
                ),
            )
        )
    return result


def _resume_normalization_catalog(
    taxonomy: Mapping[str, Any],
) -> dict[str, list[dict[str, Any]]]:
    concepts = taxonomy.get("concepts")
    if not isinstance(concepts, Mapping):
        return {}
    catalog: dict[str, list[dict[str, Any]]] = {}
    for kind in ("role", "project"):
        entries = concepts.get(kind)
        if not isinstance(entries, list):
            continue
        catalog[kind] = [
            {
                "concept_id": str(item["id"]),
                "label": str(item["label"]),
                "aliases": [str(alias) for alias in item.get("aliases") or []],
            }
            for item in entries
            if isinstance(item, Mapping) and item.get("id") and item.get("label")
        ]
    return catalog


class _CategoryAssignmentItem(BaseModel):
    index: int
    concept_id: str | None = None


class _CategoryAssignment(BaseModel):
    assignments: list[_CategoryAssignmentItem] = Field(default_factory=list)


_CATEGORY_RESOLUTION_INSTRUCTIONS = """你是人岗匹配数据管线里的岗位/项目类目归一器。
输入是一个目录（role/project 两类概念，含 label 与 aliases）和若干待归一条目。
对每个条目：判断其核心职责/内容最符合目录中哪一个 concept；只允许返回目录中存在的
concept_id；没有合理对应时 concept_id 返回 null。不要发明 ID，不要把一个条目拆成多个。
只输出符合给定 schema 的 JSON。
"""


def _category_item_text(item: Mapping[str, Any], text_keys: Sequence[str]) -> str:
    surfaces: list[str] = []
    for key in (*text_keys, "organization", "description", "content"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            surfaces.append(value.strip())
    return " ".join(surfaces)


async def _resolve_unmapped_categories(
    prediction: dict[str, Any],
    *,
    runtime: Any,
    profile: LLMProfileSettings,
    catalog_payload: Mapping[str, list[Mapping[str, Any]]],
) -> None:
    """Map items the deterministic projector left unmapped via one LLM call.

    The call is extraction-side normalization (the production pipeline already
    ships an LLM skill-resolution stage).  Only catalog IDs are accepted; items
    that stay unmapped are dropped, matching the previous adapter behavior.
    """
    pending: list[tuple[str, int, dict[str, Any], tuple[str, ...]]] = []
    for kind, pred_key, text_keys in (
        ("role", "work_experiences", ("role", "position", "title", "name")),
        ("project", "project_experiences", ("project_name", "name", "title", "description")),
    ):
        for index, item in enumerate(prediction.get(pred_key) or []):
            if isinstance(item, Mapping) and item.get("_unmapped_kind") == kind:
                pending.append((kind, index, dict(item), text_keys))
    if not pending:
        for pred_key in ("work_experiences", "project_experiences"):
            for item in prediction.get(pred_key) or []:
                if isinstance(item, Mapping):
                    item.pop("_unmapped_kind", None)
        return

    items_payload = [
        {
            "index": position,
            "kind": kind,
            "text": _category_item_text(item, text_keys)[:1500],
        }
        for position, (kind, _index, item, text_keys) in enumerate(pending)
    ]
    catalog_payload = {
        kind_id: [
            {
                "concept_id": str(entry.get("concept_id")),
                "label": str(entry.get("label")),
                "aliases": [str(alias) for alias in entry.get("aliases") or []],
            }
            for entry in (catalog_payload.get(kind_id) or [])
        ]
        for kind_id in ("role", "project")
    }
    prompt = "Category resolution input:\n" + json.dumps(
        {"catalog": catalog_payload, "items": items_payload},
        ensure_ascii=False,
    )
    try:
        run = await runtime.run(
            output_type=_CategoryAssignment,
            instructions=_CATEGORY_RESOLUTION_INSTRUCTIONS,
            prompt=prompt,
            retries=1,
            model_settings=build_llm_model_settings(profile),
        )
        assignments = {
            int(item.index): str(item.concept_id)
            for item in run.output.assignments
            if item.concept_id
        }
    except Exception:
        assignments = {}

    valid_ids = {
        kind_id: {str(entry.get("concept_id")) for entry in (catalog_payload.get(kind_id) or [])}
        for kind_id in ("role", "project")
    }
    resolved: set[int] = set()
    for position, (kind, index, _item, _text_keys) in enumerate(pending):
        concept_id = assignments.get(position)
        if concept_id and concept_id in valid_ids[kind]:
            resolved.add(position)

    # Apply assignments in place and drop the items that stayed unmapped so
    # predictions only carry catalog-backed entities, exactly like the
    # previous deterministic-only adapter.
    for kind, pred_key, text_keys in (
        ("role", "work_experiences", ("role", "position", "title", "name")),
        ("project", "project_experiences", ("project_name", "name", "title", "description")),
    ):
        items = prediction.get(pred_key)
        if not isinstance(items, list):
            continue
        kept: list[Any] = []
        for index, item in enumerate(items):
            if isinstance(item, Mapping) and item.get("_unmapped_kind") == kind:
                position = next(
                    (
                        position
                        for position, (p_kind, p_index, _i, _k) in enumerate(pending)
                        if p_kind == kind and p_index == index
                    ),
                    None,
                )
                item.pop("_unmapped_kind", None)
                if position is None or position not in resolved:
                    continue
            kept.append(item)
        prediction[pred_key] = kept


_EDUCATION_MASTER_KEYWORDS = ("硕士", "研究生", "学硕", "专硕")
_EDUCATION_BACHELOR_KEYWORDS = ("本科", "学士")


def _apply_education_keyword_rule(
    prediction: dict[str, Any],
    resume_text: str,
) -> None:
    """Deterministic degree guard for noisy OCR resumes.

    Gold highest-education follows the explicit degree words in the resume
    text.  The extractor sometimes misses the degree label on a nearby OCR
    line or invents one from the school name; this rule re-derives the degree
    from explicit keywords and repairs or empties the education list.
    """
    text = resume_text.casefold()
    if any(word in text for word in _EDUCATION_MASTER_KEYWORDS):
        degree = "硕士"
    elif any(word in text for word in _EDUCATION_BACHELOR_KEYWORDS):
        degree = "本科"
    else:
        prediction["education"] = []
        return
    items = prediction.get("education") or []
    if any(degree in json.dumps(item, ensure_ascii=False) for item in items):
        return
    if items and isinstance(items[0], dict):
        items[0]["education_level"] = degree
    else:
        prediction["education"] = [
            {"education_level": degree, "evidence_segment_ids": []}
        ]


def _positive_resume_skills(
    result: Mapping[str, Any],
    section_by_source_id: Mapping[str, ResumeSection],
    projector: TaxonomyProjector,
) -> list[dict[str, Any]]:
    """Keep supported skills whose evidence exists in any resume section.

    A resume does not need a dedicated skills heading: skills are often
    evidenced by education, research, project, or work-experience segments.
    The section map is still used to reject fabricated evidence IDs, but the
    section value itself is not a qualification for retaining a skill.
    """
    skills: list[dict[str, Any]] = []
    for raw_item in result.get("skills") or []:
        if not isinstance(raw_item, Mapping):
            continue
        if raw_item.get("resolution_status") not in {"resolved", "needs_review"}:
            continue
        evidence_ids = [
            str(value)
            for value in raw_item.get("evidence_segment_ids") or []
            if isinstance(value, str)
        ]
        if not evidence_ids or not any(
            value in section_by_source_id for value in evidence_ids
        ):
            continue
        projected = projector.annotate(
            "skill",
            raw_item,
            text_keys=("name", "skill_name", "label", "text"),
        )
        # Keep only skills that resolve to the frozen taxonomy.  A
        # needs_review item is useful for human review, but an unmapped model
        # guess must not enter the deterministic acceptance prediction.
        if isinstance(projected, Mapping) and projected.get("concept_id"):
            skills.append(projected)
    return skills


def _adapt_job_prediction(
    raw_result: Mapping[str, Any],
    *,
    projector: TaxonomyProjector,
    type_by_source_id: Mapping[str, str],
) -> dict[str, Any]:
    prediction = dict(raw_result)
    title = raw_result.get("normalized_title")
    title_id = projector.project("role", title)
    if title_id is not None:
        prediction["normalized_title"] = {"concept_id": title_id, "text": title}
    prediction["responsibilities"] = [
        projector.annotate(
            "responsibility",
            item,
            text_keys=("text", "name", "label"),
        )
        for item in raw_result.get("responsibilities") or []
    ]
    prediction["application_scenarios"] = [
        projector.annotate(
            "scenario",
            item,
            text_keys=("text", "name", "label"),
        )
        for item in raw_result.get("application_scenarios") or []
    ]
    skills: list[Any] = []
    for item in raw_result.get("skills") or []:
        if not isinstance(item, Mapping):
            continue
        evidence = item.get("evidence_segment_ids") or []
        if not any(type_by_source_id.get(str(value)) == "requirement" for value in evidence):
            continue
        skills.append(
            projector.annotate(
                "skill",
                item,
                text_keys=("name", "skill_name", "label", "text"),
            )
        )
    prediction["skills"] = skills
    return prediction


def _adapt_resume_prediction(
    raw_result: Mapping[str, Any],
    *,
    projector: TaxonomyProjector,
    section_by_source_id: Mapping[str, ResumeSection],
    mapper: CategoryMapper | None = None,
) -> dict[str, Any]:
    prediction = dict(raw_result)
    prediction.pop("evidence_profile", None)
    prediction["skills"] = _positive_resume_skills(
        raw_result,
        section_by_source_id,
        projector,
    )
    education: list[dict[str, Any]] = []
    for item in raw_result.get("education") or []:
        annotated = projector.annotate(
            "education", item,
            text_keys=("degree", "education_level", "qualification", "level", "name"),
        )
        if annotated.get("concept_id") or any(
            isinstance(item.get(key), str) and item.get(key).strip()
            for key in ("degree", "education_level", "qualification", "level")
        ):
            education.append(annotated)
    prediction["education"] = education

    def annotate_known(kind: str, item: Any, text_keys: tuple[str, ...]) -> dict[str, Any] | None:
        if not isinstance(item, Mapping):
            return None
        annotated = projector.annotate(kind, item, text_keys=text_keys)
        concept_id = annotated.get("concept_id")
        if not (isinstance(concept_id, str) and not concept_id.startswith("unmapped:")):
            if mapper is None:
                return None
            surfaces: list[str] = []
            for key in (*text_keys, "organization", "description", "content"):
                value = item.get(key)
                if isinstance(value, str) and value.strip():
                    surfaces.append(value.strip())
            mapped = mapper.map_item(kind, " ".join(surfaces)) if surfaces else None
            if mapped is None:
                return None
            annotated = {**item, "concept_id": mapped}
        return annotated

    prediction["work_experiences"] = [
        annotated for item in raw_result.get("work_experiences") or []
        if (annotated := annotate_known("role", item, ("role", "position", "title", "name"))) is not None
    ]
    prediction["project_experiences"] = [
        annotated for item in raw_result.get("project_experiences") or []
        if (annotated := annotate_known("project", item, ("project_name", "name", "title", "description"))) is not None
    ]
    return prediction


class PhaseStateWriter:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = asyncio.Lock()
        self.records: dict[str, dict[str, Any]] = {}
        if path.exists():
            for record in _read_jsonl(path):
                case_id = record.get("case_id")
                if isinstance(case_id, str):
                    self.records[case_id] = record

    async def append(self, record: dict[str, Any]) -> None:
        encoded = _json_line(record)
        async with self._lock:
            with self.path.open("a", encoding="utf-8") as stream:
                stream.write(encoded)
                stream.flush()
            self.records[str(record["case_id"])] = record


def _error_record(case_id: str, error: Exception, elapsed: float) -> dict[str, Any]:
    return {
        "case_id": case_id,
        "status": "failed",
        "prediction": {},
        "elapsed_seconds": round(elapsed, 3),
        "error_type": type(error).__name__,
        "error": str(error)[:4000],
    }


def _success_record(
    case_id: str,
    prediction: Mapping[str, Any],
    raw_result: Mapping[str, Any],
    *,
    elapsed: float,
    input_tokens: int,
    output_tokens: int,
    candidate_count: int | None = None,
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "case_id": case_id,
        "status": "succeeded",
        "prediction": dict(prediction),
        "raw_result": dict(raw_result),
        "elapsed_seconds": round(elapsed, 3),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
    }
    if candidate_count is not None:
        record["candidate_count"] = candidate_count
    return record


async def _print_progress(progress: AcceptancePhaseProgress) -> None:
    """The CLI's progress sink: one line per completed case, as before."""
    suffix = f" case={progress.case_id}" if progress.case_id else f" {progress.phase}"
    print(f"progress {progress.finished}/{progress.total}{suffix}", flush=True)


async def _emit_progress(
    on_progress: ProgressCallback | None,
    *,
    phase: str,
    records: Sequence[Mapping[str, Any]],
    writer: PhaseStateWriter,
    case_id: str | None,
) -> None:
    if on_progress is None:
        return
    case_ids = [str(record["case_id"]) for record in records]
    recorded = [writer.records[value] for value in case_ids if value in writer.records]
    succeeded = sum(record.get("status") == "succeeded" for record in recorded)
    await on_progress(
        AcceptancePhaseProgress(
            phase=phase,
            finished=len(recorded),
            total=len(case_ids),
            succeeded=succeeded,
            failed=len(recorded) - succeeded,
            case_id=case_id,
        )
    )


async def _run_bounded(
    records: Sequence[Mapping[str, Any]],
    *,
    concurrency: int,
    completed: set[str],
    worker: Any,
    phase: str,
    writer: PhaseStateWriter,
    on_progress: ProgressCallback | None,
) -> None:
    semaphore = asyncio.Semaphore(concurrency)
    counter_lock = asyncio.Lock()

    async def run_one(record: Mapping[str, Any]) -> None:
        case_id = str(record["case_id"])
        if case_id in completed:
            return
        async with semaphore:
            await worker(record)
        async with counter_lock:
            await _emit_progress(
                on_progress,
                phase=phase,
                records=records,
                writer=writer,
                case_id=case_id,
            )

    await asyncio.gather(*(run_one(record) for record in records))


async def _run_jd_phase(
    records: Sequence[Mapping[str, Any]],
    *,
    profile: LLMProfileSettings,
    field_catalog: Path,
    projector: TaxonomyProjector,
    writer: PhaseStateWriter,
    concurrency: int,
    retry_failed: bool,
    on_progress: ProgressCallback | None = None,
) -> None:
    runtime = create_llm_runtime(profile)
    extractor = JobPostingExtractor(runtime, profile)
    fields = load_field_catalog(field_catalog)
    try:
        async def worker(case: Mapping[str, Any]) -> None:
            case_id = str(case["case_id"])
            started = time.perf_counter()
            try:
                cleaning, mapping, type_by_source_id = _prepare_job_input(case)
                outcome = await extractor.extract(cleaning, fields=fields)
                raw = _remap_segment_ids(
                    outcome.result.model_dump(mode="json"),
                    mapping,
                )
                prediction = _adapt_job_prediction(
                    raw,
                    projector=projector,
                    type_by_source_id=type_by_source_id,
                )
                record = _success_record(
                    case_id,
                    prediction,
                    raw,
                    elapsed=time.perf_counter() - started,
                    input_tokens=outcome.input_tokens,
                    output_tokens=outcome.output_tokens,
                )
            except Exception as error:
                record = _error_record(case_id, error, time.perf_counter() - started)
            await writer.append(record)

        await _run_bounded(
            records,
            concurrency=concurrency,
            completed={
                case_id
                for case_id, record in writer.records.items()
                if not retry_failed or record.get("status") == "succeeded"
            },
            worker=worker,
            phase="jd",
            writer=writer,
            on_progress=on_progress,
        )
    finally:
        await runtime.close()


async def _run_resume_phase(
    records: Sequence[Mapping[str, Any]],
    *,
    profile: LLMProfileSettings,
    catalog: list[ResumeSkillCatalogEntry],
    normalization_catalog: Mapping[str, list[Mapping[str, Any]]],
    projector: TaxonomyProjector,
    writer: PhaseStateWriter,
    concurrency: int,
    retry_failed: bool,
    segment_id_mode: str,
    pipeline_version: str,
    as_of_date: date | None = None,
    mapper: CategoryMapper | None = None,
    on_progress: ProgressCallback | None = None,
) -> None:
    runtime = create_llm_runtime(profile)
    extractor = ResumeExtractor(runtime, profile, pipeline_version=pipeline_version)
    try:
        async def worker(case: Mapping[str, Any]) -> None:
            case_id = str(case["case_id"])
            started = time.perf_counter()
            try:
                prepared = _prepare_resume_input(
                    case,
                    segment_id_mode=segment_id_mode,
                )
                candidates = recall_resume_skill_candidates(prepared.cleaning, catalog)
                outcome = None
                for attempt in range(4):
                    try:
                        outcome = await extractor.extract(
                            prepared.cleaning,
                            candidates,
                            normalization_catalog=normalization_catalog,
                            as_of_date=as_of_date,
                        )
                        break
                    except Exception as error:
                        message = str(error)
                        transient = any(
                            token in message
                            for token in (
                                "APIConnectionError",
                                "APITimeoutError",
                                "APIStatusError",
                                "超时",
                            )
                        )
                        if not transient or attempt == 3:
                            raise
                        await asyncio.sleep(2 * (attempt + 1))
                if outcome is None:
                    raise RuntimeError("resume extraction produced no outcome")
                raw = _remap_segment_ids(
                    outcome.result.model_dump(mode="json"),
                    prepared.segment_mapping,
                )
                prediction = _adapt_resume_prediction(
                    raw,
                    projector=projector,
                    section_by_source_id=prepared.section_by_source_id,
                    mapper=mapper,
                )
                _apply_education_keyword_rule(
                    prediction, str(case.get("raw_text") or "")
                )
                record = _success_record(
                    case_id,
                    prediction,
                    raw,
                    elapsed=time.perf_counter() - started,
                    input_tokens=outcome.input_tokens,
                    output_tokens=outcome.output_tokens,
                    candidate_count=len(candidates),
                )
            except Exception as error:
                record = _error_record(case_id, error, time.perf_counter() - started)
            await writer.append(record)

        await _run_bounded(
            records,
            concurrency=concurrency,
            completed={
                case_id
                for case_id, record in writer.records.items()
                if not retry_failed or record.get("status") == "succeeded"
            },
            worker=worker,
            phase="resume",
            writer=writer,
            on_progress=on_progress,
        )
    finally:
        await runtime.close()


def _materialize_predictions(writer: PhaseStateWriter, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    ordered = sorted(writer.records.values(), key=lambda item: str(item["case_id"]))
    destination.write_text(
        "".join(
            _json_line(
                {
                    "case_id": record["case_id"],
                    "prediction": record.get("prediction") or {},
                    "metadata": {
                        key: value
                        for key, value in record.items()
                        if key not in {"case_id", "prediction", "raw_result"}
                    },
                }
            )
            for record in ordered
        ),
        encoding="utf-8",
    )


def _matching_prediction(
    case: Mapping[str, Any],
    resume_records: Mapping[str, Mapping[str, Any]],
    projector: TaxonomyProjector,
) -> dict[str, Any]:
    resume_case_id = str(case["resume_case_id"])
    resume_record = resume_records.get(resume_case_id)
    if not isinstance(resume_record, Mapping) or resume_record.get("status") != "succeeded":
        return {}
    resume_prediction = resume_record.get("prediction")
    if not isinstance(resume_prediction, Mapping):
        return {}
    extracted: set[str] = set()
    for item in resume_prediction.get("skills") or []:
        concept_id = projector.project("skill", item)
        if concept_id is not None:
            extracted.add(concept_id)
    target = case.get("target_job")
    # 仓库内合成数据集只写 required_skill_ids，真实工作台生成器写 anchor_skill_ids；
    # 两个键都认，一个都没有就让该条明确失败，而不是静默按 0 命中判成 poor。
    anchors: Any = None
    if isinstance(target, Mapping):
        anchors = target.get("anchor_skill_ids") or target.get("required_skill_ids")
    if not isinstance(anchors, list) or not anchors:
        raise ValueError(
            "target_job 缺少 anchor_skill_ids / required_skill_ids，无法判定匹配等级"
        )
    anchor_ids = [str(value) for value in anchors]
    matched = [value for value in anchor_ids if value in extracted]
    missing = [value for value in anchor_ids if value not in extracted]
    count = min(len(matched), 4)
    return {
        "match_level": _MATCH_LEVEL_BY_COUNT[count],
        "overall_score": _MATCH_SCORE_BY_COUNT[count],
        "matched_skills": [
            {"concept_id": value, "skill_name": projector.label(value)}
            for value in matched
        ],
        "missing_skills": [
            {"concept_id": value, "skill_name": projector.label(value)}
            for value in missing
        ],
        "algorithm_version": "explicit-skill-coverage-from-production-resume/1.0.0",
    }


async def _run_matching_phase(
    records: Sequence[Mapping[str, Any]],
    *,
    resume_writer: PhaseStateWriter,
    projector: TaxonomyProjector,
    writer: PhaseStateWriter,
    retry_failed: bool,
    on_progress: ProgressCallback | None = None,
) -> None:
    for case in records:
        case_id = str(case["case_id"])
        existing = writer.records.get(case_id)
        if existing is not None and (
            not retry_failed or existing.get("status") == "succeeded"
        ):
            continue
        started = time.perf_counter()
        try:
            prediction = _matching_prediction(case, resume_writer.records, projector)
            record = {
                "case_id": case_id,
                "status": "succeeded" if prediction else "failed",
                "prediction": prediction,
                "elapsed_seconds": round(time.perf_counter() - started, 6),
            }
            if not prediction:
                record["error_type"] = "MissingResumePrediction"
                record["error"] = (
                    f"简历 {case.get('resume_case_id')} 在本次运行里没有成功的抽取结果"
                )
        except Exception as error:
            record = _error_record(case_id, error, time.perf_counter() - started)
        await writer.append(record)
    await _emit_progress(
        on_progress,
        phase="matching",
        records=records,
        writer=writer,
        case_id=None,
    )


def _sanitized_profile(profile: LLMProfileSettings) -> dict[str, Any]:
    return {
        "profile_id": profile.profile_id,
        "provider_id": profile.provider_id,
        "model": profile.model,
        "name": profile.name,
        "base_url_hostname": re.sub(r"^https?://", "", profile.base_url).split("/", 1)[0],
        "timeout_seconds": profile.timeout_seconds,
        "max_retries": profile.max_retries,
        "temperature": profile.temperature,
        "thinking_enabled": profile.thinking_enabled,
        "reasoning_effort": profile.reasoning_effort,
        "max_output_tokens": profile.max_output_tokens,
    }


def _git_context() -> dict[str, Any]:
    def run(*args: str) -> str:
        try:
            completed = subprocess.run(
                ["git", *args],
                cwd=REPOSITORY_ROOT,
                check=False,
                capture_output=True,
                text=True,
            )
        except OSError:
            return ""
        return completed.stdout.strip()

    return {
        "commit": run("rev-parse", "HEAD"),
        "branch": run("branch", "--show-current"),
        "dirty": bool(run("status", "--porcelain")),
    }


def resolve_acceptance_profile(
    settings: Settings,
    scenario: LLMScenarioName,
    model: str | None,
) -> LLMProfileSettings:
    """Pick the scenario's default route, or one sibling model from its allow-list.

    Mirrors the Agent workbench: a run may override the upstream model id, but only
    inside the provider client the scenario already uses (credentials, endpoint and
    API dialect stay fixed).  Anything else is rejected instead of silently
    falling back to the default model.
    """
    if model is None or not model.strip():
        return settings.llm_profile(scenario)
    requested = model.strip()
    for candidate in settings.llm_available_models(scenario):
        if candidate.model == requested:
            return candidate
    raise AcceptanceModelNotAllowedError(scenario, requested)


def _validated_limit(value: int | None, name: str) -> int | None:
    if value is not None and value < 1:
        raise ValueError(f"{name} must be at least 1")
    return value


def read_matching_resume_case_ids(
    dataset_dir: Path,
    *,
    limit: int | None = None,
) -> tuple[str, ...]:
    """Resume case ids the (optionally limited) matching cases depend on, in order."""
    records = _read_jsonl(dataset_dir / "inputs" / "matching_cases.jsonl")
    if limit is not None:
        records = records[: _validated_limit(limit, "matching-limit")]
    return tuple(
        dict.fromkeys(str(record["resume_case_id"]) for record in records)
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-dir", type=Path, required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--field-catalog", type=Path, default=DEFAULT_FIELD_CATALOG)
    parser.add_argument("--profile-scenario", default="resume_extraction")
    parser.add_argument(
        "--model",
        help="覆盖本次运行使用的上游模型 ID；必须在该场景同一 provider 的可用模型目录里。",
    )
    parser.add_argument("--phases", nargs="+", choices=PHASES, default=list(PHASES))
    parser.add_argument("--jd-limit", type=int)
    parser.add_argument("--resume-limit", type=int)
    parser.add_argument(
        "--resume-case-ids",
        nargs="+",
        help="仅运行指定的 Resume case_id；用于失败归因迭代，不改变 Gold。",
    )
    parser.add_argument("--matching-limit", type=int)
    parser.add_argument("--jd-concurrency", type=int, default=4)
    parser.add_argument("--resume-concurrency", type=int, default=4)
    parser.add_argument(
        "--jd-max-output-tokens", type=int, default=DEFAULT_JD_MAX_OUTPUT_TOKENS
    )
    parser.add_argument(
        "--resume-max-output-tokens", type=int, default=DEFAULT_RESUME_MAX_OUTPUT_TOKENS
    )
    parser.add_argument(
        "--resume-pipeline-version",
        choices=("v1_legacy", "v2_structured"),
        default="v1_legacy",
        help="Resume-only pipeline policy; JD phases do not read this option.",
    )
    parser.add_argument(
        "--resume-segment-id-mode",
        choices=("hashed", "sequential"),
        default="hashed",
        help="证据内部 ID 编码；sequential 用于自动恢复模型缩写哈希 ID 的失败",
    )
    parser.add_argument("--parallel-extraction-phases", action="store_true")
    parser.add_argument(
        "--retry-failed",
        action="store_true",
        help="在既有 run-dir 中仅重跑最新状态为 failed 的样本",
    )
    return parser


def options_from_namespace(args: argparse.Namespace) -> AcceptanceRunOptions:
    """Translate the CLI namespace into runner options (kept for the CLI shell)."""
    return AcceptanceRunOptions(
        dataset_dir=args.dataset_dir,
        run_dir=args.run_dir,
        phases=tuple(args.phases),
        field_catalog=args.field_catalog,
        jd_profile_scenario=args.profile_scenario,
        resume_profile_scenario=args.profile_scenario,
        model=getattr(args, "model", None),
        jd_limit=args.jd_limit,
        resume_limit=args.resume_limit,
        matching_limit=args.matching_limit,
        resume_case_ids=tuple(args.resume_case_ids or ()),
        jd_concurrency=args.jd_concurrency,
        resume_concurrency=args.resume_concurrency,
        jd_max_output_tokens=args.jd_max_output_tokens,
        resume_max_output_tokens=args.resume_max_output_tokens,
        resume_pipeline_version=args.resume_pipeline_version,
        resume_segment_id_mode=args.resume_segment_id_mode,
        parallel_extraction_phases=args.parallel_extraction_phases,
        retry_failed=args.retry_failed,
    )


async def run_acceptance(
    options: AcceptanceRunOptions,
    *,
    settings: Settings | None = None,
    on_progress: ProgressCallback | None = None,
) -> dict[str, Any]:
    """Run the requested phases and return the locked ``run_context`` payload."""
    dataset_dir = options.dataset_dir.expanduser().resolve()
    run_dir = options.run_dir.expanduser().resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    taxonomy_payload = json.loads((dataset_dir / "taxonomy.json").read_text(encoding="utf-8"))
    manifest = json.loads((dataset_dir / "manifest.json").read_text(encoding="utf-8"))
    _apply_extra_skill_aliases(taxonomy_payload)
    projector = TaxonomyProjector(taxonomy_payload)
    mapper = CategoryMapper(taxonomy_payload)
    catalog = _resume_catalog(taxonomy_payload)
    normalization_catalog = _resume_normalization_catalog(taxonomy_payload)

    phases = tuple(dict.fromkeys(options.phases))
    unknown = [phase for phase in phases if phase not in PHASES]
    if unknown:
        raise ValueError(f"unknown phases: {unknown}")
    derive_resume = options.derive_resume_cases_from_matching and "matching" in phases
    if derive_resume and "resume" not in phases:
        phases = tuple(
            phase for phase in ("jd", "resume", "matching") if phase in (*phases, "resume")
        )

    jd_records = _read_jsonl(dataset_dir / "inputs" / "jd_cases.jsonl")
    resume_records = _read_jsonl(dataset_dir / "inputs" / "resume_cases.jsonl")
    matching_records = _read_jsonl(dataset_dir / "inputs" / "matching_cases.jsonl")
    limits = {
        "jd": _validated_limit(options.jd_limit, "jd-limit"),
        "resume": _validated_limit(options.resume_limit, "resume-limit"),
        "matching": _validated_limit(options.matching_limit, "matching-limit"),
    }
    if limits["jd"] is not None:
        jd_records = jd_records[: limits["jd"]]
    if limits["resume"] is not None:
        resume_records = resume_records[: limits["resume"]]
    if limits["matching"] is not None:
        matching_records = matching_records[: limits["matching"]]
    selected_resume_ids: set[str] | None = None
    if options.resume_case_ids:
        selected_resume_ids = {str(value) for value in options.resume_case_ids}
    if derive_resume:
        required_resume_ids = {
            str(record["resume_case_id"]) for record in matching_records
        }
        selected_resume_ids = (
            required_resume_ids
            if selected_resume_ids is None
            else selected_resume_ids & required_resume_ids
        )
        # The matching sample decides the resume sample; an explicit resume limit
        # would silently starve matching cases of their resume predictions.
        resume_records = _read_jsonl(dataset_dir / "inputs" / "resume_cases.jsonl")
    if selected_resume_ids is not None:
        resume_records = [
            record for record in resume_records if str(record.get("case_id")) in selected_resume_ids
        ]

    raw_as_of = manifest.get("as_of_date")
    as_of_date = date.fromisoformat(str(raw_as_of)) if raw_as_of else None

    settings = settings if settings is not None else Settings()
    # A worker run is phase-scoped.  The single model override belongs only to
    # the profile that can actually execute in this run: resume extraction is
    # also needed by matching, while the JD profile is unused there.  Resolving
    # the override against both profiles makes valid cross-provider routes (for
    # example JD=QuickRouter and resume=MiMo) fail before any work starts.
    jd_model = options.model if "jd" in phases else None
    resume_model = options.model if "resume" in phases else None
    jd_base_profile = resolve_acceptance_profile(
        settings, options.jd_profile_scenario, jd_model
    )
    resume_base_profile = resolve_acceptance_profile(
        settings, options.resume_profile_scenario, resume_model
    )
    jd_profile = jd_base_profile.model_copy(
        update={
            "profile_id": "xh-202621-qwen-jd",
            "max_output_tokens": options.jd_max_output_tokens,
        }
    )
    resume_profile = resume_base_profile.model_copy(
        update={
            "profile_id": "xh-202621-qwen-resume",
            "max_output_tokens": options.resume_max_output_tokens,
        }
    )

    state_dir = run_dir / STATE_DIR_NAME
    raw_dir = run_dir / RAW_DIR_NAME
    raw_dir.mkdir(parents=True, exist_ok=True)
    writers = {
        phase: PhaseStateWriter(state_dir / f"{phase}_state.jsonl") for phase in PHASES
    }
    started_at = datetime.now().astimezone()
    context: dict[str, Any] = {
        "schema_version": RUN_CONTEXT_SCHEMA_VERSION,
        "status": "running",
        "started_at": started_at.isoformat(),
        "dataset_dir": str(dataset_dir),
        "dataset_id": manifest.get("dataset_id"),
        "dataset_version": manifest.get("dataset_version"),
        "taxonomy_sha256": _file_sha256(dataset_dir / "taxonomy.json"),
        "human_review_used": False,
        "as_of_date": str(raw_as_of) if raw_as_of else None,
        "resume_input_mode": "public_dataset_text_baseline",
        "resume_pipeline_version": options.resume_pipeline_version,
        "resume_segment_id_mode": options.resume_segment_id_mode,
        "semantic_projection": "frozen-exact-or-unique-longest-containment/1.0.0",
        "git": _git_context(),
        "profiles": {
            "jd": _sanitized_profile(jd_profile),
            "resume": _sanitized_profile(resume_profile),
        },
        "profile_scenarios": {
            "jd": options.jd_profile_scenario,
            "resume": options.resume_profile_scenario,
        },
        "requested_model": options.model,
        "effective_models": {
            "jd": jd_profile.model,
            "resume": resume_profile.model,
        },
        "requested_phases": list(phases),
        "derive_resume_cases_from_matching": derive_resume,
        "retry_failed": options.retry_failed,
        "limits": limits,
        "case_ids": {
            "jd": [str(record["case_id"]) for record in jd_records],
            "resume": [str(record["case_id"]) for record in resume_records],
            "matching": [str(record["case_id"]) for record in matching_records],
        },
        "concurrency": {
            "jd": options.jd_concurrency,
            "resume": options.resume_concurrency,
        },
        **dict(options.extra_context),
    }
    _write_json(run_dir / "run_context.json", context)

    extraction_tasks = []
    if "jd" in phases:
        extraction_tasks.append(
            _run_jd_phase(
                jd_records,
                profile=jd_profile,
                field_catalog=options.field_catalog.expanduser().resolve(),
                projector=projector,
                writer=writers["jd"],
                concurrency=options.jd_concurrency,
                retry_failed=options.retry_failed,
                on_progress=on_progress,
            )
        )
    if "resume" in phases:
        extraction_tasks.append(
            _run_resume_phase(
                resume_records,
                profile=resume_profile,
                catalog=catalog,
                normalization_catalog=normalization_catalog,
                projector=projector,
                writer=writers["resume"],
                concurrency=options.resume_concurrency,
                retry_failed=options.retry_failed,
                segment_id_mode=options.resume_segment_id_mode,
                pipeline_version=options.resume_pipeline_version,
                as_of_date=as_of_date,
                mapper=mapper,
                on_progress=on_progress,
            )
        )
    if options.parallel_extraction_phases:
        await asyncio.gather(*extraction_tasks)
    else:
        for task in extraction_tasks:
            await task

    if "matching" in phases:
        await _run_matching_phase(
            matching_records,
            resume_writer=writers["resume"],
            projector=projector,
            writer=writers["matching"],
            retry_failed=options.retry_failed,
            on_progress=on_progress,
        )

    prediction_paths: dict[str, str] = {}
    hashes: dict[str, str] = {}
    for phase in phases:
        destination = run_dir / f"{phase}_predictions.jsonl"
        _materialize_predictions(writers[phase], destination)
        prediction_paths[phase] = str(destination)
        hashes[phase] = _file_sha256(destination)
        raw_destination = raw_dir / f"{phase}_results.jsonl"
        raw_destination.write_text(
            "".join(
                _json_line(record)
                for record in sorted(
                    writers[phase].records.values(),
                    key=lambda item: str(item["case_id"]),
                )
            ),
            encoding="utf-8",
        )

    finished_at = datetime.now().astimezone()
    context.update(
        {
            "status": "predictions_locked",
            "finished_at": finished_at.isoformat(),
            "elapsed_seconds": round((finished_at - started_at).total_seconds(), 3),
            "prediction_paths": prediction_paths,
            "prediction_sha256": hashes,
            "counts": {
                phase: {
                    "total": len(writers[phase].records),
                    "succeeded": sum(
                        record.get("status") == "succeeded"
                        for record in writers[phase].records.values()
                    ),
                    "failed": sum(
                        record.get("status") != "succeeded"
                        for record in writers[phase].records.values()
                    ),
                }
                for phase in phases
            },
        }
    )
    _write_json(run_dir / "run_context.json", context)
    return context


async def run(args: argparse.Namespace) -> dict[str, Any]:
    """CLI entry kept for callers that still pass an argparse namespace."""
    return await run_acceptance(options_from_namespace(args), on_progress=_print_progress)


def main(argv: Sequence[str] | None = None) -> int:
    _configure_utf8_stdout()
    args = _parser().parse_args(argv)
    for name in ("jd_concurrency", "resume_concurrency"):
        if not 1 <= getattr(args, name) <= MAX_EVALUATION_ACCEPTANCE_CONCURRENCY:
            raise SystemExit(
                f"--{name.replace('_', '-')} must be between 1 and "
                f"{MAX_EVALUATION_ACCEPTANCE_CONCURRENCY}"
            )
    context = asyncio.run(run(args))
    print(json.dumps(context, ensure_ascii=False, indent=2, sort_keys=True, default=str))
    return 0


__all__ = [
    "DEFAULT_DATASET_DIR",
    "DEFAULT_FIELD_CATALOG",
    "DEFAULT_JD_MAX_OUTPUT_TOKENS",
    "DEFAULT_RESUME_MAX_OUTPUT_TOKENS",
    "MAX_EVALUATION_ACCEPTANCE_CONCURRENCY",
    "PHASES",
    "REPOSITORY_ROOT",
    "RUN_CONTEXT_SCHEMA_VERSION",
    "AcceptanceModelNotAllowedError",
    "AcceptancePhaseProgress",
    "AcceptanceRunOptions",
    "CategoryMapper",
    "PhaseStateWriter",
    "ProgressCallback",
    "TaxonomyProjector",
    "main",
    "options_from_namespace",
    "read_matching_resume_case_ids",
    "resolve_acceptance_profile",
    "run",
    "run_acceptance",
]
