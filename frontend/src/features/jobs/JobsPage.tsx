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
import { useUiLanguage } from '../../i18n/uiLanguage'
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
  type GeneratedJobResult,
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

async function loadAllOccupationFields(signal: AbortSignal): Promise<OccupationField[]> {
  const items: OccupationField[] = []
  let page = await getOccupationFields({ pageSize: 100, signal })
  items.push(...page.items)
  let pageNo = page.page
  while (page.has_next && pageNo < 1_000) {
    pageNo += 1
    page = await getOccupationFields({ page: pageNo, pageSize: 100, signal })
    items.push(...page.items)
  }
  return items
}

async function loadAllPublishedSkills(signal: AbortSignal): Promise<SkillItem[]> {
  const pageSize = 100
  const firstPage = await getSkills({ pageSize, status: 'published', signal })
  const pages = [firstPage]
  const totalPages = Math.ceil(firstPage.total / Math.max(firstPage.page_size, 1))

  if (firstPage.has_next && totalPages > 1) {
    const pageNumbers = Array.from(
      { length: Math.min(totalPages, 1_000) - 1 },
      (_, index) => index + 2,
    )
    // Keep the request fan-out bounded while avoiding the old one-page-at-a-time
    // waterfall. The browser can make progress on several pages per round trip.
    for (let offset = 0; offset < pageNumbers.length; offset += 8) {
      const batch = await Promise.all(
        pageNumbers.slice(offset, offset + 8).map((page) => getSkills({
          page,
          pageSize,
          status: 'published',
          signal,
        })),
      )
      pages.push(...batch)
    }
  } else {
    let page = firstPage
    let pageNo = page.page
    while (page.has_next && pageNo < 1_000) {
      pageNo += 1
      page = await getSkills({ page: pageNo, pageSize, status: 'published', signal })
      pages.push(page)
    }
  }

  return pages.flatMap((page) => page.items)
}

const levelLabels: Record<JobLevel, string> = {
  intern: '实习',
  junior: '初级',
  intermediate: '中级',
  senior: '高级',
  expert: '专家',
}
const levelLabelsEnglish: Record<JobLevel, string> = {
  intern: 'Intern', junior: 'Junior', intermediate: 'Intermediate', senior: 'Senior', expert: 'Expert',
}

const statusLabels: Record<ReviewStatus, string> = {
  draft: '草稿',
  needs_review: '待审核',
  approved: '已批准',
  rejected: '已驳回',
  published: '已发布',
  archived: '已归档',
}
const statusLabelsEnglish: Record<ReviewStatus, string> = {
  draft: 'Draft', needs_review: 'Needs review', approved: 'Approved', rejected: 'Rejected', published: 'Published', archived: 'Archived',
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
/**
 * 岗位技能分组。
 *
 * 每项技能都带着自己的证据 ID（岗位抽取证据 `evidence_ids` 与生态证据
 * `ecosystem_evidence_ids`），此前只渲染名称与权重，能力要求因此是一句无法回溯
 * 的断言。这里把数据源摊到每项技能下面：生态证据可点开原文，两者都没有时如实说明
 * ——这是「支持人工核验」最低成本的一环。
 *
 * 岗位抽取证据只报条数不报编号：它没有对应的原文抽屉，编号本身是内部主键，抽屉里
 * 不外露内部标识是既有约定（同一处也不显示 job_id / job_number / 领域代码）。
 */
function JobSkillGroup({
  title,
  hint,
  skills,
  onOpenEvidence,
}: {
  title: string
  hint: string
  skills: JobDetail['required_skills']
  onOpenEvidence: (evidenceId: string, skillName: string) => void
}): ReactNode {
  const { text } = useUiLanguage()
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
                  {text('权重', 'Weight')} {percent(skill.weight)} · {text('置信度', 'Confidence')} {percent(skill.confidence)}
                </span>
              </div>
              <div
                className="jobs-page__skill-weight"
                role="img"
                aria-label={text(`${skill.skill_name} 权重 ${percent(skill.weight)}`, `${skill.skill_name} weight ${percent(skill.weight)}`)}
              >
                <span style={{ inlineSize: percent(skill.weight) }} />
              </div>
              <EvidenceIdList
                ids={skill.ecosystem_evidence_ids ?? []}
                label={text('生态证据：', 'Ecosystem evidence:')}
                onOpenEvidence={(evidenceId) => onOpenEvidence(evidenceId, skill.skill_name)}
              />
              {skill.evidence_ids.length > 0 && (
                <p className="jobs-page__optimization-evidence">
                  <span>{text(`岗位证据 ${skill.evidence_ids.length} 条`, `${skill.evidence_ids.length} job evidence items`)}</span>
                </p>
              )}
              {skill.evidence_ids.length === 0 && (skill.ecosystem_evidence_ids ?? []).length === 0 && (
                <p className="jobs-page__optimization-evidence">
                  <span>{text('该技能暂无可核验的数据源。', 'This skill has no verifiable data source yet.')}</span>
                </p>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p>{text(`暂无${title}。`, `No ${title.toLocaleLowerCase()}.`)}</p>
      )}
    </section>
  )
}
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

function getJobEditorErrorMessage(error: unknown, english = false): string {
  if (error instanceof ApiRequestError) {
    if (error.code === 'EXTRACTION_REVISION_CONFLICT') {
      return english ? 'The job was updated and these changes were not saved. Refresh and try again.' : '岗位已更新，本次修改未保存。请刷新后重试。'
    }
    if (error.code === 'EXTRACTION_IDEMPOTENCY_CONFLICT') {
      return english ? 'These changes have expired. Reopen the job and try again.' : '本次修改已失效，请重新打开岗位后重试。'
    }
    if (error.code === 'EXTRACTION_VALIDATION_FAILED') {
      return english ? `Job validation failed: ${error.message}` : `岗位信息校验失败：${error.message}`
    }
  }
  return getJobErrorMessage(error)
}

function getJobOptimizationErrorMessage(error: unknown, english = false): string {
  if (error instanceof ApiRequestError) {
    if (error.code === 'JOB_OPTIMIZATION_LLM_UNAVAILABLE' || error.status === 503) {
      return english ? `Capability update is unavailable; no version was published: ${error.message}` : `能力更新暂不可用，未发布新版本：${error.message}`
    }
    if (error.code === 'JOB_OPTIMIZATION_CONFLICT' || error.status === 409) {
      return english ? 'The job was updated and these changes were not saved. Refresh the job and try again.' : '岗位已更新，本次修改未保存。请刷新岗位后重试。'
    }
    if (error.code === 'JOB_OPTIMIZATION_INVALID') {
      return english ? `Job evidence or model output failed validation: ${error.message}` : `岗位相关证据或模型输出未通过校验：${error.message}`
    }
    if (error.code === 'NETWORK_ERROR') {
      return english ? 'The update connection was interrupted. Refresh the job version to verify whether it was published before retrying.' : '更新请求连接中断，请先刷新岗位版本核对是否已经发布，再重新发起更新。'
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
  const { english, locale, text } = useUiLanguage()
  const dimensions = english
    ? [
        { key: 'data_record_score', label: 'Data record quality' },
        { key: 'content_quality_score', label: 'Content quality' },
        { key: 'extraction_evidence_score', label: 'Extraction evidence quality' },
        { key: 'temporal_score', label: 'Freshness' },
        { key: 'content_independence_score', label: 'Content independence' },
      ] as typeof qualityDimensions
    : qualityDimensions
  if (!scores) {
    return (
      <section className="jobs-page__quality jobs-page__quality--empty" aria-labelledby="job-quality-heading">
        <h4 id="job-quality-heading">{text('JD 质量评分', 'JD quality score')}</h4>
        <p>{text('当前岗位版本还没有可用的评分。完成 JD 解析和评测后，这里会显示总分与各维度分数。', 'No score is available for this job version. Overall and dimension scores will appear after JD parsing and evaluation.')}</p>
      </section>
    )
  }

  const displayedTotal = scores.jd_overall_score ?? scores.jd_snapshot_quality_score
  const displayedTotalLabel = scores.jd_overall_score === null ? text('静态快照分', 'Snapshot score') : text('综合分', 'Overall score')

  return (
    <section className="jobs-page__quality" aria-labelledby="job-quality-heading">
      <div className="jobs-page__quality-head">
        <div>
          <h4 id="job-quality-heading">{text('JD 质量评分', 'JD quality score')}</h4>
          <p className="jobs-page__quality-caption">
            {(english ? { scored: 'Scored', partial: 'Partially scored', not_assessed: 'Not assessed', expired: 'Expired' } : qualityStatusLabels)[scores.score_status]} · {text('规则', 'Rubric')} {scores.rubric_version}
          </p>
        </div>
        <div className="jobs-page__quality-total" aria-label={text(`JD ${displayedTotalLabel} ${formatQualityScore(displayedTotal)} 分`, `JD ${displayedTotalLabel} ${formatQualityScore(displayedTotal)} points`)}>
          <span>{displayedTotalLabel}</span>
          <strong>{formatQualityScore(displayedTotal)}</strong>
          <span>/ 100</span>
        </div>
      </div>
      <ol className="jobs-page__quality-list">
        {dimensions.map((dimension) => {
          const score = scores[dimension.key]
          const width = score === null ? 0 : Math.min(100, Math.max(0, score))
          return (
            <li key={dimension.key}>
              <div className="jobs-page__quality-dimension-head">
                <span>{dimension.label}</span>
                <strong>{formatQualityScore(score)} {text('分', 'pts')}</strong>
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
        {text('评测时间：', 'Evaluated: ')}{formatDateTime(scores.score_as_of, locale)} · {text('快照评测 ID：', 'Snapshot evaluation ID: ')}<code>{scores.snapshot_evaluation_id}</code>
        {' · '}{text('岗位状态：', 'Job status: ')}{scores.observed_status}
        {scores.status_observed_at ? `（${formatDateTime(scores.status_observed_at, locale)}）` : ''}
      </p>
    </section>
  )
}

function formatDateTime(value: string | null, locale: 'zh-CN' | 'en-US' = 'zh-CN'): string {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat(locale, {
        dateStyle: 'medium',
        timeStyle: 'short',
      }).format(date)
}

function formatJobSources(
  sources: JobDetail['sources'] | null | undefined,
  english = false,
): string {
  if (!Array.isArray(sources) || sources.length === 0) return english ? 'Maintained manually' : '人工维护'
  const nameCounts = new Map<string, number>()
  for (const source of sources) {
    nameCounts.set(source.source_name, (nameCounts.get(source.source_name) ?? 0) + 1)
  }
  return sources.map((source) => (
    (nameCounts.get(source.source_name) ?? 0) > 1
      ? english
        ? `${source.source_name} (${source.source_type.split('_').map((part) => part[0]?.toUpperCase() + part.slice(1)).join(' ') || 'Other source'})`
        : `${source.source_name}（${sourceTypeLabels[source.source_type] ?? '其他来源'}）`
      : source.source_name
  )).join(english ? ', ' : '、')
}

function formatTrendTime(value: string, locale: 'zh-CN' | 'en-US' = 'zh-CN'): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat(locale, {
        month: 'numeric',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      }).format(date)
}

function formatEcosystemCapability(topic: EcosystemTrendTopic, english = false): string {
  const capabilityId = topic.job_relevance?.capability_id ?? topic.capability_id
  const capabilityName = topic.job_relevance?.capability_name ?? topic.capability_name
  if (english) return capabilityName || 'Emerging technology capability'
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
  english = false,
): string {
  const lifecycle = english
    ? topic.lifecycle_state.charAt(0).toUpperCase() + topic.lifecycle_state.slice(1)
    : ecosystemLifecycleLabels[topic.lifecycle_state]
  const details = [english ? `Stage: ${lifecycle}` : `阶段：${lifecycle}`]
  const parent = topics.find((candidate) => candidate.topic_id === topic.parent_topic_id)

  if (parent) {
    details.push(english ? `Parent: ${parent.canonical_name || parent.topic_name}` : `上级：${parent.canonical_name || parent.topic_name}`)
  } else if (topic.parent_topic_id && topic.ecosystems.length > 0) {
    details.push(english ? `Ecosystem: ${topic.ecosystems.join(', ')}` : `技术生态：${topic.ecosystems.join('、')}`)
  }
  if (topic.concepts.length > 0) {
    details.push(english ? `Related concepts: ${topic.concepts.slice(0, 3).join(', ')}` : `关联概念：${topic.concepts.slice(0, 3).join('、')}`)
  }
  if (topic.use_cases.length > 0) {
    details.push(english ? `Use cases: ${topic.use_cases.slice(0, 2).join(', ')}` : `使用场景：${topic.use_cases.slice(0, 2).join('、')}`)
  }
  if (topic.score_breakdown) {
    details.push(english ? `Trend score: ${percent(topic.score_breakdown.total_score)}` : `趋势评分：${percent(topic.score_breakdown.total_score)}`)
  }
  if (topic.job_relevance?.usage_scenario) {
    details.push(english ? `Job relevance: ${topic.job_relevance.usage_scenario}` : `岗位关联：${topic.job_relevance.usage_scenario}`)
  }

  return details.join(' · ')
}

function formatEmptyJobTrendMessage(snapshot: EcosystemTrendSnapshot, english = false): string {
  if (snapshot.job_match?.status === 'unsupported_role') {
    return english ? 'This job is outside automatic technology-trend updates; the job remains fully usable.' : '当前岗位不属于技术热点自动更新范围，岗位本身可正常使用。'
  }
  if (snapshot.job_match?.status === 'no_relevant_topics') {
    const family = snapshot.job_match.role_family
      ? (english ? snapshot.job_match.role_family.replaceAll('_', ' ') : ecosystemRoleFamilyLabels[snapshot.job_match.role_family] ?? '技术')
      : (english ? 'technology' : '技术')
    return english
      ? `The job was identified as ${family}, but no topics in this batch passed both relevance and evidence thresholds.`
      : `已识别为${family}岗位，但本批热点没有同时通过相关性与证据门槛的更新项。`
  }
  return english ? 'No updateable topics currently pass both job relevance and evidence validation.' : '当前没有通过岗位相关性与证据校验的可更新热点。'
}

function formatJobTrendSubmitLabel(snapshot: EcosystemTrendSnapshot, english = false): string {
  if (snapshot.topics.length > 0) return english ? 'Confirm update' : '确认更新'
  return snapshot.job_match?.status === 'unsupported_role'
    ? (english ? 'Not applicable to this job' : '当前岗位不适用')
    : (english ? 'No updates available' : '暂无可更新项')
}

/**
 * 一次能力更新引用到的全部生态证据 id，去重后保持首次出现的顺序。
 *
 * 赛题原文是「提供更新说明**及数据源**」。change_summary 只兑现了前半句：
 * 数据源必须能落到具体证据条目上，否则「哪条来源支撑了这次变化」无从核对。
 */
function collectOptimizationEvidenceIds(result: JobOptimizationResult): string[] {
  return [...new Set(result.skills.flatMap((skill) => skill.ecosystem_evidence_ids ?? []))]
}

/** 一次能力更新引用到的全部生态技能候选 id，去重后保持首次出现的顺序。 */
function collectOptimizationCandidateIds(result: JobOptimizationResult): string[] {
  return [...new Set(result.skills.flatMap((skill) => skill.ecosystem_skill_candidate_ids ?? []))]
}

function EvidenceIdList({
  ids,
  label,
  onOpenEvidence,
}: {
  ids: string[]
  label: string
  onOpenEvidence: (evidenceId: string) => void
}) {
  const { text } = useUiLanguage()
  if (ids.length === 0) return null
  return (
    <p className="jobs-page__optimization-evidence">
      <span>{label}</span>
      {ids.map((evidenceId) => (
        <button
          key={evidenceId}
          type="button"
          className="jobs-page__optimization-evidence-chip"
          title={text('点击查看证据原文', 'Open source evidence')}
          onClick={() => onOpenEvidence(evidenceId)}
        >
          {evidenceId}
        </button>
      ))}
    </p>
  )
}

function JobOptimizationResultPanel({
  result,
  onOpenEvidence,
}: {
  result: JobOptimizationResult
  onOpenEvidence: (evidenceId: string, topicName: string) => void
}) {
  const { text } = useUiLanguage()
  const addedSkillCount = result.skills.filter((skill) => skill.action === 'add').length
  const evidenceIds = collectOptimizationEvidenceIds(result)
  const candidateIds = collectOptimizationCandidateIds(result)

  return (
    <section
      className="jobs-page__optimization-result"
      aria-labelledby="job-optimization-result-heading"
    >
      <div className="jobs-page__optimization-result-heading">
        <div>
          <h4 id="job-optimization-result-heading">{text('能力更新结果', 'Capability update result')}</h4>
          <p>{result.change_summary}</p>
        </div>
        <span className={`rw-pill${result.changed ? ' rw-pill--published' : ''}`}>
          {result.changed ? text('已发布', 'Published') : text('无内容变化', 'No content changes')}
        </span>
      </div>

      <dl className="jobs-page__optimization-facts">
        <div>
          <dt>{text('岗位版本', 'Job version')}</dt>
          <dd>v{result.previous_version} → v{result.version}</dd>
        </div>
        <div>
          <dt>{text('模型审核', 'Model review')}</dt>
          <dd>{result.model_name}</dd>
        </div>
        <div>
          <dt>{text('处理耗时', 'Duration')}</dt>
          <dd>{(result.latency_ms / 1000).toFixed(1)} {text('秒', 'seconds')}</dd>
        </div>
        <div>
          <dt>{text('技能变动', 'Skill changes')}</dt>
          <dd>{text(`新增 ${addedSkillCount} · 移除 ${result.removed_skills.length}`, `Added ${addedSkillCount} · Removed ${result.removed_skills.length}`)}</dd>
        </div>
        <div>
          <dt>{text('抽取修订', 'Extraction revision')}</dt>
          <dd>{result.extraction_revision_no ? `r${result.extraction_revision_no}` : '—'}</dd>
        </div>
        <div>
          <dt>{text('模型调用', 'Model calls')}</dt>
          <dd>{result.llm_requests} {text('次', 'calls')} · {result.input_tokens + result.output_tokens} tokens</dd>
        </div>
        <div>
          <dt>{text('引用数据源', 'Cited sources')}</dt>
          <dd>{text(`证据 ${evidenceIds.length} 条 · 生态技能候选 ${candidateIds.length} 项`, `${evidenceIds.length} evidence · ${candidateIds.length} skill candidates`)}</dd>
        </div>
      </dl>

      <div className="jobs-page__optimization-block">
        <strong>{text('更新说明及数据源', 'Update notes and data sources')}</strong>
        <p>{result.change_summary}</p>
        {evidenceIds.length > 0 ? (
          <EvidenceIdList
            ids={evidenceIds}
            label={text('本次更新引用的生态证据：', 'Ecosystem evidence cited by this update:')}
            onOpenEvidence={(evidenceId) => onOpenEvidence(evidenceId, result.job_name)}
          />
        ) : (
          <p className="jobs-page__evidence-note">{text('本次更新没有引用生态证据，技能变化仅来自模型审核。', 'This update cites no ecosystem evidence; the skill changes come from model review only.')}</p>
        )}
        {candidateIds.length > 0 && (
          <p className="jobs-page__optimization-evidence">
            <span>{text('关联生态技能候选：', 'Related ecosystem skill candidates:')}</span>
            {candidateIds.map((candidateId) => (
              <span key={candidateId} className="jobs-page__optimization-evidence-chip is-static">{candidateId}</span>
            ))}
          </p>
        )}
      </div>

      <div className="jobs-page__optimization-block">
        <strong>{text('优化后岗位定义', 'Optimized job definition')}</strong>
        <p>{result.definition}</p>
      </div>

      <div className="jobs-page__optimization-block">
        <strong>{text(`优化后技能列表（${result.skills.length}）`, `Optimized skills (${result.skills.length})`)}</strong>
        {result.skills.length ? (
          <ul className="jobs-page__optimization-skill-list">
            {result.skills.map((skill) => (
              <li key={skill.skill_id}>
                <div>
                  <strong>{skill.name}</strong>
                  <span>{skill.requirement_type === 'required' ? text('必备', 'Required') : text('加分', 'Preferred')}</span>
                  <span>{skill.action === 'add' ? text('新增', 'Added') : text('保留', 'Retained')}</span>
                  <span>{text('权重', 'Weight')} {percent(skill.weight)} · {text('置信度', 'Confidence')} {percent(skill.confidence)}</span>
                </div>
                <p>{skill.reason}</p>
                <EvidenceIdList
                  ids={skill.ecosystem_evidence_ids ?? []}
                  label={text('数据源：', 'Sources:')}
                  onOpenEvidence={(evidenceId) => onOpenEvidence(evidenceId, skill.name)}
                />
              </li>
            ))}
          </ul>
        ) : (
          <p>{text('没有岗位技能。', 'No job skills.')}</p>
        )}
      </div>

      {result.removed_skills.length > 0 && (
        <div className="jobs-page__optimization-block">
          <strong>{text('移除技能及审核原因', 'Removed skills and review reasons')}</strong>
          <ul className="jobs-page__optimization-removal-list">
            {result.removed_skills.map((skill) => (
              <li key={skill.skill_id}><strong>{skill.name}</strong>{skill.reason}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="jobs-page__optimization-block">
        <strong>{text('优化后核心职责', 'Optimized core responsibilities')}</strong>
        {result.responsibilities.length ? (
          <ul>{result.responsibilities.map((responsibility) => (
            <li key={responsibility}>{responsibility}</li>
          ))}</ul>
        ) : <p>{text('暂无核心职责。', 'No core responsibilities.')}</p>}
      </div>

      <div className="jobs-page__optimization-block">
        <strong>{text('优化后应用场景', 'Optimized application scenarios')}</strong>
        {result.application_scenarios.length ? (
          <ul>{result.application_scenarios.map((scenario) => (
            <li key={scenario}>{scenario}</li>
          ))}</ul>
        ) : <p>{text('暂无应用场景。', 'No application scenarios.')}</p>}
      </div>
    </section>
  )
}

/**
 * 定向生成的证据与数据源。
 *
 * 后端每次生成都会返回参考岗位、匹配到的技术热点（含是否多源互证）、未验证的公开
 * 网页摘要和聚类候选数，页面此前一条都不渲染——「这个新岗位凭什么这么定义」因此
 * 没有出口，而它恰恰是幻觉防控里最该被看见的一环。
 *
 * 这些字段只存在于本次生成的响应里。岗位重新打开后要复核来源，看的是「证据质量」
 * 页的生成依据，以及下方每项技能各自的数据源。
 */
function JobGenerationEvidencePanel({
  result,
  resolveFieldName,
}: {
  result: GeneratedJobResult
  resolveFieldName: (fieldCode: string) => string
}) {
  const { text } = useUiLanguage()
  const crossVerifiedTopics = result.matched_topics.filter((topic) => topic.robust_cross_source)
  const topicEvidenceCount = result.matched_topics.reduce(
    (total, topic) => total + topic.evidence_count,
    0,
  )

  return (
    <section
      className="jobs-page__generation-result"
      aria-labelledby="job-generation-evidence-heading"
    >
      <div className="jobs-page__optimization-result-heading">
        <div>
          <h4 id="job-generation-evidence-heading">{text('生成证据与数据源', 'Generation evidence and data sources')}</h4>
          <p>{result.generation_summary}</p>
        </div>
        <span className="rw-pill rw-pill--published">{text('已发布', 'Published')}</span>
      </div>

      <dl className="jobs-page__optimization-facts">
        <div>
          <dt>{text('参考岗位', 'Reference jobs')}</dt>
          <dd>{text(`${result.reference_jobs.length} 个`, `${result.reference_jobs.length} jobs`)}</dd>
        </div>
        <div>
          <dt>{text('多源互证热点', 'Cross-verified trends')}</dt>
          <dd>{text(`${crossVerifiedTopics.length} / ${result.matched_topics.length} 个`, `${crossVerifiedTopics.length} of ${result.matched_topics.length}`)}</dd>
        </div>
        <div>
          <dt>{text('热点证据', 'Trend evidence')}</dt>
          <dd>{text(`${topicEvidenceCount} 条`, `${topicEvidenceCount} items`)}</dd>
        </div>
        <div>
          <dt>{text('公开网页摘要', 'Public web summaries')}</dt>
          <dd>{text(`${result.web_sources.length} 条`, `${result.web_sources.length} items`)}</dd>
        </div>
        <div>
          <dt>{text('聚类候选', 'Clustered candidates')}</dt>
          <dd>{text(`${result.discovery_candidate_count} 个`, `${result.discovery_candidate_count} candidates`)}</dd>
        </div>
        <div>
          <dt>{text('生成模型', 'Model')}</dt>
          <dd>{result.model_name}</dd>
        </div>
        <div>
          <dt>{text('模型调用', 'Model calls')}</dt>
          <dd>{result.llm_requests} {text('次', 'calls')} · {result.input_tokens + result.output_tokens} tokens</dd>
        </div>
        <div>
          <dt>{text('生成耗时', 'Duration')}</dt>
          <dd>{(result.latency_ms / 1000).toFixed(1)} {text('秒', 'seconds')}</dd>
        </div>
      </dl>

      <div className="jobs-page__optimization-block">
        <strong>{text('目标方向', 'Target direction')}</strong>
        <p>{result.direction}</p>
      </div>

      <div className="jobs-page__optimization-block">
        <strong>{text(`参考岗位（${result.reference_jobs.length}）`, `Reference jobs (${result.reference_jobs.length})`)}</strong>
        <p className="jobs-page__evidence-note">{text('本次生成的每项技能都必须来自这些已发布岗位的技能证据，或来自已通过多源门槛的生态技能候选。', 'Every generated skill must come from the verified skill evidence of these published jobs, or from ecosystem skill candidates that already passed the multi-source threshold.')}</p>
        {result.reference_jobs.length ? (
          <ul className="jobs-page__generation-reference-list">
            {result.reference_jobs.map((reference) => (
              <li key={reference.job_version_id}>
                <strong>{reference.name}</strong>
                <span>{resolveFieldName(reference.field)}</span>
              </li>
            ))}
          </ul>
        ) : <p>{text('没有参考岗位。', 'No reference jobs.')}</p>}
      </div>

      <div className="jobs-page__optimization-block">
        <strong>{text(`匹配的技术热点（${result.matched_topics.length}）`, `Matched technology trends (${result.matched_topics.length})`)}</strong>
        {result.matched_topics.length ? (
          <ul className="jobs-page__generation-topic-list">
            {result.matched_topics.map((topic) => (
              <li key={topic.topic_id}>
                <div>
                  <strong>{topic.capability_name}</strong>
                  {/* 主题名与能力名常常相同（生态侧同名归一），相同就不重复占一行。 */}
                  {topic.topic_name !== topic.capability_name && <span>{topic.topic_name}</span>}
                  <span className={topic.robust_cross_source ? 'is-verified' : ''}>
                    {topic.robust_cross_source ? text('多源互证', 'Cross-verified') : text('单源观察', 'Single source')}
                  </span>
                  <span>{text(`证据 ${topic.evidence_count} 条`, `${topic.evidence_count} evidence`)}</span>
                </div>
              </li>
            ))}
          </ul>
        ) : <p className="jobs-page__evidence-note">{text('本次生成没有匹配到技术热点，技能全部来自已发布岗位的技能证据。', 'No technology trend matched this generation; all skills come from the skill evidence of published jobs.')}</p>}
      </div>

      {result.web_sources.length > 0 && (
        <div className="jobs-page__optimization-block">
          <strong>{text(`未验证的公开网页摘要（${result.web_sources.length}）`, `Unverified public web summaries (${result.web_sources.length})`)}</strong>
          <p className="jobs-page__evidence-note">{text('仅作为补充上下文参与生成，不能作为技能证据。', 'These only supply extra context to the model and can never serve as skill evidence.')}</p>
          <ul className="jobs-page__generation-source-list">
            {result.web_sources.map((source) => (
              <li key={source.url}>
                <div>
                  <a href={source.url} target="_blank" rel="noreferrer">{source.title}</a>
                  <span>{source.source}</span>
                </div>
                <p>{source.snippet}</p>
              </li>
            ))}
          </ul>
        </div>
      )}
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
  const { english, locale, text } = useUiLanguage()
  const visibleLevelLabels = english ? levelLabelsEnglish : levelLabels
  const visibleStatusLabels = english ? statusLabelsEnglish : statusLabels
  const visibleStatusFilterOptions: Array<{ value: ReviewStatus | ''; label: string }> = [
    { value: '', label: text('全部状态', 'All statuses') },
    { value: 'published', label: visibleStatusLabels.published },
    { value: 'archived', label: visibleStatusLabels.archived },
  ]
  const [keywordInput, setKeywordInput] = useState('')
  const [keyword, setKeyword] = useState('')
  const [fieldFilter, setFieldFilter] = useState('')
  const [levelFilter, setLevelFilter] = useState<JobLevel | ''>('')
  const [statusFilter, setStatusFilter] = useState<ReviewStatus | ''>('published')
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
  const [generationResult, setGenerationResult] = useState<GeneratedJobResult | null>(null)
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
  const [isLoadingSkillOptions, setIsLoadingSkillOptions] = useState(false)
  const [skillOptionsError, setSkillOptionsError] = useState<string | null>(null)
  const archiveControllerRef = useRef<AbortController | null>(null)
  const mutationControllerRef = useRef<AbortController | null>(null)
  const editorControllerRef = useRef<AbortController | null>(null)
  const skillOptionsControllerRef = useRef<AbortController | null>(null)
  const skillOptionsPromiseRef = useRef<Promise<void> | null>(null)
  const skillOptionsLoadedRef = useRef(false)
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
    void loadAllOccupationFields(controller.signal)
      .then((items) => {
        if (!controller.signal.aborted) setFields(items)
      })
      .catch(() => {
        if (!controller.signal.aborted) setFields([])
      })
    return () => controller.abort()
  }, [])

  function ensureSkillOptionsLoaded(): Promise<void> {
    if (skillOptionsLoadedRef.current || skillOptionsPromiseRef.current) {
      return skillOptionsPromiseRef.current ?? Promise.resolve()
    }

    const controller = new AbortController()
    skillOptionsControllerRef.current = controller
    setIsLoadingSkillOptions(true)
    setSkillOptionsError(null)

    const promise = loadAllPublishedSkills(controller.signal)
      .then((items) => {
        if (controller.signal.aborted) return
        setSkillOptions(items)
        skillOptionsLoadedRef.current = true
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setSkillOptionsError(getJobErrorMessage(error))
        setSkillOptions([])
        skillOptionsLoadedRef.current = false
      })
      .finally(() => {
        if (skillOptionsPromiseRef.current === promise) {
          skillOptionsPromiseRef.current = null
          skillOptionsControllerRef.current = null
          if (!controller.signal.aborted) setIsLoadingSkillOptions(false)
        }
      })
    skillOptionsPromiseRef.current = promise
    return promise
  }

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
    return () => skillOptionsControllerRef.current?.abort()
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
    // 生成证据跟着它所属的岗位走：切到别的岗位就丢弃，切回同一个岗位（生成成功后
    // 立即选中的就是它）保留，否则刚生成的证据会被这次选中顺手清掉。
    setGenerationResult((current) => (current?.job_id === jobId ? current : null))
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
    setGenerationResult(null)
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
            message: text('暂无热点缓存，仍可继续生成。', 'No trend cache is available; generation can still continue.'),
          })
          return
        }
        setGenerationTrendState({
          status: 'error',
          message: text(`热点读取失败：${getJobErrorMessage(error)}`, `Could not load trends: ${getJobErrorMessage(error)}`),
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
      setGenerationResult(result)
      setIsGenerationOpen(false)
      setGenerationDirection('')
      setFeedback(
        text(
          `岗位 ${result.job_name} 已生成并发布；生成质量 ${result.generated_quality?.overall_score.toFixed(1) ?? '旧版未评分'} 分；数据源：${result.source_name}`,
          `Job ${result.job_name} was generated and published; quality score ${result.generated_quality?.overall_score.toFixed(1) ?? 'not scored by the legacy version'}; source: ${result.source_name}`,
        ),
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
      setFeedback(text(`岗位“${draft.job_name.trim()}”已创建`, `Job “${draft.job_name.trim()}” created`))
      reload()
      selectJob(result.job_id)
    } catch (error) {
      if (!controller.signal.aborted) setMutationError(text(`创建失败：${getJobErrorMessage(error)}`, `Create failed: ${getJobErrorMessage(error)}`))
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
    void ensureSkillOptionsLoaded()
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
          message: text(`读取当前岗位版本失败：${getJobEditorErrorMessage(error)}`, `Could not load current job version: ${getJobEditorErrorMessage(error, true)}`),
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
            message: text('暂无热榜数据。', 'No trend data is available.'),
          })
          return
        }
        setEcosystemTrendState({
          status: 'error',
          message: text(`热榜读取失败：${getJobErrorMessage(error)}`, `Could not load trends: ${getJobErrorMessage(error)}`),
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
          text(`岗位能力已通过 ${result.model_name} 审核并发布 v${result.version}；评分已加入后台队列`, `Job capabilities passed ${result.model_name} review and were published as v${result.version}; scoring was queued.`),
        )
        reload()
      } else {
        setFeedback(text(`审核完成，岗位内容没有变化，继续使用 v${result.version}`, `Review completed with no job content changes; continuing with v${result.version}.`))
      }
    } catch (error: unknown) {
      if (!controller.signal.aborted) {
        const conflict = error instanceof ApiRequestError && (
          error.status === 409 || error.code === 'JOB_OPTIMIZATION_CONFLICT'
        )
        if (conflict) optimizationRequestRef.current = null
        setOptimizationConflict(conflict)
        setOptimizationError(getJobOptimizationErrorMessage(error, english))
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
          setJobEditorError(text(`岗位结构已保存，但备注未保存：${getJobEditorErrorMessage(error)}`, `Job structure was saved, but the note was not: ${getJobEditorErrorMessage(error, true)}`))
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
          ? text(`岗位信息已保存，已发布新的岗位版本（抽取修订 r${result.current.revision_no}）；评分已加入后台队列`, `Job information was saved and a new version was published (extraction revision r${result.current.revision_no}); scoring was queued.`)
          : text('岗位信息已保存，结构化内容没有变化', 'Job information was saved with no structured content changes.'),
      )
      setDetailState({ status: 'loading', jobId: selectedJobId })
      reload()
    } catch (error) {
      if (!controller.signal.aborted) {
        setJobEditorConflict(isJobEditorConflict(error))
        setJobEditorError(text(`保存失败：${getJobEditorErrorMessage(error)}`, `Save failed: ${getJobEditorErrorMessage(error, true)}`))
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
          ? text(`岗位“${archiveTarget.jobName}”已归档`, `Job “${archiveTarget.jobName}” archived`)
          : text(`岗位“${archiveTarget.jobName}”已恢复发布`, `Job “${archiveTarget.jobName}” restored to published`),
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
        eyebrow={text('岗位知识', 'Occupation knowledge')}
        title={text('岗位库', 'Jobs catalog')}
        actions={
          canEdit ? (
            <div className="jobs-page__header-actions">
              <button
                type="button"
                className="rw-button"
                onClick={openJobGeneration}
              >
                <Sparkles size={16} aria-hidden="true" />{text('AI 生成岗位', 'Generate job with AI')}
              </button>
              <button
                type="button"
                className="rw-button rw-button--primary"
                onClick={() => {
                  setMutationError(null)
                  void ensureSkillOptionsLoaded()
                  setIsCreating(true)
                }}
              >
                <Plus size={16} aria-hidden="true" />{text('新建岗位', 'New job')}
              </button>
            </div>
          ) : undefined
        }
      />

      {feedback && (
        <ResourceFeedback tone="success" title={text('岗位已更新', 'Job updated')}>{feedback}</ResourceFeedback>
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
          <strong>{text('岗位索引', 'Job index')}</strong>
        </div>
        <label className="rw-control rw-control--wide">
          <span>{text('关键词', 'Keyword')}</span>
          <input
            value={keywordInput}
            onChange={(event) => setKeywordInput(event.target.value)}
            placeholder={text('岗位名称', 'Job name')}
          />
        </label>
        <label className="rw-control">
          <span>{text('领域', 'Field')}</span>
          <ThemedSelect
            value={fieldFilter}
            onChange={(event) => {
              setPage(1)
              setFieldFilter(event.target.value)
            }}
          >
            <option value="">{text('全部领域', 'All fields')}</option>
            {fields.map((field) => (
              <option key={field.code} value={field.code}>
                {field.display_name}
              </option>
            ))}
          </ThemedSelect>
        </label>
        <label className="rw-control">
          <span>{text('层级', 'Level')}</span>
          <ThemedSelect
            value={levelFilter}
            onChange={(event) => {
              setPage(1)
              setLevelFilter(event.target.value as JobLevel | '')
            }}
          >
            <option value="">{text('全部层级', 'All levels')}</option>
            {levels.map((level) => (
              <option key={level} value={level}>
                {visibleLevelLabels[level]}
              </option>
            ))}
          </ThemedSelect>
        </label>
        <label className="rw-control">
          <span>{text('状态', 'Status')}</span>
          <ThemedSelect
            value={statusFilter}
            onChange={(event) => {
              setPage(1)
              setStatusFilter(event.target.value as ReviewStatus | '')
            }}
          >
            {visibleStatusFilterOptions.map((option) => (
              <option key={option.value || 'all'} value={option.value}>
                {option.label}
              </option>
            ))}
          </ThemedSelect>
        </label>
        <button className="rw-button" type="submit"><Search size={15} aria-hidden="true" />{text('应用筛选', 'Apply filters')}</button>
      </form>

      {listState.status === 'loading' && <ResourceFeedback tone="loading">{text('正在读取岗位索引……', 'Loading job index…')}</ResourceFeedback>}
      {listState.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title={text('岗位索引不可用', 'Job index unavailable')}
          action={<button className="rw-button" type="button" onClick={reload}><RefreshCw size={15} aria-hidden="true" />{text('重新加载', 'Reload')}</button>}
        >
          {listState.message}
        </ResourceFeedback>
      )}
      {listState.status === 'success' &&
        (listState.data.items.length === 0 ? (
          <ResourceEmpty
            title={text('暂无符合条件的岗位', 'No matching jobs')}
            description={canEdit ? text('调整筛选条件，或创建首个岗位。', 'Adjust the filters or create the first job.') : text('调整筛选条件后重试。', 'Adjust the filters and try again.')}
            action={canEdit ? <button className="rw-button rw-button--primary" type="button" onClick={() => { void ensureSkillOptionsLoaded(); setIsCreating(true) }}><Plus size={16} aria-hidden="true" />{text('新建岗位', 'New job')}</button> : undefined}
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
                  aria-label={text(`打开岗位 ${job.job_name}`, `Open job ${job.job_name}`)}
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
                    <span className={`rw-pill rw-pill--${job.status}`}>{visibleStatusLabels[job.status]}</span>
                  </div>
                  <div className="rw-job-card__meta">
                    <span>{resolveFieldName(job.field)}</span>
                    <span>{visibleLevelLabels[job.level]}</span>
                  </div>
                  {job.note && <p className="jobs-page__job-note">{text('备注：', 'Note: ')}{job.note}</p>}
                  <div className="rw-confidence" aria-label={text(`置信度 ${confidencePercent}%`, `Confidence ${confidencePercent}%`)}>
                    <span>{text('置信度', 'Confidence')}</span>
                    <div><i style={{ width: `${confidencePercent}%` }} /></div>
                    <strong>{confidencePercent}%</strong>
                  </div>
                  <footer className="rw-job-card__footer">
                    <time dateTime={job.published_at ?? undefined}>{text('发布时间：', 'Published: ')}{formatDateTime(job.published_at, locale)}</time>
                    <div className="jobs-page__card-actions">
                      <button className="rw-button rw-button--quiet" type="button" onClick={() => selectJob(job.job_id)}>{text('打开岗位', 'Open job')}</button>
                      {canEdit && (
                        <button className="rw-button rw-button--quiet" type="button" onClick={() => requestArchive(job)}>
                          {job.status === 'archived' ? text('取消归档', 'Unarchive') : text('归档', 'Archive')}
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
          label={text('岗位分页', 'Jobs pagination')}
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
            <div><small>{text('自然语言生成', 'Natural-language generation')}</small><h3 id="generate-job-heading">{text('生成并发布新岗位', 'Generate and publish a new job')}</h3></div>
            <button
              type="button"
              aria-label={text('关闭', 'Close')}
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
              {text('生成成功后直接发布到岗位库，并归入“AI 新岗位发现”数据源。', 'Successful generations publish directly to the jobs catalog under the “AI Job Discovery” source.')}
            </p>
            <label>
              <span>{text('岗位方向', 'Job direction')}</span>
              <textarea
                value={generationDirection}
                onChange={(event) => setGenerationDirection(event.target.value)}
                placeholder={text('例如：面向企业知识库问答、RAG 检索与多智能体编排的 AI 应用工程岗位', 'For example: an AI application engineering role for enterprise knowledge Q&A, RAG, and multi-agent orchestration')}
                disabled={isGenerating}
                minLength={8}
                maxLength={1000}
                required
                rows={5}
              />
            </label>
            <div className="jobs-page__generation-options">
              <label>
                <span>{text('所属领域', 'Field')}</span>
                <ThemedSelect
                  value={generationField}
                  onChange={(event) => setGenerationField(event.target.value)}
                  disabled={isGenerating}
                >
                  <option value="">{text('根据参考岗位自动选择', 'Choose automatically from reference jobs')}</option>
                  {publishedFields.map((field) => (
                    <option key={field.code} value={field.code}>{field.display_name}</option>
                  ))}
                </ThemedSelect>
              </label>
              <label>
                <span>{text('岗位层级', 'Job level')}</span>
                <ThemedSelect
                  value={generationLevel}
                  onChange={(event) => setGenerationLevel(event.target.value as JobLevel | '')}
                  disabled={isGenerating}
                >
                  <option value="">{text('根据描述自动判断', 'Infer automatically from the description')}</option>
                  {levels.map((level) => (
                    <option key={level} value={level}>{visibleLevelLabels[level]}</option>
                  ))}
                </ThemedSelect>
              </label>
            </div>
            <section className="jobs-page__generation-hotspots" aria-label={text('已缓存技术热点', 'Cached technology trends')}>
              <strong>{text('已缓存技术热点', 'Cached technology trends')}</strong>
              {generationTrendState.status === 'loading' && <p>{text('正在读取现有热点……', 'Loading existing trends…')}</p>}
              {generationTrendState.status === 'success' && (
                generationTrendState.data.topics.length > 0
                  ? <p>{generationTrendState.data.topics.slice(0, 6).map((topic) => topic.capability_name).join(' · ')}</p>
                  : <p>{text('暂无相关热点。', 'No relevant trends yet.')}</p>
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
              <span>{text('允许补充公开网页摘要', 'Allow public web summaries')}</span>
            </label>
            {generationError && (
              <ResourceFeedback tone="error" title={text('岗位未生成', 'Job was not generated')}>{generationError}</ResourceFeedback>
            )}
            <footer>
              <button className="rw-button" type="button" disabled={isGenerating} onClick={closeGenerationDialog}>{text('取消', 'Cancel')}</button>
              <button
                className="rw-button rw-button--primary"
                type="submit"
                disabled={isGenerating || generationDirection.trim().length < 8}
              >
                {isGenerating ? text('正在核验证据并生成……', 'Validating evidence and generating…') : text('生成并直接发布', 'Generate and publish')}
              </button>
            </footer>
          </form>
        </JobDialog>
      )}

      {isCreating && (
        <JobDialog className="jobs-page__dialog--form" labelledBy="create-job-heading" onClose={closeCreateDialog}>
          <header><div><small>{text('新岗位', 'New job')}</small><h3 id="create-job-heading">{text('新建岗位', 'Create job')}</h3></div><button type="button" disabled={isCreatingBusy} onClick={closeCreateDialog} aria-label={text('关闭', 'Close')}>×</button></header>
          {isLoadingSkillOptions && <ResourceFeedback tone="loading">{text('正在读取已发布技能……', 'Loading published skills…')}</ResourceFeedback>}
          {skillOptionsError && <ResourceFeedback tone="error">{text(`技能字典读取失败：${skillOptionsError}`, `Could not load the skill catalog: ${skillOptionsError}`)}</ResourceFeedback>}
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
          eyebrow={text('岗位详情', 'Job details')}
          title={displayedDetailState?.status === 'success' ? displayedDetailState.data.job_name : text('正在读取岗位', 'Loading job')}
          labelledBy="job-detail-heading"
          onClose={closeDetail}
        >
          {displayedDetailState?.status === 'loading' && <p role="status">{text('正在加载岗位详情……', 'Loading job details…')}</p>}
          {displayedDetailState?.status === 'error' && <ResourceFeedback tone="error" title={text('岗位详情不可用', 'Job details unavailable')}>{displayedDetailState.message}</ResourceFeedback>}
          {displayedDetailState?.status === 'success' && (
            <div className="jobs-page__detail">
              {isEditingJob ? (
                jobEditorState?.status === 'loading' ? (
                  <ResourceFeedback tone="loading" title={text('正在准备编辑表单', 'Preparing the edit form')}>{text('读取当前岗位版本……', 'Loading the current job version…')}</ResourceFeedback>
                ) : jobEditorState?.status === 'error' ? (
                  <ResourceFeedback
                    tone="error"
                    title={text('岗位编辑器不可用', 'Job editor unavailable')}
                    action={<button className="rw-button" type="button" onClick={() => openJobEditor(displayedDetailState.data)}>{text('重新读取', 'Reload')}</button>}
                  >
                    {jobEditorState.message}
                  </ResourceFeedback>
                ) : jobEditorState?.status === 'ready' ? (
                  <>
                    {jobEditorConflict && jobEditorError && (
                      <ResourceFeedback
                        tone="error"
                        title={text('岗位版本需要刷新', 'Job version needs refreshing')}
                        action={<button className="rw-button" type="button" onClick={refreshAfterJobConflict}>{text('刷新岗位', 'Refresh job')}</button>}
                      >
                        {jobEditorError}
                      </ResourceFeedback>
                    )}
                    {isLoadingSkillOptions && <ResourceFeedback tone="loading">{text('正在读取已发布技能……', 'Loading published skills…')}</ResourceFeedback>}
                    {skillOptionsError && <ResourceFeedback tone="error">{text(`技能字典读取失败：${skillOptionsError}`, `Could not load the skill catalog: ${skillOptionsError}`)}</ResourceFeedback>}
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
                        <TrendingUp size={16} aria-hidden="true" />{text('更新岗位能力', 'Update job capabilities')}
                      </button>
                    )}
                    {onOpenEvidenceQuality && (
                      <button type="button" className="rw-button" disabled={isOptimizing} onClick={openEvidenceQuality}>
                        <ShieldCheck size={16} aria-hidden="true" />{text('查看 JD 评分', 'View JD score')}
                      </button>
                    )}
                    {onOpenVersionManagement && (
                      <button type="button" className="rw-button" disabled={isOptimizing} onClick={openVersionManagement}>
                        <History size={16} aria-hidden="true" />{text('版本管理', 'Version history')}
                      </button>
                    )}
                    {canEdit && (
                      <button type="button" className="rw-button" disabled={isOptimizing} onClick={() => openJobEditor(displayedDetailState.data)}>
                        {text('编辑岗位信息', 'Edit job information')}
                      </button>
                    )}
                    {canEdit && (
                      <button type="button" className="rw-button" disabled={isOptimizing} onClick={() => requestArchive(displayedDetailState.data)}>
                        {displayedDetailState.data.status === 'archived' ? text('取消归档', 'Unarchive') : text('归档岗位', 'Archive job')}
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
                        <h4 id="job-optimization-heading">{text('能力更新', 'Capability update')}</h4>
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
                                <strong>{text('技术热点', 'Technology trends')}</strong>
                                {ecosystemTrendState.status === 'success' && (
                                  <span className="jobs-page__trend-count">
                                    {text(`${ecosystemTrendState.data.topics.length} 项匹配`, `${ecosystemTrendState.data.topics.length} matches`)}
                                  </span>
                                )}
                              </div>
                              {ecosystemTrendState.status === 'success' && (
                                <span>
                                  {formatTrendTime(ecosystemTrendState.data.finished_at, locale)}
                                  {ecosystemTrendState.data.status === 'partial' && text(' · 部分可用', ' · Partially available')}
                                </span>
                              )}
                            </div>
                          </div>
                          <button
                            type="button"
                            className="rw-icon-button jobs-page__trend-refresh"
                            aria-label={text('刷新技术热点', 'Refresh technology trends')}
                            title={text('刷新技术热点', 'Refresh technology trends')}
                            disabled={ecosystemTrendState.status === 'loading' || isOptimizing}
                            onClick={loadLatestEcosystemTrends}
                          >
                            <RefreshCw size={15} aria-hidden="true" />
                          </button>
                        </div>

                        {ecosystemTrendState.status === 'loading' && (
                          <p className="jobs-page__trend-note" role="status">{text('正在加载热榜……', 'Loading trends…')}</p>
                        )}

                        {(ecosystemTrendState.status === 'empty' || ecosystemTrendState.status === 'error') && (
                          <p className="jobs-page__trend-note">{ecosystemTrendState.message}</p>
                        )}

                        {ecosystemTrendState.status === 'success' && (
                          <>
                            {ecosystemTrendState.data.topic_modeling_error && (
                              <p className="jobs-page__trend-note" role="status">
                                {text('主题归纳暂不可用，未审核的新线索已经保留。', 'Topic summarization is unavailable; unreviewed new signals were retained.')}
                              </p>
                            )}
                            {(ecosystemTrendState.data.novel_evidence_count > 0 ||
                              ecosystemTrendState.data.ambiguous_evidence_count > 0 ||
                              ecosystemTrendState.data.discovered_topic_count > 0 ||
                              ecosystemTrendState.data.noise_evidence_count > 0) && (
                              <p className="jobs-page__trend-discovery" aria-label={text('开放世界发现概况', 'Open-world discovery summary')}>
                                {text('新线索', 'New signals')} {ecosystemTrendState.data.novel_evidence_count}
                                {' · '}{text('待归类', 'Unclassified')} {ecosystemTrendState.data.ambiguous_evidence_count}
                                {' · '}{text('新主题', 'New topics')} {ecosystemTrendState.data.discovered_topic_count}
                                {ecosystemTrendState.data.noise_evidence_count > 0 && (
                                  <> · {text('噪声', 'Noise')} {ecosystemTrendState.data.noise_evidence_count}</>
                                )}
                              </p>
                            )}
                            {ecosystemTrendState.data.topics.length > 0 ? (
                              <>
                                <div className="jobs-page__trend-topics" role="list" aria-label={text('技术热点', 'Technology trends')}>
                                  {[...ecosystemTrendState.data.topics]
                                    .sort((left, right) => (
                                      (right.job_relevance?.relevance_score ?? right.weekly_score) -
                                      (left.job_relevance?.relevance_score ?? left.weekly_score)
                                    ))
                                    .map((topic) => {
                                      const capabilityName = formatEcosystemCapability(topic, english)
                                      const relation = topic.job_relevance?.role_relation
                                      const firstEvidenceId = topic.evidence_ids[0]
                                      const body = (
                                        <>
                                          <span className="jobs-page__trend-topic-indicator" aria-hidden="true" />
                                          <span className="jobs-page__trend-topic-name">{capabilityName}</span>
                                          <span className="jobs-page__trend-topic-state">
                                            {english ? topic.lifecycle_state.charAt(0).toUpperCase() + topic.lifecycle_state.slice(1) : ecosystemLifecycleLabels[topic.lifecycle_state]}
                                          </span>
                                          {relation && (
                                            <span className="jobs-page__trend-topic-relation">
                                              {english ? relation.toLowerCase().replaceAll('_', ' ') : ecosystemRelationLabels[relation]}
                                            </span>
                                          )}
                                        </>
                                      )
                                      const className = `jobs-page__trend-topic${relation === 'DIRECT' ? ' is-direct' : ''}`
                                      const details = formatEcosystemTrendDetails(topic, ecosystemTrendState.data.topics, english)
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
                                          title={`${details}\n${text('点击查看证据原文', 'Open source evidence')}`}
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
                                  <span className="jobs-page__trend-source-label">{text('来源', 'Sources')}</span>
                                  <div className="jobs-page__trend-sources" role="group" aria-label={text('热榜来源', 'Trend sources')}>
                                    {ecosystemTrendState.data.requested_sources.map((source) => (
                                      <span key={source}>{english ? source : ecosystemSourceLabels[source] ?? '技术社区'}</span>
                                    ))}
                                  </div>
                                </div>
                              </>
                            ) : (
                              <p className="jobs-page__trend-note">
                                {formatEmptyJobTrendMessage(ecosystemTrendState.data, english)}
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
                            title={text('岗位能力更新没有完成', 'Job capability update did not complete')}
                            action={optimizationConflict ? (
                              <button className="rw-button" type="button" onClick={refreshAfterJobConflict}>
                                {text('刷新岗位', 'Refresh job')}
                              </button>
                            ) : undefined}
                          >
                            {optimizationError}
                          </ResourceFeedback>
                        )}

                        {isOptimizing && (
                          <p className="jobs-page__optimization-pending" role="status">
                            {text('正在更新岗位能力……', 'Updating job capabilities…')}
                          </p>
                        )}

                        <footer>
                          <button
                            className="rw-button"
                            type="button"
                            disabled={isOptimizing}
                            onClick={() => setIsOptimizationOpen(false)}
                          >
                            {text('取消', 'Cancel')}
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
                                ? formatEmptyJobTrendMessage(ecosystemTrendState.data, english)
                                : undefined
                            }
                          >
                            {isOptimizing
                              ? text('更新中……', 'Updating…')
                              : ecosystemTrendState.status === 'success'
                                ? formatJobTrendSubmitLabel(ecosystemTrendState.data, english)
                                : text('确认更新', 'Confirm update')}
                          </button>
                        </footer>
                      </form>
                    </section>
                  )}

                  {optimizationResult?.job_id === displayedDetailState.data.job_id && (
                    <JobOptimizationResultPanel
                      result={optimizationResult}
                      onOpenEvidence={(evidenceId, topicName) => setTrendEvidence({ evidenceId, topicName })}
                    />
                  )}

                  {generationResult?.job_id === displayedDetailState.data.job_id && (
                    <JobGenerationEvidencePanel
                      result={generationResult}
                      resolveFieldName={(fieldCode) => resolveFieldName(fieldCode)}
                    />
                  )}

                  <dl>
                    <div><dt>{text('数据源', 'Data sources')}</dt><dd>{formatJobSources(displayedDetailState.data.sources, english)}</dd></div>
                    <div><dt>{text('岗位版本', 'Job version')}</dt><dd>v{displayedDetailState.data.version}</dd></div>
                    <div><dt>{text('领域', 'Field')}</dt><dd>{resolveFieldName(displayedDetailState.data.field, displayedDetailState.data.field_name)}</dd></div>
                    <div><dt>{text('层级', 'Level')}</dt><dd>{visibleLevelLabels[displayedDetailState.data.level]}</dd></div>
                    <div><dt>{text('状态', 'Status')}</dt><dd>{visibleStatusLabels[displayedDetailState.data.status]}</dd></div>
                    <div><dt>{text('发布时间', 'Published')}</dt><dd>{formatDateTime(displayedDetailState.data.published_at, locale)}</dd></div>
                    <div><dt>{text('更新时间', 'Updated')}</dt><dd>{formatDateTime(displayedDetailState.data.updated_at, locale)}</dd></div>
                    <div><dt>{text('备注', 'Note')}</dt><dd>{displayedDetailState.data.note ?? '—'}</dd></div>
                  </dl>
                  <JobQualityScorePanel scores={displayedDetailState.data.quality_scores} />
                  <section><h4>{text('岗位定义', 'Job definition')}</h4><p>{displayedDetailState.data.definition}</p></section>
                  <section><h4>{text('核心职责', 'Core responsibilities')}</h4>{displayedDetailState.data.core_responsibilities.length ? <ul>{displayedDetailState.data.core_responsibilities.map((item) => <li key={item}>{item}</li>)}</ul> : <p>{text('暂无', 'None')}</p>}</section>
                  <section><h4>{text('应用场景', 'Application scenarios')}</h4>{displayedDetailState.data.application_scenarios.length ? <ul>{displayedDetailState.data.application_scenarios.map((item) => <li key={item}>{item}</li>)}</ul> : <p>{text('暂无', 'None')}</p>}</section>
                  <JobSkillGroup
                    title={text('必备技能', 'Required skills')}
                    hint={text('岗位要求必须具备的能力。', 'Capabilities required for this job.')}
                    skills={displayedDetailState.data.required_skills}
                    onOpenEvidence={(evidenceId, skillName) => setTrendEvidence({ evidenceId, topicName: skillName })}
                  />
                  <JobSkillGroup
                    title={text('加分技能', 'Preferred skills')}
                    hint={text('具备后更有竞争力，但不是硬性要求。', 'Helpful for competitiveness but not mandatory.')}
                    skills={displayedDetailState.data.preferred_skills}
                    onOpenEvidence={(evidenceId, skillName) => setTrendEvidence({ evidenceId, topicName: skillName })}
                  />
                  {!displayedDetailState.data.generated_quality && (
                    <small className="jobs-page__evidence-note">{text('暂无可用技能证据。', 'No skill evidence is available.')}</small>
                  )}
                  {!canEdit && <p className="jobs-page__contract-note">{text('当前角色为只读，仅数据管理员及以上可以编辑岗位信息或归档岗位。', 'Your current role is read-only. Data managers and above can edit or archive jobs.')}</p>}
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
              <small>{text('确认岗位操作', 'Confirm job action')}</small>
              <h3 id="job-archive-heading">{archiveTarget.action === 'archive' ? text('归档岗位', 'Archive job') : text('取消归档岗位', 'Unarchive job')}</h3>
            </div>
            <button type="button" aria-label={text('关闭', 'Close')} disabled={isArchiving} onClick={() => { if (!isArchiving) setArchiveTarget(null) }}>×</button>
          </header>
          <div className="jobs-page__archive-confirm">
            <p><strong>{archiveTarget.jobName}</strong></p>
            <p>{archiveTarget.action === 'archive' ? text('归档后岗位不再作为当前可用资源，但历史引用会保留。', 'The job will no longer be a current resource, but historical references remain.') : text('取消归档会将岗位恢复为已发布状态。', 'Unarchiving restores the job to published status.')}</p>
            {archiveError && <ResourceFeedback tone="error" title={text('操作失败', 'Action failed')}>{archiveError}</ResourceFeedback>}
            <footer><button className="rw-button" type="button" disabled={isArchiving} onClick={() => setArchiveTarget(null)}>{text('取消', 'Cancel')}</button><button className="rw-button rw-button--primary" type="button" disabled={isArchiving} onClick={() => { void confirmArchive() }}>{isArchiving ? text('处理中……', 'Processing…') : archiveTarget.action === 'archive' ? text('确认归档', 'Archive') : text('确认取消归档', 'Unarchive')}</button></footer>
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
