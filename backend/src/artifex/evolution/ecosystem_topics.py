"""Versioned topic and role-scenario taxonomy for ecosystem trends.

The registry converts volatile product names into durable capabilities.  A
topic only reaches a role when an explicit usage scenario and responsibility
exist; lexical popularity alone never creates a Job capability.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata

from artifex.evolution.ecosystem_schema import (
    CapabilityChangeType,
    EcosystemEvidence,
    EcosystemSourceType,
    RoleRelation,
    TrendLifecycleState,
)


_LIFECYCLE_RANK: dict[TrendLifecycleState, int] = {
    "discovered": 0,
    "emerging": 1,
    "rising": 2,
    "established": 3,
    "stable": 3,
    "declining": 4,
    "dormant": 5,
    "obsolete": 5,
}


@dataclass(frozen=True, slots=True)
class RoleImpactRule:
    role_family: str
    capability_id: str
    capability_name: str
    relation: RoleRelation
    usage_scenario: str
    responsibility: str
    relevance_score: float
    minimum_publish_state: TrendLifecycleState = "rising"
    requires_practice_signal: bool = True
    requires_jd_confirmation: bool = False


@dataclass(frozen=True, slots=True)
class TopicDefinition:
    topic_id: str
    topic_name: str
    capability_id: str
    capability_name: str
    aliases: tuple[str, ...]
    impacts: tuple[RoleImpactRule, ...]
    context_terms: tuple[str, ...] = ()
    primary_alias_source_types: tuple[EcosystemSourceType, ...] = ()
    replaces_capability_ids: tuple[str, ...] = ()
    merges_capability_ids: tuple[str, ...] = ()
    splits_capability_ids: tuple[str, ...] = ()
    canonical_name: str = ""
    description: str = ""
    topic_type: str = "technology"
    parent_topic_id: str | None = None
    ecosystems: tuple[str, ...] = ()
    categories: tuple[str, ...] = ()
    concepts: tuple[str, ...] = ()
    use_cases: tuple[str, ...] = ()
    embedding: tuple[float, ...] = ()
    discovery_method: str = "seed"
    created_by: str = "seed"
    discovery_confidence: float = 1.0

    def impact_for(self, role_family: str) -> RoleImpactRule | None:
        return next(
            (item for item in self.impacts if item.role_family == role_family),
            None,
        )


def _impact(
    role_family: str,
    capability_id: str,
    capability_name: str,
    relation: RoleRelation,
    usage_scenario: str,
    responsibility: str,
    relevance_score: float,
    *,
    minimum_publish_state: TrendLifecycleState = "rising",
    requires_practice_signal: bool = True,
    requires_jd_confirmation: bool = False,
) -> RoleImpactRule:
    return RoleImpactRule(
        role_family=role_family,
        capability_id=capability_id,
        capability_name=capability_name,
        relation=relation,
        usage_scenario=usage_scenario,
        responsibility=responsibility,
        relevance_score=relevance_score,
        minimum_publish_state=minimum_publish_state,
        requires_practice_signal=requires_practice_signal,
        requires_jd_confirmation=requires_jd_confirmation,
    )


TOPIC_DEFINITIONS: tuple[TopicDefinition, ...] = (
    TopicDefinition(
        topic_id="llm_inference_infrastructure",
        topic_name="LLM Inference Infrastructure",
        capability_id="cap_llm_inference_serving",
        capability_name="LLM 推理服务",
        aliases=(
            "vllm",
            "sglang",
            "tensorrt-llm",
            "text generation inference",
            "triton inference server",
            "llama.cpp",
            "ollama",
            "高吞吐推理",
            "推理服务",
        ),
        context_terms=("llm", "model", "inference", "模型", "推理"),
        # Hugging Face model cards commonly carry compatibility tags such as
        # ``llama.cpp`` or ``ollama``.  Those tags describe a model artifact,
        # not adoption of an inference platform, so the product alias must be
        # present in the model/space identity itself for this source.
        primary_alias_source_types=("huggingface",),
        impacts=(
            _impact(
                "ai_engineer",
                "cap_llm_inference_optimization",
                "LLM 推理优化",
                "DIRECT",
                "大模型在线推理的吞吐、时延与显存优化",
                "设计、压测并优化模型推理链路",
                0.96,
            ),
            _impact(
                "mlops",
                "cap_model_serving_operations",
                "模型服务与推理运维",
                "DIRECT",
                "模型版本上线、扩缩容、回滚和服务质量治理",
                "建设并运营可观测、可回滚的模型服务平台",
                0.97,
            ),
            _impact(
                "devops",
                "cap_ai_workload_operations",
                "AI 工作负载部署与运维",
                "INFRASTRUCTURE",
                "GPU 集群上的模型服务部署、监控与故障恢复",
                "保障 AI 推理工作负载的容量、可用性和可观测性",
                0.91,
            ),
            _impact(
                "cloud_architect",
                "cap_ai_infrastructure_architecture",
                "AI 基础设施架构",
                "INFRASTRUCTURE",
                "面向推理服务规划 GPU、网络、存储和弹性架构",
                "设计成本可控、可扩展的 AI 云基础设施",
                0.90,
            ),
            _impact(
                "backend",
                "cap_llm_service_integration",
                "LLM 服务集成",
                "ADJACENT",
                "通过稳定 API 接入模型推理服务并治理超时、降级和成本",
                "实现可靠的模型服务调用、限流与失败降级",
                0.76,
                minimum_publish_state="established",
                requires_jd_confirmation=True,
            ),
        ),
    ),
    TopicDefinition(
        topic_id="agent_interoperability",
        topic_name="Agent Interoperability and Orchestration",
        capability_id="cap_agent_system_engineering",
        capability_name="Agent 系统工程",
        aliases=(
            "model context protocol",
            "mcp server",
            "mcp client",
            "agent2agent",
            "a2a protocol",
            "langgraph",
            "autogen",
            "crewai",
            "agent orchestration",
            "agent 编排",
            "agent 系统",
            "智能体编排",
        ),
        context_terms=("agent", "llm", "model", "智能体", "大模型"),
        impacts=(
            _impact(
                "ai_engineer",
                "cap_agent_system_engineering",
                "Agent 系统工程",
                "DIRECT",
                "构建具备状态、工具调用、恢复和评测的 Agent 工作流",
                "设计可验证、可恢复且有边界的 Agent 系统",
                0.96,
            ),
            _impact(
                "backend",
                "cap_agent_tool_integration",
                "Agent 工具与服务集成",
                "ADJACENT",
                "将业务 API 暴露为受控工具并接入 Agent 编排",
                "实现鉴权、幂等、审计和失败恢复的 Agent 工具接口",
                0.83,
                requires_jd_confirmation=True,
            ),
            _impact(
                "frontend",
                "cap_ai_interaction_integration",
                "AI 交互与流式集成",
                "ADJACENT",
                "在产品界面中承载流式 Agent 交互、恢复和审批状态",
                "实现可访问、可中断和可恢复的 AI 交互界面",
                0.72,
                minimum_publish_state="established",
                requires_jd_confirmation=True,
            ),
        ),
    ),
    TopicDefinition(
        topic_id="retrieval_augmented_systems",
        topic_name="Retrieval-Augmented Systems",
        capability_id="cap_retrieval_augmented_systems",
        capability_name="检索增强系统",
        aliases=(
            "rag",
            "retrieval augmented generation",
            "pgvector",
            "qdrant",
            "milvus",
            "weaviate",
            "vector database",
            "向量数据库",
            "检索增强",
        ),
        context_terms=("retrieval", "vector", "embedding", "检索", "向量"),
        impacts=(
            _impact(
                "ai_engineer",
                "cap_retrieval_augmented_systems",
                "检索增强系统",
                "DIRECT",
                "为生成式 AI 构建召回、重排、引用和评测链路",
                "设计证据可追溯的检索增强系统",
                0.95,
            ),
            _impact(
                "backend",
                "cap_vector_retrieval_integration",
                "向量检索服务集成",
                "ADJACENT",
                "在业务服务中集成向量检索、混合搜索和权限过滤",
                "实现可租户隔离、可观测的检索 API",
                0.82,
            ),
            _impact(
                "data_engineer",
                "cap_embedding_data_pipeline",
                "Embedding 数据管线",
                "ADJACENT",
                "构建文档切分、向量化、增量更新与质量监控管线",
                "维护可重放、可追溯的向量数据生产链",
                0.82,
            ),
            _impact(
                "search_recommendation",
                "cap_generative_search_retrieval",
                "大模型增强检索与排序",
                "ADJACENT",
                "将检索增强与大模型能力迁移到搜索、推荐或广告召回和重排",
                "评估并落地有证据支撑的语义召回与生成式重排链路",
                0.88,
            ),
        ),
    ),
    TopicDefinition(
        topic_id="platform_engineering",
        topic_name="Platform Engineering and GitOps",
        capability_id="cap_platform_engineering",
        capability_name="平台工程与 GitOps",
        aliases=(
            "backstage",
            "crossplane",
            "argocd",
            "argo cd",
            "opentofu",
            "gitops",
            "platform engineering",
            "internal developer platform",
            "内部开发者平台",
        ),
        impacts=(
            _impact(
                "devops",
                "cap_platform_engineering",
                "平台工程与 GitOps",
                "DIRECT",
                "通过自服务平台和声明式交付降低应用团队认知负担",
                "建设内部开发者平台、交付护栏和 GitOps 工作流",
                0.95,
            ),
            _impact(
                "cloud_architect",
                "cap_cloud_platform_architecture",
                "云平台架构与治理",
                "DIRECT",
                "规划多租户平台能力、策略边界和自服务资源模型",
                "设计可治理的云平台产品与技术架构",
                0.91,
            ),
            _impact(
                "backend",
                "cap_cloud_native_delivery",
                "云原生交付协作",
                "TOOL",
                "使用平台标准完成服务交付和运行诊断",
                "维护应用交付声明并响应平台运行反馈",
                0.62,
                minimum_publish_state="established",
                requires_jd_confirmation=True,
            ),
        ),
    ),
    TopicDefinition(
        topic_id="modern_observability",
        topic_name="Modern Observability",
        capability_id="cap_modern_observability",
        capability_name="现代可观测性",
        aliases=(
            "opentelemetry",
            "otel",
            "ebpf observability",
            "grafana alloy",
            "distributed tracing",
            "observability",
            "可观测性",
            "分布式追踪",
        ),
        impacts=(
            _impact(
                "devops",
                "cap_modern_observability",
                "现代可观测性",
                "DIRECT",
                "统一采集指标、日志、追踪和持续剖析信号",
                "建设告警、诊断和 SLO 闭环",
                0.96,
            ),
            _impact(
                "backend",
                "cap_service_observability",
                "服务可观测性",
                "DIRECT",
                "在服务中埋点并利用追踪定位跨服务故障",
                "实现可关联的遥测和面向 SLO 的诊断能力",
                0.88,
            ),
            _impact(
                "cloud_architect",
                "cap_observability_architecture",
                "可观测性架构",
                "INFRASTRUCTURE",
                "规划跨集群遥测管线、存储成本与租户隔离",
                "设计企业级可观测平台架构和治理边界",
                0.87,
            ),
        ),
    ),
    TopicDefinition(
        topic_id="modern_data_processing",
        topic_name="Modern Data Processing and Lakehouse",
        capability_id="cap_modern_data_processing",
        capability_name="现代数据处理与 Lakehouse",
        aliases=(
            "apache iceberg",
            "delta lake",
            "apache flink",
            "apache spark",
            "duckdb",
            "dbt",
            "lakehouse",
            "modern data stack",
            "湖仓一体",
        ),
        impacts=(
            _impact(
                "data_engineer",
                "cap_modern_data_processing",
                "现代数据处理与 Lakehouse",
                "DIRECT",
                "构建批流一体、开放表格式和可治理的数据处理平台",
                "设计可靠的数据管线、表格式和计算资源治理",
                0.97,
            ),
            _impact(
                "data_analyst",
                "cap_lakehouse_analytics",
                "Lakehouse 分析工作流",
                "ADJACENT",
                "在受治理的湖仓数据上完成可复现分析和指标建模",
                "维护语义一致的分析模型与数据质量检查",
                0.79,
            ),
        ),
        replaces_capability_ids=("cap_hadoop_mapreduce_operation",),
    ),
    TopicDefinition(
        topic_id="software_supply_chain_security",
        topic_name="Software Supply-Chain Security",
        capability_id="cap_software_supply_chain_security",
        capability_name="软件供应链安全",
        aliases=(
            "sigstore",
            "slsa",
            "sbom",
            "software bill of materials",
            "cosign",
            "trivy",
            "supply chain security",
            "软件供应链安全",
        ),
        impacts=(
            _impact(
                "cybersecurity",
                "cap_software_supply_chain_security",
                "软件供应链安全",
                "DIRECT",
                "识别、签名、验证和审计构建产物及其依赖",
                "建设 SBOM、制品签名和供应链风险响应流程",
                0.97,
            ),
            _impact(
                "devops",
                "cap_secure_software_delivery",
                "安全软件交付",
                "INFRASTRUCTURE",
                "在 CI/CD 中生成并验证供应链证明与制品策略",
                "实现可审计的构建、签名、准入和发布链路",
                0.90,
            ),
            _impact(
                "cloud_architect",
                "cap_cloud_supply_chain_governance",
                "云软件供应链治理",
                "DOMAIN_DEPENDENCY",
                "规划跨团队制品信任、策略执行和风险追踪",
                "制定平台级软件供应链安全架构与治理策略",
                0.83,
            ),
        ),
    ),
    TopicDefinition(
        topic_id="rust_systems_engineering",
        topic_name="Rust Systems Engineering",
        capability_id="cap_rust_systems_engineering",
        capability_name="Rust 系统工程",
        aliases=(
            "rustlang",
            "rust language",
            "rust programming",
            "tokio",
            "axum",
            "cargo",
            "embedded rust",
            "rust 语言",
        ),
        context_terms=("rust", "cargo", "tokio", "axum"),
        # Every crates.io record says "Rust crate" and many mention Cargo.
        # A generic ecosystem tag must not pass the alias fast path; the
        # evidence-first resolver can still retain unfamiliar packages and
        # attach semantically grounded package evidence to this parent.
        primary_alias_source_types=("crates",),
        impacts=(
            _impact(
                "embedded",
                "cap_embedded_rust",
                "嵌入式 Rust",
                "DIRECT",
                "在资源受限设备上开发内存安全的系统软件",
                "实现并验证嵌入式 Rust 驱动、并发和工具链",
                0.88,
            ),
            _impact(
                "cybersecurity",
                "cap_memory_safe_systems",
                "内存安全系统工程",
                "ADJACENT",
                "使用内存安全语言降低系统组件的漏洞面",
                "评估并实施高风险组件的内存安全迁移",
                0.78,
                minimum_publish_state="established",
            ),
            _impact(
                "backend",
                "cap_rust_backend_engineering",
                "Rust 后端工程",
                "DOMAIN_DEPENDENCY",
                "在低延迟、高并发或系统级服务中采用 Rust",
                "开发并运维对性能和内存安全有明确需求的服务",
                0.68,
                minimum_publish_state="established",
                requires_jd_confirmation=True,
            ),
        ),
    ),
    TopicDefinition(
        topic_id="edge_ai",
        topic_name="Edge AI and TinyML",
        capability_id="cap_edge_ai_deployment",
        capability_name="边缘 AI 部署",
        aliases=(
            "tinyml",
            "edge ai",
            "onnx runtime mobile",
            "tensorflow lite micro",
            "tflite micro",
            "边缘 ai",
            "端侧模型",
        ),
        impacts=(
            _impact(
                "embedded",
                "cap_edge_ai_deployment",
                "边缘 AI 部署",
                "DIRECT",
                "在受限硬件上完成模型量化、部署和性能验证",
                "优化端侧推理的资源、时延、功耗和可靠性",
                0.96,
            ),
            _impact(
                "ai_engineer",
                "cap_edge_model_optimization",
                "端侧模型优化",
                "ADJACENT",
                "针对端侧约束执行模型压缩、量化和硬件适配",
                "交付可在目标设备稳定运行的优化模型",
                0.84,
            ),
        ),
    ),
    TopicDefinition(
        topic_id="frontend_application_architecture",
        topic_name="Frontend Application Architecture",
        capability_id="cap_frontend_application_architecture",
        capability_name="现代前端应用架构",
        aliases=(
            "react server components",
            "next.js",
            "sveltekit",
            "nuxt",
            "vite",
            "bun runtime",
            "server components",
            "islands architecture",
        ),
        # A package can list Next.js/Vite only as a compatibility keyword.  It
        # counts as a framework event only when the package identity contains
        # the matched alias; related plugins are deduplicated by that alias.
        primary_alias_source_types=("npm", "pypi"),
        impacts=(
            _impact(
                "frontend",
                "cap_frontend_application_architecture",
                "现代前端应用架构",
                "DIRECT",
                "权衡客户端、服务端和边缘渲染并治理构建性能",
                "设计可维护、可访问且性能可验证的前端架构",
                0.91,
                minimum_publish_state="established",
            ),
        ),
    ),
    TopicDefinition(
        topic_id="ai_coding_workflows",
        topic_name="AI-Assisted Software Development",
        capability_id="cap_ai_assisted_development",
        capability_name="AI 辅助软件开发",
        aliases=(
            "claude code",
            "openai codex",
            "opencode",
            "github copilot",
            "cursor editor",
            "ai coding agent",
            "coding agent",
            "ai pair programming",
            "ai 编程",
            "ai辅助编程",
            "ai 辅助编程",
        ),
        # A trending repository that merely says "built with Claude Code" is
        # an application, not independent evidence that coding workflows are
        # becoming a durable capability.  Project sources and Homebrew formulae
        # therefore require the matched product/workflow in their own identity.
        primary_alias_source_types=("github", "gitlab", "gitee", "homebrew"),
        impacts=tuple(
            _impact(
                family,
                "cap_ai_assisted_development",
                "AI 辅助软件开发",
                "TOOL",
                "使用 AI 编码工具辅助实现、测试和诊断，同时保留人工验证",
                "安全使用并验证 AI 生成的代码和操作建议",
                0.67,
                minimum_publish_state="established",
                requires_jd_confirmation=True,
            )
            for family in (
                "backend",
                "frontend",
                "devops",
                "mlops",
                "data_engineer",
                "ai_engineer",
                "embedded",
                "cybersecurity",
                "quality_assurance",
                "software_engineer",
            )
        ),
    ),
)


_NON_TECHNICAL_ROLE_PATTERN = re.compile(
    r"招聘|人力资源|hrbp|(?:^|\W)hr(?:\W|$)|产品经理|product\s*manager"
    r"|项目经理|project\s*manager|运营|营销|市场|品牌|销售|商务|渠道"
    r"|财务|法务|行政|策划|设计师|美术|公共事务|公关",
    re.I,
)


_SPECIFIC_ROLE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "mlops",
        re.compile(
            r"mlops|llmops|模型.*运维|机器学习.*平台"
            r"|(?:大模型|模型|ai|llm).*(?:infra|基础设施|平台工程)",
            re.I,
        ),
    ),
    # A firmware/control role stays embedded even when its description also
    # mentions edge AI, algorithms, or an AI-assisted development tool.
    ("embedded", re.compile(r"embedded|firmware|嵌入式|固件", re.I)),
    (
        "cybersecurity",
        re.compile(
            r"cyber|security|安全(?:工程|研发|开发|测试|产品|运营|架构)"
            r"|(?:终端|网络|信息|应用|数据|云|系统|软件).*安全"
            r"|安全.*(?:工程师|专家|测试|研发|开发|架构|产品)",
            re.I,
        ),
    ),
    ("devops", re.compile(r"devops|sre|运维|平台工程|可靠性工程", re.I)),
    (
        "search_recommendation",
        re.compile(
            r"search\s*(?:algorithm|ranking|recommendation|engineer)"
            r"|recommend(?:ation|er)?\s*(?:algorithm|system|engineer)"
            r"|information\s*retrieval|ranking\s*(?:algorithm|engineer)"
            r"|(?:搜索|推荐|广告|排序|召回).*(?:算法|工程师)"
            r"|(?:算法|工程师).*(?:搜索|推荐|广告|排序|召回)",
            re.I,
        ),
    ),
    (
        "ai_engineer",
        re.compile(
            r"ai\s*engineer|(?:ai|llm)\s*(?:应用|研发|开发|算法|工程师)"
            r"|agent\s*(?:研发|开发|工程师|engineer)"
            r"|(?:ai|llm|agent|智能体).*(?:评测|测试|研发|开发|算法|工程师|专家)"
            r"|(?:评测|测试|研发|开发|算法|工程师|专家).*(?:ai|llm|agent|智能体)"
            r"|人工智能|机器学习|算法工程|大模型",
            re.I,
        ),
    ),
    ("frontend", re.compile(r"front[- ]?end|web\s*ui|前端", re.I)),
    (
        "backend",
        re.compile(
            r"back[- ]?end|服务端|后端|后台(?:开发|研发|工程师)"
            r"|java开发|golang开发",
            re.I,
        ),
    ),
    (
        "data_engineer",
        re.compile(r"data\s*engineer|数据工程|大数据开发|数据开发|数据研发|数仓", re.I),
    ),
    ("data_analyst", re.compile(r"data\s*analyst|数据分析|商业分析|bi分析", re.I)),
    ("cloud_architect", re.compile(r"cloud\s*architect|云架构|解决方案架构", re.I)),
)


_ROLE_CONTEXT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "mlops",
        re.compile(
            r"mlops|llmops|模型(?:训练|推理).*(?:平台|基础设施|部署|运维)"
            r"|gpu.*(?:集群|调度|推理|训练)",
            re.I,
        ),
    ),
    ("embedded", re.compile(r"嵌入式|固件|单片机|ecu|can\s*总线", re.I)),
    (
        "cybersecurity",
        re.compile(
            r"终端安全|网络安全|信息安全|安全测试|漏洞|渗透|攻防|sbom|slsa", re.I
        ),
    ),
    (
        "devops",
        re.compile(r"kubernetes|k8s|devops|sre|持续交付|ci/cd|运维监控|容器编排", re.I),
    ),
    (
        "search_recommendation",
        re.compile(r"语义召回|检索排序|推荐算法|广告排序|搜索算法|ranking", re.I),
    ),
    (
        "ai_engineer",
        re.compile(
            r"智能体|agent|大模型|llm|机器学习|模型训练|模型评测|模型推理|rag",
            re.I,
        ),
    ),
    (
        "frontend",
        re.compile(r"react|vue|typescript|javascript|浏览器|前端页面|web\s*ui", re.I),
    ),
    (
        "backend",
        re.compile(
            r"java|spring|golang|go语言|微服务|服务端|后端|rpc|业务\s*api", re.I
        ),
    ),
    (
        "data_engineer",
        re.compile(r"数据管线|数据仓库|数仓|etl|flink|spark|数据治理|数据开发", re.I),
    ),
    ("data_analyst", re.compile(r"数据分析|商业分析|指标体系|bi\s*分析", re.I)),
    ("cloud_architect", re.compile(r"云架构|解决方案架构|多云|云平台架构", re.I)),
)


_GENERIC_ROLE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "quality_assurance",
        re.compile(
            r"测试开发|测开|质量保障|质量工程|qa\s*engineer|test\s*engineer"
            r"|测试.*工程师",
            re.I,
        ),
    ),
    (
        "software_engineer",
        re.compile(
            r"software\s*(?:engineer|developer)|软件.*(?:开发|研发|工程师)"
            r"|(?:游戏)?客户端.*(?:开发|研发|工程师)|(?:开发|研发)工程师",
            re.I,
        ),
    ),
)


def resolve_role_family(
    role_name: str,
    role_field: str = "",
    *,
    role_context: str = "",
) -> str:
    """Resolve a technical role without letting topic words redefine the job.

    The title owns the non-technical exclusion.  Structured JD context is used
    only as a fallback for generic engineering titles, so a recruiter or
    product manager mentioning AI does not become an AI engineer.
    """

    if _NON_TECHNICAL_ROLE_PATTERN.search(role_name):
        return "unknown"

    title_value = f"{role_name} {role_field}"
    for family, pattern in _SPECIFIC_ROLE_PATTERNS:
        if pattern.search(title_value):
            return family

    if role_context:
        context_value = f"{title_value} {role_context}"
        for family, pattern in _ROLE_CONTEXT_PATTERNS:
            if pattern.search(context_value):
                return family

    for family, pattern in _GENERIC_ROLE_PATTERNS:
        if pattern.search(title_value):
            return family

    return "unknown"


def match_topic_definitions(
    evidence: EcosystemEvidence,
    *,
    definitions: tuple[TopicDefinition, ...] = TOPIC_DEFINITIONS,
) -> tuple[TopicDefinition, ...]:
    matches: list[TopicDefinition] = []
    for definition in definitions:
        matched_aliases = matched_topic_aliases(evidence, definition)
        if not matched_aliases:
            continue
        if (
            evidence.source_type in definition.primary_alias_source_types
            and not matched_topic_aliases(evidence, definition, identity_only=True)
        ):
            continue
        normalized = _normalized_text(
            " ".join(
                (
                    evidence.title,
                    evidence.raw_text,
                    evidence.canonical_entity or "",
                    " ".join(evidence.tags),
                )
            )
        )
        compact = normalized.replace(" ", "")
        if definition.context_terms and not any(
            _contains_alias(normalized, compact, value)
            for value in definition.context_terms
        ):
            # A short token such as RAG or Cargo is not sufficient when the
            # surrounding item does not describe the corresponding ecosystem.
            continue
        matches.append(definition)
    return tuple(matches)


def matched_topic_aliases(
    evidence: EcosystemEvidence,
    definition: TopicDefinition,
    *,
    identity_only: bool = False,
) -> tuple[str, ...]:
    """Return aliases with token boundaries, optionally only from identity."""
    if identity_only:
        value = " ".join((evidence.title, evidence.canonical_entity or ""))
    else:
        value = " ".join(
            (
                evidence.title,
                evidence.raw_text,
                evidence.canonical_entity or "",
                " ".join(evidence.tags),
            )
        )
    normalized = _normalized_text(value)
    compact = normalized.replace(" ", "")
    return tuple(
        alias
        for alias in definition.aliases
        if _contains_alias(normalized, compact, alias)
    )


def lifecycle_at_least(
    value: TrendLifecycleState,
    minimum: TrendLifecycleState,
) -> bool:
    if minimum in {"declining", "dormant", "obsolete"}:
        return value == minimum
    return _LIFECYCLE_RANK[value] >= _LIFECYCLE_RANK[minimum] and value not in {
        "declining",
        "dormant",
        "obsolete",
    }


def select_change_type(
    *,
    lifecycle_state: TrendLifecycleState,
    capability_id: str,
    previous_capability_ids: frozenset[str],
    definition: TopicDefinition,
) -> tuple[CapabilityChangeType, tuple[str, ...]]:
    replacements = tuple(
        sorted(previous_capability_ids & set(definition.replaces_capability_ids))
    )
    if replacements and lifecycle_state in {"rising", "established", "stable"}:
        return "REPLACE", replacements
    merge_sources = tuple(
        sorted(previous_capability_ids & set(definition.merges_capability_ids))
    )
    if len(merge_sources) >= 2:
        return "MERGE", merge_sources
    split_sources = tuple(
        sorted(previous_capability_ids & set(definition.splits_capability_ids))
    )
    if split_sources:
        return "SPLIT", split_sources
    if lifecycle_state in {"dormant", "obsolete"}:
        return "REMOVE", (capability_id,)
    if lifecycle_state == "declining":
        return "DOWNGRADE", (capability_id,)
    if capability_id in previous_capability_ids:
        return "UPGRADE", (capability_id,)
    return "ADD", ()


def _contains_alias(normalized: str, compact: str, alias: str) -> bool:
    candidate = _normalized_text(alias)
    compact_candidate = candidate.replace(" ", "")
    if not compact_candidate:
        return False
    if all(character.isascii() for character in compact_candidate):
        # Compact substring matching made "edge ai" match the boundary across
        # "knowledge AI", and "otel" match "no telemetry".  Match normalized
        # tokens/phrases instead, including short names such as RAG and MCP.
        phrase = r"\s+".join(re.escape(part) for part in candidate.split())
        return (
            re.search(
                rf"(?<![a-z0-9]){phrase}(?![a-z0-9])",
                normalized,
            )
            is not None
        )
    return compact_candidate in compact


def _normalized_text(value: str) -> str:
    folded = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(re.sub(r"[^\w+#.]+", " ", folded).split())


__all__ = [
    "RoleImpactRule",
    "TOPIC_DEFINITIONS",
    "TopicDefinition",
    "lifecycle_at_least",
    "match_topic_definitions",
    "matched_topic_aliases",
    "resolve_role_family",
    "select_change_type",
]
