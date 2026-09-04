import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiRequestError } from '../../api/client'
import { getOccupationFields } from '../fields/api'
import { getSkills } from '../skills/api'
import {
  archiveJob,
  createJob,
  generateEmergingJob,
  getEcosystemTrendEvidence,
  getJob,
  getJobs,
  getLatestEcosystemTrends,
  getLatestGenerationTrends,
  optimizeJob,
  updateJob,
} from './api'
import type {
  EcosystemTrendSnapshot,
  GeneratedJobResult,
  JobDetail,
  JobOptimizationResult,
} from './api'
import {
  getCurrentExtraction,
  getCurrentExtractionEvidence,
  updateCurrentExtraction,
} from './extractionApi'
import type { ExtractionRevisionData } from './extractionApi'
import { JobsPage } from './JobsPage'

vi.mock('../fields/api', async (importOriginal) => {
  const original = await importOriginal<typeof import('../fields/api')>()
  return {
    ...original,
    getOccupationFields: vi.fn(),
  }
})

vi.mock('./api', async (importOriginal) => {
  const original = await importOriginal<typeof import('./api')>()
  return {
    ...original,
    archiveJob: vi.fn(),
    createJob: vi.fn(),
    generateEmergingJob: vi.fn(),
    getEcosystemTrendEvidence: vi.fn(),
    getJob: vi.fn(),
    getJobs: vi.fn(),
    getLatestEcosystemTrends: vi.fn(),
    getLatestGenerationTrends: vi.fn(),
    optimizeJob: vi.fn(),
    updateJob: vi.fn(),
  }
})

vi.mock('../skills/api', async (importOriginal) => {
  const original = await importOriginal<typeof import('../skills/api')>()
  return {
    ...original,
    getSkills: vi.fn(),
  }
})

vi.mock('./extractionApi', async (importOriginal) => {
  const original = await importOriginal<typeof import('./extractionApi')>()
  return {
    ...original,
    getCurrentExtraction: vi.fn(),
    getCurrentExtractionEvidence: vi.fn(),
    updateCurrentExtraction: vi.fn(),
  }
})

const jobDetail: JobDetail = {
  job_id: 'job_ai_application_engineer',
  job_number: 'JOB-20260709-0003',
  note: '保留真实证据链。',
  job_version_id: 'job_version_03',
  job_name: 'AI 应用工程师',
  normalized_name: 'ai_application_engineer',
  version: 3,
  field: 'artificial_intelligence',
  field_name: '人工智能',
  level: 'junior',
  status: 'published',
  review_status: 'published',
  confidence: 0.88,
  definition: '面向业务场景设计、开发和集成大模型应用的工程岗位。',
  change_reason: '补充证据质量入口',
  core_responsibilities: ['构建 RAG 应用'],
  application_scenarios: ['企业知识库'],
  sources: [{
    source_id: 'source_example_jobs',
    source_name: '示例招聘平台',
    source_type: 'job_board',
  }],
  required_skills: [{
    skill_id: 'skill_python',
    skill_name: 'Python',
    category: 'software_development',
    category_name: '软件研发',
    weight: 0.8,
    confidence: 0.9,
    evidence_ids: ['ev_001'],
  }],
  preferred_skills: [],
  quality_scores: {
    snapshot_evaluation_id: 'jdeval_job_001',
    rubric_version: 'jd_comprehensive_rubric_v3.0',
    schema_version: '2.0.0',
    score_scope: 'as_of_comprehensive',
    score_status: 'scored',
    data_record_score: 83,
    content_quality_score: 88.5,
    extraction_evidence_score: 94,
    temporal_score: 93.5,
    content_independence_score: 100,
    jd_snapshot_quality_score: 88.2,
    jd_overall_score: 91,
    score_as_of: '2026-07-09T02:00:00Z',
    valid_until: '2026-07-10T02:00:00Z',
    status_observation_id: 'jobobs_job_001',
    observed_status: 'active',
    status_observed_at: '2026-07-09T00:00:00Z',
    status_confidence: 0.96,
    market_freshness_score: 99.2,
    temporal_basis: 'observed_status',
    current_active_count_eligible: true,
    missing_dimensions: [],
    corpus_scope: 'workspace',
    corpus_snapshot_id: 'jdcorpus_001',
    corpus_record_count: 2,
    candidate_recall_mode: 'lexical_and_embedding',
    embedding_model: 'Qwen/Qwen3-Embedding-0.6B',
    embedding_dimension: 1024,
    score_policy_version: 'jd-overall-policy-v1',
    temporal_policy_version: 'temporal-policy-v1',
    provenance_detector_version: 'jd-provenance-detector-v1',
    projection_version: 'jd-content-projection-v1',
    embedding_model_version: 'Qwen/Qwen3-Embedding-0.6B',
  },
  generated_quality: null,
  created_at: '2026-07-09T02:30:00Z',
  published_at: '2026-07-09T02:00:00Z',
  updated_at: '2026-07-09T02:30:00Z',
}

const ecosystemSnapshot: EcosystemTrendSnapshot = {
  scan_run_id: 'ecosystem_scan_01',
  status: 'succeeded',
  previous_scan_run_id: null,
  taxonomy_version: 'ecosystem-topics/open-world-2.0',
  source_policy_version: 'ecosystem-source-policy/1.0',
  requested_sources: ['juejin', 'csdn', 'cnblogs', 'v2ex', 'homebrew'],
  source_results: [],
  evidence_count: 32,
  matched_evidence_count: 18,
  novel_evidence_count: 0,
  ambiguous_evidence_count: 0,
  noise_evidence_count: 0,
  discovered_topic_count: 0,
  topic_count: 1,
  fetch_request_count: 9,
  web_request_count: 9,
  cache_hit_count: 2,
  llm_request_count: 1,
  llm_tokens: 320,
  topic_modeling_error: null,
  duration_ms: 5120,
  stage_timings_ms: { fetch: 4300, review: 820 },
  started_at: '2026-08-25T07:59:00Z',
  finished_at: '2026-08-25T08:00:00Z',
  topics: [{
    topic_id: 'topic_langgraph',
    topic_name: 'LangGraph Agent 编排',
    capability_id: 'agent_orchestration',
    capability_name: '智能体工作流编排',
    lifecycle_state: 'rising',
    weekly_score: 0.91,
    monthly_score: 0.78,
    quarterly_score: 0.64,
    momentum: 0.23,
    confidence: 0.93,
    independent_event_count: 12,
    source_count: 5,
    source_role_count: 3,
    practice_source_count: 2,
    entity_count: 4,
    evidence_ids: ['trend_evidence_01'],
    event_ids: ['trend_event_01'],
    source_types: ['juejin', 'csdn', 'cnblogs', 'v2ex', 'homebrew'],
    source_roles: ['community', 'practice'],
    entities: ['LangGraph'],
    first_seen_at: '2026-08-12T08:00:00Z',
    last_seen_at: '2026-08-25T08:00:00Z',
    reason_codes: ['weekly_growth'],
    robust_cross_source: true,
    canonical_name: '智能体工作流编排',
    description: '面向真实业务的智能体工作流编排。',
    topic_type: 'technology',
    parent_topic_id: null,
    aliases: ['LangGraph'],
    ecosystems: ['Python'],
    categories: ['agent_orchestration'],
    concepts: ['工作流编排'],
    use_cases: ['企业知识库'],
    discovery_method: 'seed',
    created_by: 'seed',
    score_breakdown: {
      volume_score: 0.81,
      velocity_score: 0.77,
      acceleration_score: 0.63,
      source_diversity_score: 0.86,
      engagement_score: 0.72,
      novelty_score: 0.41,
      persistence_score: 0.68,
      source_quality_score: 0.91,
      total_score: 0.79,
    },
  }],
}

const optimizationResult: JobOptimizationResult = {
  job_id: jobDetail.job_id,
  job_name: jobDetail.job_name,
  changed: true,
  status: 'published',
  previous_job_version_id: jobDetail.job_version_id,
  previous_version: jobDetail.version,
  job_version_id: 'job_version_04',
  version: 4,
  extraction_revision_id: 'revision_04',
  extraction_revision_no: 4,
  direction: '强化智能体工作流编排',
  definition: '面向企业业务设计、构建和治理可靠的多智能体应用。',
  responsibilities: ['设计智能体工作流', '审核工具调用与模型安全'],
  application_scenarios: ['企业知识库智能体', '自动化业务审批'],
  skills: [{
    skill_id: 'skill_python',
    name: 'Python',
    category: 'software_development',
    requirement_type: 'required',
    weight: 0.8,
    confidence: 0.9,
    action: 'retain',
    reason: '保留核心服务开发能力。',
  }, {
    skill_id: 'skill_langgraph',
    name: 'LangGraph',
    category: 'data_ai',
    requirement_type: 'required',
    weight: 0.87,
    confidence: 0.94,
    action: 'add',
    reason: '补充可审计的智能体流程编排能力。',
    ecosystem_evidence_ids: ['ev_juejin_agent_01', 'ev_cnblogs_agent_02'],
    ecosystem_skill_candidate_ids: ['cand_agent_orchestration'],
  }],
  removed_skills: [{
    skill_id: 'skill_legacy_script',
    name: '旧版脚本工具',
    reason: '岗位更新方向不再依赖旧式单机脚本。',
  }],
  change_summary: '新增 LangGraph 编排能力并更新企业业务场景。',
  model_name: 'qwen3.8-27b',
  prompt_version: 'job-optimization/1.1.0',
  llm_requests: 1,
  input_tokens: 3420,
  output_tokens: 3007,
  latency_ms: 44932,
  human_review_required: false,
}

const generationResult: GeneratedJobResult = {
  job_id: 'job_generated_knowledge_agent',
  job_number: 'JOB-20260826-0001',
  job_name: '企业知识智能体工程师',
  field: 'artificial_intelligence',
  level: 'senior',
  status: 'published',
  source_id: 'src_ai_job_discovery_test',
  source_name: 'AI 新岗位发现',
  job_version_id: 'job_version_generated',
  version: 1,
  extraction_revision_id: 'revision_generated',
  extraction_revision_no: 1,
  definition: '构建有权限边界的企业知识智能体。',
  responsibilities: ['设计知识检索和智能体流程。'],
  application_scenarios: ['企业知识库问答。'],
  skills: [{
    skill_id: 'skill_python',
    name: 'Python',
    category: 'software_development',
    requirement_type: 'required',
    weight: 0.9,
    confidence: 0.95,
    evidence_ids: ['ev_001'],
    source_job_version_ids: ['job_version_03'],
    source_topic_ids: [],
    reason: '真实参考岗位要求。',
  }],
  direction: '生成企业知识库检索与智能体编排岗位',
  generation_summary: '复用真实岗位、技能和热点生成。',
  generated_quality: {
    evaluation_id: 'gjqe_generated',
    rubric_version: 'generated_role_quality_v1.0',
    schema_version: '1.0.0',
    evaluator_version: 'generated-role-quality/1.0.0',
    score_scope: 'generated_role',
    score_status: 'scored',
    overall_score: 91.4,
    content_detail_score: 92,
    skill_profile_score: 90,
    direction_alignment_score: 92,
    scored_at: '2026-08-26T08:00:00Z',
    excluded_dimensions: ['temporal', 'extraction_evidence'],
    weights: {
      content_detail: 0.45,
      skill_profile: 0.35,
      direction_alignment: 0.2,
    },
    metrics: {
      definition_char_count: 240,
      responsibility_count: 5,
      responsibility_average_char_count: 48,
      scenario_count: 3,
      scenario_average_char_count: 42,
      skill_count: 10,
      required_skill_count: 6,
      preferred_skill_count: 4,
      skill_category_count: 3,
      direction_term_count: 12,
      covered_direction_term_count: 9,
      direction_term_coverage: 0.75,
      title_direction_aligned: true,
      direction_aligned_skill_ratio: 0.4,
    },
    findings: [],
    limitations: [
      '招聘时效不适用且不参与评分。',
      '抽取证据分不适用且不参与评分。',
    ],
  },
  reference_jobs: [{
    job_id: jobDetail.job_id,
    job_version_id: jobDetail.job_version_id,
    name: jobDetail.job_name,
    field: jobDetail.field,
  }],
  matched_topics: [{
    topic_id: 'topic_langgraph',
    topic_name: 'LangGraph Agent 编排',
    capability_name: '智能体工作流编排',
    robust_cross_source: true,
    evidence_count: 2,
  }],
  web_sources: [],
  discovery_candidate_count: 0,
  model_name: 'qwen3.8-27b',
  prompt_version: 'directed-job-generation/1.0.0',
  llm_requests: 1,
  input_tokens: 1200,
  output_tokens: 800,
  latency_ms: 950,
  estimated_cost_cny: 0.01,
  idempotent_replay: false,
}

const mockedGetOccupationFields = vi.mocked(getOccupationFields)
const mockedArchiveJob = vi.mocked(archiveJob)
const mockedCreateJob = vi.mocked(createJob)
const mockedGenerateEmergingJob = vi.mocked(generateEmergingJob)
const mockedGetJob = vi.mocked(getJob)
const mockedGetJobs = vi.mocked(getJobs)
const mockedGetLatestEcosystemTrends = vi.mocked(getLatestEcosystemTrends)
const mockedGetLatestGenerationTrends = vi.mocked(getLatestGenerationTrends)
const mockedOptimizeJob = vi.mocked(optimizeJob)
const mockedGetEcosystemTrendEvidence = vi.mocked(getEcosystemTrendEvidence)
const mockedGetSkills = vi.mocked(getSkills)
const mockedUpdateJob = vi.mocked(updateJob)
const mockedGetCurrentExtraction = vi.mocked(getCurrentExtraction)
const mockedGetCurrentExtractionEvidence = vi.mocked(getCurrentExtractionEvidence)
const mockedUpdateCurrentExtraction = vi.mocked(updateCurrentExtraction)

const currentExtraction: ExtractionRevisionData = {
  job_id: jobDetail.job_id,
  revision_id: 'revision_03',
  revision_no: 3,
  source: 'ai',
  parent_revision_id: null,
  restored_from_revision_id: null,
  run_id: null,
  created_by: null,
  created_at: jobDetail.updated_at,
  change_reason: null,
  payload: {
    title: jobDetail.job_name,
    field: jobDetail.field,
    level: jobDetail.level,
    definition: { text: jobDetail.definition, confidence: jobDetail.confidence, evidence_ids: [] },
    responsibilities: jobDetail.core_responsibilities.map((text) => ({ text, confidence: jobDetail.confidence, evidence_ids: [] })),
    application_scenarios: jobDetail.application_scenarios.map((text) => ({ text, confidence: jobDetail.confidence, evidence_ids: [] })),
    skills: [{
      skill_id: 'skill_python',
      name: 'Python',
      required: true,
      weight: 0.8,
      confidence: 0.9,
      evidence_ids: ['ev_001'],
      category: 'software_development',
    }],
    overall_confidence: jobDetail.confidence,
    warnings: [],
  },
  schema_version: '1.3.0',
  normalizer_version: 'extraction-normalizer/1.2',
  diff_version: 'extraction-diff/1.0',
  payload_digest: 'a'.repeat(64),
  source_revision_id: null,
  source_content_digest: null,
  diff_from_previous: null,
  diff_summary: 'current',
}

const showModalDescriptor = Object.getOwnPropertyDescriptor(
  HTMLDialogElement.prototype,
  'showModal',
)
const closeDescriptor = Object.getOwnPropertyDescriptor(
  HTMLDialogElement.prototype,
  'close',
)

beforeAll(() => {
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.setAttribute('open', '')
    },
  })
  Object.defineProperty(HTMLDialogElement.prototype, 'close', {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.removeAttribute('open')
    },
  })
})

afterAll(() => {
  if (showModalDescriptor) {
    Object.defineProperty(
      HTMLDialogElement.prototype,
      'showModal',
      showModalDescriptor,
    )
  } else {
    Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal')
  }
  if (closeDescriptor) {
    Object.defineProperty(
      HTMLDialogElement.prototype,
      'close',
      closeDescriptor,
    )
  } else {
    Reflect.deleteProperty(HTMLDialogElement.prototype, 'close')
  }
})

beforeEach(() => {
  vi.clearAllMocks()
  mockedGetOccupationFields.mockResolvedValue({
    items: [{
      code: 'artificial_intelligence',
      display_name: '人工智能',
      description: null,
      status: 'published',
    }],
    page: 1,
    page_size: 100,
    total: 0,
    has_next: false,
  })
  mockedGetJobs.mockResolvedValue({
    items: [],
    page: 1,
    page_size: 20,
    total: 0,
    has_next: false,
  })
  mockedGetJob.mockResolvedValue(jobDetail)
  mockedGetLatestEcosystemTrends.mockResolvedValue(ecosystemSnapshot)
  mockedGetLatestGenerationTrends.mockResolvedValue(ecosystemSnapshot)
  mockedGenerateEmergingJob.mockResolvedValue(generationResult)
  mockedOptimizeJob.mockResolvedValue(optimizationResult)
  mockedGetEcosystemTrendEvidence.mockResolvedValue({
    evidence_id: 'ev_cnblogs_agent_02',
    source_type: 'technical_community',
    source_role: 'trend',
    source_item_id: 'item_02',
    url: 'https://example.test/agent-orchestration',
    canonical_url: 'https://example.test/agent-orchestration',
    title: '智能体编排的工程实践',
    raw_text: '越来越多团队把工作流编排交给可审计的智能体框架。',
    published_at: '2026-08-20T10:00:00+08:00',
    collected_at: '2026-08-21T02:00:00+08:00',
    time_window: 'weekly',
    rank: 3,
    metrics: {},
    canonical_entity: null,
    entity_type: null,
    tags: [],
    language: 'zh',
    source_weight: 0.8,
    content_digest: 'digest_02',
  })
  mockedArchiveJob.mockResolvedValue({
    resource_type: 'job',
    resource_id: jobDetail.job_id,
    status: 'archived',
  })
  mockedCreateJob.mockResolvedValue({
    job_id: jobDetail.job_id,
    job_number: 'JOB-20260823-0001',
    status: 'published',
    version: 1,
    change_log_id: 'change_log_01',
    note: null,
  })
  mockedUpdateJob.mockResolvedValue({
    job_id: jobDetail.job_id,
    job_number: jobDetail.job_number,
    note: jobDetail.note,
  })
  mockedGetSkills.mockResolvedValue({
    items: [{
      skill_id: 'skill_python',
      skill_name: 'Python',
      normalized_name: 'python',
      category: 'software_development',
      description: null,
      aliases: [],
      status: 'published',
      merged_into_skill_id: null,
    }],
    page: 1,
    page_size: 100,
    total: 1,
    has_next: false,
  })
  mockedGetCurrentExtraction.mockResolvedValue(currentExtraction)
  mockedGetCurrentExtractionEvidence.mockResolvedValue({
    claims: [{
      claim_type: 'skill',
      text: 'Python',
      requirement_type: 'required',
      evidence: [{
        evidence_id: 'ev_001',
        segment_id: 'segment_python',
        text_span: 'Python',
        source_text: '熟悉 Python 后端开发。',
      }],
    }],
  })
  mockedUpdateCurrentExtraction.mockResolvedValue({
    changed: true,
    current: currentExtraction,
    revision: null,
  })
})

describe('JobsPage detail actions', () => {
  it('generates and directly publishes a natural-language role using cached global hotspots', async () => {
    const user = userEvent.setup()
    const onJobSelected = vi.fn()
    render(<JobsPage onJobSelected={onJobSelected} onJobClosed={vi.fn()} />)

    const generationButton = await screen.findByRole('button', { name: 'AI 生成岗位' })
    const headerActions = generationButton.parentElement
    expect(headerActions).not.toBeNull()
    const createButton = within(headerActions as HTMLElement).getByRole(
      'button',
      { name: '新建岗位' },
    )
    expect(
      generationButton.compareDocumentPosition(createButton)
      & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy()
    await user.click(generationButton)
    const dialog = await screen.findByRole('dialog', { name: '生成并发布新岗位' })
    expect(await within(dialog).findByText('智能体工作流编排')).toBeVisible()
    expect(mockedGetLatestGenerationTrends).toHaveBeenCalledWith(expect.any(AbortSignal))
    expect(mockedGetLatestEcosystemTrends).not.toHaveBeenCalled()

    await user.type(
      within(dialog).getByRole('textbox', { name: '岗位方向' }),
      '生成企业知识库检索与智能体编排岗位',
    )
    await user.click(within(dialog).getByRole('combobox', { name: '所属领域' }))
    await user.click(screen.getByRole('option', { name: '人工智能' }))
    await user.click(within(dialog).getByRole('combobox', { name: '岗位层级' }))
    await user.click(screen.getByRole('option', { name: '高级' }))
    await user.click(within(dialog).getByRole('button', { name: '生成并直接发布' }))

    await waitFor(() => expect(mockedGenerateEmergingJob).toHaveBeenCalledTimes(1))
    expect(mockedGenerateEmergingJob).toHaveBeenCalledWith({
      direction: '生成企业知识库检索与智能体编排岗位',
      field: 'artificial_intelligence',
      level: 'senior',
      allow_web_search: true,
    }, {
      idempotencyKey: expect.any(String),
      signal: expect.any(AbortSignal),
    })
    expect(onJobSelected).toHaveBeenCalledWith(generationResult.job_id)
    expect(await screen.findByText(/企业知识智能体工程师.*已生成并发布/)).toBeVisible()
    expect(screen.getByText(/数据源：AI 新岗位发现/)).toBeVisible()
    expect(screen.getByText(/生成质量 91\.4 分/)).toBeVisible()
    expect(screen.queryByRole('dialog', { name: '生成并发布新岗位' })).toBeNull()
  })

  // 生成响应里的参考岗位、匹配热点、公开摘要此前一条都不渲染，「凭什么这么定义」
  // 因此没有出口。这里钉住它们连同多源互证标记一起出现在生成出来的岗位详情里。
  it('shows the generation evidence and data sources on the generated job', async () => {
    const user = userEvent.setup()
    mockedGenerateEmergingJob.mockResolvedValue({
      ...generationResult,
      web_sources: [{
        title: '企业智能体编排实践',
        url: 'https://example.com/agent-orchestration',
        snippet: '企业知识库检索与智能体编排的工程实践。',
        source: 'example.com',
      }],
      discovery_candidate_count: 2,
    })
    mockedGetJob.mockResolvedValue({
      ...jobDetail,
      job_id: generationResult.job_id,
      job_name: generationResult.job_name,
    })
    render(<JobsPage />)

    await user.click(await screen.findByRole('button', { name: 'AI 生成岗位' }))
    const dialog = await screen.findByRole('dialog', { name: '生成并发布新岗位' })
    await user.type(
      within(dialog).getByRole('textbox', { name: '岗位方向' }),
      '生成企业知识库检索与智能体编排岗位',
    )
    await user.click(within(dialog).getByRole('button', { name: '生成并直接发布' }))

    const detailDialog = await screen.findByRole('dialog', { name: generationResult.job_name })
    const evidencePanel = (await within(detailDialog).findByRole('heading', {
      name: '生成证据与数据源',
    })).closest('section') as HTMLElement

    expect(within(evidencePanel).getByText('复用真实岗位、技能和热点生成。')).toBeVisible()
    expect(within(evidencePanel).getByText('生成企业知识库检索与智能体编排岗位')).toBeVisible()
    expect(within(evidencePanel).getByText('1 / 1 个')).toBeVisible()
    expect(within(evidencePanel).getByText('2 个')).toBeVisible()

    expect(within(evidencePanel).getByText('参考岗位（1）')).toBeVisible()
    expect(within(evidencePanel).getByText('AI 应用工程师')).toBeVisible()
    expect(within(evidencePanel).getByText('匹配的技术热点（1）')).toBeVisible()
    expect(within(evidencePanel).getByText('智能体工作流编排')).toBeVisible()
    expect(within(evidencePanel).getByText('多源互证')).toBeVisible()
    expect(within(evidencePanel).getByText('证据 2 条')).toBeVisible()

    expect(within(evidencePanel).getByText('未验证的公开网页摘要（1）')).toBeVisible()
    expect(within(evidencePanel).getByRole('link', { name: '企业智能体编排实践' }))
      .toHaveAttribute('href', 'https://example.com/agent-orchestration')
  })

  // 每项技能的数据源：生态证据能点回原文，岗位抽取证据只报条数（抽屉不外露内部编号）。
  it('shows the data source of each job skill without leaking internal identifiers', async () => {
    const user = userEvent.setup()
    mockedGetJob.mockResolvedValue({
      ...jobDetail,
      required_skills: [
        { ...jobDetail.required_skills[0]!, evidence_ids: ['ev_001', 'ev_002'] },
        {
          skill_id: 'skill_langgraph',
          skill_name: 'LangGraph',
          category: 'data_ai',
          category_name: '数据与人工智能',
          weight: 0.86,
          confidence: 0.92,
          evidence_ids: [],
          ecosystem_evidence_ids: ['ev_juejin_agent_01'],
        },
      ],
      preferred_skills: [{
        ...jobDetail.required_skills[0]!,
        skill_id: 'skill_docker',
        skill_name: 'Docker',
        evidence_ids: [],
      }],
    })
    render(
      <JobsPage
        initialJobId={jobDetail.job_id}
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
      />,
    )

    const detailDialog = await screen.findByRole('dialog', { name: jobDetail.job_name })
    expect(await within(detailDialog).findByText('岗位证据 2 条')).toBeVisible()
    expect(within(detailDialog).queryByText('ev_001')).toBeNull()
    expect(within(detailDialog).getByText('该技能暂无可核验的数据源。')).toBeVisible()

    await user.click(within(detailDialog).getByRole('button', { name: 'ev_juejin_agent_01' }))

    await waitFor(() => expect(mockedGetEcosystemTrendEvidence).toHaveBeenCalledWith(
      'ev_juejin_agent_01',
      expect.any(AbortSignal),
    ))
  })

  it('keeps the generation dialog open and preserves idempotency when the model is unavailable', async () => {
    const user = userEvent.setup()
    mockedGenerateEmergingJob.mockRejectedValue(new ApiRequestError(
      503,
      'JOB_GENERATION_LLM_UNAVAILABLE',
      '真实 LLM 暂时不可用；未创建岗位',
    ))
    render(<JobsPage />)

    await user.click(await screen.findByRole('button', { name: 'AI 生成岗位' }))
    const dialog = await screen.findByRole('dialog', { name: '生成并发布新岗位' })
    await user.type(
      within(dialog).getByRole('textbox', { name: '岗位方向' }),
      '生成企业知识库检索与智能体编排岗位',
    )
    await user.click(within(dialog).getByRole('button', { name: '生成并直接发布' }))

    expect(await within(dialog).findByText(/真实 LLM 暂时不可用/)).toBeVisible()
    await user.click(within(dialog).getByRole('button', { name: '生成并直接发布' }))
    await waitFor(() => expect(mockedGenerateEmergingJob).toHaveBeenCalledTimes(2))
    expect(mockedGenerateEmergingJob.mock.calls[1]?.[1].idempotencyKey).toBe(
      mockedGenerateEmergingJob.mock.calls[0]?.[1].idempotencyKey,
    )
    expect(dialog).toBeVisible()
  })

  it('does not expose directed generation to read-only catalog users', async () => {
    render(<JobsPage canEdit={false} />)

    await screen.findByRole('heading', { name: '岗位库' })
    expect(screen.queryByRole('button', { name: 'AI 生成岗位' })).toBeNull()
    expect(mockedGetLatestGenerationTrends).not.toHaveBeenCalled()
  })

  it('defaults to published and limits the status filter to all, published, and archived', async () => {
    const user = userEvent.setup()
    render(<JobsPage onJobSelected={vi.fn()} onJobClosed={vi.fn()} />)

    const statusFilter = await screen.findByRole('combobox', { name: '状态' })
    expect(statusFilter).toHaveAttribute('data-value', 'published')
    await waitFor(() => expect(mockedGetJobs).toHaveBeenCalledWith(
      expect.objectContaining({ page: 1, status: 'published' }),
    ))
    await user.click(statusFilter)
    expect(screen.getAllByRole('option').map((option) => option.textContent)).toEqual([
      '全部状态',
      '已发布',
      '已归档',
    ])
  })

  it('does not load the full skill catalog until a job form is opened', async () => {
    const user = userEvent.setup()
    render(<JobsPage onJobSelected={vi.fn()} onJobClosed={vi.fn()} />)

    await screen.findByRole('heading', { name: '岗位库' })
    expect(mockedGetSkills).not.toHaveBeenCalled()

    await user.click((await screen.findAllByRole('button', { name: '新建岗位' }))[0])
    await screen.findByRole('dialog', { name: '新建岗位' })
    await waitFor(() => expect(mockedGetSkills).toHaveBeenCalledTimes(1))
  })

  it('opens the JD score page for an AI-generated job without internal scoring copy', async () => {
    const user = userEvent.setup()
    const onOpenEvidenceQuality = vi.fn()
    mockedGetJob.mockResolvedValue({
      ...jobDetail,
      generated_quality: generationResult.generated_quality,
    })

    render(
      <JobsPage
        initialJobId={jobDetail.job_id}
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
        onOpenEvidenceQuality={onOpenEvidenceQuality}
      />,
    )

    const detailDialog = await screen.findByRole('dialog', { name: jobDetail.job_name })
    expect(within(detailDialog).queryByText(/招聘时效/)).toBeNull()
    await user.click(within(detailDialog).getByRole('button', { name: '查看 JD 评分' }))
    expect(onOpenEvidenceQuality).toHaveBeenCalledWith(jobDetail.job_id)
  })

  it('automatically uses job-relevant cached hotspots to publish a complete LLM-reviewed version', async () => {
    const user = userEvent.setup()
    const updatedJobDetail: JobDetail = {
      ...jobDetail,
      job_version_id: optimizationResult.job_version_id,
      version: optimizationResult.version,
      definition: optimizationResult.definition,
      core_responsibilities: optimizationResult.responsibilities,
      application_scenarios: optimizationResult.application_scenarios,
      required_skills: [...jobDetail.required_skills, {
        skill_id: 'skill_langgraph',
        skill_name: 'LangGraph',
        category: 'data_ai',
        category_name: '数据与人工智能',
        weight: 0.87,
        confidence: 0.94,
        evidence_ids: [],
      }],
    }
    mockedGetJob.mockResolvedValueOnce(jobDetail).mockResolvedValue(updatedJobDetail)

    render(
      <JobsPage
        initialJobId={jobDetail.job_id}
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
      />,
    )

    const detailDialog = await screen.findByRole('dialog', { name: jobDetail.job_name })
    expect(mockedGetLatestEcosystemTrends).not.toHaveBeenCalled()
    await user.click(within(detailDialog).getByRole('button', { name: '更新岗位能力' }))

    expect(await within(detailDialog).findByRole('heading', { name: '能力更新' })).toBeVisible()
    const sourceGroup = await within(detailDialog).findByRole('group', { name: '热榜来源' })
    expect(sourceGroup).toHaveTextContent('掘金开发者社区博客园创意社区软件包社区')
    expect(within(detailDialog).queryByText(/不会触发重新扫描/)).toBeNull()
    expect(within(detailDialog).queryByText(/真实 LLM 将审核现有技能/)).toBeNull()
    expect(within(detailDialog).queryByText(/可选择上方热点/)).toBeNull()
    expect(within(detailDialog).queryByText(/审核通过后直接发布/)).toBeNull()
    expect(within(detailDialog).queryByText('LangGraph Agent 编排')).toBeNull()
    const topicList = within(detailDialog).getByRole('list', { name: '技术热点' })
    expect(within(topicList).getByRole('listitem')).toHaveTextContent('智能体工作流编排')
    expect(within(topicList).queryByRole('button')).toBeNull()
    expect(within(detailDialog).queryByRole('textbox', { name: '更新方向' })).toBeNull()
    expect(mockedGetLatestEcosystemTrends).toHaveBeenCalledWith(
      jobDetail.job_id,
      expect.any(AbortSignal),
    )
    await user.click(within(detailDialog).getByRole('button', { name: '确认更新' }))

    await waitFor(() => expect(mockedOptimizeJob).toHaveBeenCalledWith(
      jobDetail.job_id,
      expect.objectContaining({ idempotencyKey: expect.any(String), signal: expect.any(AbortSignal) }),
    ))
    await waitFor(() => expect(mockedGetJob).toHaveBeenCalledTimes(2))
    expect(mockedGetLatestEcosystemTrends).toHaveBeenCalledTimes(1)

    const resultPanel = (await within(detailDialog).findByRole('heading', {
      name: '能力更新结果',
    })).closest('section') as HTMLElement
    expect(within(resultPanel).getByText('v3 → v4')).toBeVisible()
    expect(within(resultPanel).getByText('qwen3.8-27b')).toBeVisible()
    expect(within(resultPanel).getByText('44.9 秒')).toBeVisible()
    expect(within(resultPanel).getByText('优化后技能列表（2）')).toBeVisible()
    expect(within(resultPanel).getByText('LangGraph')).toBeVisible()
    expect(within(resultPanel).getByText('旧版脚本工具')).toBeVisible()
    expect(within(resultPanel).getByText('设计智能体工作流')).toBeVisible()
    expect(within(resultPanel).getByText('自动化业务审批')).toBeVisible()
    expect(within(detailDialog).getAllByText('LangGraph')).toHaveLength(2)

    // 「更新说明及数据源」必须两边都兑现：说明之外还要能点回证据原文。
    expect(within(resultPanel).getByText('更新说明及数据源')).toBeVisible()
    expect(within(resultPanel).getByText('证据 2 条 · 生态技能候选 1 项')).toBeVisible()
    expect(within(resultPanel).getAllByRole('button', { name: 'ev_juejin_agent_01' })).toHaveLength(2)
    expect(within(resultPanel).getByText('cand_agent_orchestration')).toBeVisible()

    await user.click(within(resultPanel).getAllByRole('button', { name: 'ev_cnblogs_agent_02' })[0])

    await waitFor(() => expect(mockedGetEcosystemTrendEvidence).toHaveBeenCalledWith(
      'ev_cnblogs_agent_02',
      expect.any(AbortSignal),
    ))
  })

  it('says so plainly when a capability update cites no ecosystem evidence', async () => {
    const user = userEvent.setup()
    mockedGetLatestEcosystemTrends.mockResolvedValue(ecosystemSnapshot)
    mockedOptimizeJob.mockResolvedValue({
      ...optimizationResult,
      skills: optimizationResult.skills.map((skill) => ({
        ...skill,
        ecosystem_evidence_ids: [],
        ecosystem_skill_candidate_ids: [],
      })),
    })
    mockedGetJob.mockResolvedValue(jobDetail)

    render(
      <JobsPage
        initialJobId={jobDetail.job_id}
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
      />,
    )

    const detailDialog = await screen.findByRole('dialog', { name: jobDetail.job_name })
    await user.click(within(detailDialog).getByRole('button', { name: '更新岗位能力' }))
    expect(await within(detailDialog).findByRole('heading', { name: '能力更新' })).toBeVisible()
    await user.click(within(detailDialog).getByRole('button', { name: '确认更新' }))

    const resultPanel = (await within(detailDialog).findByRole('heading', {
      name: '能力更新结果',
    })).closest('section') as HTMLElement
    expect(within(resultPanel).getByText('证据 0 条 · 生态技能候选 0 项')).toBeVisible()
    expect(within(resultPanel).getByText('本次更新没有引用生态证据，技能变化仅来自模型审核。')).toBeVisible()
  })

  it('shows ecosystem hotspots and their sources as compact Chinese-only labels', async () => {
    const user = userEvent.setup()
    const topic = ecosystemSnapshot.topics[0]
    mockedGetLatestEcosystemTrends.mockResolvedValueOnce({
      ...ecosystemSnapshot,
      topic_count: 5,
      requested_sources: ['juejin', 'csdn', 'v2ex', 'homebrew', 'unknown_source'],
      topics: [{
        ...topic,
        topic_id: 'topic_ai_coding',
        topic_name: 'AI-Assisted Software Development',
        capability_id: 'cap_ai_assisted_development',
        capability_name: 'AI 辅助软件开发',
        weekly_score: 0.98,
      }, {
        ...topic,
        topic_id: 'topic_agent',
        topic_name: 'Agent Interoperability and Orchestration',
        capability_id: 'cap_agent_system_engineering',
        capability_name: 'Agent 系统工程',
        weekly_score: 0.93,
      }, {
        ...topic,
        topic_id: 'topic_llm',
        topic_name: 'LLM Inference Infrastructure',
        capability_id: 'cap_llm_inference_serving',
        capability_name: 'LLM 推理服务',
        weekly_score: 0.88,
      }, {
        ...topic,
        topic_id: 'topic_platform',
        topic_name: 'Platform Engineering and GitOps',
        capability_id: 'cap_platform_engineering',
        capability_name: '平台工程与 GitOps',
        weekly_score: 0.79,
      }, {
        ...topic,
        topic_id: 'topic_telemetry',
        topic_name: 'OpenTelemetry Signals',
        capability_id: 'cap_custom_telemetry',
        capability_name: 'OpenTelemetry 可观测平台',
        weekly_score: 0.75,
      }],
    })

    render(
      <JobsPage
        initialJobId={jobDetail.job_id}
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
      />,
    )

    const detailDialog = await screen.findByRole('dialog', { name: jobDetail.job_name })
    await user.click(within(detailDialog).getByRole('button', { name: '更新岗位能力' }))

    const topicList = await within(detailDialog).findByRole('list', { name: '技术热点' })
    expect(within(topicList).getAllByRole('listitem').map((topicItem) => topicItem.textContent)).toEqual([
      '智能辅助软件开发上升',
      '智能体系统工程上升',
      '大模型推理服务上升',
      '平台工程与自动化交付上升',
      '可观测平台上升',
    ])
    expect(topicList.textContent).not.toMatch(/[A-Za-z]/)
    expect(within(topicList).queryByRole('button')).toBeNull()

    const sourceGroup = within(detailDialog).getByRole('group', { name: '热榜来源' })
    expect(sourceGroup).toHaveTextContent('掘金开发者社区创意社区软件包社区技术社区')
    expect(sourceGroup.textContent).not.toMatch(/[A-Za-z]/)

    expect(within(detailDialog).queryByRole('textbox', { name: '更新方向' })).toBeNull()
  })

  it('renders role-specific capabilities and concise relationship labels without selection controls', async () => {
    const user = userEvent.setup()
    const topic = ecosystemSnapshot.topics[0]
    const relevance: NonNullable<typeof topic.job_relevance> = {
      role_family: 'backend',
      capability_id: 'cap_service_observability',
      capability_name: '服务可观测性',
      role_relation: 'DIRECT',
      usage_scenario: '在业务服务中建设追踪、日志和运行诊断。',
      responsibility: '维护与岗位职责直接相关的服务观测能力。',
      relevance_score: 0.91,
      matched_skills: ['服务可观测性'],
      matched_responsibilities: ['诊断业务服务故障'],
      matched_scenarios: [],
      matches_definition: true,
      evidence: [],
    }
    mockedGetLatestEcosystemTrends.mockResolvedValueOnce({
      ...ecosystemSnapshot,
      topic_count: 7,
      topics: [{
        ...topic,
        topic_id: 'modern_observability',
        topic_name: 'Modern Observability',
        capability_name: 'Modern Observability',
        job_relevance: relevance,
      }, {
        ...topic,
        topic_id: 'agent_interoperability',
        topic_name: 'Agent Interoperability',
        capability_name: 'Agent 系统工程',
        job_relevance: {
          ...relevance,
          capability_id: 'cap_agent_tool_integration',
          capability_name: 'Agent 工具与服务集成',
          role_relation: 'ADJACENT',
          relevance_score: 0.8,
        },
      }],
    })

    render(
      <JobsPage
        initialJobId={jobDetail.job_id}
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
      />,
    )

    const detailDialog = await screen.findByRole('dialog', { name: jobDetail.job_name })
    await user.click(within(detailDialog).getByRole('button', { name: '更新岗位能力' }))

    const topicList = await within(detailDialog).findByRole('list', { name: '技术热点' })
    expect(within(topicList).getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      '服务可观测性上升核心',
      '智能体工具与服务集成上升协同',
    ])
    expect(within(detailDialog).getByText('2 项匹配')).toBeVisible()
    expect(topicList.textContent).not.toMatch(/[A-Za-z]/)
    expect(within(topicList).queryByRole('button')).toBeNull()
    expect(within(detailDialog).queryByRole('textbox', { name: '更新方向' })).toBeNull()
  })

  it('exposes dynamic topic lineage, lifecycle, grounded concepts, and discovery counts', async () => {
    const user = userEvent.setup()
    const parent = {
      ...ecosystemSnapshot.topics[0],
      lifecycle_state: 'stable' as const,
    }
    mockedGetLatestEcosystemTrends.mockResolvedValueOnce({
      ...ecosystemSnapshot,
      novel_evidence_count: 7,
      ambiguous_evidence_count: 3,
      noise_evidence_count: 1,
      discovered_topic_count: 1,
      topic_count: 2,
      topics: [parent, {
        ...parent,
        topic_id: 'topic_foolm',
        topic_name: 'FooLM Model Serving',
        canonical_name: 'FooLM',
        capability_id: 'cap_llm_service_integration',
        capability_name: '大模型服务集成',
        lifecycle_state: 'discovered',
        parent_topic_id: parent.topic_id,
        concepts: ['模型推理', '服务集成'],
        use_cases: ['企业知识库'],
        discovery_method: 'strong_singleton',
        created_by: 'llm_topic_modeler',
      }],
    })

    render(
      <JobsPage
        initialJobId={jobDetail.job_id}
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
      />,
    )

    const detailDialog = await screen.findByRole('dialog', { name: jobDetail.job_name })
    await user.click(within(detailDialog).getByRole('button', { name: '更新岗位能力' }))

    const discoverySummary = await within(detailDialog).findByLabelText('开放世界发现概况')
    expect(discoverySummary).toHaveTextContent('新线索 7 · 待归类 3 · 新主题 1 · 噪声 1')
    expect(within(detailDialog).getByText('稳定')).toBeVisible()
    expect(within(detailDialog).getByText('已发现')).toBeVisible()

    const topicList = within(detailDialog).getByRole('list', { name: '技术热点' })
    const discoveredTopic = within(topicList).getByText('大模型服务集成').closest('[role="listitem"]')
    expect(discoveredTopic).toHaveAttribute('title', expect.stringContaining('上级：智能体工作流编排'))
    expect(discoveredTopic).toHaveAttribute('title', expect.stringContaining('关联概念：模型推理、服务集成'))
    expect(discoveredTopic).toHaveAttribute('title', expect.stringContaining('使用场景：企业知识库'))
    expect(discoveredTopic).toHaveAttribute('title', expect.stringContaining('趋势评分：79%'))
    expect(topicList.textContent).not.toMatch(/[A-Za-z]/)
  })

  it('shows model degradation without losing cached trend or pending-evidence context', async () => {
    const user = userEvent.setup()
    mockedGetLatestEcosystemTrends.mockResolvedValueOnce({
      ...ecosystemSnapshot,
      status: 'partial',
      novel_evidence_count: 12,
      topic_modeling_error: 'TimeoutError: provider timeout',
    })

    render(
      <JobsPage
        initialJobId={jobDetail.job_id}
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
      />,
    )

    const detailDialog = await screen.findByRole('dialog', { name: jobDetail.job_name })
    await user.click(within(detailDialog).getByRole('button', { name: '更新岗位能力' }))

    expect(await within(detailDialog).findByRole('status')).toHaveTextContent(
      '主题归纳暂不可用，未审核的新线索已经保留。',
    )
    expect(within(detailDialog).getByLabelText('开放世界发现概况')).toHaveTextContent('新线索 12')
    expect(within(detailDialog).getByRole('list', { name: '技术热点' })).toBeVisible()
  })

  it('preserves the current job when the real LLM is unavailable and never downgrades automatically', async () => {
    const user = userEvent.setup()
    mockedOptimizeJob.mockRejectedValueOnce(new ApiRequestError(
      503,
      'JOB_OPTIMIZATION_LLM_UNAVAILABLE',
      '审核模型连接失败',
    ))

    render(
      <JobsPage
        initialJobId={jobDetail.job_id}
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
      />,
    )

    const detailDialog = await screen.findByRole('dialog', { name: jobDetail.job_name })
    await user.click(within(detailDialog).getByRole('button', { name: '更新岗位能力' }))
    await within(detailDialog).findByRole('list', { name: '技术热点' })
    await user.click(within(detailDialog).getByRole('button', { name: '确认更新' }))

    expect(await within(detailDialog).findByText(
      '能力更新暂不可用，未发布新版本：审核模型连接失败',
    )).toBeVisible()
    expect(within(detailDialog).queryByRole('textbox', { name: '更新方向' })).toBeNull()
    expect(within(detailDialog).getByRole('button', { name: '确认更新' })).toBeEnabled()
    expect(within(detailDialog).queryByRole('heading', { name: '能力更新结果' })).toBeNull()
    expect(mockedOptimizeJob).toHaveBeenCalledTimes(1)
    expect(mockedGetJob).toHaveBeenCalledTimes(1)
    expect(within(detailDialog).getAllByText('v3').length).toBeGreaterThan(0)
  })

  it('reuses the idempotency key when the user explicitly retries the same job snapshot', async () => {
    const user = userEvent.setup()
    mockedOptimizeJob
      .mockRejectedValueOnce(new ApiRequestError(503, 'JOB_OPTIMIZATION_LLM_UNAVAILABLE', '模型暂时繁忙'))
      .mockRejectedValueOnce(new ApiRequestError(503, 'JOB_OPTIMIZATION_LLM_UNAVAILABLE', '模型暂时繁忙'))

    render(
      <JobsPage
        initialJobId={jobDetail.job_id}
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
      />,
    )

    const detailDialog = await screen.findByRole('dialog', { name: jobDetail.job_name })
    await user.click(within(detailDialog).getByRole('button', { name: '更新岗位能力' }))
    await within(detailDialog).findByRole('list', { name: '技术热点' })
    await user.click(within(detailDialog).getByRole('button', { name: '确认更新' }))
    expect(await within(detailDialog).findByText(/能力更新暂不可用/)).toBeVisible()
    expect(mockedOptimizeJob).toHaveBeenCalledTimes(1)

    await user.click(within(detailDialog).getByRole('button', { name: '确认更新' }))
    await waitFor(() => expect(mockedOptimizeJob).toHaveBeenCalledTimes(2))
    const firstRequestKey = mockedOptimizeJob.mock.calls[0]?.[1].idempotencyKey
    const secondRequestKey = mockedOptimizeJob.mock.calls[1]?.[1].idempotencyKey
    expect(firstRequestKey).toEqual(expect.any(String))
    expect(secondRequestKey).toBe(firstRequestKey)
    expect(mockedGetJob).toHaveBeenCalledTimes(1)
  })

  it('refreshes a conflicted job without exposing manual optimization inputs', async () => {
    const user = userEvent.setup()
    mockedOptimizeJob.mockRejectedValueOnce(new ApiRequestError(
      409,
      'JOB_OPTIMIZATION_CONFLICT',
      '岗位版本已经变化',
    ))

    render(
      <JobsPage
        initialJobId={jobDetail.job_id}
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
      />,
    )

    const detailDialog = await screen.findByRole('dialog', { name: jobDetail.job_name })
    await user.click(within(detailDialog).getByRole('button', { name: '更新岗位能力' }))
    await within(detailDialog).findByRole('list', { name: '技术热点' })
    await user.click(within(detailDialog).getByRole('button', { name: '确认更新' }))

    expect(await within(detailDialog).findByText(/岗位已更新/)).toBeVisible()
    await user.click(within(detailDialog).getByRole('button', { name: '刷新岗位' }))
    await waitFor(() => expect(mockedGetJob).toHaveBeenCalledTimes(2))
    expect(await within(detailDialog).findByRole('list', { name: '技术热点' })).toBeVisible()
    expect(within(detailDialog).queryByRole('textbox', { name: '更新方向' })).toBeNull()
    expect(mockedOptimizeJob).toHaveBeenCalledTimes(1)
  })

  it('does not publish or expose manual inputs when no cached hotspot snapshot exists', async () => {
    const user = userEvent.setup()
    mockedGetLatestEcosystemTrends.mockRejectedValueOnce(new ApiRequestError(
      404,
      'ECOSYSTEM_TREND_SNAPSHOT_NOT_FOUND',
      '尚无可用的开发者生态趋势快照',
    ))

    render(
      <JobsPage
        initialJobId={jobDetail.job_id}
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
      />,
    )

    const detailDialog = await screen.findByRole('dialog', { name: jobDetail.job_name })
    await user.click(within(detailDialog).getByRole('button', { name: '更新岗位能力' }))

    expect(await within(detailDialog).findByText('暂无热榜数据。')).toBeVisible()
    const submitButton = within(detailDialog).getByRole('button', { name: '确认更新' })
    expect(submitButton).toBeDisabled()
    expect(within(detailDialog).queryByRole('textbox', { name: '更新方向' })).toBeNull()
    expect(mockedOptimizeJob).not.toHaveBeenCalled()
  })

  it('does not publish when cached trends have no valid connection to the current job', async () => {
    const user = userEvent.setup()
    mockedGetLatestEcosystemTrends.mockResolvedValueOnce({
      ...ecosystemSnapshot,
      topic_count: 7,
      topics: [],
      job_match: {
        status: 'no_relevant_topics',
        role_family: 'backend',
        matched_topic_count: 0,
      },
    })

    render(
      <JobsPage
        initialJobId={jobDetail.job_id}
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
      />,
    )

    const detailDialog = await screen.findByRole('dialog', { name: jobDetail.job_name })
    await user.click(within(detailDialog).getByRole('button', { name: '更新岗位能力' }))

    expect(await within(detailDialog).findByText(
      '已识别为后端研发岗位，但本批热点没有同时通过相关性与证据门槛的更新项。',
    )).toBeVisible()
    expect(within(detailDialog).getByRole('button', { name: '暂无可更新项' })).toBeDisabled()
    expect(within(detailDialog).queryByRole('textbox', { name: '更新方向' })).toBeNull()
    expect(mockedOptimizeJob).not.toHaveBeenCalled()
  })

  it('explains when a job is outside technical hotspot updates', async () => {
    const user = userEvent.setup()
    mockedGetLatestEcosystemTrends.mockResolvedValueOnce({
      ...ecosystemSnapshot,
      topics: [],
      job_match: {
        status: 'unsupported_role',
        role_family: null,
        matched_topic_count: 0,
      },
    })

    render(
      <JobsPage
        initialJobId={jobDetail.job_id}
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
      />,
    )

    const detailDialog = await screen.findByRole('dialog', { name: jobDetail.job_name })
    await user.click(within(detailDialog).getByRole('button', { name: '更新岗位能力' }))

    expect(await within(detailDialog).findByText(
      '当前岗位不属于技术热点自动更新范围，岗位本身可正常使用。',
    )).toBeVisible()
    expect(within(detailDialog).getByRole('button', { name: '当前岗位不适用' })).toBeDisabled()
    expect(mockedOptimizeJob).not.toHaveBeenCalled()
  })

  it('locks publishing and navigation while the real LLM review request is running', async () => {
    const user = userEvent.setup()
    let resolveOptimization: ((result: JobOptimizationResult) => void) | undefined
    mockedOptimizeJob.mockImplementationOnce(() => new Promise((resolve) => {
      resolveOptimization = resolve
    }))

    render(
      <JobsPage
        initialJobId={jobDetail.job_id}
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
      />,
    )

    const detailDialog = await screen.findByRole('dialog', { name: jobDetail.job_name })
    await user.click(within(detailDialog).getByRole('button', { name: '更新岗位能力' }))
    await within(detailDialog).findByRole('list', { name: '技术热点' })
    await user.click(within(detailDialog).getByRole('button', { name: '确认更新' }))

    expect(within(detailDialog).getByRole('button', { name: '更新中……' })).toBeDisabled()
    expect(within(detailDialog).getByRole('button', { name: '更新岗位能力' })).toBeDisabled()
    expect(within(detailDialog).getByRole('button', { name: '编辑岗位信息' })).toBeDisabled()
    expect(within(detailDialog).getByText('正在更新岗位能力……')).toBeVisible()

    await user.click(within(detailDialog).getByRole('button', { name: '关闭' }))
    expect(detailDialog).toBeVisible()
    expect(mockedOptimizeJob).toHaveBeenCalledTimes(1)

    resolveOptimization?.({
      ...optimizationResult,
      changed: false,
      status: 'unchanged',
      job_version_id: jobDetail.job_version_id,
      version: jobDetail.version,
      extraction_revision_id: null,
      extraction_revision_no: null,
    })
    expect(await within(detailDialog).findByText('无内容变化')).toBeVisible()
  })

  it('does not expose existing-job capability publishing to read-only users or archived jobs', async () => {
    const { unmount } = render(
      <JobsPage
        initialJobId={jobDetail.job_id}
        canEdit={false}
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
      />,
    )
    let detailDialog = await screen.findByRole('dialog', { name: jobDetail.job_name })
    expect(within(detailDialog).queryByRole('button', { name: '更新岗位能力' })).toBeNull()
    unmount()

    mockedGetJob.mockResolvedValue({ ...jobDetail, status: 'archived', review_status: 'archived' })
    render(
      <JobsPage
        initialJobId={jobDetail.job_id}
        canEdit
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
      />,
    )
    detailDialog = await screen.findByRole('dialog', { name: jobDetail.job_name })
    expect(within(detailDialog).queryByRole('button', { name: '更新岗位能力' })).toBeNull()
    expect(mockedGetLatestEcosystemTrends).not.toHaveBeenCalled()
  })

  it('opens a structured editor from the detail drawer and saves a revision', async () => {
    const user = userEvent.setup()
    render(
      <JobsPage
        initialJobId={jobDetail.job_id}
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
      />,
    )

    const detailDialog = await screen.findByRole('dialog', { name: jobDetail.job_name })
    await user.click(within(detailDialog).getByRole('button', { name: '编辑岗位信息' }))

    expect(await within(detailDialog).findByRole('heading', { name: '修改岗位信息' })).toBeVisible()
    expect(within(detailDialog).queryByPlaceholderText(/\[\{/)).toBeNull()
    expect(mockedGetCurrentExtraction).toHaveBeenCalledWith(jobDetail.job_id, expect.any(AbortSignal))

    const definition = within(detailDialog).getByLabelText(/岗位定义/)
    await user.clear(definition)
    await user.type(definition, '负责构建可落地的大模型应用。')
    const overallConfidence = within(detailDialog).getByLabelText('整体置信度')
    await user.clear(overallConfidence)
    await user.type(overallConfidence, '72')
    const skillConfidence = within(detailDialog).getByLabelText('必备技能1置信度')
    await user.clear(skillConfidence)
    await user.type(skillConfidence, '74')
    expect(within(detailDialog).getAllByText('已关联证据 1 条（只读）').length).toBeGreaterThan(0)
    expect(within(detailDialog).queryByLabelText('必备技能1证据原文1')).toBeNull()
    await user.click(within(detailDialog).getByRole('button', { name: '保存岗位信息' }))

    await waitFor(() => expect(mockedUpdateCurrentExtraction).toHaveBeenCalledWith(
      jobDetail.job_id,
      expect.objectContaining({
        reason: '岗位详情页人工修改',
        payload: expect.objectContaining({
          title: jobDetail.job_name,
          overall_confidence: 0.72,
          definition: expect.objectContaining({ text: '负责构建可落地的大模型应用。' }),
          skills: [expect.objectContaining({
            confidence: 0.74,
            evidence_texts: [],
          })],
        }),
      }),
      expect.objectContaining({ revisionNo: 3, idempotencyKey: expect.any(String) }),
    ))
  })

  it('uses the same structured form when creating a job', async () => {
    const user = userEvent.setup()
    render(<JobsPage onJobSelected={vi.fn()} onJobClosed={vi.fn()} />)

    await user.click(await screen.findByRole('button', { name: '新建岗位' }))
    const createDialog = screen.getByRole('dialog', { name: '新建岗位' })
    expect(within(createDialog).getByRole('heading', { name: '创建岗位信息' })).toBeVisible()
    expect(within(createDialog).queryByPlaceholderText(/\[\{/)).toBeNull()

    await user.type(within(createDialog).getByLabelText('岗位名称'), '数据产品经理')
    await user.type(within(createDialog).getByLabelText(/岗位定义/), '负责数据产品规划与落地。')
    await user.click(within(createDialog).getByRole('button', { name: '创建岗位' }))

    await waitFor(() => expect(mockedCreateJob).toHaveBeenCalledWith(
      expect.objectContaining({
        job_name: '数据产品经理',
        field: 'artificial_intelligence',
        definition: '负责数据产品规划与落地。',
        required_skills: [],
        preferred_skills: [],
        extraction: expect.objectContaining({
          definition: expect.objectContaining({ evidence_texts: [] }),
        }),
      }),
      expect.any(AbortSignal),
    ))
  })

  it('keeps one drawer close control and exposes the JD score action', async () => {
    const user = userEvent.setup()
    const onOpenEvidenceQuality = vi.fn()
    const onOpenVersionManagement = vi.fn()

    render(
      <JobsPage
        initialJobId={jobDetail.job_id}
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
        onOpenEvidenceQuality={onOpenEvidenceQuality}
        onOpenVersionManagement={onOpenVersionManagement}
      />,
    )

    expect(
      await screen.findByRole('heading', { name: jobDetail.job_name }),
    ).toBeVisible()

    const dialog = await screen.findByRole('dialog', { name: jobDetail.job_name })
    const header = dialog.querySelector('.rw-drawer__header')
    const actions = dialog.querySelector('.jobs-page__drawer-actions')

    expect(header).not.toBeNull()
    expect(actions).not.toBeNull()
    expect(
      within(dialog).getAllByRole('button', { name: /关闭/ }),
    ).toHaveLength(1)
    expect(within(dialog).getByRole('button', { name: '关闭' })).toBeVisible()

    const evidenceAction = within(actions as HTMLElement).getByRole('button', {
      name: '查看 JD 评分',
    })
    expect(evidenceAction).toBeVisible()
    const versionAction = within(actions as HTMLElement).getByRole('button', {
      name: '版本管理',
    })
    expect(versionAction).toBeVisible()
    expect(within(dialog).getByText('示例招聘平台')).toBeVisible()
    expect(within(dialog).queryByText(jobDetail.job_number)).toBeNull()
    expect(within(dialog).queryByText(jobDetail.job_id)).toBeNull()
    expect(within(dialog).getByText(jobDetail.note as string)).toBeVisible()
    expect(within(dialog).getByText('发布时间')).toBeVisible()
    expect(within(dialog).queryByText('artificial_intelligence')).toBeNull()
    expect(within(dialog).queryByText('ev_001')).toBeNull()

    await user.click(evidenceAction)
    expect(onOpenEvidenceQuality).toHaveBeenCalledWith(jobDetail.job_id)
    await user.click(versionAction)
    expect(onOpenVersionManagement).toHaveBeenCalledWith(jobDetail.job_id)
  })

  it('keeps a legacy job detail without sources loadable', async () => {
    mockedGetJob.mockResolvedValueOnce({
      ...jobDetail,
      sources: undefined,
    } as unknown as JobDetail)

    render(
      <JobsPage
        initialJobId={jobDetail.job_id}
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
      />,
    )

    const dialog = await screen.findByRole('dialog', {
      name: jobDetail.job_name,
    })
    expect(within(dialog).getByText('人工维护')).toBeVisible()
  })

  it('opens a job when the card body is clicked and keeps the explicit button', async () => {
    const user = userEvent.setup()
    const onJobSelected = vi.fn()
    mockedGetJobs.mockResolvedValue({
      items: [jobDetail],
      page: 1,
      page_size: 20,
      total: 1,
      has_next: false,
    })

    render(<JobsPage onJobSelected={onJobSelected} onJobClosed={vi.fn()} />)

    expect(await screen.findByText(jobDetail.job_name)).toBeVisible()
    const card = screen.getByRole('button', { name: `打开岗位 ${jobDetail.job_name}` })
    expect(within(card).queryByText(jobDetail.job_number)).toBeNull()
    expect(within(card).queryByText(jobDetail.job_id)).toBeNull()
    expect(within(card).getByText('人工智能')).toBeVisible()
    expect(within(card).queryByText('artificial_intelligence')).toBeNull()
    expect(within(card).getByText(/发布时间：/)).toBeVisible()
    await user.click(screen.getByText(jobDetail.job_name))

    expect(onJobSelected).toHaveBeenCalledWith(jobDetail.job_id)
    expect(screen.getByRole('button', { name: '打开岗位' })).toBeVisible()
  })

  it('opens the archive confirmation as a modal without changing the archive button', async () => {
    const user = userEvent.setup()
    mockedGetJobs.mockResolvedValue({
      items: [jobDetail],
      page: 1,
      page_size: 20,
      total: 1,
      has_next: false,
    })

    render(<JobsPage onJobSelected={vi.fn()} onJobClosed={vi.fn()} />)

    expect(await screen.findByText(jobDetail.job_name)).toBeVisible()
    await user.click(screen.getByRole('button', { name: '归档' }))

    const archiveDialog = screen.getByRole('dialog', { name: '归档岗位' })
    expect(archiveDialog).toBeVisible()
    expect(within(archiveDialog).getByRole('button', { name: '确认归档' })).toBeVisible()
  })

  it('syncs the status filter with the status after archiving', async () => {
    const user = userEvent.setup()
    mockedGetJobs
      .mockResolvedValueOnce({
        items: [jobDetail],
        page: 1,
        page_size: 20,
        total: 1,
        has_next: false,
      })
      .mockResolvedValue({
        items: [],
        page: 1,
        page_size: 20,
        total: 0,
        has_next: false,
      })

    render(<JobsPage onJobSelected={vi.fn()} onJobClosed={vi.fn()} />)

    expect(await screen.findByText(jobDetail.job_name)).toBeVisible()
    await user.click(screen.getByRole('button', { name: '归档' }))
    await user.click(screen.getByRole('button', { name: '确认归档' }))

    expect(await screen.findByRole('combobox', { name: '状态' })).toHaveAttribute(
      'data-value',
      'archived',
    )
  })

  it('renders required and preferred skills as separate groups with server weights', async () => {
    const detail: JobDetail = {
      ...jobDetail,
      preferred_skills: [{
        skill_id: 'skill_langgraph',
        skill_name: 'LangGraph',
        category: 'data_ai',
        category_name: '数据与人工智能',
        weight: 0.6,
        confidence: 0.86,
        evidence_ids: ['ev_003'],
      }],
    }
    mockedGetJob.mockResolvedValue(detail)

    render(
      <JobsPage
        initialJobId={detail.job_id}
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
        onOpenEvidenceQuality={vi.fn()}
      />,
    )

    expect(
      await screen.findByRole('heading', { name: detail.job_name }),
    ).toBeVisible()
    const dialog = screen.getByRole('dialog', { name: detail.job_name })

    // 合并两个数组会让岗位定义丢掉「必备 vs 加分」的区分，这里钉住分组渲染。
    const requiredGroup = within(dialog)
      .getByRole('heading', { name: /必备技能/ })
      .closest('section') as HTMLElement
    const preferredGroup = within(dialog)
      .getByRole('heading', { name: /加分技能/ })
      .closest('section') as HTMLElement

    expect(within(requiredGroup).getByText('Python')).toBeVisible()
    expect(within(requiredGroup).getByText('软件研发')).toBeVisible()
    expect(within(requiredGroup).queryByText('LangGraph')).toBeNull()
    expect(within(preferredGroup).getByText('LangGraph')).toBeVisible()
    expect(within(preferredGroup).getByText('数据与人工智能')).toBeVisible()
    expect(within(preferredGroup).queryByText('Python')).toBeNull()

    // 权重与置信度由服务端返回，界面必须原样呈现而不是丢弃。
    expect(within(requiredGroup).getByText(/权重 80% · 置信度 90%/)).toBeVisible()
    expect(within(preferredGroup).getByText(/权重 60% · 置信度 86%/)).toBeVisible()
  })

  it('renders the server JD quality score snapshot in the detail drawer', async () => {
    render(
      <JobsPage
        initialJobId={jobDetail.job_id}
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
      />,
    )

    const dialog = await screen.findByRole('dialog', { name: jobDetail.job_name })
    expect(within(dialog).getByRole('heading', { name: 'JD 质量评分' })).toBeVisible()
    expect(within(dialog).getByText('91')).toBeVisible()
    expect(within(dialog).getByText(/jd_comprehensive_rubric_v3\.0/)).toBeVisible()
    expect(within(dialog).getByText(/jdeval_job_001/)).toBeVisible()
    expect(within(dialog).getByRole('progressbar', { name: '内容质量' })).toHaveAttribute('aria-valuenow', '88.5')
    expect(within(dialog).getByRole('progressbar', { name: '内容独立性' })).toHaveAttribute('aria-valuenow', '100')
  })

  it('explains when the current job version has no JD quality score', async () => {
    mockedGetJob.mockResolvedValue({ ...jobDetail, quality_scores: null })

    render(
      <JobsPage
        initialJobId={jobDetail.job_id}
        onJobSelected={vi.fn()}
        onJobClosed={vi.fn()}
      />,
    )

    const dialog = await screen.findByRole('dialog', { name: jobDetail.job_name })
    expect(within(dialog).getByText(/当前岗位版本还没有可用的评分/)).toBeVisible()
  })
})
