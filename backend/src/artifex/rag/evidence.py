from __future__ import annotations
import hashlib
import re
from dataclasses import dataclass
from urllib.parse import urlsplit
from uuid import uuid4

from artifex.rag.contracts import (
    EvidenceSpan,
    FetchedDocument,
    SourceType,
)
from artifex.rag.errors import EvidenceValidationError


def content_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def shingles(text: str, size: int = 5) -> set[str]:
    words = re.findall(r"\w+", text.casefold())
    return {" ".join(words[i : i + size]) for i in range(max(0, len(words) - size + 1))}


def jaccard_similarity(left: str, right: str) -> float:
    a, b = shingles(left), shingles(right)
    return len(a & b) / len(a | b) if a or b else 1.0


@dataclass(frozen=True, slots=True)
class DuplicateInfo:
    duplicate_cluster_id: str
    similarity_score: float
    is_near_duplicate: bool
    canonical_document_id: str


def cluster_documents(
    documents: list[FetchedDocument], threshold: float = 0.82
) -> dict[str, DuplicateInfo]:
    result: dict[str, DuplicateInfo] = {}
    clusters: list[tuple[str, str, str]] = []
    for doc in documents:
        best: tuple[str, float, str] | None = None
        for cluster_id, canonical_id, text in clusters:
            score = jaccard_similarity(doc.clean_content, text)
            if best is None or score > best[1]:
                best = (cluster_id, score, canonical_id)
        if best and best[1] >= threshold:
            result[doc.document_id] = DuplicateInfo(best[0], best[1], True, best[2])
        else:
            cluster_id = f"dup_{uuid4().hex}"
            clusters.append((cluster_id, doc.document_id, doc.clean_content))
            result[doc.document_id] = DuplicateInfo(
                cluster_id, 1.0, False, doc.document_id
            )
    return result


def source_type_for(
    url: str, metadata: dict | None = None
) -> tuple[SourceType, float, str]:
    metadata = metadata or {}
    declared = metadata.get("source_type")
    if declared and str(declared).lower() not in {"unknown", ""}:
        try:
            typ = SourceType(str(declared).lower())
        except ValueError:
            typ = SourceType.UNKNOWN
    else:
        host = (urlsplit(url).hostname or "").lower()
        recruitment_domains = ("ncss.cn", "nowcoder.com", "maimai.cn", "liepin.com", "zhipin.com", "lagou.com")
        typ = (
            SourceType.OFFICIAL
            if host.endswith(".gov") or host.endswith(".org") and "docs" in host
            else SourceType.RECRUITMENT
            if any(host == domain or host.endswith("." + domain) for domain in recruitment_domains)
            or any(x in host for x in ("job", "career", "recruit"))
            else SourceType.UNKNOWN
        )
    scores = {
        SourceType.OFFICIAL: 0.95,
        SourceType.STANDARD: 0.95,
        SourceType.ACADEMIC: 0.9,
        SourceType.COMPANY: 0.8,
        SourceType.RECRUITMENT: 0.65,
        SourceType.MEDIA: 0.55,
        SourceType.COMMUNITY: 0.35,
        SourceType.UNKNOWN: 0.3,
    }
    return typ, scores[typ], "metadata/domain heuristic; corroboration required"


def evidence_span(
    document: FetchedDocument,
    text: str,
    *,
    section: str | None = None,
    metadata: dict | None = None,
) -> EvidenceSpan:
    start = document.clean_content.find(text)
    if start < 0:
        raise EvidenceValidationError("Evidence text 不在 clean_content 中")
    typ, trust, reason = source_type_for(document.url, metadata or document.metadata)
    return EvidenceSpan(
        f"ev_{uuid4().hex}",
        document.document_id,
        document.url,
        text,
        start,
        start + len(text),
        section,
        document.published_at,
        document.retrieved_at,
        typ,
        trust,
        document.content_hash,
        {**(metadata or {}), "trust_reason": reason},
    )


def independent_source_clusters(
    documents: list[FetchedDocument], duplicate_info: dict[str, DuplicateInfo]
) -> dict[str, str]:
    result: dict[str, str] = {}
    by_key: dict[tuple[str, str], str] = {}
    for doc in documents:
        typ, _, _ = source_type_for(doc.url, doc.metadata)
        key = (duplicate_info[doc.document_id].duplicate_cluster_id, typ.value)
        result[doc.document_id] = by_key.setdefault(key, f"src_{uuid4().hex}")
    return result


__all__ = [name for name in globals() if not name.startswith("_")]
