"""Deterministic semantic scoring for the XH-202621 acceptance dataset.

The scorer compares canonical concepts, evidence references, numeric intervals,
and match classes.  It deliberately does not compare free-form LLM strings for
literal equality.  Only aliases frozen in the dataset taxonomy are equivalent;
unknown text remains an error instead of being accepted by a second LLM judge.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
import json
import math
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence
import unicodedata

from jsonschema import Draft202012Validator


POLICY_VERSION = "xh-202621-semantic-acceptance/1.3.0"
DEFAULT_THRESHOLDS = {
    "jd_semantic_accuracy": 0.90,
    "resume_semantic_accuracy": 0.90,
    "matching_accuracy": 0.90,
}

JD_WEIGHTS = {
    "normalized_title": 0.12,
    "field": 0.08,
    "level": 0.05,
    "responsibilities": 0.20,
    "required_skills": 0.30,
    "preferred_skills": 0.10,
    "application_scenarios": 0.10,
    "evidence": 0.05,
}
RESUME_WEIGHTS = {
    "skills": 0.50,
    "education": 0.15,
    "work_experience_years": 0.15,
    "work_roles": 0.10,
    "projects": 0.05,
    "evidence": 0.05,
}
MATCHING_WEIGHTS = {
    "match_level": 0.60,
    "overall_score": 0.15,
    "matched_skills": 0.15,
    "missing_skills": 0.10,
}

_REQUIREMENT_ALIASES = {
    "required": "required",
    "must": "required",
    "mandatory": "required",
    "必备": "required",
    "必须": "required",
    "硬性": "required",
    "preferred": "preferred",
    "nicetohave": "preferred",
    "bonus": "preferred",
    "优先": "preferred",
    "加分": "preferred",
}
_MATCH_LEVEL_BY_SCORE = (
    (0.80, "excellent"),
    (0.60, "good"),
    (0.40, "fair"),
    (0.00, "poor"),
)
_EDUCATION_RANK = {
    "degree_other": 0,
    "degree_associate": 1,
    "degree_bachelor": 2,
    "degree_master": 3,
    "degree_doctor": 4,
}


def normalize_text(value: str) -> str:
    """Normalize typography without guessing at semantic similarity."""

    normalized = unicodedata.normalize("NFKC", value).casefold().strip()
    return "".join(
        character
        for character in normalized
        if not unicodedata.category(character).startswith(("P", "Z", "C"))
    )


def _round(value: float) -> float:
    return round(value, 6)


def _safe_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and math.isfinite(float(value)):
        return float(value)
    if isinstance(value, str):
        try:
            parsed = float(value.strip().rstrip("%"))
        except ValueError:
            return None
        if value.strip().endswith("%"):
            parsed /= 100
        return parsed if math.isfinite(parsed) else None
    return None


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    return [value]


def _first_text(value: Any, keys: Sequence[str]) -> str | None:
    if isinstance(value, str):
        return value
    if not isinstance(value, Mapping):
        return None
    for key in keys:
        candidate = value.get(key)
        if isinstance(candidate, str) and candidate.strip():
            return candidate
    return None


def _evidence_ids(value: Any) -> set[str]:
    if not isinstance(value, Mapping):
        return set()
    result: set[str] = set()
    for key in ("evidence_segment_ids", "evidence_ids", "segment_ids"):
        for item in _as_list(value.get(key)):
            if isinstance(item, str) and item:
                result.add(item)
    return result


@dataclass(frozen=True, slots=True)
class SetScore:
    precision: float
    recall: float
    f1: float
    true_positive: int
    false_positive: int
    false_negative: int


def score_sets(expected: Iterable[str], actual: Iterable[str]) -> SetScore:
    expected_set = set(expected)
    actual_set = set(actual)
    true_positive = len(expected_set & actual_set)
    false_positive = len(actual_set - expected_set)
    false_negative = len(expected_set - actual_set)
    precision_denominator = true_positive + false_positive
    recall_denominator = true_positive + false_negative
    precision = true_positive / precision_denominator if precision_denominator else 1.0
    recall = true_positive / recall_denominator if recall_denominator else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return SetScore(
        precision=_round(precision),
        recall=_round(recall),
        f1=_round(f1),
        true_positive=true_positive,
        false_positive=false_positive,
        false_negative=false_negative,
    )


class FrozenTaxonomy:
    """Exact alias registry frozen with the acceptance dataset."""

    def __init__(self, payload: Mapping[str, Any]) -> None:
        concepts = payload.get("concepts")
        if not isinstance(concepts, Mapping):
            raise ValueError("taxonomy.concepts 必须是对象")
        self._alias_to_id: dict[str, dict[str, str]] = {}
        self._ids: dict[str, set[str]] = {}
        for raw_kind, raw_entries in concepts.items():
            kind = str(raw_kind)
            alias_map: dict[str, str] = {}
            concept_ids: set[str] = set()
            for entry in _as_list(raw_entries):
                if not isinstance(entry, Mapping):
                    raise ValueError(f"taxonomy.{kind} 条目必须是对象")
                concept_id = str(entry.get("id") or "").strip()
                label = str(entry.get("label") or "").strip()
                if not concept_id or not label:
                    raise ValueError(f"taxonomy.{kind} 缺少 id 或 label")
                if concept_id in concept_ids:
                    raise ValueError(f"taxonomy.{kind} 重复 id: {concept_id}")
                concept_ids.add(concept_id)
                aliases = [concept_id, label, *_as_list(entry.get("aliases"))]
                for alias in aliases:
                    if not isinstance(alias, str) or not alias.strip():
                        continue
                    key = normalize_text(alias)
                    previous = alias_map.get(key)
                    if previous is not None and previous != concept_id:
                        raise ValueError(
                            f"taxonomy.{kind} 别名冲突: {alias!r} -> "
                            f"{previous}, {concept_id}"
                        )
                    alias_map[key] = concept_id
            self._alias_to_id[kind] = alias_map
            self._ids[kind] = concept_ids

    @classmethod
    def from_path(cls, path: Path) -> FrozenTaxonomy:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return cls(payload)

    def canonicalize(self, kind: str, value: Any) -> str:
        concept_ids = self._ids.get(kind, set())
        if isinstance(value, Mapping):
            for key in ("concept_id", "canonical_id", "id"):
                raw_id = value.get(key)
                if isinstance(raw_id, str) and raw_id in concept_ids:
                    return raw_id
            value = _first_text(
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
                    "level",
                    "value",
                ),
            )
        if not isinstance(value, str) or not value.strip():
            return "unmapped:<empty>"
        normalized = normalize_text(value)
        return self._alias_to_id.get(kind, {}).get(
            normalized,
            f"unmapped:{normalized}",
        )


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    with path.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            record = json.loads(line)
            if not isinstance(record, dict):
                raise ValueError(f"{path}:{line_number} 必须是 JSON 对象")
            case_id = record.get("case_id")
            if not isinstance(case_id, str) or not case_id:
                raise ValueError(f"{path}:{line_number} 缺少 case_id")
            if case_id in seen:
                raise ValueError(f"{path}:{line_number} 重复 case_id: {case_id}")
            seen.add(case_id)
            records.append(record)
    return records


def _prediction_payload(record: Mapping[str, Any]) -> dict[str, Any]:
    prediction = record.get("prediction")
    if isinstance(prediction, dict):
        return prediction
    return {
        str(key): value
        for key, value in record.items()
        if key not in {"case_id", "metadata"}
    }


def _prediction_map(path: Path) -> dict[str, dict[str, Any]]:
    return {
        str(record["case_id"]): _prediction_payload(record)
        for record in _load_jsonl(path)
    }


def _surface_values(values: Any, text_keys: Sequence[str]) -> list[str]:
    surfaces: list[str] = []
    for value in _as_list(values):
        surface = _first_text(value, text_keys) if isinstance(value, Mapping) else value
        if isinstance(surface, str) and surface.strip():
            surfaces.append(surface.strip())
    return surfaces


def _append_unmapped(
    queue: list[dict[str, str]],
    *,
    case_id: str,
    metric: str,
    field: str,
    kind: str,
    surfaces: Iterable[str],
    taxonomy: FrozenTaxonomy,
) -> None:
    for surface in surfaces:
        canonical = taxonomy.canonicalize(kind, surface)
        if canonical.startswith("unmapped:"):
            queue.append(
                {
                    "case_id": case_id,
                    "metric": metric,
                    "field": field,
                    "kind": kind,
                    "surface_form": surface,
                    "normalized_form": normalize_text(surface),
                    "status": "automatic_unmapped_miss",
                }
            )


def collect_unmapped_diagnostics(
    jd_predictions: Mapping[str, Mapping[str, Any]],
    resume_predictions: Mapping[str, Mapping[str, Any]],
    matching_predictions: Mapping[str, Mapping[str, Any]],
    taxonomy: FrozenTaxonomy,
) -> list[dict[str, str]]:
    """Collect non-empty surface forms scored as automatic mismatches."""

    queue: list[dict[str, str]] = []
    for case_id, prediction in jd_predictions.items():
        for field, kind in (
            ("normalized_title", "role"),
            ("field", "field"),
            ("level", "level"),
        ):
            value = prediction.get(field)
            surfaces = [value] if isinstance(value, str) and value.strip() else []
            _append_unmapped(
                queue,
                case_id=case_id,
                metric="jd",
                field=field,
                kind=kind,
                surfaces=surfaces,
                taxonomy=taxonomy,
            )
        for field, kind, keys in (
            ("responsibilities", "responsibility", ("text", "name", "label")),
            ("application_scenarios", "scenario", ("text", "name", "label")),
            ("required_skills", "skill", ("name", "skill_name", "label", "text")),
            ("preferred_skills", "skill", ("name", "skill_name", "label", "text")),
            ("skills", "skill", ("name", "skill_name", "label", "text")),
        ):
            _append_unmapped(
                queue,
                case_id=case_id,
                metric="jd",
                field=field,
                kind=kind,
                surfaces=_surface_values(prediction.get(field), keys),
                taxonomy=taxonomy,
            )

    for case_id, prediction in resume_predictions.items():
        profile = _resume_profile(prediction)
        for field, kind, keys in (
            (
                "education",
                "education",
                ("degree", "education_level", "qualification", "level", "name"),
            ),
            ("work_experiences", "role", ("role", "position", "title", "name")),
            (
                "project_experiences",
                "project",
                ("project_name", "name", "title", "description"),
            ),
            ("skills", "skill", ("name", "skill_name", "label", "text")),
        ):
            _append_unmapped(
                queue,
                case_id=case_id,
                metric="resume",
                field=field,
                kind=kind,
                surfaces=_surface_values(profile.get(field), keys),
                taxonomy=taxonomy,
            )

    for case_id, prediction in matching_predictions.items():
        raw_level = prediction.get("match_level") or prediction.get("level")
        if isinstance(raw_level, str) and raw_level.strip():
            _append_unmapped(
                queue,
                case_id=case_id,
                metric="matching",
                field="match_level",
                kind="match_level",
                surfaces=[raw_level],
                taxonomy=taxonomy,
            )
        for field in ("matched_skills", "missing_skills"):
            _append_unmapped(
                queue,
                case_id=case_id,
                metric="matching",
                field=field,
                kind="skill",
                surfaces=_surface_values(
                    prediction.get(field),
                    ("skill_name", "name", "label", "text"),
                ),
                taxonomy=taxonomy,
            )

    unique = {
        (
            item["case_id"],
            item["metric"],
            item["field"],
            item["kind"],
            item["normalized_form"],
        ): item
        for item in queue
    }
    return [unique[key] for key in sorted(unique)]


def _supported_item_values(
    values: Any,
    *,
    taxonomy: FrozenTaxonomy,
    kind: str,
    text_keys: Sequence[str],
) -> tuple[set[str], dict[str, set[str]]]:
    concepts: set[str] = set()
    evidence: dict[str, set[str]] = {}
    for item in _as_list(values):
        value = item
        if isinstance(item, Mapping) and not any(
            isinstance(item.get(key), str) and item.get(key)
            for key in ("concept_id", "canonical_id", "id")
        ):
            value = _first_text(item, text_keys)
        concept_id = taxonomy.canonicalize(kind, value)
        concepts.add(concept_id)
        evidence.setdefault(concept_id, set()).update(_evidence_ids(item))
    return concepts, evidence


def _prediction_skill_groups(
    prediction: Mapping[str, Any],
    taxonomy: FrozenTaxonomy,
) -> tuple[set[str], set[str], dict[str, set[str]]]:
    required: set[str] = set()
    preferred: set[str] = set()
    evidence: dict[str, set[str]] = {}

    def add(item: Any, requirement_type: str) -> None:
        value = item
        if isinstance(item, Mapping) and not any(
            isinstance(item.get(key), str) and item.get(key)
            for key in ("concept_id", "canonical_id", "id")
        ):
            value = _first_text(item, ("name", "skill_name", "label", "text"))
        concept_id = taxonomy.canonicalize("skill", value)
        target = required if requirement_type == "required" else preferred
        target.add(concept_id)
        evidence.setdefault(concept_id, set()).update(_evidence_ids(item))

    for item in _as_list(prediction.get("required_skills")):
        add(item, "required")
    for item in _as_list(prediction.get("preferred_skills")):
        add(item, "preferred")
    for item in _as_list(prediction.get("skills")):
        raw_type = item.get("requirement_type") if isinstance(item, Mapping) else None
        normalized_type = _REQUIREMENT_ALIASES.get(normalize_text(str(raw_type or "")))
        if normalized_type is not None:
            add(item, normalized_type)
    return required, preferred, evidence


def _score_evidence(
    expected: Mapping[str, Any],
    actual: Mapping[str, set[str]],
) -> float:
    checks: list[float] = []
    for concept_id, raw_segments in expected.items():
        accepted = {
            str(segment)
            for segment in _as_list(raw_segments)
            if isinstance(segment, str)
        }
        if not accepted:
            continue
        checks.append(1.0 if accepted & actual.get(str(concept_id), set()) else 0.0)
    return sum(checks) / len(checks) if checks else 1.0


def _singleton_score(
    expected: str,
    actual: Any,
    *,
    taxonomy: FrozenTaxonomy,
    kind: str,
) -> float:
    return 1.0 if taxonomy.canonicalize(kind, actual) == expected else 0.0


def _summarize_component_scores(
    case_components: list[dict[str, float]],
) -> dict[str, float]:
    if not case_components:
        return {}
    keys = sorted({key for item in case_components for key in item})
    return {
        key: _round(
            sum(item.get(key, 0.0) for item in case_components) / len(case_components)
        )
        for key in keys
    }


def score_jd_predictions(
    expected_records: Sequence[Mapping[str, Any]],
    predictions: Mapping[str, Mapping[str, Any]],
    taxonomy: FrozenTaxonomy,
) -> dict[str, Any]:
    case_scores: list[float] = []
    case_components: list[dict[str, float]] = []
    failures: list[dict[str, Any]] = []
    required_micro_expected: set[str] = set()
    required_micro_actual: set[str] = set()

    for record in expected_records:
        case_id = str(record["case_id"])
        expected = record.get("expected")
        if not isinstance(expected, Mapping):
            raise ValueError(f"{case_id} expected 必须是对象")
        prediction = predictions.get(case_id, {})
        title_value = prediction.get("normalized_title")
        field_value = prediction.get("field")
        level_value = prediction.get("level")
        responsibility_ids, responsibility_evidence = _supported_item_values(
            prediction.get("responsibilities"),
            taxonomy=taxonomy,
            kind="responsibility",
            text_keys=("text", "name", "label"),
        )
        scenario_ids, scenario_evidence = _supported_item_values(
            prediction.get("application_scenarios"),
            taxonomy=taxonomy,
            kind="scenario",
            text_keys=("text", "name", "label"),
        )
        required_ids, preferred_ids, skill_evidence = _prediction_skill_groups(
            prediction, taxonomy
        )

        responsibility_score = score_sets(
            expected.get("responsibility_ids", []), responsibility_ids
        )
        required_score = score_sets(
            expected.get("required_skill_ids", []), required_ids
        )
        preferred_score = score_sets(
            expected.get("preferred_skill_ids", []), preferred_ids
        )
        scenario_score = score_sets(
            expected.get("application_scenario_ids", []), scenario_ids
        )
        evidence_by_concept = {
            **responsibility_evidence,
            **scenario_evidence,
            **skill_evidence,
            "normalized_title": set(
                _as_list(prediction.get("normalized_title_evidence_segment_ids"))
            ),
            "field": set(_as_list(prediction.get("field_evidence_segment_ids"))),
            "level": set(_as_list(prediction.get("level_evidence_segment_ids"))),
        }
        components = {
            "normalized_title": _singleton_score(
                str(expected["normalized_title_id"]),
                title_value,
                taxonomy=taxonomy,
                kind="role",
            ),
            "field": _singleton_score(
                str(expected["field"]),
                field_value,
                taxonomy=taxonomy,
                kind="field",
            ),
            "level": _singleton_score(
                str(expected["level"]),
                level_value,
                taxonomy=taxonomy,
                kind="level",
            ),
            "responsibilities": responsibility_score.f1,
            "required_skills": required_score.f1,
            "preferred_skills": preferred_score.f1,
            "application_scenarios": scenario_score.f1,
            "evidence": _score_evidence(
                expected.get("evidence", {}), evidence_by_concept
            ),
        }
        score = sum(components[key] * weight for key, weight in JD_WEIGHTS.items())
        case_scores.append(score)
        case_components.append(components)
        for concept_id in expected.get("required_skill_ids", []):
            required_micro_expected.add(f"{case_id}:{concept_id}")
        for concept_id in required_ids:
            required_micro_actual.add(f"{case_id}:{concept_id}")
        if score < DEFAULT_THRESHOLDS["jd_semantic_accuracy"]:
            failures.append(
                {
                    "case_id": case_id,
                    "score": _round(score),
                    "components": {
                        key: _round(value) for key, value in components.items()
                    },
                    "missing_prediction": case_id not in predictions,
                }
            )

    required_micro = score_sets(required_micro_expected, required_micro_actual)
    return {
        "semantic_accuracy": _round(sum(case_scores) / len(case_scores))
        if case_scores
        else 0.0,
        "sample_count": len(expected_records),
        "component_scores": _summarize_component_scores(case_components),
        "required_skill_micro_precision": required_micro.precision,
        "required_skill_micro_recall": required_micro.recall,
        "required_skill_micro_f1": required_micro.f1,
        "failure_count": len(failures),
        "failures": failures,
    }


def _resume_profile(prediction: Mapping[str, Any]) -> Mapping[str, Any]:
    profile = prediction.get("candidate_profile")
    return profile if isinstance(profile, Mapping) else prediction


def _highest_education(
    education: Any,
    taxonomy: FrozenTaxonomy,
) -> str:
    concepts = {
        taxonomy.canonicalize(
            "education",
            item
            if isinstance(item, Mapping)
            and any(
                isinstance(item.get(key), str) and item.get(key)
                for key in ("concept_id", "canonical_id", "id")
            )
            else (
                _first_text(
                    item,
                    (
                        "degree",
                        "education_level",
                        "qualification",
                        "level",
                        "name",
                    ),
                )
                if isinstance(item, Mapping)
                else item
            ),
        )
        for item in _as_list(education)
    }
    return max(
        concepts,
        key=lambda item: _EDUCATION_RANK.get(item, -1),
        default="",
    )


def _interval_score(value: Any, interval: Any, *, falloff: float) -> float:
    number = _safe_float(value)
    values = _as_list(interval)
    if number is None or len(values) != 2:
        return 0.0
    lower = _safe_float(values[0])
    upper = _safe_float(values[1])
    if lower is None or upper is None or lower > upper:
        return 0.0
    if lower <= number <= upper:
        return 1.0
    distance = lower - number if number < lower else number - upper
    return max(0.0, 1.0 - distance / falloff)


def score_resume_predictions(
    expected_records: Sequence[Mapping[str, Any]],
    predictions: Mapping[str, Mapping[str, Any]],
    taxonomy: FrozenTaxonomy,
) -> dict[str, Any]:
    case_scores: list[float] = []
    case_components: list[dict[str, float]] = []
    failures: list[dict[str, Any]] = []
    skill_micro_expected: set[str] = set()
    skill_micro_actual: set[str] = set()

    for record in expected_records:
        case_id = str(record["case_id"])
        expected = record.get("expected")
        if not isinstance(expected, Mapping):
            raise ValueError(f"{case_id} expected 必须是对象")
        prediction = predictions.get(case_id, {})
        profile = _resume_profile(prediction)
        skill_ids, skill_evidence = _supported_item_values(
            profile.get("skills"),
            taxonomy=taxonomy,
            kind="skill",
            text_keys=("name", "skill_name", "label", "text"),
        )
        work_role_ids, _ = _supported_item_values(
            profile.get("work_experiences"),
            taxonomy=taxonomy,
            kind="role",
            text_keys=("role", "position", "title", "name"),
        )
        project_ids, _ = _supported_item_values(
            profile.get("project_experiences"),
            taxonomy=taxonomy,
            kind="project",
            text_keys=("project_name", "name", "title", "description"),
        )
        components = {
            "skills": score_sets(expected.get("skill_ids", []), skill_ids).f1,
            "education": (
                1.0
                if _highest_education(profile.get("education"), taxonomy)
                == expected.get("highest_education_id")
                else 0.0
            ),
            "work_experience_years": _interval_score(
                profile.get("work_experience_years"),
                expected.get("work_experience_years_range"),
                falloff=1.0,
            ),
            "work_roles": score_sets(
                expected.get("work_role_ids", []), work_role_ids
            ).f1,
            "projects": score_sets(expected.get("project_ids", []), project_ids).f1,
            "evidence": _score_evidence(expected.get("evidence", {}), skill_evidence),
        }
        score = sum(components[key] * weight for key, weight in RESUME_WEIGHTS.items())
        case_scores.append(score)
        case_components.append(components)
        for concept_id in expected.get("skill_ids", []):
            skill_micro_expected.add(f"{case_id}:{concept_id}")
        for concept_id in skill_ids:
            skill_micro_actual.add(f"{case_id}:{concept_id}")
        if score < DEFAULT_THRESHOLDS["resume_semantic_accuracy"]:
            failures.append(
                {
                    "case_id": case_id,
                    "score": _round(score),
                    "components": {
                        key: _round(value) for key, value in components.items()
                    },
                    "missing_prediction": case_id not in predictions,
                }
            )

    skill_micro = score_sets(skill_micro_expected, skill_micro_actual)
    return {
        "semantic_accuracy": _round(sum(case_scores) / len(case_scores))
        if case_scores
        else 0.0,
        "sample_count": len(expected_records),
        "component_scores": _summarize_component_scores(case_components),
        "skill_micro_precision": skill_micro.precision,
        "skill_micro_recall": skill_micro.recall,
        "skill_micro_f1": skill_micro.f1,
        "failure_count": len(failures),
        "failures": failures,
    }


def _match_level(
    prediction: Mapping[str, Any],
    taxonomy: FrozenTaxonomy,
) -> str:
    raw_level = prediction.get("match_level") or prediction.get("level")
    if raw_level is not None:
        return taxonomy.canonicalize("match_level", raw_level)
    score = _safe_float(prediction.get("overall_score"))
    if score is None:
        return "unmapped:<empty>"
    for lower_bound, level in _MATCH_LEVEL_BY_SCORE:
        if score >= lower_bound:
            return level
    return "poor"


def _macro_f1(expected: Sequence[str], actual: Sequence[str]) -> float:
    labels = sorted(set(expected) | set(actual))
    if not labels:
        return 0.0
    scores: list[float] = []
    for label in labels:
        expected_binary = {
            str(index) for index, value in enumerate(expected) if value == label
        }
        actual_binary = {
            str(index) for index, value in enumerate(actual) if value == label
        }
        scores.append(score_sets(expected_binary, actual_binary).f1)
    return sum(scores) / len(scores)


def score_matching_predictions(
    expected_records: Sequence[Mapping[str, Any]],
    predictions: Mapping[str, Mapping[str, Any]],
    taxonomy: FrozenTaxonomy,
) -> dict[str, Any]:
    expected_levels: list[str] = []
    actual_levels: list[str] = []
    case_scores: list[float] = []
    case_components: list[dict[str, float]] = []
    failures: list[dict[str, Any]] = []

    for record in expected_records:
        case_id = str(record["case_id"])
        expected = record.get("expected")
        if not isinstance(expected, Mapping):
            raise ValueError(f"{case_id} expected 必须是对象")
        prediction = predictions.get(case_id, {})
        expected_level = str(expected["match_level"])
        actual_level = _match_level(prediction, taxonomy)
        expected_levels.append(expected_level)
        actual_levels.append(actual_level)
        matched_ids, _ = _supported_item_values(
            prediction.get("matched_skills"),
            taxonomy=taxonomy,
            kind="skill",
            text_keys=("skill_name", "name", "label", "text"),
        )
        missing_ids, _ = _supported_item_values(
            prediction.get("missing_skills"),
            taxonomy=taxonomy,
            kind="skill",
            text_keys=("skill_name", "name", "label", "text"),
        )
        components = {
            "match_level": 1.0 if expected_level == actual_level else 0.0,
            "overall_score": _interval_score(
                prediction.get("overall_score"),
                expected.get("overall_score_range"),
                falloff=0.20,
            ),
            "matched_skills": score_sets(
                expected.get("matched_skill_ids", []), matched_ids
            ).f1,
            "missing_skills": score_sets(
                expected.get("missing_skill_ids", []), missing_ids
            ).f1,
        }
        score = sum(
            components[key] * weight for key, weight in MATCHING_WEIGHTS.items()
        )
        case_scores.append(score)
        case_components.append(components)
        if expected_level != actual_level:
            failures.append(
                {
                    "case_id": case_id,
                    "expected_level": expected_level,
                    "actual_level": actual_level,
                    "semantic_case_score": _round(score),
                    "missing_prediction": case_id not in predictions,
                }
            )

    correct = sum(
        expected == actual
        for expected, actual in zip(expected_levels, actual_levels, strict=True)
    )
    distribution = Counter(expected_levels)
    return {
        "accuracy": _round(correct / len(expected_levels)) if expected_levels else 0.0,
        "macro_f1": _round(_macro_f1(expected_levels, actual_levels)),
        "semantic_accuracy": _round(sum(case_scores) / len(case_scores))
        if case_scores
        else 0.0,
        "sample_count": len(expected_records),
        "expected_class_distribution": dict(sorted(distribution.items())),
        "component_scores": _summarize_component_scores(case_components),
        "failure_count": len(failures),
        "failures": failures,
    }


_ROLE_GRAPH_GATE_MODES = frozenset({"required", "report_only"})


def _default_graph_schema_path() -> Path:
    return Path(__file__).resolve().parents[4] / "contracts" / "data" / "graph.schema.json"


def verify_manifest_hashes(dataset_dir: Path, manifest: Mapping[str, Any]) -> None:
    """方案 §9.1 的「清单哈希全部一致」门禁：清单缺失或任一文件哈希不符都拒绝评分。"""

    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        raise ValueError("manifest.files 缺失：冻结清单没有文件哈希，禁止计算验收成绩")
    drifted: list[str] = []
    for entry in files:
        if not isinstance(entry, Mapping):
            raise ValueError("manifest.files 条目必须是对象")
        relative = str(entry.get("path") or "")
        declared = str(entry.get("sha256") or "")
        target = dataset_dir / relative
        if not relative or not declared:
            raise ValueError(f"manifest.files 条目缺少 path 或 sha256: {entry!r}")
        if not target.is_file():
            drifted.append(f"{relative} (缺失)")
            continue
        actual = sha256(target.read_bytes()).hexdigest()
        if actual != declared:
            drifted.append(f"{relative} (清单 {declared[:12]}…, 实际 {actual[:12]}…)")
    if drifted:
        raise ValueError("冻结清单哈希不一致，禁止计算验收成绩: " + "; ".join(drifted))


def effective_thresholds(manifest: Mapping[str, Any]) -> dict[str, float]:
    """三项 0.90 是方案冻结的代码常量；数据集清单只能抬高，不能下调。"""

    declared = manifest.get("thresholds") or {}
    if not isinstance(declared, Mapping):
        raise ValueError("manifest.thresholds 必须是对象")
    thresholds = dict(DEFAULT_THRESHOLDS)
    for name, floor in DEFAULT_THRESHOLDS.items():
        raw = declared.get(name)
        if raw is None:
            continue
        value = float(raw)
        if value < floor:
            raise ValueError(
                f"manifest.thresholds.{name}={value} 低于方案冻结的 {floor}，"
                "不允许通过数据集清单下调门槛"
            )
        thresholds[name] = value
    return thresholds


def _role_graph_known_sources(case: Mapping[str, Any]) -> set[str] | None:
    payload = case.get("input")
    if not isinstance(payload, Mapping):
        return None
    collected: set[str] = set()
    seen_any = False
    for key in ("sources", "baseline_sources", "current_sources"):
        sources = payload.get(key)
        if not isinstance(sources, list):
            continue
        seen_any = True
        for source in sources:
            if isinstance(source, Mapping) and source.get("source_id"):
                collected.add(str(source["source_id"]))
    return collected if seen_any else None


def _score_role_graph_case(
    case: Mapping[str, Any],
    validator: Draft202012Validator,
) -> dict[str, Any]:
    case_id = str(case.get("case_id") or "<unknown>")
    case_type = str(case.get("case_type") or "")
    expected_raw = case.get("expected_output")
    expected: Mapping[str, Any] = expected_raw if isinstance(expected_raw, Mapping) else {}
    graph_raw = expected.get("graph")
    graph: Mapping[str, Any] = graph_raw if isinstance(graph_raw, Mapping) else {}
    failures: list[str] = []

    schema_errors = sorted(validator.iter_errors(graph), key=lambda error: list(error.path))
    if schema_errors:
        failures.append(f"{case_id}: graph 不符合 graph.schema.json: {schema_errors[0].message}")

    nodes = [node for node in (graph.get("nodes") or []) if isinstance(node, Mapping)]
    edges = [edge for edge in (graph.get("edges") or []) if isinstance(edge, Mapping)]
    node_ids = {str(node.get("node_id")) for node in nodes}
    dangling = [
        str(edge.get("edge_id"))
        for edge in edges
        if str(edge.get("source")) not in node_ids or str(edge.get("target")) not in node_ids
    ]
    if dangling:
        failures.append(f"{case_id}: {len(dangling)} 条边的端点不存在: {', '.join(dangling[:5])}")

    known_sources = _role_graph_known_sources(case)
    without_sources: list[str] = []
    unknown_sources: set[str] = set()
    for edge in edges:
        properties = edge.get("properties")
        source_ids = properties.get("evidence_source_ids") if isinstance(properties, Mapping) else None
        if not isinstance(source_ids, list) or not source_ids:
            without_sources.append(str(edge.get("edge_id")))
            continue
        if known_sources is not None:
            unknown_sources.update(str(item) for item in source_ids if str(item) not in known_sources)
    if without_sources:
        failures.append(
            f"{case_id}: {len(without_sources)}/{len(edges)} 条边没有 evidence_source_ids"
        )
    if unknown_sources:
        failures.append(
            f"{case_id}: 图边引用了输入里不存在的来源编号: {', '.join(sorted(unknown_sources)[:5])}"
        )

    gate_status: str | None = None
    publication = expected.get("publication_decision")
    if case_type == "existing_role_update":
        changes_raw = expected.get("changes")
        changes: Mapping[str, Any] = changes_raw if isinstance(changes_raw, Mapping) else {}
        raw_gate = changes.get("automatic_gate_status")
        gate_status = str(raw_gate) if raw_gate else None
        if gate_status is None:
            failures.append(f"{case_id}: changes.automatic_gate_status 缺失")
        elif gate_status != "accepted" and publication != "no_publish":
            failures.append(
                f"{case_id}: 证据门禁为 {gate_status}，但 publication_decision 不是 no_publish"
            )
        elif gate_status == "accepted" and publication == "no_publish":
            failures.append(f"{case_id}: 证据门禁已通过却标记 no_publish")
        change_sources = changes.get("source_ids")
        if not isinstance(change_sources, list) or not change_sources:
            failures.append(f"{case_id}: changes.source_ids 为空，变化项没有来源编号")
    elif case_type != "new_role_discovery":
        failures.append(f"{case_id}: 未知的 case_type {case_type!r}")

    return {
        "case_id": case_id,
        "case_type": case_type,
        "schema_valid": not schema_errors,
        "node_count": len(nodes),
        "edge_count": len(edges),
        "dangling_edges": len(dangling),
        "edges_without_sources": len(without_sources),
        "gate_status": gate_status,
        "publication_decision": publication,
        "failures": failures,
        "passed": not failures,
    }


def score_role_graph_cases(
    dataset_dir: Path,
    *,
    schema_path: Path | None = None,
) -> dict[str, Any]:
    """方案 §9.1 的图谱门禁：两个场景结构有效、图边有来源、证据门禁失败必须 no_publish。"""

    path = dataset_dir / "role_graph_cases.json"
    if not path.is_file():
        return {
            "case_count": 0,
            "cases": [],
            "failures": ["role_graph_cases.json 缺失"],
            "passed": False,
        }
    payload = json.loads(path.read_text(encoding="utf-8"))
    cases = payload.get("cases") if isinstance(payload, Mapping) else None
    if not isinstance(cases, list) or not cases:
        return {
            "case_count": 0,
            "cases": [],
            "failures": ["role_graph_cases.json 没有可评的案例"],
            "passed": False,
        }
    schema_file = schema_path or _default_graph_schema_path()
    validator = Draft202012Validator(json.loads(schema_file.read_text(encoding="utf-8")))
    results = [
        _score_role_graph_case(case, validator)
        for case in cases
        if isinstance(case, Mapping)
    ]
    return {
        "case_count": len(results),
        "cases": results,
        "failures": [failure for result in results for failure in result["failures"]],
        "passed": bool(results) and all(result["passed"] for result in results),
    }


def load_frozen_manifest(dataset_dir: Path) -> tuple[dict[str, Any], dict[str, float]]:
    """Load ``manifest.json`` and refuse to score unless the package is frozen.

    Returns the manifest together with the effective thresholds.  Every gate
    that :func:`evaluate_acceptance_package` applies before scoring lives here so
    single-phase scoring (the evaluation page) cannot skip any of them.
    """

    manifest = json.loads((dataset_dir / "manifest.json").read_text(encoding="utf-8"))
    readiness = manifest.get("metric_readiness")
    if readiness is None:
        # 此前缺失即静默跳过冻结门禁；未声明就当作未冻结
        raise ValueError(
            "manifest.metric_readiness 缺失：自动评测参考未声明冻结状态，禁止计算验收成绩"
        )
    if not isinstance(readiness, Mapping):
        raise ValueError("manifest.metric_readiness 必须是对象")
    not_ready = [
        str(metric)
        for metric, status in readiness.items()
        if not isinstance(status, Mapping) or status.get("ready") is not True
    ]
    if not_ready:
        raise ValueError(
            "自动评测参考尚未完整冻结，禁止计算验收成绩: "
            + ", ".join(sorted(not_ready))
        )
    verify_manifest_hashes(dataset_dir, manifest)
    return manifest, effective_thresholds(manifest)


def load_expected_records(path: Path) -> list[dict[str, Any]]:
    """Frozen expectation records of one phase (``expected/{phase}_expected.jsonl``)."""

    return _load_jsonl(path)


def load_prediction_map(path: Path) -> dict[str, dict[str, Any]]:
    """Predictions of one phase keyed by ``case_id``."""

    return _prediction_map(path)


def evaluate_acceptance_package(
    dataset_dir: Path,
    predictions_dir: Path,
) -> dict[str, Any]:
    manifest, thresholds = load_frozen_manifest(dataset_dir)
    role_graph_gate = str(manifest.get("role_graph_gate", "required"))
    if role_graph_gate not in _ROLE_GRAPH_GATE_MODES:
        raise ValueError(
            f"manifest.role_graph_gate={role_graph_gate!r} 无效，只接受 required / report_only"
        )
    taxonomy = FrozenTaxonomy.from_path(dataset_dir / "taxonomy.json")
    jd_expected = _load_jsonl(dataset_dir / "expected" / "jd_expected.jsonl")
    resume_expected = _load_jsonl(dataset_dir / "expected" / "resume_expected.jsonl")
    matching_expected = _load_jsonl(
        dataset_dir / "expected" / "matching_expected.jsonl"
    )
    jd_predictions = _prediction_map(predictions_dir / "jd_predictions.jsonl")
    resume_predictions = _prediction_map(predictions_dir / "resume_predictions.jsonl")
    matching_predictions = _prediction_map(
        predictions_dir / "matching_predictions.jsonl"
    )

    jd_report = score_jd_predictions(jd_expected, jd_predictions, taxonomy)
    resume_report = score_resume_predictions(
        resume_expected, resume_predictions, taxonomy
    )
    matching_report = score_matching_predictions(
        matching_expected, matching_predictions, taxonomy
    )
    unmapped_diagnostics = collect_unmapped_diagnostics(
        jd_predictions,
        resume_predictions,
        matching_predictions,
        taxonomy,
    )
    role_graph = score_role_graph_cases(dataset_dir)
    primary_metrics = {
        "jd_semantic_accuracy": jd_report["semantic_accuracy"],
        "resume_semantic_accuracy": resume_report["semantic_accuracy"],
        "matching_accuracy": matching_report["accuracy"],
    }
    gates = {
        name: {
            "value": value,
            "threshold": float(thresholds[name]),
            "passed": value >= float(thresholds[name]),
        }
        for name, value in primary_metrics.items()
    }
    if role_graph_gate == "required":
        gates["role_graph_cases"] = {
            "value": (
                sum(1 for case in role_graph["cases"] if case["passed"])
                / role_graph["case_count"]
                if role_graph["case_count"]
                else 0.0
            ),
            "threshold": 1.0,
            "passed": role_graph["passed"],
        }
    return {
        "policy_version": POLICY_VERSION,
        "dataset_id": manifest.get("dataset_id"),
        "dataset_version": manifest.get("dataset_version"),
        "evaluation_mode": manifest.get("evaluation_mode", "deterministic_regression"),
        "human_review_used": False,
        "unmapped_count": len(unmapped_diagnostics),
        "unmapped_diagnostics": unmapped_diagnostics,
        "primary_metrics": primary_metrics,
        "thresholds": thresholds,
        "gates": gates,
        "passed": all(gate["passed"] for gate in gates.values()),
        "role_graph": {**role_graph, "gate": role_graph_gate},
        "jd": jd_report,
        "resume": resume_report,
        "matching": matching_report,
    }


__all__ = [
    "effective_thresholds",
    "score_role_graph_cases",
    "verify_manifest_hashes",
    "DEFAULT_THRESHOLDS",
    "FrozenTaxonomy",
    "JD_WEIGHTS",
    "MATCHING_WEIGHTS",
    "POLICY_VERSION",
    "RESUME_WEIGHTS",
    "SetScore",
    "collect_unmapped_diagnostics",
    "evaluate_acceptance_package",
    "load_expected_records",
    "load_frozen_manifest",
    "load_prediction_map",
    "normalize_text",
    "score_jd_predictions",
    "score_matching_predictions",
    "score_resume_predictions",
    "score_sets",
]
