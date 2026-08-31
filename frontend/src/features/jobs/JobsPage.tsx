import { ThemedSelect } from '../../components/forms/ThemedSelect'
import {
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import {
  BriefcaseBusiness,
  History,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
  TrendingUp,
} from 'lucide-react'
import {
  ResourceEmpty,
  ResourceDrawer,
  ResourceFeedback,
  ResourcePageHeader,
  ResourcePagination,
} from '../../components/workspace/ResourceWorkspace'
import { ApiRequestError } from '../../api/client'
import { getOccupationFields, type OccupationField } from '../fields/api'
import { getSkills, type SkillItem } from '../skills/api'
import {
  archiveJob,
  createJob,
  generateEmergingJob,
  getJob,
  getJobs,
  getLatestEcosystemTrends,
  getLatestGenerationTrends,
  optimizeJob,
  unarchiveJob,
  updateJob,
  type EcosystemTrendSnapshot,
  type EcosystemTrendTopic,
  type JobDetail,
  type JobLevel,
  type JobOptimizationResult,
  type JobPage,
  type JobSummary,
  type ReviewStatus,
} from './api'
import {
  JobInformationForm,
  type JobFormDraft,
} from './JobInformationForm'
import {
  makeEmptyJobFormDraft,
  makeJobFormDraftFromDetail,
  makeJobFormDraftFromExtraction,
  toCreateJobInput,
  toExtractionPayload,
} from './jobFormModel'
import {
  createIdempotencyKey,
  getCurrentExtraction,
  getCurrentExtractionEvidence,
  updateCurrentExtraction,
} from './extractionApi'
import { getJobErrorMessage, isJobConflict } from './jobErrors'
import { CapabilityProfilePanel } from './CapabilityProfilePanel'
import { EcosystemEvidenceDrawer } from './EcosystemEvidenceDrawer'
import './JobsPage.css'

type JobsPageProps = {
  initialJobId?: string
  /** Mirrors the server's catalog.edit guard on POST/PATCH /jobs. */
  canEdit?: boolean
  onJobSelected?: (jobId: string) => void
  onJobClosed?: () => void
  onOpenEvidenceQuality?: (jobId: string) => void
  onOpenVersionManagement?: (jobId: string) => void
}

type ListState =
  | { status: 'loading' }
  | { status: 'success'; data: JobPage }
  | { status: 'error'; message: string }

type DetailState =
  | { status: 'loading'; jobId: string }
  | { status: 'success'; jobId: string; data: JobDetail }
  | { status: 'error'; jobId: string; message: string }

type JobEditorState =
  | { status: 'loading'; jobId: string; fallback: JobFormDraft }
  | { status: 'ready'; jobId: string; revisionNo: number; draft: JobFormDraft }
  | { status: 'error'; jobId: string; fallback: JobFormDraft; message: string }

type EcosystemTrendState =
  | { status: 'idle' | 'loading' }
  | { status: 'success'; data: EcosystemTrendSnapshot }
  | { status: 'empty' | 'error'; message: string }

type ArchiveTarget = {
  jobId: string
  jobName: string
  action: 'archive' | 'unarchive'
}

type JobSummaryLike = Pick<JobSummary, 'job_id' | 'job_name' | 'status'>

const levelLabels: Record<JobLevel, string> = {
  intern: '实习',
  junior: '初级',
  intermediate: '中级',
  senior: '高级',
  expert: '专家',
}

const statusLabels: Record<ReviewStatus, string> = {
  draft: '草稿',
  needs_review: '待审核',
  approved: '已批准',
  rejected: '已驳回',
  published: '已发布',
  archived: '已归档',
}

const sourceTypeLabels: Record<JobDetail['sources'][number]['source_type'], string> = {
  job_board: '招聘平台',
  company_site: '企业官网',
  public_dataset: '公开数据集',
  industry_report: '行业报告',
  technical_community: '技术社区',
  manual: '人工录入',
  resume_sample: '简历样本',
}

const ecosystemSourceLabels: Record<string, string> = {
  cnblogs: '博客园',
  csdn: '开发者社区',
  gitee: '码云',
  github: '开源社区',
  gitlab: '代码协作',
  homebrew: '软件包社区',
  juejin: '掘金',
  pypi: '软件包索引',
  reddit: '技术论坛',
  v2ex: '创意社区',
}

const ecosystemCapabilityLabels: Record<string, string> = {
  cap_agent_system_engineering: '智能体系统工程',
  cap_agent_tool_integration: '智能体工具与服务集成',
  cap_ai_assisted_development: '智能辅助软件开发',
  cap_ai_infrastructure_architecture: '智能基础设施架构',
  cap_ai_interaction_integration: '智能交互与流式集成',
  cap_ai_workload_operations: '智能工作负载部署与运维',
  cap_cloud_native_delivery: '云原生交付协作',
  cap_cloud_platform_architecture: '云平台架构与治理',
  cap_cloud_supply_chain_governance: '云软件供应链治理',
  cap_edge_ai_deployment: '边缘智能部署',
  cap_edge_model_optimization: '端侧模型优化',
  cap_embedded_rust: '嵌入式内存安全开发',
  cap_embedding_data_pipeline: '向量数据管线',
  cap_frontend_application_architecture: '现代前端应用架构',
  cap_lakehouse_analytics: '湖仓分析工作流',
  cap_llm_inference_optimization: '大模型推理优化',
  cap_llm_inference_serving: '大模型推理服务',
  cap_llm_service_integration: '大模型服务集成',
  cap_memory_safe_systems: '内存安全系统工程',
  cap_modern_data_processing: '现代数据处理与湖仓',
  cap_modern_observability: '现代可观测性',
  cap_model_serving_operations: '模型服务与推理运维',
  cap_observability_architecture: '可观测性架构',
  cap_platform_engineering: '平台工程与自动化交付',
  cap_retrieval_augmented_systems: '检索增强系统',
  cap_rust_backend_engineering: '高性能后端系统工程',
  cap_rust_systems_engineering: '高性能系统编程',
  cap_secure_software_delivery: '安全软件交付',
  cap_service_observability: '服务可观测性',
  cap_software_supply_chain_security: '软件供应链安全',
  cap_vector_retrieval_integration: '向量检索服务集成',
}

const ecosystemLifecycleLabels: Record<EcosystemTrendTopic['lifecycle_state'], string> = {
  discovered: '已发现',
  emerging: '萌芽',
  rising: '上升',
  established: '成熟',
  stable: '稳定',
  declining: '回落',
  dormant: '休眠',
  obsolete: '退出',
}

const ecosystemRelationLabels: Record<
  NonNullable<EcosystemTrendTopic['job_relevance']>['role_relation'],
  string
> = {
  DIRECT: '核心',
  ADJACENT: '协同',
  INFRASTRUCTURE: '支撑',
  TOOL: '辅助',
  DOMAIN_DEPENDENCY: '领域',
}

const ecosystemRoleFamilyLabels: Record<string, string> = {
  ai_engineer: '人工智能研发',
  backend: '后端研发',
  cloud_architect: '云架构',
  cybersecurity: '网络与信息安全',
  data_analyst: '数据分析',
  data_engineer: '数据工程',
  devops: '运维与平台工程',
  embedded: '嵌入式研发',
  frontend: '前端研发',
  mlops: '模型平台工程',
  quality_assurance: '测试与质量工程',
  search_recommendation: '搜索与推荐算法',
  software_engineer: '软件研发',
}

const levels = Object.keys(levelLabels) as JobLevel[]

const percent = (value: number): string => `${Math.round(value * 100)}%`

/**
 * 必备技能与加分技能分开呈现。服务端在 required_skills / preferred_skills 两个数组里
 * 返回它们，把两者合并会丢掉岗位定义中「必备 vs 加分」这一关键区分。
 */
function JobSkillGroup({
  title,
  hint,
  skills,
}: {
  title: string
  hint: string
  skills: JobDetail['required_skills']
}): ReactNode {
  return (
    <section className="jobs-page__skill-group">
      <h4>
        {title}
        <span className="jobs-page__skill-count">{skills.length}</span>
      </h4>
      <p className="jobs-page__skill-hint">{hint}</p>
      {skills.length ? (
        <ul className="jobs-page__skill-list">
          {skills.map((skill) => (
            <li key={skill.skill_id}>
              <div className="jobs-page__skill-head">
                <strong>{skill.skill_name}</strong>
                <span className="jobs-page__skill-category">{skill.category_name}</span>
                <span className="jobs-page__skill-metrics">
                  权重 {percent(skill.weight)} · 置信度 {percent(skill.confidence)}
                </span>
              </div>
              <div
                className="jobs-page__skill-weight"
                role="img"
                aria-label={`${skill.skill_name} 权重 ${percent(skill.weight)}`}
              >
                <span style={{ inlineSize: percent(skill.weight) }} />
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p>暂无{title}。</p>
      )}
    </section>
  )
}
const statusFilterOptions: Array<{ value: ReviewStatus | ''; label: string }> = [
  { value: '', label: '全部状态' },
  { value: 'published', label: '已发布' },
  { value: 'archived', label: '已归档' },
]

function isJobEditorConflict(error: unknown): boolean {
  return (
    isJobConflict(error) ||
    (error instanceof ApiRequestError && (
      error.status === 409 ||
      error.code === 'EXTRACTION_REVISION_CONFLICT' ||
      error.code === 'EXTRACTION_IDEMPOTENCY_CONFLICT'
    ))
  )
}

function getJobEditorErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    if (error.code === 'EXTRACTION_REVISION_CONFLICT') {
      return '岗位已更新，本次修改未保存。请刷新后重试。'
    }
    if (error.code === 'EXTRACTION_IDEMPOTENCY_CONFLICT') {
      return '本次修改已失效，请重新打开岗位后重试。'
    }
    if (error.code === 'EXTRACTION_VALIDATION_FAILED') {
      return `岗位信息校验失败：${error.message}`
    }
  }
  return getJobErrorMessage(error)
}

function getJobOptimizationErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    if (error.code === 'JOB_OPTIMIZATION_LLM_UNAVAILABLE' || error.status === 503) {
      return `能力更新暂不可用，未发布新版本：${error.message}`
    }
    if (error.code === 'JOB_OPTIMIZATION_CONFLICT' || error.status === 409) {
      return '岗位已更新，本次修改未保存。请刷新岗位后重试。'
    }
    if (error.code === 'JOB_OPTIMIZATION_INVALID') {
      return `岗位相关证据或模型输出未通过校验：${error.message}`
    }
    if (error.code === 'NETWORK_ERROR') {
      return '更新请求连接中断，请先刷新岗位版本核对是否已经发布，再重新发起更新。'
    }
  }
  return getJobErrorMessage(error)
}

const qualityDimensions: Array<{
  key: 'data_record_score' | 'content_quality_score' | 'extraction_evidence_score' | 'temporal_score' | 'content_independence_score'
  label: string
}> = [
  { key: 'data_record_score', label: '数据记录质量' },
  { key: 'content_quality_score', label: '内容质量' },
  { key: 'extraction_evidence_score', label: '抽取证据质量' },
  { key: 'temporal_score', label: '时效性' },
  { key: 'content_independence_score', label: '内容独立性' },
]

function formatQualityScore(value: number | null): string {
  if (value === null) return '—'
  return Number.isInteger(value) ? String(value) : value.toFixed(1)
}

const qualityStatusLabels = {
  scored: '已评分',
  partial: '部分评分',
  not_assessed: '未评测',
  expired: '已过期',
} as const

function JobQualityScorePanel({
  scores,
}: {
  scores: JobDetail['quality_scores']
}): ReactNode {
  if (!scores) {
    return (
      <section className="jobs-page__quality jobs-page__quality--empty" aria-labelledby="job-quality-heading">
        <h4 id="job-quality-heading">JD 质量评分</h4>
        <p>当前岗位版本还没有可用的评分。完成 JD 解析和评测后，这里会显示总分与各维度分数。</p>
      </section>
    )
  }

  const displayedTotal = scores.jd_overall_score ?? scores.jd_snapshot_quality_score
  const displayedTotalLabel = scores.jd_overall_score === null ? '静态快照分' : '综合分'

  return (
    <section className="jobs-page__quality" aria-labelledby="job-quality-heading">
      <div className="jobs-page__quality-head">
        <div>
          <h4 id="job-quality-heading">JD 质量评分</h4>
          <p className="jobs-page__quality-caption">
            {qualityStatusLabels[scores.score_status]} · 规则 {scores.rubric_version}
          </p>
        </div>
        <div className="jobs-page__quality-total" aria-label={`JD ${displayedTotalLabel} ${formatQualityScore(displayedTotal)} 分`}>
          <span>{displayedTotalLabel}</span>
          <strong>{formatQualityScore(displayedTotal)}</strong>
          <span>/ 100</span>
        </div>
      </div>
      <ol className="jobs-page__quality-list">
        {qualityDimensions.map((dimension) => {
          const score = scores[dimension.key]
          const width = score === null ? 0 : Math.min(100, Math.max(0, score))
          return (
            <li key={dimension.key}>
              <div className="jobs-page__quality-dimension-head">
                <span>{dimension.label}</span>
                <strong>{formatQualityScore(score)} 分</strong>
              </div>
              <div
                className="jobs-page__quality-bar"
                role="progressbar"
                aria-label={dimension.label}
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={score ?? undefined}
              >
                <span style={{ inlineSize: `${width}%` }} />
              </div>
            </li>
          )
        })}
      </ol>
      <p className="jobs-page__quality-meta">
        评测时间：{formatDateTime(scores.score_as_of)} · 快照评测 ID：<code>{scores.snapshot_evaluation_id}</code>
        {' · '}岗位状态：{scores.observed_status}
        {scores.status_observed_at ? `（${formatDateTime(scores.status_observed_at)}）` : ''}
      </p>
    </section>
  )
}

function formatDateTime(value: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat('zh-CN', {
        dateStyle: 'medium',
        timeStyle: 'short',
      }).format(date)
}

function formatJobSources(
  sources: JobDetail['sources'] | null | undefined,
): string {
  if (!Array.isArray(sources) || sources.length === 0) return '人工维护'
  const nameCounts = new Map<string, number>()
  for (const source of sources) {
    nameCounts.set(source.source_name, (nameCounts.get(source.source_name) ?? 0) + 1)
  }
  return sources.map((source) => (
    (nameCounts.get(source.source_name) ?? 0) > 1
      ? `${source.source_name}（${sourceTypeLabels[source.source_type] ?? '其他来源'}）`
      : source.source_name
  )).join('、')
}

function formatTrendTime(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat('zh-CN', {
        month: 'numeric',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      }).format(date)
}

function formatEcosystemCapability(topic: EcosystemTrendTopic): string {
  const capabilityId = topic.job_relevance?.capability_id ?? topic.capability_id
  const capabilityName = topic.job_relevance?.capability_name ?? topic.capability_name
  const knownLabel = ecosystemCapabilityLabels[capabilityId]
  if (knownLabel) return knownLabel

  return capabilityName
    .replace(/\bLLMs?\b/gi, '大模型')
    .replace(/\bAgents?\b/gi, '智能体')
    .replace(/\bGitOps\b/gi, '自动化交付')
    .replace(/\bLakehouse\b/gi, '湖仓')
    .replace(/\bTinyML\b/gi, '微型机器学习')
    .replace(/\bRAG\b/gi, '检索增强')
    .replace(/\bAI\b/gi, '智能')
    .replace(/[A-Za-z][A-Za-z\d.+#/-]*/g, '')
    .replace(/\s+/g, ' ')
    .trim() || '前沿技术能力'
}

function formatEcosystemTrendDetails(
  topic: EcosystemTrendTopic,
  topics: EcosystemTrendTopic[],
): string {
  const details = [`阶段：${ecosystemLifecycleLabels[topic.lifecycle_state]}`]
  const parent = topics.find((candidate) => candidate.topic_id === topic.parent_topic_id)

  if (parent) {
    details.push(`上级：${parent.canonical_name || parent.topic_name}`)
  } else if (topic.parent_topic_id && topic.ecosystems.length > 0) {
    details.push(`技术生态：${topic.ecosystems.join('、')}`)
  }
  if (topic.concepts.length > 0) {
    details.push(`关联概念：${topic.concepts.slice(0, 3).join('、')}`)
  }
  if (topic.use_cases.length > 0) {
    details.push(`使用场景：${topic.use_cases.slice(0, 2).join('、')}`)
  }
  if (topic.score_breakdown) {
    details.push(`趋势评分：${percent(topic.score_breakdown.total_score)}`)
  }
  if (topic.job_relevance?.usage_scenario) {
    details.push(`岗位关联：${topic.job_relevance.usage_scenario}`)
  }

  return details.join(' · ')
}

function formatEmptyJobTrendMessage(snapshot: EcosystemTrendSnapshot): string {
  if (snapshot.job_match?.status === 'unsupported_role') {
    return '当前岗位不属于技术热点自动更新范围，岗位本身可正常使用。'
  }
  if (snapshot.job_match?.status === 'no_relevant_topics') {
    const family = snapshot.job_match.role_family
      ? ecosystemRoleFamilyLabels[snapshot.job_match.role_family] ?? '技术'
      : '技术'
    return `已识别为${family}岗位，但本批热点没有同时通过相关性与证据门槛的更新项。`
  }
  return '当前没有通过岗位相关性与证据校验的可更新热点。'
}

function formatJobTrendSubmitLabel(snapshot: EcosystemTrendSnapshot): string {
  if (snapshot.topics.length > 0) return '确认更新'
  return snapshot.job_match?.status === 'unsupported_role'
    ? '当前岗位不适用'
    : '暂无可更新项'
}

function JobOptimizationResultPanel({ result }: { result: JobOptimizationResult }) {
  const addedSkillCount = result.skills.filter((skill) => skill.action === 'add').length

  return (
    <section
      className="jobs-page__optimization-result"
      aria-labelledby="job-optimization-result-heading"
    >
      <div className="jobs-page__optimization-result-heading">
        <div>
          <h4 id="job-optimization-result-heading">能力更新结果</h4>
          <p>{result.change_summary}</p>
        </div>
        <span className={`rw-pill${result.changed ? ' rw-pill--published' : ''}`}>
          {result.changed ? '已发布' : '无内容变化'}
        </span>
      </div>

      <dl className="jobs-page__optimization-facts">
        <div>
          <dt>岗位版本</dt>
          <dd>v{result.previous_version} → v{result.version}</dd>
        </div>
        <div>
          <dt>模型审核</dt>
          <dd>{result.model_name}</dd>
        </div>
        <div>
          <dt>处理耗时</dt>
          <dd>{(result.latency_ms / 1000).toFixed(1)} 秒</dd>
        </div>
        <div>
          <dt>技能变动</dt>
          <dd>新增 {addedSkillCount} · 移除 {result.removed_skills.length}</dd>
        </div>
        <div>
          <dt>抽取修订</dt>
          <dd>{result.extraction_revision_no ? `r${result.extraction_revision_no}` : '—'}</dd>
        </div>
        <div>
          <dt>模型调用</dt>
          <dd>{result.llm_requests} 次 · {result.input_tokens + result.output_tokens} tokens</dd>
        </div>
      </dl>

      <div className="jobs-page__optimization-block">
        <strong>优化后岗位定义</strong>
        <p>{result.definition}</p>
      </div>

      <div className="jobs-page__optimization-block">
        <strong>优化后技能列表（{result.skills.length}）</strong>
        {result.skills.length ? (
          <ul className="jobs-page__optimization-skill-list">
            {result.skills.map((skill) => (
              <li key={skill.skill_id}>
                <div>
                  <strong>{skill.name}</strong>
                  <span>{skill.requirement_type === 'required' ? '必备' : '加分'}</span>
                  <span>{skill.action === 'add' ? '新增' : '保留'}</span>
                  <span>权重 {percent(skill.weight)} · 置信度 {percent(skill.confidence)}</span>
                </div>
                <p>{skill.reason}</p>
              </li>
            ))}
          </ul>
        ) : (
          <p>没有岗位技能。</p>
        )}
      </div>

      {result.removed_skills.length > 0 && (
        <div className="jobs-page__optimization-block">
          <strong>移除技能及审核原因</strong>
          <ul className="jobs-page__optimization-removal-list">
            {result.removed_skills.map((skill) => (
              <li key={skill.skill_id}><strong>{skill.name}</strong>{skill.reason}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="jobs-page__optimization-block">
        <strong>优化后核心职责</strong>
        {result.responsibilities.length ? (
          <ul>{result.responsibilities.map((responsibility) => (
            <li key={responsibility}>{responsibility}</li>
          ))}</ul>
        ) : <p>暂无核心职责。</p>}
      </div>

      <div className="jobs-page__optimization-block">
        <strong>优化后应用场景</strong>
        {result.application_scenarios.length ? (
          <ul>{result.application_scenarios.map((scenario) => (
            <li key={scenario}>{scenario}</li>
          ))}</ul>
        ) : <p>暂无应用场景。</p>}
      </div>
    </section>
  )
}

function JobDialog({
  className = '',
  labelledBy,
  onClose,
  children,
}: {
  className?: string
  labelledBy: string
  onClose: () => void
  children: ReactNode
}) {
  const dialogRef = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    const dialog = dialogRef.current
    if (dialog && !dialog.open) dialog.showModal()
    return () => {
      if (dialog?.open) dialog.close()
    }
  }, [])

  return (
    <dialog
      ref={dialogRef}
      className={`jobs-page__dialog ${className}`.trim()}
      aria-labelledby={labelledBy}
      onCancel={(event) => {
        event.preventDefault()
        onClose()
      }}
    >
      {children}
    </dialog>
  )
}

export function JobsPage({
  initialJobId,
  canEdit = true,
  onJobSelected,
  onJobClosed,
  onOpenEvidenceQuality,
  onOpenVersionManagement,
}: JobsPageProps) {
  const [keywordInput, setKeywordInput] = useState('')
  const [keyword, setKeyword] = useState('')
  const [fieldFilter, setFieldFilter] = useState('')
  const [levelFilter, setLevelFilter] = useState<JobLevel | ''>('')
  const [statusFilter, setStatusFilter] = useState<ReviewStatus | ''>('')
  const [page, setPage] = useState(1)
  const [requestVersion, setRequestVersion] = useState(0)
  const [listState, setListState] = useState<ListState>({ status: 'loading' })
  const [fields, setFields] = useState<OccupationField[]>([])
  const [localSelectedJobId, setLocalSelectedJobId] = useState<string | null>(
    initialJobId ?? null,
  )
  const isJobSelectionControlled =
    onJobSelected !== undefined && onJobClosed !== undefined
  const selectedJobId = isJobSelectionControlled
    ? initialJobId ?? null
    : localSelectedJobId
  const [detailState, setDetailState] = useState<DetailState | null>(() =>
    selectedJobId ? { status: 'loading', jobId: selectedJobId } : null,
  )
  const [isCreating, setIsCreating] = useState(false)
  const [isCreatingBusy, setIsCreatingBusy] = useState(false)
  const [isGenerationOpen, setIsGenerationOpen] = useState(false)
  const [isGenerating, setIsGenerating] = useState(false)
  const [generationDirection, setGenerationDirection] = useState('')
  const [generationField, setGenerationField] = useState('')
  const [generationLevel, setGenerationLevel] = useState<JobLevel | ''>('')
  const [allowGenerationWebSearch, setAllowGenerationWebSearch] = useState(true)
  const [generationError, setGenerationError] = useState<string | null>(null)
  const [generationTrendState, setGenerationTrendState] = useState<EcosystemTrendState>({ status: 'idle' })
  const [isEditingJob, setIsEditingJob] = useState(false)
  const [isSavingJob, setIsSavingJob] = useState(false)
  const [jobEditorState, setJobEditorState] = useState<JobEditorState | null>(null)
  const [jobEditorError, setJobEditorError] = useState<string | null>(null)
  const [jobEditorConflict, setJobEditorConflict] = useState(false)
  const [isOptimizationOpen, setIsOptimizationOpen] = useState(false)
  const [isOptimizing, setIsOptimizing] = useState(false)
  const [optimizationError, setOptimizationError] = useState<string | null>(null)
  const [optimizationConflict, setOptimizationConflict] = useState(false)
  const [optimizationResult, setOptimizationResult] = useState<JobOptimizationResult | null>(null)
  const [ecosystemTrendState, setEcosystemTrendState] = useState<EcosystemTrendState>({ status: 'idle' })
  const [trendEvidence, setTrendEvidence] = useState<{ evidenceId: string; topicName: string } | null>(null)
  const [feedback, setFeedback] = useState<string | null>(null)
  const [mutationError, setMutationError] = useState<string | null>(null)
  const [archiveTarget, setArchiveTarget] = useState<ArchiveTarget | null>(null)
  const [archiveError, setArchiveError] = useState<string | null>(null)
  const [isArchiving, setIsArchiving] = useState(false)
  const [skillOptions, setSkillOptions] = useState<SkillItem[]>([])
  const archiveControllerRef = useRef<AbortController | null>(null)
  const mutationControllerRef = useRef<AbortController | null>(null)
  const editorControllerRef = useRef<AbortController | null>(null)
  const optimizationControllerRef = useRef<AbortController | null>(null)
  const ecosystemTrendControllerRef = useRef<AbortController | null>(null)
  const generationControllerRef = useRef<AbortController | null>(null)
  const generationTrendControllerRef = useRef<AbortController | null>(null)
  const generationRequestRef = useRef<{
    requestKey: string
    idempotencyKey: string
  } | null>(null)
  const optimizationRequestRef = useRef<{
    requestKey: string
    idempotencyKey: string
  } | null>(null)

  const displayedDetailState: DetailState | null = selectedJobId
    ? detailState?.jobId === selectedJobId
      ? detailState
      : { status: 'loading', jobId: selectedJobId }
    : null
  const publishedFields = fields.filter((field) => field.status === 'published')
  const fieldNamesByCode = new Map(fields.map((field) => [field.code, field.display_name]))

  function resolveFieldName(fieldCode: string, detailName?: string): string {
    const displayName = fieldNamesByCode.get(fieldCode) ?? detailName
    return displayName && displayName !== fieldCode ? displayName : '—'
  }

  useEffect(() => {
    const controller = new AbortController()
    void getOccupationFields({ pageSize: 100, signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) setFields(data.items)
      })
      .catch(() => {
        if (!controller.signal.aborted) setFields([])
      })
    return () => controller.abort()
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    void getSkills({ pageSize: 100, status: 'published', signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) setSkillOptions(data.items)
      })
      .catch(() => {
        if (!controller.signal.aborted) setSkillOptions([])
      })
    return () => controller.abort()
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    void getJobs({
      page,
      keyword: keyword || undefined,
      field: fieldFilter || undefined,
      level: levelFilter || undefined,
      status: statusFilter || undefined,
      signal: controller.signal,
    })
      .then((data) => {
        if (!controller.signal.aborted) setListState({ status: 'success', data })
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setListState({ status: 'error', message: getJobErrorMessage(error) })
        }
      })
    return () => controller.abort()
  }, [fieldFilter, keyword, levelFilter, page, requestVersion, statusFilter])

  useEffect(() => {
    if (!selectedJobId) return
    const controller = new AbortController()
    const requestedJobId = selectedJobId
    void getJob(requestedJobId, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setDetailState({ status: 'success', jobId: requestedJobId, data })
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setDetailState({
            status: 'error',
            jobId: requestedJobId,
            message: getJobErrorMessage(error),
          })
        }
      })
    return () => controller.abort()
  }, [selectedJobId, requestVersion])

  useEffect(() => {
    return () => archiveControllerRef.current?.abort()
  }, [])

  useEffect(() => {
    return () => mutationControllerRef.current?.abort()
  }, [])

  useEffect(() => {
    return () => editorControllerRef.current?.abort()
  }, [])

  useEffect(() => {
    return () => optimizationControllerRef.current?.abort()
  }, [])

  useEffect(() => {
    return () => ecosystemTrendControllerRef.current?.abort()
  }, [])

  useEffect(() => {
    return () => generationControllerRef.current?.abort()
  }, [])

  useEffect(() => {
    return () => generationTrendControllerRef.current?.abort()
  }, [])

  function reload() {
    setListState({ status: 'loading' })
    setRequestVersion((version) => version + 1)
  }

  function refreshAfterJobConflict() {
    mutationControllerRef.current?.abort()
    editorControllerRef.current?.abort()
    optimizationControllerRef.current?.abort()
    ecosystemTrendControllerRef.current?.abort()
    optimizationRequestRef.current = null
    setIsOptimizing(false)
    setOptimizationError(null)
    setOptimizationConflict(false)
    setIsEditingJob(false)
    setJobEditorState(null)
    setJobEditorError(null)
    setJobEditorConflict(false)
    if (selectedJobId) {
      setDetailState({ status: 'loading', jobId: selectedJobId })
    }
    reload()
  }

  function selectJob(jobId: string) {
    if (isOptimizing) return
    mutationControllerRef.current?.abort()
    editorControllerRef.current?.abort()
    optimizationControllerRef.current?.abort()
    ecosystemTrendControllerRef.current?.abort()
    optimizationRequestRef.current = null
    setMutationError(null)
    setIsOptimizationOpen(false)
    setIsOptimizing(false)
    setEcosystemTrendState({ status: 'idle' })
    setOptimizationError(null)
    setOptimizationConflict(false)
    setOptimizationResult(null)
    setIsEditingJob(false)
    setJobEditorState(null)
    setJobEditorError(null)
    setJobEditorConflict(false)
    setDetailState({ status: 'loading', jobId })
    if (isJobSelectionControlled) onJobSelected?.(jobId)
    else setLocalSelectedJobId(jobId)
  }

  function closeDetail() {
    if (isOptimizing) return
    mutationControllerRef.current?.abort()
    editorControllerRef.current?.abort()
    optimizationControllerRef.current?.abort()
    ecosystemTrendControllerRef.current?.abort()
    optimizationRequestRef.current = null
    setIsOptimizationOpen(false)
    setEcosystemTrendState({ status: 'idle' })
    setOptimizationError(null)
    setOptimizationConflict(false)
    setOptimizationResult(null)
    setIsEditingJob(false)
    setJobEditorState(null)
    setJobEditorError(null)
    setJobEditorConflict(false)
    if (isJobSelectionControlled) onJobClosed?.()
    else setLocalSelectedJobId(null)
  }

  function openEvidenceQuality() {
    if (!selectedJobId || !onOpenEvidenceQuality || isOptimizing) return
    mutationControllerRef.current?.abort()
    editorControllerRef.current?.abort()
    setIsEditingJob(false)
    setJobEditorState(null)
    setJobEditorError(null)
    setJobEditorConflict(false)
    if (!isJobSelectionControlled) setLocalSelectedJobId(null)
    onOpenEvidenceQuality(selectedJobId)
  }

  function openVersionManagement() {
    if (!selectedJobId || !onOpenVersionManagement || isOptimizing) return
    mutationControllerRef.current?.abort()
    editorControllerRef.current?.abort()
    setIsEditingJob(false)
    setJobEditorState(null)
    setJobEditorError(null)
    setJobEditorConflict(false)
    if (!isJobSelectionControlled) setLocalSelectedJobId(null)
    onOpenVersionManagement(selectedJobId)
  }

  function closeCreateDialog() {
    if (isCreatingBusy) return
    mutationControllerRef.current?.abort()
    setIsCreating(false)
    setIsCreatingBusy(false)
    setMutationError(null)
  }

  function openJobGeneration() {
    if (!canEdit || isGenerating) return
    setIsGenerationOpen(true)
    setGenerationError(null)
    if (generationTrendState.status !== 'idle') return
    const controller = new AbortController()
    generationTrendControllerRef.current = controller
    setGenerationTrendState({ status: 'loading' })
    void getLatestGenerationTrends(controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setGenerationTrendState({ status: 'success', data })
        }
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        if (error instanceof ApiRequestError && error.status === 404) {
          setGenerationTrendState({
            status: 'empty',
            message: '暂无热点缓存，仍可继续生成。',
          })
          return
        }
        setGenerationTrendState({
          status: 'error',
          message: `热点读取失败：${getJobErrorMessage(error)}`,
        })
      })
      .finally(() => {
        if (generationTrendControllerRef.current === controller) {
          generationTrendControllerRef.current = null
        }
      })
  }

  function closeGenerationDialog() {
    if (isGenerating) return
    setIsGenerationOpen(false)
    setGenerationError(null)
  }

  async function handleJobGeneration() {
    const direction = generationDirection.trim()
    if (!canEdit || isGenerating || direction.length < 8) return
    const controller = new AbortController()
    const requestKey = JSON.stringify({
      direction,
      field: generationField || null,
      level: generationLevel || null,
      allow_web_search: allowGenerationWebSearch,
    })
    const previousRequest = generationRequestRef.current
    const idempotencyKey = previousRequest?.requestKey === requestKey
      ? previousRequest.idempotencyKey
      : createIdempotencyKey()
    generationRequestRef.current = { requestKey, idempotencyKey }
    generationControllerRef.current = controller
    setIsGenerating(true)
    setGenerationError(null)

    try {
      const result = await generateEmergingJob(
        {
          direction,
          field: generationField || null,
          level: generationLevel || null,
          allow_web_search: allowGenerationWebSearch,
        },
        { idempotencyKey, signal: controller.signal },
      )
      if (controller.signal.aborted) return
      generationRequestRef.current = null
      setIsGenerationOpen(false)
      setGenerationDirection('')
      setFeedback(
        `岗位 ${result.job_name} 已生成并发布；`
        + `生成质量 ${result.generated_quality?.overall_score.toFixed(1) ?? '旧版未评分'} 分；`
        + `数据源：${result.source_name}`,
      )
      setPage(1)
      setStatusFilter('published')
      selectJob(result.job_id)
      reload()
    } catch (error: unknown) {
      if (!controller.signal.aborted) {
        if (error instanceof ApiRequestError && error.status === 409) {
          generationRequestRef.current = null
        }
        setGenerationError(getJobErrorMessage(error))
      }
    } finally {
      if (generationControllerRef.current === controller) {
        generationControllerRef.current = null
        setIsGenerating(false)
      }
    }
  }

  async function handleCreate(draft: JobFormDraft) {
    mutationControllerRef.current?.abort()
    const controller = new AbortController()
    mutationControllerRef.current = controller
    setIsCreatingBusy(true)
    setMutationError(null)
    try {
      const result = await createJob(toCreateJobInput(draft), controller.signal)
      if (controller.signal.aborted) return
      setIsCreating(false)
      setIsCreatingBusy(false)
      setMutationError(null)
      setFeedback(`岗位“${draft.job_name.trim()}”已创建`)
      reload()
      selectJob(result.job_id)
    } catch (error) {
      if (!controller.signal.aborted) setMutationError(`创建失败：${getJobErrorMessage(error)}`)
    } finally {
      if (mutationControllerRef.current === controller) {
        mutationControllerRef.current = null
        setIsCreatingBusy(false)
      }
    }
  }

  function openJobEditor(detail: JobDetail) {
    if (isOptimizing) return
    mutationControllerRef.current?.abort()
    editorControllerRef.current?.abort()
    setIsOptimizationOpen(false)
    const fallback = makeJobFormDraftFromDetail(detail)
    const controller = new AbortController()
    editorControllerRef.current = controller
    setIsEditingJob(true)
    setJobEditorError(null)
    setJobEditorConflict(false)
    setJobEditorState({ status: 'loading', jobId: detail.job_id, fallback })
    void getCurrentExtraction(detail.job_id, controller.signal)
      .then(async (current) => {
        if (controller.signal.aborted) return
        const evidenceById = new Map<string, string>()
        try {
          const evidenceData = await getCurrentExtractionEvidence(detail.job_id, controller.signal)
          for (const claim of evidenceData.claims) {
            for (const evidence of claim.evidence) {
              if (evidence.source_text.trim()) {
                evidenceById.set(evidence.evidence_id, evidence.source_text)
              }
            }
          }
        } catch {
          // The structured payload remains editable even when the optional
          // evidence lookup is unavailable.
        }
        if (controller.signal.aborted) return
        setJobEditorState({
          status: 'ready',
          jobId: detail.job_id,
          revisionNo: current.revision_no,
          draft: makeJobFormDraftFromExtraction(
            current.payload,
            detail.note ?? '',
            evidenceById,
          ),
        })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        if (error instanceof ApiRequestError && error.status === 404) {
          setJobEditorState({ status: 'ready', jobId: detail.job_id, revisionNo: 0, draft: fallback })
          return
        }
        setJobEditorState({
          status: 'error',
          jobId: detail.job_id,
          fallback,
          message: `读取当前岗位版本失败：${getJobEditorErrorMessage(error)}`,
        })
      })
      .finally(() => {
        if (editorControllerRef.current === controller) editorControllerRef.current = null
      })
  }

  function loadLatestEcosystemTrends() {
    if (!selectedJobId) return
    ecosystemTrendControllerRef.current?.abort()
    const controller = new AbortController()
    ecosystemTrendControllerRef.current = controller
    setEcosystemTrendState({ status: 'loading' })
    void getLatestEcosystemTrends(selectedJobId, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setEcosystemTrendState({ status: 'success', data })
        }
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        if (
          error instanceof ApiRequestError &&
          (error.status === 404 || error.code === 'ECOSYSTEM_TREND_SNAPSHOT_NOT_FOUND')
        ) {
          setEcosystemTrendState({
            status: 'empty',
            message: '暂无热榜数据。',
          })
          return
        }
        setEcosystemTrendState({
          status: 'error',
          message: `热榜读取失败：${getJobErrorMessage(error)}`,
        })
      })
      .finally(() => {
        if (ecosystemTrendControllerRef.current === controller) {
          ecosystemTrendControllerRef.current = null
        }
      })
  }

  function openJobOptimization() {
    if (!canEdit || isOptimizing) return
    setIsOptimizationOpen(true)
    setOptimizationError(null)
    setOptimizationConflict(false)
    setOptimizationResult(null)
    if (ecosystemTrendState.status === 'idle') loadLatestEcosystemTrends()
  }

  async function handleJobOptimization() {
    if (
      !selectedJobId ||
      !canEdit ||
      ecosystemTrendState.status !== 'success' ||
      ecosystemTrendState.data.topics.length === 0 ||
      isOptimizing ||
      optimizationControllerRef.current
    ) return

    const controller = new AbortController()
    const requestedJobId = selectedJobId
    const requestKey = `${requestedJobId}\u001f${ecosystemTrendState.data.scan_run_id}`
    const previousRequest = optimizationRequestRef.current
    const idempotencyKey = previousRequest?.requestKey === requestKey
      ? previousRequest.idempotencyKey
      : createIdempotencyKey()
    optimizationRequestRef.current = { requestKey, idempotencyKey }
    optimizationControllerRef.current = controller
    setIsOptimizing(true)
    setOptimizationError(null)
    setOptimizationConflict(false)

    try {
      const result = await optimizeJob(
        requestedJobId,
        { idempotencyKey, signal: controller.signal },
      )
      if (controller.signal.aborted) return
      optimizationRequestRef.current = null
      setOptimizationResult(result)
      setIsOptimizationOpen(false)
      setOptimizationError(null)
      if (result.changed) {
        setDetailState({ status: 'loading', jobId: requestedJobId })
        setFeedback(
          `岗位能力已通过 ${result.model_name} 审核并发布 v${result.version}；评分已加入后台队列`,
        )
        reload()
      } else {
        setFeedback(`审核完成，岗位内容没有变化，继续使用 v${result.version}`)
      }
    } catch (error: unknown) {
      if (!controller.signal.aborted) {
        const conflict = error instanceof ApiRequestError && (
          error.status === 409 || error.code === 'JOB_OPTIMIZATION_CONFLICT'
        )
        if (conflict) optimizationRequestRef.current = null
        setOptimizationConflict(conflict)
        setOptimizationError(getJobOptimizationErrorMessage(error))
      }
    } finally {
      if (optimizationControllerRef.current === controller) {
        optimizationControllerRef.current = null
        setIsOptimizing(false)
      }
    }
  }

  async function handleJobEditorSubmit(draft: JobFormDraft, reason: string) {
    if (!selectedJobId || jobEditorState?.status !== 'ready') return
    const currentDetail = displayedDetailState?.status === 'success'
      ? displayedDetailState.data
      : null
    if (!currentDetail) return
    mutationControllerRef.current?.abort()
    const controller = new AbortController()
    mutationControllerRef.current = controller
    setIsSavingJob(true)
    setJobEditorError(null)
    setJobEditorConflict(false)
    try {
      const result = await updateCurrentExtraction(
        selectedJobId,
        { payload: toExtractionPayload(draft), reason },
        {
          revisionNo: jobEditorState.revisionNo,
          idempotencyKey: createIdempotencyKey(),
          signal: controller.signal,
        },
      )
      if (controller.signal.aborted) return
      const nextNote = draft.note.trim() || null
      const currentNote = currentDetail.note ?? null
      if (nextNote !== currentNote) {
        try {
          await updateJob(selectedJobId, { note: nextNote }, controller.signal)
        } catch (error: unknown) {
          if (controller.signal.aborted) return
          setJobEditorConflict(isJobEditorConflict(error))
          setJobEditorError(`岗位结构已保存，但备注未保存：${getJobEditorErrorMessage(error)}`)
          setJobEditorState({
            status: 'ready',
            jobId: selectedJobId,
            revisionNo: result.current.revision_no,
            draft: { ...draft, note: currentDetail.note ?? '' },
          })
          return
        }
      }
      setIsEditingJob(false)
      setJobEditorState(null)
      setJobEditorError(null)
      setJobEditorConflict(false)
      setFeedback(
        result.changed
          ? `岗位信息已保存，已发布新的岗位版本（抽取修订 r${result.current.revision_no}）；评分已加入后台队列`
          : '岗位信息已保存，结构化内容没有变化',
      )
      setDetailState({ status: 'loading', jobId: selectedJobId })
      reload()
    } catch (error) {
      if (!controller.signal.aborted) {
        setJobEditorConflict(isJobEditorConflict(error))
        setJobEditorError(`保存失败：${getJobEditorErrorMessage(error)}`)
      }
    } finally {
      if (mutationControllerRef.current === controller) {
        mutationControllerRef.current = null
        setIsSavingJob(false)
      }
    }
  }

  function requestArchive(job: JobSummaryLike) {
    setArchiveError(null)
    setArchiveTarget({
      jobId: job.job_id,
      jobName: job.job_name,
      action: job.status === 'archived' ? 'unarchive' : 'archive',
    })
  }

  async function confirmArchive() {
    if (!archiveTarget) return
    archiveControllerRef.current?.abort()
    const controller = new AbortController()
    archiveControllerRef.current = controller
    setIsArchiving(true)
    setArchiveError(null)

    try {
      if (archiveTarget.action === 'archive') {
        await archiveJob(archiveTarget.jobId, controller.signal)
      } else {
        await unarchiveJob(archiveTarget.jobId, controller.signal)
      }

      if (controller.signal.aborted) return
      const nextStatus: ReviewStatus = archiveTarget.action === 'archive'
        ? 'archived'
        : 'published'
      setFeedback(
        archiveTarget.action === 'archive'
          ? `岗位“${archiveTarget.jobName}”已归档`
          : `岗位“${archiveTarget.jobName}”已恢复发布`,
      )
      setPage(1)
      setStatusFilter(nextStatus)
      setArchiveTarget(null)
      if (selectedJobId === archiveTarget.jobId) {
        setDetailState({ status: 'loading', jobId: archiveTarget.jobId })
      }
      reload()
    } catch (error: unknown) {
      if (!controller.signal.aborted) setArchiveError(getJobErrorMessage(error))
    } finally {
      if (archiveControllerRef.current === controller) {
        archiveControllerRef.current = null
        setIsArchiving(false)
      }
    }
  }

  return (
    <section className="resource-page jobs-page" aria-labelledby="jobs-heading">
      <ResourcePageHeader
        icon={BriefcaseBusiness}
        headingId="jobs-heading"
        eyebrow="Occupation knowledge"
        title="岗位库"
        actions={
          canEdit ? (
            <div className="jobs-page__header-actions">
              <button
                type="button"
                className="rw-button"
                onClick={openJobGeneration}
              >
                <Sparkles size={16} aria-hidden="true" />AI 生成岗位
              </button>
              <button
                type="button"
                className="rw-button rw-button--primary"
                onClick={() => {
                  setMutationError(null)
                  setIsCreating(true)
                }}
              >
                <Plus size={16} aria-hidden="true" />新建岗位
              </button>
            </div>
          ) : undefined
        }
      />

      {feedback && (
        <ResourceFeedback tone="success" title="岗位已更新">{feedback}</ResourceFeedback>
      )}

      <form
        className="rw-commandbar"
        onSubmit={(event) => {
          event.preventDefault()
          setPage(1)
          setKeyword(keywordInput.trim())
        }}
      >
        <div className="rw-commandbar__lead">
          <strong>岗位索引</strong>
        </div>
        <label className="rw-control rw-control--wide">
          <span>关键词</span>
          <input
            value={keywordInput}
            onChange={(event) => setKeywordInput(event.target.value)}
            placeholder="岗位名称"
          />
        </label>
        <label className="rw-control">
          <span>领域</span>
          <ThemedSelect
            value={fieldFilter}
            onChange={(event) => {
              setPage(1)
              setFieldFilter(event.target.value)
            }}
          >
            <option value="">全部领域</option>
            {fields.map((field) => (
              <option key={field.code} value={field.code}>
                {field.display_name}
              </option>
            ))}
          </ThemedSelect>
        </label>
        <label className="rw-control">
          <span>层级</span>
          <ThemedSelect
            value={levelFilter}
            onChange={(event) => {
              setPage(1)
              setLevelFilter(event.target.value as JobLevel | '')
            }}
          >
            <option value="">全部层级</option>
            {levels.map((level) => (
              <option key={level} value={level}>
                {levelLabels[level]}
              </option>
            ))}
          </ThemedSelect>
        </label>
        <label className="rw-control">
          <span>状态</span>
          <ThemedSelect
            value={statusFilter}
            onChange={(event) => {
              setPage(1)
              setStatusFilter(event.target.value as ReviewStatus | '')
            }}
          >
            {statusFilterOptions.map((option) => (
              <option key={option.value || 'all'} value={option.value}>
                {option.label}
              </option>
            ))}
          </ThemedSelect>
        </label>
        <button className="rw-button" type="submit"><Search size={15} aria-hidden="true" />应用筛选</button>
      </form>

      {listState.status === 'loading' && <ResourceFeedback tone="loading">正在读取岗位索引……</ResourceFeedback>}
      {listState.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title="岗位索引不可用"
          action={<button className="rw-button" type="button" onClick={reload}><RefreshCw size={15} aria-hidden="true" />重新加载</button>}
        >
          {listState.message}
        </ResourceFeedback>
      )}
      {listState.status === 'success' &&
        (listState.data.items.length === 0 ? (
          <ResourceEmpty
            title="暂无符合条件的岗位"
            description={canEdit ? '调整筛选条件，或创建首个岗位。' : '调整筛选条件后重试。'}
            action={canEdit ? <button className="rw-button rw-button--primary" type="button" onClick={() => setIsCreating(true)}><Plus size={16} aria-hidden="true" />新建岗位</button> : undefined}
          />
        ) : (
          <div className="rw-card-grid rw-job-grid">
            {listState.data.items.map((job) => {
              const confidencePercent = Math.round(job.confidence * 100)
              return (
                <article
                  className="rw-job-card"
                  key={job.job_id}
                  role="button"
                  tabIndex={0}
                  aria-label={`打开岗位 ${job.job_name}`}
                  onClick={(event) => {
                    if ((event.target as HTMLElement).closest('button, a, input, select, textarea')) return
                    selectJob(job.job_id)
                  }}
                  onKeyDown={(event) => {
                    if (event.target !== event.currentTarget) return
                    if (event.key === 'Enter' || event.key === ' ') {
                      event.preventDefault()
                      selectJob(job.job_id)
                    }
                  }}
                >
                  <div className="rw-job-card__top">
                    <div className="rw-job-card__identity">
                      <strong>{job.job_name}</strong>
                    </div>
                    <span className={`rw-pill rw-pill--${job.status}`}>{statusLabels[job.status]}</span>
                  </div>
                  <div className="rw-job-card__meta">
                    <span>{resolveFieldName(job.field)}</span>
                    <span>{levelLabels[job.level]}</span>
                  </div>
                  {job.note && <p className="jobs-page__job-note">备注：{job.note}</p>}
                  <div className="rw-confidence" aria-label={`置信度 ${confidencePercent}%`}>
                    <span>置信度</span>
                    <div><i style={{ width: `${confidencePercent}%` }} /></div>
                    <strong>{confidencePercent}%</strong>
                  </div>
                  <footer className="rw-job-card__footer">
                    <time dateTime={job.published_at ?? undefined}>发布时间：{formatDateTime(job.published_at)}</time>
                    <div className="jobs-page__card-actions">
                      <button className="rw-button rw-button--quiet" type="button" onClick={() => selectJob(job.job_id)}>打开岗位</button>
                      {canEdit && (
                        <button className="rw-button rw-button--quiet" type="button" onClick={() => requestArchive(job)}>
                          {job.status === 'archived' ? '取消归档' : '归档'}
                        </button>
                      )}
                    </div>
                  </footer>
                </article>
              )
            })}
          </div>
        ))}

      {listState.status === 'success' && listState.data.total > 0 && (
        <ResourcePagination
          page={listState.data.page}
          total={listState.data.total}
          hasNext={listState.data.has_next}
          label="岗位分页"
          onPrevious={() => { setListState({ status: 'loading' }); setPage((value) => Math.max(1, value - 1)) }}
          onNext={() => { setListState({ status: 'loading' }); setPage((value) => value + 1) }}
        />
      )}

      {isGenerationOpen && (
        <JobDialog
          className="jobs-page__generation-dialog"
          labelledBy="generate-job-heading"
          onClose={closeGenerationDialog}
        >
          <header>
            <div><small>自然语言生成</small><h3 id="generate-job-heading">生成并发布新岗位</h3></div>
            <button
              type="button"
              aria-label="关闭"
              disabled={isGenerating}
              onClick={closeGenerationDialog}
            >×</button>
          </header>
          <form
            className="jobs-page__generation-form"
            onSubmit={(event) => {
              event.preventDefault()
              void handleJobGeneration()
            }}
          >
            <p className="jobs-page__generation-note">
              生成成功后直接发布到岗位库，并归入“AI 新岗位发现”数据源。
            </p>
            <label>
              <span>岗位方向</span>
              <textarea
                value={generationDirection}
                onChange={(event) => setGenerationDirection(event.target.value)}
                placeholder="例如：面向企业知识库问答、RAG 检索与多智能体编排的 AI 应用工程岗位"
                disabled={isGenerating}
                minLength={8}
                maxLength={1000}
                required
                rows={5}
              />
            </label>
            <div className="jobs-page__generation-options">
              <label>
                <span>所属领域</span>
                <ThemedSelect
                  value={generationField}
                  onChange={(event) => setGenerationField(event.target.value)}
                  disabled={isGenerating}
                >
                  <option value="">根据参考岗位自动选择</option>
                  {publishedFields.map((field) => (
                    <option key={field.code} value={field.code}>{field.display_name}</option>
                  ))}
                </ThemedSelect>
              </label>
              <label>
                <span>岗位层级</span>
                <ThemedSelect
                  value={generationLevel}
                  onChange={(event) => setGenerationLevel(event.target.value as JobLevel | '')}
                  disabled={isGenerating}
                >
                  <option value="">根据描述自动判断</option>
                  {levels.map((level) => (
                    <option key={level} value={level}>{levelLabels[level]}</option>
                  ))}
                </ThemedSelect>
              </label>
            </div>
            <section className="jobs-page__generation-hotspots" aria-label="已缓存技术热点">
              <strong>已缓存技术热点</strong>
              {generationTrendState.status === 'loading' && <p>正在读取现有热点……</p>}
              {generationTrendState.status === 'success' && (
                generationTrendState.data.topics.length > 0
                  ? <p>{generationTrendState.data.topics.slice(0, 6).map((topic) => topic.capability_name).join(' · ')}</p>
                  : <p>暂无相关热点。</p>
              )}
              {(generationTrendState.status === 'empty' || generationTrendState.status === 'error') && (
                <p>{generationTrendState.message}</p>
              )}
            </section>
            <label className="jobs-page__generation-web-option">
              <input
                type="checkbox"
                checked={allowGenerationWebSearch}
                onChange={(event) => setAllowGenerationWebSearch(event.target.checked)}
                disabled={isGenerating}
              />
              <span>允许补充公开网页摘要</span>
            </label>
            {generationError && (
              <ResourceFeedback tone="error" title="岗位未生成">{generationError}</ResourceFeedback>
            )}
            <footer>
              <button className="rw-button" type="button" disabled={isGenerating} onClick={closeGenerationDialog}>取消</button>
              <button
                className="rw-button rw-button--primary"
                type="submit"
                disabled={isGenerating || generationDirection.trim().length < 8}
              >
                {isGenerating ? '正在核验证据并生成……' : '生成并直接发布'}
              </button>
            </footer>
          </form>
        </JobDialog>
      )}

      {isCreating && (
        <JobDialog className="jobs-page__dialog--form" labelledBy="create-job-heading" onClose={closeCreateDialog}>
          <header><div><small>新岗位</small><h3 id="create-job-heading">新建岗位</h3></div><button type="button" disabled={isCreatingBusy} onClick={closeCreateDialog} aria-label="关闭">×</button></header>
          <JobInformationForm
            initialValue={makeEmptyJobFormDraft(publishedFields)}
            fields={publishedFields}
            skills={skillOptions}
            mode="create"
            busy={isCreatingBusy}
            error={mutationError}
            onCancel={closeCreateDialog}
            onSubmit={(draft) => { void handleCreate(draft) }}
          />
        </JobDialog>
      )}

      {selectedJobId && (
        <ResourceDrawer
          className="jobs-page__job-drawer"
          eyebrow="岗位详情"
          title={displayedDetailState?.status === 'success' ? displayedDetailState.data.job_name : '正在读取岗位'}
          labelledBy="job-detail-heading"
          onClose={closeDetail}
        >
          {displayedDetailState?.status === 'loading' && <p role="status">正在加载岗位详情……</p>}
          {displayedDetailState?.status === 'error' && <ResourceFeedback tone="error" title="岗位详情不可用">{displayedDetailState.message}</ResourceFeedback>}
          {displayedDetailState?.status === 'success' && (
            <div className="jobs-page__detail">
              {isEditingJob ? (
                jobEditorState?.status === 'loading' ? (
                  <ResourceFeedback tone="loading" title="正在准备编辑表单">读取当前岗位版本……</ResourceFeedback>
                ) : jobEditorState?.status === 'error' ? (
                  <ResourceFeedback
                    tone="error"
                    title="岗位编辑器不可用"
                    action={<button className="rw-button" type="button" onClick={() => openJobEditor(displayedDetailState.data)}>重新读取</button>}
                  >
                    {jobEditorState.message}
                  </ResourceFeedback>
                ) : jobEditorState?.status === 'ready' ? (
                  <>
                    {jobEditorConflict && jobEditorError && (
                      <ResourceFeedback
                        tone="error"
                        title="岗位版本需要刷新"
                        action={<button className="rw-button" type="button" onClick={refreshAfterJobConflict}>刷新岗位</button>}
                      >
                        {jobEditorError}
                      </ResourceFeedback>
                    )}
                    <JobInformationForm
                      key={`${jobEditorState.jobId}-${jobEditorState.revisionNo}`}
                      initialValue={jobEditorState.draft}
                      fields={fields}
                      skills={skillOptions}
                      mode="edit"
                      busy={isSavingJob}
                      error={jobEditorConflict ? null : jobEditorError}
                      onCancel={() => {
                        mutationControllerRef.current?.abort()
                        setIsSavingJob(false)
                        setIsEditingJob(false)
                        setJobEditorState(null)
                        setJobEditorError(null)
                        setJobEditorConflict(false)
                      }}
                      onSubmit={(draft, reason) => { void handleJobEditorSubmit(draft, reason) }}
                    />
                  </>
                ) : null
              ) : (
                <>
                  <div className="jobs-page__drawer-actions">
                    {canEdit && displayedDetailState.data.status !== 'archived' && (
                      <button
                        type="button"
                        className="rw-button rw-button--primary"
                        aria-expanded={isOptimizationOpen}
                        aria-controls="job-optimization-panel"
                        disabled={isOptimizing}
                        onClick={() => {
                          if (isOptimizationOpen) setIsOptimizationOpen(false)
                          else openJobOptimization()
                        }}
                      >
                        <TrendingUp size={16} aria-hidden="true" />更新岗位能力
                      </button>
                    )}
                    {onOpenEvidenceQuality && (
                      <button type="button" className="rw-button" disabled={isOptimizing} onClick={openEvidenceQuality}>
                        <ShieldCheck size={16} aria-hidden="true" />查看 JD 评分
                      </button>
                    )}
                    {onOpenVersionManagement && (
                      <button type="button" className="rw-button" disabled={isOptimizing} onClick={openVersionManagement}>
                        <History size={16} aria-hidden="true" />版本管理
                      </button>
                    )}
                    {canEdit && (
                      <button type="button" className="rw-button" disabled={isOptimizing} onClick={() => openJobEditor(displayedDetailState.data)}>
                        编辑岗位信息
                      </button>
                    )}
                    {canEdit && (
                      <button type="button" className="rw-button" disabled={isOptimizing} onClick={() => requestArchive(displayedDetailState.data)}>
                        {displayedDetailState.data.status === 'archived' ? '取消归档' : '归档岗位'}
                      </button>
                    )}
                  </div>

                  {isOptimizationOpen && canEdit && displayedDetailState.data.status !== 'archived' && (
                    <section
                      id="job-optimization-panel"
                      className="jobs-page__optimization-panel"
                      aria-labelledby="job-optimization-heading"
                    >
                      <div className="jobs-page__optimization-heading">
                        <h4 id="job-optimization-heading">能力更新</h4>
                        <span className="jobs-page__optimization-version">v{displayedDetailState.data.version}</span>
                      </div>

                      {/* 优化前的 Before：没有它，下面那份优化结果就无从比对。 */}
                      <CapabilityProfilePanel jobId={displayedDetailState.data.job_id} />

                      <div className="jobs-page__trend-panel">
                        <div className="jobs-page__trend-heading">
                          <div className="jobs-page__trend-title">
                            <span className="jobs-page__trend-icon" aria-hidden="true">
                              <TrendingUp size={16} />
                            </span>
                            <div>
                              <div className="jobs-page__trend-title-line">
                                <strong>技术热点</strong>
                                {ecosystemTrendState.status === 'success' && (
                                  <span className="jobs-page__trend-count">
                                    {ecosystemTrendState.data.topics.length} 项匹配
                                  </span>
                                )}
                              </div>
                              {ecosystemTrendState.status === 'success' && (
                                <span>
                                  {formatTrendTime(ecosystemTrendState.data.finished_at)}
                                  {ecosystemTrendState.data.status === 'partial' && ' · 部分可用'}
                                </span>
                              )}
                            </div>
                          </div>
                          <button
                            type="button"
                            className="rw-icon-button jobs-page__trend-refresh"
                            aria-label="刷新技术热点"
                            title="刷新技术热点"
                            disabled={ecosystemTrendState.status === 'loading' || isOptimizing}
                            onClick={loadLatestEcosystemTrends}
                          >
                            <RefreshCw size={15} aria-hidden="true" />
                          </button>
                        </div>

                        {ecosystemTrendState.status === 'loading' && (
                          <p className="jobs-page__trend-note" role="status">正在加载热榜……</p>
                        )}

                        {(ecosystemTrendState.status === 'empty' || ecosystemTrendState.status === 'error') && (
                          <p className="jobs-page__trend-note">{ecosystemTrendState.message}</p>
                        )}

                        {ecosystemTrendState.status === 'success' && (
                          <>
                            {ecosystemTrendState.data.topic_modeling_error && (
                              <p className="jobs-page__trend-note" role="status">
                                主题归纳暂不可用，未审核的新线索已经保留。
                              </p>
                            )}
                            {(ecosystemTrendState.data.novel_evidence_count > 0 ||
                              ecosystemTrendState.data.ambiguous_evidence_count > 0 ||
                              ecosystemTrendState.data.discovered_topic_count > 0 ||
                              ecosystemTrendState.data.noise_evidence_count > 0) && (
                              <p className="jobs-page__trend-discovery" aria-label="开放世界发现概况">
                                新线索 {ecosystemTrendState.data.novel_evidence_count}
                                {' · '}待归类 {ecosystemTrendState.data.ambiguous_evidence_count}
                                {' · '}新主题 {ecosystemTrendState.data.discovered_topic_count}
                                {ecosystemTrendState.data.noise_evidence_count > 0 && (
                                  <> · 噪声 {ecosystemTrendState.data.noise_evidence_count}</>
                                )}
                              </p>
                            )}
                            {ecosystemTrendState.data.topics.length > 0 ? (
                              <>
                                <div className="jobs-page__trend-topics" role="list" aria-label="技术热点">
                                  {[...ecosystemTrendState.data.topics]
                                    .sort((left, right) => (
                                      (right.job_relevance?.relevance_score ?? right.weekly_score) -
                                      (left.job_relevance?.relevance_score ?? left.weekly_score)
                                    ))
                                    .map((topic) => {
                                      const capabilityName = formatEcosystemCapability(topic)
                                      const relation = topic.job_relevance?.role_relation
                                      const firstEvidenceId = topic.evidence_ids[0]
                                      const body = (
                                        <>
                                          <span className="jobs-page__trend-topic-indicator" aria-hidden="true" />
                                          <span className="jobs-page__trend-topic-name">{capabilityName}</span>
                                          <span className="jobs-page__trend-topic-state">
                                            {ecosystemLifecycleLabels[topic.lifecycle_state]}
                                          </span>
                                          {relation && (
                                            <span className="jobs-page__trend-topic-relation">
                                              {ecosystemRelationLabels[relation]}
                                            </span>
                                          )}
                                        </>
                                      )
                                      const className = `jobs-page__trend-topic${relation === 'DIRECT' ? ' is-direct' : ''}`
                                      const details = formatEcosystemTrendDetails(topic, ecosystemTrendState.data.topics)
                                      /*
                                       * 有证据的主题做成按钮：「这个技术在涨」必须能点回原文，
                                       * 否则它就是一句无法核对的断言。没有 evidence_ids 的主题
                                       * 保持静态，不做点了没反应的假按钮。
                                       */
                                      return firstEvidenceId ? (
                                        <button
                                          key={topic.topic_id}
                                          type="button"
                                          className={`${className} is-actionable`}
                                          role="listitem"
                                          title={`${details}\n点击查看证据原文`}
                                          onClick={() => setTrendEvidence({
                                            evidenceId: firstEvidenceId,
                                            topicName: capabilityName,
                                          })}
                                        >
                                          {body}
                                        </button>
                                      ) : (
                                        <span
                                          key={topic.topic_id}
                                          className={className}
                                          role="listitem"
                                          title={details}
                                        >
                                          {body}
                                        </span>
                                      )
                                    })}
                                </div>
                                <div className="jobs-page__trend-footer">
                                  <span className="jobs-page__trend-source-label">来源</span>
                                  <div className="jobs-page__trend-sources" role="group" aria-label="热榜来源">
                                    {ecosystemTrendState.data.requested_sources.map((source) => (
                                      <span key={source}>{ecosystemSourceLabels[source] ?? '技术社区'}</span>
                                    ))}
                                  </div>
                                </div>
                              </>
                            ) : (
                              <p className="jobs-page__trend-note">
                                {formatEmptyJobTrendMessage(ecosystemTrendState.data)}
                              </p>
                            )}
                          </>
                        )}
                      </div>

                      <form
                        className="jobs-page__optimization-form"
                        onSubmit={(event) => {
                          event.preventDefault()
                          void handleJobOptimization()
                        }}
                      >
                        {optimizationError && (
                          <ResourceFeedback
                            tone="error"
                            title="岗位能力更新没有完成"
                            action={optimizationConflict ? (
                              <button className="rw-button" type="button" onClick={refreshAfterJobConflict}>
                                刷新岗位
                              </button>
                            ) : undefined}
                          >
                            {optimizationError}
                          </ResourceFeedback>
                        )}

                        {isOptimizing && (
                          <p className="jobs-page__optimization-pending" role="status">
                            正在更新岗位能力……
                          </p>
                        )}

                        <footer>
                          <button
                            className="rw-button"
                            type="button"
                            disabled={isOptimizing}
                            onClick={() => setIsOptimizationOpen(false)}
                          >
                            取消
                          </button>
                          <button
                            className="rw-button rw-button--primary"
                            type="submit"
                            disabled={
                              isOptimizing ||
                              ecosystemTrendState.status !== 'success' ||
                              ecosystemTrendState.data.topics.length === 0
                            }
                            title={
                              ecosystemTrendState.status === 'success' &&
                              ecosystemTrendState.data.topics.length === 0
                                ? formatEmptyJobTrendMessage(ecosystemTrendState.data)
                                : undefined
                            }
                          >
                            {isOptimizing
                              ? '更新中……'
                              : ecosystemTrendState.status === 'success'
                                ? formatJobTrendSubmitLabel(ecosystemTrendState.data)
                                : '确认更新'}
                          </button>
                        </footer>
                      </form>
                    </section>
                  )}

                  {optimizationResult?.job_id === displayedDetailState.data.job_id && (
                    <JobOptimizationResultPanel result={optimizationResult} />
                  )}

                  <dl>
                    <div><dt>数据源</dt><dd>{formatJobSources(displayedDetailState.data.sources)}</dd></div>
                    <div><dt>岗位版本</dt><dd>v{displayedDetailState.data.version}</dd></div>
                    <div><dt>领域</dt><dd>{resolveFieldName(displayedDetailState.data.field, displayedDetailState.data.field_name)}</dd></div>
                    <div><dt>层级</dt><dd>{levelLabels[displayedDetailState.data.level]}</dd></div>
                    <div><dt>状态</dt><dd>{statusLabels[displayedDetailState.data.status]}</dd></div>
                    <div><dt>发布时间</dt><dd>{formatDateTime(displayedDetailState.data.published_at)}</dd></div>
                    <div><dt>更新时间</dt><dd>{formatDateTime(displayedDetailState.data.updated_at)}</dd></div>
                    <div><dt>备注</dt><dd>{displayedDetailState.data.note ?? '—'}</dd></div>
                  </dl>
                  <JobQualityScorePanel scores={displayedDetailState.data.quality_scores} />
                  <section><h4>岗位定义</h4><p>{displayedDetailState.data.definition}</p></section>
                  <section><h4>核心职责</h4>{displayedDetailState.data.core_responsibilities.length ? <ul>{displayedDetailState.data.core_responsibilities.map((item) => <li key={item}>{item}</li>)}</ul> : <p>暂无</p>}</section>
                  <section><h4>应用场景</h4>{displayedDetailState.data.application_scenarios.length ? <ul>{displayedDetailState.data.application_scenarios.map((item) => <li key={item}>{item}</li>)}</ul> : <p>暂无</p>}</section>
                  <JobSkillGroup title="必备技能" hint="岗位要求必须具备的能力。" skills={displayedDetailState.data.required_skills} />
                  <JobSkillGroup title="加分技能" hint="具备后更有竞争力，但不是硬性要求。" skills={displayedDetailState.data.preferred_skills} />
                  {!displayedDetailState.data.generated_quality && (
                    <small className="jobs-page__evidence-note">暂无可用技能证据。</small>
                  )}
                  {!canEdit && <p className="jobs-page__contract-note">当前角色为只读，仅数据管理员及以上可以编辑岗位信息或归档岗位。</p>}
                </>
              )}
            </div>
          )}
        </ResourceDrawer>
      )}

      {archiveTarget && (
        <JobDialog
          className="jobs-page__archive-dialog"
          labelledBy="job-archive-heading"
          onClose={() => { if (!isArchiving) setArchiveTarget(null) }}
        >
          <header>
            <div>
              <small>确认岗位操作</small>
              <h3 id="job-archive-heading">{archiveTarget.action === 'archive' ? '归档岗位' : '取消归档岗位'}</h3>
            </div>
            <button type="button" aria-label="关闭" disabled={isArchiving} onClick={() => { if (!isArchiving) setArchiveTarget(null) }}>×</button>
          </header>
          <div className="jobs-page__archive-confirm">
            <p><strong>{archiveTarget.jobName}</strong></p>
            <p>{archiveTarget.action === 'archive' ? '归档后岗位不再作为当前可用资源，但历史引用会保留。' : '取消归档会将岗位恢复为已发布状态。'}</p>
            {archiveError && <ResourceFeedback tone="error" title="操作失败">{archiveError}</ResourceFeedback>}
            <footer><button className="rw-button" type="button" disabled={isArchiving} onClick={() => setArchiveTarget(null)}>取消</button><button className="rw-button rw-button--primary" type="button" disabled={isArchiving} onClick={() => { void confirmArchive() }}>{isArchiving ? '处理中……' : archiveTarget.action === 'archive' ? '确认归档' : '确认取消归档'}</button></footer>
          </div>
        </JobDialog>
      )}

      {trendEvidence && (
        <EcosystemEvidenceDrawer
          evidenceId={trendEvidence.evidenceId}
          topicName={trendEvidence.topicName}
          onClose={() => setTrendEvidence(null)}
        />
      )}

    </section>
  )
}
