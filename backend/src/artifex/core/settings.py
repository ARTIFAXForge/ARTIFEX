from pathlib import Path
from typing import Literal
import ipaddress
from urllib.parse import urlsplit

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

from artifex.core.auth_error_codes import AuthErrorCode
from artifex.core.auth_methods import AuthMethod, parse_auth_methods
from artifex.core.llm_config import (
    LLMCatalog,
    LLMConfigurationError,
    LLMResolvedProfile,
    LLMTokenCost,
    load_llm_catalog,
)
from artifex.core.reasoning import ReasoningEffort


_SETTINGS_CONFIG = SettingsConfigDict(
    env_prefix="ARTIFEX_",
    env_file=".env",
    env_file_encoding="utf-8",
    extra="ignore",
    populate_by_name=True,
)
# backend/src/artifex/core/settings.py -> 仓库根。冻结验收数据集与领域字典随仓库分发，
# 默认路径按包位置推导，不依赖进程工作目录。
_REPOSITORY_ROOT = Path(__file__).resolve().parents[4]

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
AuthMode = Literal["required", "dev_auto_login"]
LogCompression = Literal[
    "gz",
    "bz2",
    "xz",
    "lzma",
    "tar",
    "tar.gz",
    "tar.bz2",
    "tar.xz",
    "zip",
]
LLMScenarioName = Literal[
    "job_extraction",
    "job_field_relabel",
    "job_quality",
    "resume_extraction",
    "skill_pair_review",
    "agent_planner",
    "source_profile",
    "job_status",
    "evolution_context",
    "agent_eval_judge",
    "offline_skill_evaluation",
    "offline_training_relabel",
    "acceptance_jd",
    "acceptance_resume",
]
LLM_SCENARIOS: tuple[LLMScenarioName, ...] = (
    "job_extraction",
    "job_field_relabel",
    "job_quality",
    "resume_extraction",
    "skill_pair_review",
    "agent_planner",
    "source_profile",
    "job_status",
    "evolution_context",
    "agent_eval_judge",
    "offline_skill_evaluation",
    "offline_training_relabel",
    "acceptance_jd",
    "acceptance_resume",
)
# 评测页真实验收管线的两个场景可以不单独配置：留空时沿用对应生产抽取场景的路由，
# 已有部署不必新增变量；要让评测用另一家模型（例如小米 MiMo v2.5）再显式指定。
_ACCEPTANCE_SCENARIO_FALLBACKS: dict[str, LLMScenarioName] = {
    "acceptance_jd": "job_extraction",
    "acceptance_resume": "resume_extraction",
}


class LLMProfileSettings(BaseModel):
    """Resolved immutable route for one explicit ARTIFEX LLM scenario."""

    model_config = ConfigDict(frozen=True)

    profile_id: str = "direct"
    provider_id: str = "unknown"
    catalog_model_id: str = "unknown"
    name: str = ""
    api: str = "openai-completions"
    base_url: str
    api_key: SecretStr
    model: str
    timeout_seconds: float = Field(gt=0)
    max_retries: int = Field(ge=0)
    temperature: float
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)
    request_max_output_tokens: int | None = Field(default=None, gt=0)
    route_config_version: str | None = Field(default=None, min_length=1, max_length=100)
    thinking_enabled: bool | None = None
    reasoning_effort: ReasoningEffort | None = None
    supported_reasoning_efforts: tuple[ReasoningEffort, ...] | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    body: dict[str, object] = Field(default_factory=dict)
    cost: LLMTokenCost | None = None
    context_window: int | None = Field(default=None, gt=0)
    max_output_tokens: int | None = Field(default=None, gt=0)
    variant_id: str | None = None
    request_settings: dict[str, object] = Field(default_factory=dict)


class LoggingSettings(BaseSettings):
    """Logging configuration loaded before the dependency container starts."""

    model_config = _SETTINGS_CONFIG

    log_level: LogLevel = "INFO"
    log_file_enabled: bool = True
    log_file_path: Path = Path("runtime/logs/artifex.log")
    log_rotation: str = Field(default="100 MB", min_length=1)
    log_retention: str = Field(default="30 days", min_length=1)
    log_compression: LogCompression = "zip"
    log_enqueue: bool = True


class Settings(BaseSettings):
    model_config = _SETTINGS_CONFIG

    _llm_catalog: LLMCatalog = PrivateAttr()

    environment: str = Field(
        default="development",
        validation_alias="ARTIFEX_ENV",
    )
    embedded_workers_enabled: bool | None = None
    agent_worker_enabled: bool = False

    # Exactly one git-ignored JSON file holds all LLM provider/model details.
    # Each environment only routes a concrete business scenario to one named
    # profile (or a provider/model reference) from that catalogue.
    llm_config_file: Path
    llm_job_extraction_profile: str = Field(min_length=1)
    llm_job_field_relabel_profile: str = Field(min_length=1)
    llm_job_quality_profile: str = Field(min_length=1)
    llm_resume_extraction_profile: str = Field(min_length=1)
    llm_skill_pair_review_profile: str = Field(min_length=1)
    llm_agent_planner_profile: str = Field(min_length=1)
    llm_source_profile_profile: str = Field(min_length=1)
    llm_job_status_profile: str = Field(min_length=1)
    llm_evolution_context_profile: str = Field(min_length=1)
    llm_agent_eval_judge_profile: str = Field(min_length=1)
    llm_offline_skill_evaluation_profile: str = Field(min_length=1)
    llm_offline_training_relabel_profile: str = Field(min_length=1)
    # 评测页真实验收：JD 解析 / 简历解析（人岗匹配复用后者）各自的 LLM 路由。
    # None 或空串表示沿用 job_extraction / resume_extraction 的 profile。
    llm_acceptance_jd_profile: str | None = None
    llm_acceptance_resume_profile: str | None = None
    llm_trust_env_proxy: bool = True
    llm_health_cache_ttl_seconds: float = Field(default=300.0, gt=0)
    llm_health_error_cache_ttl_seconds: float = Field(default=30.0, gt=0)
    extraction_task_concurrency: int = Field(
        default=200,
        ge=1,
        validation_alias=AliasChoices(
            "ARTIFEX_EXTRACTION_TASK_CONCURRENCY",
            "ARTIFEX_IMPORT_WORKER_CONCURRENCY",
        ),
    )
    llm_concurrency: int = Field(default=50, ge=1)
    db_operation_concurrency: int = Field(default=10, ge=1)
    import_worker_poll_interval_seconds: float = Field(default=1.0, gt=0)
    extraction_lease_seconds: float = Field(
        default=900.0,
        gt=0,
        validation_alias=AliasChoices(
            "ARTIFEX_EXTRACTION_LEASE_SECONDS",
            "ARTIFEX_IMPORT_WORKER_STALE_AFTER_SECONDS",
        ),
    )
    extraction_lease_renew_interval_seconds: float = Field(default=60.0, gt=0)
    job_quality_lexical_threshold: float = Field(default=0.82, gt=0, le=1)
    job_quality_trigram_recall_threshold: float = Field(default=0.30, gt=0, le=1)
    job_quality_lexical_candidate_limit: int = Field(default=100, ge=1, le=500)
    job_quality_embedding_batch_size: int = Field(default=64, ge=1, le=256)
    job_quality_embedding_top_k: int = Field(default=30, ge=1, le=100)
    evidence_sparse_top_k: int = Field(default=20, ge=1, le=100)
    evidence_dense_top_k: int = Field(default=20, ge=1, le=100)
    evidence_rrf_k: int = Field(default=60, ge=1, le=1000)
    evidence_sparse_rrf_weight: float = Field(default=3.0, gt=0, le=100)
    evidence_dense_rrf_weight: float = Field(default=1.0, gt=0, le=100)
    evidence_sparse_anchor_k: int = Field(default=5, ge=0, le=100)
    evidence_rerank_enabled: bool = False
    evidence_rerank_provider: Literal["remote", "bge"] = "remote"
    evidence_rerank_protocol: Literal["tei", "siliconflow"] = "tei"
    evidence_rerank_model: str = Field(default="BAAI/bge-reranker-v2-m3", min_length=1)
    evidence_rerank_base_url: str = "http://localhost:8081"
    evidence_rerank_api_key: SecretStr | None = None
    evidence_rerank_candidate_k: int = Field(default=20, ge=1, le=100)
    evidence_rerank_output_k: int = Field(default=10, ge=1, le=100)
    evidence_final_top_k: int = Field(default=8, ge=1, le=100)
    evidence_rerank_batch_size: int = Field(default=20, ge=1, le=128)
    evidence_rerank_use_fp16: bool = True
    evidence_rerank_device: Literal["auto", "cpu", "cuda", "cuda:0"] = "auto"
    evidence_rerank_cache_dir: str | None = None
    evidence_rerank_max_length: int = Field(default=512, ge=64, le=2048)
    evidence_rerank_query_max_length: int = Field(default=256, ge=32, le=1024)
    evidence_rerank_timeout_ms: int = Field(default=3000, ge=1, le=120_000)
    evidence_observability_enabled: bool = False
    evidence_otel_exporter_otlp_endpoint: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "ARTIFEX_EVIDENCE_OTEL_EXPORTER_OTLP_ENDPOINT",
            "OTEL_EXPORTER_OTLP_ENDPOINT",
        ),
    )
    evidence_trace_content_mode: Literal["off", "metadata", "full"] = "metadata"
    evidence_debug_api_enabled: bool = False
    status_refresh_poll_interval_seconds: float = Field(default=5.0, gt=0)
    status_refresh_lease_seconds: float = Field(default=60.0, gt=0)
    status_refresh_lease_renew_interval_seconds: float = Field(default=20.0, gt=0)
    status_fetch_connect_timeout_seconds: float = Field(default=5.0, gt=0)
    status_fetch_read_timeout_seconds: float = Field(default=10.0, gt=0)
    status_fetch_total_timeout_seconds: float = Field(default=15.0, gt=0)
    status_fetch_max_redirects: int = Field(default=3, ge=0, le=10)
    status_fetch_max_response_bytes: int = Field(
        default=1_000_000,
        ge=1024,
        le=10_000_000,
    )
    status_fetch_domain_concurrency: int = Field(default=2, ge=1, le=20)
    status_fetch_domain_minimum_interval_seconds: float = Field(
        default=1.0,
        ge=0,
        le=60,
    )
    status_fetch_proxy_url: SecretStr | None = None
    status_fetch_allow_legacy_tls: bool = False
    source_discovery_poll_interval_seconds: float = Field(default=2.0, gt=0)
    source_discovery_lease_seconds: float = Field(default=120.0, gt=0)
    source_discovery_lease_renew_interval_seconds: float = Field(
        default=30.0,
        gt=0,
    )
    source_discovery_max_candidate_attempts: int = Field(default=5, ge=1, le=20)
    source_discovery_retry_base_seconds: float = Field(default=30.0, gt=0)
    source_discovery_import_check_seconds: float = Field(default=5.0, gt=0)
    source_discovery_schedule_batch_size: int = Field(default=20, ge=1, le=200)
    source_discovery_full_scan_interval_seconds: int = Field(
        default=86_400,
        ge=3_600,
        le=604_800,
    )
    role_capability_web_supplement_enabled: bool = True
    role_capability_supplement_poll_interval_seconds: float = Field(default=2.0, gt=0)
    role_capability_supplement_lease_seconds: float = Field(default=180.0, gt=0)
    role_capability_supplement_lease_renew_interval_seconds: float = Field(
        default=30.0, gt=0
    )
    role_capability_supplement_import_check_seconds: float = Field(default=5.0, gt=0)
    role_capability_supplement_import_retry_base_seconds: float = Field(
        default=60.0, gt=0
    )
    role_capability_supplement_import_max_retries: int = Field(default=3, ge=0, le=10)
    role_capability_supplement_retry_base_seconds: float = Field(default=30.0, gt=0)
    role_capability_supplement_max_attempts: int = Field(default=3, ge=1, le=10)
    role_capability_supplement_queries_per_window: int = Field(default=3, ge=1, le=3)
    role_capability_supplement_results_per_query: int = Field(default=10, ge=1, le=10)
    role_capability_supplement_search_concurrency: int = Field(default=3, ge=1, le=6)
    role_capability_supplement_max_crawls_per_run: int = Field(default=60, ge=1, le=60)
    role_capability_supplement_max_corpus_replays_per_run: int = Field(
        default=60, ge=0, le=60
    )
    role_capability_supplement_max_crawl4ai_fallbacks: int = Field(
        default=6, ge=0, le=20
    )
    role_capability_supplement_fetch_concurrency: int = Field(default=8, ge=1, le=16)
    role_capability_supplement_minimum_text_chars: int = Field(
        default=300, ge=100, le=5000
    )
    role_capability_supplement_title_match_min: float = Field(default=0.55, ge=0, le=1)
    ecosystem_trend_scanner_enabled: bool = False
    ecosystem_trend_scan_interval_hours: float = Field(
        default=24.0,
        ge=0.25,
        le=168.0,
    )
    ecosystem_trend_scan_sources: str = "juejin,csdn,cnblogs,v2ex,homebrew"
    ecosystem_trend_homebrew_api_base_url: str = (
        "https://mirrors.tuna.tsinghua.edu.cn/homebrew-bottles/api"
    )
    ecosystem_trend_homebrew_fallback_api_base_urls: str = (
        "https://mirrors.nju.edu.cn/homebrew-bottles/api,"
        "https://mirrors.aliyun.com/homebrew/homebrew-bottles/api,"
        "https://mirrors.cloud.tencent.com/homebrew-bottles/api"
    )
    ecosystem_trend_scan_max_items_per_request: int = Field(
        default=50,
        ge=1,
        le=100,
    )
    ecosystem_trend_scan_source_concurrency: int = Field(default=4, ge=1, le=12)
    ecosystem_trend_semantic_review_enabled: bool = True
    ecosystem_trend_topic_modeling_enabled: bool = True
    skill_resolution_poll_interval_seconds: float = Field(default=1.0, gt=0)
    skill_resolution_event_batch_size: int = Field(
        default=1000,
        ge=1,
        le=10000,
    )
    skill_resolution_max_retries: int = Field(default=10, ge=1)
    skill_resolution_retry_base_seconds: float = Field(default=5.0, gt=0)
    skill_resolution_retry_max_seconds: float = Field(default=300.0, gt=0)
    skill_resolution_llm_enabled: bool = True
    skill_resolution_llm_max_pairs: int = Field(default=64, ge=1, le=256)
    skill_resolution_llm_batch_size: int = Field(default=16, ge=1, le=32)
    skill_resolution_llm_concurrency: int = Field(default=4, ge=1, le=16)
    skill_resolution_llm_exact_threshold: float = Field(
        default=0.95,
        ge=0.5,
        le=1.0,
    )
    skill_resolution_llm_contexts_per_skill: int = Field(
        default=5,
        ge=1,
        le=10,
    )
    skill_resolution_llm_max_prompt_chars: int = Field(
        default=24000,
        ge=4000,
        le=100000,
    )
    skill_resolution_llm_max_output_tokens: int = Field(
        default=4096,
        ge=512,
        le=16384,
    )
    skill_resolution_llm_max_continuation_pages: int = Field(
        default=16,
        ge=1,
        le=256,
    )
    skill_resolution_semantic_mode: Literal["off", "shadow", "candidate"] = "shadow"
    skill_resolution_semantic_top_k: int = Field(default=30, ge=1, le=50)
    matching_semantic_retrieval_mode: Literal["off", "shadow", "active"] = "shadow"
    matching_semantic_min_score: float = Field(default=0.45, ge=-1, le=1)
    recommendation_rag_enabled: bool = True
    recommendation_rag_top_k: int = Field(default=5, ge=1, le=12)
    job_semantic_search_mode: Literal["off", "shadow", "active"] = "active"
    job_semantic_search_candidate_k: int = Field(default=50, ge=5, le=200)
    graph_sync_poll_interval_seconds: float = Field(default=1.0, gt=0)
    graph_sync_lease_seconds: float = Field(default=300.0, gt=0)
    graph_sync_lease_renew_interval_seconds: float = Field(default=60.0, gt=0)
    graph_sync_max_retries: int = Field(default=10, ge=1)
    graph_sync_retry_base_seconds: float = Field(default=2.0, gt=0)
    graph_sync_retry_max_seconds: float = Field(default=300.0, gt=0)
    graph_projection_poll_interval_seconds: float = Field(default=3.0, gt=0)
    graph_projection_batch_size: int = Field(default=200, ge=1, le=1000)
    evidence_projection_poll_interval_seconds: float = Field(default=1.0, gt=0)
    evidence_projection_lease_seconds: float = Field(default=120.0, gt=0)
    evidence_projection_lease_renew_interval_seconds: float = Field(
        default=30.0,
        gt=0,
    )
    evidence_projection_max_retries: int = Field(default=10, ge=1)
    evidence_projection_batch_size: int = Field(default=64, ge=1, le=1000)
    evidence_projection_retry_base_seconds: float = Field(default=2.0, gt=0)
    evidence_projection_retry_max_seconds: float = Field(default=300.0, gt=0)
    resume_storage_path: Path = Path("runtime/resumes")
    graphrag_storage_path: Path = Path("runtime/graphrag")
    graphrag_query_timeout_seconds: float = Field(default=30.0, gt=0)
    graphrag_max_hops: int = Field(default=1, ge=1, le=2)
    graphrag_max_paths: int = Field(default=50, ge=1, le=500)
    resume_max_file_size_bytes: int = Field(default=10 * 1024 * 1024, ge=1)
    resume_worker_poll_interval_seconds: float = Field(default=1.0, gt=0)
    resume_worker_concurrency: int = Field(default=4, ge=1, le=32)
    resume_parse_lease_seconds: float = Field(default=300.0, gt=0)
    # 评测页真实验收管线（XH-202621）：三个按钮各自派 worker 真调生产抽取器跑冻结金标。
    evaluation_acceptance_dataset_dir: Path = (
        _REPOSITORY_ROOT / "data" / "gold" / "competition_acceptance_v1"
    )
    evaluation_acceptance_field_catalog: Path = (
        _REPOSITORY_ROOT / "configs" / "occupation_fields.yaml"
    )
    evaluation_acceptance_runs_path: Path = Path("runtime/evaluation-acceptance")
    evaluation_acceptance_jd_profile_scenario: LLMScenarioName = "acceptance_jd"
    evaluation_acceptance_resume_profile_scenario: LLMScenarioName = "acceptance_resume"
    evaluation_acceptance_poll_interval_seconds: float = Field(default=2.0, gt=0)
    evaluation_acceptance_lease_seconds: float = Field(default=900.0, gt=0)
    evaluation_acceptance_lease_renew_interval_seconds: float = Field(
        default=60.0, gt=0
    )
    evaluation_acceptance_max_attempts: int = Field(default=3, ge=1, le=10)
    evaluation_acceptance_jd_concurrency: int = Field(default=4, ge=1, le=40)
    evaluation_acceptance_resume_concurrency: int = Field(default=4, ge=1, le=40)
    evaluation_acceptance_jd_max_output_tokens: int = Field(default=10_000, ge=256)
    evaluation_acceptance_resume_max_output_tokens: int = Field(
        default=65_536, ge=256
    )
    agent_worker_poll_interval_seconds: float = Field(default=1.0, gt=0)
    agent_run_lease_seconds: float = Field(default=120.0, gt=0)
    agent_run_lease_renew_interval_seconds: float = Field(default=30.0, gt=0)
    agent_run_max_recoveries: int = Field(default=10, ge=1, le=100)
    agent_retry_base_seconds: float = Field(default=2.0, gt=0)
    agent_retry_max_seconds: float = Field(default=60.0, gt=0)
    agent_notification_delivery_enabled: bool = True
    agent_notification_poll_interval_seconds: float = Field(default=2.0, gt=0)
    agent_notification_max_delivery_attempts: int = Field(default=5, ge=1, le=20)
    agent_notification_webpush_gateway_url: str | None = None
    agent_notification_webpush_gateway_token: SecretStr | None = None
    agent_notification_webpush_public_key: str | None = None
    agent_notification_smtp_host: str | None = None
    agent_notification_smtp_port: int = Field(default=587, ge=1, le=65535)
    agent_notification_smtp_username: str | None = None
    agent_notification_smtp_password: SecretStr | None = None
    agent_notification_smtp_from: str | None = None
    agent_notification_smtp_starttls: bool = True
    agent_checkpoint_pool_min_size: int = Field(default=1, ge=1)
    agent_checkpoint_pool_max_size: int = Field(default=4, ge=1)
    agent_checkpoint_connect_timeout_seconds: float = Field(default=30.0, gt=0)
    agent_checkpoint_probe_timeout_seconds: float = Field(default=5.0, gt=0)
    agent_checkpoint_close_timeout_seconds: float = Field(default=5.0, gt=0)
    # Shared WebSearchService / Agent Tool data-source configuration.  The only
    # online search provider is DuckDuckGo; ``offline`` remains available for
    # deterministic tests and air-gapped deployments.
    agent_websearch_enabled: bool = True
    agent_websearch_provider: Literal["offline", "duckduckgo"] = "duckduckgo"
    agent_websearch_timeout_seconds: float = Field(default=8.0, gt=0, le=30)
    agent_websearch_duckduckgo_base_url: str = Field(
        default="https://html.duckduckgo.com/",
        min_length=1,
    )
    agent_websearch_fetch_timeout_seconds: float = Field(
        default=20.0,
        gt=0,
        le=60,
    )
    agent_websearch_max_response_bytes: int = Field(
        default=10 * 1024 * 1024,
        ge=64 * 1024,
        le=50 * 1024 * 1024,
    )
    agent_websearch_max_redirects: int = Field(default=5, ge=0, le=10)
    agent_websearch_cache_ttl_seconds: float = Field(
        default=15 * 60,
        ge=0,
        le=60 * 60,
    )
    agent_websearch_cache_max_bytes: int = Field(
        default=50 * 1024 * 1024,
        ge=0,
        le=250 * 1024 * 1024,
    )
    agent_websearch_max_concurrent_fetches: int = Field(
        default=8,
        ge=1,
        le=32,
    )
    agent_websearch_allow_fake_ip_proxy: bool = False
    agent_websearch_fake_ip_cidrs: str = Field(
        default="198.18.0.0/15,fdfe:dcba:9876::/48",
        min_length=1,
    )
    ocr_max_num_pages: int = Field(default=50, ge=1, le=1000)
    ocr_max_pixels_per_page: int = Field(
        default=25_000_000,
        ge=1,
        le=100_000_000,
    )
    ocr_document_timeout_seconds: float = Field(
        default=180.0,
        gt=0,
        le=1800,
    )

    auth_session_cookie_name: str = Field(
        default="artifex_session",
        min_length=1,
    )
    auth_csrf_cookie_name: str = Field(
        default="artifex_csrf",
        min_length=1,
    )
    auth_mode: AuthMode = "required"
    auth_dev_workspace_id: str = Field(default="ws_default", min_length=1)
    auth_dev_organization_id: str = Field(default="org_default", min_length=1)
    auth_session_ttl_seconds: int = Field(default=12 * 60 * 60, ge=300)
    auth_bootstrap_session_ttl_seconds: int = Field(default=15 * 60, ge=300)
    auth_bootstrap_credential_ttl_seconds: int = Field(default=2 * 60 * 60, ge=300)
    auth_invitation_ttl_seconds: int = Field(default=7 * 24 * 60 * 60, ge=300)
    auth_login_window_seconds: int = Field(default=5 * 60, ge=1)
    auth_login_account_attempt_limit: int = Field(default=5, ge=1)
    auth_login_ip_attempt_limit: int = Field(default=30, ge=1)
    auth_login_lockout_seconds: int = Field(default=15 * 60, ge=1)
    auth_cookie_secure: bool | None = None
    auth_bootstrap_credentials_path: Path = Path(
        "runtime/bootstrap/owner-credentials.json"
    )
    auth_enabled_methods: str = "password"

    feishu_app_id: str | None = None
    feishu_app_secret: SecretStr | None = None
    feishu_redirect_uri: str | None = None
    dingtalk_app_key: str | None = None
    dingtalk_app_secret: SecretStr | None = None
    dingtalk_redirect_uri: str | None = None
    wechat_app_id: str | None = None
    wechat_app_secret: SecretStr | None = None
    wechat_redirect_uri: str | None = None
    sso_state_ttl_seconds: int = Field(default=600, ge=60, le=1800)
    sso_http_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    sso_login_success_redirect_uri: str | None = None
    sso_bind_success_redirect_uri: str | None = None
    sso_error_redirect_uri: str | None = None

    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str
    neo4j_password: SecretStr
    neo4j_db: str

    qdrant_host: str = "localhost"
    qdrant_port: int = 6333
    qdrant_grpc_port: int | None = None
    qdrant_prefer_grpc: bool = False
    qdrant_https: bool = False
    qdrant_api_key: SecretStr | None = None
    qdrant_timeout_seconds: float = Field(default=10.0, gt=0)
    qdrant_sparse_bm25_enabled: bool = True
    qdrant_bm25_model: str = "Qdrant/bm25"
    qdrant_bm25_vector_name: str = "bm25"
    qdrant_dense_vector_name: str = "dense"

    # Apache Kafka (KRaft) Unified Outbox Event Bus (fed by Canal Outbox Event Router)
    kafka_enabled: bool = True
    kafka_bootstrap_servers: str = "localhost:9092"
    kafka_catalog_events_topic: str = "artifex.events.catalog"
    kafka_task_events_topic: str = "artifex.events.tasks"
    kafka_dlq_topic: str = "artifex.events.DLQ"
    kafka_qdrant_consumer_group: str = "artifex-qdrant-indexer"
    kafka_task_consumer_group: str = "artifex-python-task-dispatcher"
    kafka_qdrant_batch_size: int = Field(default=64, ge=1, le=512)

    # Embedding provider: OpenAI-compatible HTTP or local SentenceTransformer.
    embedding_enabled: bool = False
    embedding_backend: Literal["openai", "local"] = "openai"
    embedding_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    embedding_api_key: SecretStr | None = None
    embedding_model: str = "text-embedding-v4"
    embedding_dimension: int = Field(default=1024, ge=1)
    embedding_timeout_seconds: float = Field(default=30.0, gt=0)
    embedding_circuit_failure_threshold: int = Field(default=2, ge=1, le=100)
    embedding_circuit_cooldown_seconds: float = Field(default=30.0, gt=0, le=3600)
    embedding_local_device: str = "cpu"
    embedding_local_batch_size: int = Field(default=32, ge=1, le=512)
    embedding_local_cache_dir: str | None = None
    embedding_local_files_only: bool = True
    embedding_local_model_path: str | None = None
    embedding_local_query_prefix: str = ""
    embedding_local_document_prefix: str = ""
    evidence_qdrant_collection_name: str = Field(
        default="artifex_evidence",
        min_length=1,
        max_length=255,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$",
    )
    job_qdrant_collection_name: str = Field(
        default="artifex_job_search",
        min_length=1,
        max_length=255,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$",
    )
    skill_qdrant_collection_name: str = Field(
        default="artifex_skill_catalog",
        min_length=1,
        max_length=255,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$",
    )
    ecosystem_qdrant_collection_name: str = Field(
        default="artifex_ecosystem_evidence",
        min_length=1,
        max_length=255,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$",
    )

    db_dialect: Literal["mysql", "postgresql"] = "mysql"
    mysql_host: str = "localhost"
    mysql_port: int = 3306
    mysql_user: str = "artifex"
    mysql_password: SecretStr = SecretStr("")
    mysql_db: str = "artifex"
    mysql_pool_size: int = Field(default=30, ge=1)
    mysql_max_overflow: int = Field(default=10, ge=0)
    mysql_pool_timeout_seconds: float = Field(default=30.0, gt=0)
    mysql_pool_recycle_seconds: int = Field(default=1800, ge=1)

    # Legacy PostgreSQL fields retained as optional defaults for backward compatibility.
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_user: str = "artifex"
    postgres_password: SecretStr = SecretStr("")
    postgres_db: str = "artifex"
    # 常驻池 30 + 溢出 10 = 总容量 40。默认配置下内嵌 Worker 可同时占用的连接合计为
    # db_operation_concurrency 10 + resume_worker_concurrency 4
    # + role_capability_supplement_fetch_concurrency 8 = 22（见
    # embedded_worker_db_concurrency），全部落在常驻池内；常驻池余下 8 个加溢出 10 个
    # 留给 HTTP 请求和单通道 Worker（技能解析全局锁 + 短事务、状态刷新、来源发现、
    # 图同步/投影、证据投影、质量评分、通知投递）。40 仍远低于 PostgreSQL 默认
    # max_connections=100。旧默认 10 + 5 = 15 连 22 都装不下，会在抽取高峰期让
    # 其他 Worker 在 pool_timeout 上排队。
    postgres_pool_size: int = Field(default=30, ge=1)
    postgres_max_overflow: int = Field(default=10, ge=0)
    postgres_pool_timeout_seconds: float = Field(default=30.0, gt=0)
    postgres_pool_recycle_seconds: int = Field(default=1800, ge=1)

    @field_validator(
        "feishu_app_id",
        "feishu_app_secret",
        "feishu_redirect_uri",
        "dingtalk_app_key",
        "dingtalk_app_secret",
        "dingtalk_redirect_uri",
        "wechat_app_id",
        "wechat_app_secret",
        "wechat_redirect_uri",
        "sso_login_success_redirect_uri",
        "sso_bind_success_redirect_uri",
        "sso_error_redirect_uri",
        mode="before",
    )
    @classmethod
    def empty_sso_setting_is_unset(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("status_fetch_proxy_url", mode="before")
    @classmethod
    def empty_status_fetch_proxy_is_unset(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("ecosystem_trend_scan_sources", mode="before")
    @classmethod
    def normalize_ecosystem_trend_sources(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        sources = tuple(
            dict.fromkeys(
                item.strip().casefold() for item in value.split(",") if item.strip()
            )
        )
        if not sources:
            raise ValueError("ecosystem_trend_scan_sources 不得为空")
        return ",".join(sources)

    @field_validator("ecosystem_trend_homebrew_api_base_url", mode="before")
    @classmethod
    def normalize_homebrew_api_base_url(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        normalized = value.strip().rstrip("/")
        parsed = urlsplit(normalized)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError(
                "ecosystem_trend_homebrew_api_base_url 必须是无账号、查询参数和片段的 HTTPS URL"
            )
        return normalized

    @field_validator("ecosystem_trend_homebrew_fallback_api_base_urls", mode="before")
    @classmethod
    def normalize_homebrew_fallback_api_base_urls(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        return ",".join(
            dict.fromkeys(
                str(cls.normalize_homebrew_api_base_url(item))
                for item in value.split(",")
                if item.strip()
            )
        )

    @field_validator(
        "llm_acceptance_jd_profile",
        "llm_acceptance_resume_profile",
        mode="before",
    )
    @classmethod
    def blank_acceptance_profile_means_fallback(cls, value: object) -> object:
        # ``ARTIFEX_LLM_ACCEPTANCE_*_PROFILE=`` in a .env file is the documented way
        # to say "same as production"; an empty string must not fail validation.
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @model_validator(mode="after")
    def validate_runtime_limits(self) -> "Settings":
        try:
            self._llm_catalog = load_llm_catalog(self.llm_config_file)
            # Resolve every configured scene during startup.  A typo, a missing
            # profile, or a missing model must never wait until a worker calls
            # the provider hours later.
            for scenario in LLM_SCENARIOS:
                self.llm_profile(scenario)
        except LLMConfigurationError as error:
            raise ValueError(str(error)) from error
        retrieval_collections = (
            self.evidence_qdrant_collection_name,
            self.job_qdrant_collection_name,
            self.skill_qdrant_collection_name,
            self.ecosystem_qdrant_collection_name,
        )
        if len(set(retrieval_collections)) != len(retrieval_collections):
            raise ValueError(
                "evidence, job, skill and ecosystem Qdrant collections must be distinct"
            )
        if (
            self.extraction_lease_renew_interval_seconds
            >= self.extraction_lease_seconds
        ):
            raise ValueError(
                "extraction_lease_renew_interval_seconds 必须小于 "
                "extraction_lease_seconds"
            )
        if (
            self.graph_sync_lease_renew_interval_seconds
            >= self.graph_sync_lease_seconds
        ):
            raise ValueError(
                "graph_sync_lease_renew_interval_seconds 必须小于 "
                "graph_sync_lease_seconds"
            )
        if (
            self.evidence_projection_lease_renew_interval_seconds
            >= self.evidence_projection_lease_seconds
        ):
            raise ValueError(
                "evidence_projection_lease_renew_interval_seconds 必须小于 "
                "evidence_projection_lease_seconds"
            )
        if (
            self.status_refresh_lease_renew_interval_seconds
            >= self.status_refresh_lease_seconds
        ):
            raise ValueError(
                "status_refresh_lease_renew_interval_seconds 必须小于 "
                "status_refresh_lease_seconds"
            )
        if (
            self.source_discovery_lease_renew_interval_seconds
            >= self.source_discovery_lease_seconds
        ):
            raise ValueError(
                "source_discovery_lease_renew_interval_seconds 必须小于 "
                "source_discovery_lease_seconds"
            )
        if (
            self.role_capability_supplement_lease_renew_interval_seconds
            >= self.role_capability_supplement_lease_seconds
        ):
            raise ValueError(
                "role_capability_supplement_lease_renew_interval_seconds 必须小于 "
                "role_capability_supplement_lease_seconds"
            )
        if self.status_fetch_total_timeout_seconds < max(
            self.status_fetch_connect_timeout_seconds,
            self.status_fetch_read_timeout_seconds,
        ):
            raise ValueError(
                "status_fetch_total_timeout_seconds 不能小于连接或读取超时"
            )
        if self.status_fetch_proxy_url is not None:
            _validate_status_fetch_proxy_url(
                self.status_fetch_proxy_url.get_secret_value()
            )
        if self.agent_run_lease_renew_interval_seconds >= self.agent_run_lease_seconds:
            raise ValueError(
                "agent_run_lease_renew_interval_seconds 必须小于 "
                "agent_run_lease_seconds"
            )
        if self.agent_retry_max_seconds < self.agent_retry_base_seconds:
            raise ValueError(
                "agent_retry_max_seconds 必须大于等于 agent_retry_base_seconds"
            )
        if self.agent_checkpoint_pool_max_size < self.agent_checkpoint_pool_min_size:
            raise ValueError(
                "agent_checkpoint_pool_max_size 必须大于等于 "
                "agent_checkpoint_pool_min_size"
            )
        pool_capacity = self.postgres_pool_size + self.postgres_max_overflow
        if pool_capacity < 2:
            raise ValueError(
                "PostgreSQL 连接池总容量至少为 2，以便技能解析锁与短事务并行"
            )
        if self.db_operation_concurrency > pool_capacity:
            raise ValueError(
                "db_operation_concurrency 不能大于 PostgreSQL 连接池总容量"
            )
        normalized_environment = self.environment.lower()
        production = normalized_environment in {"production", "prod"}
        if self.auth_session_cookie_name == self.auth_csrf_cookie_name:
            raise ValueError(
                f"{AuthErrorCode.AUTH_METHOD_CONFIGURATION_INVALID.value}: "
                "会话 Cookie 与 CSRF Cookie 名称不能相同"
            )
        enabled_methods = parse_auth_methods(self.auth_enabled_methods)
        required_sso_settings = {
            AuthMethod.FEISHU: (
                ("ARTIFEX_FEISHU_APP_ID", self.feishu_app_id),
                ("ARTIFEX_FEISHU_APP_SECRET", self.feishu_app_secret),
                ("ARTIFEX_FEISHU_REDIRECT_URI", self.feishu_redirect_uri),
            ),
            AuthMethod.DINGTALK: (
                ("ARTIFEX_DINGTALK_APP_KEY", self.dingtalk_app_key),
                ("ARTIFEX_DINGTALK_APP_SECRET", self.dingtalk_app_secret),
                ("ARTIFEX_DINGTALK_REDIRECT_URI", self.dingtalk_redirect_uri),
            ),
            AuthMethod.WECHAT: (
                ("ARTIFEX_WECHAT_APP_ID", self.wechat_app_id),
                ("ARTIFEX_WECHAT_APP_SECRET", self.wechat_app_secret),
                ("ARTIFEX_WECHAT_REDIRECT_URI", self.wechat_redirect_uri),
            ),
        }
        for method in enabled_methods:
            if method is AuthMethod.PASSWORD:
                continue
            missing = [
                name
                for name, value in required_sso_settings[method]
                if not _has_configured_value(value)
            ]
            if missing:
                raise ValueError(
                    f"{AuthErrorCode.AUTH_METHOD_CONFIGURATION_INVALID.value}: "
                    f"{method.value} 缺少配置: {', '.join(missing)}"
                )
        redirect_settings = {
            "ARTIFEX_FEISHU_REDIRECT_URI": self.feishu_redirect_uri,
            "ARTIFEX_DINGTALK_REDIRECT_URI": self.dingtalk_redirect_uri,
            "ARTIFEX_WECHAT_REDIRECT_URI": self.wechat_redirect_uri,
            "ARTIFEX_SSO_LOGIN_SUCCESS_REDIRECT_URI": (
                self.sso_login_success_redirect_uri
            ),
            "ARTIFEX_SSO_BIND_SUCCESS_REDIRECT_URI": (
                self.sso_bind_success_redirect_uri
            ),
            "ARTIFEX_SSO_ERROR_REDIRECT_URI": self.sso_error_redirect_uri,
        }
        for name, value in redirect_settings.items():
            if value is not None:
                _validate_redirect_uri(name, value, production=production)
        if self.embedded_workers_enabled is None:
            self.embedded_workers_enabled = normalized_environment == "development"
        if self.embedded_workers_enabled:
            # 所有内嵌 Worker 共用同一个 SQLAlchemy 连接池，只校验
            # db_operation_concurrency 会漏掉简历解析和补充采集各自的并发。
            budget = self.embedded_worker_db_concurrency()
            budget_total = sum(budget.values())
            if budget_total > pool_capacity:
                breakdown = " + ".join(
                    f"{name} {value}" for name, value in budget.items()
                )
                raise ValueError(
                    f"内嵌 Worker 可同时占用的 PostgreSQL 连接数合计 {budget_total}"
                    f"（{breakdown}）大于连接池总容量 {pool_capacity}"
                    f"（postgres_pool_size {self.postgres_pool_size} + "
                    f"postgres_max_overflow {self.postgres_max_overflow}）；"
                    "请调大连接池或调低对应并发"
                )
        if (
            self.auth_mode == "dev_auto_login"
            and self.environment.lower() != "development"
        ):
            raise ValueError("auth_mode=dev_auto_login 仅允许在 development 环境启用")
        if self.auth_cookie_secure is None:
            self.auth_cookie_secure = production
        elif production and not self.auth_cookie_secure:
            raise ValueError("生产环境必须启用 auth_cookie_secure")
        return self

    @property
    def llm_catalog(self) -> LLMCatalog:
        """The validated single source of truth for LLM providers and models."""
        return self._llm_catalog

    def _scenario_profile_name(self, scenario: LLMScenarioName) -> str:
        """Profile (or ``provider/model``) routed to one scene, honouring fallbacks."""
        configured = getattr(self, f"llm_{scenario}_profile")
        if isinstance(configured, str) and configured.strip():
            return configured.strip()
        fallback = _ACCEPTANCE_SCENARIO_FALLBACKS.get(scenario)
        if fallback is None:
            raise ValueError(f"LLM 场景 {scenario!r} 没有配置 profile")
        return str(getattr(self, f"llm_{fallback}_profile"))

    def llm_profile(self, scenario: LLMScenarioName) -> LLMProfileSettings:
        """Return the explicitly routed LLM configuration for one scene."""
        profile_name = self._scenario_profile_name(scenario)
        try:
            resolved = self._llm_catalog.resolve(profile_name)
        except LLMConfigurationError as error:
            raise ValueError(
                f"LLM 场景 {scenario!r} 的 profile {profile_name!r} 无法解析: {error}"
            ) from error
        return _profile_settings(resolved)

    def llm_available_models(
        self,
        scenario: LLMScenarioName,
    ) -> tuple[LLMProfileSettings, ...]:
        """Return enabled models usable by the scenario's existing provider client."""

        profile_name = self._scenario_profile_name(scenario)
        try:
            resolved = self._llm_catalog.available_models_for_profile(profile_name)
        except LLMConfigurationError as error:
            raise ValueError(
                f"LLM 场景 {scenario!r} 的可用模型目录无法解析: {error}"
            ) from error
        return tuple(_profile_settings(item) for item in resolved)

    def embedded_worker_db_concurrency(self) -> dict[str, int]:
        """内嵌 Worker 各自可同时持有 PostgreSQL Session 的上限，按设置项列出。

        只统计在并发范围内真正打开 Session 的设置：

        - ``db_operation_concurrency``：ImportWorker 的全部数据库操作都经此信号量；
        - ``resume_worker_concurrency``：每个并行解析任务在领取、推进阶段、召回和
          保存时各自开启短事务；
        - ``role_capability_supplement_fetch_concurrency``：每个并行抓取在信号量内
          用独立短事务写回 retrieval 状态，仅在补充采集启用时计入。

        不计入：``extraction_task_concurrency``（仅调度）、``llm_concurrency`` 与
        ``skill_resolution_llm_concurrency``（仅 LLM 调用，Session 已释放）、
        ``ecosystem_trend_scan_source_concurrency``（信号量内只抓网页，缓存与结果在
        采集结束后用单个 Session 写入）、status_fetch/agent_websearch 并发（仅网络）、
        ``agent_checkpoint_pool_*``（独立 psycopg 池）。单通道 Worker 与 HTTP 请求
        各占一个连接，由连接池余量覆盖。
        """

        budget = {
            "db_operation_concurrency": self.db_operation_concurrency,
            "resume_worker_concurrency": self.resume_worker_concurrency,
        }
        if self.role_capability_web_supplement_enabled:
            budget["role_capability_supplement_fetch_concurrency"] = (
                self.role_capability_supplement_fetch_concurrency
            )
        return budget

    @property
    def import_worker_concurrency(self) -> int:
        """Backward-compatible name for the scheduler concurrency."""
        return self.extraction_task_concurrency

    @property
    def import_worker_stale_after_seconds(self) -> float:
        """Backward-compatible name for the extraction lease duration."""
        return self.extraction_lease_seconds

    @property
    def enabled_auth_methods(self) -> tuple[AuthMethod, ...]:
        return parse_auth_methods(self.auth_enabled_methods)


def _profile_settings(resolved: LLMResolvedProfile) -> LLMProfileSettings:
    """Project one validated catalogue route into the runtime settings model."""

    return LLMProfileSettings(
        profile_id=resolved.profile_id,
        provider_id=resolved.provider_id,
        catalog_model_id=resolved.catalog_model_id,
        name=resolved.name,
        api=resolved.api,
        base_url=resolved.base_url,
        api_key=resolved.api_key,
        model=resolved.model,
        timeout_seconds=resolved.timeout_seconds,
        max_retries=resolved.max_retries,
        temperature=resolved.temperature,
        seed=resolved.seed,
        request_max_output_tokens=resolved.request_max_output_tokens,
        route_config_version=resolved.route_config_version,
        thinking_enabled=resolved.thinking_enabled,
        reasoning_effort=resolved.reasoning_effort,
        supported_reasoning_efforts=resolved.supported_reasoning_efforts,
        headers=resolved.headers,
        body=resolved.body,
        cost=resolved.cost,
        context_window=resolved.context_window,
        max_output_tokens=resolved.max_output_tokens,
        variant_id=resolved.variant_id,
        request_settings=resolved.request_settings,
    )


def _has_configured_value(value: str | SecretStr | None) -> bool:
    if isinstance(value, SecretStr):
        return bool(value.get_secret_value().strip())
    return bool(value and value.strip())


def _validate_redirect_uri(
    name: str,
    value: str,
    *,
    production: bool,
) -> None:
    parsed = urlsplit(value)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
    ):
        raise ValueError(
            f"{AuthErrorCode.AUTH_METHOD_CONFIGURATION_INVALID.value}: "
            f"{name} 必须是无片段的绝对 HTTP(S) URL"
        )
    if production and parsed.scheme != "https":
        raise ValueError(
            f"{AuthErrorCode.AUTH_METHOD_CONFIGURATION_INVALID.value}: "
            f"生产环境中的 {name} 必须使用 HTTPS"
        )


def _validate_status_fetch_proxy_url(value: str) -> None:
    parsed = urlsplit(value)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("status_fetch_proxy_url 必须是本机回环 HTTP(S) 代理 URL")
    try:
        port = parsed.port
    except ValueError as error:
        raise ValueError("status_fetch_proxy_url 端口无效") from error
    if port is None:
        raise ValueError("status_fetch_proxy_url 必须显式指定端口")
    host = parsed.hostname.rstrip(".").lower()
    if host == "localhost":
        return
    try:
        address = ipaddress.ip_address(host)
    except ValueError as error:
        raise ValueError("status_fetch_proxy_url 只允许本机回环代理") from error
    if not address.is_loopback:
        raise ValueError("status_fetch_proxy_url 只允许本机回环代理")


__all__ = [
    "AuthMode",
    "LLMScenarioName",
    "LLM_SCENARIOS",
    "LLMProfileSettings",
    "ReasoningEffort",
    "LoggingSettings",
    "Settings",
]
