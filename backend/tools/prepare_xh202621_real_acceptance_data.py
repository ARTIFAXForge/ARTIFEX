"""Prepare the fully automatic XH-202621 acceptance workbench.

OfferIO supplies real job-description inputs.  A versioned deterministic
oracle derives their reference concepts and evidence.  Resume Parsing Vision
supplies structured-first resume references, while CareerCorpus remains a
real-text robustness corpus rather than field-extraction reference data.

No human review or adjudication is part of scoring.  The reported accuracy is
agreement with these frozen machine oracles, not an independent human-semantic
accuracy estimate.
"""

from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import statistics
import time
from typing import Any, Iterable, Mapping, Sequence
import unicodedata
from urllib.request import Request, urlopen
from urllib.error import URLError
import xml.etree.ElementTree as ET
from zipfile import ZipFile


DATASET_ID = "xh-202621-real-acceptance-workbench-v1"
DATASET_VERSION = "1.1.0"
SELECTION_SALT = "xh-202621-real-jd-selection-v1"
HF_DATASET = "sukhrobnurali/resume-parsing-vision"
HF_REVISION = "3c254be39d45f69c6e20bfb325b4e6ccb3b5e393"
HF_BASE_URL = "https://huggingface.co/datasets/sukhrobnurali/resume-parsing-vision"
HF_ROWS_URL = "https://datasets-server.huggingface.co/rows"
CAREER_CORPUS_URL = "https://data.mendeley.com/datasets/wzzwn37gmd/1"
CAREER_CORPUS_DOI = "10.17632/wzzwn37gmd.1"
CAREER_CORPUS_FILE_SHA256 = (
    "97b1fa6cca1232912dd3f7bc312d71a2478249787168fd41dfbf6c1da90479d3"
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SEED_TAXONOMY = (
    REPO_ROOT / "data" / "gold" / "competition_acceptance_v1" / "taxonomy.json"
)

JOB_FAMILY_PATTERNS: tuple[tuple[str, str], ...] = (
    (
        "ai_algorithm",
        r"大模型|人工智能|(?<![A-Za-z])AI(?![A-Za-z])|AIGC|生成式AI|"
        r"智能体|Agent|机器学习|深度学习|算法|自然语言|NLP|计算机视觉|"
        r"推荐算法|搜索算法|语音算法|图像算法",
    ),
    (
        "data",
        r"数据开发|数据工程|大数据|数据分析|数据科学|数仓|数据仓库|"
        r"数据治理|数据平台|BI(?:工程|开发|分析)",
    ),
    (
        "backend",
        r"后端开发|后台开发|服务端|Java开发|Golang|Go开发|Python开发|"
        r"C\+\+开发|全栈(?:开发|研发)|软件开发工程师",
    ),
    (
        "frontend_client",
        r"前端(?:开发|研发)|客户端|Android|iOS|鸿蒙|小程序|Web开发|"
        r"Product Engineer",
    ),
    (
        "cloud_security_test",
        r"(?<![A-Za-z])SRE(?![A-Za-z])|运维|DevOps|云原生|云计算|"
        r"基础架构|安全(?:工程|技术|研发)|测试(?:开发|工程)|质量保障|AIOPS",
    ),
    (
        "embedded_hardware",
        r"嵌入式|固件|硬件|芯片|半导体|FPGA|IC设计|电路设计|射频|"
        r"版图|器件|系统软件",
    ),
    (
        "product_design",
        r"产品经理|产品策划|产品研发|交互设计|用户研究|UI设计|UX|解决方案",
    ),
    (
        "tech_general",
        r"软件开发|系统架构|信息技术|金融科技|研发工程师|"
        r"(?<![A-Za-z])IT(?![A-Za-z])|全栈研发",
    ),
)

JOB_FAMILY_QUOTAS: Mapping[str, Mapping[str, int]] = {
    "ai_algorithm": {"实习": 7, "校招": 7, "社招": 6},
    "data": {"实习": 6, "校招": 3, "社招": 6},
    "backend": {"实习": 7, "校招": 5, "社招": 8},
    "frontend_client": {"实习": 6, "校招": 4, "社招": 5},
    "cloud_security_test": {"实习": 5, "校招": 4, "社招": 6},
    "embedded_hardware": {"实习": 3, "校招": 5, "社招": 7},
    "product_design": {"实习": 3, "校招": 2, "社招": 5},
    "tech_general": {"实习": 3, "校招": 3, "社招": 4},
}

GRAPH_SOURCE_JOB_IDS = {
    # New role: three independent employers plus a testing-focused source.
    "bytedance_7642255268450273541",
    "ks_12953",
    "beisen_190822574",
    # Existing SRE: one 2025 baseline and three 2026 observations.
    "baidu_82c44375-c88d-4c2b-82d9-3eaefd118edc",
    "bytedance_7625971361899890997",
    "bytedance_7628143430628919557",
    "xhs_20508",
}

JOB_FAMILY_TO_FIELD = {
    "ai_algorithm": "artificial_intelligence",
    "data": "data_analytics",
    "backend": "software_development",
    "frontend_client": "software_development",
    "cloud_security_test": "it_operations_support",
    "embedded_hardware": "hardware_electronics",
    "product_design": "product_management",
    "tech_general": "software_development",
}

MATCH_SCORE_RANGES = {
    "excellent": [0.80, 1.00],
    "good": [0.60, 0.79],
    "fair": [0.40, 0.59],
    "poor": [0.00, 0.39],
}

ROLE_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"(?<![A-Za-z])SRE(?![A-Za-z])|站点可靠性", "role_sre"),
    (r"安全|攻防|渗透|风控", "role_security_engineer"),
    (r"前端|Web前端|客户端", "role_frontend_engineer"),
    (r"计算机视觉|视觉算法|图像算法|(?<![A-Za-z])CV(?![A-Za-z])", "role_cv_engineer"),
    (r"大模型|LLM|AIGC|智能体|Agent", "role_llm_app_engineer"),
    (r"机器学习|深度学习|算法", "role_ml_engineer"),
    (r"数据开发|数据工程|大数据|数仓|数据仓库", "role_data_engineer"),
    (r"Java", "role_java_backend"),
    (r"Python.*(?:后端|开发)|(?:后端|开发).*Python", "role_python_backend"),
    (r"云原生|Kubernetes|容器平台", "role_cloud_native_engineer"),
    (r"嵌入式|固件|物联网|IoT", "role_iot_embedded_engineer"),
    (r"产品经理|产品策划", "role_data_product_manager"),
)

RESPONSIBILITY_PATTERNS: tuple[tuple[str, str], ...] = (
    ("resp_backend_api", r"后端|服务端|接口|API|微服务"),
    ("resp_system_design", r"架构|系统设计|技术方案|方案设计"),
    ("resp_code_quality", r"代码质量|代码评审|Code Review|单元测试|可维护|编码规范"),
    ("resp_data_pipeline", r"数据开发|数据管道|ETL|批处理|流处理|数据平台|数据链路"),
    ("resp_data_quality", r"数据质量|数据治理|数据校验"),
    ("resp_data_modeling", r"数据建模|数仓|数据仓库|维度模型"),
    ("resp_model_training", r"模型训练|训练.*模型|算法研发|机器学习|深度学习"),
    ("resp_model_deployment", r"模型部署|模型服务|推理服务|模型工程化"),
    ("resp_model_monitoring", r"模型监控|模型效果|模型漂移"),
    ("resp_rag_system", r"RAG|检索增强|知识库"),
    ("resp_agent_workflow", r"Agent|智能体|工作流编排"),
    ("resp_llm_evaluation", r"大模型评测|模型评估|LLM.*评估|效果评测"),
    ("resp_frontend_ui", r"前端|Web|页面|UI|交互"),
    ("resp_frontend_architecture", r"前端架构|前端工程化|组件库|状态管理"),
    ("resp_web_quality", r"前端性能|Web性能|自动化测试|兼容性"),
    ("resp_cluster_operations", r"Kubernetes|K8s|容器平台|集群|发布平台"),
    ("resp_infrastructure_as_code", r"Terraform|基础设施即代码|IaC"),
    ("resp_observability", r"可观测|监控|日志|链路追踪|告警"),
    ("resp_reliability", r"可靠性|稳定性|高可用|容灾|SRE"),
    ("resp_incident_response", r"故障|事故|应急|复盘|根因"),
    ("resp_slo", r"SLO|SLA|服务等级"),
    ("resp_security_assessment", r"安全评估|风险评估|渗透测试|安全测试"),
    ("resp_vulnerability_remediation", r"漏洞|漏洞治理|漏洞修复"),
    ("resp_security_monitoring", r"安全运营|安全事件|威胁检测|入侵"),
    ("resp_firmware", r"固件|驱动|嵌入式软件"),
    ("resp_hardware_integration", r"软硬件|硬件.*调试|协议集成|板级"),
    ("resp_embedded_debugging", r"嵌入式.*调试|MCU|单片机"),
    ("resp_product_requirements", r"产品需求|需求分析|用户需求|PRD"),
    ("resp_product_roadmap", r"产品规划|路线图|Roadmap|版本规划"),
    ("resp_metric_analysis", r"指标体系|数据分析|效果分析|A/B"),
    ("resp_cv_model", r"计算机视觉|视觉算法|图像算法|CV模型"),
    ("resp_inference_optimization", r"推理优化|推理加速|TensorRT|CUDA"),
    ("resp_dataset", r"数据集|数据标注|样本治理"),
    ("resp_agent_reliability", r"智能体.*可靠|Agent.*可靠|长链路|多轮任务"),
    ("resp_guardrail", r"护栏|安全防护|风险控制|失败降级"),
    ("resp_eval_platform", r"评测平台|测试平台|自动化评测"),
)

EXTRA_SKILLS: tuple[tuple[str, str, tuple[str, ...], str], ...] = (
    ("skill_javascript", "JavaScript", ("JS",), "software_development"),
    ("skill_nosql", "NoSQL", ("NoSql", "非关系型数据库"), "digital_tools"),
    ("skill_nginx", "Nginx", (), "infrastructure_network"),
    ("skill_ansible", "Ansible", (), "infrastructure_network"),
    (
        "skill_ci_cd",
        "CI/CD",
        ("CICD", "持续集成", "持续交付", "Continuous Integration"),
        "infrastructure_network",
    ),
    ("skill_gitlab", "GitLab", ("Gitlab",), "digital_tools"),
    ("skill_jenkins", "Jenkins", (), "digital_tools"),
    ("skill_hadoop", "Hadoop", (), "data_ai"),
    ("skill_hive", "Hive", (), "data_ai"),
    ("skill_flink", "Flink", ("Apache Flink",), "data_ai"),
    ("skill_tensorflow", "TensorFlow", ("Tensor Flow",), "data_ai"),
    ("skill_sklearn", "scikit-learn", ("sklearn",), "data_ai"),
    ("skill_shell", "Shell", ("Bash", "Shell脚本"), "software_development"),
    ("skill_rdma", "RDMA", ("远程直接内存访问",), "infrastructure_network"),
    (
        "skill_distributed_systems",
        "分布式系统",
        ("Distributed Systems", "分布式架构"),
        "infrastructure_network",
    ),
    ("skill_mcp", "MCP", ("Model Context Protocol",), "data_ai"),
    ("skill_agent", "AI Agent", ("Agent", "智能体"), "data_ai"),
    ("skill_ai_coding", "AI Coding", ("AI编程",), "software_development"),
    ("skill_rust", "Rust", (), "software_development"),
    ("skill_kotlin", "Kotlin", (), "software_development"),
    ("skill_swift", "Swift", (), "software_development"),
    ("skill_dotnet", ".NET", ("ASP.NET",), "software_development"),
    ("skill_vue", "Vue.js", ("Vue", "VueJS"), "software_development"),
    ("skill_nodejs", "Node.js", ("NodeJS",), "software_development"),
    ("skill_azure", "Microsoft Azure", ("Azure",), "infrastructure_network"),
    ("skill_aws", "AWS", ("Amazon Web Services",), "infrastructure_network"),
    ("skill_elasticsearch", "Elasticsearch", ("ELK",), "digital_tools"),
    ("skill_skywalking", "SkyWalking", (), "infrastructure_network"),
    ("skill_mlops", "MLOps", ("机器学习运维",), "data_ai"),
    ("skill_r_language", "R语言", ("R Language",), "data_ai"),
    ("skill_matlab", "MATLAB", (), "data_ai"),
    ("skill_csharp", "C#", ("C Sharp",), "software_development"),
    ("skill_scrum", "Scrum", ("Agile Scrum", "敏捷开发"), "management_leadership"),
    ("skill_haskell", "Haskell", (), "software_development"),
    ("skill_scala", "Scala", (), "software_development"),
    ("skill_perl", "Perl", (), "software_development"),
    ("skill_ruby", "Ruby", (), "software_development"),
    ("skill_flutter", "Flutter", (), "software_development"),
    ("skill_html", "HTML", ("HTML5",), "software_development"),
    ("skill_css", "CSS", ("CSS3",), "software_development"),
    ("skill_ios", "iOS", ("iOS Development",), "software_development"),
    ("skill_android", "Android", ("Android Development",), "software_development"),
    ("skill_spring_framework", "Spring", ("Spring Framework",), "software_development"),
    (
        "skill_prompt_injection",
        "Prompt Injection",
        ("提示注入",),
        "cybersecurity_privacy",
    ),
    ("skill_oauth", "OAuth", (), "cybersecurity_privacy"),
    ("skill_sandbox", "沙箱隔离", ("Sandbox", "沙箱"), "cybersecurity_privacy"),
    ("skill_waf", "WAF", ("Web应用防火墙",), "cybersecurity_privacy"),
    ("skill_tool_use", "Tool Use", ("工具调用",), "data_ai"),
    ("skill_memory", "Agent Memory", ("Memory机制", "记忆管理"), "data_ai"),
    ("skill_a2a", "A2A", ("Agent2Agent",), "data_ai"),
    ("skill_react_agent", "ReAct", ("ReAct Agent",), "data_ai"),
)


def _normalize(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold().strip()
    return "".join(
        character
        for character in normalized
        if not unicodedata.category(character).startswith(("P", "Z", "C"))
    )


def _file_sha256(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _stable_hash(value: str) -> str:
    return sha256(f"{SELECTION_SALT}:{value}".encode()).hexdigest()


def _jsonl(records: Iterable[Mapping[str, Any]]) -> str:
    return "".join(
        json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n"
        for record in records
    )


def _write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _write_json(path: Path, payload: Any) -> None:
    _write_text(
        path,
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )


def _http_bytes(url: str) -> bytes:
    request = Request(url, headers={"User-Agent": "ARTIFEX-XH-202621-evaluation/1.0"})
    last_error: BaseException | None = None
    for attempt in range(1, 5):
        try:
            with urlopen(request, timeout=60) as response:  # noqa: S310 - fixed public sources
                return response.read()
        except (URLError, TimeoutError, ConnectionError, OSError) as error:
            last_error = error
            if attempt < 4:
                time.sleep(attempt)
    raise RuntimeError(f"download failed after 4 attempts: {url}") from last_error


def _download(url: str, destination: Path, *, refresh: bool = False) -> None:
    if destination.exists() and destination.stat().st_size > 0 and not refresh:
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".partial")
    temporary.write_bytes(_http_bytes(url))
    if temporary.stat().st_size == 0:
        raise ValueError(f"downloaded empty file: {url}")
    temporary.replace(destination)


def _as_text_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _classify_job(job: Mapping[str, Any]) -> str | None:
    title_and_category = f"{job.get('title') or ''}\n{job.get('category') or ''}"
    for family, pattern in JOB_FAMILY_PATTERNS:
        if re.search(pattern, title_and_category, re.IGNORECASE):
            return family
    return None


def _semantic_job_key(job: Mapping[str, Any]) -> str:
    content = "|".join(
        (
            _normalize(str(job.get("title") or "")),
            _normalize("\n".join(_as_text_list(job.get("responsibilities")))),
            _normalize("\n".join(_as_text_list(job.get("requirements")))),
        )
    )
    return sha256(content.encode()).hexdigest()


def _job_quality(job: Mapping[str, Any]) -> float:
    return (
        float(bool(job.get("applyLink")))
        + float(bool(job.get("publishDate") or job.get("updateDate")))
        + min(len(_as_text_list(job.get("responsibilities"))), 5) / 5
        + min(len(_as_text_list(job.get("requirements"))), 5) / 5
        + min(len(str(job.get("detail") or "")), 1500) / 1500
    )


@dataclass(slots=True)
class JobSelection:
    jobs: list[dict[str, Any]]
    audit: dict[str, Any]


def _select_jobs(source_path: Path) -> JobSelection:
    payload = json.loads(source_path.read_text(encoding="utf-8"))
    raw_jobs = payload.get("jobs")
    if not isinstance(raw_jobs, list):
        raise ValueError("OfferIO JSON must contain jobs[]")

    # Forced graph sources win when multiple location records share one semantic JD.
    ordered_jobs = sorted(
        (job for job in raw_jobs if isinstance(job, dict)),
        key=lambda job: str(job.get("id") or "") not in GRAPH_SOURCE_JOB_IDS,
    )
    seen_ids: set[str] = set()
    seen_semantic: set[str] = set()
    candidates: list[dict[str, Any]] = []
    rejection_counts: Counter[str] = Counter()
    for raw_job in ordered_jobs:
        job_id = str(raw_job.get("id") or "").strip()
        if not job_id:
            rejection_counts["missing_id"] += 1
            continue
        if job_id in seen_ids:
            rejection_counts["duplicate_id_record"] += 1
            continue
        seen_ids.add(job_id)
        responsibilities = _as_text_list(raw_job.get("responsibilities"))
        requirements = _as_text_list(raw_job.get("requirements"))
        if (
            not responsibilities
            or not requirements
            or len(str(raw_job.get("detail") or "")) < 100
        ):
            rejection_counts["incomplete_content"] += 1
            continue
        family = _classify_job(raw_job)
        if family is None:
            rejection_counts["outside_target_it_title"] += 1
            continue
        semantic_key = _semantic_job_key(raw_job)
        if semantic_key in seen_semantic:
            rejection_counts["semantic_duplicate"] += 1
            continue
        seen_semantic.add(semantic_key)
        job = dict(raw_job)
        job["_job_family"] = family
        job["_semantic_key"] = semantic_key
        candidates.append(job)

    selected: list[dict[str, Any]] = []
    selected_ids: set[str] = set()
    family_source_counts: Counter[tuple[str, str]] = Counter()
    source_counts: Counter[str] = Counter()

    def add(job: dict[str, Any]) -> None:
        selected.append(job)
        job_id = str(job["id"])
        selected_ids.add(job_id)
        source = str(job.get("source") or "unknown")
        family_source_counts[(str(job["_job_family"]), source)] += 1
        source_counts[source] += 1

    for job in candidates:
        if str(job["id"]) in GRAPH_SOURCE_JOB_IDS:
            add(job)

    def choose(pool: Sequence[dict[str, Any]], family: str) -> dict[str, Any]:
        return min(
            pool,
            key=lambda job: (
                family_source_counts[(family, str(job.get("source") or "unknown"))],
                source_counts[str(job.get("source") or "unknown")],
                -_job_quality(job),
                _stable_hash(str(job["id"])),
            ),
        )

    for family, type_quotas in JOB_FAMILY_QUOTAS.items():
        for job_type, target in type_quotas.items():
            current = sum(
                1
                for job in selected
                if job["_job_family"] == family and job.get("jobType") == job_type
            )
            for _ in range(max(0, target - current)):
                pool = [
                    job
                    for job in candidates
                    if str(job["id"]) not in selected_ids
                    and job["_job_family"] == family
                    and job.get("jobType") == job_type
                    and family_source_counts[
                        (family, str(job.get("source") or "unknown"))
                    ]
                    < 5
                    and source_counts[str(job.get("source") or "unknown")] < 25
                ]
                if not pool:
                    pool = [
                        job
                        for job in candidates
                        if str(job["id"]) not in selected_ids
                        and job["_job_family"] == family
                        and job.get("jobType") == job_type
                    ]
                if not pool:
                    break
                add(choose(pool, family))

        family_target = sum(type_quotas.values())
        while sum(job["_job_family"] == family for job in selected) < family_target:
            fallback_pool = [
                job
                for job in candidates
                if str(job["id"]) not in selected_ids and job["_job_family"] == family
            ]
            if not fallback_pool:
                raise ValueError(f"not enough unique OfferIO JDs for family {family}")
            add(choose(fallback_pool, family))

    expected_count = sum(sum(quota.values()) for quota in JOB_FAMILY_QUOTAS.values())
    if len(selected) != expected_count:
        raise ValueError(f"selected {len(selected)} JDs, expected {expected_count}")
    missing_forced = GRAPH_SOURCE_JOB_IDS - selected_ids
    if missing_forced:
        raise ValueError(
            f"graph source JDs were not selected: {sorted(missing_forced)}"
        )

    family_order = {name: index for index, name in enumerate(JOB_FAMILY_QUOTAS)}
    job_type_order = {"实习": 0, "校招": 1, "社招": 2}
    selected.sort(
        key=lambda job: (
            family_order[str(job["_job_family"])],
            job_type_order.get(str(job.get("jobType")), 9),
            _stable_hash(str(job["id"])),
        )
    )
    audit = {
        "source_record_count": len(raw_jobs),
        "unique_source_ids_seen": len(seen_ids),
        "eligible_unique_candidates": len(candidates),
        "rejections": dict(sorted(rejection_counts.items())),
        "selected_count": len(selected),
        "selected_unique_ids": len(selected_ids),
        "selected_unique_semantic_keys": len(
            {str(job["_semantic_key"]) for job in selected}
        ),
        "job_family_distribution": dict(
            sorted(Counter(str(job["_job_family"]) for job in selected).items())
        ),
        "job_type_distribution": dict(
            sorted(Counter(str(job.get("jobType")) for job in selected).items())
        ),
        "source_distribution": dict(
            Counter(str(job.get("source")) for job in selected).most_common()
        ),
        "company_distribution": dict(
            Counter(str(job.get("company")) for job in selected).most_common()
        ),
        "missing_publish_date_count": sum(
            not (job.get("publishDate") or job.get("updateDate")) for job in selected
        ),
        "missing_apply_link_count": sum(not job.get("applyLink") for job in selected),
        "forced_graph_source_ids": sorted(GRAPH_SOURCE_JOB_IDS),
    }
    return JobSelection(selected, audit)


class TaxonomyBuilder:
    def __init__(self, seed: Mapping[str, Any]) -> None:
        self.payload = deepcopy(seed)
        concepts = self.payload.setdefault("concepts", {})
        if not isinstance(concepts, dict):
            raise ValueError("seed taxonomy concepts must be an object")
        self._id_index: dict[str, dict[str, dict[str, Any]]] = {}
        self._alias_index: dict[str, dict[str, str]] = {}
        for kind, raw_entries in concepts.items():
            entries = raw_entries if isinstance(raw_entries, list) else []
            self._id_index[kind] = {
                str(entry["id"]): entry
                for entry in entries
                if isinstance(entry, dict) and entry.get("id")
            }
            aliases: dict[str, str] = {}
            for entry in self._id_index[kind].values():
                for alias in (
                    str(entry.get("id") or ""),
                    str(entry.get("label") or ""),
                    *[str(item) for item in entry.get("aliases", [])],
                ):
                    if alias:
                        aliases[_normalize(alias)] = str(entry["id"])
            self._alias_index[kind] = aliases

    def resolve(self, kind: str, label: str) -> str | None:
        return self._alias_index.get(kind, {}).get(_normalize(label))

    def entry(self, kind: str, concept_id: str) -> Mapping[str, Any]:
        return self._id_index[kind][concept_id]

    def add(
        self,
        kind: str,
        concept_id: str,
        label: str,
        aliases: Sequence[str] = (),
        **properties: Any,
    ) -> str:
        existing_by_label = self.resolve(kind, label)
        if existing_by_label is not None and existing_by_label != concept_id:
            return existing_by_label
        entries = self.payload["concepts"].setdefault(kind, [])
        id_index = self._id_index.setdefault(kind, {})
        alias_index = self._alias_index.setdefault(kind, {})
        entry = id_index.get(concept_id)
        if entry is None:
            entry = {"id": concept_id, "label": label, "aliases": []}
            entry.update(properties)
            entries.append(entry)
            id_index[concept_id] = entry
        existing_aliases = {str(item) for item in entry.get("aliases", [])}
        for alias in aliases:
            if not alias or alias == label:
                continue
            normalized = _normalize(alias)
            owner = alias_index.get(normalized)
            if owner is None or owner == concept_id:
                existing_aliases.add(alias)
                alias_index[normalized] = concept_id
        entry["aliases"] = sorted(existing_aliases)
        alias_index[_normalize(label)] = concept_id
        alias_index[_normalize(concept_id)] = concept_id
        return concept_id

    def concept_for_label(
        self,
        kind: str,
        label: str,
        prefix: str,
        **properties: Any,
    ) -> str:
        existing = self.resolve(kind, label)
        if existing is not None:
            return existing
        concept_id = f"{prefix}_{sha256(_normalize(label).encode()).hexdigest()[:12]}"
        return self.add(kind, concept_id, label, **properties)

    def skill_patterns(self) -> list[tuple[str, re.Pattern[str]]]:
        patterns: list[tuple[str, re.Pattern[str]]] = []
        for entry in self.payload["concepts"].get("skill", []):
            concept_id = str(entry["id"])
            aliases = {
                str(entry.get("label") or ""),
                *[str(item) for item in entry.get("aliases", [])],
            }
            for alias in sorted(
                (item for item in aliases if item), key=len, reverse=True
            ):
                escaped = re.escape(alias)
                if re.search(r"[A-Za-z0-9]", alias):
                    escaped = rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])"
                patterns.append((concept_id, re.compile(escaped, re.IGNORECASE)))
        return patterns


def _extend_taxonomy(taxonomy: TaxonomyBuilder) -> None:
    taxonomy.add(
        "education",
        "degree_other",
        "其他或未明确学历",
        ("Other", "High School", "Secondary School"),
    )
    taxonomy.add(
        "education",
        "degree_associate",
        "大专",
        ("Associate Degree", "Diploma", "Vocational Diploma"),
    )
    taxonomy.add(
        "education",
        "degree_bachelor",
        "本科",
        ("Bachelor", "Bachelor Degree", "Bachelor of Science", "Bachelor of Arts"),
    )
    taxonomy.add(
        "education",
        "degree_master",
        "硕士",
        ("Master", "Master Degree", "Master of Science", "Master of Arts", "MBA"),
    )
    taxonomy.add(
        "education",
        "degree_doctor",
        "博士",
        ("Doctorate", "Doctoral Degree", "PhD", "Ph.D."),
    )
    for concept_id, label, aliases, category in EXTRA_SKILLS:
        taxonomy.add(
            "skill",
            concept_id,
            label,
            aliases,
            category=category,
        )


def _extract_skills(
    text: str,
    patterns: Sequence[tuple[str, re.Pattern[str]]],
) -> list[str]:
    result: list[str] = []
    for concept_id, pattern in patterns:
        if concept_id not in result and pattern.search(text):
            result.append(concept_id)
    return result


def _job_role_id(job: Mapping[str, Any], taxonomy: TaxonomyBuilder) -> str:
    title = str(job.get("title") or "").strip()
    for pattern, concept_id in ROLE_PATTERNS:
        if not re.search(pattern, title, re.IGNORECASE):
            continue
        entry = taxonomy.entry("role", concept_id)
        return taxonomy.add(
            "role",
            concept_id,
            str(entry["label"]),
            (*[str(item) for item in entry.get("aliases", [])], title),
        )
    return taxonomy.concept_for_label("role", title, "role_offerio")


def _extract_responsibilities(
    segments: Sequence[Mapping[str, Any]],
) -> tuple[list[str], dict[str, list[str]]]:
    responsibility_ids: list[str] = []
    evidence: dict[str, list[str]] = {}
    for segment in segments:
        if segment.get("segment_type") != "responsibility":
            continue
        text = str(segment.get("text") or "")
        segment_id = str(segment.get("segment_id") or "")
        for concept_id, pattern in RESPONSIBILITY_PATTERNS:
            if not re.search(pattern, text, re.IGNORECASE):
                continue
            if concept_id not in responsibility_ids:
                responsibility_ids.append(concept_id)
            if segment_id and segment_id not in evidence.setdefault(concept_id, []):
                evidence[concept_id].append(segment_id)
    return responsibility_ids, evidence


def _job_level(job: Mapping[str, Any]) -> str:
    job_type = str(job.get("jobType") or "")
    title = str(job.get("title") or "")
    if job_type == "实习":
        return "intern"
    if re.search(r"专家|首席|总监|主任|Staff|Principal", title, re.IGNORECASE):
        return "expert"
    if re.search(r"高级|资深|Senior", title, re.IGNORECASE):
        return "senior"
    if re.search(r"中级|Intermediate", title, re.IGNORECASE):
        return "intermediate"
    return "junior" if job_type == "校招" else "intermediate"


def _job_scenarios(job: Mapping[str, Any], taxonomy: TaxonomyBuilder) -> list[str]:
    text = "\n".join(
        (
            str(job.get("title") or ""),
            str(job.get("detail") or ""),
        )
    )
    mappings = (
        (r"医疗|健康", "scenario_healthcare_ai", "医疗与健康AI"),
        (r"电商|交易|营销|广告", "scenario_ecommerce_ads", "电商与广告"),
        (r"芯片|半导体|DRAM|SOC", "scenario_semiconductor", "半导体研发与制造"),
        (r"大模型|LLM|Agent|智能体", "scenario_agent_production", "生产级AI智能体"),
        (
            r"云原生|Kubernetes|SRE|运维",
            "scenario_cloud_operations",
            "云平台与可靠性工程",
        ),
        (r"金融|银行|支付", "scenario_fintech_transaction", "金融交易系统"),
        (r"推荐|搜索|内容", "scenario_content_recommendation", "内容搜索与推荐"),
    )
    result: list[str] = []
    for pattern, concept_id, label in mappings:
        if re.search(pattern, text, re.IGNORECASE):
            resolved = taxonomy.add("scenario", concept_id, label)
            if resolved not in result:
                result.append(resolved)
    return result


def _job_segments(case_id: str, job: Mapping[str, Any]) -> list[dict[str, Any]]:
    segments: list[dict[str, Any]] = [
        {
            "segment_id": f"{case_id}_title",
            "segment_type": "title",
            "text": str(job.get("title") or ""),
        }
    ]
    for field, prefix in (
        ("responsibilities", "responsibility"),
        ("requirements", "requirement"),
        ("highlights", "highlight"),
        ("departmentIntro", "department"),
    ):
        for index, text in enumerate(_as_text_list(job.get(field)), 1):
            segments.append(
                {
                    "segment_id": f"{case_id}_{prefix}_{index:02d}",
                    "segment_type": prefix,
                    "text": text,
                }
            )
    return segments


def _prepare_job_cases(
    jobs: Sequence[Mapping[str, Any]],
    taxonomy: TaxonomyBuilder,
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    dict[str, str],
]:
    inputs: list[dict[str, Any]] = []
    expected_records: list[dict[str, Any]] = []
    offerio_to_case: dict[str, str] = {}
    skill_patterns = taxonomy.skill_patterns()
    preferred_marker = re.compile(r"加分|优先|preferred|nice.to.have", re.IGNORECASE)
    for index, job in enumerate(jobs, 1):
        case_id = f"jd_{index:03d}"
        offerio_id = str(job["id"])
        offerio_to_case[offerio_id] = case_id
        title = str(job.get("title") or "")
        role_id = _job_role_id(job, taxonomy)
        segments = _job_segments(case_id, job)
        raw_text = str(job.get("detail") or "").strip() or "\n".join(
            segment["text"] for segment in segments
        )
        inputs.append(
            {
                "case_id": case_id,
                "dataset_split": "acceptance_workbench",
                "source": {
                    "dataset": "offerio_work",
                    "source_record_id": offerio_id,
                    "source_code": job.get("source"),
                    "company": job.get("company"),
                    "apply_url": job.get("applyLink"),
                    "published_at": job.get("publishDate") or None,
                    "updated_at": job.get("updateDate") or None,
                    "license": "source_terms_not_asserted",
                    "redistribution": "internal_evaluation_only",
                },
                "job_family": job["_job_family"],
                "job_type": job.get("jobType"),
                "title": title,
                "company": job.get("company"),
                "department": job.get("department"),
                "location": job.get("location"),
                "category": job.get("category"),
                "salary": job.get("salary"),
                "raw_text": raw_text,
                "raw_text_sha256": sha256(raw_text.encode()).hexdigest(),
                "segments": segments,
                "challenge_tags": [
                    tag
                    for tag, condition in (
                        ("generic_title", len(title) < 8),
                        ("long_document", len(raw_text) > 1200),
                        ("bilingual", bool(re.search(r"[A-Za-z]{3}", raw_text))),
                        ("structured_lists", len(segments) >= 8),
                        ("missing_publish_date", not bool(job.get("publishDate"))),
                    )
                    if condition
                ],
            }
        )

        required: list[str] = []
        preferred: list[str] = []
        evidence: dict[str, list[str]] = {
            "normalized_title": [f"{case_id}_title"],
            "field": [f"{case_id}_title"],
            "level": [f"{case_id}_title"],
        }
        responsibility_ids, responsibility_evidence = _extract_responsibilities(
            segments
        )
        evidence.update(responsibility_evidence)
        preferred_mode = False
        for segment in segments:
            if segment["segment_type"] != "requirement":
                continue
            segment_text = str(segment["text"])
            if re.fullmatch(r"\s*(加分项|优先条件)\s*[:：]?\s*", segment_text):
                preferred_mode = True
                continue
            skill_ids = _extract_skills(segment_text, skill_patterns)
            target = (
                preferred
                if preferred_mode or preferred_marker.search(segment_text)
                else required
            )
            for skill_id in skill_ids:
                if skill_id not in target:
                    target.append(skill_id)
                evidence.setdefault(skill_id, []).append(str(segment["segment_id"]))
        scenarios = _job_scenarios(job, taxonomy)
        scenario_segments = [
            str(segment["segment_id"])
            for segment in segments
            if segment["segment_type"] in {"title", "responsibility"}
        ]
        for scenario in scenarios:
            evidence[scenario] = scenario_segments
        oracle_record = {
            "case_id": case_id,
            "expected": {
                "normalized_title_id": role_id,
                "field": JOB_FAMILY_TO_FIELD[str(job["_job_family"])],
                "level": _job_level(job),
                "responsibility_ids": responsibility_ids,
                "required_skill_ids": required,
                "preferred_skill_ids": [
                    skill for skill in preferred if skill not in required
                ],
                "application_scenario_ids": scenarios,
                "evidence": evidence,
            },
            "annotation": {
                "status": "deterministic_machine_oracle",
                "reference_ready": True,
                "oracle_version": "offerio-jd-deterministic-oracle/1.0.0",
                "limitations": [
                    "仅评估冻结taxonomy覆盖的职责、技能和场景",
                    "并列任选条件按显式必备或加分段落归类，不推断隐含替代关系",
                    "该机器参考衡量规则一致性，不代表独立人工语义真值",
                ],
            },
        }
        expected_records.append(oracle_record)
    return inputs, expected_records, offerio_to_case


def _fetch_hf_rows(source_dir: Path, *, refresh: bool) -> list[dict[str, Any]]:
    source_dir.mkdir(parents=True, exist_ok=True)
    _download(
        f"{HF_BASE_URL}/raw/{HF_REVISION}/README.md",
        source_dir / "DATASET_CARD.md",
        refresh=refresh,
    )
    _download(
        f"{HF_BASE_URL}/raw/{HF_REVISION}/DATASHEET.md",
        source_dir / "DATASHEET.md",
        refresh=refresh,
    )
    _download(
        f"https://huggingface.co/api/datasets/{HF_DATASET}",
        source_dir / "repository_metadata.json",
        refresh=refresh,
    )
    specifications = (("test", 75), ("validation", 25))
    rows: list[dict[str, Any]] = []
    for split, length in specifications:
        cache = source_dir / f"{split}_rows_000_{length - 1:03d}.json"
        url = (
            f"{HF_ROWS_URL}?dataset=sukhrobnurali%2Fresume-parsing-vision"
            f"&config=default&split={split}&offset=0&length={length}"
        )
        _download(url, cache, refresh=refresh)
        payload = json.loads(cache.read_text(encoding="utf-8"))
        split_rows = payload.get("rows")
        if not isinstance(split_rows, list) or len(split_rows) != length:
            raise ValueError(
                f"HF {split} returned {len(split_rows or [])}, expected {length}"
            )
        rows.extend(
            row["row"]
            for row in split_rows
            if isinstance(row, dict) and isinstance(row.get("row"), dict)
        )
    if len(rows) != 100 or len({str(row["sample_id"]) for row in rows}) != 100:
        raise ValueError("HF resume selection must contain 100 unique samples")
    return rows


def _download_resume_images(
    rows: Sequence[Mapping[str, Any]],
    output_dir: Path,
    *,
    workers: int,
) -> dict[tuple[str, int], dict[str, Any]]:
    assets_root = output_dir / "inputs" / "resume_assets"
    tasks: list[tuple[str, int, str, Path]] = []
    for row in rows:
        sample_id = str(row["sample_id"])
        images = row.get("images") if isinstance(row.get("images"), list) else []
        for page_index, image in enumerate(images, 1):
            if not isinstance(image, Mapping) or not image.get("src"):
                raise ValueError(f"{sample_id} page {page_index} has no image URL")
            destination = assets_root / sample_id / f"page_{page_index:02d}.jpg"
            tasks.append((sample_id, page_index, str(image["src"]), destination))

    def download_one(task: tuple[str, int, str, Path]) -> tuple[str, int, Path]:
        sample_id, page_index, url, destination = task
        _download(url, destination)
        return sample_id, page_index, destination

    completed: dict[tuple[str, int], dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=max(1, workers)) as executor:
        futures = {executor.submit(download_one, task): task for task in tasks}
        for future in as_completed(futures):
            sample_id, page_index, destination = future.result()
            completed[(sample_id, page_index)] = {
                "path": destination.relative_to(output_dir).as_posix(),
                "sha256": _file_sha256(destination),
                "bytes": destination.stat().st_size,
            }
    if len(completed) != len(tasks):
        raise ValueError(
            f"downloaded {len(completed)} resume pages, expected {len(tasks)}"
        )
    return completed


def _resume_segments(case_id: str, resume_text: str) -> list[dict[str, str]]:
    return [
        {
            "segment_id": f"{case_id}_line_{index:03d}",
            "segment_type": "line",
            "text": line.strip(),
        }
        for index, line in enumerate(resume_text.splitlines(), 1)
        if line.strip()
    ]


def _highest_education_id(educations: Any) -> str:
    ranks = {
        "degree_other": 0,
        "degree_associate": 1,
        "degree_bachelor": 2,
        "degree_master": 3,
        "degree_doctor": 4,
    }
    detected: list[str] = []
    for education in educations if isinstance(educations, list) else []:
        if not isinstance(education, Mapping):
            continue
        degree = str(education.get("degree") or "")
        if re.search(r"doctor|ph\.?d", degree, re.IGNORECASE):
            detected.append("degree_doctor")
        elif re.search(r"master|mba", degree, re.IGNORECASE):
            detected.append("degree_master")
        elif re.search(r"bachelor|b\.?s\.?|b\.?a\.?", degree, re.IGNORECASE):
            detected.append("degree_bachelor")
        elif re.search(r"associate|diploma|college", degree, re.IGNORECASE):
            detected.append("degree_associate")
        else:
            detected.append("degree_other")
    return max(detected, key=lambda item: ranks[item], default="degree_other")


def _find_evidence(
    label: str,
    aliases: Sequence[str],
    segments: Sequence[Mapping[str, str]],
) -> list[str]:
    needles = [_normalize(item) for item in (label, *aliases) if item]
    return [
        str(segment["segment_id"])
        for segment in segments
        if any(
            needle and needle in _normalize(str(segment["text"])) for needle in needles
        )
    ]


def _prepare_resume_cases(
    rows: Sequence[Mapping[str, Any]],
    taxonomy: TaxonomyBuilder,
    image_assets: Mapping[tuple[str, int], Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, dict[str, Any]]]:
    inputs: list[dict[str, Any]] = []
    expected_records: list[dict[str, Any]] = []
    expected_by_case: dict[str, dict[str, Any]] = {}
    base_skill_patterns = taxonomy.skill_patterns()
    for index, row in enumerate(rows, 1):
        case_id = f"resume_{index:03d}"
        sample_id = str(row["sample_id"])
        ground_truth = json.loads(str(row["ground_truth"]))
        resume_text = str(row.get("resume_text") or "")
        segments = _resume_segments(case_id, resume_text)

        skill_ids: list[str] = []
        evidence: dict[str, list[str]] = {}
        for skill in ground_truth.get("skills", []):
            if not isinstance(skill, Mapping) or not skill.get("skill_name"):
                continue
            label = str(skill["skill_name"])
            exact = taxonomy.resolve("skill", label)
            resolved_skill_ids = (
                [exact]
                if exact is not None
                else _extract_skills(label, base_skill_patterns)
            )
            if not resolved_skill_ids:
                resolved_skill_ids = [
                    taxonomy.concept_for_label(
                        "skill",
                        label,
                        "skill_hf",
                        category="source_defined",
                    )
                ]
            for skill_id in resolved_skill_ids:
                if skill_id not in skill_ids:
                    skill_ids.append(skill_id)
                entry = taxonomy.entry("skill", skill_id)
                found = _find_evidence(label, entry.get("aliases", []), segments)
                if found:
                    evidence[skill_id] = found

        work_role_ids: list[str] = []
        for experience in ground_truth.get("experiences", []):
            if not isinstance(experience, Mapping) or not experience.get("job"):
                continue
            role_id = taxonomy.concept_for_label(
                "role", str(experience["job"]), "role_hf"
            )
            if role_id not in work_role_ids:
                work_role_ids.append(role_id)
        taxonomy.concept_for_label(
            "role", str(ground_truth.get("desired_position") or "Unknown"), "role_hf"
        )

        project_ids: list[str] = []
        for project in ground_truth.get("projects", []):
            if not isinstance(project, Mapping) or not project.get("title"):
                continue
            project_id = taxonomy.concept_for_label(
                "project", str(project["title"]), "project_hf"
            )
            if project_id not in project_ids:
                project_ids.append(project_id)

        page_assets = [
            {
                "page": page_index,
                **dict(image_assets[(sample_id, page_index)]),
                "height": image.get("height"),
                "width": image.get("width"),
            }
            for page_index, image in enumerate(row.get("images", []), 1)
        ]
        inputs.append(
            {
                "case_id": case_id,
                "dataset_split": "acceptance",
                "source": {
                    "dataset": HF_DATASET,
                    "revision": HF_REVISION,
                    "sample_id": sample_id,
                    "original_split": row.get("split"),
                    "license": "CC-BY-4.0",
                    "source_url": HF_BASE_URL,
                },
                "privacy": "fully_synthetic_no_real_personal_data",
                "mime_type": "image/jpeg",
                "page_assets": page_assets,
                "raw_text_baseline": resume_text,
                "segments": segments,
                "metadata": {
                    "desired_position": row.get("desired_position"),
                    "years_experience": row.get("years_experience"),
                    "num_pages": row.get("num_pages"),
                    "template_id": row.get("template_id"),
                    "theme_id": row.get("theme_id"),
                    "languages": row.get("languages"),
                },
                "challenge_tags": [
                    f"pages_{row.get('num_pages')}",
                    f"layout_{row.get('template_id')}",
                    f"theme_{row.get('theme_id')}",
                    "vision_document",
                    "english_resume",
                ],
            }
        )
        years = float(ground_truth.get("job_experience") or 0)
        expected = {
            "case_id": case_id,
            "expected": {
                "highest_education_id": _highest_education_id(
                    ground_truth.get("educations")
                ),
                "work_experience_years_range": [
                    round(max(0.0, years - 0.25), 2),
                    round(years + 0.25, 2),
                ],
                "work_role_ids": work_role_ids,
                "project_ids": project_ids,
                "skill_ids": skill_ids,
                "evidence": evidence,
            },
            "annotation": {
                "status": "public_dataset_canonical_reference",
                "reference_source": "structured-first canonical JSON",
                "license": "CC-BY-4.0",
                "synthetic": True,
                "reference_ready": True,
            },
        }
        expected_records.append(expected)
        expected_by_case[case_id] = expected
    return inputs, expected_records, expected_by_case


def _matching_oracle_band(coverage: float) -> str:
    """Map explicit frozen skill coverage to a deterministic match class."""

    if coverage >= 0.75:
        return "excellent"
    if coverage >= 0.50:
        return "good"
    if coverage >= 0.25:
        return "fair"
    return "poor"


def _prepare_matching_cases(
    jd_inputs: Sequence[Mapping[str, Any]],
    jd_expected: Sequence[Mapping[str, Any]],
    resume_expected: Sequence[Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    jd_by_case = {str(record["case_id"]): record for record in jd_inputs}
    candidates: dict[str, list[dict[str, Any]]] = {
        level: [] for level in MATCH_SCORE_RANGES
    }
    for jd in jd_expected:
        case_id = str(jd["case_id"])
        expected = jd["expected"]
        anchors = list(expected.get("required_skill_ids", []))
        if len(anchors) < 4:
            anchors.extend(
                skill
                for skill in expected.get("preferred_skill_ids", [])
                if skill not in anchors
            )
        anchors = anchors[:4]
        if len(anchors) != 4:
            continue
        anchor_set = set(anchors)
        for resume in resume_expected:
            resume_case_id = str(resume["case_id"])
            candidate_skills = set(resume["expected"].get("skill_ids", []))
            matched = sorted(anchor_set & candidate_skills)
            missing = sorted(anchor_set - candidate_skills)
            coverage = len(matched) / len(anchors)
            level = _matching_oracle_band(coverage)
            candidates[level].append(
                {
                    "job_case_id": case_id,
                    "resume_case_id": resume_case_id,
                    "anchor_skill_ids": anchors,
                    "matched_skill_ids": matched,
                    "missing_skill_ids": missing,
                    "coverage": coverage,
                    "job_family": jd_by_case[case_id]["job_family"],
                }
            )

    chosen: list[dict[str, Any]] = []
    used_resumes: set[str] = set()
    job_counts: Counter[str] = Counter()
    family_counts: Counter[tuple[str, str]] = Counter()
    for level in ("excellent", "good", "fair", "poor"):
        for _ in range(25):
            pool = [
                candidate
                for candidate in candidates[level]
                if candidate["resume_case_id"] not in used_resumes
                and job_counts[candidate["job_case_id"]] < 3
            ]
            if not pool:
                pool = [
                    candidate
                    for candidate in candidates[level]
                    if candidate["resume_case_id"] not in used_resumes
                ]
            if not pool:
                raise ValueError(f"cannot form 25 unique-resume pairs for {level}")
            candidate = min(
                pool,
                key=lambda item: (
                    job_counts[item["job_case_id"]],
                    family_counts[(level, item["job_family"])],
                    _stable_hash(
                        f"{level}:{item['job_case_id']}:{item['resume_case_id']}"
                    ),
                ),
            )
            chosen.append({"match_level": level, **candidate})
            used_resumes.add(str(candidate["resume_case_id"]))
            job_counts[str(candidate["job_case_id"])] += 1
            family_counts[(level, str(candidate["job_family"]))] += 1

    if len(chosen) != 100 or len(used_resumes) != 100:
        raise ValueError("matching workbench must use 100 unique resumes exactly once")

    inputs: list[dict[str, Any]] = []
    expected_records: list[dict[str, Any]] = []
    for index, candidate in enumerate(chosen, 1):
        case_id = f"match_{index:03d}"
        level = str(candidate["match_level"])
        inputs.append(
            {
                "case_id": case_id,
                "job_case_id": candidate["job_case_id"],
                "resume_case_id": candidate["resume_case_id"],
                "target_job": {
                    "anchor_skill_ids": candidate["anchor_skill_ids"],
                    "job_family": candidate["job_family"],
                },
                "candidate": {
                    "evidence_policy": "only_explicit_resume_evidence",
                },
                "rubric_version": "matching-automatic-oracle/1.0.0",
                "pair_selection": {
                    "method": "balanced_explicit_skill_coverage_oracle_band",
                    "oracle_band_boundaries": {
                        "excellent": "3-4 of 4 explicit skill anchors",
                        "good": "2 of 4 explicit skill anchors",
                        "fair": "1 of 4 explicit skill anchors",
                        "poor": "0 of 4 explicit skill anchors",
                    },
                },
            }
        )
        expected_records.append(
            {
                "case_id": case_id,
                "expected": {
                    "match_level": level,
                    "overall_score_range": MATCH_SCORE_RANGES[level],
                    "matched_skill_ids": candidate["matched_skill_ids"],
                    "missing_skill_ids": candidate["missing_skill_ids"],
                },
                "annotation": {
                    "status": "deterministic_machine_oracle",
                    "oracle_version": "explicit-skill-coverage/1.0.0",
                    "explicit_skill_coverage": candidate["coverage"],
                    "reference_ready": True,
                    "limitations": [
                        "只计算四个显式技能锚点，不推断技能迁移关系",
                        "不推断行业、资历、项目深度与证据强度",
                        "该分数衡量规则一致性，不代表招聘决策有效性",
                    ],
                },
            }
        )
    return inputs, expected_records


def _xlsx_rows(path: Path) -> list[list[Any]]:
    namespace = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with ZipFile(path) as archive:
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            for item in root.findall(f"{namespace}si"):
                shared_strings.append(
                    "".join(node.text or "" for node in item.iter(f"{namespace}t"))
                )
        sheet = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
    rows: list[list[Any]] = []
    for row in sheet.iter(f"{namespace}row"):
        values: dict[int, Any] = {}
        for cell in row.findall(f"{namespace}c"):
            reference = str(cell.attrib.get("r") or "A1")
            column_letters = re.match(r"[A-Z]+", reference)
            if column_letters is None:
                continue
            column = 0
            for character in column_letters.group(0):
                column = column * 26 + ord(character) - ord("A") + 1
            column -= 1
            raw_value = cell.find(f"{namespace}v")
            value: Any = raw_value.text if raw_value is not None else ""
            if cell.attrib.get("t") == "s" and value != "":
                value = shared_strings[int(value)]
            elif cell.attrib.get("t") != "str" and value != "":
                try:
                    number = float(value)
                    value = int(number) if number.is_integer() else number
                except ValueError:
                    pass
            values[column] = value
        rows.append(
            [values.get(index, "") for index in range(max(values, default=-1) + 1)]
        )
    return rows


def _profile_career_corpus(path: Path) -> dict[str, Any]:
    if _file_sha256(path) != CAREER_CORPUS_FILE_SHA256:
        raise ValueError("CareerCorpus.xlsx SHA-256 does not match Mendeley metadata")
    rows = _xlsx_rows(path)
    if not rows:
        raise ValueError("CareerCorpus workbook is empty")
    headers = [str(item) for item in rows[0]]
    records = [
        dict(zip(headers, row, strict=False))
        for row in rows[1:]
        if row and row[0] not in (None, "")
    ]
    annotator_1 = [float(record["Annotator-1"]) for record in records]
    annotator_2 = [float(record["Annotator-2"]) for record in records]
    mean_1 = statistics.fmean(annotator_1)
    mean_2 = statistics.fmean(annotator_2)
    covariance = statistics.fmean(
        (left - mean_1) * (right - mean_2)
        for left, right in zip(annotator_1, annotator_2, strict=True)
    )
    denominator = math.sqrt(
        statistics.fmean((value - mean_1) ** 2 for value in annotator_1)
        * statistics.fmean((value - mean_2) ** 2 for value in annotator_2)
    )
    ids = [str(record["ID"]) for record in records]
    return {
        "source_url": CAREER_CORPUS_URL,
        "doi": CAREER_CORPUS_DOI,
        "license": "CC-BY-4.0",
        "file_sha256": _file_sha256(path),
        "row_count": len(records),
        "column_count": len(headers),
        "columns": headers,
        "null_cell_count": sum(
            value in (None, "") for record in records for value in record.values()
        ),
        "unique_id_count": len(set(ids)),
        "duplicate_id_count": len(ids) - len(set(ids)),
        "domain_distribution": dict(
            Counter(str(record["Domain"]) for record in records).most_common()
        ),
        "job_type_distribution": dict(
            Counter(str(record["Job_type"]) for record in records).most_common()
        ),
        "annotator_pearson": round(covariance / denominator, 6),
        "annotator_mae": round(
            statistics.fmean(
                abs(left - right)
                for left, right in zip(annotator_1, annotator_2, strict=True)
            ),
            6,
        ),
        "metric_use": "real_text_robustness_only",
        "not_valid_for": "automatic resume field extraction gold",
    }


def _graph_source(
    offerio_id: str,
    jobs_by_id: Mapping[str, Mapping[str, Any]],
    offerio_to_case: Mapping[str, str],
) -> dict[str, Any]:
    job = jobs_by_id[offerio_id]
    return {
        "source_record_id": offerio_id,
        "jd_case_id": offerio_to_case[offerio_id],
        "company": job.get("company"),
        "source_code": job.get("source"),
        "title": job.get("title"),
        "published_at": job.get("publishDate") or None,
        "apply_url": job.get("applyLink"),
        "input_ref": f"inputs/jd_cases.jsonl#{offerio_to_case[offerio_id]}",
    }


def _role_graph_cases(
    selected_jobs: Sequence[Mapping[str, Any]],
    offerio_to_case: Mapping[str, str],
) -> dict[str, Any]:
    jobs_by_id = {str(job["id"]): job for job in selected_jobs}
    new_sources = [
        "bytedance_7642255268450273541",
        "ks_12953",
        "beisen_190822574",
    ]
    existing_sources = [
        "baidu_82c44375-c88d-4c2b-82d9-3eaefd118edc",
        "bytedance_7625971361899890997",
        "bytedance_7628143430628919557",
        "xhs_20508",
    ]
    return {
        "schema_version": "role-graph-acceptance-cases/1.2.0",
        "cases": [
            {
                "case_id": "graph_new_ai_agent_security_reliability",
                "case_type": "new_role",
                "input": {
                    "candidate_role_name": "AI智能体安全与可靠性工程师",
                    "sources": [
                        _graph_source(source, jobs_by_id, offerio_to_case)
                        for source in new_sources
                    ],
                    "gate": {
                        "minimum_independent_companies": 3,
                        "minimum_sources_per_core_capability": 2,
                        "decision_mode": "deterministic_evidence_gate",
                    },
                },
                "expected_output": {
                    "status": "accepted_by_automatic_gate",
                    "role": {
                        "role_id": "role_ai_agent_security_reliability",
                        "label": "AI智能体安全与可靠性工程师",
                        "field": "artificial_intelligence",
                    },
                    "responsibilities": [
                        {
                            "id": "resp_agent_production_reliability",
                            "label": "建设可观测、可维护的生产级智能体链路",
                            "evidence_source_ids": [new_sources[0], new_sources[2]],
                        },
                        {
                            "id": "resp_agent_testing_evaluation",
                            "label": "建设智能体测试、评测与质量反馈闭环",
                            "evidence_source_ids": [new_sources[0], new_sources[1]],
                        },
                        {
                            "id": "resp_agent_runtime_security",
                            "label": "设计运行时安全防护、审计和降级机制",
                            "evidence_source_ids": [new_sources[0], new_sources[2]],
                        },
                    ],
                    "skills": [
                        {
                            "id": "skill_agent",
                            "label": "AI Agent",
                            "requirement_type": "required",
                            "evidence_source_ids": new_sources,
                        },
                        {
                            "id": "skill_agent_evaluation",
                            "label": "智能体评测",
                            "requirement_type": "required",
                            "evidence_source_ids": [new_sources[0], new_sources[1]],
                        },
                        {
                            "id": "skill_ai_guardrails",
                            "label": "AI安全护栏",
                            "requirement_type": "required",
                            "evidence_source_ids": [new_sources[0], new_sources[2]],
                        },
                        {
                            "id": "skill_agent_observability_audit",
                            "label": "智能体可观测性与审计",
                            "requirement_type": "preferred",
                            "evidence_source_ids": [new_sources[0], new_sources[2]],
                        },
                    ],
                    "application_scenarios": [
                        "医疗AI生产系统",
                        "跨端测试智能体",
                        "智能体安全防护平台",
                    ],
                    "graph": {
                        "nodes": [
                            {"id": "role_ai_agent_security_reliability", "type": "job"},
                            {"id": "skill_agent", "type": "skill"},
                            {"id": "skill_agent_evaluation", "type": "skill"},
                            {"id": "skill_ai_guardrails", "type": "skill"},
                            {"id": "skill_agent_observability_audit", "type": "skill"},
                        ],
                        "edges": [
                            {
                                "source": "role_ai_agent_security_reliability",
                                "target": skill["id"],
                                "type": "REQUIRES"
                                if skill["requirement_type"] == "required"
                                else "PREFERS",
                                "evidence_source_ids": skill["evidence_source_ids"],
                            }
                            for skill in [
                                {
                                    "id": "skill_agent",
                                    "requirement_type": "required",
                                    "evidence_source_ids": new_sources,
                                },
                                {
                                    "id": "skill_agent_evaluation",
                                    "requirement_type": "required",
                                    "evidence_source_ids": [
                                        new_sources[0],
                                        new_sources[1],
                                    ],
                                },
                                {
                                    "id": "skill_ai_guardrails",
                                    "requirement_type": "required",
                                    "evidence_source_ids": [
                                        new_sources[0],
                                        new_sources[2],
                                    ],
                                },
                                {
                                    "id": "skill_agent_observability_audit",
                                    "requirement_type": "preferred",
                                    "evidence_source_ids": [
                                        new_sources[0],
                                        new_sources[2],
                                    ],
                                },
                            ]
                        ],
                    },
                    "publication_decision": "accept_for_automatic_test",
                },
            },
            {
                "case_id": "graph_existing_sre_ai_infrastructure_evolution",
                "case_type": "existing_role_evolution",
                "input": {
                    "existing_role_name": "SRE工程师",
                    "baseline_window": "2025",
                    "current_window": "2026",
                    "sources": [
                        _graph_source(source, jobs_by_id, offerio_to_case)
                        for source in existing_sources
                    ],
                    "gate": {
                        "minimum_independent_sources_per_window": 2,
                        "minimum_sample_size_per_window": 5,
                    },
                },
                "expected_output": {
                    "status": "insufficient_baseline_evidence",
                    "before": {
                        "source_ids": [existing_sources[0]],
                        "skills": [
                            "skill_linux",
                            "skill_python",
                            "skill_go",
                            "skill_c",
                            "skill_docker",
                            "skill_distributed_systems",
                        ],
                        "focus": ["在线服务可靠性", "容量与流量管理", "故障分析"],
                    },
                    "after": {
                        "source_ids": existing_sources[1:],
                        "retained_skills": ["skill_linux", "skill_python", "skill_go"],
                        "candidate_added_skills": [
                            "skill_kubernetes",
                            "skill_rdma",
                            "skill_llm",
                            "skill_agent",
                            "skill_prometheus",
                            "skill_opentelemetry",
                        ],
                        "candidate_new_focus": [
                            "生成式AI训推系统稳定性",
                            "异构算力与高速网络",
                            "Agentic AIOps根因分析和故障自愈",
                        ],
                    },
                    "changes": [
                        {"type": "retained", "capability": "Linux与自动化编程"},
                        {"type": "candidate_added", "capability": "Kubernetes与RDMA"},
                        {"type": "candidate_added", "capability": "LLM/Agentic AIOps"},
                        {
                            "type": "candidate_added",
                            "capability": "Prometheus/OpenTelemetry可观测性",
                        },
                    ],
                    "graph": {
                        "role_node": {"id": "role_sre", "type": "job"},
                        "version": "2026-candidate",
                        "edge_policy": "each edge keeps source IDs and temporal window",
                    },
                    "gate_result": {
                        "baseline_sample_count": 1,
                        "baseline_independent_companies": 1,
                        "current_sample_count": 3,
                        "current_independent_companies": 2,
                        "passed": False,
                    },
                    "publication_decision": "no_publish",
                    "reason": "真实OfferIO样本的2025基准窗只有一个独立来源，不能据此宣称市场趋势",
                },
            },
        ],
    }


def _file_manifest(
    output_dir: Path, relative_paths: Sequence[str]
) -> list[dict[str, Any]]:
    return [
        {
            "path": relative_path,
            "sha256": _file_sha256(output_dir / relative_path),
            "bytes": (output_dir / relative_path).stat().st_size,
        }
        for relative_path in relative_paths
    ]


OBSOLETE_WORKBENCH_PATHS = (
    "silver/jd_preannotations.jsonl",
    "silver/matching_preannotations.jsonl",
    "annotations/jd_double_review_queue.jsonl",
    "annotations/matching_double_review_queue.jsonl",
    "annotations/annotation_protocol.json",
    "annotations/adjudicated_aliases.template.json",
)


def _remove_obsolete_workbench_artifacts(output_dir: Path) -> None:
    for relative_path in OBSOLETE_WORKBENCH_PATHS:
        (output_dir / relative_path).unlink(missing_ok=True)
    for relative_dir in ("silver", "annotations"):
        directory = output_dir / relative_dir
        if directory.exists() and not any(directory.iterdir()):
            directory.rmdir()


def prepare(
    *,
    offerio_path: Path,
    output_dir: Path,
    career_corpus_path: Path,
    seed_taxonomy_path: Path,
    refresh_hf_metadata: bool,
    image_workers: int,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    _remove_obsolete_workbench_artifacts(output_dir)
    source_dir = output_dir / "sources" / "resume_parsing_vision"
    resume_rows = _fetch_hf_rows(source_dir, refresh=refresh_hf_metadata)
    image_assets = _download_resume_images(
        resume_rows,
        output_dir,
        workers=image_workers,
    )

    selection = _select_jobs(offerio_path)
    seed_taxonomy = json.loads(seed_taxonomy_path.read_text(encoding="utf-8"))
    taxonomy = TaxonomyBuilder(seed_taxonomy)
    _extend_taxonomy(taxonomy)
    jd_inputs, jd_expected, offerio_to_case = _prepare_job_cases(
        selection.jobs,
        taxonomy,
    )
    resume_inputs, resume_expected, _ = _prepare_resume_cases(
        resume_rows,
        taxonomy,
        image_assets,
    )
    matching_inputs, matching_expected = _prepare_matching_cases(
        jd_inputs,
        jd_expected,
        resume_expected,
    )
    career_profile = _profile_career_corpus(career_corpus_path)
    graph_cases = _role_graph_cases(selection.jobs, offerio_to_case)

    files: list[tuple[str, str]] = [
        ("inputs/jd_cases.jsonl", _jsonl(jd_inputs)),
        ("inputs/resume_cases.jsonl", _jsonl(resume_inputs)),
        ("inputs/matching_cases.jsonl", _jsonl(matching_inputs)),
        ("expected/jd_expected.jsonl", _jsonl(jd_expected)),
        ("expected/resume_expected.jsonl", _jsonl(resume_expected)),
        ("expected/matching_expected.jsonl", _jsonl(matching_expected)),
    ]
    for relative_path, content in files:
        _write_text(output_dir / relative_path, content)
    _write_json(output_dir / "taxonomy.json", taxonomy.payload)
    _write_json(
        output_dir / "automatic_oracle_policy.json",
        {
            "schema_version": "acceptance-automatic-oracle-policy/1.0.0",
            "human_review_used": False,
            "taxonomy_sha256": _file_sha256(output_dir / "taxonomy.json"),
            "jd_oracle": {
                "version": "offerio-jd-deterministic-oracle/1.0.0",
                "title": "ordered role regex plus frozen taxonomy aliases",
                "field": "stratified OfferIO job-family mapping",
                "level": "jobType plus explicit seniority markers",
                "responsibilities": "frozen responsibility regex concepts",
                "skills": "whole-alias regex over requirement segments",
                "scenarios": "frozen scenario regex concepts",
                "evidence": "source segment IDs that triggered each concept",
            },
            "resume_oracle": {
                "version": "resume-parsing-vision-canonical-json/1.0.0",
                "source": "public structured-first canonical JSON",
            },
            "matching_oracle": {
                "version": "explicit-skill-coverage/1.0.0",
                "anchor_count": 4,
                "classes": {
                    "excellent": "3-4 matches",
                    "good": "2 matches",
                    "fair": "1 match",
                    "poor": "0 matches",
                },
            },
            "unmapped_policy": {
                "action": "automatic_miss",
                "diagnostics_only": True,
                "runtime_alias_changes_forbidden": True,
            },
            "interpretation": "accuracy measures agreement with frozen automatic references",
        },
    )
    _write_json(output_dir / "jd_selection_audit.json", selection.audit)
    _write_json(output_dir / "robustness" / "careercorpus_profile.json", career_profile)
    _write_json(output_dir / "role_graph_cases.json", graph_cases)

    source_catalog = {
        "offerio_work": {
            "kind": "user_supplied_real_job_descriptions",
            "path": str(offerio_path),
            "sha256": _file_sha256(offerio_path),
            "source_record_count": selection.audit["source_record_count"],
            "license": "source_terms_not_asserted",
            "redistribution": "internal_evaluation_only",
            "selection_audit": "jd_selection_audit.json",
        },
        "resume_parsing_vision": {
            "kind": "public_fully_synthetic_resume_parsing_gold",
            "url": HF_BASE_URL,
            "revision": HF_REVISION,
            "license": "CC-BY-4.0",
            "selection": "all 75 test plus first 25 validation samples",
            "sample_count": 100,
            "page_asset_count": len(image_assets),
            "privacy": "no real personal data per dataset card",
            "dataset_card_sha256": _file_sha256(source_dir / "DATASET_CARD.md"),
        },
        "careercorpus": {
            "kind": "public_anonymised_real_resume_robustness_corpus",
            "url": CAREER_CORPUS_URL,
            "doi": CAREER_CORPUS_DOI,
            "license": "CC-BY-4.0",
            "file_path": str(career_corpus_path),
            "file_sha256": _file_sha256(career_corpus_path),
            "profile": "robustness/careercorpus_profile.json",
            "not_in_resume_extraction_accuracy_denominator": True,
        },
    }
    _write_json(output_dir / "source_catalog.json", source_catalog)

    tracked_relative_paths = [
        *(relative_path for relative_path, _ in files),
        "taxonomy.json",
        "automatic_oracle_policy.json",
        "jd_selection_audit.json",
        "robustness/careercorpus_profile.json",
        "role_graph_cases.json",
        "source_catalog.json",
    ]
    manifest = {
        "schema_version": "competition-acceptance-manifest/1.2.0",
        "dataset_id": DATASET_ID,
        "dataset_version": DATASET_VERSION,
        "evaluation_mode": "automatic_oracle",
        "role_graph_gate": "required",
        "counts": {
            "jd_cases": len(jd_inputs),
            "unique_jd_source_records": len(
                {record["source"]["source_record_id"] for record in jd_inputs}
            ),
            "unique_jd_raw_texts": len(
                {record["raw_text_sha256"] for record in jd_inputs}
            ),
            "resume_cases": len(resume_inputs),
            "resume_page_assets": len(image_assets),
            "matching_cases": len(matching_inputs),
            "unique_matching_resume_cases": len(
                {record["resume_case_id"] for record in matching_inputs}
            ),
            "role_graph_cases": len(graph_cases["cases"]),
            "careercorpus_robustness_rows": career_profile["row_count"],
        },
        "thresholds": {
            "jd_semantic_accuracy": 0.90,
            "resume_semantic_accuracy": 0.90,
            "matching_accuracy": 0.90,
        },
        "metric_readiness": {
            "jd_semantic_accuracy": {
                "ready": True,
                "reference": "expected/jd_expected.jsonl",
                "oracle": "offerio-jd-deterministic-oracle/1.0.0",
                "scope": "frozen taxonomy concepts explicitly detected in OfferIO fields",
            },
            "resume_semantic_accuracy": {
                "ready": True,
                "reference": "expected/resume_expected.jsonl",
                "oracle": "public structured-first canonical JSON",
                "scope": "synthetic IT/software resumes; vision pages plus text baseline",
            },
            "matching_accuracy": {
                "ready": True,
                "reference": "expected/matching_expected.jsonl",
                "oracle": "explicit-skill-coverage/1.0.0",
                "scope": "four explicit required/preferred skill anchors",
            },
        },
        "scoring_policy": {
            "policy_version": "xh-202621-semantic-acceptance/1.2.0",
            "literal_string_equality": False,
            "equivalence": "canonical IDs plus aliases frozen before inference",
            "unmapped_output": "automatic mismatch plus deterministic diagnostics",
            "llm_as_judge": False,
            "human_review": False,
        },
        "files": _file_manifest(output_dir, tracked_relative_paths),
    }
    _write_json(output_dir / "manifest.json", manifest)
    _write_text(
        output_dir / "README.md",
        (
            "# XH-202621 真实输入验收工作台 v1.1\n\n"
            "该目录包含 120 条从用户提供的 OfferIO 数据中去重、分层选出的真实 JD，"
            "100 份公开 CC BY 4.0 软件岗位简历及页面图片、100 个人岗配对，以及一个新岗位和"
            "一个既有岗位的能力图谱输入输出示例。\n\n"
            "`manifest.json` 是唯一的计分入口：三项指标均使用已冻结的自动 oracle，不生成"
            "双人复核、仲裁或人工别名队列。规则见 `automatic_oracle_policy.json`。字符不同"
            "时优先比较规范概念 ID 和预冻结别名；未映射表达自动记错并只输出诊断。"
            "CareerCorpus 仅作匿名真实文本鲁棒性测试，不进入简历字段提取准确率分母。\n\n"
            "自动得分表示系统与确定性参考规则的一致程度，不表示独立人工语义准确率或真实"
            "招聘决策有效性。\n\n"
            "OfferIO 正文的来源条款未在数据中声明，因此该工作台按内部验收使用，未把 120 条"
            "真实正文提交进 ARTIFEX 代码仓库。\n"
        ),
    )
    return manifest


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offerio-json", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--career-corpus-xlsx", type=Path, required=True)
    parser.add_argument(
        "--seed-taxonomy",
        type=Path,
        default=DEFAULT_SEED_TAXONOMY,
    )
    parser.add_argument(
        "--refresh-hf-metadata",
        action="store_true",
        help="refresh row metadata and signed page URLs before downloading images",
    )
    parser.add_argument("--image-workers", type=int, default=8)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    manifest = prepare(
        offerio_path=args.offerio_json.resolve(),
        output_dir=args.output.resolve(),
        career_corpus_path=args.career_corpus_xlsx.resolve(),
        seed_taxonomy_path=args.seed_taxonomy.resolve(),
        refresh_hf_metadata=args.refresh_hf_metadata,
        image_workers=args.image_workers,
    )
    print(json.dumps(manifest["counts"], ensure_ascii=False, sort_keys=True))
    print(json.dumps(manifest["metric_readiness"], ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
