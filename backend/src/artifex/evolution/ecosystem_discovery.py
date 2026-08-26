"""Evidence-first, open-world discovery for developer ecosystem trends.

The seed taxonomy is a useful prior, never an admission gate.  Every source
item receives a semantic record and is assigned to existing topics, retained in
the novelty pool, or explicitly classified as noise.  New topic identities are
derived from evidence clusters and high-quality singleton announcements.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import datetime
from hashlib import sha256
from math import log1p, sqrt
import re
from typing import Iterable, Mapping, Sequence
import unicodedata

from artifex.evolution.ecosystem_schema import (
    EvidenceEntity,
    EvidenceResolutionState,
    EvidenceSemanticAnalysis,
    EcosystemEvidence,
    NoveltyCandidate,
    TopicDiscoveryMethod,
    TrendTopicSignal,
)
from artifex.evolution.ecosystem_topics import (
    TOPIC_DEFINITIONS,
    TopicDefinition,
    match_topic_definitions,
    matched_topic_aliases,
)


SEMANTIC_SCHEMA_VERSION = "ecosystem-evidence-semantics/1.0"
LOCAL_EMBEDDING_MODEL = "artifex-semantic-hash/1.0"
LOCAL_EMBEDDING_DIMENSION = 96
_AUTOMATIC_MATCH_THRESHOLD = 0.82
_AMBIGUOUS_MATCH_THRESHOLD = 0.54
_CLUSTER_SIMILARITY_THRESHOLD = 0.46
_MAX_NEIGHBORS = 8
_EXACT_CLUSTER_PAIR_LIMIT = 512
_MAX_CLUSTER_PAIR_CANDIDATES = 128
_CLUSTER_PAIR_POOL_MULTIPLIER = 4

_SOURCE_QUALITY: dict[str, float] = {
    "github": 0.91,
    "gitlab": 0.85,
    "gitee": 0.78,
    "huggingface": 0.83,
    "crates": 0.84,
    "npm": 0.80,
    "pypi": 0.79,
    "homebrew": 0.80,
    "hackernews": 0.73,
    "lobsters": 0.71,
    "stackoverflow": 0.77,
    "devto": 0.63,
    "reddit": 0.58,
    "juejin": 0.67,
    "csdn": 0.56,
    "cnblogs": 0.62,
    "v2ex": 0.65,
    "producthunt": 0.64,
}

_GENERIC_ENTITY_NAMES = frozenset(
    {
        "app",
        "application",
        "article",
        "awesome",
        "blog",
        "cc",
        "demo",
        "dev",
        "discussion",
        "example",
        "guide",
        "hello",
        "news",
        "project",
        "release",
        "test",
        "tutorial",
    }
)

_STOPWORDS = frozenset(
    {
        "about",
        "adoption",
        "agent",
        "and",
        "are",
        "based",
        "build",
        "building",
        "built",
        "developer",
        "development",
        "discussion",
        "engineering",
        "for",
        "from",
        "how",
        "implementation",
        "introducing",
        "library",
        "new",
        "open",
        "package",
        "platform",
        "production",
        "project",
        "release",
        "released",
        "server",
        "software",
        "source",
        "support",
        "system",
        "technology",
        "that",
        "the",
        "this",
        "tool",
        "using",
        "with",
    }
)

_ECOSYSTEM_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Rust", re.compile(r"\brust\b|\bcargo\b|\bcrate(?:s)?\b|\btokio\b", re.I)),
    ("Python", re.compile(r"\bpython\b|\bpypi\b|\bpytest\b|\buv\b", re.I)),
    (
        "JavaScript",
        re.compile(r"\bjavascript\b|\btypescript\b|\bnpm\b|\bnode(?:\.js)?\b", re.I),
    ),
    ("Java", re.compile(r"\bjava\b|\bjvm\b|\bspring\b", re.I)),
    ("Go", re.compile(r"\bgolang\b|\bgo\s+(?:module|runtime|service)\b", re.I)),
    (
        "C / C++",
        re.compile(r"(?<![a-z0-9_])c\+\+(?:\d{2})?|\bcpp\b|C语言", re.I),
    ),
    (
        "Shell / Unix",
        re.compile(r"\b(?:shell|bash|zsh|powershell|mapfile)\b", re.I),
    ),
    (
        "AI / Machine Learning",
        re.compile(
            r"\b(?:llm|generative ai|local ai|ai inference|ai development"
            r"|machine learning|model inference|agentic)\b"
            r"|大模型|智能体|模型推理|机器学习",
            re.I,
        ),
    ),
    (
        "Hardware",
        re.compile(
            r"\b(?:desktop computer|mac studio|(?:gpu|cpu|npu) hardware"
            r"|m\d+\s+(?:max|ultra))\b",
            re.I,
        ),
    ),
    (
        "Cloud Native",
        re.compile(
            r"\b(?:kubernetes|k8s|container|docker|gitops|cloud native"
            r"|serverless|cloudformation|terraform)\b|云原生",
            re.I,
        ),
    ),
    (
        "Data Engineering",
        re.compile(
            r"\b(?:database|olap|lakehouse|data pipeline|dataframe"
            r"|postgres(?:ql)?|mysql|rdbms)\b|数据库|数仓",
            re.I,
        ),
    ),
    (
        "Networking",
        re.compile(
            r"\b(?:networking|network protocol|spanning tree|cidr|ipv[46])\b|网络协议",
            re.I,
        ),
    ),
    (
        "Cybersecurity",
        re.compile(
            r"\b(?:security|oauth2?|authentication|authorization|openssl"
            r"|certificates?|cryptography|rate.limit(?:ing)?)\b|密码库|供应链安全",
            re.I,
        ),
    ),
    (
        "Developer Tooling",
        re.compile(
            r"\b(?:devtools|developer tools?|command.line tools?|cli|plugins?)\b|插件",
            re.I,
        ),
    ),
)

_SOURCE_ECOSYSTEM: dict[str, str] = {
    "crates": "Rust",
    "npm": "JavaScript",
    "pypi": "Python",
}

_TECHNICAL_TAG_ECOSYSTEM: dict[str, str] = {
    "ai": "AI / Machine Learning",
    "c++": "C / C++",
    "cloud-native": "Cloud Native",
    "database": "Data Engineering",
    "devtools": "Developer Tooling",
    "hardware": "Hardware",
    "linux": "Linux",
    "networking": "Networking",
    "postgres": "Data Engineering",
    "postgresql": "Data Engineering",
    "rust": "Rust",
    "security": "Cybersecurity",
    "typescript": "JavaScript",
}

_AUTHORITATIVE_PACKAGE_SOURCES = frozenset({"crates", "homebrew", "npm", "pypi"})

_CONCEPT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "hash tables",
        re.compile(r"\bhash(?:\s|-)?(?:table|map|set|brown)\b|哈希(?:表|映射)", re.I),
    ),
    (
        "high-performance data structures",
        re.compile(r"\b(?:data structure|collection|hashmap|hashset)\b|数据结构", re.I),
    ),
    (
        "procedural macros",
        re.compile(r"\b(?:proc(?:edural)?[- ]?macro|derive macro)\b|过程宏", re.I),
    ),
    (
        "syntax parsing",
        re.compile(
            r"\b(?:syntax|parser|parsing|abstract syntax tree|\bast\b)\b|语法解析", re.I
        ),
    ),
    (
        "Model Context Protocol",
        re.compile(
            r"\b(?:model context protocol|mcp(?:[- ](?:server|tool|registry))?)\b", re.I
        ),
    ),
    (
        "agent interoperability",
        re.compile(
            r"\b(?:agent(?:ic)?|tool calling|a2a|orchestration)\b|智能体|工具调用", re.I
        ),
    ),
    (
        "large language models",
        re.compile(
            r"\b(?:llm|large language model|qwen\d?|deepseek|llama|kimi)\b|大语言模型|大模型",
            re.I,
        ),
    ),
    (
        "model inference",
        re.compile(
            r"\b(?:inference|serving|quantization|inference server)\b|推理|量化", re.I
        ),
    ),
    (
        "browser inference",
        re.compile(
            r"\b(?:webgpu|webnn|browser (?:llm|inference)|transformers\.js)\b|浏览器推理",
            re.I,
        ),
    ),
    (
        "GPU acceleration",
        re.compile(r"\b(?:gpu|cuda|rocm|accelerat(?:or|ion|ed))\b|显卡|加速", re.I),
    ),
    (
        "distributed OLAP databases",
        re.compile(
            r"\b(?:olap|analytical database|distributed database|columnar)\b|分布式数据库|分析型数据库",
            re.I,
        ),
    ),
    (
        "dataframe processing",
        re.compile(r"\b(?:dataframe|polars|pandas|arrow|duckdb)\b|数据处理", re.I),
    ),
    (
        "platform engineering",
        re.compile(
            r"\b(?:kubernetes|k8s|gitops|platform engineering|gpu scheduling)\b|平台工程|资源调度",
            re.I,
        ),
    ),
    (
        "observability",
        re.compile(
            r"\b(?:observability|opentelemetry|metrics|distributed tracing)\b|可观测",
            re.I,
        ),
    ),
    (
        "frontend architecture",
        re.compile(r"\b(?:webgpu|react|vue|vite|frontend|webassembly)\b|前端", re.I),
    ),
    (
        "software supply-chain security",
        re.compile(
            r"\b(?:sbom|slsa|supply.chain|vulnerability|sigstore)\b|供应链安全", re.I
        ),
    ),
    (
        "C++ systems programming",
        re.compile(r"(?<![a-z0-9_])c\+\+(?:\d{2})?|\bcpp\b", re.I),
    ),
    (
        "shell automation",
        re.compile(r"\b(?:shell|bash|zsh|powershell|mapfile)\b|Shell编程", re.I),
    ),
    (
        "container deployment",
        re.compile(
            r"\b(?:docker|container(?:s|ization)?|kubernetes|k8s)\b|容器部署", re.I
        ),
    ),
    (
        "cloud infrastructure",
        re.compile(
            r"\b(?:aws|azure|gcp|serverless|cloudformation|terraform"
            r"|infrastructure.as.code|cloud computing)\b|云计算",
            re.I,
        ),
    ),
    (
        "relational databases",
        re.compile(
            r"\b(?:postgres(?:ql)?|mysql|rdbms|pg(?:-pool)?"
            r"|database backup|database restore)\b|数据库|备份|还原到临时库",
            re.I,
        ),
    ),
    (
        "developer tooling",
        re.compile(
            r"\b(?:devtools|developer tools?|command.line tools?|cli|plugins?)\b|插件",
            re.I,
        ),
    ),
    (
        "network engineering",
        re.compile(
            r"\b(?:networking|network protocols?|spanning tree|cidr|ipv[46])\b|网络协议",
            re.I,
        ),
    ),
    (
        "application security",
        re.compile(
            r"\b(?:security|oauth2?|authentication|authorization|openssl"
            r"|certificates?|cryptography|rate.limit(?:ing)?)\b|密码库",
            re.I,
        ),
    ),
    (
        "distributed coordination",
        re.compile(r"\b(?:zookeeper|etcd|distributed consensus)\b|分布式协调", re.I),
    ),
)

_CATEGORY_BY_CONCEPT: dict[str, str] = {
    "hash tables": "systems programming",
    "high-performance data structures": "systems programming",
    "procedural macros": "systems programming",
    "syntax parsing": "developer tooling",
    "Model Context Protocol": "AI agents",
    "agent interoperability": "AI agents",
    "large language models": "artificial intelligence",
    "model inference": "AI infrastructure",
    "browser inference": "AI infrastructure",
    "GPU acceleration": "AI infrastructure",
    "distributed OLAP databases": "databases",
    "dataframe processing": "data engineering",
    "platform engineering": "cloud infrastructure",
    "observability": "cloud infrastructure",
    "frontend architecture": "frontend development",
    "software supply-chain security": "cybersecurity",
    "C++ systems programming": "systems programming",
    "shell automation": "developer tooling",
    "container deployment": "cloud infrastructure",
    "cloud infrastructure": "cloud infrastructure",
    "relational databases": "databases",
    "developer tooling": "developer tooling",
    "network engineering": "cloud infrastructure",
    "application security": "cybersecurity",
    "distributed coordination": "cloud infrastructure",
}

_DOMAIN_LABELS: dict[str, tuple[str, str]] = {
    "ai": ("Artificial Intelligence", "Artificial intelligence, models, and agents"),
    "systems": ("Systems Programming", "Languages, runtimes, and systems engineering"),
    "data": ("Data Engineering", "Databases, analytical systems, and data pipelines"),
    "cloud": (
        "Cloud Infrastructure",
        "Cloud-native platforms, operations, and observability",
    ),
    "frontend": (
        "Frontend Engineering",
        "Web applications, runtimes, and browser technologies",
    ),
    "security": ("Cybersecurity", "Software security and trustworthy delivery"),
    "developer": (
        "Developer Tooling",
        "Developer productivity and software engineering tools",
    ),
}

_SEED_DOMAIN: dict[str, str] = {
    "llm_inference_infrastructure": "ai",
    "agent_interoperability": "ai",
    "retrieval_augmented_systems": "ai",
    "ai_coding_workflows": "developer",
    "edge_ai": "ai",
    "rust_systems_engineering": "systems",
    "modern_data_processing": "data",
    "platform_engineering": "cloud",
    "modern_observability": "cloud",
    "frontend_application_architecture": "frontend",
    "software_supply_chain_security": "security",
}


@dataclass(frozen=True, slots=True)
class TopicDiscoveryReport:
    """All evidence outcomes and dynamically maintained topic definitions."""

    definitions: tuple[TopicDefinition, ...]
    registry_definitions: tuple[TopicDefinition, ...]
    analyses: tuple[EvidenceSemanticAnalysis, ...]
    novelty_candidates: tuple[NoveltyCandidate, ...]
    assignments: dict[str, tuple[str, ...]]


def discover_topics(
    evidence: Iterable[EcosystemEvidence],
    *,
    now: datetime,
    definitions: tuple[TopicDefinition, ...] = TOPIC_DEFINITIONS,
    previous_signals: Iterable[TrendTopicSignal] = (),
    semantic_vectors: Mapping[str, Sequence[float]] | None = None,
    embedding_model: str = LOCAL_EMBEDDING_MODEL,
) -> TopicDiscoveryReport:
    """Resolve every evidence item without rejecting unfamiliar technology."""

    if now.tzinfo is None:
        raise ValueError("topic discovery time must be timezone-aware")
    rows = tuple(sorted(evidence, key=lambda item: item.evidence_id))
    active = _merge_known_definitions(definitions, previous_signals)
    domains = _domain_definitions(active)
    by_topic = {item.topic_id: item for item in (*domains, *active)}
    assignments: dict[str, tuple[str, ...]] = {}
    analyses: list[EvidenceSemanticAnalysis] = []
    unresolved: list[tuple[EcosystemEvidence, EvidenceSemanticAnalysis]] = []

    for item in rows:
        analysis = understand_evidence(
            item,
            embedding=(semantic_vectors or {}).get(item.evidence_id),
            embedding_model=embedding_model,
        )
        direct = match_topic_definitions(item, definitions=active)
        if direct:
            selected = tuple(definition.topic_id for definition in direct)
            preserve_entity_novelty = _unfamiliar_entity_under_known_topic(
                item,
                analysis,
                direct,
            )
            updated = replace(
                analysis,
                resolution_state=(
                    "ambiguous" if preserve_entity_novelty else "existing_topic"
                ),
                matched_topic_ids=selected,
                novelty_hint=(
                    max(analysis.novelty_hint, 0.55)
                    if preserve_entity_novelty
                    else min(analysis.novelty_hint, 0.20)
                ),
                reason_codes=(
                    (
                        "known_alias_prior",
                        "unfamiliar_entity_retained_in_novelty_pool",
                    )
                    if preserve_entity_novelty
                    else ("known_alias_prior",)
                ),
            )
            analyses.append(updated)
            assignments[item.evidence_id] = selected
            if preserve_entity_novelty:
                unresolved.append((item, updated))
            continue

        candidates = retrieve_topic_candidates(analysis, item, active)
        top_score = candidates[0][1] if candidates else 0.0
        if candidates and top_score >= _AUTOMATIC_MATCH_THRESHOLD:
            selected = tuple(
                definition.topic_id
                for definition, score in candidates
                if score >= max(_AUTOMATIC_MATCH_THRESHOLD, top_score - 0.08)
            )
            analyses.append(
                replace(
                    analysis,
                    resolution_state="existing_topic",
                    matched_topic_ids=selected,
                    novelty_hint=max(0.05, 1.0 - top_score),
                    reason_codes=("semantic_registry_match",),
                )
            )
            assignments[item.evidence_id] = selected
            continue

        state: EvidenceResolutionState = (
            "noise"
            if _is_noise(item, analysis)
            else "ambiguous"
            if candidates and top_score >= _AMBIGUOUS_MATCH_THRESHOLD
            else "novel_candidate"
        )
        parent_ids = (
            (candidates[0][0].topic_id,)
            if candidates and top_score >= _AMBIGUOUS_MATCH_THRESHOLD
            else ()
        )
        preserve_entity_novelty = bool(
            parent_ids
            and _unfamiliar_entity_under_known_topic(
                item,
                analysis,
                (candidates[0][0],),
            )
        )
        updated = replace(
            analysis,
            resolution_state=state,
            matched_topic_ids=parent_ids,
            novelty_hint=max(0.10, min(1.0, 1.0 - top_score)),
            reason_codes=(
                ("explicit_non_technical_noise",)
                if state == "noise"
                else (
                    "semantic_parent_candidate",
                    *(
                        ("unfamiliar_entity_retained_in_novelty_pool",)
                        if preserve_entity_novelty
                        else ()
                    ),
                )
                if state == "ambiguous"
                else ("unmatched_retained_in_novelty_pool",)
            ),
        )
        analyses.append(updated)
        unresolved.append((item, updated))
        if parent_ids and (
            item.source_type == "crates"
            and candidates[0][0].topic_id == "rust_systems_engineering"
            and "Rust" in analysis.ecosystems
            or candidates[0][0].topic_id == "agent_interoperability"
            and "agent interoperability" in analysis.concepts
            or candidates[0][0].topic_id == "frontend_application_architecture"
            and "frontend architecture" in analysis.concepts
            and (
                not analysis.entities
                or item.source_role in {"practitioner_adoption", "usage_confirmation"}
            )
        ):
            assignments[item.evidence_id] = parent_ids

    novelty_candidates: list[NoveltyCandidate] = []
    dynamic: list[TopicDefinition] = []
    cluster_members = _cluster_novelty(
        tuple(item for item in unresolved if item[1].resolution_state != "noise")
    )
    analyzed = {item.evidence_id: item for item in analyses}

    for cluster in cluster_members:
        independent_events = {_novelty_event_key(item) for item, _analysis in cluster}
        has_technical_anchor = any(
            analysis.entities or analysis.concepts for _item, analysis in cluster
        )
        if (
            not has_technical_anchor
            or len(independent_events) < 2
            and not any(analysis.strong_singleton for _item, analysis in cluster)
        ):
            for item, analysis in cluster:
                candidate = _novelty_candidate(
                    item,
                    analysis,
                    status="pending",
                )
                if len(cluster) > 1 and len(independent_events) < 2:
                    candidate = replace(
                        candidate,
                        reason_codes=(
                            *candidate.reason_codes,
                            "repeated_source_observation_not_independent",
                        ),
                    )
                novelty_candidates.append(candidate)
            continue

        method: TopicDiscoveryMethod = (
            "strong_singleton" if len(cluster) == 1 else "novelty_cluster"
        )
        definition = _induce_topic(cluster, method=method, known_topics=by_topic)
        existing = by_topic.get(definition.topic_id)
        if existing is None:
            by_topic[definition.topic_id] = definition
            dynamic.append(definition)
        else:
            definition = existing
        cluster_id = _stable_id(
            "eco_cluster",
            *sorted(analysis.evidence_id for _, analysis in cluster),
        )
        for item, analysis in cluster:
            target_ids = tuple(
                dict.fromkeys(
                    (
                        definition.topic_id,
                        *(
                            (definition.parent_topic_id,)
                            if definition.parent_topic_id
                            and definition.parent_topic_id in by_topic
                            and by_topic[definition.parent_topic_id].topic_type
                            != "domain"
                            else ()
                        ),
                    )
                )
            )
            assignments[item.evidence_id] = target_ids
            analyzed[item.evidence_id] = replace(
                analysis,
                resolution_state="existing_topic",
                matched_topic_ids=target_ids,
                reason_codes=(*analysis.reason_codes, f"discovered_by_{method}"),
            )
            novelty_candidates.append(
                _novelty_candidate(
                    item,
                    analysis,
                    status="promoted",
                    cluster_id=cluster_id,
                    proposed_topic_id=definition.topic_id,
                    discovery_method=method,
                )
            )

    for item, analysis in unresolved:
        if analysis.resolution_state != "noise":
            continue
        novelty_candidates.append(
            _novelty_candidate(item, analysis, status="noise")
        )

    result_definitions = tuple(
        sorted((*active, *dynamic), key=lambda item: item.topic_id)
    )
    return TopicDiscoveryReport(
        definitions=result_definitions,
        registry_definitions=tuple(
            sorted((*domains, *result_definitions), key=_registry_order)
        ),
        analyses=tuple(analyzed[item.evidence_id] for item in rows),
        novelty_candidates=tuple(
            sorted(novelty_candidates, key=lambda item: item.evidence_id)
        ),
        assignments=assignments,
    )


def _unfamiliar_entity_under_known_topic(
    evidence: EcosystemEvidence,
    analysis: EvidenceSemanticAnalysis,
    matched: tuple[TopicDefinition, ...],
) -> bool:
    """An ecosystem alias must not swallow a new package, project, or model."""

    if evidence.entity_type not in {
        "project",
        "repository",
        "package",
        "library",
        "framework",
        "protocol",
        "model",
    }:
        return False
    if not analysis.entities or analysis.entities[0].confidence < 0.72:
        return False
    entity_family = _entity_family(analysis.entities[0].name)
    for definition in matched:
        if any(_entity_family(alias) == entity_family for alias in definition.aliases):
            return False
    return bool(entity_family)


def understand_evidence(
    evidence: EcosystemEvidence,
    *,
    embedding: Sequence[float] | None = None,
    embedding_model: str = LOCAL_EMBEDDING_MODEL,
) -> EvidenceSemanticAnalysis:
    """Extract grounded entities, concepts, ecosystems, and source quality."""

    text = " ".join(
        (
            evidence.title,
            evidence.raw_text,
            evidence.canonical_entity or "",
            " ".join(evidence.tags),
            evidence.language or "",
        )
    )
    entities = _extract_entities(evidence)
    ecosystems = {name for name, pattern in _ECOSYSTEM_PATTERNS if pattern.search(text)}
    if evidence.source_type in _SOURCE_ECOSYSTEM:
        ecosystems.add(_SOURCE_ECOSYSTEM[evidence.source_type])
    ecosystems.update(
        _TECHNICAL_TAG_ECOSYSTEM[tag.casefold()]
        for tag in evidence.tags
        if tag.casefold() in _TECHNICAL_TAG_ECOSYSTEM
    )
    if evidence.language:
        ecosystems.add(evidence.language.strip())
    concepts = {name for name, pattern in _CONCEPT_PATTERNS if pattern.search(text)}
    if "Rust" in ecosystems and "hashbrown" in _normalize(text):
        concepts.update(("hash tables", "high-performance data structures"))
    if (
        "Rust" in ecosystems
        and _entity_family(entities[0].name if entities else "") == "syn"
    ):
        concepts.update(("procedural macros", "syntax parsing"))
    categories = {_CATEGORY_BY_CONCEPT[item] for item in concepts}
    if "Rust" in ecosystems:
        categories.add("systems programming")
    if "Data Engineering" in ecosystems:
        categories.add("data engineering")
    if "Cloud Native" in ecosystems:
        categories.add("cloud infrastructure")
    if "C / C++" in ecosystems:
        categories.add("systems programming")
    if "Cybersecurity" in ecosystems:
        categories.add("cybersecurity")
    if "Developer Tooling" in ecosystems or "Shell / Unix" in ecosystems:
        categories.add("developer tooling")
    if "Networking" in ecosystems:
        categories.add("cloud infrastructure")
    if "AI / Machine Learning" in ecosystems:
        categories.add("artificial intelligence")
    use_cases = _use_cases(text, concepts)
    source_quality = max(
        0.0,
        min(
            1.0,
            _SOURCE_QUALITY.get(evidence.source_type, 0.50) * evidence.source_weight,
        ),
    )
    entity_confidence = max((item.confidence for item in entities), default=0.0)
    completeness = min(
        1.0,
        0.25 * bool(entities)
        + 0.25 * bool(concepts)
        + 0.20 * bool(ecosystems)
        + 0.15 * bool(categories)
        + 0.15 * bool(use_cases),
    )
    quality = min(
        1.0, 0.50 * source_quality + 0.25 * entity_confidence + 0.25 * completeness
    )
    semantic_text = " ".join(
        (
            evidence.title,
            " ".join(item.name for item in entities),
            " ".join(sorted(concepts)),
            " ".join(sorted(ecosystems)),
            " ".join(sorted(categories)),
            " ".join(use_cases),
        )
    )
    vector = (
        tuple(float(value) for value in embedding)
        if embedding is not None
        else semantic_embedding(semantic_text)
    )
    return EvidenceSemanticAnalysis(
        evidence_id=evidence.evidence_id,
        entities=entities,
        concepts=tuple(sorted(concepts)),
        ecosystems=tuple(sorted(ecosystems)),
        categories=tuple(sorted(categories)),
        use_cases=use_cases,
        embedding=vector,
        embedding_model=embedding_model
        if embedding is not None
        else LOCAL_EMBEDDING_MODEL,
        resolution_state="novel_candidate",
        novelty_hint=1.0,
        quality_score=quality,
        source_quality_score=source_quality,
        strong_singleton=_strong_singleton(evidence, entities, source_quality),
    )


def semantic_embedding(
    text: str, *, dimension: int = LOCAL_EMBEDDING_DIMENSION
) -> tuple[float, ...]:
    """Return a reproducible feature-hashed semantic vector without a service."""

    values = [0.0] * dimension
    tokens = _tokens(text)
    for token in tokens:
        features = [token]
        if len(token) >= 5:
            features.extend(token[index : index + 3] for index in range(len(token) - 2))
        for feature in features:
            digest = sha256(feature.encode()).digest()
            index = int.from_bytes(digest[:4], "big") % dimension
            sign = -1.0 if digest[4] & 1 else 1.0
            values[index] += sign * (1.0 if feature == token else 0.28)
    norm = sqrt(sum(item * item for item in values))
    if norm == 0:
        values[0] = 1.0
        norm = 1.0
    return tuple(value / norm for value in values)


def retrieve_topic_candidates(
    analysis: EvidenceSemanticAnalysis,
    evidence: EcosystemEvidence,
    definitions: Iterable[TopicDefinition],
) -> tuple[tuple[TopicDefinition, float], ...]:
    """Search known topics with semantic vectors and grounded concept overlap."""

    candidates: list[tuple[TopicDefinition, float]] = []
    entity_names = {_normalize(item.name) for item in analysis.entities}
    for definition in definitions:
        if (
            evidence.source_type in definition.primary_alias_source_types
            and not matched_topic_aliases(evidence, definition, identity_only=True)
        ):
            specialized_rust_artifact = bool(
                definition.topic_id == "rust_systems_engineering"
                and "Rust" in analysis.ecosystems
                and set(analysis.concepts)
                & {"hash tables", "procedural macros", "syntax parsing"}
            )
            if not specialized_rust_artifact:
                continue
        definition_terms = _definition_terms(definition)
        vector = definition.embedding or semantic_embedding(" ".join(definition_terms))
        cosine = max(0.0, _cosine(analysis.embedding, vector))
        evidence_terms = set(
            _tokens(
                " ".join(
                    (*analysis.concepts, *analysis.ecosystems, *analysis.categories)
                )
            )
        )
        topic_terms = set(_tokens(" ".join(definition_terms)))
        overlap = len(evidence_terms & topic_terms) / max(
            1, min(len(evidence_terms), len(topic_terms))
        )
        aliases = {_normalize(item) for item in definition.aliases}
        exact_entity = bool(entity_names & aliases)
        family_match = any(
            _entity_family(entity) == _entity_family(alias)
            and len(_entity_family(alias)) >= 3
            for entity in entity_names
            for alias in aliases
        )
        same_ecosystem = bool(set(analysis.ecosystems) & set(definition.ecosystems))
        score = min(
            0.99,
            0.32 * cosine
            + 0.38 * overlap
            + 0.28 * exact_entity
            + 0.14 * family_match
            + 0.12 * same_ecosystem,
        )
        if (
            definition.topic_id == "rust_systems_engineering"
            and "Rust" in analysis.ecosystems
        ):
            score = max(score, 0.68 if analysis.entities else 0.49)
        if (
            definition.topic_id == "agent_interoperability"
            and "Model Context Protocol" in analysis.concepts
        ):
            score = max(score, 0.73)
        if (
            definition.topic_id == "agent_interoperability"
            and "agent interoperability" in analysis.concepts
        ):
            score = max(score, 0.72)
        if (
            definition.topic_id == "frontend_application_architecture"
            and "frontend architecture" in analysis.concepts
        ):
            score = max(score, 0.72)
        if (
            definition.topic_id == "llm_inference_infrastructure"
            and "model inference" in analysis.concepts
        ):
            score = max(score, 0.70)
        if score >= 0.32:
            candidates.append((definition, score))
    return tuple(sorted(candidates, key=lambda item: (-item[1], item[0].topic_id)))


def _merge_known_definitions(
    definitions: tuple[TopicDefinition, ...],
    previous_signals: Iterable[TrendTopicSignal],
) -> tuple[TopicDefinition, ...]:
    by_topic = {item.topic_id: _enrich_seed(item) for item in definitions}
    for signal in previous_signals:
        if signal.topic_id in by_topic:
            continue
        parent = by_topic.get(signal.parent_topic_id or "")
        by_topic[signal.topic_id] = TopicDefinition(
            topic_id=signal.topic_id,
            topic_name=signal.topic_name,
            capability_id=signal.capability_id,
            capability_name=signal.capability_name,
            aliases=signal.aliases or (signal.topic_name,),
            impacts=parent.impacts if parent is not None else (),
            canonical_name=signal.canonical_name or signal.topic_name,
            description=signal.description,
            topic_type=signal.topic_type,
            parent_topic_id=signal.parent_topic_id,
            ecosystems=signal.ecosystems,
            categories=signal.categories,
            concepts=signal.concepts,
            use_cases=signal.use_cases,
            discovery_method=signal.discovery_method,
            created_by=signal.created_by,
            discovery_confidence=signal.confidence,
        )
    return tuple(sorted(by_topic.values(), key=lambda item: item.topic_id))


def _enrich_seed(definition: TopicDefinition) -> TopicDefinition:
    domain = _SEED_DOMAIN.get(definition.topic_id)
    if domain is None or definition.parent_topic_id is not None:
        return definition
    ecosystems = definition.ecosystems
    if definition.topic_id == "rust_systems_engineering":
        ecosystems = ("Rust",)
    elif domain == "ai":
        ecosystems = ("AI / Machine Learning",)
    elif domain == "data":
        ecosystems = ("Data Engineering",)
    elif domain == "cloud":
        ecosystems = ("Cloud Native",)
    return replace(
        definition,
        canonical_name=definition.canonical_name or definition.topic_name,
        parent_topic_id=f"domain_{domain}",
        ecosystems=ecosystems,
        concepts=definition.concepts or definition.context_terms,
        description=definition.description or definition.capability_name,
    )


def _domain_definitions(
    definitions: Iterable[TopicDefinition],
) -> tuple[TopicDefinition, ...]:
    existing = {item.topic_id for item in definitions}
    domains = []
    for code, (label, description) in _DOMAIN_LABELS.items():
        identifier = f"domain_{code}"
        if identifier in existing:
            continue
        domains.append(
            TopicDefinition(
                topic_id=identifier,
                topic_name=label,
                capability_id=f"cap_{identifier}",
                capability_name=label,
                aliases=(label,),
                impacts=(),
                canonical_name=label,
                description=description,
                topic_type="domain",
            )
        )
    return tuple(domains)


def _extract_entities(evidence: EcosystemEvidence) -> tuple[EvidenceEntity, ...]:
    names: dict[str, EvidenceEntity] = {}
    if evidence.canonical_entity and evidence.entity_type not in {
        "article",
        "discussion",
        "comment",
        "thread",
        "post",
        "question",
        "answer",
    }:
        canonical = evidence.canonical_entity.strip()
        leaf = canonical.rstrip("/").rsplit("/", 1)[-1]
        if _valid_entity(
            leaf,
            allow_short=(
                evidence.source_type in _AUTHORITATIVE_PACKAGE_SOURCES
                and evidence.entity_type in {"package", "library"}
            ),
        ):
            identity = (
                canonical
                if evidence.source_type == "npm" and canonical.startswith("@")
                else leaf
            )
            names[_normalize(identity)] = EvidenceEntity(
                name=identity,
                entity_type=evidence.entity_type or "technology_entity",
                confidence=0.97,
            )
    for value in re.findall(
        r"\b[A-Z][a-z]+(?:[A-Z][a-z0-9]+)+\b"
        r"|\b[A-Z][A-Za-z]+\d(?:[.\-]\d+)*(?:[-_][A-Za-z0-9.]+)?\b"
        r"|\b[A-Z]{2,}(?:\d+(?:\.\d+)*)?\b",
        evidence.title,
    ):
        if _valid_entity(value):
            names.setdefault(
                _normalize(value),
                EvidenceEntity(
                    name=value, entity_type="technology_entity", confidence=0.74
                ),
            )
    return tuple(sorted(names.values(), key=lambda item: (-item.confidence, item.name)))


def _valid_entity(value: str, *, allow_short: bool = False) -> bool:
    normalized = _normalize(value)
    return len(normalized) >= (2 if allow_short else 3) and (
        normalized not in _GENERIC_ENTITY_NAMES
    )


def _strong_singleton(
    evidence: EcosystemEvidence,
    entities: tuple[EvidenceEntity, ...],
    source_quality: float,
) -> bool:
    if not entities or entities[0].confidence < 0.72 or source_quality < 0.62:
        return False
    text = f"{evidence.title} {evidence.raw_text}"
    release_event = bool(
        re.search(
            r"\b(?:release[ds]?|launch(?:es|ed)?|announc(?:es|ed)|introduc(?:es|ed|ing))\b|发布|推出|公告",
            text,
            re.I,
        )
    )
    entity = (evidence.canonical_entity or "").casefold()
    official = any(
        entity.startswith(prefix)
        for prefix in (
            "openai/",
            "anthropic/",
            "google/",
            "microsoft/",
            "meta-llama/",
            "alibaba/",
            "qwen/",
            "rust-lang/",
            "mozilla/",
        )
    ) or bool(evidence.metrics.get("official_announcement"))
    star_velocity = max(
        (
            float(evidence.metrics.get(key, 0) or 0)
            for key in ("star_velocity", "stars_gained", "stars_today", "growth_24h")
        ),
        default=0.0,
    )
    period_days = {
        "daily": 1,
        "weekly": 7,
        "monthly": 30,
        "quarterly": 90,
    }.get(evidence.time_window, 1)
    period_stars = float(evidence.metrics.get("period_stars", 0) or 0)
    star_velocity = max(star_velocity, period_stars / period_days)
    authoritative_package_adoption = bool(
        evidence.source_type in _AUTHORITATIVE_PACKAGE_SOURCES
        and evidence.source_role == "package_adoption"
        and (
            float(evidence.metrics.get("recent_downloads", 0) or 0) >= 1_000_000
            or float(evidence.metrics.get("weekly_downloads", 0) or 0) >= 1_000_000
            or float(evidence.metrics.get("install_count", 0) or 0) >= 50_000
        )
    )
    authoritative_model_adoption = bool(
        evidence.source_type == "huggingface"
        and evidence.entity_type == "model"
        and float(evidence.metrics.get("trending_score", 0) or 0) >= 100
        and (
            float(evidence.metrics.get("downloads", 0) or 0) >= 50_000
            or float(evidence.metrics.get("likes", 0) or 0) >= 500
        )
    )
    score = max(
        (
            float(value)
            for value in evidence.metrics.values()
            if isinstance(value, (int, float)) and not isinstance(value, bool)
        ),
        default=0.0,
    )
    return bool(
        official
        and release_event
        or star_velocity >= 150
        or authoritative_package_adoption
        or authoritative_model_adoption
        or release_event
        and evidence.source_role == "package_adoption"
        and score >= 400
        or release_event
        and evidence.source_type == "hackernews"
        and score >= 300
    )


def _is_noise(item: EcosystemEvidence, analysis: EvidenceSemanticAnalysis) -> bool:
    if not analysis.entities and not analysis.concepts and not analysis.ecosystems:
        return True
    title = _normalize(item.title)
    if re.search(r"\b(?:giveaway|coupon|crypto airdrop|casino|adult content)\b", title):
        return True
    return bool(
        item.entity_type == "package"
        and item.canonical_entity
        and not _valid_entity(
            item.canonical_entity.rsplit("/", 1)[-1],
            allow_short=item.source_type in _AUTHORITATIVE_PACKAGE_SOURCES,
        )
        and len(analysis.concepts) < 2
    )


def _novelty_event_key(evidence: EcosystemEvidence) -> str:
    """A mirrored package registry is still one package observation."""

    if evidence.source_type == "homebrew" and evidence.canonical_entity:
        return f"homebrew:{_normalize(evidence.canonical_entity)}"
    return evidence.canonical_url


def _cluster_novelty(
    values: tuple[tuple[EcosystemEvidence, EvidenceSemanticAnalysis], ...],
) -> tuple[tuple[tuple[EcosystemEvidence, EvidenceSemanticAnalysis], ...], ...]:
    if not values:
        return ()
    strong_families = Counter(
        _entity_family(analysis.entities[0].name)
        for _, analysis in values
        if analysis.strong_singleton and analysis.entities
    )
    values = tuple(
        sorted(
            values,
            key=lambda item: (
                -int(item[1].strong_singleton and bool(item[1].entities)),
                -strong_families.get(
                    _entity_family(item[1].entities[0].name)
                    if item[1].entities
                    else "",
                    0,
                ),
                _entity_family(item[1].entities[0].name) if item[1].entities else "~",
                len(item[1].entities[0].name) if item[1].entities else 0,
                item[0].evidence_id,
            ),
        )
    )
    scores: dict[tuple[int, int], float] = {}
    nearest: dict[int, list[tuple[float, int]]] = defaultdict(list)
    for left_index, right_index in _analysis_candidate_pairs(values):
        left = values[left_index][1]
        right = values[right_index][1]
        score = _analysis_similarity(left, right)
        if score < _CLUSTER_SIMILARITY_THRESHOLD:
            continue
        scores[(left_index, right_index)] = score
        nearest[left_index].append((score, right_index))
        nearest[right_index].append((score, left_index))
    neighbors = {
        index: {other for _, other in sorted(items, reverse=True)[:_MAX_NEIGHBORS]}
        for index, items in nearest.items()
    }
    groups: list[list[int]] = []
    for index in range(len(values)):
        compatible = [
            group
            for group in groups
            if all(
                member in neighbors.get(index, set())
                and index in neighbors.get(member, set())
                and scores.get((min(index, member), max(index, member)), 0)
                >= _CLUSTER_SIMILARITY_THRESHOLD
                for member in group
            )
        ]
        if compatible:
            compatible[0].append(index)
        else:
            groups.append([index])
    return tuple(tuple(values[index] for index in group) for group in groups)


def _analysis_candidate_pairs(
    values: tuple[tuple[EcosystemEvidence, EvidenceSemanticAnalysis], ...],
) -> tuple[tuple[int, int], ...]:
    """Bound similarity work using keys required for a non-zero score."""

    if len(values) <= _EXACT_CLUSTER_PAIR_LIMIT:
        return tuple(
            (left, right)
            for left in range(len(values))
            for right in range(left + 1, len(values))
        )

    block_keys: list[frozenset[str]] = []
    evidence_ids: list[str] = []
    buckets: dict[str, list[int]] = defaultdict(list)
    for index, (evidence, analysis) in enumerate(values):
        # EcosystemEvidence.evidence_id is a derived digest. Compute it once;
        # using the property inside the per-pair sort key dominated runtime.
        evidence_ids.append(evidence.evidence_id)
        keys = frozenset(
            (
                *(f"family:{_entity_family(item.name)}" for item in analysis.entities),
                *(f"concept:{item}" for item in analysis.concepts),
                *(f"ecosystem:{item}" for item in analysis.ecosystems),
            )
        ) - {"family:"}
        block_keys.append(keys)
        for key in keys:
            buckets[key].append(index)

    pool_limit = _MAX_CLUSTER_PAIR_CANDIDATES * _CLUSTER_PAIR_POOL_MULTIPLIER
    pairs: set[tuple[int, int]] = set()
    for left_index, keys in enumerate(block_keys):
        pool: set[int] = set()
        for key in sorted(keys, key=lambda value: (len(buckets[value]), value)):
            bucket = buckets[key]
            start = bisect_right(bucket, left_index)
            remaining = len(bucket) - start
            budget = pool_limit - len(pool)
            if remaining <= 0 or budget <= 0:
                continue
            step = max(1, (remaining + budget - 1) // budget)
            for position in range(start, len(bucket), step):
                pool.add(bucket[position])
                if len(pool) >= pool_limit:
                    break
            if len(pool) >= pool_limit:
                break
        ranked = sorted(
            pool,
            key=lambda right_index: (
                -len(keys & block_keys[right_index]),
                evidence_ids[right_index],
                right_index,
            ),
        )[:_MAX_CLUSTER_PAIR_CANDIDATES]
        pairs.update((left_index, right_index) for right_index in ranked)
    return tuple(sorted(pairs))


def _analysis_similarity(
    left: EvidenceSemanticAnalysis, right: EvidenceSemanticAnalysis
) -> float:
    left_parents = set(left.matched_topic_ids)
    right_parents = set(right.matched_topic_ids)
    if left_parents and right_parents and not left_parents.intersection(right_parents):
        return 0.0
    concept_overlap = _jaccard(set(left.concepts), set(right.concepts))
    ecosystem_overlap = _jaccard(set(left.ecosystems), set(right.ecosystems))
    category_overlap = _jaccard(set(left.categories), set(right.categories))
    left_families = {_entity_family(item.name) for item in left.entities}
    right_families = {_entity_family(item.name) for item in right.entities}
    family_overlap = bool(left_families & right_families - {""})
    if (
        (left.strong_singleton or right.strong_singleton)
        and left_families
        and right_families
        and not family_overlap
    ):
        return 0.0
    cosine = max(0.0, _cosine(left.embedding, right.embedding))
    if not family_overlap and concept_overlap == 0 and ecosystem_overlap == 0:
        return 0.0
    return min(
        1.0,
        0.35 * cosine
        + 0.30 * concept_overlap
        + 0.12 * ecosystem_overlap
        + 0.10 * category_overlap
        + 0.35 * family_overlap,
    )


def _induce_topic(
    cluster: tuple[tuple[EcosystemEvidence, EvidenceSemanticAnalysis], ...],
    *,
    method: TopicDiscoveryMethod,
    known_topics: Mapping[str, TopicDefinition],
) -> TopicDefinition:
    analyses = tuple(item[1] for item in cluster)
    entity_counts: Counter[str] = Counter(
        entity.name for analysis in analyses for entity in analysis.entities[:1]
    )
    families = Counter(_entity_family(name) for name in entity_counts)
    concepts = Counter(
        concept for analysis in analyses for concept in analysis.concepts
    )
    ecosystems = tuple(
        sorted({item for analysis in analyses for item in analysis.ecosystems})
    )
    categories = tuple(
        sorted({item for analysis in analyses for item in analysis.categories})
    )
    use_cases = tuple(
        sorted({item for analysis in analyses for item in analysis.use_cases})
    )
    if "Model Context Protocol" in concepts:
        name = "Model Context Protocol"
        topic_type = "protocol"
    elif (
        len(families) == 1
        and families
        and (
            len(
                {
                    _novelty_event_key(evidence)
                    for evidence, analysis in cluster
                    if analysis.entities
                }
            )
            >= 2
            or len(cluster) == 1
            or not concepts
        )
    ):
        name = max(
            entity_counts, key=lambda item: (entity_counts[item], -len(item), item)
        )
        topic_type = _entity_topic_type(cluster[0][0])
    elif concepts:
        name = max(concepts, key=lambda item: (concepts[item], len(item), item)).title()
        topic_type = "technology"
    else:
        name = max(
            entity_counts, key=lambda item: (entity_counts[item], -len(item), item)
        )
        topic_type = _entity_topic_type(cluster[0][0])

    parent = _candidate_parent(analyses, known_topics)
    aliases = tuple(
        dict.fromkeys(
            (
                name,
                *(entity.name for analysis in analyses for entity in analysis.entities),
                *(("MCP",) if name == "Model Context Protocol" else ()),
            )
        )
    )
    topic_id = _topic_id(name, parent.topic_id if parent is not None else None)
    confidence = min(
        0.98,
        0.42
        + 0.14 * min(3, len(analyses))
        + 0.16 * max(item.quality_score for item in analyses)
        + 0.12 * (method == "strong_singleton"),
    )
    parent_id = (
        parent.topic_id if parent is not None else _domain_for(categories, ecosystems)
    )
    return TopicDefinition(
        topic_id=topic_id,
        topic_name=name,
        capability_id=parent.capability_id if parent is not None else f"cap_{topic_id}",
        capability_name=parent.capability_name if parent is not None else name,
        aliases=aliases,
        impacts=parent.impacts if parent is not None else (),
        canonical_name=name,
        description=_description(name, ecosystems, tuple(concepts), use_cases),
        topic_type=topic_type,
        parent_topic_id=parent_id,
        ecosystems=ecosystems,
        categories=categories,
        concepts=tuple(sorted(concepts)),
        use_cases=use_cases,
        embedding=_centroid(
            tuple(item.embedding for item in analyses),
            fallback_text=" ".join((name, *ecosystems, *concepts, *use_cases)),
        ),
        discovery_method=method,
        created_by="evidence_discovery",
        discovery_confidence=confidence,
    )


def _candidate_parent(
    analyses: tuple[EvidenceSemanticAnalysis, ...],
    known_topics: Mapping[str, TopicDefinition],
) -> TopicDefinition | None:
    counts = Counter(
        topic_id for analysis in analyses for topic_id in analysis.matched_topic_ids
    )
    for topic_id, _ in counts.most_common():
        parent = known_topics.get(topic_id)
        if parent is not None and parent.topic_type != "domain":
            return parent
    return None


def _novelty_candidate(
    evidence: EcosystemEvidence,
    analysis: EvidenceSemanticAnalysis,
    *,
    status: str,
    cluster_id: str | None = None,
    proposed_topic_id: str | None = None,
    discovery_method: TopicDiscoveryMethod | None = None,
) -> NoveltyCandidate:
    return NoveltyCandidate(
        candidate_id=_stable_id("eco_novel", evidence.evidence_id),
        evidence_id=evidence.evidence_id,
        cluster_id=cluster_id,
        status=status,  # type: ignore[arg-type]
        proposed_topic_id=proposed_topic_id,
        confidence=analysis.quality_score,
        discovery_method=discovery_method,
        reason_codes=analysis.reason_codes,
    )


def _definition_terms(definition: TopicDefinition) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(
            (
                definition.topic_name,
                definition.capability_name,
                *definition.aliases,
                *definition.context_terms,
                *definition.ecosystems,
                *definition.categories,
                *definition.concepts,
                *definition.use_cases,
            )
        )
    )


def _use_cases(text: str, concepts: set[str]) -> tuple[str, ...]:
    values: list[str] = []
    for concept in sorted(concepts):
        if concept == "hash tables":
            values.append("high-performance hash maps")
        elif concept == "procedural macros":
            values.append("Rust procedural macro development")
        elif concept == "syntax parsing":
            values.append("source-code syntax parsing")
        elif concept == "browser inference":
            values.append("running AI models in web browsers")
        elif concept == "model inference":
            values.append("model deployment and inference serving")
        elif concept == "Model Context Protocol":
            values.append("connecting AI agents to external tools")
        elif concept == "distributed OLAP databases":
            values.append("distributed analytical query processing")
        elif concept == "platform engineering" and "gpu" in _normalize(text):
            values.append("GPU workload scheduling and deployment")
    return tuple(dict.fromkeys(values))


def _domain_for(categories: tuple[str, ...], ecosystems: tuple[str, ...]) -> str | None:
    category_text = " ".join(categories).casefold()
    if "Rust" in ecosystems or "systems programming" in category_text:
        return "domain_systems"
    if any(
        value in category_text
        for value in ("artificial intelligence", "ai infrastructure", "ai agents")
    ):
        return "domain_ai"
    if any(value in category_text for value in ("data engineering", "databases")):
        return "domain_data"
    if "security" in category_text:
        return "domain_security"
    if "cloud infrastructure" in category_text:
        return "domain_cloud"
    if "frontend" in category_text:
        return "domain_frontend"
    if "developer tooling" in category_text:
        return "domain_developer"
    return None


def _entity_topic_type(evidence: EcosystemEvidence) -> str:
    if evidence.entity_type in {"model", "protocol", "library", "package", "framework"}:
        return str(evidence.entity_type)
    return "entity"


def _description(
    name: str,
    ecosystems: tuple[str, ...],
    concepts: tuple[str, ...],
    use_cases: tuple[str, ...],
) -> str:
    parts = [name]
    if ecosystems:
        parts.append(f"ecosystem: {', '.join(ecosystems)}")
    if concepts:
        parts.append(f"concepts: {', '.join(concepts[:5])}")
    if use_cases:
        parts.append(f"use cases: {', '.join(use_cases[:3])}")
    return "; ".join(parts)


def _registry_order(definition: TopicDefinition) -> tuple[int, str]:
    return (
        0
        if definition.topic_type == "domain"
        else 1
        if definition.created_by == "seed"
        else 2,
        definition.topic_id,
    )


def _topic_id(name: str, parent_topic_id: str | None) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", _normalize(name)).strip("_")[:46]
    if not slug:
        slug = "technology"
    digest = sha256(
        f"{_normalize(name)}\x1f{parent_topic_id or ''}".encode()
    ).hexdigest()[:10]
    return f"topic_{slug}_{digest}"


def _centroid(
    vectors: tuple[tuple[float, ...], ...],
    *,
    fallback_text: str,
) -> tuple[float, ...]:
    if not vectors or not vectors[0]:
        return semantic_embedding(fallback_text)
    dimension = len(vectors[0])
    if any(len(vector) != dimension for vector in vectors):
        return semantic_embedding(fallback_text)
    values = tuple(
        sum(vector[index] for vector in vectors) / len(vectors)
        for index in range(dimension)
    )
    magnitude = sqrt(sum(value * value for value in values))
    if magnitude == 0:
        return semantic_embedding(fallback_text, dimension=dimension)
    return tuple(value / magnitude for value in values)


def _entity_family(value: str) -> str:
    normalized = _normalize(value)
    if normalized.startswith("@") and "/" in normalized:
        scope, package = normalized.split("/", 1)
        family = re.sub(r"-(?:utils?|client|event-bus|vite|pool|core)$", "", package)
        return f"{scope}/{family}"

    leaf = _normalize(value.rsplit("/", 1)[-1])
    versioned_model = re.match(
        r"^([a-z][a-z0-9_-]*?\d+(?:\.\d+)+)(?:[-_].*)?$",
        leaf,
    )
    if versioned_model is not None:
        return versioned_model.group(1)
    return (
        re.sub(r"(?:[._-]?v?\d+(?:[._-]\d+)*(?:[-_][a-z0-9.]+)?)$", "", leaf).strip(
            "-_. "
        )
        or leaf
    )


def _stable_id(prefix: str, *parts: str) -> str:
    return f"{prefix}_{sha256(chr(31).join(parts).encode()).hexdigest()[:28]}"


def _normalize(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _tokens(value: str) -> tuple[str, ...]:
    return tuple(
        token
        for token in re.findall(
            r"[a-z0-9][a-z0-9+#._-]*|[\u4e00-\u9fff]{2,}", _normalize(value)
        )
        if len(token) >= 2 and token not in _STOPWORDS
    )


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right):
        return 0.0
    return sum(a * b for a, b in zip(left, right, strict=True))


def _jaccard(left: set[str], right: set[str]) -> float:
    return len(left & right) / len(left | right) if left and right else 0.0


def evidence_engagement_score(evidence: EcosystemEvidence) -> float:
    values = [
        float(value)
        for value in evidence.metrics.values()
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0
    ]
    return min(1.0, log1p(max(values, default=0.0)) / log1p(10_000))


__all__ = [
    "LOCAL_EMBEDDING_DIMENSION",
    "LOCAL_EMBEDDING_MODEL",
    "SEMANTIC_SCHEMA_VERSION",
    "TopicDiscoveryReport",
    "discover_topics",
    "evidence_engagement_score",
    "retrieve_topic_candidates",
    "semantic_embedding",
    "understand_evidence",
]
