from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
import re
import unicodedata

from artifex.cleaning.resume import ResumeCleaningResult, ResumeSection


_WHITESPACE = re.compile(r"\s+")
_FUZZY_TOKEN = re.compile(r"[A-Za-z0-9+#.]+|[\u4e00-\u9fff]{2,}")
_MATCH_PRIORITY = {"fuzzy": 1, "alias": 2, "normalized_name": 3, "exact_name": 4}
_SECTION_SCORE: dict[ResumeSection, float] = {
    "skills": 1.0,
    "work_experience": 0.92,
    "project_experience": 0.92,
    "certificate": 0.82,
    "summary": 0.78,
    "education": 0.65,
    "other": 0.60,
}


@dataclass(frozen=True, slots=True)
class ResumeSkillCatalogEntry:
    resume_skill_id: str
    name: str
    normalized_name: str
    category: str
    aliases: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class ResumeSkillRelationEntry:
    source_skill_id: str
    target_skill_id: str
    relation_type: str


@dataclass(frozen=True, slots=True)
class ResumeSkillCandidate:
    candidate_skill_id: str
    skill_name: str
    category: str
    match_method: str
    match_score: float
    evidence_segment_ids: tuple[str, ...]
    evidence_sections: tuple[ResumeSection, ...]


@dataclass(slots=True)
class _RecalledCandidate:
    entry: ResumeSkillCatalogEntry
    method: str
    score: float
    evidence: list[str]
    sections: list[ResumeSection]


def normalize_resume_skill_name(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value)
    return _WHITESPACE.sub("", normalized).strip().casefold()


def recall_resume_skill_candidates(
    cleaning_result: ResumeCleaningResult,
    catalog: list[ResumeSkillCatalogEntry],
    relations: list[ResumeSkillRelationEntry] | None = None,
    *,
    fuzzy_threshold: float = 0.82,
) -> list[ResumeSkillCandidate]:
    """Recall dictionary-owned skills; fuzzy matches remain candidates only."""
    forbidden = {
        (relation.source_skill_id, relation.target_skill_id)
        for relation in relations or []
        if relation.relation_type == "forbidden_equivalence"
    }
    exact_by_segment: dict[str, set[str]] = {}
    recalled: dict[str, _RecalledCandidate] = {}

    for segment in cleaning_result.segments:
        for entry in catalog:
            match = _match_entry(segment.text, entry, fuzzy_threshold)
            if match is None:
                continue
            method, score = match
            if method != "fuzzy":
                exact_by_segment.setdefault(segment.segment_id, set()).add(
                    entry.resume_skill_id
                )
            current = recalled.get(entry.resume_skill_id)
            if current is None:
                recalled[entry.resume_skill_id] = _RecalledCandidate(
                    entry=entry,
                    method=method,
                    score=score,
                    evidence=[segment.segment_id],
                    sections=[segment.section],
                )
            else:
                current.evidence.append(segment.segment_id)
                current.sections.append(segment.section)
                old_method = current.method
                if (_MATCH_PRIORITY[method], score) > (
                    _MATCH_PRIORITY[old_method],
                    current.score,
                ):
                    current.method = method
                    current.score = score

    candidates: list[ResumeSkillCandidate] = []
    for skill_id, item in recalled.items():
        evidence_by_segment: dict[str, ResumeSection] = {}
        for segment_id, section in zip(item.evidence, item.sections, strict=True):
            evidence_by_segment.setdefault(segment_id, section)
        evidence_ids = tuple(evidence_by_segment)
        if item.method == "fuzzy" and any(
            (exact_id, skill_id) in forbidden or (skill_id, exact_id) in forbidden
            for segment_id in evidence_ids
            for exact_id in exact_by_segment.get(segment_id, set())
        ):
            continue
        entry = item.entry
        candidates.append(
            ResumeSkillCandidate(
                candidate_skill_id=skill_id,
                skill_name=entry.name,
                category=entry.category,
                match_method=item.method,
                match_score=item.score,
                evidence_segment_ids=evidence_ids,
                evidence_sections=tuple(evidence_by_segment.values()),
            )
        )
    return sorted(candidates, key=lambda value: value.candidate_skill_id)


def calculate_resume_skill_confidence(
    candidate: ResumeSkillCandidate,
    *,
    mention_status: str,
    evidence_segment_ids: list[str],
    level: str | None,
) -> float:
    context_score = {
        "mastered": 1.0,
        "used": 0.98,
        "familiar": 0.82,
        "ambiguous": 0.45,
        "planned": 0.0,
        "negated": 0.0,
    }.get(mention_status, 0.0)
    referenced = set(evidence_segment_ids)
    section_score = max(
        (
            _SECTION_SCORE[section]
            for segment_id, section in zip(
                candidate.evidence_segment_ids,
                candidate.evidence_sections,
                strict=True,
            )
            if segment_id in referenced
        ),
        default=0.0,
    )
    completeness = (
        len(referenced.intersection(candidate.evidence_segment_ids)) / len(referenced)
        if referenced
        else 0.0
    )
    level_score = 1.0 if level else 0.70
    confidence = (
        0.30 * candidate.match_score
        + 0.20 * section_score
        + 0.30 * context_score
        + 0.15 * completeness
        + 0.05 * level_score
    )
    return round(min(max(confidence, 0.0), 1.0), 4)


def calculate_discovered_skill_confidence(
    *,
    mention_status: str,
    evidence_segment_ids: list[str],
    section_by_segment_id: dict[str, ResumeSection],
    level: str | None,
) -> float:
    """Score an open-world mention without treating it as a catalog match."""
    context_score = {
        "mastered": 1.0,
        "used": 0.95,
        "familiar": 0.78,
    }.get(mention_status, 0.0)
    section_score = max(
        (
            _SECTION_SCORE[section_by_segment_id[segment_id]]
            for segment_id in evidence_segment_ids
            if segment_id in section_by_segment_id
        ),
        default=0.0,
    )
    evidence_score = min(len(set(evidence_segment_ids)) / 2, 1.0)
    level_score = 1.0 if level else 0.70
    confidence = (
        0.50 * context_score
        + 0.30 * section_score
        + 0.15 * evidence_score
        + 0.05 * level_score
    )
    return round(min(max(confidence, 0.0), 1.0), 4)


def resolution_status_for_confidence(confidence: float, *, mention_status: str) -> str:
    if mention_status in {"negated", "planned"} or confidence < 0.70:
        return "unresolved"
    if mention_status == "ambiguous":
        return "ambiguous"
    if confidence >= 0.90:
        return "resolved"
    return "needs_review"


def _match_entry(
    text: str, entry: ResumeSkillCatalogEntry, fuzzy_threshold: float
) -> tuple[str, float] | None:
    if _contains_term(text, entry.name):
        raw_compact = _WHITESPACE.sub("", text).casefold()
        method = (
            "exact_name" if entry.name.casefold() in raw_compact else "normalized_name"
        )
        return method, 1.0 if method == "exact_name" else 0.98
    for alias, _normalized_alias in entry.aliases:
        if _contains_term(text, alias):
            return "alias", 0.96

    terms = [entry.normalized_name, *(value[1] for value in entry.aliases)]
    chunks = _fuzzy_chunks(text)
    best = max(
        (
            SequenceMatcher(None, chunk, term).ratio()
            for chunk in chunks
            for term in terms
            if min(len(chunk), len(term)) >= 4
        ),
        default=0.0,
    )
    if best >= fuzzy_threshold:
        return "fuzzy", round(best * 0.88, 4)
    return None


def _contains_term(text: str, term: str) -> bool:
    normalized_text = unicodedata.normalize("NFKC", text).casefold()
    normalized_term = unicodedata.normalize("NFKC", term).strip().casefold()
    parts = [re.escape(part) for part in _WHITESPACE.split(normalized_term) if part]
    if not parts:
        return False
    # Chinese resumes glue acronyms and Chinese aliases directly to CJK text
    # ("熟悉RAG的检索", "精通检索增强生成技术").  CJK characters are ``\w`` in
    # Python ``re``, so a ``\w`` boundary would reject those mentions.  Only
    # ASCII alphanumerics indicate a longer technical token (GitLab vs Git).
    pattern = r"(?<![A-Za-z0-9_])" + r"\s*".join(parts) + r"(?![A-Za-z0-9_])"
    return re.search(pattern, normalized_text) is not None


def _fuzzy_chunks(text: str) -> set[str]:
    tokens = _FUZZY_TOKEN.findall(unicodedata.normalize("NFKC", text).casefold())
    chunks: set[str] = set()
    for size in (1, 2, 3):
        for index in range(len(tokens) - size + 1):
            chunks.add(
                normalize_resume_skill_name("".join(tokens[index : index + size]))
            )
    return chunks


__all__ = [
    "ResumeSkillCandidate",
    "ResumeSkillCatalogEntry",
    "ResumeSkillRelationEntry",
    "calculate_discovered_skill_confidence",
    "calculate_resume_skill_confidence",
    "normalize_resume_skill_name",
    "recall_resume_skill_candidates",
    "resolution_status_for_confidence",
]
