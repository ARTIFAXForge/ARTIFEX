import {
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import {
  BriefcaseBusiness,
  ChevronDown,
  ChevronUp,
  History,
  Plus,
  RefreshCw,
  RotateCcw,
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
  getExtractionRevision,
  getExtractionRevisions,
  restoreExtractionRevision,
  updateCurrentExtraction,
} from './extractionApi'
import type {
  ExtractionRevisionData,
  ExtractionRevisionMetadata,
  ExtractionRevisionPage,
  ExtractionPayload,
} from './extractionApi'
import { getJobErrorMessage, isJobConflict } from './jobErrors'
import './JobsPage.css'

type JobsPageProps = {
  initialJobId?: string
  /** Mirrors the server's catalog.edit guard on POST/PATCH /jobs. */
  canEdit?: boolean
  onJobSelected?: (jobId: string) => void
  onJobClosed?: () => void
  onOpenEvidenceQuality?: (jobId: string) => void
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

type VersionHistoryState =
  | { status: 'loading'; jobId: string }
  | { status: 'success'; jobId: string; data: ExtractionRevisionPage }
  | { status: 'error'; jobId: string; message: string }

type RevisionPreviewState =
  | { status: 'loading'; jobId: string; revisionNo: number }
  | { status: 'success'; jobId: string; data: ExtractionRevisionData }
  | { status: 'error'; jobId: string; revisionNo: number; message: string }

type RestoreTarget = {
  revisionNo: number
  summary: string
}

type EcosystemTrendState =
  | { status: 'idle' | 'loading' }
  | { status: 'success'; data: EcosystemTrendSnapshot }
  | { status: 'empty' | 'error'; message: string }

type ArchiveTarget = {
  jobId: string
  jobNumber: string
  jobName: string
  action: 'archive' | 'unarchive'
}

type JobSummaryLike = Pick<JobSummary, 'job_id' | 'job_number' | 'job_name' | 'status'>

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

const revisionSourceLabels: Record<ExtractionRevisionMetadata['source'], string> = {
  ai: 'AI 抽取',
  human: '人工修订',
  import: '导入基线',
  restore: '版本恢复',
}

const qualityStatusLabels: Record<NonNullable<JobDetail['quality_scores']>['score_status'], string> = {
  scored: '已完成',
  partial: '部分完成',
  not_assessed: '未评估',
  expired: '已过期',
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
  { value: 'archived', label: '归档' },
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
      return '岗位版本已被其他操作更新，本次修改没有覆盖服务端内容。请刷新后重试。'
    }
    if (error.code === 'EXTRACTION_IDEMPOTENCY_CONFLICT') {
      return '本次修改请求的幂等键已被占用，请重新打开岗位后重试。'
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
      return `真实 LLM 审核不可用，未发布任何新版本：${error.message}`
    }
    if (error.code === 'JOB_OPTIMIZATION_CONFLICT' || error.status === 409) {
      return '岗位版本已被其他操作更新，本次没有覆盖服务端内容。请刷新岗位后重试。'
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

function revisionEvidenceCount(payload: ExtractionPayload): number {
  return new Set([
    ...payload.definition.evidence_ids,
    ...payload.responsibilities.flatMap((item) => item.evidence_ids),
    ...payload.application_scenarios.flatMap((item) => item.evidence_ids),
    ...payload.skills.flatMap((item) => item.evidence_ids),
  ]).size
}

function RevisionContent({
  revision,
  fieldName,
  panelId,
}: {
  revision: ExtractionRevisionData
  fieldName: string
  panelId: string
}) {
  const requiredSkills = revision.payload.skills.filter((skill) => skill.required)
  const preferredSkills = revision.payload.skills.filter((skill) => !skill.required)
  const evidenceCount = revisionEvidenceCount(revision.payload)

  return (
    <div
      id={panelId}
      className="jobs-page__version-preview"
      role="region"
      aria-label={`抽取修订 r${revision.revision_no} 内容`}
    >
      <div className="jobs-page__version-preview-heading">
        <div>
          <strong>修订内容 r{revision.revision_no}</strong>
          <span>{revisionSourceLabels[revision.source]}</span>
        </div>
        <time dateTime={revision.created_at}>{formatDateTime(revision.created_at)}</time>
      </div>
      <dl className="jobs-page__version-preview-facts">
        <div><dt>岗位名称</dt><dd>{revision.payload.title}</dd></div>
        <div><dt>领域 / 层级</dt><dd>{fieldName} / {levelLabels[revision.payload.level]}</dd></div>
        <div><dt>整体置信度</dt><dd>{percent(revision.payload.overall_confidence)}</dd></div>
        <div><dt>技能</dt><dd>必备 {requiredSkills.length} · 加分 {preferredSkills.length}</dd></div>
        <div><dt>证据引用</dt><dd>{evidenceCount} 条</dd></div>
      </dl>
      <div className="jobs-page__version-preview-block">
        <strong>岗位定义</strong>
        <p>{revision.payload.definition.text}</p>
      </div>
      {revision.payload.responsibilities.length > 0 && (
        <div className="jobs-page__version-preview-block">
          <strong>核心职责</strong>
          <ul>
            {revision.payload.responsibilities.map((item, index) => (
              <li key={`${item.text}-${index}`}>{item.text}</li>
            ))}
          </ul>
        </div>
      )}
      {revision.payload.skills.length > 0 && (
        <div className="jobs-page__version-preview-block">
          <strong>技能构成</strong>
          <ul className="jobs-page__version-preview-skills">
            {revision.payload.skills.map((skill) => (
              <li key={skill.skill_id}>
                <span>{skill.required ? '必备' : '加分'}</span>{skill.name}
              </li>
            ))}
          </ul>
        </div>
      )}
      <p className="jobs-page__version-preview-reason">
        <strong>变更原因</strong>{revision.change_reason ?? '未填写'}
      </p>
    </div>
  )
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
  const [versionHistoryState, setVersionHistoryState] = useState<VersionHistoryState | null>(null)
  const [revisionPreviewState, setRevisionPreviewState] = useState<RevisionPreviewState | null>(null)
  const [restoreTarget, setRestoreTarget] = useState<RestoreTarget | null>(null)
  const [restoreReason, setRestoreReason] = useState('')
  const [restoreError, setRestoreError] = useState<string | null>(null)
  const [isRestoring, setIsRestoring] = useState(false)
  const [feedback, setFeedback] = useState<string | null>(null)
  const [mutationError, setMutationError] = useState<string | null>(null)
  const [archiveTarget, setArchiveTarget] = useState<ArchiveTarget | null>(null)
  const [archiveError, setArchiveError] = useState<string | null>(null)
  const [isArchiving, setIsArchiving] = useState(false)
  const [skillOptions, setSkillOptions] = useState<SkillItem[]>([])
  const archiveControllerRef = useRef<AbortController | null>(null)
  const mutationControllerRef = useRef<AbortController | null>(null)
  const editorControllerRef = useRef<AbortController | null>(null)
  const revisionControllerRef = useRef<AbortController | null>(null)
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
  const activeVersionHistoryState = versionHistoryState?.jobId === selectedJobId
    ? versionHistoryState
    : null
  const activeRevisionPreviewState = revisionPreviewState?.jobId === selectedJobId
    ? revisionPreviewState
    : null
  const activeRevisionPreviewNo = activeRevisionPreviewState?.status === 'success'
    ? activeRevisionPreviewState.data.revision_no
    : activeRevisionPreviewState?.revisionNo ?? null
  const publishedFields = fields.filter((field) => field.status === 'published')
  const fieldNamesByCode = new Map(fields.map((field) => [field.code, field.display_name]))

  function resolveFieldName(fieldCode: string, detailName?: string): string {
    const displayName = fieldNamesByCode.get(fieldCode) ?? detailName
    return displayName && displayName !== fieldCode ? displayName : '—'
  }

  const currentRevisionNo = activeVersionHistoryState?.status === 'success'
    ? activeVersionHistoryState.data.items.reduce(
        (max, revision) => Math.max(max, revision.revision_no),
        0,
      )
    : null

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
    if (!selectedJobId) return
    const controller = new AbortController()
    const requestedJobId = selectedJobId
    void getExtractionRevisions(requestedJobId, {
      page: 1,
      pageSize: 50,
      signal: controller.signal,
    })
      .then((data) => {
        if (!controller.signal.aborted) {
          setVersionHistoryState({ status: 'success', jobId: requestedJobId, data })
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          if (error instanceof ApiRequestError && error.status === 404) {
            setVersionHistoryState({
              status: 'success',
              jobId: requestedJobId,
              data: { items: [], page: 1, page_size: 50, total: 0, has_next: false },
            })
          } else {
            setVersionHistoryState({
              status: 'error',
              jobId: requestedJobId,
              message: getJobErrorMessage(error),
            })
          }
        }
      })
    return () => controller.abort()
  }, [requestVersion, selectedJobId])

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
    return () => revisionControllerRef.current?.abort()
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
    revisionControllerRef.current?.abort()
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
    setVersionHistoryState(null)
    setRevisionPreviewState(null)
    setRestoreTarget(null)
    if (selectedJobId) {
      setDetailState({ status: 'loading', jobId: selectedJobId })
    }
    reload()
  }

  function selectJob(jobId: string) {
    if (isOptimizing) return
    mutationControllerRef.current?.abort()
    editorControllerRef.current?.abort()
    revisionControllerRef.current?.abort()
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
    setVersionHistoryState(null)
    setRevisionPreviewState(null)
    setRestoreTarget(null)
    setDetailState({ status: 'loading', jobId })
    if (isJobSelectionControlled) onJobSelected?.(jobId)
    else setLocalSelectedJobId(jobId)
  }

  function closeDetail() {
    if (isOptimizing) return
    mutationControllerRef.current?.abort()
    editorControllerRef.current?.abort()
    revisionControllerRef.current?.abort()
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
    setVersionHistoryState(null)
    setRevisionPreviewState(null)
    setRestoreTarget(null)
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
            message: '暂无已缓存热点，仍可根据真实岗位和技能生成。',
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
        `岗位 ${result.job_name}（${result.job_number}）已通过 ${result.model_name} 生成并直接发布；`
        + `生成质量 ${result.generated_quality?.overall_score.toFixed(1) ?? '旧版未评分'} 分；`
        + `已归入“${result.source_name}”数据源；`
        + `参考 ${result.reference_jobs.length} 个真实岗位、${result.matched_topics.length} 个相关热点，`
        + `使用 ${result.input_tokens + result.output_tokens} tokens`,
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
      setFeedback(`岗位已创建，业务编号 ${result.job_number}`)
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
        setVersionHistoryState(null)
        setRevisionPreviewState(null)
        setDetailState({ status: 'loading', jobId: requestedJobId })
        setFeedback(
          `岗位能力已通过 ${result.model_name} 审核并发布 v${result.version}；评分已加入后台队列`,
        )
        reload()
      } else {
        setFeedback(`真实 LLM 审核完成，岗位内容没有变化，继续使用 v${result.version}`)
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

  function openRevisionPreview(revisionNo: number) {
    if (!selectedJobId) return
    if (activeRevisionPreviewNo === revisionNo) {
      revisionControllerRef.current?.abort()
      revisionControllerRef.current = null
      setRevisionPreviewState(null)
      return
    }
    revisionControllerRef.current?.abort()
    const controller = new AbortController()
    const requestedJobId = selectedJobId
    revisionControllerRef.current = controller
    setRevisionPreviewState({ status: 'loading', jobId: requestedJobId, revisionNo })
    void getExtractionRevision(requestedJobId, revisionNo, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setRevisionPreviewState({ status: 'success', jobId: requestedJobId, data })
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setRevisionPreviewState({
            status: 'error',
            jobId: requestedJobId,
            revisionNo,
            message: getJobErrorMessage(error),
          })
        }
      })
      .finally(() => {
        if (revisionControllerRef.current === controller) revisionControllerRef.current = null
      })
  }

  function requestRestore(revision: ExtractionRevisionMetadata) {
    if (!canEdit) return
    setRestoreError(null)
    setRestoreTarget({
      revisionNo: revision.revision_no,
      summary: revision.diff_summary || '恢复该抽取修订',
    })
    setRestoreReason(`恢复抽取修订 r${revision.revision_no}`)
  }

  async function confirmRestore() {
    if (!selectedJobId || !restoreTarget) return
    mutationControllerRef.current?.abort()
    const controller = new AbortController()
    mutationControllerRef.current = controller
    setIsRestoring(true)
    setRestoreError(null)
    try {
      const current = await getCurrentExtraction(selectedJobId, controller.signal)
      await restoreExtractionRevision(
        selectedJobId,
        restoreTarget.revisionNo,
        { reason: restoreReason.trim() || `恢复抽取修订 r${restoreTarget.revisionNo}` },
        {
          revisionNo: current.revision_no,
          idempotencyKey: createIdempotencyKey(),
          signal: controller.signal,
        },
      )
      if (controller.signal.aborted) return
      setRestoreTarget(null)
      setRestoreReason('')
      setRevisionPreviewState(null)
      setFeedback(
        `已恢复抽取修订 r${restoreTarget.revisionNo}，已发布新的岗位版本；评分已加入后台队列`,
      )
      if (selectedJobId) setDetailState({ status: 'loading', jobId: selectedJobId })
      reload()
    } catch (error: unknown) {
      if (!controller.signal.aborted) {
        setRestoreError(getJobEditorErrorMessage(error))
      }
    } finally {
      if (mutationControllerRef.current === controller) mutationControllerRef.current = null
      setIsRestoring(false)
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

  function requestArchive(job: Pick<JobSummaryLike, 'job_id' | 'job_number' | 'job_name' | 'status'>) {
    setArchiveError(null)
    setArchiveTarget({
      jobId: job.job_id,
      jobNumber: job.job_number,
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
          ? `岗位 ${archiveTarget.jobNumber} 已归档`
          : `岗位 ${archiveTarget.jobNumber} 已恢复发布`,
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
          <select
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
          </select>
        </label>
        <label className="rw-control">
          <span>层级</span>
          <select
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
          </select>
        </label>
        <label className="rw-control">
          <span>状态</span>
          <select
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
          </select>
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
                    {job.normalized_name !== job.job_name && <span>规范名：{job.normalized_name}</span>}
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
              根据已发布岗位、真实技能和相关热点生成完整岗位，成功后直接发布到岗位库，
              并统一归入“AI 新岗位发现”数据源；首次使用会自动创建。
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
                <select
                  value={generationField}
                  onChange={(event) => setGenerationField(event.target.value)}
                  disabled={isGenerating}
                >
                  <option value="">根据参考岗位自动选择</option>
                  {publishedFields.map((field) => (
                    <option key={field.code} value={field.code}>{field.display_name}</option>
                  ))}
                </select>
              </label>
              <label>
                <span>岗位层级</span>
                <select
                  value={generationLevel}
                  onChange={(event) => setGenerationLevel(event.target.value as JobLevel | '')}
                  disabled={isGenerating}
                >
                  <option value="">根据描述自动判断</option>
                  {levels.map((level) => (
                    <option key={level} value={level}>{levelLabels[level]}</option>
                  ))}
                </select>
              </label>
            </div>
            <section className="jobs-page__generation-hotspots" aria-label="已缓存技术热点">
              <strong>已缓存技术热点</strong>
              {generationTrendState.status === 'loading' && <p>正在读取现有热点……</p>}
              {generationTrendState.status === 'success' && (
                generationTrendState.data.topics.length > 0
                  ? <p>{generationTrendState.data.topics.slice(0, 6).map((topic) => topic.capability_name).join(' · ')}</p>
                  : <p>暂无相关热点，生成时仍会核验岗位和技能证据。</p>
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
              <span>相关热点不足时补充公开网页摘要；摘要不会作为正式岗位证据。</span>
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
          title={displayedDetailState?.status === 'success' ? displayedDetailState.data.job_name : selectedJobId}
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
                    {onOpenEvidenceQuality && !displayedDetailState.data.generated_quality && (
                      <button type="button" className="rw-button" disabled={isOptimizing} onClick={openEvidenceQuality}>
                        <ShieldCheck size={16} aria-hidden="true" />查看 JD 评分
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
                                      return (
                                        <span
                                          key={topic.topic_id}
                                          className={`jobs-page__trend-topic${relation === 'DIRECT' ? ' is-direct' : ''}`}
                                          role="listitem"
                                          title={formatEcosystemTrendDetails(topic, ecosystemTrendState.data.topics)}
                                        >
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
                              <p className="jobs-page__trend-note">暂无与当前岗位相关的热点。</p>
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
                            模型审核中，请稍候……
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
                          >
                            {isOptimizing ? '模型审核中……' : '开始'}
                          </button>
                        </footer>
                      </form>
                    </section>
                  )}

                  {optimizationResult?.job_id === displayedDetailState.data.job_id && (
                    <JobOptimizationResultPanel result={optimizationResult} />
                  )}

                  <section className="jobs-page__version-section" aria-labelledby="job-version-management-heading">
                    <div className="jobs-page__version-heading">
                      <div className="jobs-page__version-title">
                        <span aria-hidden="true"><History size={18} /></span>
                        <div>
                          <h4 id="job-version-management-heading">版本管理</h4>
                          <p>岗位版本是已发布快照；抽取修订记录每次内容变化，可展开核对或恢复发布。</p>
                        </div>
                      </div>
                      <dl className="jobs-page__version-summary">
                        <div><dt>岗位版本</dt><dd>v{displayedDetailState.data.version}</dd></div>
                        <div><dt>当前修订</dt><dd>{currentRevisionNo ? `r${currentRevisionNo}` : '—'}</dd></div>
                        <div>
                          <dt>评分</dt>
                          <dd>
                            {displayedDetailState.data.generated_quality
                              ? `${displayedDetailState.data.generated_quality.overall_score.toFixed(1)} / 100（生成岗位）`
                              : displayedDetailState.data.quality_scores
                                ? qualityStatusLabels[displayedDetailState.data.quality_scores.score_status]
                                : '等待后台任务'}
                          </dd>
                        </div>
                      </dl>
                    </div>
                    {(!activeVersionHistoryState || activeVersionHistoryState.status === 'loading') && (
                      <p className="jobs-page__version-muted" role="status">正在读取抽取修订历史……</p>
                    )}
                    {activeVersionHistoryState?.status === 'error' && (
                      <ResourceFeedback tone="error" title="版本历史不可用">
                        {activeVersionHistoryState.message}
                      </ResourceFeedback>
                    )}
                    {activeVersionHistoryState?.status === 'success' && activeVersionHistoryState.data.items.length === 0 && (
                      <p className="jobs-page__version-muted">当前岗位暂无可审计的抽取修订。</p>
                    )}
                    {activeVersionHistoryState?.status === 'success' && activeVersionHistoryState.data.items.length > 0 && (
                      <ol className="jobs-page__version-list">
                        {activeVersionHistoryState.data.items.map((revision) => {
                          const isCurrent = revision.revision_no === currentRevisionNo
                          const isExpanded = activeRevisionPreviewNo === revision.revision_no
                          const previewState = isExpanded ? activeRevisionPreviewState : null
                          const panelId = `job-revision-${revision.revision_no}-content`
                          return (
                            <li
                              key={revision.revision_id}
                              className={[
                                isCurrent ? 'is-current' : '',
                                isExpanded ? 'is-expanded' : '',
                              ].filter(Boolean).join(' ') || undefined}
                            >
                              <div className="jobs-page__version-item-head">
                                <div>
                                  <strong>抽取修订 r{revision.revision_no}</strong>
                                  {isCurrent && <span className="rw-pill rw-pill--published">当前</span>}
                                  <span>{revisionSourceLabels[revision.source]}</span>
                                </div>
                                <time dateTime={revision.created_at}>{formatDateTime(revision.created_at)}</time>
                              </div>
                              <p className="jobs-page__version-change">
                                {revision.diff_summary || '没有记录字段差异摘要。'}
                              </p>
                              <div className="jobs-page__version-item-actions">
                                <button
                                  className="rw-button rw-button--quiet"
                                  type="button"
                                  aria-expanded={isExpanded}
                                  aria-controls={panelId}
                                  onClick={() => openRevisionPreview(revision.revision_no)}
                                >
                                  {previewState?.status === 'loading'
                                    ? '正在读取'
                                    : isExpanded
                                      ? '收起内容'
                                      : '查看内容'}
                                  {isExpanded
                                    ? <ChevronUp size={15} aria-hidden="true" />
                                    : <ChevronDown size={15} aria-hidden="true" />}
                                </button>
                                {canEdit && !isCurrent && (
                                  <button className="rw-button rw-button--quiet" type="button" disabled={isOptimizing} onClick={() => requestRestore(revision)}>
                                    <RotateCcw size={15} aria-hidden="true" />恢复并发布
                                  </button>
                                )}
                              </div>
                              {previewState?.status === 'loading' && (
                                <div id={panelId} className="jobs-page__version-preview-state" role="status">
                                  正在读取抽取修订 r{revision.revision_no}……
                                </div>
                              )}
                              {previewState?.status === 'error' && (
                                <div id={panelId} className="jobs-page__version-preview-state">
                                  <ResourceFeedback tone="error" title={`抽取修订 r${previewState.revisionNo} 不可用`}>
                                    {previewState.message}
                                  </ResourceFeedback>
                                </div>
                              )}
                              {previewState?.status === 'success' && (
                                <RevisionContent
                                  revision={previewState.data}
                                  fieldName={resolveFieldName(previewState.data.payload.field)}
                                  panelId={panelId}
                                />
                              )}
                            </li>
                          )
                        })}
                      </ol>
                    )}
                  </section>
                  <dl>
                    <div><dt>业务岗位编号</dt><dd><code>{displayedDetailState.data.job_number}</code></dd></div>
                    <div><dt>岗位 ID</dt><dd><code>{displayedDetailState.data.job_id}</code></dd></div>
                    <div><dt>岗位版本</dt><dd>v{displayedDetailState.data.version}</dd></div>
                    <div><dt>领域</dt><dd>{resolveFieldName(displayedDetailState.data.field, displayedDetailState.data.field_name)}</dd></div>
                    <div><dt>层级</dt><dd>{levelLabels[displayedDetailState.data.level]}</dd></div>
                    <div><dt>状态</dt><dd>{statusLabels[displayedDetailState.data.status]}</dd></div>
                    <div><dt>发布时间</dt><dd>{formatDateTime(displayedDetailState.data.published_at)}</dd></div>
                    <div><dt>更新时间</dt><dd>{formatDateTime(displayedDetailState.data.updated_at)}</dd></div>
                    <div><dt>备注</dt><dd>{displayedDetailState.data.note ?? '—'}</dd></div>
                  </dl>
                  <section><h4>岗位定义</h4><p>{displayedDetailState.data.definition}</p></section>
                  {displayedDetailState.data.generated_quality && (
                    <section aria-labelledby="generated-job-quality-heading">
                      <h4 id="generated-job-quality-heading">生成岗位质量</h4>
                      <dl>
                        <div><dt>综合</dt><dd>{displayedDetailState.data.generated_quality.overall_score.toFixed(1)}</dd></div>
                        <div><dt>内容细节</dt><dd>{displayedDetailState.data.generated_quality.content_detail_score.toFixed(1)}</dd></div>
                        <div><dt>技能画像</dt><dd>{displayedDetailState.data.generated_quality.skill_profile_score.toFixed(1)}</dd></div>
                        <div><dt>方向一致性</dt><dd>{displayedDetailState.data.generated_quality.direction_alignment_score.toFixed(1)}</dd></div>
                      </dl>
                      <p>招聘时效与 JD 抽取证据不适用于职业概念，已明确排除且不参与总分。</p>
                    </section>
                  )}
                  <section><h4>核心职责</h4>{displayedDetailState.data.core_responsibilities.length ? <ul>{displayedDetailState.data.core_responsibilities.map((item) => <li key={item}>{item}</li>)}</ul> : <p>暂无</p>}</section>
                  <section><h4>应用场景</h4>{displayedDetailState.data.application_scenarios.length ? <ul>{displayedDetailState.data.application_scenarios.map((item) => <li key={item}>{item}</li>)}</ul> : <p>暂无</p>}</section>
                  <JobSkillGroup title="必备技能" hint="岗位要求必须具备的能力项，对应图谱中的 REQUIRES 关系。" skills={displayedDetailState.data.required_skills} />
                  <JobSkillGroup title="加分技能" hint="具备后更有竞争力但非硬性要求，对应图谱中的 PREFERS 关系。" skills={displayedDetailState.data.preferred_skills} />
                  <small className="jobs-page__evidence-note">
                    {displayedDetailState.data.generated_quality
                      ? '技能来源由生成时的真实参考岗位门禁核验；招聘时效与 JD 抽取证据不参与生成岗位评分。'
                      : '技能权重与置信度均由服务端返回；来源核验请进入 JD 评分。'}
                  </small>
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
            <p><strong>{archiveTarget.jobName}</strong>（<code>{archiveTarget.jobNumber}</code>）</p>
            <p>{archiveTarget.action === 'archive' ? '归档后岗位不再作为当前可用资源，但历史引用会保留。' : '取消归档会将岗位恢复为已发布状态。'}</p>
            {archiveError && <ResourceFeedback tone="error" title="操作失败">{archiveError}</ResourceFeedback>}
            <footer><button className="rw-button" type="button" disabled={isArchiving} onClick={() => setArchiveTarget(null)}>取消</button><button className="rw-button rw-button--primary" type="button" disabled={isArchiving} onClick={() => { void confirmArchive() }}>{isArchiving ? '处理中……' : archiveTarget.action === 'archive' ? '确认归档' : '确认取消归档'}</button></footer>
          </div>
        </JobDialog>
      )}

      {restoreTarget && (
        <JobDialog
          className="jobs-page__restore-dialog"
          labelledBy="job-restore-heading"
          onClose={() => {
            if (!isRestoring) {
              setRestoreTarget(null)
              setRestoreError(null)
            }
          }}
        >
          <header>
            <div>
              <small>确认版本操作</small>
              <h3 id="job-restore-heading">恢复并发布抽取修订 r{restoreTarget.revisionNo}</h3>
            </div>
            <button
              type="button"
              aria-label="关闭"
              disabled={isRestoring}
              onClick={() => {
                if (!isRestoring) {
                  setRestoreTarget(null)
                  setRestoreError(null)
                }
              }}
            >×</button>
          </header>
          <div className="jobs-page__restore-confirm">
            <p>{restoreTarget.summary}</p>
            <p>恢复不会覆盖历史记录，而是创建新的抽取修订并发布新的岗位版本；有原始 JD 来源的版本会自动进入后台评分。</p>
            <label>
              <span>变更原因</span>
              <textarea
                value={restoreReason}
                onChange={(event) => setRestoreReason(event.target.value)}
                disabled={isRestoring}
                rows={3}
              />
            </label>
            {restoreError && <ResourceFeedback tone="error" title="恢复失败">{restoreError}</ResourceFeedback>}
            <footer>
              <button className="rw-button" type="button" disabled={isRestoring} onClick={() => setRestoreTarget(null)}>取消</button>
              <button className="rw-button rw-button--primary" type="button" disabled={isRestoring} onClick={() => { void confirmRestore() }}>
                {isRestoring ? '处理中……' : '确认恢复并发布'}
              </button>
            </footer>
          </div>
        </JobDialog>
      )}
    </section>
  )
}
