import { createHash } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import { createServer } from 'node:http'

const host = '127.0.0.1'
const port = Number(process.env.ARTIFEX_PREVIEW_PORT ?? process.argv[2] ?? '4010')
const apiPrefix = '/api/v1'

async function loadExample(name) {
  const url = new URL(`../../contracts/api/examples/${name}`, import.meta.url)
  return JSON.parse(await readFile(url, 'utf8'))
}

const [sourceExample, importExample, importItemExample, jobExample, jobDetailExample, skillExample, reviewExample, auditExample, resumeExample, resumeSkillCandidateExample, discoveryRunRecordExample, dashboardDynamicsExample, dashboardQualityExample, dashboardRoleGrowthExample, dashboardCleaningExample] = await Promise.all([
  loadExample('data-source-list.json'),
  loadExample('import-task-list.json'),
  loadExample('import-task-items.json'),
  loadExample('job-list.json'),
  loadExample('job-detail.json'),
  loadExample('skill-list.json'),
  loadExample('review-item-list.json'),
  loadExample('audit-logs.json'),
  loadExample('resume-parse.json'),
  loadExample('resume-skill-candidate-list.json'),
  loadExample('discovery-run-record-page.json'),
  loadExample('dashboard-dynamics.json'),
  loadExample('dashboard-quality-summary.json'),
  loadExample('dashboard-role-growth.json'),
  loadExample('dashboard-cleaning-validation.json'),
])

const now = () => new Date().toISOString()
const meta = (requestId = 'req_preview') => ({ request_id: requestId, timestamp: now() })
const ok = (data, requestId = 'req_preview') => ({ success: true, data, error: null, meta: meta(requestId) })
const fail = (status, code, message, requestId = 'req_preview', headers = {}) => ({ status, body: { success: false, data: null, error: { code, message }, meta: meta(requestId) }, headers })

const dataSources = [...sourceExample.data.items].map((source, index) => ({
  ...source,
  allowed_domains: source.base_url
    ? [new URL(source.base_url).hostname]
    : [],
  crawl_enabled: index === 0,
  crawl_interval_seconds: 3600,
  active_profile_id: index === 0 ? 'profile_preview_source' : null,
  health_score: index === 0 ? 0.92 : 1,
  consecutive_failures: 0,
  last_probe_at: index === 0 ? '2026-08-23T09:30:00Z' : null,
  last_discovery_at: index === 0 ? '2026-08-23T09:42:00Z' : null,
  last_success_at: index === 0 ? '2026-08-23T09:42:00Z' : null,
  next_discovery_at: index === 0 ? '2026-08-23T10:42:00Z' : null,
  archived_at: null,
  endpoints: index === 0
    ? [{
        endpoint_id: 'endpoint_preview_jobs',
        name: '岗位列表入口',
        url: source.base_url ?? 'https://jobs.example.com',
        endpoint_type: 'auto',
        fetch_mode: 'auto',
        scope_json: {},
        priority: 100,
        enabled: true,
        endpoint_status: 'active',
      }]
    : [],
  probe_run_id: null,
}))
const discoveryRuns = new Map()
const discoveryRunRecordSeeds = discoveryRunRecordExample.data.items.map((item) => ({
  ...item,
  source_name: dataSources[0]?.name ?? item.source_name,
  new_job_previews: item.new_job_previews.map((preview) => ({ ...preview })),
}))
const fields = [
  { code: 'artificial_intelligence', display_name: '人工智能', description: '面向智能系统与大模型应用的岗位领域。', status: 'published' },
  { code: 'software_engineering', display_name: '软件工程', description: '覆盖后端、平台与工程效率岗位。', status: 'published' },
  { code: 'data_engineering', display_name: '数据工程', description: '数据平台、治理与分析工程。', status: 'published' },
]
const jobs = [...jobExample.data.items]
const extractionRuns = [
  {
    extraction_id: 'extract_preview_001',
    job_id: jobs[0]?.job_id ?? null,
    job_number: jobs[0]?.job_number ?? null,
    job_name: jobs[0]?.job_name ?? 'AI 应用工程师',
    source_name: dataSources[0]?.name ?? '示例招聘网站',
    status: 'succeeded',
    model_name: 'qwen-extraction-preview',
    prompt_version: 'job-extraction/1.0',
    schema_version: '1.3.0',
    input_tokens: 1640,
    output_tokens: 522,
    latency_ms: 2860,
    error_message: null,
    created_at: '2026-08-24T08:30:00Z',
    finished_at: '2026-08-24T08:30:03Z',
  },
  {
    extraction_id: 'extract_preview_002',
    job_id: jobs[1]?.job_id ?? null,
    job_number: jobs[1]?.job_number ?? null,
    job_name: jobs[1]?.job_name ?? 'Java 后端开发工程师',
    source_name: dataSources[1]?.name ?? '数字经济行业报告',
    status: 'running',
    model_name: 'qwen-extraction-preview',
    prompt_version: 'job-extraction/1.0',
    schema_version: '1.3.0',
    input_tokens: null,
    output_tokens: null,
    latency_ms: null,
    error_message: null,
    created_at: '2026-08-24T09:08:00Z',
    finished_at: null,
  },
  {
    extraction_id: 'extract_preview_003',
    job_id: null,
    job_number: null,
    job_name: '数据治理工程师',
    source_name: dataSources[0]?.name ?? '示例招聘网站',
    status: 'failed',
    model_name: 'qwen-extraction-preview',
    prompt_version: 'job-extraction/1.0',
    schema_version: '1.3.0',
    input_tokens: 1180,
    output_tokens: 0,
    latency_ms: 30120,
    error_message: '模型输出未通过结构校验，等待重新处理。',
    created_at: '2026-08-23T11:20:00Z',
    finished_at: '2026-08-23T11:20:30Z',
  },
].map((run) => ({ ...run, deleted_at: null }))
const discoveryRecords = [
  {
    candidate_id: 'candidate_preview_001',
    source_id: dataSources[0]?.source_id,
    job_id: null,
    job_number: null,
    job_title: 'AI 平台工程师',
    source_name: dataSources[0]?.name ?? '示例招聘网站',
    location: '上海',
    source_url: 'https://jobs.example.com/preview/1',
    status: 'pending_review',
    date_posted: '2026-08-23T00:00:00Z',
    first_discovered_at: '2026-08-24T03:00:00Z',
    updated_at: '2026-08-24T03:00:00Z',
    error_message: null,
  },
  {
    candidate_id: 'candidate_preview_002',
    source_id: dataSources[0]?.source_id,
    job_id: jobs[0]?.job_id ?? null,
    job_number: jobs[0]?.job_number ?? null,
    job_title: jobs[0]?.job_name ?? 'AI 应用工程师',
    source_name: dataSources[0]?.name ?? '示例招聘网站',
    location: '北京',
    source_url: 'https://jobs.example.com/preview/2',
    status: 'ingested',
    date_posted: '2026-08-22T00:00:00Z',
    first_discovered_at: '2026-08-23T05:20:00Z',
    updated_at: '2026-08-23T05:28:00Z',
    error_message: null,
  },
  {
    candidate_id: 'candidate_preview_003',
    source_id: dataSources[1]?.source_id,
    job_id: null,
    job_number: null,
    job_title: '数据基础设施工程师',
    source_name: dataSources[1]?.name ?? '数字经济行业报告',
    location: '深圳',
    source_url: null,
    status: 'retryable_failed',
    date_posted: null,
    first_discovered_at: '2026-08-22T02:15:00Z',
    updated_at: '2026-08-22T02:19:00Z',
    error_message: '岗位详情暂时无法读取，等待重试。',
  },
]
const jobDetails = new Map([[jobDetailExample.data.job_id, {
  ...jobDetailExample.data,
  review_status: jobDetailExample.data.status,
  change_reason: null,
  created_at: jobDetailExample.data.updated_at,
  updated_at: jobDetailExample.data.updated_at,
}]] )

const extractionRevisions = new Map()
const extractionRevisionHistory = new Map()

function storeExtractionRevision(jobId, revision) {
  extractionRevisions.set(jobId, revision)
  const history = extractionRevisionHistory.get(jobId) ?? []
  const nextHistory = history.filter((item) => item.revision_id !== revision.revision_id)
  nextHistory.push(revision)
  nextHistory.sort((left, right) => right.revision_no - left.revision_no)
  extractionRevisionHistory.set(jobId, nextHistory)
}

function extractionText(text, confidence, evidenceIds = []) {
  return { text: text || '未填写', confidence, evidence_ids: [...evidenceIds], evidence_texts: [] }
}

function extractionPayloadFromDetail(detail) {
  return {
    title: detail.job_name,
    field: detail.field,
    level: detail.level,
    definition: extractionText(detail.definition, detail.confidence),
    responsibilities: (detail.core_responsibilities ?? []).map((text) => extractionText(text, detail.confidence)),
    application_scenarios: (detail.application_scenarios ?? []).map((text) => extractionText(text, detail.confidence)),
    skills: [
      ...(detail.required_skills ?? []).map((skill) => ({
        skill_id: skill.skill_id,
        name: skill.skill_name,
        required: true,
        weight: skill.weight,
        confidence: skill.confidence,
        evidence_ids: [...(skill.evidence_ids ?? [])],
        evidence_texts: [...(skill.evidence_texts ?? [])],
        category: skill.category ?? null,
      })),
      ...(detail.preferred_skills ?? []).map((skill) => ({
        skill_id: skill.skill_id,
        name: skill.skill_name,
        required: false,
        weight: skill.weight,
        confidence: skill.confidence,
        evidence_ids: [...(skill.evidence_ids ?? [])],
        evidence_texts: [...(skill.evidence_texts ?? [])],
        category: skill.category ?? null,
      })),
    ],
    overall_confidence: detail.confidence,
    warnings: [],
  }
}

/*
 * 结构化差异，形状对齐 artifex/extraction/revisions.py::build_diff。
 * 之前这里恒为 null，于是本地预览永远看不到「新增 / 删除 / 修改的能力项」那一块，
 * 页面上唯一能验的分支就是「第一条修订」。
 */
function buildExtractionDiff(previousPayload, nextPayload) {
  if (!previousPayload) return null

  const scalarKeys = ['title', 'field', 'level', 'overall_confidence']
  const changes = []
  for (const key of scalarKeys) {
    const before = previousPayload[key]
    const after = nextPayload[key]
    if (JSON.stringify(before) === JSON.stringify(after)) continue
    if (before === undefined || before === null) changes.push({ path: `/${key}`, operation: 'add', after })
    else if (after === undefined || after === null) changes.push({ path: `/${key}`, operation: 'remove', before })
    else changes.push({ path: `/${key}`, operation: 'replace', before, after })
  }
  for (const key of ['definition', 'responsibilities', 'application_scenarios', 'warnings']) {
    const before = previousPayload[key]
    const after = nextPayload[key]
    if (JSON.stringify(before) === JSON.stringify(after)) continue
    changes.push({ path: `/${key}`, operation: 'replace', before, after })
  }

  const asMap = (payload) => new Map((payload.skills ?? []).map((skill) => [skill.skill_id, skill]))
  const beforeSkills = asMap(previousPayload)
  const afterSkills = asMap(nextPayload)
  const added = [...afterSkills.keys()].filter((id) => !beforeSkills.has(id)).sort().map((id) => afterSkills.get(id))
  const removed = [...beforeSkills.keys()].filter((id) => !afterSkills.has(id)).sort().map((id) => beforeSkills.get(id))
  const updated = []
  for (const skillId of [...beforeSkills.keys()].filter((id) => afterSkills.has(id)).sort()) {
    const before = beforeSkills.get(skillId)
    const after = afterSkills.get(skillId)
    const skillChanges = []
    for (const key of ['name', 'required', 'weight', 'confidence', 'category', 'evidence_ids']) {
      if (JSON.stringify(before[key]) === JSON.stringify(after[key])) continue
      skillChanges.push({ path: `/${key}`, operation: 'replace', before: before[key], after: after[key] })
    }
    if (skillChanges.length > 0) updated.push({ skill_id: skillId, changes: skillChanges })
  }

  changes.sort((a, b) => a.path.localeCompare(b.path))
  return { version: 'extraction-diff/1.0', changes, skills: { added, removed, updated } }
}

function buildExtractionRevision(detail, payload, revisionNo, source = 'ai', changeReason = null, options = {}) {
  const payloadDigest = createHash('sha256').update(JSON.stringify(payload)).digest('hex')
  return {
    job_id: detail.job_id,
    revision_id: `revision_${detail.job_id}_${revisionNo}`,
    revision_no: revisionNo,
    source,
    parent_revision_id: revisionNo > 1 ? `revision_${detail.job_id}_${revisionNo - 1}` : null,
    restored_from_revision_id: options.restoredFromRevisionId ?? null,
    run_id: null,
    created_by: source === 'human' ? 'preview_user' : null,
    created_at: now(),
    change_reason: changeReason,
    payload,
    schema_version: '1.3.0',
    normalizer_version: 'extraction-normalizer/1.2',
    diff_version: 'extraction-diff/1.0',
    payload_digest: payloadDigest,
    source_revision_id: options.sourceRevisionId ?? null,
    source_content_digest: null,
    diff_from_previous: buildExtractionDiff(options.previousPayload ?? null, payload),
    diff_summary: source === 'human' ? '本地演示人工修订' : '本地演示当前抽取结果',
  }
}

function extractionEvidenceClaims(revision) {
  const payload = revision?.payload ?? {}
  const excerpt = (evidenceId) => {
    const evidence = graphEvidenceCatalog.get(evidenceId)
    if (!evidence) return null
    return {
      evidence_id: evidence.evidence_id,
      segment_id: evidence.segment_id,
      text_span: evidence.text_span,
      source_text: evidence.source_text ?? evidence.text_span,
    }
  }
  const claim = (claimType, item, requirementType = null) => {
    if (!item?.text) return null
    return {
      claim_type: claimType,
      text: item.text,
      requirement_type: requirementType,
      evidence: (item.evidence_ids ?? []).map(excerpt).filter(Boolean),
    }
  }
  return [
    claim('definition', payload.definition),
    ...(payload.responsibilities ?? []).map((item) => claim('responsibility', item)),
    ...(payload.skills ?? []).map((item) => claim('skill', {
      ...item,
      text: item.name,
    }, item.required ? 'required' : 'preferred')),
    ...(payload.application_scenarios ?? []).map((item) => claim('scenario', item)),
  ].filter(Boolean)
}

for (const detail of jobDetails.values()) {
  const payload = extractionPayloadFromDetail(detail)
  storeExtractionRevision(detail.job_id, buildExtractionRevision(detail, payload, 1))
}
const evidenceQualityReports = new Map([
  ['ws_preview_primary:job_ai_application_engineer', {
    job_id: 'job_ai_application_engineer',
    job_version_id: 'jv_ai_application_engineer_v3',
    job_name: 'AI 应用工程师',
    job_context: {
      field: 'artificial_intelligence',
      field_name: '人工智能',
      level: 'junior',
      status: 'published',
      published_at: '2026-07-09T09:00:00+08:00',
      updated_at: '2026-07-09T10:30:00+08:00',
    },
    generated_at: '2026-08-11T08:20:00Z',
    status: 'review_required',
    overall_score: 0.6842,
    summary: {
      headline: '现有证据包含需要人工复核的质量风险',
      source_statement: '分析 3 份原始招聘文档，折叠为 2 个独立来源组。',
      grounding_statement: '仅校验引用片段存在且非空；引用完整不代表语义蕴含或事实正确。',
    },
    scope: {
      normalized_name: 'ai_application_engineer',
      field: 'artificial_intelligence',
      level: 'junior',
      peer_job_count: 3,
      document_count: 3,
      evaluated_document_count: 3,
      source_count: 2,
      evaluated_source_count: 2,
      independent_source_count: 2,
    },
    dimensions: {
      cross_source: {
        target_skill_count: 2,
        corroborated_skill_count: 1,
        single_source_skill_count: 0,
        unsupported_skill_count: 1,
        requirement_conflict_count: 0,
        trusted_independent_source_count: 2,
        low_trust_only: false,
        missing_is_negative_evidence: false,
      },
      noise: {
        segment_count: 18,
        removed_duplicate_count: 2,
        warning_count: 1,
        penalized_warning_count: 1,
        noisy_document_count: 1,
        missing_result_document_count: 0,
        warning_counts: { boilerplate_ratio_high: 1 },
        score: 0.8333,
      },
      freshness: {
        fresh_document_count: 2,
        aging_document_count: 0,
        stale_document_count: 0,
        future_document_count: 0,
        unknown_document_count: 1,
        latest_published_at: '2026-07-09T01:00:00Z',
        basis: 'published_at_only',
      },
      duplication: {
        exact_duplicate_document_count: 0,
        near_duplicate_document_count: 2,
        same_origin_document_count: 0,
        collapsed_document_count: 1,
        statement: '完全相同或近重复文本仅表示重复、近重复或疑似转载；系统不会据此自动断言抄袭。',
      },
      grounding: {
        assessment: 'missing',
        total_claim_count: 4,
        complete_claim_count: 2,
        partial_claim_count: 1,
        missing_claim_count: 1,
        citation_coverage: 0.5,
        semantic_verification: 'not_assessed',
        statement: '仅校验引用片段存在且非空；引用完整不代表语义蕴含或事实正确。',
      },
    },
    claim_support: [
      {
        claim_id: 'claim_title',
        claim_type: 'title',
        text: 'AI 应用工程师',
        requirement_type: null,
        citation_status: 'complete',
        referenced_segment_ids: ['seg_title'],
        valid_segment_ids: ['seg_title'],
        referenced_evidence_count: 1,
        valid_evidence_count: 1,
        independent_support_count: 0,
        required_support_count: 0,
        preferred_support_count: 0,
        supporting_source_groups: [],
        required_source_groups: [],
        preferred_source_groups: [],
        requirement_conflict: false,
      },
      {
        claim_id: 'claim_definition',
        claim_type: 'definition',
        text: '面向业务场景设计、开发和集成大模型应用。',
        requirement_type: null,
        citation_status: 'partial',
        referenced_segment_ids: ['seg_definition', 'seg_definition_missing'],
        valid_segment_ids: ['seg_definition'],
        referenced_evidence_count: 2,
        valid_evidence_count: 1,
        independent_support_count: 0,
        required_support_count: 0,
        preferred_support_count: 0,
        supporting_source_groups: [],
        required_source_groups: [],
        preferred_source_groups: [],
        requirement_conflict: false,
      },
      {
        claim_id: 'claim_skill_python',
        claim_type: 'skill',
        text: 'Python',
        requirement_type: 'required',
        citation_status: 'complete',
        referenced_segment_ids: ['seg_python_primary'],
        valid_segment_ids: ['seg_python_primary'],
        referenced_evidence_count: 1,
        valid_evidence_count: 1,
        independent_support_count: 2,
        required_support_count: 2,
        preferred_support_count: 0,
        supporting_source_groups: ['group_preview_a', 'group_preview_b'],
        required_source_groups: ['group_preview_a', 'group_preview_b'],
        preferred_source_groups: [],
        requirement_conflict: false,
      },
      {
        claim_id: 'claim_skill_langgraph',
        claim_type: 'skill',
        text: 'LangGraph',
        requirement_type: 'preferred',
        citation_status: 'missing',
        referenced_segment_ids: ['seg_langgraph_missing'],
        valid_segment_ids: [],
        referenced_evidence_count: 1,
        valid_evidence_count: 0,
        independent_support_count: 0,
        required_support_count: 0,
        preferred_support_count: 1,
        supporting_source_groups: [],
        required_source_groups: [],
        preferred_source_groups: [],
        requirement_conflict: false,
      },
    ],
    evidence_excerpts: [
      {
        evidence_id: 'ev_title',
        segment_id: 'seg_title',
        raw_posting_id: 'raw_job_001',
        text_span: 'AI 应用工程师',
      },
      {
        evidence_id: 'ev_definition',
        segment_id: 'seg_definition',
        raw_posting_id: 'raw_job_001',
        text_span: '面向业务场景设计、开发和集成大模型应用。',
      },
      {
        evidence_id: 'ev_python_primary',
        segment_id: 'seg_python_primary',
        raw_posting_id: 'raw_job_001',
        text_span: '熟悉 Python，有大模型应用开发经验。',
      },
    ],
    sources: [
      {
        job_id: 'job_ai_application_engineer',
        job_version_id: 'jv_ai_application_engineer_v3',
        raw_posting_id: 'raw_job_001',
        source_id: 'src_job_board_001',
        source_name: '示例招聘网站',
        source_type: 'job_board',
        trust_level: 'medium',
        source_base_url: 'https://jobs.example.com',
        external_id: 'AI-001',
        company: '示例科技',
        source_url: 'https://jobs.example.com/positions/AI-001',
        published_at: '2026-07-09T01:00:00Z',
        collected_at: '2026-07-09T01:10:00Z',
        content_hash: 'sha256:preview-source-one',
        freshness: 'fresh',
        dedup_status: 'canonical',
        independent_source_group: 'group_preview_a',
        duplicate_classification: 'near_duplicate',
      },
      {
        job_id: 'job_ai_application_engineer',
        job_version_id: 'jv_ai_application_engineer_peer_v1',
        raw_posting_id: 'raw_job_001_copy',
        source_id: 'src_job_board_001',
        source_name: '示例招聘网站',
        source_type: 'job_board',
        trust_level: 'medium',
        source_base_url: 'https://jobs.example.com',
        external_id: 'AI-001-copy',
        company: '示例科技',
        source_url: 'javascript:alert(1)',
        published_at: null,
        collected_at: '2026-07-10T02:00:00Z',
        content_hash: 'sha256:preview-source-copy',
        freshness: 'unknown',
        dedup_status: 'near_duplicate',
        independent_source_group: 'group_preview_a',
        duplicate_classification: 'near_duplicate',
      },
      {
        job_id: 'job_ai_application_engineer_peer',
        job_version_id: 'jv_ai_application_engineer_peer_v2',
        raw_posting_id: 'raw_job_002',
        source_id: 'src_company_career_001',
        source_name: '企业招聘官网',
        source_type: 'company_site',
        trust_level: 'high',
        source_base_url: 'https://careers.example.org',
        external_id: 'CAREER-AI-08',
        company: '示例企业',
        source_url: 'https://careers.example.org/jobs/CAREER-AI-08',
        published_at: '2026-07-02T03:00:00Z',
        collected_at: '2026-07-02T03:15:00Z',
        content_hash: 'sha256:preview-source-two',
        freshness: 'fresh',
        dedup_status: 'unique',
        independent_source_group: 'group_preview_b',
        duplicate_classification: 'unique',
      },
    ],
    findings: [
      {
        code: 'CITATION_INCOMPLETE',
        severity: 'critical',
        title: '部分原子事实缺少有效引用',
        detail: '1 条原子事实的引用无法回到非空证据片段。',
        claim_ids: ['claim_skill_langgraph'],
        raw_posting_ids: [],
      },
      {
        code: 'PUBLISHED_AT_UNKNOWN',
        severity: 'warning',
        title: '存在发布时间未知的来源文档',
        detail: '无法依据发布时间判断 1 份文档的时效。',
        claim_ids: [],
        raw_posting_ids: ['raw_job_001_copy'],
      },
      {
        code: 'NEAR_DUPLICATE_DOCUMENTS',
        severity: 'warning',
        title: '存在近重复或疑似转载文档',
        detail: '近重复只表示文本重复风险，不能自动认定抄袭。',
        claim_ids: [],
        raw_posting_ids: ['raw_job_001', 'raw_job_001_copy'],
      },
      {
        code: 'SEMANTIC_VERIFICATION_NOT_ASSESSED',
        severity: 'info',
        title: '语义事实核验尚未评估',
        detail: '引用存在不表示引用内容足以支持原子事实，也不表示事实正确。',
        claim_ids: [],
        raw_posting_ids: [],
      },
    ],
    policy: {
      policy_version: 'evidence-quality-pilot/1.0',
      near_duplicate_threshold: 0.82,
      shingle_size: 5,
      max_documents: 200,
      max_comparison_characters: 20000,
      comparison_text_truncated_document_count: 0,
      comparison_truncated: false,
      freshness_fresh_days: 90,
      freshness_stale_days: 365,
      reliable_min_independent_sources: 2,
      reliable_trust_levels: ['medium', 'high'],
      non_penalized_cleaning_warnings: ['html_markup_removed', 'markitdown_conversion'],
      score_interpretation: 'overall_score 是可解释的策略质量分，不是真值概率或正确率。',
      noise_interpretation: '清洗分只依据可识别 warning、重复片段与清洗结果缺失，不代表原文质量真值。',
      trust_level_interpretation: 'trust_level 是工作区配置的治理输入，不代表来源事实已经核验；仅低可信来源不能得到 reliable。',
      missing_cleaning_result_interpretation: '缺少 cleaning_result 会按未评估风险处理，不会被当作零噪声。',
      duplication_interpretation: '近重复仅表示重复、近重复或疑似转载；系统不会据此自动断言抄袭。',
      threshold_interpretation: '近重复使用完整字符 shingle Jaccard；哈希桶只做不会漏检的交集上界短路，不参与最终判定。阈值是 ARTIFEX pilot 配置，不是跨场景通用标准、抄袭结论或已校准真值阈值。',
    },
  }],
])
const skills = [...skillExample.data.items]
const resumeSkillCandidates = resumeSkillCandidateExample.data.items.map((item) => ({ ...item }))
const imports = [...importExample.data.items].map((task) => ({
  ...task,
  deleted_at: null,
}))
const importItemsByTask = new Map(
  imports.map((task, index) => [
    task.task_id,
    index === 0
      ? importItemExample.data.items.map((item) => ({
          ...item,
          status: task.status === 'pending' ? 'accepted' : item.status,
          error_code: task.status === 'pending' ? null : item.error_code,
          error_message: task.status === 'pending' ? null : item.error_message,
          updated_at: task.updated_at,
        }))
      : [],
  ]),
)
const importTaskSummaryView = (task) => ({
  ...task,
  pending_count: (importItemsByTask.get(task.task_id) ?? []).filter(
    (item) => item.status === 'pending_review' || item.status === 'accepted',
  ).length,
})
const isCancellableImportTask = (task) => (
  ['pending', 'running'].includes(task.status) && (
    (task.origin === 'manual' && task.review_status === 'not_required') ||
    (
      task.origin === 'discovery' &&
      ['preparing', 'approved'].includes(task.review_status)
    )
  )
)
const cancelPreviewImportTask = (task) => {
  const timestamp = now()
  task.status = 'cancelled'
  task.progress = 1
  task.message = '导入任务已取消，未处理的岗位不会继续导入'
  task.updated_at = timestamp
  const items = importItemsByTask.get(task.task_id) ?? []
  for (const item of items) {
    if (!['pending_review', 'accepted', 'processing'].includes(item.status)) continue
    Object.assign(item, {
      status: 'rejected',
      error_code: 'IMPORT_TASK_CANCELLED',
      error_message: '导入任务已取消，岗位未导入',
      updated_at: timestamp,
    })
  }
}
const discoveryPreviewTask = {
  task_id: 'task_import_discovery_review_preview',
  source_id: importExample.data.items[0]?.source_id ?? 'src_job_board_001',
  task_type: 'import_job_postings',
  status: 'pending',
  progress: 0,
  origin: 'discovery',
  review_status: 'pending',
  discovery_run_id: 'crawl_discovery_review_preview',
  discovery_run_count: 2,
  reviewed_by_actor_id: null,
  reviewed_at: null,
  accepted_count: 0,
  rejected_count: 0,
  processed_count: 0,
  failed_count: 0,
  message: '该数据源共汇总 3 条岗位发现结果（2 次运行），等待人工确认；默认导入 0 条',
  created_at: '2026-08-24T03:00:00Z',
  updated_at: '2026-08-24T03:00:00Z',
  deleted_at: null,
}
imports.push(discoveryPreviewTask)
const findVisibleImportTask = (taskId) => imports.find(
  (task) => task.task_id === taskId && task.deleted_at === null,
)
importItemsByTask.set(discoveryPreviewTask.task_id, [
  {
    item_id: 9101,
    raw_posting_id: null,
    candidate_id: 'candidate_preview_1',
    external_id: 'preview:external:1',
    title: 'AI 平台工程师',
    location: '上海',
    source_url: 'https://jobs.example.com/preview/1',
    published_at: '2026-08-23T00:00:00Z',
    status: 'pending_review',
    error_code: null,
    error_message: null,
    created_at: discoveryPreviewTask.created_at,
    updated_at: discoveryPreviewTask.updated_at,
    quality_scores: null,
  },
  {
    item_id: 9102,
    raw_posting_id: null,
    candidate_id: 'candidate_preview_2',
    external_id: 'preview:external:2',
    title: '数据基础设施工程师',
    location: '深圳',
    source_url: 'https://jobs.example.com/preview/2',
    published_at: null,
    status: 'pending_review',
    error_code: null,
    error_message: null,
    created_at: discoveryPreviewTask.created_at,
    updated_at: discoveryPreviewTask.updated_at,
    quality_scores: null,
  },
  {
    item_id: 9103,
    raw_posting_id: null,
    candidate_id: 'candidate_preview_3',
    external_id: 'preview:external:3',
    title: '智能体应用工程师',
    location: '北京',
    source_url: 'https://jobs.example.com/preview/3',
    published_at: '2026-08-22T00:00:00Z',
    status: 'pending_review',
    error_code: null,
    error_message: null,
    created_at: discoveryPreviewTask.created_at,
    updated_at: discoveryPreviewTask.updated_at,
    quality_scores: null,
  },
])
const reviews = [...reviewExample.data.items]
const audits = [...auditExample.data.items]
const graphSnapshots = new Map()
const resumes = new Map()
const matches = new Map()
const recommendations = new Map()
const recommendationIdByMatch = new Map()
const learningPaths = new Map()
const learningPathIdByMatch = new Map()

const reviewTransitions = {
  draft: { submit: 'needs_review' },
  needs_review: {
    approve: 'approved',
    reject: 'rejected',
    withdraw: 'draft',
  },
  approved: { publish: 'published', withdraw: 'draft' },
  rejected: { submit: 'needs_review' },
  published: { archive: 'archived' },
  archived: {},
}
const reviewActions = new Set([
  'submit',
  'approve',
  'reject',
  'withdraw',
  'publish',
  'archive',
])
const reviewStatuses = new Set(Object.keys(reviewTransitions))
const reviewRequestFields = new Set(['action', 'expected_status', 'note'])
const recommendationRequestFields = new Set([
  'match_id',
  'target_job_id',
  'max_items',
])
const learningPathRequestFields = new Set([
  'match_id',
  'target_job_id',
])
const reviewRoles = new Set(['owner', 'admin', 'reviewer'])
// Mirrors the SkillCategory schema in contracts/api/openapi.yaml.
const skillCategories = new Set([
  'software_development', 'data_ai', 'digital_tools', 'infrastructure_network',
  'cybersecurity_privacy', 'hardware_automation', 'science_engineering',
  'quantitative_methods', 'business_finance', 'sales_marketing',
  'operations_supply_chain', 'service_customer', 'law_policy_compliance',
  'quality_safety', 'domain_knowledge', 'design_creative', 'education_training',
  'language_communication', 'interpersonal', 'management_leadership',
  'physical_practical',
])
const reviewEditRoles = new Set(['owner', 'admin', 'data_manager'])
const resumeWorkbenchSnapshotLimit = 500
const maxResumeUploadFiles = 50
const maxResumeFileSizeBytes = 10 * 1024 * 1024
const resumeSettleMs = Math.max(
  1,
  Number(process.env.ARTIFEX_PREVIEW_RESUME_SETTLE_MS ?? '250') || 250,
)
const resumeQueueStatuses = new Set(['parsing', 'confirmed', 'failed'])
const maxDocxArchiveEntries = 2048
const maxDocxMemberBytes = 32 * 1024 * 1024
const maxDocxUncompressedBytes = 64 * 1024 * 1024
const maxDocxCompressionRatio = 200
const docxCompressionRatioMinBytes = 1024 * 1024
const analysisRoles = new Set([
  'owner',
  'admin',
  'data_manager',
  'reviewer',
  'analyst',
])
const loginRequestFields = new Set(['email', 'password'])
const invitationRequestFields = new Set(['token', 'password', 'display_name'])
const organizationRequestFields = new Set(['organization_name', 'workspace_name'])
const bootstrapRequestFields = new Set([
  'email',
  'password',
  'display_name',
  'organization_name',
  'workspace_name',
])
const emailPattern = /^[^\s@]+@[^\s@]+\.[^\s@]+$/u

let sequence = 1
function nextId(prefix) {
  sequence += 1
  return `${prefix}_preview_${sequence}`
}

const sessionCookieName = 'artifex_session'
const csrfCookieName = 'artifex_csrf'
const previewAuthMethods = [
  { id: 'password', type: 'local', display_name: '密码登录' },
  { id: 'feishu', type: 'sso', display_name: '飞书' },
  { id: 'dingtalk', type: 'sso', display_name: '钉钉' },
  { id: 'wechat', type: 'sso', display_name: '微信' },
]
const previewSSOProviders = {
  feishu: {
    display_name: '飞书',
    authorization_host: 'accounts.feishu.cn',
  },
  dingtalk: {
    display_name: '钉钉',
    authorization_host: 'login.dingtalk.com',
  },
  wechat: {
    display_name: '微信',
    authorization_host: 'open.weixin.qq.com',
  },
}
const loginWindowMs = Number(process.env.ARTIFEX_PREVIEW_LOGIN_WINDOW_MS ?? 5 * 60 * 1000)
const loginLockoutMs = Number(process.env.ARTIFEX_PREVIEW_LOGIN_LOCKOUT_MS ?? 15 * 60 * 1000)
const loginFailuresByAccount = new Map()
const loginFailuresByIp = new Map()
const sessions = new Map()
const usersById = new Map()
const usersByEmail = new Map()
const ssoIdentitiesByUser = new Map()
const invitations = new Map([
  [
    'preview-invitation-token-0000000001',
    {
      invitation_id: 'inv_preview_seed_1',
      email: 'invited.preview@example.com',
      role: 'reviewer',
      workspace: {
        organization_id: 'org_preview',
        organization_name: 'ARTIFEX Preview',
        workspace_id: 'ws_preview_primary',
        workspace_name: '岗位研究',
      },
      invited_by_user_id: 'usr_preview_owner',
      expires_at: new Date(Date.now() + 24 * 60 * 60 * 1000).toISOString(),
      accepted: false,
      revoked_at: null,
      send_count: 1,
      last_sent_at: new Date(Date.now() - 2 * 60 * 60 * 1000).toISOString(),
      created_at: new Date(Date.now() - 2 * 60 * 60 * 1000).toISOString(),
    },
  ],
  [
    'preview-accepted-invitation-token-0000001',
    {
      // 和成员列表里的预览审核员对应，方便看板同时验收「已加入」终态。
      invitation_id: 'inv_preview_seed_accepted',
      email: 'reviewer@example.com',
      role: 'reviewer',
      workspace: {
        organization_id: 'org_preview',
        organization_name: 'ARTIFEX Preview',
        workspace_id: 'ws_preview_primary',
        workspace_name: '岗位研究',
      },
      invited_by_user_id: 'usr_preview_owner',
      expires_at: new Date(Date.now() + 4 * 24 * 60 * 60 * 1000).toISOString(),
      accepted: true,
      revoked_at: null,
      send_count: 1,
      last_sent_at: new Date(Date.now() - 3 * 24 * 60 * 60 * 1000).toISOString(),
      created_at: new Date(Date.now() - 4 * 24 * 60 * 60 * 1000).toISOString(),
    },
  ],
  [
    'preview-expired-invitation-token-00000001',
    {
      // 看板要能展示「反复催了三次还是没人接，然后过期了」这条失败路径。
      invitation_id: 'inv_preview_seed_2',
      email: 'stale.preview@example.com',
      role: 'viewer',
      workspace: {
        organization_id: 'org_preview',
        organization_name: 'ARTIFEX Preview',
        workspace_id: 'ws_preview_primary',
        workspace_name: '岗位研究',
      },
      invited_by_user_id: 'usr_preview_owner',
      expires_at: new Date(Date.now() - 24 * 60 * 60 * 1000).toISOString(),
      accepted: false,
      revoked_at: null,
      send_count: 3,
      last_sent_at: new Date(Date.now() - 8 * 24 * 60 * 60 * 1000).toISOString(),
      created_at: new Date(Date.now() - 10 * 24 * 60 * 60 * 1000).toISOString(),
    },
  ],
  [
    'preview-existing-owner-invitation-token-0001',
    {
      invitation_id: 'inv_preview_seed_3',
      email: 'owner@example.com',
      role: 'analyst',
      workspace: {
        organization_id: 'org_preview_invited',
        organization_name: '邀请验收组织',
        workspace_id: 'ws_preview_invited',
        workspace_name: '邀请验证区',
      },
      invited_by_user_id: 'usr_preview_owner',
      expires_at: new Date(Date.now() + 24 * 60 * 60 * 1000).toISOString(),
      accepted: false,
      revoked_at: null,
      send_count: 1,
      last_sent_at: new Date(Date.now() - 60 * 60 * 1000).toISOString(),
      created_at: new Date(Date.now() - 60 * 60 * 1000).toISOString(),
    },
  ],
])

// Workspace governance state: the settings page reads and mutates these.
const workspaceRecords = new Map([
  ['ws_preview_primary', {
    workspace_id: 'ws_preview_primary',
    organization_id: 'org_preview',
    name: '岗位研究',
    slug: 'job-research',
    reviewer_can_run_agent: false,
  }],
  ['ws_preview_sandbox', {
    workspace_id: 'ws_preview_sandbox',
    organization_id: 'org_preview',
    name: '沙盒工作区',
    slug: 'sandbox',
    reviewer_can_run_agent: false,
  }],
  ['ws_preview_invited', {
    workspace_id: 'ws_preview_invited',
    organization_id: 'org_preview_invited',
    name: '邀请验证区',
    slug: 'invited',
    reviewer_can_run_agent: false,
  }],
  ['ws_preview_bootstrap', {
    workspace_id: 'ws_preview_bootstrap',
    organization_id: 'org_preview_bootstrap',
    name: '初始化工作区',
    slug: 'bootstrap',
    reviewer_can_run_agent: false,
  }],
])
const workspaceCreationIdempotency = new Map()
const workspaceApiKeys = new Map()
// 一码多用的加入链接。真服务端只存哈希，这里存明文是为了 preview 能用同一条码走通
// 「创建 → 分发 → 加入」；对外仍然只在创建与轮换时回明文。
const workspaceInviteLinks = new Map([
  [
    'ilk_preview_seed_1',
    {
      // 有一条种子码，/join 才能在不先登录建码的情况下被打开验收。
      invite_link_id: 'ilk_preview_seed_1',
      workspace_id: 'ws_preview_primary',
      label: '2026 秋招宣讲会',
      code: 'il_preview_seed_00000000000000000000000000',
      role: 'viewer',
      max_uses: 30,
      used_count: 7,
      expires_at: new Date(Date.now() + 14 * 24 * 60 * 60 * 1000).toISOString(),
      revoked_at: null,
      last_used_at: new Date(Date.now() - 3 * 60 * 60 * 1000).toISOString(),
      created_by_user_id: 'usr_preview_owner',
      created_at: new Date(Date.now() - 5 * 24 * 60 * 60 * 1000).toISOString(),
    },
  ],
])
const memberRequestFields = new Set(['email', 'role'])
const batchInviteRequestFields = new Set(['emails', 'role'])
const inviteLinkRequestFields = new Set(['label', 'role', 'max_uses', 'expires_at'])
const inviteLinkPreviewRequestFields = new Set(['code'])
const inviteLinkJoinRequestFields = new Set(['code', 'email', 'password', 'display_name'])
const apiKeyRequestFields = new Set(['name', 'role', 'expires_at'])
const workspaceUpdateFields = new Set(['name', 'reviewer_can_run_agent'])
const assignableRoles = new Set(['admin', 'data_manager', 'reviewer', 'analyst', 'viewer'])
const apiKeyRoleValues = new Set(['data_manager', 'reviewer', 'analyst', 'viewer'])
const inviteLinkRoleValues = new Set(['data_manager', 'reviewer', 'analyst', 'viewer'])
const INVITE_BATCH_MAX_EMAILS = 50
const memberManageRoles = new Set(['owner', 'admin'])

/** Mirrors invitation_status() in backend/src/artifex/identity/workspaces.py. */
function invitationStatus(invitation) {
  if (invitation.accepted) return 'accepted'
  if (invitation.revoked_at) return 'revoked'
  if (Date.parse(invitation.expires_at) <= Date.now()) return 'expired'
  return 'pending'
}

/** Mirrors invite_link_status() in the same module. */
function inviteLinkStatus(link) {
  if (link.revoked_at) return 'revoked'
  if (link.expires_at && Date.parse(link.expires_at) <= Date.now()) return 'expired'
  if (link.max_uses !== null && link.used_count >= link.max_uses) return 'exhausted'
  return 'active'
}

function invitationSummary(invitation) {
  return {
    invitation_id: invitation.invitation_id,
    email: invitation.email,
    role: invitation.role,
    status: invitationStatus(invitation),
    send_count: invitation.send_count,
    invited_by_user_id: invitation.invited_by_user_id,
    expires_at: invitation.expires_at,
    last_sent_at: invitation.last_sent_at,
    created_at: invitation.created_at,
    accepted_at: invitation.accepted ? invitation.last_sent_at : null,
    revoked_at: invitation.revoked_at,
  }
}

function inviteLinkData(link, code) {
  const data = {
    invite_link_id: link.invite_link_id,
    label: link.label,
    code_prefix: link.code.slice(0, 16),
    role: link.role,
    status: inviteLinkStatus(link),
    max_uses: link.max_uses,
    used_count: link.used_count,
    expires_at: link.expires_at,
    revoked_at: link.revoked_at,
    last_used_at: link.last_used_at,
    created_by_user_id: link.created_by_user_id,
    created_at: link.created_at,
  }
  return code === undefined ? data : { ...data, code }
}

function findInvitation(workspaceId, invitationId) {
  for (const [token, invitation] of invitations) {
    if (
      invitation.workspace.workspace_id === workspaceId &&
      invitation.invitation_id === invitationId
    ) {
      return { token, invitation }
    }
  }
  return null
}

function issueInvitation({ email, role, workspace, invitedBy }) {
  const existing = [...invitations].find(
    ([, item]) =>
      item.workspace.workspace_id === workspace.workspace_id &&
      item.email.toLowerCase() === email.toLowerCase(),
  )
  // 邮箱在工作区内唯一：重发等于换一把令牌，旧的必须当场作废。
  if (existing) invitations.delete(existing[0])
  const token = nextId('invitation-token')
  const timestamp = now()
  invitations.set(token, {
    invitation_id: existing ? existing[1].invitation_id : nextId('inv'),
    email,
    role,
    workspace,
    invited_by_user_id: invitedBy,
    expires_at: new Date(Date.now() + 24 * 60 * 60 * 1000).toISOString(),
    accepted: false,
    revoked_at: null,
    send_count: existing ? existing[1].send_count + 1 : 1,
    last_sent_at: timestamp,
    created_at: existing ? existing[1].created_at : timestamp,
  })
  return { token, invitation: invitations.get(token) }
}
// Mirrors Permission.AGENT_RUN: reviewer is excluded unless the workspace opts in.
const agentRunRoles = new Set(['owner', 'admin', 'data_manager', 'analyst'])
const agentSessions = new Map()
const agentSessionConfigurations = new Map()
const agentRuns = new Map()
const agentActions = new Map()
const agentRunEvents = new Map()
const agentAnswerIdempotency = new Map()
const agentDecisionIdempotency = new Map()
const agentControlIdempotency = new Map()
const agentRunIdempotency = new Map()
const agentRunIdempotencySignatures = new Map()
// Session 内的消息（含结构化追问与回答），前端首屏和断线恢复都读它。
const agentSessionMessages = new Map()
// Workspace 级持久事件日志与游标；WebSocket 只是这份日志的实时下行通道。
const agentWorkspaceEvents = new Map()
const agentStreamSequences = new Map()
const agentStreamClients = new Set()
const AGENT_STREAM_SCHEMA_VERSION = 'artifex-agent-stream/1.0'
const AGENT_STREAM_HEARTBEAT_MS = 30000
const agentAutoplayEnabled = process.env.ARTIFEX_PREVIEW_AGENT_AUTOPLAY === '1'
const agentActionAutoplayEnabled = process.env.ARTIFEX_PREVIEW_AGENT_ACTIONS === '1'
const agentRunRequestFields = new Set([
  'workflow_name', 'workflow_version', 'purpose', 'mode', 'model',
  'reasoning_effort', 'approval_policy', 'user_message',
])
const agentConfigurationFields = new Set([
  'model', 'reasoning_effort', 'permission_mode', 'approval_policy',
])
const agentReasoningEfforts = new Set([
  'off', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max',
])
const agentPermissionModes = ['ask_me']
const agentApprovalPolicies = ['always_ask']
const agentAvailableModels = [
  {
    id: 'preview-agent-model',
    label: 'Preview Agent Model',
    supported_reasoning_efforts: [...agentReasoningEfforts],
  },
  {
    id: 'preview-agent-fast',
    label: 'Preview Agent Fast',
    supported_reasoning_efforts: ['off', 'minimal', 'low', 'medium'],
  },
]
const defaultAgentConfiguration = {
  model: 'preview-agent-model',
  reasoning_effort: 'medium',
  permission_mode: 'ask_me',
  approval_policy: 'always_ask',
}
const agentTerminalRunStatuses = new Set([
  'completed', 'failed', 'cancelled', 'manual_repair',
])
const defaultAgentBudget = {
  max_turns: 8,
  max_llm_requests: 12,
  max_tool_calls: 16,
  max_repeated_action: 2,
}

function canRunAgent(workspaceId, role) {
  if (agentRunRoles.has(role)) return true
  const record = workspaceRecords.get(workspaceId)
  return role === 'reviewer' && Boolean(record?.reviewer_can_run_agent)
}

function cloneAgentConfiguration(configuration) {
  return { ...configuration }
}

function agentConfigurationCapabilities() {
  return {
    default_configuration: cloneAgentConfiguration(defaultAgentConfiguration),
    available_models: agentAvailableModels.map((model) => ({
      ...model,
      supported_reasoning_efforts: [...model.supported_reasoning_efforts],
    })),
    permission_modes: [...agentPermissionModes],
    approval_policies: [...agentApprovalPolicies],
  }
}

function mergeAgentConfiguration(base, updates) {
  if (updates === null || typeof updates !== 'object' || Array.isArray(updates) ||
    Object.keys(updates).some((field) => !agentConfigurationFields.has(field))) {
    return { error: 'validation', message: '请求参数不合法' }
  }

  let modelId = base.model
  if (Object.hasOwn(updates, 'model')) {
    if (typeof updates.model !== 'string' || !updates.model.trim() ||
      updates.model.length > 300 ||
      !/^[A-Za-z0-9][A-Za-z0-9_.:/#-]*$/.test(updates.model.trim())) {
      return { error: 'validation', message: '请求参数不合法' }
    }
    modelId = updates.model.trim()
  }
  const model = agentAvailableModels.find((item) => item.id === modelId)
  if (!model) {
    return { error: 'conflict', message: `当前 Agent 不允许模型 ${modelId}` }
  }

  let reasoningEffort = base.reasoning_effort
  if (Object.hasOwn(updates, 'reasoning_effort')) {
    if (updates.reasoning_effort !== null &&
      (typeof updates.reasoning_effort !== 'string' ||
        !agentReasoningEfforts.has(updates.reasoning_effort))) {
      return { error: 'validation', message: '请求参数不合法' }
    }
    reasoningEffort = updates.reasoning_effort
  }
  if (reasoningEffort !== null &&
    !model.supported_reasoning_efforts.includes(reasoningEffort)) {
    return {
      error: 'conflict',
      message: `模型 ${modelId} 不支持思考强度 ${reasoningEffort}`,
    }
  }

  const permissionMode = Object.hasOwn(updates, 'permission_mode')
    ? updates.permission_mode
    : base.permission_mode
  if (permissionMode !== 'ask_me') {
    return { error: 'conflict', message: '当前 Agent 只允许 ask_me 权限模式' }
  }
  const approvalPolicy = Object.hasOwn(updates, 'approval_policy')
    ? updates.approval_policy
    : base.approval_policy
  if (approvalPolicy !== 'always_ask') {
    return { error: 'conflict', message: '当前 Agent 只允许 always_ask 审批策略' }
  }

  return {
    value: {
      model: modelId,
      reasoning_effort: reasoningEffort,
      permission_mode: permissionMode,
      approval_policy: approvalPolicy,
    },
  }
}

function agentSessionConfigurationState(session) {
  return agentSessionConfigurations.get(session.session_id) ?? {
    revision: 0,
    configuration: defaultAgentConfiguration,
    updated_at: session.updated_at,
  }
}

function agentSessionConfigurationResponse(session) {
  const state = agentSessionConfigurationState(session)
  return {
    session_id: session.session_id,
    revision: state.revision,
    configuration: cloneAgentConfiguration(state.configuration),
    ...agentConfigurationCapabilities(),
    updated_at: state.updated_at,
  }
}

function agentRunRequestSignature(sessionId, body) {
  return JSON.stringify({
    session_id: sessionId,
    workflow_name: body.workflow_name,
    workflow_version: body.workflow_version,
    purpose: body.purpose.trim(),
    mode: body.mode ?? 'ask_me',
    model: body.model ?? null,
    reasoning_effort: body.reasoning_effort ?? null,
    approval_policy: body.approval_policy ?? null,
    user_message: body.user_message.trim(),
  })
}

function agentRunIdempotencyScope(workspaceId, sessionId, actorId, idempotencyKey) {
  return JSON.stringify([workspaceId, sessionId, actorId, idempotencyKey])
}

function agentOperationIdempotencyScope(
  kind,
  workspaceId,
  targetId,
  actorId,
  idempotencyKey,
) {
  return JSON.stringify([kind, workspaceId, targetId, actorId, idempotencyKey])
}

function stableAgentDigest(value) {
  return createHash('sha256').update(JSON.stringify(value)).digest('hex')
}

function activeAgentRunForSession(sessionId) {
  return [...agentRuns.values()].find((run) =>
    run.session_id === sessionId && !agentTerminalRunStatuses.has(run.status))
}

function ownsAgentSession(session, workspaceId, actorId) {
  return Boolean(
    session &&
    session.workspace_id === workspaceId &&
    session.created_by_actor_id === actorId,
  )
}

function ownsAgentRun(run, workspaceId, actorId) {
  return Boolean(
    run &&
    run.workspace_id === workspaceId &&
    run.created_by_actor_id === actorId,
  )
}

function ownsAgentWorkspaceEvent(workspaceEvent, actorId) {
  const run = agentRuns.get(workspaceEvent.run_id)
  return Boolean(run && run.created_by_actor_id === actorId)
}

function agentRunSummary(run) {
  return {
    run_id: run.run_id,
    session_id: run.session_id,
    workflow_name: run.workflow_name,
    workflow_version: run.workflow_version,
    purpose: run.purpose,
    status: run.status,
    last_event_sequence: run.last_event_sequence,
    budget_usage: { ...run.budget_usage },
    terminal_reason: run.terminal_reason,
    error_code: run.error_code,
    started_at: run.status === 'queued' ? null : run.created_at,
    finished_at: agentTerminalRunStatuses.has(run.status) ? run.updated_at : null,
    created_at: run.created_at,
    updated_at: run.updated_at,
  }
}

function agentSessionSummary(session) {
  const runs = [...agentRuns.values()]
    .filter((run) => run.session_id === session.session_id)
    .sort((left, right) => right.created_at.localeCompare(left.created_at))
  return {
    session_id: session.session_id,
    workspace_id: session.workspace_id,
    created_by_actor_id: session.created_by_actor_id,
    title: session.title,
    run_count: runs.length,
    active_run_count: runs.filter((run) => !agentTerminalRunStatuses.has(run.status)).length,
    latest_run: runs[0] ? agentRunSummary(runs[0]) : null,
    created_at: session.created_at,
    updated_at: runs[0]?.updated_at ?? session.updated_at,
    pinned_at: session.pinned_at ?? null,
    archived_at: session.archived_at ?? null,
  }
}

function nextWorkspaceStreamSequence(workspaceId) {
  const next = (agentStreamSequences.get(workspaceId) ?? 0) + 1
  agentStreamSequences.set(workspaceId, next)
  return next
}

function appendAgentMessage(run, { role, messageType, content, pendingInputId = null }) {
  const messages = agentSessionMessages.get(run.session_id) ?? []
  const message = {
    message_id: nextId('msg'),
    session_id: run.session_id,
    run_id: run.run_id,
    sequence: messages.length + 1,
    role,
    message_type: messageType,
    content_schema_version: '1.0',
    content,
    pending_input_id: pendingInputId,
    created_at: now(),
  }
  agentSessionMessages.set(run.session_id, [...messages, message])
  return message
}

/**
 * Run 事件同时写入 Run 级序列和 Workspace 级 stream_sequence。前端只能从
 * stream_sequence 恢复，两者不可互相替代，因此这里必须一次写全，不能只发其中一条。
 */
function appendAgentEvent(runId, eventType, payload = {}, message = null) {
  const events = agentRunEvents.get(runId) ?? []
  const sequence = events.length + 1
  const run = agentRuns.get(runId)
  const createdAt = now()
  const streamSequence = run ? nextWorkspaceStreamSequence(run.workspace_id) : sequence
  const event = {
    event_id: nextId('evt'),
    run_id: runId,
    sequence,
    stream_sequence: streamSequence,
    event_type: eventType,
    payload,
    created_at: createdAt,
  }
  agentRunEvents.set(runId, [...events, event])
  if (!run) return event

  run.last_event_sequence = sequence
  run.revision += 1
  run.updated_at = createdAt
  const workspaceEvent = {
    event_id: event.event_id,
    stream_sequence: streamSequence,
    session_id: run.session_id,
    run_id: runId,
    run_sequence: sequence,
    event_type: eventType,
    run: {
      run_id: run.run_id,
      session_id: run.session_id,
      status: run.status,
      revision: run.revision,
      last_event_sequence: sequence,
    },
    message,
    payload,
    occurred_at: createdAt,
  }
  const log = agentWorkspaceEvents.get(run.workspace_id) ?? []
  agentWorkspaceEvents.set(run.workspace_id, [...log, workspaceEvent])
  broadcastAgentEvent(run.workspace_id, workspaceEvent)
  return event
}

/**
 * 预览用的运行推进。真实后端由 AgentWorker 驱动，这里用定时器模拟
 * queued -> running -> waiting_input -> (回答后) completed，
 * 让本地预览能走通结构化追问闭环；它不代表真实 LangGraph 已经执行。
 *
 * 默认关闭：契约测试需要 Run 停在它显式推进到的状态，定时器会让断言变成时序赛跑。
 * `npm run dev:mock` 会打开它，因为演示需要看到完整闭环。
 */
function scheduleAgentRunProgress(runId) {
  if (!agentAutoplayEnabled) return
  setTimeout(() => {
    const run = agentRuns.get(runId)
    if (!run || run.status !== 'queued') return
    run.status = 'running'
    appendAgentEvent(runId, 'run.started', {})

    setTimeout(() => {
      const current = agentRuns.get(runId)
      if (!current || current.status !== 'running') return
      const pendingInputId = nextId('pin')
      current.status = 'waiting_input'
      current.pending_input_id = pendingInputId
      current.pending_input_version = 1
      current.checkpoint_version = (current.checkpoint_version ?? 0) + 1
      const questions = [
        {
          question_id: 'scope',
          prompt: '这次任务要覆盖哪个岗位范围？',
          options: ['仅当前岗位', '同领域全部岗位'],
        },
        {
          question_id: 'evidence_threshold',
          prompt: '证据置信度下限是多少？留空表示不额外过滤。',
          options: [],
        },
      ]
      const message = appendAgentMessage(current, {
        role: 'assistant',
        messageType: 'input_request',
        content: {
          questions,
          pending_input_version: 1,
          checkpoint_version: current.checkpoint_version,
        },
        pendingInputId,
      })
      appendAgentEvent(runId, 'run.input_requested', {
        pending_input_id: pendingInputId,
        pending_input_version: 1,
        checkpoint_version: current.checkpoint_version,
      }, message)
    }, 1200)
  }, 600)
}

function completePreviewAgentRun(run, text = '预览运行已结束。本地预览不写入任何业务数据。') {
  if (!run || run.status !== 'running') return
  const summary = appendAgentMessage(run, {
    role: 'assistant',
    messageType: 'assistant_message',
    content: { text },
  })
  run.status = 'completed'
  run.terminal_reason = 'completed'
  appendAgentEvent(run.run_id, 'run.completed', {}, summary)
}

function schedulePreviewAgentAction(runId) {
  setTimeout(() => {
    const run = agentRuns.get(runId)
    if (!run || run.status !== 'running') return
    const actionId = nextId('agact')
    const createdAt = now()
    const safeSummary = {
      workspace: run.workspace_id,
      operation: '生成本地预览结果',
      writes_business_data: false,
    }
    const action = {
      action_id: actionId,
      run_id: run.run_id,
      invocation_id: nextId('aginv'),
      tool_name: 'preview.generate_summary',
      tool_version: '1',
      action_version: 1,
      action_digest: stableAgentDigest({ run_id: run.run_id, safeSummary }),
      input_digest: stableAgentDigest(safeSummary),
      risk_level: 2,
      status: 'waiting_decision',
      summary: safeSummary,
      current_decision_id: null,
      current_decision_source: null,
      current_decision_outcome: null,
      created_at: createdAt,
      updated_at: createdAt,
    }
    agentActions.set(actionId, action)
    run.status = 'waiting_decision'
    run.pending_action_id = actionId
    run.pending_action_version = action.action_version
    appendAgentEvent(run.run_id, 'run.action_requested', {
      action_id: actionId,
      action_version: action.action_version,
      tool_name: action.tool_name,
      tool_version: action.tool_version,
      risk_level: action.risk_level,
    })
  }, 600)
}

function encodeWebSocketFrame(payload) {
  const data = Buffer.from(payload, 'utf8')
  const length = data.length
  let header
  if (length < 126) {
    header = Buffer.from([0x81, length])
  } else if (length < 65536) {
    header = Buffer.alloc(4)
    header[0] = 0x81
    header[1] = 126
    header.writeUInt16BE(length, 2)
  } else {
    header = Buffer.alloc(10)
    header[0] = 0x81
    header[1] = 127
    header.writeBigUInt64BE(BigInt(length), 2)
  }
  return Buffer.concat([header, data])
}

function sendStreamFrame(client, frame) {
  if (client.socket.destroyed) return
  try {
    client.socket.write(encodeWebSocketFrame(JSON.stringify(frame)))
  } catch {
    agentStreamClients.delete(client)
  }
}

function broadcastAgentEvent(workspaceId, workspaceEvent) {
  for (const client of agentStreamClients) {
    if (client.workspaceId !== workspaceId ||
      !ownsAgentWorkspaceEvent(workspaceEvent, client.actorId)) continue
    sendStreamFrame(client, {
      type: 'agent.event',
      schema_version: AGENT_STREAM_SCHEMA_VERSION,
      event: workspaceEvent,
    })
  }
}

function workspaceEventHead(workspaceId) {
  return agentStreamSequences.get(workspaceId) ?? 0
}

function workspaceMembers(workspaceId) {
  const members = []
  for (const user of usersById.values()) {
    const access = user.workspaces?.find((item) => item.workspace_id === workspaceId)
    if (!access) continue
    members.push({
      user_id: user.user_id,
      email: user.email,
      display_name: user.display_name,
      role: access.role,
      joined_at: user.created_at ?? '2026-07-01T00:00:00Z',
    })
  }
  return members
}

function workspaceResponseData(record, role) {
  return {
    workspace_id: record.workspace_id,
    organization_id: record.organization_id,
    name: record.name,
    slug: record.slug,
    reviewer_can_run_agent: record.reviewer_can_run_agent,
    role: role ?? null,
  }
}

// 组织与工作区已拆分：新建 Organization 默认不带工作区，所以组织成员关系不能只从
// user.workspaces 推导；user.organizations 记录显式的组织级成员关系（创建者即 owner）。
function organizationAccessForUser(user, organizationId) {
  const explicit = (user.organizations ?? []).find(
    (membership) => membership.organization_id === organizationId,
  )
  const memberships = user.workspaces.filter(
    (workspace) => workspace.organization_id === organizationId,
  )
  if (!explicit && memberships.length === 0) return null
  const role = explicit?.role === 'owner' || memberships.some((workspace) => workspace.role === 'owner')
    ? 'owner'
    : explicit?.role === 'admin' || memberships.some((workspace) => workspace.role === 'admin')
      ? 'admin'
      : 'member'
  return {
    role,
    can_create_workspace: role === 'owner' || role === 'admin',
    organization_name: explicit?.organization_name ?? memberships[0].organization_name,
  }
}

function organizationListForUser(user) {
  const organizationIds = [
    ...new Set([
      ...(user.organizations ?? []).map((membership) => membership.organization_id),
      ...user.workspaces.map((workspace) => workspace.organization_id),
    ]),
  ]
  return organizationIds.map((organizationId) => {
    const access = organizationAccessForUser(user, organizationId)
    const workspaces = user.workspaces.flatMap((membership) => {
      if (membership.organization_id !== organizationId) return []
      const record = workspaceRecords.get(membership.workspace_id)
      return record ? [workspaceResponseData(record, membership.role)] : []
    })
    const name = access?.organization_name ?? organizationId
    return {
      organization_id: organizationId,
      name,
      slug: name.toLowerCase().replace(/[^a-z0-9]+/gu, '-').replace(/^-|-$/gu, '') || organizationId,
      role: access?.role ?? 'member',
      can_create_workspace: access?.can_create_workspace ?? false,
      workspaces,
    }
  })
}

function addPreviewUser(user) {
  usersById.set(user.user_id, user)
  if (user.email) usersByEmail.set(user.email.toLowerCase(), user)
  ssoIdentitiesByUser.set(
    user.user_id,
    new Map(
      user.sso_identities?.map((identity) => [identity.provider, identity]) ?? [],
    ),
  )
}

addPreviewUser({
  user_id: 'usr_preview_owner',
  email: 'owner@example.com',
  password: 'preview-owner-password',
  display_name: '预览管理员',
  bootstrap: false,
  bootstrap_consumed: false,
  workspaces: [
    {
      organization_id: 'org_preview',
      organization_name: 'ARTIFEX Preview',
      workspace_id: 'ws_preview_primary',
      workspace_name: '岗位研究',
      role: 'owner',
    },
    {
      organization_id: 'org_preview',
      organization_name: 'ARTIFEX Preview',
      workspace_id: 'ws_preview_sandbox',
      workspace_name: '验证沙箱',
      role: 'admin',
    },
  ],
  sso_identities: [
    {
      provider: 'feishu',
      display_name: '预览管理员',
      bound_at: new Date(Date.now() - 7 * 24 * 60 * 60 * 1000).toISOString(),
    },
  ],
})

addPreviewUser({
  user_id: 'usr_preview_bootstrap',
  email: 'bootstrap-owner@example.com',
  password: 'preview-bootstrap-password',
  display_name: 'Initial Owner',
  bootstrap: true,
  bootstrap_consumed: false,
  workspaces: [
    {
      organization_id: 'org_preview_bootstrap',
      organization_name: 'ARTIFEX',
      workspace_id: 'ws_preview_bootstrap',
      workspace_name: 'Default Workspace',
      role: 'owner',
    },
  ],
})

addPreviewUser({
  user_id: 'usr_preview_reviewer',
  email: 'reviewer@example.com',
  password: 'preview-reviewer-password',
  display_name: '预览审核员',
  bootstrap: false,
  bootstrap_consumed: false,
  workspaces: [
    {
      organization_id: 'org_preview',
      organization_name: 'ARTIFEX Preview',
      workspace_id: 'ws_preview_primary',
      workspace_name: '岗位研究',
      role: 'reviewer',
    },
  ],
})

addPreviewUser({
  user_id: 'usr_preview_data_manager',
  email: 'data-manager@example.com',
  password: 'preview-data-manager-password',
  display_name: '预览数据管理员',
  bootstrap: false,
  bootstrap_consumed: false,
  workspaces: [
    {
      organization_id: 'org_preview',
      organization_name: 'ARTIFEX Preview',
      workspace_id: 'ws_preview_primary',
      workspace_name: '岗位研究',
      role: 'data_manager',
    },
  ],
})

addPreviewUser({
  user_id: 'usr_preview_unassigned',
  email: 'unassigned@example.com',
  password: 'preview-unassigned-password',
  display_name: '待分配用户',
  bootstrap: false,
  bootstrap_consumed: false,
  workspaces: [],
})

function parseCookies(request) {
  return Object.fromEntries(
    String(request.headers.cookie ?? '')
      .split(';')
      .map((entry) => entry.trim())
      .filter(Boolean)
      .map((entry) => {
        const separator = entry.indexOf('=')
        return separator === -1
          ? [entry, '']
          : [entry.slice(0, separator), entry.slice(separator + 1)]
      }),
  )
}

function sessionCookie(token, expiresAt) {
  return `${sessionCookieName}=${token}; Path=/api/v1; HttpOnly; SameSite=Lax; Expires=${new Date(expiresAt).toUTCString()}`
}

function csrfCookie(token, expiresAt) {
  return `${csrfCookieName}=${token}; Path=/; SameSite=Lax; Expires=${new Date(expiresAt).toUTCString()}`
}

function expiredSessionCookie() {
  return `${sessionCookieName}=; Path=/api/v1; HttpOnly; SameSite=Lax; Max-Age=0`
}

function expiredCsrfCookie() {
  return `${csrfCookieName}=; Path=/; SameSite=Lax; Max-Age=0`
}

function issueSession(user, bootstrapRestricted = user.bootstrap) {
  const token = nextId('session')
  const session = {
    session_id: nextId('ses'),
    token,
    csrf_token: nextId('csrf'),
    user_id: user.user_id,
    bootstrap_restricted: bootstrapRestricted,
    expires_at: new Date(Date.now() + (bootstrapRestricted ? 15 * 60 * 1000 : 12 * 60 * 60 * 1000)).toISOString(),
    revoked: false,
  }
  sessions.set(token, session)
  return session
}

function sessionData(session, user) {
  return {
    user_id: user.user_id,
    email: user.email,
    display_name: user.display_name,
    csrf_token: session.csrf_token,
    expires_at: session.expires_at,
    requires_bootstrap_completion: session.bootstrap_restricted,
  }
}

function currentSession(request) {
  const token = parseCookies(request)[sessionCookieName]
  const session = token ? sessions.get(token) : null
  const user = session ? usersById.get(session.user_id) : null
  if (
    !session ||
    session.revoked ||
    Date.parse(session.expires_at) <= Date.now() ||
    !user
  ) {
    if (session) session.revoked = true
    return fail(401, 'HTTP_401', '需要登录', 'req_preview_unauthorized')
  }
  return { session, user }
}

function requireCsrf(request, session) {
  if (request.headers['x-csrf-token'] !== session.csrf_token) {
    return fail(403, 'HTTP_403', 'CSRF 令牌无效', 'req_preview_csrf')
  }
  return null
}

function authorizeBusinessRequest(request, method) {
  const identity = currentSession(request)
  if (identity.status) return identity
  if (identity.session.bootstrap_restricted) {
    return fail(403, 'HTTP_403', '首次登录必须先完成 owner 账号初始化', 'req_preview_bootstrap_restricted')
  }
  const workspaceId = request.headers['x-workspace-id']
  if (!workspaceId) {
    return fail(400, 'HTTP_400', '缺少 Workspace 标识', 'req_preview_workspace_required')
  }
  const workspace = identity.user.workspaces.find((item) => item.workspace_id === workspaceId)
  if (!workspace) {
    return fail(403, 'HTTP_403', '无权访问当前 Workspace', 'req_preview_workspace_forbidden')
  }
  if (!['GET', 'HEAD', 'OPTIONS', 'TRACE'].includes(method)) {
    const csrfError = requireCsrf(request, identity.session)
    if (csrfError) return csrfError
  }
  return { ...identity, workspace }
}

function reserveLoginBucket(buckets, key, threshold, timestamp) {
  const current = buckets.get(key)

  if (current?.locked_until > timestamp) {
    return { state: current, limited: true }
  }

  const state =
    !current || timestamp - current.window_started_at >= loginWindowMs
      ? { attempts: 0, window_started_at: timestamp, locked_until: 0 }
      : current

  state.attempts += 1
  if (state.attempts > threshold) {
    state.locked_until = timestamp + loginLockoutMs
  }
  buckets.set(key, state)
  return { state, limited: state.locked_until > timestamp }
}

function retryAfterSeconds(state, timestamp) {
  return Math.max(1, Math.ceil((state.locked_until - timestamp) / 1000))
}

function reserveLoginAttempt(request, email) {
  const timestamp = Date.now()
  const accountKey = email.toLowerCase()
  const ipKey = request.socket.remoteAddress ?? 'unknown'
  const account = reserveLoginBucket(
    loginFailuresByAccount,
    accountKey,
    5,
    timestamp,
  )
  const ip = reserveLoginBucket(loginFailuresByIp, ipKey, 30, timestamp)
  const limitedState = account.limited ? account.state : ip.limited ? ip.state : null

  return {
    accountKey,
    ipKey,
    error: limitedState
      ? fail(
          429,
          'HTTP_429',
          '登录尝试过于频繁，请稍后重试',
          'req_preview_login_limited',
          { 'Retry-After': String(retryAfterSeconds(limitedState, timestamp)) },
        )
      : null,
  }
}

function releaseSuccessfulLogin(reservation) {
  const ipState = loginFailuresByIp.get(reservation.ipKey)
  const timestamp = Date.now()

  // reserveLoginAttempt rejects active or newly-created IP locks before
  // credentials are checked. Keep that lock intact if this invariant is ever
  // violated instead of allowing a successful account to clear a shared lock.
  if (ipState?.locked_until > timestamp) return

  loginFailuresByAccount.delete(reservation.accountKey)
  if (!ipState) return

  // Undo only this request's optimistic IP reservation. Failures from other
  // accounts on the same address must continue to count toward the shared cap.
  const attempts = Math.max(0, ipState.attempts - 1)
  if (attempts === 0) {
    loginFailuresByIp.delete(reservation.ipKey)
  } else {
    loginFailuresByIp.set(reservation.ipKey, {
      ...ipState,
      attempts,
      locked_until: 0,
    })
  }
}

/*
 * 生态趋势热榜与证据原文。
 *
 * mock 此前完全没有 /ecosystem-trends/*，本地预览里「技术热点」永远是错误态，
 * 证据下钻自然也无从验证。这里给一份形状对齐 EcosystemTrendSnapshot 的最小快照，
 * 每个主题都带真实可查的 evidence_id。
 */
const ecosystemEvidenceSeeds = [
  {
    evidence_id: 'ecoev_preview_rag',
    source_type: 'tech_forum',
    source_role: 'practice',
    source_item_id: 'post_10231',
    url: 'https://example.com/posts/10231',
    canonical_url: 'https://example.com/posts/10231',
    title: '在生产环境把 RAG 检索延迟压到 200ms 的几个取舍',
    raw_text: '把召回从单路向量改成向量+BM25 混合之后，命中率上去了，但延迟也上去了。'
      + '最后靠的是把重排模型换成更小的交叉编码器，并把候选集从 100 降到 30。',
    published_at: '2026-08-24T09:12:00+08:00',
    collected_at: '2026-08-25T02:00:00+08:00',
    time_window: '2026-W34',
    rank: 3,
    metrics: { score: 412, comments: 87 },
    canonical_entity: 'RAG',
    entity_type: 'technique',
    tags: ['rag', 'retrieval', 'latency'],
    language: 'zh',
    source_weight: 0.82,
    content_digest: 'a1b2c3d4e5f60718293a4b5c6d7e8f900112233445566778899aabbccddeeff0',
  },
  {
    evidence_id: 'ecoev_preview_eval',
    source_type: 'release_notes',
    source_role: 'vendor',
    source_item_id: 'rel_884',
    url: 'https://example.com/releases/884',
    canonical_url: 'https://example.com/releases/884',
    title: '评测框架发布：确定性回放与失败样例导出',
    raw_text: '新版把评测运行改成确定性回放，同一份数据集与模型版本必然得到同一组指标；'
      + '失败样例可以按 case 导出，便于人工复核。',
    published_at: '2026-08-20T10:00:00+08:00',
    collected_at: '2026-08-21T02:00:00+08:00',
    time_window: '2026-W34',
    rank: 7,
    metrics: { score: 233 },
    canonical_entity: 'LLM Evaluation',
    entity_type: 'practice',
    tags: ['evaluation', 'reproducibility'],
    language: 'zh',
    source_weight: 0.74,
    content_digest: 'f0e1d2c3b4a5968778695a4b3c2d1e0fedcba98765432100112233445566778',
  },
]

const ecosystemEvidence = new Map(
  ecosystemEvidenceSeeds.map((item) => [item.evidence_id, item]),
)

function previewEcosystemTopic(seed, index) {
  const timestamp = now()
  return {
    topic_id: `ecotopic_preview_${index + 1}`,
    topic_name: seed.canonical_entity,
    capability_id: `cap_${seed.canonical_entity.toLowerCase().replace(/\s+/g, '_')}`,
    capability_name: seed.canonical_entity,
    lifecycle_state: index === 0 ? 'rising' : 'emerging',
    weekly_score: 0.82 - index * 0.11,
    monthly_score: 0.76 - index * 0.09,
    quarterly_score: 0.61 - index * 0.07,
    momentum: 0.34 - index * 0.08,
    confidence: 0.79 - index * 0.05,
    independent_event_count: 5 - index,
    source_count: 3,
    source_role_count: 2,
    practice_source_count: 1,
    entity_count: 1,
    evidence_ids: [seed.evidence_id],
    event_ids: [],
    source_types: [seed.source_type],
    source_roles: [seed.source_role],
    entities: [seed.canonical_entity],
    first_seen_at: timestamp,
    last_seen_at: timestamp,
    reason_codes: ['cross_source_confirmed'],
    robust_cross_source: index === 0,
    canonical_name: seed.canonical_entity,
    description: seed.title,
    topic_type: 'capability',
    parent_topic_id: null,
    aliases: [],
    ecosystems: ['LLM'],
    categories: ['ai'],
    concepts: seed.tags,
    use_cases: [],
    discovery_method: 'taxonomy_match',
    created_by: 'preview',
    score_breakdown: null,
    job_relevance: null,
  }
}

function previewEcosystemSnapshot() {
  const timestamp = now()
  const topics = ecosystemEvidenceSeeds.map(previewEcosystemTopic)
  return {
    scan_run_id: 'ecoscan_preview_1',
    status: 'succeeded',
    previous_scan_run_id: null,
    taxonomy_version: 'taxonomy/preview',
    source_policy_version: 'source-policy/preview',
    requested_sources: ['tech_forum', 'release_notes'],
    source_results: [],
    evidence_count: ecosystemEvidenceSeeds.length,
    matched_evidence_count: ecosystemEvidenceSeeds.length,
    novel_evidence_count: 1,
    ambiguous_evidence_count: 0,
    noise_evidence_count: 0,
    discovered_topic_count: 1,
    topic_count: topics.length,
    fetch_request_count: 2,
    web_request_count: 2,
    cache_hit_count: 0,
    llm_request_count: 1,
    llm_tokens: 1840,
    topic_modeling_error: null,
    duration_ms: 4200,
    stage_timings_ms: { fetch: 1800, match: 900, model: 1500 },
    started_at: timestamp,
    finished_at: timestamp,
    topics,
  }
}

/*
 * 评测集与评测运行。
 *
 * 数据集三条对齐赛题的三项准确率口径；`content_sha256` 是「同一份语料」的凭据，
 * 所以按内容算而不是随手编一个。运行不是立刻出结果——GET 时按已过去的时间结算，
 * 这样预览能真正走一遍「排队 → 运行中 → 终态」的轮询路径。
 */
const evaluationDatasetSeeds = [
  {
    dataset_id: 'evalset_jd_parsing_v1',
    dataset_name: 'JD 解析验收集',
    evaluation_type: 'jd_parsing',
    dataset_version: '2026.08.1',
    prediction_model_version: 'extraction/3.0.0',
    description: '冻结的 120 条岗位 JD 及其人工标注结果。',
    sample_count: 120,
    metrics: { accuracy: 0.934, field_accuracy: 0.921 },
    thresholds: { accuracy: 0.9, field_accuracy: 0.9 },
    primary_metric: 'accuracy',
  },
  {
    dataset_id: 'evalset_resume_extraction_v1',
    dataset_name: '简历提取验收集',
    evaluation_type: 'resume_extraction',
    dataset_version: '2026.08.1',
    prediction_model_version: 'resume-extraction/3.0.0',
    description: '冻结的 100 份简历及其技能项标注。',
    sample_count: 100,
    metrics: { accuracy: 0.912, skill_recall: 0.887 },
    thresholds: { accuracy: 0.9, skill_recall: 0.85 },
    primary_metric: 'accuracy',
  },
  {
    dataset_id: 'evalset_matching_v1',
    dataset_name: '人岗匹配验收集',
    evaluation_type: 'matching',
    dataset_version: '2026.08.1',
    prediction_model_version: 'evidence-grounded/2.2.0',
    description: '冻结的 100 个人岗对及其人工判定。',
    sample_count: 100,
    // 这一项刻意低于阈值：未达标分支和失败样例列表也需要能在预览里验到。
    metrics: { accuracy: 0.881, gap_precision: 0.902 },
    thresholds: { accuracy: 0.9, gap_precision: 0.9 },
    primary_metric: 'accuracy',
  },
]

const evaluationDatasets = evaluationDatasetSeeds.map((seed) => ({
  dataset_id: seed.dataset_id,
  dataset_name: seed.dataset_name,
  evaluation_type: seed.evaluation_type,
  dataset_version: seed.dataset_version,
  prediction_model_version: seed.prediction_model_version,
  description: seed.description,
  sample_count: seed.sample_count,
  status: 'ready',
  content_sha256: createHash('sha256').update(JSON.stringify(seed)).digest('hex'),
  created_at: now(),
}))

const evaluationRuns = new Map()
let evaluationRunSerial = 0

/** 结算前后都要能读；跑够 2.5 秒才落终态，让轮询有东西可轮。 */
const evaluationSettleMs = 2500

function createPreviewEvaluationRun(dataset, modelVersion) {
  evaluationRunSerial += 1
  const seed = evaluationDatasetSeeds.find((item) => item.dataset_id === dataset.dataset_id)
  const runId = `evalrun_preview_${evaluationRunSerial}`
  const startedAtMs = Date.now()
  const failures = seed.primary_metric && seed.metrics[seed.primary_metric] < seed.thresholds[seed.primary_metric]
    ? Array.from({ length: 6 }, (_unused, index) => ({
      failure_id: `${runId}_f${index + 1}`,
      run_id: runId,
      case_id: `case_${String(index + 1).padStart(3, '0')}`,
      input_summary: `${dataset.dataset_name} 第 ${index + 1} 条样本`,
      expected: { label: 'match', score_band: 'high' },
      actual: { label: 'partial', score_band: 'medium' },
      error_type: index % 2 === 0 ? 'label_mismatch' : 'score_band_mismatch',
      note: index === 0 ? '证据不足导致置信度下降' : null,
      created_at: now(),
    }))
    : []

  const run = {
    run_id: runId,
    evaluation_type: dataset.evaluation_type,
    dataset_id: dataset.dataset_id,
    model_version: modelVersion || dataset.prediction_model_version,
    status: 'running',
    metrics: {},
    thresholds: seed.thresholds,
    primary_metric: seed.primary_metric,
    metric_policy_version: 'metric-policy/1.0',
    sample_count: dataset.sample_count,
    passed: null,
    error_message: null,
    failed_cases_url: `/api/v1/evaluation/runs/${runId}/failures`,
    started_at: now(),
    finished_at: null,
    created_at: now(),
    failures,
    startedAtMs,
    finalMetrics: seed.metrics,
  }
  evaluationRuns.set(runId, run)
  return run
}

function settlePreviewEvaluationRun(run) {
  if (run.status === 'running' && Date.now() - run.startedAtMs >= evaluationSettleMs) {
    run.status = 'succeeded'
    run.metrics = run.finalMetrics
    run.finished_at = now()
    run.passed = Object.entries(run.thresholds)
      .every(([metric, threshold]) => (run.metrics[metric] ?? 0) >= threshold)
  }
  const { failures: _failures, startedAtMs: _startedAtMs, finalMetrics: _finalMetrics, ...visible } = run
  return visible
}

/*
 * 验收回归评测（XH-202621）。评测页三个按钮各派一次运行：真调生产抽取器跑冻结金标，
 * 再用冻结语义评分器判分。mock 里按时间推进「排队 → 逐条进度 → 终态」，样本数与
 * 模型都照请求记录；其中「人岗匹配」的成绩刻意低于阈值，好让未达标分支在预览里也能验到。
 */
const acceptanceDataset = {
  dataset_id: 'xh-202621-acceptance-v1',
  dataset_version: '1.0.3',
  data_nature: 'deterministic_synthetic_anonymized',
  policy_version: 'xh-202621-semantic-acceptance/1.3.0',
  sample_limits: [10, 20, 50],
  limitations: [
    '合成数据不能单独证明真实市场业务准确率达到90%',
    '正式自动成绩必须在预测锁定后使用冻结机器oracle复算并声明其代理边界',
    'semantic_equivalent_predictions 仅验证评分器容忍同义表述，不是模型成绩',
  ],
  role_graph_gate: 'required',
  role_graph_passed: true,
  role_graph_case_count: 2,
  role_graph_failures: [],
}
// 与后端一致：JD 解析走 acceptance_jd 场景，简历解析 / 人岗匹配共用 acceptance_resume；
// 可选模型限该场景 profile 同一 provider 的已启用模型，id 是上游 modelID。
const acceptanceModelsByScenario = {
  acceptance_jd: {
    default_model: 'kimi-k2.7-code',
    provider_id: 'kimi',
    models: [
      { id: 'kimi-k2.7-code', label: 'Kimi K2.7 Code' },
      { id: 'kimi-k3', label: 'Kimi K3' },
    ],
  },
  acceptance_resume: {
    default_model: 'mimo-v2.5',
    provider_id: 'mimo',
    models: [
      { id: 'mimo-v2.5', label: 'MiMo v2.5' },
    ],
  },
}

function acceptanceModelsFor(seed) {
  return acceptanceModelsByScenario[seed.profile_scenario]
}
const acceptancePhaseSeeds = [
  {
    phase: 'jd',
    label: 'JD 解析',
    description: '调用生产 JD 抽取器逐条解析冻结的岗位描述，再用冻结语义评分器判分。',
    total_cases: 120,
    metric_name: 'jd_semantic_accuracy',
    threshold: 0.9,
    dataset_id: acceptanceDataset.dataset_id,
    dataset_version: acceptanceDataset.dataset_version,
    profile_scenario: 'acceptance_jd',
    finalValue: 0.934,
    secondary: { required_skill_micro_f1: 0.958 },
    components: { normalized_title: 0.98, required_skills: 0.93, responsibilities: 0.91 },
  },
  {
    phase: 'resume',
    label: '简历解析',
    description: '调用生产简历抽取器逐条解析冻结的简历文本，再用冻结语义评分器判分。',
    total_cases: 100,
    metric_name: 'resume_semantic_accuracy',
    threshold: 0.9,
    dataset_id: 'resume-smoke-v2',
    dataset_version: '1.0.0',
    profile_scenario: 'acceptance_resume',
    finalValue: 0.912,
    secondary: { skill_micro_f1: 0.902 },
    components: { skills: 0.9, education: 0.97, work_experience_years: 0.88 },
  },
  {
    phase: 'matching',
    label: '人岗匹配',
    description: '先用生产简历抽取器解析样本关联的简历，再按显式技能锚点命中数确定性分档；匹配判定本身不调用模型。',
    total_cases: 100,
    metric_name: 'matching_accuracy',
    threshold: 0.9,
    dataset_id: acceptanceDataset.dataset_id,
    dataset_version: acceptanceDataset.dataset_version,
    profile_scenario: 'acceptance_resume',
    finalValue: 0.881,
    secondary: { macro_f1: 0.86 },
    components: { match_level: 0.88, matched_skills: 0.93, missing_skills: 0.9 },
  },
]
const acceptanceRuns = new Map()
let acceptanceRunSerial = 0
/** 排队 1 秒后开始，之后每条样本 150 毫秒，让进度条真能看到在走。 */
const acceptanceQueueMs = 1000
const acceptanceCaseMs = 150

function acceptancePhaseSeed(phase) {
  return acceptancePhaseSeeds.find((item) => item.phase === phase) ?? null
}

function createPreviewAcceptanceRun(seed, sampleLimit, model, options = {}) {
  acceptanceRunSerial += 1
  const runId = `eval_acc_preview_${acceptanceRunSerial}`
  const caseCount = sampleLimit === null ? seed.total_cases : Math.min(sampleLimit, seed.total_cases)
  const progress = seed.phase === 'matching'
    ? [
      { phase: 'resume', finished: 0, total: caseCount, succeeded: 0, failed: 0 },
      { phase: 'matching', finished: 0, total: caseCount, succeeded: 0, failed: 0 },
    ]
    : [{ phase: seed.phase, finished: 0, total: caseCount, succeeded: 0, failed: 0 }]
  const createdAtMs = options.createdAtMs ?? Date.now()
  const effectiveModel = model ?? acceptanceModelsFor(seed).default_model
  const run = {
    run_id: runId,
    phase: seed.phase,
    status: 'pending',
    sample_limit: sampleLimit,
    is_sampled: sampleLimit !== null && sampleLimit < seed.total_cases,
    total_cases: progress.reduce((sum, item) => sum + item.total, 0),
    completed_cases: 0,
    failed_cases: 0,
    progress,
    profile_scenario: seed.profile_scenario,
    requested_model: model,
    effective_model: effectiveModel,
    dataset_id: seed.dataset_id ?? acceptanceDataset.dataset_id,
    dataset_version: seed.dataset_version ?? acceptanceDataset.dataset_version,
    taxonomy_sha256: createHash('sha256').update('taxonomy').digest('hex'),
    primary_metric: seed.metric_name,
    metric_policy_version: acceptanceDataset.policy_version,
    metrics: {},
    thresholds: { [seed.metric_name]: seed.threshold },
    passed: null,
    error_message: null,
    attempt_count: 0,
    requested_by: 'user_preview_owner',
    started_at: null,
    finished_at: null,
    created_at: new Date(createdAtMs).toISOString(),
    updated_at: new Date(createdAtMs).toISOString(),
    createdAtMs,
    seed,
    caseCount,
    effectiveModel,
  }
  acceptanceRuns.set(runId, run)
  return run
}

function settlePreviewAcceptanceRun(run, nowMs = Date.now()) {
  if (run.status === 'succeeded' || run.status === 'failed') return run
  const elapsed = nowMs - run.createdAtMs
  if (elapsed < acceptanceQueueMs) return run
  const startedAtMs = run.createdAtMs + acceptanceQueueMs
  run.status = 'running'
  run.attempt_count = 1
  run.started_at = run.started_at ?? new Date(startedAtMs).toISOString()
  const finishedCases = Math.min(
    run.total_cases,
    Math.floor((nowMs - startedAtMs) / acceptanceCaseMs),
  )
  let remaining = finishedCases
  for (const item of run.progress) {
    item.finished = Math.min(item.total, remaining)
    // 每 25 条挂一条，让「失败样例」和推理错误在预览里也有东西看。
    item.failed = Math.floor(item.finished / 25)
    item.succeeded = item.finished - item.failed
    remaining -= item.finished
  }
  run.completed_cases = run.progress.reduce((sum, item) => sum + item.finished, 0)
  run.failed_cases = run.progress.reduce((sum, item) => sum + item.failed, 0)
  run.updated_at = new Date(nowMs).toISOString()
  if (run.completed_cases >= run.total_cases) {
    const seed = run.seed
    run.status = 'succeeded'
    run.metrics = { [seed.metric_name]: seed.finalValue, ...seed.secondary }
    run.passed = seed.finalValue >= seed.threshold
    run.finished_at = new Date(startedAtMs + run.total_cases * acceptanceCaseMs).toISOString()
  }
  return run
}

function previewAcceptanceRunView(run) {
  const { createdAtMs: _createdAtMs, seed: _seed, caseCount: _caseCount, effectiveModel: _effectiveModel, ...visible } = run
  return { ...visible, progress: run.progress.map((item) => ({ ...item })) }
}

function previewAcceptanceRunDetail(run) {
  const view = previewAcceptanceRunView(run)
  if (run.status !== 'succeeded') {
    return {
      ...view,
      report: null,
      failures: [],
      unmapped_diagnostics: [],
      prediction_sha256: {},
      llm_profile: { model: run.effectiveModel, provider_id: acceptanceModelsFor(run.seed).provider_id },
      limitations: [...acceptanceDataset.limitations],
    }
  }
  const seed = run.seed
  const failed = Math.max(1, Math.floor(run.caseCount * (1 - seed.finalValue)))
  const failures = Array.from({ length: failed }, (_unused, index) => {
    const caseId = `${seed.phase === 'jd' ? 'jd' : seed.phase === 'resume' ? 'resume' : 'match'}_${String(index + 3).padStart(3, '0')}`
    const inferenceFailed = index % 4 === 3
    return {
      case_id: caseId,
      score: inferenceFailed ? 0 : Number((0.55 + (index % 3) * 0.1).toFixed(2)),
      components: inferenceFailed ? {} : Object.fromEntries(
        Object.entries(seed.components).map(([name, value]) => [name, Number((value - 0.3).toFixed(2))]),
      ),
      missing_prediction: inferenceFailed,
      error_type: inferenceFailed ? 'APITimeoutError' : null,
      error: inferenceFailed ? '上游模型调用超时（预览假数据）' : null,
    }
  })
  return {
    ...view,
    report: {
      [seed.phase === 'matching' ? 'accuracy' : 'semantic_accuracy']: seed.finalValue,
      sample_count: run.caseCount,
      failure_count: failures.length,
      component_scores: { ...seed.components },
      failures,
      unmapped_count: 1,
      policy_version: acceptanceDataset.policy_version,
    },
    failures,
    unmapped_diagnostics: [
      {
        case_id: failures[0].case_id,
        metric: seed.phase,
        field: seed.phase === 'jd' ? 'required_skills' : 'skills',
        kind: 'skill',
        surface_form: '容器调度平台',
        normalized_form: '容器调度平台',
        status: 'automatic_unmapped_miss',
      },
    ],
    prediction_sha256: {
      [seed.phase]: createHash('sha256').update(run.run_id).digest('hex'),
    },
    llm_profile: {
      profile_id: `xh-202621-qwen-${seed.phase === 'jd' ? 'jd' : 'resume'}`,
      provider_id: acceptanceModelsFor(seed).provider_id,
      model: run.effectiveModel,
      temperature: 0,
    },
    limitations: [...acceptanceDataset.limitations],
  }
}

function previewAcceptanceCapabilities() {
  const active = new Map()
  for (const run of acceptanceRuns.values()) {
    settlePreviewAcceptanceRun(run)
    if ((run.status === 'pending' || run.status === 'running') && !active.has(run.phase)) {
      active.set(run.phase, run.run_id)
    }
  }
  return {
    dataset_available: true,
    dataset_id: acceptanceDataset.dataset_id,
    dataset_version: acceptanceDataset.dataset_version,
    data_nature: acceptanceDataset.data_nature,
    policy_version: acceptanceDataset.policy_version,
    sample_limits: [...acceptanceDataset.sample_limits],
    limitations: [...acceptanceDataset.limitations],
    role_graph_gate: acceptanceDataset.role_graph_gate,
    role_graph_passed: acceptanceDataset.role_graph_passed,
    role_graph_case_count: acceptanceDataset.role_graph_case_count,
    role_graph_failures: [...acceptanceDataset.role_graph_failures],
    unavailable_reason: null,
    phases: acceptancePhaseSeeds.map((seed) => ({
      phase: seed.phase,
      label: seed.label,
      description: seed.description,
      total_cases: seed.total_cases,
      metric_name: seed.metric_name,
      threshold: seed.threshold,
      profile_scenario: seed.profile_scenario,
      default_model: acceptanceModelsFor(seed).default_model,
      available_models: acceptanceModelsFor(seed).models.map((model) => ({ ...model })),
      active_run_id: active.get(seed.phase) ?? null,
      dataset_id: seed.dataset_id ?? acceptanceDataset.dataset_id,
      dataset_version: seed.dataset_version ?? acceptanceDataset.dataset_version,
    })),
  }
}

// 预置两条已结束的运行：一条全量 JD（达标），一条抽样人岗匹配（未达标），列表一进来就有东西。
createPreviewAcceptanceRun(acceptancePhaseSeed('jd'), null, null, {
  createdAtMs: Date.now() - 60 * 60 * 1000,
})
createPreviewAcceptanceRun(acceptancePhaseSeed('matching'), 20, 'mimo-v2.5', {
  createdAtMs: Date.now() - 30 * 60 * 1000,
})
for (const run of acceptanceRuns.values()) settlePreviewAcceptanceRun(run)

function pageData(items, requestUrl) {
  const page = Math.max(1, Number(requestUrl.searchParams.get('page') ?? '1'))
  const pageSize = Math.max(1, Math.min(100, Number(requestUrl.searchParams.get('page_size') ?? '20')))
  const start = (page - 1) * pageSize
  const visible = items.slice(start, start + pageSize)
  return { items: visible, page, page_size: pageSize, total: items.length, has_next: start + pageSize < items.length }
}

function previewResumeSucceeded(record, atMs = Date.now()) {
  return atMs >= record.ready_at_ms
}

function previewResumeCandidateName(fileName, profile) {
  const nameField = profile?.candidate_fields?.name
  const profileName = typeof nameField === 'string'
    ? nameField.trim()
    : nameField && typeof nameField === 'object'
      ? String(nameField.value ?? '').trim()
      : ''
  if (profileName) return profileName

  const baseName = fileName.replaceAll('\\', '/').split('/').pop() ?? ''
  const extensionOffset = baseName.lastIndexOf('.')
  let stem = (extensionOffset > 0 ? baseName.slice(0, extensionOffset) : baseName).trim()
  for (const suffix of ['_简历', '-简历', ' 简历', 'resume', 'Resume']) {
    if (stem.endsWith(suffix)) {
      stem = stem.slice(0, -suffix.length).replace(/[ _-]+$/u, '')
      break
    }
  }
  return stem || null
}

function previewResumeDetail(record, atMs = Date.now()) {
  const succeeded = previewResumeSucceeded(record, atMs)
  return {
    ...record.detail,
    parse_status: succeeded ? 'succeeded' : 'running',
    candidate_profile: succeeded ? record.candidate_profile : null,
    candidate_name: succeeded
      ? (record.candidate_name ?? previewResumeCandidateName(record.detail.file_name, record.candidate_profile))
      : null,
    warnings: succeeded ? record.warnings : [],
    latest_run: {
      ...record.detail.latest_run,
      parse_status: succeeded ? 'succeeded' : 'running',
      stage: succeeded ? 'completed' : 'llm_extraction',
      stage_label: succeeded ? '解析完成' : '正在提取结构化信息',
      progress: succeeded ? 1 : 0.56,
      completed_stages: succeeded
        ? ['queued', 'llm_extraction', 'completed']
        : ['queued'],
      stage_updated_at: succeeded ? record.ready_at : record.submitted_at,
      state_version: succeeded ? 2 : 1,
      attempt_count: 1,
      // The production service only marks a failed run as retryable. A run
      // that is still parsing cannot be manually retried yet.
      retryable: false,
      started_at: record.submitted_at,
      finished_at: succeeded ? record.ready_at : null,
      latency_ms: succeeded ? 4200 : null,
      review_status: succeeded ? 'confirmed' : 'pending',
      review_revision: succeeded ? 1 : 0,
    },
    review_status: succeeded ? 'confirmed' : 'pending',
    review_revision: succeeded ? 1 : 0,
    confirmation_source: succeeded ? 'auto' : null,
    pending_count: succeeded ? 0 : null,
  }
}

function ensurePreviewResumeVersions(record) {
  if (Array.isArray(record.versions) && record.versions.length > 0) return record.versions
  const snapshot = previewResumeDetail(record, Math.max(Date.now(), record.ready_at_ms))
  const initial = {
    parse_run_id: record.parse_run_id,
    run_no: 1,
    parse_status: 'succeeded',
    created_at: record.submitted_at,
    finished_at: record.ready_at,
    overall_confidence: snapshot.candidate_profile?.overall_confidence ?? null,
    review_status: 'confirmed',
    trigger: 'upload',
    change_reason: null,
    snapshot: structuredClone(snapshot),
  }
  record.versions = [initial]
  return record.versions
}

function previewResumeVersionSummary(record, version) {
  return {
    parse_run_id: version.parse_run_id,
    run_no: version.run_no,
    parse_status: version.parse_status,
    created_at: version.created_at,
    finished_at: version.finished_at,
    overall_confidence: version.overall_confidence,
    review_status: version.review_status,
    trigger: version.trigger,
    change_reason: version.change_reason,
    current: version.parse_run_id === record.parse_run_id,
  }
}

// 人工编辑器提交的结构化经历字段，与后端 resume_service 的三组常量一一对应。
const EDUCATION_EDIT_FIELDS = ['school', 'major', 'degree', 'start_date', 'end_date', 'description']
const WORK_EXPERIENCE_EDIT_FIELDS = ['company', 'title', 'start_date', 'end_date', 'description']
const PROJECT_EXPERIENCE_EDIT_FIELDS = ['project_name', 'role', 'start_date', 'end_date', 'description']

function isResumeEditEntry(entry, fields) {
  if (!isRequestObject(entry)) return false
  if (entry.source_index !== null && entry.source_index !== undefined) {
    if (!Number.isInteger(entry.source_index) || entry.source_index < 0) return false
  }
  return Object.keys(entry).every((key) => key === 'source_index' || fields.includes(key))
    && fields.every((field) => {
      const value = entry[field]
      return value === null || value === undefined || typeof value === 'string'
    })
}

/**
 * 以 source_index 指向的原记录为底改写，镜像后端 _merge_edited_entries：
 * 编辑器没有暴露的键（证据锚点、block_id）在人工编辑后必须仍然在。
 */
function mergeResumeEditEntries(entries, sourceRecords, fields) {
  const source = Array.isArray(sourceRecords) ? sourceRecords : []
  const merged = []
  for (const entry of entries) {
    const index = entry.source_index
    const base = Number.isInteger(index) && index >= 0 && index < source.length
      ? structuredClone(source[index])
      : {}
    let hasValue = false
    for (const field of fields) {
      const text = typeof entry[field] === 'string' ? entry[field].trim() : ''
      if (text) {
        base[field] = text
        hasValue = true
      } else {
        delete base[field]
      }
    }
    if (hasValue) merged.push(base)
  }
  return merged
}

function previewEditedSkill(skill, index) {
  return {
    resume_run_skill_id: `preview_edit_skill_${index + 1}`,
    resume_skill_id: null,
    skill_name: skill.name.trim(),
    category: null,
    level: skill.level?.trim() || null,
    experience_months: null,
    confidence: 1,
    evidence_segment_ids: [],
    evidence_text: '人工编辑版本',
    resolution_status: 'unresolved',
    resolution_method: null,
    mapped_job_skills: [],
    review_status: 'confirmed',
    manually_confirmed: true,
    is_manual: true,
  }
}

function publishPreviewResumeVersion(record, source, changeReason, trigger, candidateName, profile) {
  const versions = ensurePreviewResumeVersions(record)
  const runNo = Math.max(...versions.map((version) => version.run_no)) + 1
  const parseRunId = nextId('rprun')
  const timestamp = now()
  record.parse_run_id = parseRunId
  record.submitted_at = timestamp
  record.submitted_at_ms = Date.now()
  record.ready_at = timestamp
  record.ready_at_ms = record.submitted_at_ms
  record.candidate_name = candidateName
  record.candidate_profile = structuredClone(profile)
  record.warnings = []
  record.detail = {
    ...structuredClone(source),
    parse_status: 'succeeded',
    candidate_profile: structuredClone(profile),
    candidate_name: candidateName,
    warnings: [],
    failure: null,
    pending_count: 0,
    review_status: 'confirmed',
    review_revision: 1,
    confirmation_source: 'auto',
    latest_run: {
      ...structuredClone(source.latest_run ?? {}),
      parse_run_id: parseRunId,
      run_no: runNo,
      parse_status: 'succeeded',
      stage: 'completed',
      stage_label: '已保存为新版本',
      progress: 1,
      completed_stages: ['completed'],
      stage_updated_at: timestamp,
      state_version: 1,
      attempt_count: 1,
      retry_count: 0,
      retryable: false,
      latency_ms: 0,
      started_at: timestamp,
      finished_at: timestamp,
      review_status: 'confirmed',
      review_revision: 1,
      trigger,
    },
  }
  const snapshot = previewResumeDetail(record)
  versions.push({
    parse_run_id: parseRunId,
    run_no: runNo,
    parse_status: 'succeeded',
    created_at: timestamp,
    finished_at: timestamp,
    overall_confidence: profile.overall_confidence ?? null,
    review_status: 'confirmed',
    trigger,
    change_reason: changeReason,
    snapshot: structuredClone(snapshot),
  })
  return {
    resume_id: record.detail.resume_id,
    parse_run_id: parseRunId,
    run_no: runNo,
    version: `v${runNo}`,
    status: 'confirmed',
    change_reason: changeReason,
  }
}

function previewResumeQueueItem(resumeId, record, atMs = Date.now()) {
  const detail = previewResumeDetail(record, atMs)
  const succeeded = detail.parse_status === 'succeeded'
  const status = succeeded ? 'confirmed' : 'parsing'
  const profile = succeeded ? record.candidate_profile : null
  const skills = profile?.skills ?? []
  return {
    id: resumeId,
    resume_id: resumeId,
    parse_run_id: record.parse_run_id ?? `run_${resumeId}`,
    file_name: record.detail.file_name,
    file_type: record.detail.file_name.split('.').pop()?.toLowerCase() ?? '',
    candidate_name: previewResumeCandidateName(record.detail.file_name, profile),
    status,
    progress: status === 'confirmed' ? 1 : 0.56,
    stage: status === 'confirmed' ? 'completed' : 'llm_extraction',
    stage_label: status === 'confirmed' ? '解析完成并已入库' : '正在提取结构化信息',
    // The preview starts work immediately. Just like the real service, only a
    // genuinely queued `waiting` run has a queue position; a running task does not.
    queue_position: null,
    confidence: succeeded ? profile?.overall_confidence ?? null : null,
    low_confidence_count: succeeded ? 0 : null,
    skill_count: skills.length,
    submitted_at: record.submitted_at,
    talent_id: succeeded ? resumeId : null,
    review_status: succeeded ? 'confirmed' : 'pending',
    review_revision: succeeded ? 1 : 0,
    error: null,
  }
}

function createPreviewDiscoveryRun(source, runType, reason) {
  const timestamp = now()
  const runId = nextId('crawl')
  const run = {
    run_id: runId,
    source_id: source.source_id,
    endpoint_id: source.endpoints?.find((endpoint) => endpoint.enabled)?.endpoint_id ?? null,
    profile_id: source.active_profile_id ?? null,
    run_type: runType,
    trigger_type: 'manual',
    status: 'pending',
    reason,
    pages_fetched: 0,
    items_discovered: 0,
    known_items: 0,
    new_candidates: 0,
    new_jobs_created: 0,
    locator_updates: 0,
    failed_items: 0,
    error_summary: null,
    stats: {},
    candidate_status_counts: {},
    candidate_processing_complete: false,
    started_at: null,
    finished_at: null,
    created_at: timestamp,
    updated_at: timestamp,
  }
  discoveryRuns.set(runId, { run, poll_count: 0 })
  return run
}

function readPreviewDiscoveryRun(runId) {
  const record = discoveryRuns.get(runId)
  if (!record) return null

  record.poll_count += 1
  const timestamp = now()
  if (record.poll_count === 1) {
    record.run = {
      ...record.run,
      status: 'running',
      started_at: record.run.started_at ?? timestamp,
      updated_at: timestamp,
    }
  } else if (record.poll_count >= 2 && record.run.status !== 'succeeded') {
    const isDiscovery = record.run.run_type === 'incremental'
      || record.run.run_type === 'extended'
      || record.run.run_type === 'full'
    const source = dataSources.find((item) => item.source_id === record.run.source_id)
    record.run = {
      ...record.run,
      status: 'succeeded',
      pages_fetched: 2,
      items_discovered: isDiscovery ? 8 : 1,
      known_items: isDiscovery ? 3 : 0,
      new_candidates: isDiscovery ? 5 : 0,
      new_jobs_created: isDiscovery ? 3 : 0,
      candidate_processing_complete: isDiscovery,
      candidate_status_counts: isDiscovery ? { queued: 2, ingested: 3 } : {},
      finished_at: timestamp,
      updated_at: timestamp,
      stats: { preview: true },
    }
    if (source) {
      source.status = 'active'
      source.last_success_at = timestamp
      if (record.run.run_type === 'probe' || record.run.run_type === 'reprofile') {
        source.active_profile_id = source.active_profile_id ?? `profile_${record.run.run_id}`
        source.last_probe_at = timestamp
        source.endpoints = (source.endpoints ?? []).map((endpoint) => ({
          ...endpoint,
          endpoint_status: endpoint.enabled ? 'active' : endpoint.endpoint_status,
        }))
      } else {
        source.last_discovery_at = timestamp
        source.next_discovery_at = new Date(Date.now() + 3600 * 1000).toISOString()
      }
    }
  }
  discoveryRuns.set(runId, record)
  return record.run
}

function discoveryRunRecordView(run) {
  const source = dataSources.find((item) => item.source_id === run.source_id)
  const start = run.started_at ? new Date(run.started_at).getTime() : null
  const end = run.finished_at ? new Date(run.finished_at).getTime() : null
  const durationMs = start !== null && end !== null
    ? Math.max(0, end - start)
    : null
  const previews = run.new_candidates > 0
    ? discoveryRecords
      .filter((item) => item.source_id === run.source_id)
      .slice(0, Math.min(3, run.new_candidates))
      .map((item) => ({ title: item.job_title, location: item.location }))
    : []

  return {
    source_name: source?.name ?? '未命名数据源',
    run_type: run.run_type,
    trigger_type: run.trigger_type,
    status: run.status,
    reason: run.reason,
    pages_fetched: run.pages_fetched,
    items_discovered: run.items_discovered,
    known_items: run.known_items,
    new_jobs: run.new_candidates,
    imported_jobs: run.new_jobs_created,
    locator_updates: run.locator_updates,
    failed_items: run.failed_items,
    error_summary: run.error_summary,
    duration_ms: durationMs,
    input_tokens: 0,
    output_tokens: 0,
    total_tokens: 0,
    token_usage_available: false,
    new_job_previews: previews,
    started_at: run.started_at,
    finished_at: run.finished_at,
    created_at: run.created_at,
    updated_at: run.updated_at,
  }
}

async function readRequestBody(request) {
  const chunks = []
  for await (const chunk of request) {
    chunks.push(Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk))
  }
  const body = Buffer.concat(chunks)
  if (body.length === 0) return {}

  const contentType = String(request.headers['content-type'] ?? '')
  if (contentType.toLowerCase().startsWith('multipart/form-data')) {
    const formData = await new Request('http://artifex-preview.local', {
      method: 'POST',
      headers: { 'Content-Type': contentType },
      body,
    }).formData()
    const describeFile = async (file) => {
      if (!file || typeof file !== 'object' || !('name' in file)) return null
      const content = Buffer.from(await file.arrayBuffer())
      return {
        name: file.name,
        size: file.size,
        type: file.type,
        content,
      }
    }
    const file = await describeFile(formData.get('file'))
    const files = (await Promise.all(formData.getAll('files').map(describeFile)))
      .filter(Boolean)
    let settings
    let settingsInvalid = false
    const rawSettings = formData.get('settings')
    if (rawSettings !== null) {
      try {
        settings = typeof rawSettings === 'string'
          ? JSON.parse(rawSettings)
          : undefined
        settingsInvalid = typeof rawSettings !== 'string'
      } catch {
        settingsInvalid = true
      }
    }
    return {
      file,
      files,
      settings,
      settings_supplied: rawSettings !== null,
      settings_invalid: settingsInvalid,
      normalize_skills: formData.get('normalize_skills'),
      hallucination_guard: formData.get('hallucination_guard'),
    }
  }

  return JSON.parse(body.toString('utf8'))
}

function findById(items, key, value) {
  return items.find((item) => item[key] === value)
}

function isRequestObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

function isValidResumeParseSettings(value) {
  if (!isRequestObject(value)) return false
  const allowedFields = new Set([
    'normalize_skills',
    'hallucination_guard',
  ])
  if (Object.keys(value).some((field) => !allowedFields.has(field))) return false
  if ('normalize_skills' in value && typeof value.normalize_skills !== 'boolean') return false
  if ('hallucination_guard' in value && typeof value.hallucination_guard !== 'boolean') return false
  return true
}

function parsePreviewFormBoolean(value, fallback) {
  if (value === null) return { valid: true, value: fallback }
  if (typeof value !== 'string') return { valid: false, value: fallback }
  const normalized = value.trim().toLowerCase()
  if (['true', '1', 'on', 'yes'].includes(normalized)) {
    return { valid: true, value: true }
  }
  if (['false', '0', 'off', 'no'].includes(normalized)) {
    return { valid: true, value: false }
  }
  return { valid: false, value: fallback }
}

function resolvePreviewResumeParseSettings(body) {
  if (body?.settings_invalid) return { valid: false, settings: null }
  if (body?.settings_supplied) {
    if (!isValidResumeParseSettings(body.settings)) {
      return { valid: false, settings: null }
    }
    return {
      valid: true,
      settings: {
        normalize_skills: body.settings.normalize_skills ?? true,
        hallucination_guard: body.settings.hallucination_guard ?? true,
      },
    }
  }

  const normalizeSkills = parsePreviewFormBoolean(body?.normalize_skills ?? null, true)
  const hallucinationGuard = parsePreviewFormBoolean(body?.hallucination_guard ?? null, true)
  if (
    !normalizeSkills.valid
    || !hallucinationGuard.valid
  ) return { valid: false, settings: null }
  return {
    valid: true,
    settings: {
      normalize_skills: normalizeSkills.value,
      hallucination_guard: hallucinationGuard.value,
    },
  }
}

function previewTalentSkillLevel(level) {
  const value = String(level ?? '').toLocaleLowerCase()
  if (['expert', 'advanced', '精通', '高级'].includes(value)) return 3
  if (['intermediate', 'proficient', '中级', '熟练'].includes(value)) return 2
  return 1
}

function previewTalentMatches(resumeId, workspaceId) {
  return [...matches.values()]
    .filter((match) => (
      match.workspace_id === workspaceId
      && match.resume_id === resumeId
      && match.status === 'succeeded'
    ))
    .sort((left, right) => right.created_at.localeCompare(left.created_at))
}

function startsWithBytes(content, signature) {
  return content.length >= signature.length
    && content.subarray(0, signature.length).equals(signature)
}

function previewDocxEntryNames(content) {
  if (content.length < 22) throw new Error('DOCX 文件已损坏')
  const earliestEocd = Math.max(0, content.length - 22 - 0xffff)
  let eocdOffset = -1
  for (let offset = content.length - 22; offset >= earliestEocd; offset -= 1) {
    if (content.readUInt32LE(offset) === 0x06054b50) {
      eocdOffset = offset
      break
    }
  }
  if (eocdOffset < 0) throw new Error('DOCX 文件已损坏')

  const commentLength = content.readUInt16LE(eocdOffset + 20)
  const diskNumber = content.readUInt16LE(eocdOffset + 4)
  const centralDirectoryDisk = content.readUInt16LE(eocdOffset + 6)
  const entriesOnDisk = content.readUInt16LE(eocdOffset + 8)
  const entryCount = content.readUInt16LE(eocdOffset + 10)
  const centralDirectorySize = content.readUInt32LE(eocdOffset + 12)
  const centralDirectoryOffset = content.readUInt32LE(eocdOffset + 16)
  if (
    eocdOffset + 22 + commentLength > content.length
    || diskNumber !== 0
    || centralDirectoryDisk !== 0
    || entriesOnDisk !== entryCount
    || centralDirectoryOffset + centralDirectorySize > eocdOffset
  ) {
    throw new Error('DOCX 文件已损坏')
  }
  if (entryCount > maxDocxArchiveEntries) {
    throw new Error('DOCX 压缩包条目数量超过安全限制')
  }

  const names = new Set()
  let totalUncompressedBytes = 0
  let offset = centralDirectoryOffset
  for (let index = 0; index < entryCount; index += 1) {
    if (offset + 46 > eocdOffset || content.readUInt32LE(offset) !== 0x02014b50) {
      throw new Error('DOCX 文件已损坏')
    }
    const flags = content.readUInt16LE(offset + 8)
    const compressedSize = content.readUInt32LE(offset + 20)
    const uncompressedSize = content.readUInt32LE(offset + 24)
    const fileNameLength = content.readUInt16LE(offset + 28)
    const extraLength = content.readUInt16LE(offset + 30)
    const entryCommentLength = content.readUInt16LE(offset + 32)
    const externalAttributes = content.readUInt32LE(offset + 38)
    const entryEnd = offset + 46 + fileNameLength + extraLength + entryCommentLength
    if (entryEnd > eocdOffset) throw new Error('DOCX 文件已损坏')

    const normalizedName = content
      .subarray(offset + 46, offset + 46 + fileNameLength)
      .toString('utf8')
      .replaceAll('\\', '/')
    const pathParts = normalizedName.split('/')
    if (
      normalizedName.length === 0
      || normalizedName.includes('\0')
      || normalizedName.startsWith('/')
      || pathParts.includes('..')
    ) {
      throw new Error('DOCX 压缩包包含不安全路径')
    }
    if (names.has(normalizedName)) {
      throw new Error('DOCX 压缩包包含重复路径')
    }
    names.add(normalizedName)
    if ((flags & 0x1) !== 0) {
      throw new Error('DOCX 压缩包不能包含加密条目')
    }
    if (((externalAttributes >>> 16) & 0o170000) === 0o120000) {
      throw new Error('DOCX 压缩包不能包含符号链接')
    }
    if (!normalizedName.endsWith('/')) {
      if (uncompressedSize > maxDocxMemberBytes) {
        throw new Error('DOCX 单个解压条目超过安全限制')
      }
      totalUncompressedBytes += uncompressedSize
      if (totalUncompressedBytes > maxDocxUncompressedBytes) {
        throw new Error('DOCX 解压后大小超过安全限制')
      }
      if (
        uncompressedSize >= docxCompressionRatioMinBytes
        && uncompressedSize > Math.max(compressedSize, 1) * maxDocxCompressionRatio
      ) {
        throw new Error('DOCX 条目压缩比超过安全限制')
      }
    }
    offset = entryEnd
  }
  if (offset !== centralDirectoryOffset + centralDirectorySize) {
    throw new Error('DOCX 文件已损坏')
  }
  return names
}

function previewResumeUploadError(file) {
  if (!file || typeof file.name !== 'string' || file.name.length === 0) {
    return {
      status: 400,
      code: 'INVALID_RESUME_FILE',
      message: '必须提供简历文件名',
    }
  }
  if (!Number.isFinite(file.size) || file.size <= 0) {
    return {
      status: 400,
      code: 'INVALID_RESUME_FILE',
      message: '简历文件不能为空',
    }
  }
  if (file.size > maxResumeFileSizeBytes) {
    return {
      status: 413,
      code: 'FILE_TOO_LARGE',
      message: '简历文件超过大小限制',
    }
  }
  if (!Buffer.isBuffer(file.content) || file.content.length !== file.size) {
    return {
      status: 400,
      code: 'INVALID_RESUME_FILE',
      message: '简历文件为空或不可读取',
    }
  }
  const extension = file.name.split('.').pop()?.toLowerCase()
  if (startsWithBytes(file.content, Buffer.from('%PDF-'))) {
    return extension === 'pdf'
      ? null
      : {
          status: 415,
          code: 'UNSUPPORTED_FILE_TYPE',
          message: '文件扩展名与 PDF 内容不一致',
        }
  }

  if (startsWithBytes(file.content, Buffer.from('PK'))) {
    let entryNames
    try {
      entryNames = previewDocxEntryNames(file.content)
    } catch (error) {
      return {
        status: 400,
        code: 'INVALID_RESUME_FILE',
        message: error instanceof Error ? error.message : 'DOCX 文件已损坏',
      }
    }
    if (entryNames.has('word/document.xml') && entryNames.has('[Content_Types].xml')) {
      return extension === 'docx'
        ? null
        : {
            status: 415,
            code: 'UNSUPPORTED_FILE_TYPE',
            message: '文件扩展名与 DOCX 内容不一致',
          }
    }
  }

  const imageSignatures = {
    jpg: [Buffer.from([0xff, 0xd8, 0xff])],
    jpeg: [Buffer.from([0xff, 0xd8, 0xff])],
    png: [Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])],
    tif: [Buffer.from([0x49, 0x49, 0x2a, 0x00]), Buffer.from([0x4d, 0x4d, 0x00, 0x2a])],
    tiff: [Buffer.from([0x49, 0x49, 0x2a, 0x00]), Buffer.from([0x4d, 0x4d, 0x00, 0x2a])],
    webp: [Buffer.from('RIFF')],
  }
  if (extension in imageSignatures) {
    const signatureMatches = imageSignatures[extension]
      .some((signature) => startsWithBytes(file.content, signature))
    const webpMatches = extension !== 'webp'
      || file.content.subarray(8, 12).equals(Buffer.from('WEBP'))
    return signatureMatches && webpMatches
      ? null
      : {
          status: 415,
          code: 'UNSUPPORTED_FILE_TYPE',
          message: '文件扩展名与图片内容不一致',
        }
  }

  if (extension === 'txt' || extension === 'md') {
    try {
      new TextDecoder('utf-8', { fatal: true }).decode(file.content)
      return null
    } catch {
      return {
        status: 400,
        code: 'INVALID_RESUME_FILE',
        message: '文本简历必须使用 UTF-8 编码',
      }
    }
  }
  return {
    status: 415,
    code: 'UNSUPPORTED_FILE_TYPE',
    message: '仅支持 PDF、DOCX、TXT、Markdown 和图片简历',
  }
}

function previewTargetJobError(workspaceId, targetJobId) {
  if (targetJobId === null) return null
  const normalized = targetJobId.trim()
  if (normalized.length === 0) {
    return {
      status: 400,
      code: 'INVALID_RESUME_FILE',
      message: '目标岗位不能为空',
    }
  }
  const belongsToWorkspace = workspaceId === 'ws_preview_primary'
    && jobs.some((job) => job.job_id === normalized)
  if (!belongsToWorkspace) {
    return {
      status: 400,
      code: 'INVALID_RESUME_FILE',
      message: '目标岗位不存在或不属于当前工作区',
    }
  }
  return { normalized }
}

function previewIntegerQuery(requestUrl, name, fallback, minimum, maximum = null) {
  const raw = requestUrl.searchParams.get(name)
  if (raw === null) return { valid: true, value: fallback }
  const value = Number(raw)
  return {
    valid: raw.trim().length > 0
      && Number.isInteger(value)
      && value >= minimum
      && (maximum === null || value <= maximum),
    value,
  }
}

function previewTimeZoneDateKey(timestampMs, timeZone) {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(new Date(timestampMs))
  const values = Object.fromEntries(parts.map((part) => [part.type, part.value]))
  return `${values.year}-${values.month}-${values.day}`
}

function isOptionalNonEmptyString(value) {
  return value == null || (typeof value === 'string' && value.trim().length > 0)
}

function isOptionalIntegerInRange(value, minimum, maximum) {
  return value == null || (
    typeof value === 'number'
    && Number.isInteger(value)
    && value >= minimum
    && value <= maximum
  )
}

function canRunReviewTransition(role, action) {
  return (action === 'approve' || action === 'reject'
    ? reviewRoles
    : reviewEditRoles
  ).has(role)
}

function reviewAllowedActions(status) {
  return Object.keys(reviewTransitions[status] ?? {})
}

function ssoAuthorization(provider, operation) {
  const configuration = previewSSOProviders[provider]
  if (!configuration) return null
  const state = nextId(`sso_${operation}_${provider}`)
  return {
    provider,
    operation,
    authorization_url: `https://${configuration.authorization_host}/oauth2/authorize?state=${encodeURIComponent(state)}`,
    expires_at: new Date(Date.now() + 10 * 60 * 1000).toISOString(),
  }
}

function ssoIdentityItems(user) {
  const identities = ssoIdentitiesByUser.get(user.user_id) ?? new Map()
  return Object.entries(previewSSOProviders).map(([provider, configuration]) => {
    const identity = identities.get(provider)
    return {
      provider,
      display_name: configuration.display_name,
      enabled: true,
      bound: Boolean(identity),
      identity: identity
        ? {
            display_name: identity.display_name,
            bound_at: identity.bound_at,
          }
        : null,
    }
  })
}

// 这组数据只服务于本地能力图谱的密集场景验证，不进入岗位目录、匹配结果或正式
// 契约样例。12 个岗位族 × 9 个应用场景形成 108 个确定性岗位节点，加上契约样例
// 后快照会超过 100 个岗位；它用于验证布局、筛选和 DOI 截断，不代表真实后端数据
// 或冻结评测集。
const previewGraphRoleSeeds = [
  { key: 'ai_platform_engineer', name: 'AI 平台工程师', field: 'artificial_intelligence' },
  { key: 'llm_application_engineer', name: '大模型应用工程师', field: 'artificial_intelligence' },
  { key: 'machine_learning_engineer', name: '机器学习工程师', field: 'artificial_intelligence' },
  { key: 'ai_product_engineer', name: 'AI 产品工程师', field: 'artificial_intelligence' },
  { key: 'backend_platform_engineer', name: '后端平台工程师', field: 'software_engineering' },
  { key: 'cloud_native_engineer', name: '云原生工程师', field: 'software_engineering' },
  { key: 'security_engineer', name: '应用安全工程师', field: 'software_engineering' },
  { key: 'quality_engineer', name: '质量工程师', field: 'software_engineering' },
  { key: 'data_platform_engineer', name: '数据平台工程师', field: 'data_engineering' },
  { key: 'analytics_engineer', name: '分析工程师', field: 'data_engineering' },
  { key: 'data_governance_engineer', name: '数据治理工程师', field: 'data_engineering' },
  { key: 'realtime_data_engineer', name: '实时数据工程师', field: 'data_engineering' },
]

const previewGraphScenarioSeeds = [
  { key: 'smart_manufacturing', name: '智能制造' },
  { key: 'financial_services', name: '金融服务' },
  { key: 'healthcare', name: '医疗健康' },
  { key: 'energy', name: '能源电力' },
  { key: 'retail', name: '零售供应链' },
  { key: 'public_services', name: '公共服务' },
  { key: 'education', name: '教育培训' },
  { key: 'transportation', name: '交通物流' },
  { key: 'enterprise_services', name: '企业服务' },
]

const previewGraphLevels = ['intern', 'junior', 'intermediate', 'senior', 'expert']

const previewGraphSkills = [
  { skill_id: 'skill_preview_typescript', name: 'TypeScript', category: 'software_development' },
  { skill_id: 'skill_preview_fastapi', name: 'FastAPI', category: 'software_development' },
  { skill_id: 'skill_preview_llm_evaluation', name: '大模型评测', category: 'data_ai' },
  { skill_id: 'skill_preview_vector_search', name: '向量检索', category: 'data_ai' },
  { skill_id: 'skill_preview_data_visualization', name: '数据可视化', category: 'digital_tools' },
  { skill_id: 'skill_preview_kubernetes', name: 'Kubernetes', category: 'infrastructure_network' },
  { skill_id: 'skill_preview_zero_trust', name: '零信任架构', category: 'cybersecurity_privacy' },
  { skill_id: 'skill_preview_edge_computing', name: '边缘计算', category: 'hardware_automation' },
  { skill_id: 'skill_preview_systems_engineering', name: '系统工程', category: 'science_engineering' },
  { skill_id: 'skill_preview_statistics', name: '统计建模', category: 'quantitative_methods' },
  { skill_id: 'skill_preview_business_analysis', name: '业务分析', category: 'business_finance' },
  { skill_id: 'skill_preview_growth_analysis', name: '增长分析', category: 'sales_marketing' },
  { skill_id: 'skill_preview_supply_chain', name: '供应链优化', category: 'operations_supply_chain' },
  { skill_id: 'skill_preview_customer_success', name: '客户成功', category: 'service_customer' },
  { skill_id: 'skill_preview_data_compliance', name: '数据合规', category: 'law_policy_compliance' },
  { skill_id: 'skill_preview_quality_assurance', name: '质量保障', category: 'quality_safety' },
  { skill_id: 'skill_preview_industry_research', name: '行业研究', category: 'domain_knowledge' },
]

const previewGraphJobs = previewGraphScenarioSeeds.flatMap((scenario, scenarioIndex) => (
  previewGraphRoleSeeds.map((role, roleIndex) => {
    const index = scenarioIndex * previewGraphRoleSeeds.length + roleIndex
    const ordinal = String(index + 1).padStart(3, '0')
    return {
      job_id: `job_preview_density_${ordinal}`,
      job_name: `${role.name}（${scenario.name}）`,
      normalized_name: `preview_${role.key}_${scenario.key}`,
      field: role.field,
      level: previewGraphLevels[index % previewGraphLevels.length],
      status: 'published',
      confidence: Number((0.78 + (index % 15) * 0.01).toFixed(2)),
      updated_at: `2026-08-${String((index % 15) + 1).padStart(2, '0')}T08:00:00+08:00`,
      preview_fixture: true,
    }
  })
))

function previewGraphSkillLinks(index) {
  const evidenceId = `ev_preview_density_${String(index + 1).padStart(3, '0')}`
  const offsets = [0, 3, 7, 11]
  return offsets.map((offset, linkIndex) => {
    const skill = previewGraphSkills[(index + offset) % previewGraphSkills.length]
    return {
      skill_id: skill.skill_id,
      requirement_type: linkIndex === offsets.length - 1 ? 'preferred' : 'required',
      weight: Number((0.9 - linkIndex * 0.11).toFixed(2)),
      confidence: Number((0.94 - ((index + linkIndex) % 8) * 0.02).toFixed(2)),
      evidence_ids: [evidenceId],
    }
  })
}

// 预览用的技能目录。skill_langgraph 只出现在 job-detail.json 的 preferred_skills 中，
// 没有进入 skill-list.json，这里补齐它的节点属性，避免图谱出现无属性的悬空技能。
const graphSkillCatalog = new Map([
  ...skills.map((skill) => [skill.skill_id, {
    skill_id: skill.skill_id,
    name: skill.skill_name,
    normalized_name: skill.normalized_name,
    category: skill.category,
    description: skill.description,
    status: skill.status,
  }]),
  ['skill_langgraph', {
    skill_id: 'skill_langgraph',
    name: 'LangGraph',
    normalized_name: 'langgraph',
    category: 'data_ai',
    description: '面向有状态智能体编排的图执行框架。',
    status: 'published',
  }],
  ['skill_spring_boot', {
    skill_id: 'skill_spring_boot',
    name: 'Spring Boot',
    normalized_name: 'spring_boot',
    category: 'software_development',
    description: 'Java 生态的应用框架，常用于后端服务开发。',
    status: 'published',
  }],
  ['skill_postgresql', {
    skill_id: 'skill_postgresql',
    name: 'PostgreSQL',
    normalized_name: 'postgresql',
    category: 'infrastructure_network',
    description: '开源关系型数据库。',
    status: 'published',
  }],
  ...previewGraphSkills.map((skill) => [skill.skill_id, {
    ...skill,
    normalized_name: skill.skill_id.replace(/^skill_preview_/, ''),
    description: '仅用于本地前端密集图谱预览的技能节点。',
    status: 'published',
  }]),
])

// 证据目录。text_span 与 source 均取自 contracts/api/examples/job-detail.json 的既有样本，
// 不构造额外的“已核实”事实。
const graphEvidenceCatalog = new Map([
  ['ev_001', { evidence_id: 'ev_001', segment_id: 'seg_python_requirement', text_span: '熟悉 Python，有大模型应用开发经验', confidence: 0.94, source_id: 'src_job_board_001', raw_posting_id: 'raw_job_001', external_id: 'jd_001', source_url: 'https://example.com/jobs/001' }],
  ['ev_002', { evidence_id: 'ev_002', segment_id: 'seg_rag_requirement', text_span: '负责检索增强生成链路的搭建与调优', confidence: 0.92, source_id: 'src_job_board_001', raw_posting_id: 'raw_job_001', external_id: 'jd_001', source_url: 'https://example.com/jobs/001' }],
  ['ev_003', { evidence_id: 'ev_003', segment_id: 'seg_langgraph_preferred', text_span: '有 LangGraph 等智能体编排框架经验者优先', confidence: 0.86, source_id: 'src_report_001', raw_posting_id: 'raw_job_002', external_id: 'jd_002', source_url: 'https://example.com/reports/001' }],
  ['ev_004', { evidence_id: 'ev_004', segment_id: 'seg_spring_requirement', text_span: '精通 Spring Boot 微服务开发', confidence: 0.9, source_id: 'src_job_board_001', raw_posting_id: 'raw_job_003', external_id: 'jd_003', source_url: 'https://example.com/jobs/003' }],
  ['ev_005', { evidence_id: 'ev_005', segment_id: 'seg_pg_requirement', text_span: '熟悉 PostgreSQL 索引与查询优化', confidence: 0.88, source_id: 'src_job_board_001', raw_posting_id: 'raw_job_003', external_id: 'jd_003', source_url: 'https://example.com/jobs/003' }],
  ...previewGraphJobs.map((job, index) => {
    const evidenceId = `ev_preview_density_${String(index + 1).padStart(3, '0')}`
    const source = dataSources[index % dataSources.length]
    const skillNames = previewGraphSkillLinks(index)
      .map((link) => graphSkillCatalog.get(link.skill_id)?.name)
      .filter(Boolean)
      .join('、')
    return [evidenceId, {
      evidence_id: evidenceId,
      segment_id: `seg_preview_density_${String(index + 1).padStart(3, '0')}`,
      text_span: `本地密集预览样本：${job.job_name}涉及${skillNames}。`,
      confidence: job.confidence,
      source_id: source.source_id,
      raw_posting_id: `raw_preview_density_${String(index + 1).padStart(3, '0')}`,
      external_id: `preview-jd-${String(index + 1).padStart(3, '0')}`,
      source_url: `${source.base_url ?? 'https://example.com'}/preview-density/${index + 1}`,
    }]
  }),
])

// 岗位与技能的关系表。必须区分 required / preferred：真实 Neo4j 分别投影为 REQUIRES 与 PREFERS。
const graphJobSkillLinks = new Map([
  ['job_ai_application_engineer', [
    { skill_id: 'skill_python', requirement_type: 'required', weight: 0.9, confidence: 0.94, evidence_ids: ['ev_001'] },
    { skill_id: 'skill_rag', requirement_type: 'required', weight: 0.85, confidence: 0.92, evidence_ids: ['ev_002'] },
    { skill_id: 'skill_langgraph', requirement_type: 'preferred', weight: 0.6, confidence: 0.86, evidence_ids: ['ev_003'] },
  ]],
  ['job_java_backend_engineer', [
    { skill_id: 'skill_spring_boot', requirement_type: 'required', weight: 0.88, confidence: 0.9, evidence_ids: ['ev_004'] },
    { skill_id: 'skill_postgresql', requirement_type: 'required', weight: 0.76, confidence: 0.88, evidence_ids: ['ev_005'] },
    { skill_id: 'skill_python', requirement_type: 'preferred', weight: 0.45, confidence: 0.8, evidence_ids: ['ev_001'] },
  ]],
  ...previewGraphJobs.map((job, index) => [job.job_id, previewGraphSkillLinks(index)]),
])

const graphSnapshotJobs = [...jobs, ...previewGraphJobs]

const graphJobVersionId = (jobId) => `jv_${jobId.replace(/^job_/, '')}_current`
const relationshipTypeForRequirement = (requirementType) => (requirementType === 'preferred' ? 'PREFERS' : 'REQUIRES')

function graphSkillLinksFor(jobId) {
  return graphJobSkillLinks.get(jobId) ?? []
}

function graphEvidenceEdgesFor(jobId) {
  const evidenceIds = [...new Set(graphSkillLinksFor(jobId).flatMap((link) => link.evidence_ids))]
  return evidenceIds.flatMap((evidenceId) => {
    const evidence = graphEvidenceCatalog.get(evidenceId)
    if (!evidence) return []
    const source = dataSources.find((item) => item.source_id === evidence.source_id) ?? null
    return [{
      evidence: { evidence_id: evidence.evidence_id, segment_id: evidence.segment_id, text_span: evidence.text_span, confidence: evidence.confidence },
      source: source ? { source_id: source.source_id, name: source.name, source_type: source.source_type, trust_level: source.trust_level, status: source.status } : null,
    }]
  })
}

function graphJob(jobId) {
  const job = jobs.find((item) => item.job_id === jobId)
  if (!job) return null
  return {
    job: { job_id: job.job_id, name: job.job_name, field: job.field, level: job.level, status: job.status },
    field: { code: job.field, display_name: fields.find((item) => item.code === job.field)?.display_name ?? job.field },
    skills: graphSkillLinksFor(job.job_id).flatMap((link) => {
      const skill = graphSkillCatalog.get(link.skill_id)
      if (!skill) return []
      return [{
        relationship: { type: relationshipTypeForRequirement(link.requirement_type), weight: link.weight, confidence: link.confidence, evidence_ids: link.evidence_ids },
        skill: { skill_id: skill.skill_id, name: skill.name, category: skill.category },
      }]
    }),
    evidences: graphEvidenceEdgesFor(job.job_id),
  }
}

function graphField(fieldCode) {
  const field = fields.find((item) => item.code === fieldCode)
  if (!field) return null
  const fieldJobs = jobs.filter((item) => item.field === field.code)
  const seenSkillIds = new Set()
  return {
    field: { code: field.code, display_name: field.display_name, description: field.description },
    jobs: fieldJobs.map((job) => ({ job_id: job.job_id, name: job.job_name, level: job.level, status: job.status })),
    skill_edges: fieldJobs.flatMap((job) => graphSkillLinksFor(job.job_id).flatMap((link) => {
      if (seenSkillIds.has(link.skill_id)) return []
      const skill = graphSkillCatalog.get(link.skill_id)
      if (!skill) return []
      seenSkillIds.add(link.skill_id)
      return [{
        relationship: { type: relationshipTypeForRequirement(link.requirement_type), weight: link.weight, confidence: link.confidence, job_id: job.job_id },
        skill: { skill_id: skill.skill_id, name: skill.name, category: skill.category },
      }]
    })),
    evidences_by_job: Object.fromEntries(fieldJobs.map((job) => [job.job_id, graphEvidenceEdgesFor(job.job_id)])),
  }
}

// 按真实 Neo4j 投影（database/neo4j/queries/replace_job_projection.cypher）生成快照内容：
// 节点 Job / Field / Skill / Evidence / Source，关系 BELONGS_TO_FIELD / REQUIRES / PREFERS /
// SUPPORTED_BY / FROM_SOURCE。stats 必须由实际内容统计得出，不能与 nodes/edges 不一致。
function buildGraphSnapshotContent() {
  const nodes = []
  const edges = []
  const elementIdByKey = new Map()
  let elementSeq = 0
  let relationshipSeq = 0

  const addNode = (key, labels, properties) => {
    const existing = elementIdByKey.get(key)
    if (existing) return existing
    elementSeq += 1
    const elementId = `4:preview:${elementSeq}`
    elementIdByKey.set(key, elementId)
    nodes.push({ element_id: elementId, labels, properties })
    return elementId
  }

  const edgeKeys = new Set()
  const addEdge = (sourceElementId, targetElementId, relType, properties) => {
    const edgeKey = [
      sourceElementId,
      targetElementId,
      relType,
      properties.edge_id ?? '',
      properties.skill_id ?? '',
      properties.raw_posting_id ?? '',
    ].join('|')
    if (edgeKeys.has(edgeKey)) return
    edgeKeys.add(edgeKey)
    relationshipSeq += 1
    edges.push({
      source_element_id: sourceElementId,
      target_element_id: targetElementId,
      relationship_id: `5:preview:${relationshipSeq}`,
      rel_type: relType,
      properties: { ...properties, type: relType },
    })
  }

  for (const job of graphSnapshotJobs) {
    const jobVersionId = graphJobVersionId(job.job_id)
    const jobElementId = addNode(`Job:${job.job_id}`, ['Job'], {
      job_id: job.job_id,
      job_version_id: jobVersionId,
      name: job.job_name,
      normalized_name: job.normalized_name,
      field: job.field,
      level: job.level,
      status: job.status,
      confidence: job.confidence,
      ...(job.preview_fixture ? { preview_fixture: true } : {}),
    })

    const field = fields.find((item) => item.code === job.field)
    if (field) {
      const fieldElementId = addNode(`Field:${field.code}`, ['Field'], {
        code: field.code,
        display_name: field.display_name,
        description: field.description,
        status: field.status,
      })
      addEdge(jobElementId, fieldElementId, 'BELONGS_TO_FIELD', { job_version_id: jobVersionId })
    }

    for (const link of graphSkillLinksFor(job.job_id)) {
      const skill = graphSkillCatalog.get(link.skill_id)
      if (!skill) continue
      const skillElementId = addNode(`Skill:${skill.skill_id}`, ['Skill'], { ...skill })
      addEdge(jobElementId, skillElementId, relationshipTypeForRequirement(link.requirement_type), {
        edge_id: `${jobVersionId}:${link.skill_id}`,
        job_version_id: jobVersionId,
        weight: link.weight,
        confidence: link.confidence,
        evidence_ids: link.evidence_ids,
      })

      for (const evidenceId of link.evidence_ids) {
        const evidence = graphEvidenceCatalog.get(evidenceId)
        if (!evidence) continue
        const evidenceElementId = addNode(`Evidence:${evidence.evidence_id}`, ['Evidence'], {
          evidence_id: evidence.evidence_id,
          segment_id: evidence.segment_id,
          text_span: evidence.text_span,
          confidence: evidence.confidence,
        })
        addEdge(jobElementId, evidenceElementId, 'SUPPORTED_BY', {
          edge_id: `${jobVersionId}:${link.skill_id}:${evidence.evidence_id}`,
          job_version_id: jobVersionId,
          job_version_skill_id: `${jobVersionId}:${link.skill_id}`,
          skill_id: link.skill_id,
          confidence: evidence.confidence,
        })

        const source = dataSources.find((item) => item.source_id === evidence.source_id)
        if (!source) continue
        const sourceElementId = addNode(`Source:${source.source_id}`, ['Source'], {
          source_id: source.source_id,
          name: source.name,
          source_type: source.source_type,
          trust_level: source.trust_level,
          status: source.status,
        })
        addEdge(evidenceElementId, sourceElementId, 'FROM_SOURCE', {
          raw_posting_id: evidence.raw_posting_id,
          external_id: evidence.external_id,
          source_url: evidence.source_url,
        })
      }
    }
  }

  const countLabel = (label) => nodes.filter((node) => node.labels.includes(label)).length
  return {
    nodes,
    edges,
    stats: {
      job_count: countLabel('Job'),
      skill_count: countLabel('Skill'),
      field_count: countLabel('Field'),
      evidence_count: countLabel('Evidence'),
      source_count: countLabel('Source'),
      edge_count: edges.length,
    },
  }
}

const proficiencyConfidence = {
  unfamiliar: 0.2,
  none: 0.2,
  '不了解': 0.2,
  '无经验': 0.2,
  novice: 0.4,
  beginner: 0.45,
  '入门': 0.4,
  '初学': 0.4,
  basic: 0.55,
  '初级': 0.55,
  intermediate: 0.75,
  '中级': 0.75,
  proficient: 0.9,
  advanced: 0.9,
  '熟练': 0.9,
  '高级': 0.9,
  expert: 1,
  '精通': 1,
  '专家': 1,
}

function manualCandidateConfidence(skill) {
  const factors = []
  if (typeof skill.proficiency_level === 'string' && skill.proficiency_level.trim()) {
    factors.push(proficiencyConfidence[skill.proficiency_level.trim().toLocaleLowerCase()] ?? 0.8)
  }
  if (skill.years_experience != null && Number.isFinite(Number(skill.years_experience))) {
    factors.push(Math.min(1, 0.4 + Math.max(0, Number(skill.years_experience)) * 0.15))
  }
  return factors.length ? Math.min(...factors) : 1
}

function clampScore(value) {
  return Math.max(0, Math.min(1, Number(value) || 0))
}

function getMatchingJob(jobId) {
  const detail = jobDetails.get(jobId)
  if (detail) return detail
  const summary = jobs.find((item) => item.job_id === jobId)
  if (!summary) return null

  const isJava = summary.normalized_name?.includes('java')
  return {
    ...summary,
    required_skills: isJava
      ? [
          { skill_id: 'skill_java', skill_name: 'Java', weight: 0.9, confidence: 0.92, evidence_ids: ['ev_java'] },
          { skill_id: 'skill_sql', skill_name: 'SQL', weight: 0.72, confidence: 0.88, evidence_ids: ['ev_sql'] },
        ]
      : [],
    preferred_skills: isJava
      ? [{ skill_id: 'skill_spring', skill_name: 'Spring', weight: 0.65, confidence: 0.84, evidence_ids: ['ev_spring'] }]
      : [],
    core_responsibilities: [],
    application_scenarios: [],
  }
}

function getCandidateSkills(payload, resumeRecord) {
  if (resumeRecord) {
    return (resumeRecord.candidate_profile?.skills ?? []).flatMap((skill) => {
      const mappings = Array.isArray(skill.mapped_job_skills)
        ? skill.mapped_job_skills
        : []
      return mappings.map((mapping) => ({
        skill_id: mapping.skill_id,
        skill_name: skill.skill_name,
        mapping_type: mapping.mapping_type ?? 'related',
        confidence: clampScore(mapping.confidence * skill.confidence),
        evidence: skill.evidence_text ?? '',
        evidence_segment_ids: skill.evidence_segment_ids ?? [],
        source: resumeRecord.candidate_profile?.project_experiences?.length
          ? 'project_experience'
          : 'skills',
      }))
    })
  }

  return (payload.candidate_skills ?? []).map((skill) => ({
    skill_id: skill.skill_id ?? null,
    skill_name: skill.skill_name?.trim() ?? '',
    mapping_type: 'exact',
    confidence: manualCandidateConfidence(skill),
    evidence: skill.evidence?.trim() ?? '',
    evidence_segment_ids: [],
    source: skill.source ?? 'skills',
  }))
}

function scoreMockMatch(job, candidateSkills) {
  const candidateById = new Map()
  const candidateByName = new Map()
  for (const skill of candidateSkills) {
    if (skill.skill_id) candidateById.set(skill.skill_id, skill)
    if (skill.skill_name) candidateByName.set(skill.skill_name.toLocaleLowerCase(), skill)
  }

  function scoreGroup(jobSkills) {
    if (jobSkills.length === 0) {
      return { score: 0, matched: [], missing: [], supported: 0 }
    }
    let supported = 0
    const matched = []
    const missing = []
    for (const jobSkill of jobSkills) {
      const candidate = candidateById.get(jobSkill.skill_id)
        ?? candidateByName.get(jobSkill.skill_name.toLocaleLowerCase())
      if (!candidate) {
        missing.push({
          skill_id: jobSkill.skill_id,
          skill_name: jobSkill.skill_name,
          importance: clampScore(jobSkill.weight),
          reason: `目标岗位要求 ${jobSkill.skill_name}，当前材料缺少可核验的项目、实习或工作经历证据`,
          job_evidence_ids: [...(jobSkill.evidence_ids ?? [])],
        })
        continue
      }
      const hasDeliveryEvidence = Boolean(candidate.evidence)
        && candidate.source !== 'skills'
      const score = hasDeliveryEvidence ? clampScore(candidate.confidence) : 0
      if (hasDeliveryEvidence) supported += 1
      matched.push({
        skill_id: jobSkill.skill_id,
        skill_name: jobSkill.skill_name,
        candidate_evidence: candidate.evidence || `候选技能：${candidate.skill_name || jobSkill.skill_name}`,
        job_evidence_ids: [...(jobSkill.evidence_ids ?? [])],
        score,
        match_type: candidate.mapping_type,
      })
      if (!hasDeliveryEvidence) {
        missing.push({
          skill_id: jobSkill.skill_id,
          skill_name: jobSkill.skill_name,
          importance: clampScore(jobSkill.weight),
          reason: `已识别 ${jobSkill.skill_name}，但当前材料缺少可核验的项目、实习或工作经历证据`,
          job_evidence_ids: [...(jobSkill.evidence_ids ?? [])],
        })
      }
    }
    return {
      score: clampScore(supported / jobSkills.length),
      matched,
      missing,
      supported,
    }
  }

  const required = scoreGroup(job.required_skills ?? [])
  const preferred = scoreGroup(job.preferred_skills ?? [])
  const allJobSkillIds = new Set([
    ...(job.required_skills ?? []).map((skill) => skill.skill_id),
    ...(job.preferred_skills ?? []).map((skill) => skill.skill_id),
  ])
  const actualDelivery = candidateSkills.filter((skill) =>
    skill.evidence && skill.source !== 'skills',
  )
  const requirementId = (category, statement) => 'requirement_' + createHash('sha256')
    .update(`${job.job_version_id ?? job.job_id}\u001f${category}\u001f${statement}`)
    .digest('hex')
    .slice(0, 24)
  const requirementInputs = [
    ...(job.definition ? [{ category: 'mission', necessity: 'core', statement: job.definition }] : []),
    ...(job.core_responsibilities ?? []).map((statement) => ({ category: 'responsibility', necessity: 'core', statement })),
    ...(job.application_scenarios ?? []).map((statement) => ({ category: 'scenario', necessity: 'required', statement })),
    ...(job.required_skills ?? []).map((skill) => ({ category: 'skill', necessity: 'required', statement: `必需能力：${skill.skill_name}`, skill })),
    ...(job.preferred_skills ?? []).map((skill) => ({ category: 'skill', necessity: 'preferred', statement: `优先能力：${skill.skill_name}`, skill })),
  ]
  const requirements = requirementInputs.map((item, index) => ({
    requirement_id: requirementId(item.category, item.statement),
    category: item.category,
    necessity: item.necessity,
    priority: Math.min(index + 1, 5),
    statement: item.statement,
    canonical_skill_id: item.skill?.skill_id ?? null,
    canonical_skill_name: item.skill?.skill_name ?? null,
    job_evidence_ids: item.skill?.evidence_ids ?? [],
    mechanisms: [],
  }))
  const assessments = requirements.map((requirement) => {
    const exact = requirement.canonical_skill_id
      ? candidateById.get(requirement.canonical_skill_id)
        ?? candidateByName.get(requirement.canonical_skill_name.toLocaleLowerCase())
      : null
    const selected = exact ?? actualDelivery.find((item) =>
      requirement.statement.toLocaleLowerCase().includes(item.skill_name.toLocaleLowerCase()),
    ) ?? (requirement.category === 'mission' ? actualDelivery[0] : null)
    const hasDeliveryEvidence = Boolean(selected?.evidence && selected.source !== 'skills')
    const episodeId = hasDeliveryEvidence
      ? 'episode_' + createHash('sha256').update(selected.evidence).digest('hex').slice(0, 24)
      : null
    const segmentId = hasDeliveryEvidence
      ? selected.evidence_segment_ids[0]
        ?? 'seg_' + createHash('sha256').update(selected.evidence).digest('hex').slice(0, 16)
      : null
    const verdict = hasDeliveryEvidence ? 'direct' : selected ? 'mention_only' : 'no_evidence'
    return {
      requirement_id: requirement.requirement_id,
      category: requirement.category,
      necessity: requirement.necessity,
      statement: requirement.statement,
      verdict,
      confidence: hasDeliveryEvidence ? clampScore(selected.confidence) : 1,
      evidence_segment_ids: segmentId ? [segmentId] : [],
      episode_ids: episodeId ? [episodeId] : [],
      claim_ids: [],
      proven_facts: hasDeliveryEvidence ? [selected.evidence] : selected ? [`技能列表提及 ${selected.skill_name}`] : [],
      transfer_reason: null,
      unknowns: hasDeliveryEvidence ? ['生产规模和个人责任范围需人工核实'] : ['缺少可追溯的项目、实习或工作经历证据'],
      missing_aspects: hasDeliveryEvidence ? [] : [requirement.statement],
      interview_questions: hasDeliveryEvidence ? [] : [`请举例说明你如何实际完成：${requirement.statement}`],
      advocate_findings: hasDeliveryEvidence ? [selected.evidence] : [],
      skeptic_concerns: hasDeliveryEvidence ? [] : ['仅提及或缺少材料不能证明实际交付'],
    }
  })
  const coverage = (items) => items.length
    ? items.filter((item) => ['direct', 'equivalent', 'transferable'].includes(item.verdict)).length / items.length
    : 0
  const coreAssessments = assessments.filter((item) => item.necessity !== 'preferred')
  const projectAssessments = assessments.filter((item) => ['mission', 'responsibility'].includes(item.category))
  const domainAssessments = assessments.filter((item) => item.category === 'scenario')
  const dimensionScores = {
    required_skills: required.score,
    preferred_skills: preferred.score,
    project_experience: coverage(projectAssessments),
    domain_experience: coverage(domainAssessments),
  }
  const overallScore = clampScore(coverage(coreAssessments))
  const recommendation = overallScore === 1
    ? 'strong_interview_recommendation'
    : overallScore > 0
      ? 'conditional_review'
      : 'insufficient_evidence'
  const jobProfileRunId = 'jprofile_' + createHash('sha256')
    .update(job.job_version_id ?? job.job_id)
    .digest('hex')
    .slice(0, 24)
  const evidenceReport = {
    algorithm_version: 'evidence-grounded/2.0.0',
    prompt_version: null,
    evaluator: 'preview_evidence_simulation',
    model_name: null,
    job_profile: {
      builder_version: 'job-success-profile/1.0.0',
      job_profile_run_id: jobProfileRunId,
      job_id: job.job_id,
      job_version_id: job.job_version_id ?? job.job_id,
      job_title: job.job_name,
      mission: job.definition ?? null,
      core_responsibilities: job.core_responsibilities ?? [],
      application_scenarios: job.application_scenarios ?? [],
      requirements,
    },
    recommendation,
    eligibility: 'pass',
    assessments,
    strongest_episode_ids: [...new Set(assessments.flatMap((item) => item.episode_ids))],
    critical_gaps: coreAssessments.filter((item) => item.verdict !== 'direct').map((item) => item.statement),
    unknowns: [...new Set(assessments.flatMap((item) => item.unknowns))],
    interview_questions: [...new Set(assessments.flatMap((item) => item.interview_questions))],
    decision_reasons: [overallScore > 0 ? '存在真实项目或工作经历证据，剩余要求需逐项核实' : '当前材料缺少可核验的核心职责交付证据'],
    warnings: ['当前为本地预览模拟，不代表真实 AI 或生产数据库评审'],
  }
  const advantageSkills = candidateSkills
    .filter((skill) => skill.skill_id && !allJobSkillIds.has(skill.skill_id))
    .map((skill) => ({
      skill_id: skill.skill_id,
      skill_name: skill.skill_name || skill.skill_id,
      reason: '候选者具备岗位未明确要求的补充技能',
    }))

  return {
    overallScore,
    dimensionScores,
    matchedSkills: [...required.matched, ...preferred.matched],
    missingSkills: [...required.missing, ...preferred.missing],
    advantageSkills,
    evidenceReport,
    recommendation,
  }
}

const previewSupportedVerdicts = new Set(['direct', 'equivalent', 'transferable'])
const previewVerdictByMatchType = { related: 'transferable', equivalent: 'equivalent' }

/**
 * 与后端 artifex.matching.gaps 同一套分区：三列只覆盖岗位要求集合，已具备 /
 * 待提升按证据引擎的裁定强度归类（direct / equivalent → 已具备，transferable →
 * 待提升），不是模型自报置信度的另一套阈值；额外优势单列，不计入已具备。
 * 证据报告没给出"支持"裁定时（历史记录），回落到 match_type 的反向投影。
 */
function previewRequirementGaps(match) {
  const report = match.evidence_report ?? {}
  const skillByRequirement = new Map(
    (report.job_profile?.requirements ?? [])
      .filter((item) => typeof item.canonical_skill_id === 'string')
      .map((item) => [item.requirement_id, item.canonical_skill_id]),
  )
  const verdictBySkill = new Map()
  for (const assessment of report.assessments ?? []) {
    const skillId = skillByRequirement.get(assessment.requirement_id)
    if (skillId && previewSupportedVerdicts.has(assessment.verdict)) {
      verdictBySkill.set(skillId, assessment.verdict)
    }
  }
  const owned = []
  const improve = []
  for (const skill of match.matched_skills ?? []) {
    const verdict = verdictBySkill.get(skill.skill_id)
      ?? previewVerdictByMatchType[skill.match_type]
      ?? 'direct'
    if (verdict === 'transferable') improve.push(skill)
    else owned.push(skill)
  }
  return {
    owned,
    improve,
    missing: match.missing_skills ?? [],
    advantage: match.advantage_skills ?? [],
  }
}

function matchLevel(score) {
  if (score >= 0.8) return 'excellent'
  if (score >= 0.6) return 'good'
  if (score >= 0.4) return 'fair'
  return 'poor'
}

function publicMatch(match) {
  const data = { ...match }
  delete data.workspace_id
  return data
}

function createMockRecommendation(match, maxItems = 5) {
  const recommendationId = nextId('rec')
  const previousRecommendationId = recommendationIdByMatch.get(`${match.workspace_id}:${match.match_id}`)
  const previousGeneration = previousRecommendationId
    ? recommendations.get(previousRecommendationId)?.data.generation ?? 0
    : 0
  const items = match.missing_skills.slice(0, maxItems).map((skill, index) => ({
    item_id: `${recommendationId}_item_${index + 1}`,
    skill_id: skill.skill_id,
    title: `补齐${skill.skill_name}能力`,
    priority: skill.importance >= 0.7 ? 'high' : skill.importance >= 0.4 ? 'medium' : 'low',
    reason: skill.reason,
    evidence_ids: [...(skill.job_evidence_ids ?? [])],
    dimension: 'technical_foundation',
    current_state: `现有材料尚未证明${skill.skill_name}的岗位级实现与诊断能力。`,
    target_state: `能够独立实现、验证并解释${skill.skill_name}在目标岗位场景中的关键取舍。`,
    learning_topics: [
      `${skill.skill_name}的核心机制、关键接口与常见失败模式`,
      `${skill.skill_name}的质量指标、诊断信号与定位方法`,
    ],
    practice_tasks: [
      `在目标岗位场景中实现一项可运行的${skill.skill_name}功能`,
      `构造一个真实故障或错误样例，记录诊断过程并验证修正结果`,
    ],
    deliverable: `${skill.skill_name}实现代码、验证脚本与故障复盘`,
    success_criteria: [
      `能够解释${skill.skill_name}实现中的关键技术取舍`,
      '可以复现问题并用测试或指标证明修正有效',
    ],
    evidence_to_collect: ['代码仓库、测试结果、运行日志和故障复盘'],
    related_requirement_ids: [],
  }))
  const highCount = items.filter((item) => item.priority === 'high').length
  const data = {
    recommendation_id: recommendationId,
    match_id: match.match_id,
    target_job_id: match.target_job_id,
    generation: previousGeneration + 1,
    overall_score: match.overall_score,
    summary: items.length
      ? `当前匹配度为${Math.round(match.overall_score * 100)}%，建议优先处理 ${highCount} 项核心差距。`
      : '当前结构化证据未发现明确技能缺口，建议继续补充项目成果并定期复核。',
    target_job_title: jobs.find((job) => job.job_id === match.target_job_id)?.job_name ?? null,
    positioning_summary: items.length
      ? '现有经历可以作为起点，但关键岗位能力仍缺少可运行实现、质量验证和问题诊断证据。'
      : '现有证据已覆盖主要岗位要求，下一步应继续提高成果的可复现性与表达质量。',
    strengths: match.matched_skills.slice(0, 3).map((skill) => `已有${skill.skill_name}相关经历`),
    risk_flags: items.slice(0, 3).map((item) => item.reason),
    interview_focus: items.slice(0, 3).map((item) => `请说明你如何验证${item.title.replace(/^补齐/, '').replace(/能力$/, '')}。`),
    generator: 'evidence_fallback',
    model_name: null,
    generation_warning: null,
    items,
    created_at: now(),
  }
  recommendations.set(recommendationId, { workspace_id: match.workspace_id, data })
  recommendationIdByMatch.set(`${match.workspace_id}:${match.match_id}`, recommendationId)
  return data
}

function createMockLearningPath(match) {
  const learningPathId = nextId('path')
  const previousLearningPathId = learningPathIdByMatch.get(`${match.workspace_id}:${match.match_id}`)
  const previousGeneration = previousLearningPathId
    ? learningPaths.get(previousLearningPathId)?.data.generation ?? 0
    : 0
  const missing = match.missing_skills.length
    ? match.missing_skills.slice(0, 3)
    : [{ skill_id: null, skill_name: '综合项目实践' }]
  const steps = missing.map((skill, index) => ({
    order: index + 1,
    title: `补齐${skill.skill_name}的实现与诊断证据`,
    target_skills: [skill.skill_name],
    deliverable: `${skill.skill_name}实现代码、验证脚本与故障复盘`,
    resources: [],
    phase_type: 'practice',
    objective: `能够在目标岗位场景中实现、验证并解释${skill.skill_name}。`,
    learning_tasks: [
      `${skill.skill_name}的核心机制、关键接口与失败模式`,
      `${skill.skill_name}的质量指标和诊断方法`,
    ],
    practice_tasks: [
      `实现可运行的${skill.skill_name}功能并构造故障样例`,
      '记录诊断过程并用测试或指标证明修正有效',
    ],
    checkpoints: [`能够解释${skill.skill_name}实现中的关键技术取舍`],
    evidence_to_collect: ['代码仓库、测试结果、运行日志和故障复盘'],
    related_requirement_ids: [],
  }))
  const data = {
    learning_path_id: learningPathId,
    match_id: match.match_id,
    target_job_id: match.target_job_id,
    generation: previousGeneration + 1,
    target_job_title: jobs.find((job) => job.job_id === match.target_job_id)?.job_name ?? null,
    summary: '兼容接口返回与成长方案一致的学习重点、实践、交付物和验收证据。',
    starting_point: '从已有岗位证据出发，优先补齐尚未证明的关键能力。',
    target_outcome: '形成可运行、可验证、可解释的岗位能力证据。',
    strengths_to_leverage: match.matched_skills.slice(0, 3).map((skill) => `已有${skill.skill_name}相关经历`),
    risk_flags: match.missing_skills.slice(0, 3).map((skill) => skill.reason),
    generator: 'evidence_fallback',
    model_name: null,
    generation_warning: null,
    steps,
    created_at: now(),
  }
  learningPaths.set(learningPathId, { workspace_id: match.workspace_id, data })
  learningPathIdByMatch.set(`${match.workspace_id}:${match.match_id}`, learningPathId)
  return data
}

const previewFieldNames = new Map(
  fields.map((field) => [field.code, field.display_name]),
)

function previewPanoramaJobItems(requestUrl) {
  const field = requestUrl.searchParams.get('field')
  const level = requestUrl.searchParams.get('level')
  return jobs
    .filter((job) => job.status === 'published')
    .filter((job) => !field || job.field === field)
    .filter((job) => !level || job.level === level)
    .map((job, index) => ({
      job_id: job.job_id,
      name: job.job_name,
      field: job.field,
      field_name: previewFieldNames.get(job.field) ?? '其他领域',
      level: job.level,
      skill_count: 8 + index * 3,
      top_skills: skills.slice(0, 2).map((skill, skillIndex) => ({
        skill_id: skill.skill_id,
        name: skill.skill_name,
        weight: Number((0.92 - skillIndex * 0.08).toFixed(2)),
        required: skillIndex === 0,
      })),
    }))
}

function previewPanoramaOverview(requestUrl) {
  const visibleJobs = previewPanoramaJobItems(requestUrl)
  const topN = Math.max(1, Number(requestUrl.searchParams.get('top_n') ?? 5))
  const levelCounts = new Map()
  for (const job of visibleJobs) {
    levelCounts.set(job.level, (levelCounts.get(job.level) ?? 0) + 1)
  }
  return {
    total_jobs: visibleJobs.length,
    total_skills: skills.length,
    total_fields: new Set(visibleJobs.map((job) => job.field)).size,
    total_levels: levelCounts.size,
    by_field: fields.map((field) => ({
      field: field.code,
      name: field.display_name,
      job_count: visibleJobs.filter((job) => job.field === field.code).length,
    })),
    by_level: [...levelCounts].map(([level, job_count]) => ({ level, job_count })),
    by_category: [
      { category: 'data_ai', name: '数据与人工智能', job_count: visibleJobs.length },
      { category: 'software_development', name: '软件开发', job_count: visibleJobs.length },
    ],
    top_skills: skills.slice(0, topN).map((skill, index) => ({
      skill_id: skill.skill_id,
      name: skill.skill_name,
      category: skill.category,
      demand_jobs: Math.max(1, visibleJobs.length * 7 - index * 3),
      avg_weight: Number((0.82 - index * 0.07).toFixed(2)),
    })),
  }
}

function previewHourlyDynamics(requestUrl) {
  const parsedFrom = new Date(requestUrl.searchParams.get('from') ?? '')
  const parsedTo = new Date(requestUrl.searchParams.get('to') ?? '')
  const to = Number.isNaN(parsedTo.getTime()) ? new Date() : parsedTo
  const from = Number.isNaN(parsedFrom.getTime())
    ? new Date(to.getTime() - 7 * 24 * 60 * 60 * 1000)
    : parsedFrom
  const bucketCount = Math.min(
    366,
    Math.max(0, Math.ceil((to.getTime() - from.getTime()) / (60 * 60 * 1000))),
  )
  const snapshotTime = new Date()
  const buckets = Array.from({ length: bucketCount }, (_, index) => {
    const start = new Date(from.getTime() + index * 60 * 60 * 1000)
    const end = new Date(Math.min(to.getTime(), start.getTime() + 60 * 60 * 1000))
    const block = Math.floor(index / 4)
    const position = index % 4
    const idle = block % 11 === 4
    const failed = !idle && (block % 13 === 5 || (block % 9 === 3 && position === 0))
    const succeeded = idle || failed ? 0 : 1
    const discovered = succeeded ? 8 + ((index * 7) % 13) : 0
    return {
      start: start.toISOString(),
      end: end.toISOString(),
      complete: end <= snapshotTime,
      run_count: idle ? 0 : 1,
      succeeded,
      failed: failed ? 1 : 0,
      items_discovered: discovered,
      new_candidates: Math.round(discovered * 0.55),
      new_jobs_created: Math.round(discovered * 0.12),
      failed_items: failed ? 1 : 0,
      first_discovered_count: Math.round(discovered * 0.55),
    }
  })
  const total = buckets.reduce((sum, bucket) => sum + bucket.run_count, 0)
  const succeeded = buckets.reduce((sum, bucket) => sum + bucket.succeeded, 0)
  const failed = buckets.reduce((sum, bucket) => sum + bucket.failed, 0)
  const sum = (key) => buckets.reduce((totalValue, bucket) => totalValue + bucket[key], 0)
  return {
    ...dashboardDynamicsExample.data,
    as_of: snapshotTime.toISOString(),
    scope: {
      ...dashboardDynamicsExample.data.scope,
      from: from.toISOString(),
      to: to.toISOString(),
      bucket: 'hour',
      timezone: requestUrl.searchParams.get('timezone') ?? 'Asia/Shanghai',
    },
    runs: {
      total,
      by_status: { pending: 0, running: 0, succeeded, failed, cancelled: 0 },
      pages_fetched: sum('succeeded') * 3,
      items_discovered: sum('items_discovered'),
      known_items: Math.round(sum('items_discovered') * 0.4),
      new_candidates: sum('new_candidates'),
      new_jobs_created: sum('new_jobs_created'),
      failed_items: sum('failed_items'),
      success_rate: {
        value: succeeded + failed > 0 ? succeeded / (succeeded + failed) : null,
        numerator: succeeded,
        denominator: succeeded + failed,
      },
    },
    buckets,
  }
}

function handleRoute(method, pathname, requestUrl, body, request) {
  const parts = pathname.slice(apiPrefix.length).split('/').filter(Boolean).map((part) => decodeURIComponent(part))

  if (method === 'GET' && parts.join('/') === 'health') return { status: 200, body: ok({ status: 'ok', service: 'artifex-preview', version: 'local-preview' }, 'req_preview_health') }
  if (method === 'GET' && parts.join('/') === 'health/dependencies') return { status: 200, body: ok({ status: 'ok', dependencies: { postgres: { status: 'ok', latency_ms: 2, transport: 'preview' }, neo4j: { status: 'ok', latency_ms: 3, transport: 'preview' }, vector_store: { status: 'ok', latency_ms: 4, collections: 3, transport: 'qdrant-preview' }, llm: { status: 'ok', latency_ms: 6, transport: 'preview', profiles: { agent: { status: 'ok', latency_ms: 6, model: 'preview-agent-model' }, job: { status: 'ok', latency_ms: 5, model: 'preview-job-model' }, resume: { status: 'ok', latency_ms: 5, model: 'preview-resume-model' } } } } }, 'req_preview_dependencies') }

  if (method === 'GET' && parts.join('/') === 'auth/methods') {
    return { status: 200, body: ok({ methods: previewAuthMethods }, 'req_preview_auth_methods') }
  }

  if (method === 'GET' && parts.join('/') === 'auth/providers') {
    return fail(404, 'HTTP_404', 'Not Found', 'req_preview_auth_providers_removed')
  }

  if (
    method === 'GET' &&
    parts.length === 4 &&
    parts[0] === 'auth' &&
    parts[1] === 'sso' &&
    parts[3] === 'authorize'
  ) {
    const authorization = ssoAuthorization(parts[2], 'login')
    return authorization
      ? { status: 200, body: ok(authorization, 'req_preview_sso_login') }
      : fail(400, 'UNSUPPORTED_SSO_PROVIDER', '当前不支持该第三方登录方式', 'req_preview_sso_unsupported')
  }

  if (method === 'POST' && parts.join('/') === 'auth/login') {
    if (
      body === null ||
      typeof body !== 'object' ||
      Array.isArray(body) ||
      Object.keys(body).some((field) => !loginRequestFields.has(field)) ||
      typeof body.email !== 'string' ||
      body.email.length > 254 ||
      !emailPattern.test(body.email.trim()) ||
      typeof body.password !== 'string' ||
      body.password.length < 1 ||
      body.password.length > 128
    ) {
      return fail(400, 'VALIDATION_ERROR', '请求参数不合法', 'req_preview_login_validation')
    }
    const email = body.email.trim().toLowerCase()
    const reservation = reserveLoginAttempt(request, email)
    if (reservation.error) return reservation.error
    const user = usersByEmail.get(email)
    if (!user || user.password !== body.password || (user.bootstrap && user.bootstrap_consumed)) {
      return fail(401, 'HTTP_401', '邮箱或密码错误', 'req_preview_login_failed')
    }
    releaseSuccessfulLogin(reservation)
    if (user.bootstrap) user.bootstrap_consumed = true
    const session = issueSession(user)
    return {
      status: 200,
      body: ok(sessionData(session, user), 'req_preview_login'),
      headers: {
        'Set-Cookie': [
          sessionCookie(session.token, session.expires_at),
          csrfCookie(session.csrf_token, session.expires_at),
        ],
      },
    }
  }

  if (method === 'GET' && parts.join('/') === 'auth/me') {
    const identity = currentSession(request)
    if (identity.status) return identity
    return {
      status: 200,
      body: ok({
        auth_kind: 'session',
        user_id: identity.user.user_id,
        email: identity.user.email,
        display_name: identity.user.display_name,
        avatar_url: identity.user.avatar
          ? `/api/v1/auth/me/avatar?v=${identity.user.avatar.version}`
          : null,
        bootstrap_restricted: identity.session.bootstrap_restricted,
        workspaces: identity.user.workspaces.map((workspace) => ({
          ...workspace,
          reviewer_can_run_agent:
            workspaceRecords.get(workspace.workspace_id)?.reviewer_can_run_agent
            ?? false,
        })),
      }, 'req_preview_auth_me'),
    }
  }

  if (parts.join('/') === 'auth/me/avatar') {
    const identity = currentSession(request)
    if (identity.status) return identity

    if (method === 'GET') {
      if (!identity.user.avatar) {
        return fail(404, 'HTTP_404', '尚未设置头像', 'req_preview_avatar_missing')
      }
      const etag = `"${identity.user.avatar.version}"`
      if (request.headers['if-none-match'] === etag) {
        return {
          status: 304,
          headers: { ETag: etag, 'Cache-Control': 'private, max-age=31536000, immutable' },
        }
      }
      return {
        status: 200,
        binary: identity.user.avatar.content,
        headers: {
          'Content-Type': identity.user.avatar.content_type,
          'Cache-Control': 'private, max-age=31536000, immutable',
          ETag: etag,
          'X-Content-Type-Options': 'nosniff',
        },
      }
    }

    const csrfError = requireCsrf(request, identity.session)
    if (csrfError) return csrfError
    if (method === 'DELETE') {
      delete identity.user.avatar
      return { status: 204 }
    }
    if (method === 'PUT') {
      const file = body?.file
      if (!file || !['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) {
        return fail(415, 'HTTP_415', '头像仅支持 PNG、JPEG 或 WebP', 'req_preview_avatar_type')
      }
      if (!file.size || file.size > 1024 * 1024) {
        return fail(413, 'HTTP_413', '头像大小不能超过 1 MB', 'req_preview_avatar_size')
      }
      const updatedAt = now()
      const version = Date.parse(updatedAt)
      identity.user.avatar = {
        content: file.content,
        content_type: file.type,
        size_bytes: file.size,
        updated_at: updatedAt,
        version,
      }
      return {
        status: 200,
        body: ok({
          avatar_url: `/api/v1/auth/me/avatar?v=${version}`,
          content_type: file.type,
          size_bytes: file.size,
          updated_at: updatedAt,
        }, 'req_preview_avatar_upload'),
      }
    }
  }

  if (method === 'POST' && parts.join('/') === 'auth/logout') {
    const identity = currentSession(request)
    if (identity.status) return identity
    const csrfError = requireCsrf(request, identity.session)
    if (csrfError) return csrfError
    identity.session.revoked = true
    return {
      status: 204,
      headers: {
        'Set-Cookie': [expiredSessionCookie(), expiredCsrfCookie()],
      },
    }
  }

  if (method === 'POST' && parts.join('/') === 'auth/bootstrap/complete') {
    const identity = currentSession(request)
    if (identity.status) return identity
    const csrfError = requireCsrf(request, identity.session)
    if (csrfError) return csrfError
    if (!identity.session.bootstrap_restricted) {
      return fail(409, 'HTTP_409', 'owner 账号已经完成初始化', 'req_preview_bootstrap_conflict')
    }
    if (
      body === null ||
      typeof body !== 'object' ||
      Array.isArray(body) ||
      Object.keys(body).some((field) => !bootstrapRequestFields.has(field)) ||
      [...bootstrapRequestFields].some(
        (field) => typeof body[field] !== 'string' || !body[field].trim(),
      ) ||
      body.email.length > 254 ||
      !emailPattern.test(body.email.trim()) ||
      [body.display_name, body.organization_name, body.workspace_name].some(
        (value) => value.trim().length > 200,
      )
    ) {
      return fail(400, 'VALIDATION_ERROR', '请求参数不合法', 'req_preview_bootstrap_validation')
    }
    if (body.password.length < 15 || body.password.length > 128) {
      return fail(400, 'VALIDATION_ERROR', '请求参数不合法', 'req_preview_bootstrap_password')
    }
    const nextEmail = body.email.trim().toLowerCase()
    const conflict = usersByEmail.get(nextEmail)
    if (conflict && conflict.user_id !== identity.user.user_id) {
      return fail(409, 'HTTP_409', '该邮箱已被使用', 'req_preview_bootstrap_email')
    }
    usersByEmail.delete(identity.user.email.toLowerCase())
    identity.user.email = nextEmail
    identity.user.password = body.password
    identity.user.display_name = body.display_name.trim()
    identity.user.bootstrap = false
    identity.user.workspaces = identity.user.workspaces.map((workspace) => ({
      ...workspace,
      organization_name: body.organization_name.trim(),
      workspace_name: body.workspace_name.trim(),
    }))
    usersByEmail.set(nextEmail, identity.user)
    identity.session.revoked = true
    const session = issueSession(identity.user, false)
    return {
      status: 200,
      body: ok(sessionData(session, identity.user), 'req_preview_bootstrap_complete'),
      headers: {
        'Set-Cookie': [
          sessionCookie(session.token, session.expires_at),
          csrfCookie(session.csrf_token, session.expires_at),
        ],
      },
    }
  }

  if (method === 'POST' && parts.join('/') === 'auth/invitations/accept') {
    if (
      body === null ||
      typeof body !== 'object' ||
      Array.isArray(body) ||
      Object.keys(body).some((field) => !invitationRequestFields.has(field)) ||
      [...invitationRequestFields].some((field) => typeof body[field] !== 'string') ||
      body.token.length < 32 ||
      body.token.length > 200 ||
      body.password.length < 15 ||
      body.password.length > 128 ||
      !body.display_name.trim() ||
      body.display_name.trim().length > 200
    ) {
      return fail(400, 'VALIDATION_ERROR', '请求参数不合法', 'req_preview_invitation_validation')
    }

    const invitation = invitations.get(body.token)
    if (
      !invitation ||
      invitation.accepted ||
      invitation.revoked_at ||
      Date.parse(invitation.expires_at) <= Date.now()
    ) {
      return fail(410, 'HTTP_410', '邀请无效或已过期', 'req_preview_invitation_gone')
    }

    let user = usersByEmail.get(invitation.email)
    if (user && user.password !== body.password) {
      return fail(401, 'HTTP_401', '已有账号密码错误', 'req_preview_invitation_credentials')
    }
    if (!user) {
      user = {
        user_id: nextId('usr'),
        email: invitation.email,
        password: body.password,
        display_name: body.display_name.trim(),
        bootstrap: false,
        bootstrap_consumed: false,
        workspaces: [],
      }
      addPreviewUser(user)
    }
    if (
      !user.workspaces.some(
        (workspace) => workspace.workspace_id === invitation.workspace.workspace_id,
      )
    ) {
      user.workspaces.push({
        ...invitation.workspace,
        role: invitation.role,
      })
    }
    invitation.accepted = true
    const session = issueSession(user, false)
    return {
      status: 200,
      body: ok(sessionData(session, user), 'req_preview_invitation_accepted'),
      headers: {
        'Set-Cookie': [
          sessionCookie(session.token, session.expires_at),
          csrfCookie(session.csrf_token, session.expires_at),
        ],
      },
    }
  }

  if (method === 'POST' && parts.join('/') === 'auth/invite-links/preview') {
    if (body === null || typeof body !== 'object' || Array.isArray(body) ||
      Object.keys(body).some((field) => !inviteLinkPreviewRequestFields.has(field)) ||
      typeof body.code !== 'string' || body.code.length < 32 || body.code.length > 200) {
      return fail(400, 'VALIDATION_ERROR', '请求参数不合法', 'req_preview_invite_link_validation')
    }
    const link = [...workspaceInviteLinks.values()].find((item) => item.code === body.code)
    if (!link || inviteLinkStatus(link) !== 'active') {
      return fail(410, 'HTTP_410', '邀请码无效或已失效', 'req_preview_invite_link_gone')
    }
    const workspace = workspaceRecords.get(link.workspace_id)
    return {
      status: 200,
      body: ok({
        workspace_name: workspace?.name ?? '未知工作区',
        role: link.role,
        expires_at: link.expires_at,
      }, 'req_preview_invite_link_preview'),
    }
  }

  if (method === 'POST' && parts.join('/') === 'auth/invite-links/join') {
    if (body === null || typeof body !== 'object' || Array.isArray(body) ||
      Object.keys(body).some((field) => !inviteLinkJoinRequestFields.has(field)) ||
      [...inviteLinkJoinRequestFields].some((field) => typeof body[field] !== 'string') ||
      body.code.length < 32 || body.code.length > 200 ||
      !emailPattern.test(body.email.trim()) ||
      body.password.length < 15 || body.password.length > 128 ||
      !body.display_name.trim() || body.display_name.trim().length > 200) {
      return fail(400, 'VALIDATION_ERROR', '请求参数不合法', 'req_preview_invite_link_validation')
    }
    const link = [...workspaceInviteLinks.values()].find((item) => item.code === body.code)
    if (!link || inviteLinkStatus(link) !== 'active') {
      return fail(410, 'HTTP_410', '邀请码无效或已失效', 'req_preview_invite_link_gone')
    }
    const workspace = workspaceRecords.get(link.workspace_id)
    if (!workspace) {
      return fail(410, 'HTTP_410', '邀请所属 Workspace 不存在', 'req_preview_invite_link_gone')
    }
    const email = body.email.trim()
    let user = usersByEmail.get(email.toLowerCase())
    if (user && user.password !== body.password) {
      return fail(401, 'HTTP_401', '已有账号密码错误', 'req_preview_invite_link_credentials')
    }
    if (!user) {
      user = {
        user_id: nextId('usr'),
        email,
        password: body.password,
        display_name: body.display_name.trim(),
        bootstrap: false,
        bootstrap_consumed: false,
        workspaces: [],
      }
      addPreviewUser(user)
    }
    const alreadyMember = user.workspaces.some(
      (item) => item.workspace_id === link.workspace_id,
    )
    if (!alreadyMember) {
      user.workspaces.push({
        organization_id: workspace.organization_id,
        organization_name: workspace.name,
        workspace_id: workspace.workspace_id,
        workspace_name: workspace.name,
        role: link.role,
      })
      // 已经是成员的人再点一次只是登录，不消耗名额。
      link.used_count += 1
      link.last_used_at = now()
    }
    const session = issueSession(user, false)
    return {
      status: 200,
      body: ok(sessionData(session, user), 'req_preview_invite_link_joined'),
      headers: {
        'Set-Cookie': [
          sessionCookie(session.token, session.expires_at),
          csrfCookie(session.csrf_token, session.expires_at),
        ],
      },
    }
  }

  if (method === 'GET' && parts.join('/') === 'organizations') {
    const identity = currentSession(request)
    if (identity.status) return identity
    if (identity.session.bootstrap_restricted) {
      return fail(403, 'HTTP_403', '首次登录必须先完成 owner 账号初始化', 'req_preview_organization_restricted')
    }
    return {
      status: 200,
      body: ok(
        organizationListForUser(identity.user),
        'req_preview_organizations',
      ),
    }
  }

  if (method === 'POST' && parts.join('/') === 'organizations') {
    const identity = currentSession(request)
    if (identity.status) return identity
    const csrfError = requireCsrf(request, identity.session)
    if (csrfError) return csrfError
    if (identity.session.bootstrap_restricted) {
      return fail(403, 'HTTP_403', '首次登录必须先完成 owner 账号初始化', 'req_preview_organization_restricted')
    }
    // 契约 CreateOrganizationRequest：organization_name 必填；workspace_name 是旧客户端的
    // 兼容字段（可省略或为 null），提供时才在同一请求里创建首个 Workspace。
    const validName = (value) =>
      typeof value === 'string' && value.trim() && value.trim().length <= 200
    if (
      body === null ||
      typeof body !== 'object' ||
      Array.isArray(body) ||
      Object.keys(body).some((field) => !organizationRequestFields.has(field)) ||
      !validName(body.organization_name) ||
      (body.workspace_name !== undefined
        && body.workspace_name !== null
        && !validName(body.workspace_name))
    ) {
      return fail(400, 'VALIDATION_ERROR', '请求参数不合法', 'req_preview_organization_validation')
    }

    const organizationId = nextId('org')
    const organizationName = body.organization_name.trim()
    identity.user.organizations = identity.user.organizations ?? []
    identity.user.organizations.push({
      organization_id: organizationId,
      organization_name: organizationName,
      role: 'owner',
    })
    const workspaces = []
    if (typeof body.workspace_name === 'string') {
      const workspaceId = nextId('ws')
      const workspaceName = body.workspace_name.trim()
      const record = {
        workspace_id: workspaceId,
        organization_id: organizationId,
        name: workspaceName,
        slug: workspaceName.toLowerCase().replace(/[^a-z0-9]+/gu, '-').replace(/^-|-$/gu, '') || workspaceId,
        reviewer_can_run_agent: false,
      }
      workspaceRecords.set(workspaceId, record)
      identity.user.workspaces.push({
        organization_id: organizationId,
        organization_name: organizationName,
        workspace_id: workspaceId,
        workspace_name: workspaceName,
        role: 'owner',
      })
      workspaces.push(workspaceResponseData(record, 'owner'))
    }
    return {
      status: 201,
      body: ok(
        {
          organization: {
            organization_id: organizationId,
            name: organizationName,
            slug: organizationName.toLowerCase().replace(/[^a-z0-9]+/gu, '-').replace(/^-|-$/gu, '') || organizationId,
            role: 'owner',
            can_create_workspace: true,
            workspaces,
          },
        },
        'req_preview_organization_created',
      ),
    }
  }

  if (
    method === 'POST'
    && parts[0] === 'organizations'
    && parts[1]
    && parts[2] === 'workspaces'
    && parts.length === 3
  ) {
    const identity = currentSession(request)
    if (identity.status) return identity
    const csrfError = requireCsrf(request, identity.session)
    if (csrfError) return csrfError
    if (identity.session.bootstrap_restricted) {
      return fail(403, 'HTTP_403', '首次登录必须先完成 owner 账号初始化', 'req_preview_workspace_create_restricted')
    }

    const organizationId = parts[1]
    const organizationAccess = organizationAccessForUser(
      identity.user,
      organizationId,
    )
    if (!organizationAccess) {
      return fail(404, 'HTTP_404', 'Organization 不存在', 'req_preview_workspace_create_missing')
    }
    if (!organizationAccess.can_create_workspace) {
      return fail(403, 'HTTP_403', '当前 Organization 角色不能创建 Workspace', 'req_preview_workspace_create_forbidden')
    }
    if (
      body === null
      || typeof body !== 'object'
      || Array.isArray(body)
      || Object.keys(body).some((field) => field !== 'name')
      || typeof body.name !== 'string'
      || !body.name.trim()
      || body.name.trim().length > 200
    ) {
      return fail(400, 'VALIDATION_ERROR', '请求参数不合法', 'req_preview_workspace_create_validation')
    }
    const idempotencyKey = request.headers['idempotency-key']
    if (
      typeof idempotencyKey !== 'string'
      || !idempotencyKey.trim()
      || idempotencyKey.trim().length > 200
    ) {
      return fail(400, 'VALIDATION_ERROR', '缺少或非法的 Idempotency-Key', 'req_preview_workspace_create_idempotency')
    }

    const name = body.name.trim()
    const scope = JSON.stringify([
      organizationId,
      identity.user.user_id,
      idempotencyKey.trim(),
    ])
    const replay = workspaceCreationIdempotency.get(scope)
    if (replay) {
      if (replay.name !== name) {
        return fail(409, 'HTTP_409', '同一 Idempotency-Key 已用于不同的创建请求', 'req_preview_workspace_create_conflict')
      }
      const replayedRecord = workspaceRecords.get(replay.workspace_id)
      if (!replayedRecord) {
        return fail(409, 'HTTP_409', '该幂等请求创建的 Workspace 已被删除', 'req_preview_workspace_create_deleted')
      }
      return {
        status: 201,
        body: ok(
          workspaceResponseData(replayedRecord, 'owner'),
          'req_preview_workspace_create_replay',
        ),
      }
    }

    const workspaceId = nextId('ws')
    const record = {
      workspace_id: workspaceId,
      organization_id: organizationId,
      name,
      slug: name.toLowerCase().replace(/[^a-z0-9]+/gu, '-').replace(/^-|-$/gu, '') || workspaceId,
      reviewer_can_run_agent: false,
    }
    workspaceRecords.set(workspaceId, record)
    identity.user.workspaces.push({
      organization_id: organizationId,
      organization_name: organizationAccess.organization_name,
      workspace_id: workspaceId,
      workspace_name: name,
      role: 'owner',
    })
    workspaceCreationIdempotency.set(scope, { workspace_id: workspaceId, name })
    return {
      status: 201,
      body: ok(
        workspaceResponseData(record, 'owner'),
        'req_preview_workspace_created',
      ),
    }
  }

  if (
    parts[0] === 'users' &&
    parts[1] === 'me' &&
    parts[2] === 'sso-identities'
  ) {
    const identity = currentSession(request)
    if (identity.status) return identity

    if (method === 'GET' && parts.length === 3) {
      return {
        status: 200,
        body: ok(
          { identities: ssoIdentityItems(identity.user) },
          'req_preview_sso_identities',
        ),
      }
    }

    const csrfError = requireCsrf(request, identity.session)
    if (csrfError) return csrfError
    const provider = parts[3]
    if (!previewSSOProviders[provider]) {
      return fail(400, 'UNSUPPORTED_SSO_PROVIDER', '当前不支持该第三方登录方式', 'req_preview_sso_unsupported')
    }
    const identities = ssoIdentitiesByUser.get(identity.user.user_id) ?? new Map()

    if (method === 'POST' && parts[4] === 'authorize' && parts.length === 5) {
      if (identities.has(provider)) {
        return fail(409, 'SSO_PROVIDER_ALREADY_BOUND', '当前账号已经绑定该登录方式', 'req_preview_sso_already_bound')
      }
      const authorization = ssoAuthorization(provider, 'bind')
      return { status: 200, body: ok(authorization, 'req_preview_sso_bind') }
    }

    if (method === 'DELETE' && parts.length === 4) {
      const removed = identities.delete(provider)
      ssoIdentitiesByUser.set(identity.user.user_id, identities)
      return {
        status: 200,
        body: ok({ provider, removed }, 'req_preview_sso_unbind'),
      }
    }
  }

  const access = authorizeBusinessRequest(request, method)
  if (access.status) return access

  if (method === 'GET' && parts.join('/') === 'panorama/overview') {
    return { status: 200, body: ok(previewPanoramaOverview(requestUrl), 'req_preview_panorama_overview') }
  }

  if (method === 'GET' && parts.join('/') === 'panorama/jobs') {
    return {
      status: 200,
      body: ok(
        pageData(previewPanoramaJobItems(requestUrl), requestUrl),
        'req_preview_panorama_jobs',
      ),
    }
  }

  if (method === 'GET' && parts.join('/') === 'dashboard/dynamics') {
    const data = requestUrl.searchParams.get('bucket') === 'hour'
      ? previewHourlyDynamics(requestUrl)
      : {
          ...dashboardDynamicsExample.data,
          scope: {
            ...dashboardDynamicsExample.data.scope,
            from: requestUrl.searchParams.get('from') ?? dashboardDynamicsExample.data.scope.from,
            to: requestUrl.searchParams.get('to') ?? dashboardDynamicsExample.data.scope.to,
            timezone: requestUrl.searchParams.get('timezone') ?? dashboardDynamicsExample.data.scope.timezone,
          },
        }
    return { status: 200, body: ok(data, 'req_preview_dashboard_dynamics') }
  }

  if (method === 'GET' && parts.join('/') === 'dashboard/quality-summary') {
    return { status: 200, body: ok(dashboardQualityExample.data, 'req_preview_dashboard_quality') }
  }

  if (method === 'GET' && parts.join('/') === 'dashboard/role-growth') {
    return { status: 200, body: ok(dashboardRoleGrowthExample.data, 'req_preview_dashboard_growth') }
  }

  if (method === 'GET' && parts.join('/') === 'dashboard/cleaning-validation') {
    return { status: 200, body: ok(dashboardCleaningExample.data, 'req_preview_dashboard_cleaning') }
  }

  if (
    parts[0] === 'matches' ||
    parts[0] === 'recommendations' ||
    parts[0] === 'learning-paths'
  ) {
    if (!analysisRoles.has(access.workspace.role)) {
      return fail(403, 'HTTP_403', '当前工作区角色没有运行分析的权限', 'req_preview_analysis_forbidden')
    }
  }

  if (parts[0] === 'matches') {
    const workspaceId = access.workspace.workspace_id

    if (method === 'GET' && parts.length === 1) {
      let filtered = [...matches.values()].filter((match) => match.workspace_id === workspaceId)
      const jobId = requestUrl.searchParams.get('job_id')
      const resumeId = requestUrl.searchParams.get('resume_id')
      const status = requestUrl.searchParams.get('status')
      if (jobId) filtered = filtered.filter((match) => match.target_job_id === jobId)
      if (resumeId) filtered = filtered.filter((match) => match.resume_id === resumeId)
      if (status) filtered = filtered.filter((match) => match.status === status)
      filtered.sort((left, right) => right.created_at.localeCompare(left.created_at))
      const items = filtered.map((match) => ({
        match_id: match.match_id,
        target_job_id: match.target_job_id,
        target_job_title: getMatchingJob(match.target_job_id)?.job_name ?? null,
        resume_id: match.resume_id,
        candidate_name: match.candidate_name,
        overall_score: match.overall_score,
        match_level: match.match_level,
        status: match.status,
        created_at: match.created_at,
      }))
      return { status: 200, body: ok(pageData(items, requestUrl), 'req_preview_matches') }
    }

    if (method === 'POST' && parts.length === 1) {
      const job = getMatchingJob(body.target_job_id)
      if (!job) return fail(404, 'JOB_NOT_FOUND', '岗位不存在', 'req_preview_match_job_missing')
      const candidateSkills = Array.isArray(body.candidate_skills) ? body.candidate_skills : []
      const hasResume = typeof body.resume_id === 'string' && body.resume_id.trim().length > 0
      const hasManualSkills = candidateSkills.length > 0
      if (hasResume === hasManualSkills) {
        return fail(400, 'VALIDATION_ERROR', '简历和人工技能必须且只能选择一种候选来源', 'req_preview_match_source')
      }
      if (hasManualSkills && candidateSkills.some((skill) =>
        !skill ||
        (typeof skill.skill_id !== 'string' || !skill.skill_id.trim()) &&
        (typeof skill.skill_name !== 'string' || !skill.skill_name.trim())
      )) {
        return fail(400, 'VALIDATION_ERROR', '人工技能必须提供技能编号或名称', 'req_preview_match_skill')
      }

      const resumeRecord = hasResume ? resumes.get(body.resume_id.trim()) : null
      if (
        hasResume &&
        (!resumeRecord ||
          resumeRecord.workspace_id !== workspaceId ||
          resumeRecord.detail.parse_status !== 'succeeded')
      ) {
        return fail(404, 'RESUME_NOT_FOUND', '简历不存在或未完成解析', 'req_preview_match_resume_missing')
      }

      const scored = scoreMockMatch(job, getCandidateSkills(body, resumeRecord))
      const timestamp = now()
      const matchId = nextId('match')
      const match = {
        workspace_id: workspaceId,
        match_id: matchId,
        target_job_id: job.job_id,
        resume_id: hasResume ? body.resume_id.trim() : null,
        candidate_name: typeof body.candidate_name === 'string' && body.candidate_name.trim()
          ? body.candidate_name.trim()
          : null,
        overall_score: scored.overallScore,
        match_level: matchLevel(scored.overallScore),
        dimension_scores: scored.dimensionScores,
        matched_skills: scored.matchedSkills,
        missing_skills: scored.missingSkills,
        advantage_skills: scored.advantageSkills,
        status: 'succeeded',
        error_message: null,
        evidence_report: scored.evidenceReport,
        interview_recommendation: scored.recommendation,
        eligibility_status: 'pass',
        recommendation_id: null,
        learning_path_id: null,
        created_at: timestamp,
        updated_at: timestamp,
      }
      matches.set(matchId, match)

      if (body.options?.include_recommendations === true) {
        match.recommendation_id = createMockRecommendation(match).recommendation_id
      }
      if (body.options?.include_learning_path === true) {
        match.learning_path_id = createMockLearningPath(match).learning_path_id
      }
      return { status: 201, body: ok(publicMatch(match), 'req_preview_match_created') }
    }

    if (parts.length === 3 && method === 'GET' && parts[2] === 'recommendation') {
      const match = matches.get(parts[1])
      if (!match || match.workspace_id !== workspaceId) {
        return fail(404, 'MATCH_NOT_FOUND', '匹配记录不存在', 'req_preview_match_missing')
      }
      const recommendationId = recommendationIdByMatch.get(`${workspaceId}:${match.match_id}`)
      const record = recommendationId ? recommendations.get(recommendationId) : null
      return record
        ? { status: 200, body: ok(record.data, 'req_preview_match_recommendation') }
        : fail(404, 'RECOMMENDATION_NOT_FOUND', '该匹配尚未生成改进建议', 'req_preview_match_recommendation_missing')
    }

    if (parts.length === 3 && method === 'GET' && parts[2] === 'learning-path') {
      const match = matches.get(parts[1])
      if (!match || match.workspace_id !== workspaceId) {
        return fail(404, 'MATCH_NOT_FOUND', '匹配记录不存在', 'req_preview_match_missing')
      }
      const learningPathId = learningPathIdByMatch.get(`${workspaceId}:${match.match_id}`)
      const record = learningPathId ? learningPaths.get(learningPathId) : null
      return record
        ? { status: 200, body: ok(record.data, 'req_preview_match_learning_path') }
        : fail(404, 'LEARNING_PATH_NOT_FOUND', '该匹配尚未生成学习路径', 'req_preview_match_learning_path_missing')
    }

    if (method === 'GET' && parts.length === 2) {
      const match = matches.get(parts[1])
      if (!match || match.workspace_id !== workspaceId) {
        return fail(404, 'MATCH_NOT_FOUND', '匹配记录不存在', 'req_preview_match_missing')
      }
      return { status: 200, body: ok(publicMatch(match), 'req_preview_match_detail') }
    }
  }

  if (parts[0] === 'recommendations') {
    const workspaceId = access.workspace.workspace_id
    if (method === 'POST' && parts.length === 1) {
      if (
        !isRequestObject(body) ||
        Object.keys(body).some((field) => !recommendationRequestFields.has(field)) ||
        typeof body.match_id !== 'string' ||
        !body.match_id.trim() ||
        !isOptionalNonEmptyString(body.target_job_id) ||
        (Object.hasOwn(body, 'max_items') && (
          typeof body.max_items !== 'number' ||
          !Number.isInteger(body.max_items) ||
          body.max_items < 1 ||
          body.max_items > 20
        ))
      ) {
        return fail(400, 'VALIDATION_ERROR', '请求参数不合法', 'req_preview_recommendation_validation')
      }
      const matchId = body.match_id.trim()
      const targetJobId = typeof body.target_job_id === 'string'
        ? body.target_job_id.trim()
        : null
      const match = matches.get(matchId)
      if (!match || match.workspace_id !== workspaceId || match.status !== 'succeeded') {
        return fail(404, 'MATCH_NOT_FOUND', '匹配记录不存在或未完成', 'req_preview_recommendation_match_missing')
      }
      if (targetJobId !== null && targetJobId !== match.target_job_id) {
        return fail(409, 'TARGET_JOB_MISMATCH', '目标岗位与匹配记录不一致', 'req_preview_recommendation_job_mismatch')
      }
      const maxItems = body.max_items ?? 5
      const data = createMockRecommendation(match, maxItems)
      match.recommendation_id = data.recommendation_id
      match.updated_at = now()
      return { status: 201, body: ok(data, 'req_preview_recommendation_created') }
    }
    if (method === 'GET' && parts.length === 2) {
      const record = recommendations.get(parts[1])
      return record && record.workspace_id === workspaceId
        ? { status: 200, body: ok(record.data, 'req_preview_recommendation_detail') }
        : fail(404, 'RECOMMENDATION_NOT_FOUND', '建议不存在', 'req_preview_recommendation_missing')
    }
  }

  if (parts[0] === 'learning-paths') {
    const workspaceId = access.workspace.workspace_id
    if (method === 'POST' && parts.length === 1) {
      if (
        !isRequestObject(body) ||
        Object.keys(body).some((field) => !learningPathRequestFields.has(field)) ||
        typeof body.match_id !== 'string' ||
        !body.match_id.trim() ||
        !isOptionalNonEmptyString(body.target_job_id)
      ) {
        return fail(400, 'VALIDATION_ERROR', '请求参数不合法', 'req_preview_path_validation')
      }
      const matchId = body.match_id.trim()
      const targetJobId = typeof body.target_job_id === 'string'
        ? body.target_job_id.trim()
        : null
      const match = matches.get(matchId)
      if (!match || match.workspace_id !== workspaceId || match.status !== 'succeeded') {
        return fail(404, 'MATCH_NOT_FOUND', '匹配记录不存在或未完成', 'req_preview_path_match_missing')
      }
      if (targetJobId !== null && targetJobId !== match.target_job_id) {
        return fail(409, 'TARGET_JOB_MISMATCH', '目标岗位与匹配记录不一致', 'req_preview_path_job_mismatch')
      }
      const data = createMockLearningPath(match)
      match.learning_path_id = data.learning_path_id
      match.updated_at = now()
      return { status: 201, body: ok(data, 'req_preview_path_created') }
    }
    if (method === 'GET' && parts.length === 2) {
      const record = learningPaths.get(parts[1])
      return record && record.workspace_id === workspaceId
        ? { status: 200, body: ok(record.data, 'req_preview_path_detail') }
        : fail(404, 'LEARNING_PATH_NOT_FOUND', '学习路径不存在', 'req_preview_path_missing')
    }
  }

  if (parts[0] === 'resume-workbench') {
    const workspaceResumeEntries = [...resumes.entries()].filter(
      ([, record]) => record.workspace_id === access.workspace.workspace_id,
    )

    if (method === 'GET' && parts.join('/') === 'resume-workbench/jobs') {
      const query = (requestUrl.searchParams.get('query') ?? '').trim().toLocaleLowerCase()
      const graphJobs = jobs
        .filter(() => access.workspace.workspace_id === 'ws_preview_primary')
        .filter((job) => job.status === 'published')
        .filter((job) => query === '' || job.job_name.toLocaleLowerCase().includes(query))
        .map((job) => ({
          id: job.job_id,
          name: job.job_name,
          graph_version: 'preview-graph-v1',
          required_count: 3,
          must_count: 2,
          bonus_count: 1,
          estimated_score: null,
        }))
      return {
        status: 200,
        body: ok(pageData(graphJobs, requestUrl), 'req_preview_resume_workbench_jobs'),
      }
    }

    if (!reviewEditRoles.has(access.workspace.role)) {
      return fail(403, 'HTTP_403', '当前工作区角色没有管理简历的权限', 'req_preview_resume_workbench_forbidden')
    }

    if (method === 'GET' && parts.join('/') === 'resume-workbench/talents') {
      const currentMs = Date.now()
      const keyword = (requestUrl.searchParams.get('keyword') ?? '').trim().toLocaleLowerCase()
      const skillFilter = (requestUrl.searchParams.get('skill') ?? '').trim().toLocaleLowerCase()
      const jobFilter = (requestUrl.searchParams.get('job') ?? '').trim().toLocaleLowerCase()
      const items = workspaceResumeEntries
        .filter(([, record]) => previewResumeSucceeded(record, currentMs))
        .map(([resumeId, record]) => {
          const detail = previewResumeDetail(record, currentMs)
          const skills = detail.candidate_profile?.skills ?? []
          const latestMatch = previewTalentMatches(resumeId, access.workspace.workspace_id)[0]
          const targetJob = latestMatch
            ? (getMatchingJob(latestMatch.target_job_id)?.job_name ?? latestMatch.target_job_id)
            : null
          return {
            id: resumeId,
            name: detail.candidate_name ?? previewResumeCandidateName(detail.file_name, detail.candidate_profile),
            target_job: targetJob,
            top_skills: skills.slice(0, 5).map((skill) => skill.skill_name),
            skill_total: skills.length,
            confidence: detail.candidate_profile?.overall_confidence ?? null,
            manual_confirmed: false,
            last_score: latestMatch ? Math.round(clampScore(latestMatch.overall_score) * 100) : null,
            imported_at: record.ready_at,
          }
        })
        .filter((item) => (
          (!keyword || item.name?.toLocaleLowerCase().includes(keyword))
          && (!skillFilter || item.top_skills.some((skill) => skill.toLocaleLowerCase().includes(skillFilter)))
          && (!jobFilter || item.target_job?.toLocaleLowerCase().includes(jobFilter))
        ))
        .sort((left, right) => right.imported_at.localeCompare(left.imported_at))
      return {
        status: 200,
        body: ok({
          ...pageData(items, requestUrl),
          snapshot_limit: resumeWorkbenchSnapshotLimit,
          snapshot_truncated: false,
          match_snapshot_limit: resumeWorkbenchSnapshotLimit,
          match_snapshot_truncated: false,
        }, 'req_preview_resume_workbench_talents'),
      }
    }

    if (method === 'GET' && parts[1] === 'talents' && parts[2] && parts.length === 3) {
      const record = resumes.get(parts[2])
      if (
        !record
        || record.workspace_id !== access.workspace.workspace_id
        || !previewResumeSucceeded(record)
      ) {
        return fail(404, 'RESUME_NOT_FOUND', '简历不存在', 'req_preview_resume_workbench_talent_missing')
      }
      const detail = previewResumeDetail(record)
      const profile = detail.candidate_profile
      const grouped = new Map()
      for (const skill of profile?.skills ?? []) {
        const label = skill.category || '其他技能'
        const values = grouped.get(label) ?? []
        values.push({
          name: skill.skill_name,
          level: previewTalentSkillLevel(skill.level),
          evidence_count: skill.evidence_segment_ids?.length ?? 0,
          evidence_snippet: skill.evidence_text || null,
          normalization_path: (skill.mapped_job_skills ?? []).map((mapping) => mapping.skill_id),
        })
        grouped.set(label, values)
      }
      const education = profile?.education ?? []
      const firstEducation = education[0] ?? {}
      const degree = typeof firstEducation.degree === 'string'
        ? firstEducation.degree
        : null
      const years = profile?.work_experience_years ?? null
      const versions = ensurePreviewResumeVersions(record)
      const history = previewTalentMatches(parts[2], access.workspace.workspace_id)
      const latestMatch = history[0] ?? null
      const latestGaps = latestMatch ? previewRequirementGaps(latestMatch) : null
      const targetJob = latestMatch
        ? (getMatchingJob(latestMatch.target_job_id)?.job_name ?? latestMatch.target_job_id)
        : null
      return {
        status: 200,
        body: ok({
          id: parts[2],
          name: detail.candidate_name ?? previewResumeCandidateName(detail.file_name, profile),
          status_label: '已入库',
          confidence: profile?.overall_confidence ?? null,
          manual_confirmed: false,
          degree,
          years_label: years === null ? '工作年限未知' : `${years} 年经验`,
          work_experience_years: years,
          city: null,
          target_job: targetJob,
          skill_total: profile?.skills?.length ?? 0,
          skill_groups: [...grouped.entries()].map(([label, skills]) => ({ label, skills })),
          versions: [...versions]
            .sort((left, right) => right.run_no - left.run_no)
            .map((version) => ({
              version: `v${version.run_no}`,
              date: version.created_at,
              confidence: version.overall_confidence,
              current: version.parse_run_id === record.parse_run_id,
              parse_run_id: version.parse_run_id,
              status: version.parse_status,
            })),
          history_reports: history.map((match) => ({
            report_id: match.match_id,
            job_name: getMatchingJob(match.target_job_id)?.job_name ?? match.target_job_id,
            score: Math.round(clampScore(match.overall_score) * 100),
            date: match.created_at,
          })),
          history_truncated: false,
          history_limit: 100,
          latest_report: latestMatch && latestGaps ? {
            report_id: latestMatch.match_id,
            score: Math.round(clampScore(latestMatch.overall_score) * 100),
            job_name: targetJob,
            missing: latestGaps.missing.length,
            improve: latestGaps.improve.length,
            owned: latestGaps.owned.length,
          } : null,
        }, 'req_preview_resume_workbench_talent'),
      }
    }

    if (method === 'GET' && parts.join('/') === 'resume-workbench/queue') {
      const pageQuery = previewIntegerQuery(requestUrl, 'page', 1, 1)
      const pageSizeQuery = previewIntegerQuery(requestUrl, 'page_size', 20, 1, 100)
      const statusFilter = requestUrl.searchParams.get('status')
      const rawKeyword = requestUrl.searchParams.get('keyword')
      if (
        !pageQuery.valid
        || !pageSizeQuery.valid
        || (statusFilter !== null && !resumeQueueStatuses.has(statusFilter))
        || (rawKeyword !== null && rawKeyword.length > 200)
      ) {
        return fail(
          400,
          'VALIDATION_ERROR',
          '请求参数不合法',
          'req_preview_resume_workbench_queue_validation',
        )
      }
      const currentMs = Date.now()
      const orderedEntries = workspaceResumeEntries
        .sort(([, left], [, right]) => right.submitted_at.localeCompare(left.submitted_at))
      const snapshotTruncated = orderedEntries.length > resumeWorkbenchSnapshotLimit
      const allItems = orderedEntries
        .slice(0, resumeWorkbenchSnapshotLimit)
        .map(([resumeId, record]) => previewResumeQueueItem(resumeId, record, currentMs))
      const counts = {
        all: allItems.length,
        parsing: allItems.filter((item) => item.status === 'waiting' || item.status === 'parsing').length,
        confirmed: allItems.filter((item) => item.status === 'confirmed').length,
        failed: allItems.filter((item) => item.status === 'failed').length,
      }
      const keyword = (rawKeyword ?? '').trim().toLocaleLowerCase()
      const filtered = allItems.filter((item) => {
        const statusMatches = statusFilter === null
          || (statusFilter === 'parsing'
            ? item.status === 'waiting' || item.status === 'parsing'
            : item.status === statusFilter)
        const keywordMatches = keyword === ''
          || item.resume_id.toLocaleLowerCase().includes(keyword)
          || item.file_name.toLocaleLowerCase().includes(keyword)
          || item.candidate_name?.toLocaleLowerCase().includes(keyword)
        return statusMatches && keywordMatches
      })
      return {
        status: 200,
        body: ok({
          ...pageData(filtered, requestUrl),
          counts,
          snapshot_limit: resumeWorkbenchSnapshotLimit,
          snapshot_truncated: snapshotTruncated,
        }, 'req_preview_resume_workbench_queue'),
      }
    }

    if (method === 'GET' && parts.join('/') === 'resume-workbench/stats/today') {
      const timezone = requestUrl.searchParams.get('timezone') ?? 'Asia/Shanghai'
      if (timezone.length < 1 || timezone.length > 100) {
        return fail(
          400,
          'VALIDATION_ERROR',
          '请求参数不合法',
          'req_preview_resume_workbench_stats_validation',
        )
      }
      try {
        new Intl.DateTimeFormat('en-US', { timeZone: timezone }).format()
      } catch {
        return fail(
          400,
          'INVALID_TIMEZONE',
          '无效时区',
          'req_preview_resume_workbench_stats_timezone',
        )
      }
      const currentMs = Date.now()
      const today = previewTimeZoneDateKey(currentMs, timezone)
      const todayEntries = workspaceResumeEntries.filter(([, record]) =>
        previewTimeZoneDateKey(record.submitted_at_ms, timezone) === today)
      const orderedEntries = todayEntries
        .sort(([, left], [, right]) => right.submitted_at.localeCompare(left.submitted_at))
      const snapshotTruncated = orderedEntries.length > resumeWorkbenchSnapshotLimit
      const items = orderedEntries
        .slice(0, resumeWorkbenchSnapshotLimit)
        .map(([resumeId, record]) => previewResumeQueueItem(resumeId, record, currentMs))
      const completed = items.filter((item) =>
        item.status === 'confirmed' || item.status === 'failed')
      const succeeded = completed.filter((item) => item.status === 'confirmed')
      return {
        status: 200,
        body: ok({
          parsed_count: items.length,
          imported_count: succeeded.length,
          success_rate: completed.length === 0 ? null : succeeded.length / completed.length,
          avg_seconds: succeeded.length === 0 ? null : 4.2,
          snapshot_limit: resumeWorkbenchSnapshotLimit,
          snapshot_truncated: snapshotTruncated,
        }, 'req_preview_resume_workbench_stats'),
      }
    }
  }

  if (parts[0] === 'resumes') {
    if (!reviewEditRoles.has(access.workspace.role)) {
      return fail(403, 'HTTP_403', '当前工作区角色没有管理简历的权限', 'req_preview_resume_forbidden')
    }

    if (method === 'POST' && parts[1] === 'parse' && parts.length === 2) {
      const parsedSettings = resolvePreviewResumeParseSettings(body)
      if (!parsedSettings.valid) {
        return fail(
          400,
          'VALIDATION_ERROR',
          'settings 必须是合法解析设置',
          'req_preview_resume_settings_validation',
        )
      }
      const batchMode = Array.isArray(body?.files) && body.files.length > 0
      const uploadedFiles = [
        ...(batchMode ? body.files : []),
        ...(body?.file ? [body.file] : []),
      ]
      if (uploadedFiles.length === 0) {
        return fail(
          400,
          'VALIDATION_ERROR',
          '至少上传一份简历文件',
          'req_preview_resume_validation',
        )
      }
      if (uploadedFiles.length > maxResumeUploadFiles) {
        return fail(
          400,
          'TOO_MANY_FILES',
          '单次最多上传 50 份简历',
          'req_preview_resume_too_many',
        )
      }
      const rejected = []
      const accepted = []
      for (const file of uploadedFiles) {
        const uploadError = previewResumeUploadError(file)
        if (uploadError !== null) {
          if (!batchMode) {
            return fail(
              uploadError.status,
              uploadError.code,
              uploadError.message,
              'req_preview_resume_upload_error',
            )
          }
          rejected.push({
            file_name: file?.name || '未命名文件',
            reason: uploadError.message,
          })
          continue
        }

        const resumeId = nextId('resume')
        const parseRunId = nextId('rprun')
        const submittedAtMs = Date.now()
        const readyAtMs = submittedAtMs + resumeSettleMs
        const timestamp = new Date(submittedAtMs).toISOString()
        const readyAt = new Date(readyAtMs).toISOString()
        resumes.set(resumeId, {
          workspace_id: access.workspace.workspace_id,
          submitted_at: timestamp,
          submitted_at_ms: submittedAtMs,
          ready_at: readyAt,
          ready_at_ms: readyAtMs,
          parse_run_id: parseRunId,
          detail: {
            ...structuredClone(resumeExample.data),
            resume_id: resumeId,
            file_name: file.name,
            parse_status: 'pending',
            parse_run_id: parseRunId,
            run_no: 1,
            candidate_profile: null,
            warnings: [],
            failure: null,
            latest_run: {
              parse_run_id: parseRunId,
              run_no: 1,
              parse_status: 'pending',
              stage: 'queued',
              stage_label: '等待解析',
              progress: 0,
              completed_stages: [],
              stage_updated_at: timestamp,
              state_version: 0,
              attempt_count: 0,
              retry_count: 0,
              max_retries: 2,
              retryable: false,
              latency_ms: null,
              started_at: null,
              finished_at: null,
              review_status: 'pending',
              review_revision: 0,
              ...parsedSettings.settings,
              trigger: 'upload',
            },
          },
          parse_settings: parsedSettings.settings,
          candidate_profile: structuredClone(resumeExample.data.candidate_profile),
          warnings: structuredClone(resumeExample.data.warnings ?? []),
        })
        accepted.push({
          id: resumeId,
          resume_id: resumeId,
          parse_run_id: parseRunId,
          file_name: file.name,
          status: 'waiting',
          progress: 0,
          stage: 'queued',
          stage_label: '等待解析',
          queue_position: null,
        })
      }
      const data = batchMode
        ? { accepted: accepted.length, rejected, items: accepted }
        : {
            resume_id: accepted[0].resume_id,
            file_name: accepted[0].file_name,
            parse_status: 'pending',
            parse_run_id: accepted[0].parse_run_id,
            run_no: 1,
          }
      return {
        status: 202,
        body: ok(data, 'req_preview_resume_accepted'),
      }
    }

    if (parts[1] && parts[2] === 'versions') {
      const record = resumes.get(parts[1])
      if (!record || record.workspace_id !== access.workspace.workspace_id) {
        return fail(404, 'RESUME_NOT_FOUND', '简历解析结果不存在', 'req_preview_resume_missing')
      }
      if (!previewResumeSucceeded(record)) {
        return fail(409, 'RESUME_PARSE_NOT_READY', '简历尚未完成解析', 'req_preview_resume_not_ready')
      }
      const versions = ensurePreviewResumeVersions(record)

      if (parts.length === 3 && method === 'GET') {
        const items = [...versions]
          .sort((left, right) => right.run_no - left.run_no)
          .map((version) => previewResumeVersionSummary(record, version))
        return { status: 200, body: ok({ items }, 'req_preview_resume_versions') }
      }

      if (parts.length === 3 && method === 'POST') {
        const valid = isRequestObject(body)
          && typeof body.candidate_name === 'string'
          && Boolean(body.candidate_name.trim())
          && typeof body.work_experience_years === 'number'
          && Number.isFinite(body.work_experience_years)
          && body.work_experience_years >= 0
          && Array.isArray(body.education)
          && body.education.every((item) => isResumeEditEntry(item, EDUCATION_EDIT_FIELDS))
          && Array.isArray(body.work_experiences)
          && body.work_experiences.every((item) => isResumeEditEntry(item, WORK_EXPERIENCE_EDIT_FIELDS))
          && Array.isArray(body.project_experiences)
          && body.project_experiences.every((item) => isResumeEditEntry(item, PROJECT_EXPERIENCE_EDIT_FIELDS))
          && Array.isArray(body.skills)
          && body.skills.every((skill) => (
            isRequestObject(skill)
            && typeof skill.name === 'string'
            && Boolean(skill.name.trim())
            && (skill.level === null || typeof skill.level === 'string')
          ))
          && typeof body.change_reason === 'string'
          && Boolean(body.change_reason.trim())
          && typeof body.expected_parse_run_id === 'string'
        if (!valid) {
          return fail(400, 'VALIDATION_ERROR', '请求参数不合法', 'req_preview_resume_edit_validation')
        }
        if (body.expected_parse_run_id !== record.parse_run_id) {
          return fail(409, 'RESUME_VERSION_CONFLICT', '当前简历版本已变化，请刷新后重试', 'req_preview_resume_edit_conflict')
        }
        const current = previewResumeDetail(record)
        const currentProfile = current.candidate_profile ?? {}
        const profile = {
          ...structuredClone(currentProfile),
          education: mergeResumeEditEntries(body.education, currentProfile.education, EDUCATION_EDIT_FIELDS),
          work_experience_years: body.work_experience_years,
          work_experiences: mergeResumeEditEntries(body.work_experiences, currentProfile.work_experiences, WORK_EXPERIENCE_EDIT_FIELDS),
          project_experiences: mergeResumeEditEntries(body.project_experiences, currentProfile.project_experiences, PROJECT_EXPERIENCE_EDIT_FIELDS),
          skills: body.skills.map(previewEditedSkill),
          warnings: [],
        }
        const mutation = publishPreviewResumeVersion(
          record,
          current,
          body.change_reason.trim(),
          'edit',
          body.candidate_name.trim(),
          profile,
        )
        return { status: 201, body: ok(mutation, 'req_preview_resume_edited') }
      }

      const requestedRunNo = Number(parts[3])
      const version = Number.isInteger(requestedRunNo)
        ? versions.find((item) => item.run_no === requestedRunNo)
        : null
      if (!version) {
        return fail(404, 'RESUME_VERSION_NOT_FOUND', '简历版本不存在', 'req_preview_resume_version_missing')
      }
      if (parts.length === 4 && method === 'GET') {
        return { status: 200, body: ok(structuredClone(version.snapshot), 'req_preview_resume_version') }
      }
      if (parts.length === 5 && parts[4] === 'restore' && method === 'POST') {
        if (!isRequestObject(body) || typeof body.change_reason !== 'string' || !body.change_reason.trim()) {
          return fail(400, 'VALIDATION_ERROR', '恢复说明不能为空', 'req_preview_resume_restore_validation')
        }
        const source = structuredClone(version.snapshot)
        const mutation = publishPreviewResumeVersion(
          record,
          source,
          body.change_reason.trim(),
          'restore',
          source.candidate_name ?? previewResumeCandidateName(source.file_name, source.candidate_profile),
          source.candidate_profile,
        )
        return { status: 201, body: ok(mutation, 'req_preview_resume_restored') }
      }
    }

    if (parts.length === 2) {
      const record = resumes.get(parts[1])
      if (!record || record.workspace_id !== access.workspace.workspace_id) {
        return fail(404, 'RESUME_NOT_FOUND', '简历解析结果不存在', 'req_preview_resume_missing')
      }
      if (method === 'GET') {
        return {
          status: 200,
          body: ok(previewResumeDetail(record), 'req_preview_resume_detail'),
        }
      }
      if (method === 'DELETE') {
        resumes.delete(parts[1])
        return { status: 204 }
      }
    }
  }

  if (parts[0] === 'data-sources') {
    if (parts.length === 2 && method === 'PUT') {
      const source = dataSources.find((item) => item.source_id === parts[1])
      if (!source) return fail(404, 'DATA_SOURCE_NOT_FOUND', '指定的数据源不存在')
      const required = ['name', 'source_type', 'trust_level', 'allowed_domains', 'crawl_enabled', 'crawl_interval_seconds', 'endpoints']
      if (required.some((field) => !(field in body))) {
        return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
      }
      const existingEndpoints = new Map((source.endpoints ?? []).map((endpoint) => [endpoint.endpoint_id, endpoint]))
      const endpoints = body.endpoints.map((endpoint) => {
        const existing = endpoint.endpoint_id ? existingEndpoints.get(endpoint.endpoint_id) : null
        return {
          endpoint_id: existing?.endpoint_id ?? nextId('endpoint'),
          name: endpoint.name,
          url: endpoint.url,
          endpoint_type: endpoint.endpoint_type,
          fetch_mode: endpoint.fetch_mode,
          scope_json: endpoint.scope,
          priority: endpoint.priority,
          enabled: endpoint.enabled,
          endpoint_status: endpoint.enabled ? (existing?.endpoint_status ?? 'pending') : 'disabled',
        }
      })
      Object.assign(source, {
        name: body.name,
        source_type: body.source_type,
        base_url: body.base_url,
        license: body.license,
        trust_level: body.trust_level,
        description: body.description,
        allowed_domains: body.allowed_domains,
        crawl_enabled: body.crawl_enabled,
        crawl_interval_seconds: body.crawl_interval_seconds,
        endpoints,
        probe_run_id: null,
      })
      return { status: 200, body: ok(source, 'req_preview_source_updated') }
    }
    if (parts.length === 2 && method === 'DELETE') {
      const index = dataSources.findIndex((item) => item.source_id === parts[1])
      if (index < 0) return fail(404, 'DATA_SOURCE_NOT_FOUND', '指定的数据源不存在')
      dataSources.splice(index, 1)
      return { status: 204 }
    }
    if (
      method === 'POST' &&
      parts.length === 3 &&
      (parts[2] === 'archive' || parts[2] === 'unarchive')
    ) {
      const source = dataSources.find((item) => item.source_id === parts[1])
      if (!source) return fail(404, 'DATA_SOURCE_NOT_FOUND', '指定的数据源不存在')
      if (parts[2] === 'archive') {
        source.status_before_archive = source.status
        source.status = 'archived'
        source.archived_at = now()
      } else {
        if (source.status !== 'archived') {
          return fail(409, 'DATA_SOURCE_INVALID_TRANSITION', '只有已归档的数据源可以取消归档')
        }
        source.status = source.status_before_archive ?? 'active'
        source.status_before_archive = null
        source.archived_at = null
      }
      return {
        status: 200,
        body: ok({
          source_id: source.source_id,
          status: source.status,
          affected_job_count: 0,
          shared_job_count: 0,
        }, 'req_preview_source_lifecycle'),
      }
    }
    if (
      method === 'POST' &&
      parts.length === 3 &&
      (parts[2] === 'probe' || parts[2] === 'reprofile')
    ) {
      const source = dataSources.find((item) => item.source_id === parts[1])
      if (!source) return fail(404, 'DATA_SOURCE_NOT_FOUND', '指定的数据源不存在')
      if (!source.endpoints?.some((endpoint) => endpoint.enabled)) {
        return fail(400, 'DATA_SOURCE_CRAWL_CONFIG_INVALID', '数据源没有启用的岗位入口')
      }
      const run = createPreviewDiscoveryRun(
        source,
        parts[2] === 'probe' ? 'probe' : 'reprofile',
        parts[2] === 'probe' ? 'manual_probe' : 'manual_reprofile',
      )
      source.status = 'pending_probe'
      return { status: 202, body: ok({ run_id: run.run_id, status: run.status }, 'req_preview_crawl_accepted') }
    }
    if (method === 'POST' && parts.length === 3 && parts[2] === 'discovery-runs') {
      const source = dataSources.find((item) => item.source_id === parts[1])
      if (!source) return fail(404, 'DATA_SOURCE_NOT_FOUND', '指定的数据源不存在')
      if (!source.crawl_enabled || !source.active_profile_id) {
        return fail(400, 'DATA_SOURCE_NOT_READY', '数据源尚未完成入口探测')
      }
      const runType = ['incremental', 'extended', 'full'].includes(body.run_type)
        ? body.run_type
        : 'incremental'
      const run = createPreviewDiscoveryRun(source, runType, body.reason ?? 'manual')
      return { status: 202, body: ok({ run_id: run.run_id, status: run.status }, 'req_preview_crawl_accepted') }
    }
    if (method === 'GET' && parts.length === 1) {
      const sourceType = requestUrl.searchParams.get('source_type')
      const filtered = sourceType ? dataSources.filter((item) => item.source_type === sourceType) : dataSources
      return { status: 200, body: ok(pageData(filtered, requestUrl), 'req_preview_sources') }
    }
    if (method === 'POST' && parts.length === 1) {
      if (!body.name || !body.source_type || !body.trust_level) return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
      const duplicate = dataSources.some((item) => item.name === body.name && item.source_type === body.source_type)
      if (duplicate) return fail(409, 'DATA_SOURCE_ALREADY_EXISTS', '同名且同类型的数据源已存在')
      const endpoints = Array.isArray(body.endpoints)
        ? body.endpoints.map((endpoint) => ({
            endpoint_id: nextId('endpoint'),
            name: endpoint.name,
            url: endpoint.url,
            endpoint_type: endpoint.endpoint_type ?? 'auto',
            fetch_mode: endpoint.fetch_mode ?? 'auto',
            scope_json: endpoint.scope ?? {},
            priority: endpoint.priority ?? 100,
            enabled: endpoint.enabled !== false,
            endpoint_status: 'pending',
          }))
        : []
      const crawlEnabled = body.crawl_enabled === true
      const source = {
        source_id: nextId('src'),
        name: body.name,
        source_type: body.source_type,
        base_url: body.base_url ?? null,
        license: body.license ?? null,
        trust_level: body.trust_level,
        description: body.description ?? null,
        status: crawlEnabled ? 'pending_probe' : 'active',
        allowed_domains: body.allowed_domains ?? [],
        crawl_enabled: crawlEnabled,
        crawl_interval_seconds: body.crawl_interval_seconds ?? 3600,
        active_profile_id: null,
        health_score: 1,
        consecutive_failures: 0,
        last_probe_at: null,
        last_discovery_at: null,
        last_success_at: null,
        next_discovery_at: null,
        archived_at: null,
        endpoints,
        probe_run_id: null,
      }
      dataSources.unshift(source)
      if (crawlEnabled && endpoints.some((endpoint) => endpoint.enabled)) {
        const run = createPreviewDiscoveryRun(source, 'probe', 'source_created')
        source.probe_run_id = run.run_id
      }
      return { status: 201, body: ok(source, 'req_preview_source_created') }
    }
  }

  if (parts[0] === 'discovery-runs' && method === 'GET' && parts.length === 1) {
    const status = requestUrl.searchParams.get('status')
    const sourceId = requestUrl.searchParams.get('source_id')
    const keyword = requestUrl.searchParams.get('keyword')?.trim().toLocaleLowerCase('zh-CN')
    let filtered = [
      ...discoveryRunRecordSeeds,
      ...Array.from(discoveryRuns.values())
        .map((record) => record.run)
        .filter((run) => ['incremental', 'extended', 'full'].includes(run.run_type))
        .map(discoveryRunRecordView),
    ].sort((left, right) => String(right.created_at).localeCompare(String(left.created_at)))
    if (status) filtered = filtered.filter((run) => run.status === status)
    if (sourceId) {
      const sourceName = dataSources.find((source) => source.source_id === sourceId)?.name
      filtered = sourceName
        ? filtered.filter((run) => run.source_name === sourceName)
        : []
    }
    if (keyword) {
      filtered = filtered.filter((run) => {
        return [run.source_name, run.reason].some((value) => (
          value?.toLocaleLowerCase('zh-CN').includes(keyword)
        ))
      })
    }
    return {
      status: 200,
      body: ok(pageData(filtered, requestUrl), 'req_preview_discovery_runs'),
    }
  }

  if (parts[0] === 'discovery-runs' && method === 'GET' && parts.length === 2) {
    const run = readPreviewDiscoveryRun(parts[1])
    if (!run) return fail(404, 'DISCOVERY_RUN_NOT_FOUND', '指定的运行不存在')
    return { status: 200, body: ok(run, 'req_preview_crawl_run') }
  }

  if (parts[0] === 'imports') {
    if (method === 'GET' && parts.length === 1) {
      let filtered = imports.filter((item) => item.deleted_at === null)
      const status = requestUrl.searchParams.get('status')
      const sourceId = requestUrl.searchParams.get('source_id')
      if (status) filtered = filtered.filter((item) => item.status === status)
      if (sourceId) filtered = filtered.filter((item) => item.source_id === sourceId)
      filtered.sort((left, right) => {
        const leftReviewPriority = left.review_status === 'pending' ? 0 : 1
        const rightReviewPriority = right.review_status === 'pending' ? 0 : 1
        return (
          leftReviewPriority - rightReviewPriority ||
          String(left.created_at).localeCompare(String(right.created_at)) ||
          String(left.task_id).localeCompare(String(right.task_id))
        )
      })
      return {
        status: 200,
        body: ok(
          pageData(filtered.map(importTaskSummaryView), requestUrl),
          'req_preview_imports',
        ),
      }
    }
    if (method === 'DELETE' && parts.length === 1) {
      const timestamp = now()
      const visible = imports.filter((item) => item.deleted_at === null)
      for (const task of visible) task.deleted_at = timestamp
      return {
        status: 200,
        body: ok({ deleted_count: visible.length, deleted_at: timestamp }, 'req_preview_imports_cleared'),
      }
    }
    if (method === 'POST' && parts.length === 2 && parts[1] === 'cancel') {
      if (
        !isRequestObject(body) ||
        !Array.isArray(body.task_ids) ||
        body.task_ids.length === 0 ||
        body.task_ids.length > 100 ||
        body.task_ids.some((taskId) => (
          typeof taskId !== 'string' || taskId.trim().length === 0 || taskId.trim().length > 200
        ))
      ) {
        return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
      }
      const taskIds = body.task_ids.map((taskId) => taskId.trim())
      if (new Set(taskIds).size !== taskIds.length) {
        return fail(400, 'VALIDATION_ERROR', 'task_ids 不能重复')
      }
      const cancelledTaskIds = []
      const skippedTaskIds = []
      for (const taskId of taskIds) {
        const task = findVisibleImportTask(taskId)
        if (!task || !isCancellableImportTask(task)) {
          skippedTaskIds.push(taskId)
          continue
        }
        cancelPreviewImportTask(task)
        cancelledTaskIds.push(taskId)
      }
      return {
        status: 200,
        body: ok({
          requested_count: taskIds.length,
          cancelled_count: cancelledTaskIds.length,
          skipped_count: skippedTaskIds.length,
          cancelled_task_ids: cancelledTaskIds,
          skipped_task_ids: skippedTaskIds,
        }, 'req_preview_imports_cancelled'),
      }
    }
    if (method === 'POST' && parts[1] === 'job-postings') {
      if (!body.source_id || !Array.isArray(body.items) || body.items.length === 0) return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
      if (!dataSources.some((item) => item.source_id === body.source_id)) return fail(404, 'DATA_SOURCE_NOT_FOUND', '指定的数据源不存在')
      const timestamp = now()
      const task = {
        task_id: nextId('task_import'),
        source_id: body.source_id,
        task_type: 'import_job_postings',
        status: 'succeeded',
        progress: 1,
        origin: 'manual',
        review_status: 'not_required',
        discovery_run_id: null,
        discovery_run_count: 0,
        reviewed_by_actor_id: null,
        reviewed_at: null,
        accepted_count: body.items.length,
        rejected_count: 0,
        processed_count: body.items.length,
        failed_count: 0,
        message: '本地演示任务已完成',
        created_at: timestamp,
        updated_at: timestamp,
        deleted_at: null,
      }
      imports.push(task)
      importItemsByTask.set(task.task_id, body.items.map((item) => ({
        item_id: sequence++,
        raw_posting_id: nextId('raw_job'),
        candidate_id: null,
        external_id: item.external_id,
        title: item.title,
        location: item.location ?? null,
        source_url: item.url ?? null,
        published_at: item.published_at ?? null,
        status: 'succeeded',
        error_code: null,
        error_message: null,
        created_at: timestamp,
        updated_at: timestamp,
        quality_scores: null,
      })))
      return { status: 202, body: ok({ task_id: task.task_id, status: task.status, accepted_count: task.accepted_count, rejected_count: 0 }, 'req_preview_import_accepted') }
    }
    if (parts[1] && method === 'POST' && parts[2] === 'cancel') {
      const task = findVisibleImportTask(parts[1])
      if (!task) return fail(404, 'IMPORT_TASK_NOT_FOUND', '导入任务不存在')
      if (!isCancellableImportTask(task)) return fail(409, 'IMPORT_TASK_NOT_CANCELLABLE', '只有等待处理或处理中的实际导入任务可以取消')
      cancelPreviewImportTask(task)
      return { status: 200, body: ok({ task_id: task.task_id, status: task.status }, 'req_preview_import_cancelled') }
    }
    if (parts[1] && method === 'GET' && parts.length === 2) {
      const task = findVisibleImportTask(parts[1])
      if (!task) return fail(404, 'IMPORT_TASK_NOT_FOUND', '导入任务不存在')
      const result = task.status === 'succeeded'
        ? { created_count: task.processed_count - task.failed_count, rejected_count: task.rejected_count }
        : null
      return {
        status: 200,
        body: ok({
          task_id: task.task_id,
          task_type: task.task_type,
          status: task.status,
          progress: task.progress,
          origin: task.origin,
          review_status: task.review_status,
          discovery_run_id: task.discovery_run_id,
          discovery_run_count: task.discovery_run_count,
          reviewed_by_actor_id: task.reviewed_by_actor_id,
          reviewed_at: task.reviewed_at,
          message: task.message,
          result_id: null,
          result,
          created_at: task.created_at,
          updated_at: task.updated_at,
        }, 'req_preview_import_detail'),
      }
    }
    if (parts[1] && method === 'GET' && parts[2] === 'items') {
      const task = findVisibleImportTask(parts[1])
      if (!task) return fail(404, 'IMPORT_TASK_NOT_FOUND', '导入任务不存在')
      let items = importItemsByTask.get(task.task_id) ?? []
      const status = requestUrl.searchParams.get('status')
      if (status) items = items.filter((item) => item.status === status)
      return { status: 200, body: ok(pageData(items, requestUrl), 'req_preview_import_items') }
    }
    if (parts[1] && method === 'POST' && parts[2] === 'review') {
      const task = findVisibleImportTask(parts[1])
      if (!task) return fail(404, 'IMPORT_TASK_NOT_FOUND', '导入任务不存在')
      if (!reviewEditRoles.has(access.workspace.role)) {
        return fail(403, 'HTTP_403', '当前角色不能提交岗位发现导入决定')
      }
      if (task.origin !== 'discovery' || task.review_status !== 'pending') {
        return fail(409, 'IMPORT_TASK_NOT_REVIEWABLE', '任务已不在等待人工确认状态')
      }
      const selectionMode = isRequestObject(body)
        ? body.selection_mode ?? 'selected'
        : 'selected'
      const requestedItemIds = isRequestObject(body)
        ? body.selected_item_ids ?? []
        : []
      if (
        !isRequestObject(body) ||
        !['approve', 'reject'].includes(body.decision) ||
        !['selected', 'all'].includes(selectionMode) ||
        !Array.isArray(requestedItemIds) ||
        new Set(requestedItemIds).size !== requestedItemIds.length
      ) {
        return fail(400, 'IMPORT_REVIEW_SELECTION_INVALID', '请求中的岗位选择不合法')
      }
      const items = importItemsByTask.get(task.task_id) ?? []
      const availableItemIds = new Set(items.map((item) => item.item_id))
      const selectedItemIds = selectionMode === 'all'
        ? new Set(availableItemIds)
        : new Set(requestedItemIds)
      if (
        (selectionMode === 'all' && body.decision !== 'approve') ||
        (selectionMode === 'all' && requestedItemIds.length > 0) ||
        (body.decision === 'approve' && selectedItemIds.size === 0) ||
        (body.decision === 'reject' && selectedItemIds.size > 0) ||
        requestedItemIds.some((itemId) => !availableItemIds.has(itemId))
      ) {
        return fail(400, 'IMPORT_REVIEW_SELECTION_INVALID', '请求中的岗位选择不合法')
      }
      const timestamp = now()
      const approve = body.decision === 'approve'
      const selectedItems = items.filter((item) => selectedItemIds.has(item.item_id))
      const remainingItems = items.filter((item) => !selectedItemIds.has(item.item_id))
      let importTaskId = null
      let pendingCount = 0
      let rejectedCount = 0

      if (approve && remainingItems.length > 0) {
        importTaskId = nextId('task_import')
        const importedItems = selectedItems.map((item) => ({
          ...item,
          raw_posting_id: null,
          status: 'pending_review',
          error_code: null,
          error_message: null,
          updated_at: timestamp,
        }))
        const selectedTask = {
          ...task,
          task_id: importTaskId,
          status: 'pending',
          progress: 0,
          review_status: 'preparing',
          reviewed_by_actor_id: access.user.user_id,
          reviewed_at: timestamp,
          accepted_count: selectedItems.length,
          rejected_count: 0,
          processed_count: 0,
          failed_count: 0,
          message: `人工已选择 ${selectedItems.length} 条岗位，正在准备详情与导入数据`,
          created_at: timestamp,
          updated_at: timestamp,
          deleted_at: null,
        }
        imports.push(selectedTask)
        importItemsByTask.set(importTaskId, importedItems)
        importItemsByTask.set(task.task_id, remainingItems)
        pendingCount = remainingItems.length
        Object.assign(task, {
          status: 'pending',
          progress: 0,
          review_status: 'pending',
          reviewed_by_actor_id: null,
          reviewed_at: null,
          accepted_count: 0,
          rejected_count: 0,
          processed_count: 0,
          failed_count: 0,
          message: `已提交 ${selectedItems.length} 条岗位导入；剩余 ${pendingCount} 条继续待人工确认`,
          updated_at: timestamp,
        })
      } else {
        importTaskId = approve ? task.task_id : null
        rejectedCount = approve ? 0 : items.length
        for (const item of items) {
          Object.assign(item, {
            raw_posting_id: approve ? nextId('raw_job') : null,
            status: approve ? 'succeeded' : 'rejected',
            error_code: approve ? null : 'MANUAL_REJECTED',
            error_message: approve ? null : '人工明确选择不导入该岗位',
            updated_at: timestamp,
          })
        }
        Object.assign(task, {
          status: approve ? 'succeeded' : 'cancelled',
          progress: 1,
          review_status: approve ? 'approved' : 'rejected',
          reviewed_by_actor_id: access.user.user_id,
          reviewed_at: timestamp,
          accepted_count: approve ? selectedItems.length : 0,
          rejected_count: rejectedCount,
          processed_count: approve ? selectedItems.length : 0,
          failed_count: 0,
          message: approve
            ? `本地演示已导入 ${selectedItems.length} 条岗位`
            : '人工已放弃该数据源的岗位发现结果，未导入任何岗位',
          updated_at: timestamp,
        })
      }
      return {
        status: 200,
        body: ok({
          task_id: task.task_id,
          import_task_id: importTaskId,
          status: task.status,
          review_status: task.review_status,
          selected_count: selectedItemIds.size,
          rejected_count: rejectedCount,
          pending_count: pendingCount,
          reviewed_at: timestamp,
          reviewed_by_actor_id: access.user.user_id,
        }, 'req_preview_import_review'),
      }
    }
    if (parts[1] && method === 'POST' && (parts[2] === 'rerun' || parts[2] === 'retry-failed')) {
      const task = findVisibleImportTask(parts[1])
      if (!task) return fail(404, 'IMPORT_TASK_NOT_FOUND', '导入任务不存在')
      const sourceItems = importItemsByTask.get(task.task_id) ?? []
      const isRetryFailed = parts[2] === 'retry-failed'
      if (!isRetryFailed && !['succeeded', 'failed', 'cancelled'].includes(task.status)) return fail(409, 'IMPORT_TASK_NOT_RERUNNABLE', '导入任务尚未结束，不能重新运行')
      const selectedItems = isRetryFailed
        ? sourceItems.filter((item) => item.status === 'failed')
        : sourceItems
      if (isRetryFailed && selectedItems.length === 0) return fail(409, 'IMPORT_TASK_NOT_RERUNNABLE', '当前任务没有可重试的失败条目')
      const timestamp = now()
      const next = {
        ...task,
        task_id: nextId('task_import'),
        status: 'pending',
        progress: 0,
        origin: 'manual',
        review_status: 'not_required',
        discovery_run_id: null,
        discovery_run_count: 0,
        reviewed_by_actor_id: null,
        reviewed_at: null,
        accepted_count: selectedItems.length,
        rejected_count: 0,
        processed_count: 0,
        failed_count: 0,
        message: isRetryFailed ? '失败条目已重新入队' : '任务已重新入队',
        created_at: timestamp,
        updated_at: timestamp,
        deleted_at: null,
      }
      imports.push(next)
      importItemsByTask.set(next.task_id, selectedItems.map((item) => ({
        ...item,
        item_id: sequence++,
        raw_posting_id: null,
        candidate_id: null,
        status: 'accepted',
        error_code: null,
        error_message: null,
        created_at: timestamp,
        updated_at: timestamp,
      })))
      return { status: 202, body: ok({ task_id: next.task_id, status: next.status, accepted_count: next.accepted_count, rejected_count: next.rejected_count }, 'req_preview_import_retry') }
    }
  }

  if (parts[0] === 'extraction-runs' && method === 'GET' && parts.length === 1) {
    const status = requestUrl.searchParams.get('status')
    const keyword = requestUrl.searchParams.get('keyword')?.trim().toLocaleLowerCase('zh-CN')
    let filtered = extractionRuns.filter((item) => item.deleted_at === null)
    if (status) filtered = filtered.filter((item) => item.status === status)
    if (keyword) {
      filtered = filtered.filter((item) => [
        item.job_name,
        item.job_number,
        item.source_name,
      ].some((value) => value?.toLocaleLowerCase('zh-CN').includes(keyword)))
    }
    return {
      status: 200,
      body: ok(pageData(filtered, requestUrl), 'req_preview_extraction_runs'),
    }
  }
  if (parts[0] === 'extraction-runs' && method === 'DELETE' && parts.length === 1) {
    const timestamp = now()
    const visible = extractionRuns.filter((item) => item.deleted_at === null)
    for (const run of visible) run.deleted_at = timestamp
    return {
      status: 200,
      body: ok({ deleted_count: visible.length, deleted_at: timestamp }, 'req_preview_extraction_runs_cleared'),
    }
  }

  /*
   * 确定性评测。三个种子数据集刻意对齐赛题的三项准确率口径（120 JD / 100 简历 /
   * 100 匹配），其中「人岗匹配」一项故意低于阈值，好让未达标分支和失败样例
   * 在本地预览里也能验到。
   */
  if (parts[0] === 'ecosystem-trends' && parts[1] === 'latest' && method === 'GET' && parts.length === 2) {
    return { status: 200, body: ok(previewEcosystemSnapshot(), 'req_preview_ecosystem_latest') }
  }
  if (
    parts[0] === 'ecosystem-trends' && parts[1] === 'evidence' && parts[2]
    && method === 'GET' && parts.length === 3
  ) {
    const evidence = ecosystemEvidence.get(parts[2])
    return evidence
      ? { status: 200, body: ok(evidence, 'req_preview_ecosystem_evidence') }
      : fail(404, 'ECOSYSTEM_EVIDENCE_NOT_FOUND', '证据不存在')
  }

  if (parts[0] === 'evaluation' && parts[1] === 'datasets' && method === 'GET' && parts.length === 2) {
    const datasetType = requestUrl.searchParams.get('dataset_type')
    const visible = datasetType
      ? evaluationDatasets.filter((item) => item.evaluation_type === datasetType)
      : evaluationDatasets
    return { status: 200, body: ok(pageData(visible, requestUrl), 'req_preview_evaluation_datasets') }
  }
  if (parts[0] === 'evaluation' && parts[1] === 'runs' && method === 'POST' && parts.length === 2) {
    const dataset = evaluationDatasets.find((item) => item.dataset_id === body?.dataset_id)
    if (!dataset) return fail(404, 'EVALUATION_DATASET_NOT_FOUND', '评测集不存在')
    const run = createPreviewEvaluationRun(dataset, body?.model_version)
    return { status: 202, body: ok({ task_id: run.run_id, status: run.status }, 'req_preview_evaluation_run_created') }
  }
  if (parts[0] === 'evaluation' && parts[1] === 'runs' && parts[2] && parts.length === 3 && method === 'GET') {
    const run = evaluationRuns.get(parts[2])
    if (!run) return fail(404, 'EVALUATION_RUN_NOT_FOUND', '评测记录不存在')
    return { status: 200, body: ok(settlePreviewEvaluationRun(run), 'req_preview_evaluation_run') }
  }
  if (
    parts[0] === 'evaluation' && parts[1] === 'runs' && parts[2]
    && parts[3] === 'failures' && parts.length === 4 && method === 'GET'
  ) {
    const run = evaluationRuns.get(parts[2])
    if (!run) return fail(404, 'EVALUATION_RUN_NOT_FOUND', '评测记录不存在')
    settlePreviewEvaluationRun(run)
    return { status: 200, body: ok(pageData(run.failures, requestUrl), 'req_preview_evaluation_failures') }
  }

  /*
   * 真实验收评测。四条路由与后端 /evaluation/acceptance 契约同形；运行按时间推进，
   * 同阶段已有运行在跑时返回 409，模型不在允许列表也返回 409。
   */
  if (
    parts[0] === 'evaluation' && parts[1] === 'acceptance' && parts[2] === 'capabilities'
    && parts.length === 3 && method === 'GET'
  ) {
    return { status: 200, body: ok(previewAcceptanceCapabilities(), 'req_preview_evaluation_acceptance_capabilities') }
  }
  if (parts[0] === 'evaluation' && parts[1] === 'acceptance' && parts[2] === 'runs' && parts.length === 3 && method === 'POST') {
    const seed = acceptancePhaseSeed(body?.phase)
    if (!seed) return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
    const rawLimit = body?.sample_limit
    const sampleLimit = rawLimit === undefined || rawLimit === null ? null : rawLimit
    if (sampleLimit !== null && (!Number.isInteger(sampleLimit) || sampleLimit < 1 || sampleLimit > seed.total_cases)) {
      return fail(400, 'INVALID_EVALUATION_ACCEPTANCE_REQUEST', `样本数必须在 1 到 ${seed.total_cases} 之间，或留空表示全量`)
    }
    const model = typeof body?.model === 'string' && body.model.trim() ? body.model.trim() : null
    if (model !== null && !acceptanceModelsFor(seed).models.some((item) => item.id === model)) {
      return fail(409, 'EVALUATION_ACCEPTANCE_MODEL_NOT_ALLOWED', `LLM 场景 '${seed.profile_scenario}' 的可用模型目录里没有 '${model}'；只能在同一 provider 的已启用模型中选择`)
    }
    for (const run of acceptanceRuns.values()) {
      settlePreviewAcceptanceRun(run)
      if (run.phase === seed.phase && (run.status === 'pending' || run.status === 'running')) {
        return fail(409, 'EVALUATION_ACCEPTANCE_RUN_ACTIVE', `${seed.label} 已有一次评测在排队或运行中`)
      }
    }
    const run = createPreviewAcceptanceRun(seed, sampleLimit, model)
    return { status: 202, body: ok(previewAcceptanceRunView(run), 'req_preview_evaluation_acceptance_run_created') }
  }
  if (parts[0] === 'evaluation' && parts[1] === 'acceptance' && parts[2] === 'runs' && parts.length === 3 && method === 'GET') {
    const phase = requestUrl.searchParams.get('phase')
    const items = [...acceptanceRuns.values()]
      .map((run) => settlePreviewAcceptanceRun(run))
      .filter((run) => !phase || run.phase === phase)
      .sort((left, right) => right.createdAtMs - left.createdAtMs)
      .map((run) => previewAcceptanceRunView(run))
    return { status: 200, body: ok(pageData(items, requestUrl), 'req_preview_evaluation_acceptance_runs') }
  }
  if (
    parts[0] === 'evaluation' && parts[1] === 'acceptance' && parts[2] === 'runs' && parts[3]
    && parts.length === 4 && method === 'GET'
  ) {
    const run = acceptanceRuns.get(parts[3])
    if (!run) return fail(404, 'EVALUATION_ACCEPTANCE_RUN_NOT_FOUND', '验收评测运行不存在')
    settlePreviewAcceptanceRun(run)
    return { status: 200, body: ok(previewAcceptanceRunDetail(run), 'req_preview_evaluation_acceptance_run') }
  }

  if (parts[0] === 'discovery-records' && method === 'GET' && parts.length === 1) {
    const status = requestUrl.searchParams.get('status')
    const sourceId = requestUrl.searchParams.get('source_id')
    const keyword = requestUrl.searchParams.get('keyword')?.trim().toLocaleLowerCase('zh-CN')
    let filtered = discoveryRecords
    if (status) filtered = filtered.filter((item) => item.status === status)
    if (sourceId) filtered = filtered.filter((item) => item.source_id === sourceId)
    if (keyword) {
      filtered = filtered.filter((item) => [
        item.job_title,
        item.job_number,
        item.source_name,
        item.location,
      ].some((value) => value?.toLocaleLowerCase('zh-CN').includes(keyword)))
    }
    const visibleRecords = filtered.map(({ source_id: _sourceId, ...item }) => item)
    return {
      status: 200,
      body: ok(pageData(visibleRecords, requestUrl), 'req_preview_discovery_records'),
    }
  }

  if (parts[0] === 'fields') {
    if (method === 'GET' && parts.length === 1) {
      const status = requestUrl.searchParams.get('status')
      const filtered = status ? fields.filter((item) => item.status === status) : fields
      const ordered = [...filtered].sort((left, right) => Number(left.status === 'archived') - Number(right.status === 'archived'))
      return { status: 200, body: ok(pageData(ordered, requestUrl), 'req_preview_fields') }
    }
    if (method === 'POST' && parts.length === 1) {
      if (!body.code || !body.display_name) return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
      if (fields.some((item) => item.code === body.code)) return fail(409, 'OCCUPATION_FIELD_ALREADY_EXISTS', '领域代码已存在')
      const field = { code: body.code, display_name: body.display_name, description: body.description ?? null, status: 'published' }
      fields.unshift(field)
      return { status: 201, body: ok(field, 'req_preview_field_created') }
    }
    if (parts[1] && method === 'GET' && parts.length === 2) {
      const field = findById(fields, 'code', parts[1])
      return field ? { status: 200, body: ok(field, 'req_preview_field_detail') } : fail(404, 'OCCUPATION_FIELD_NOT_FOUND', '领域不存在')
    }
    if (parts[1] && method === 'PATCH' && parts.length === 2) {
      const field = findById(fields, 'code', parts[1])
      if (!field) return fail(404, 'OCCUPATION_FIELD_NOT_FOUND', '领域不存在')
      Object.assign(field, {
        display_name: body.display_name ?? field.display_name,
        description: Object.hasOwn(body, 'description') ? body.description : field.description,
      })
      return { status: 200, body: ok(field, 'req_preview_field_updated') }
    }
  }

  /*
   * 定向生成并发布新岗位。
   *
   * mock 一直没有这条路由，本地预览与 e2e 因此都走不到「AI 生成岗位」主流程，
   * 生成证据面板也就无从验证。这里按 EmergingRoleGenerateData 的形状造一份：参考
   * 岗位取岗位库里同领域的已发布岗位，技能沿用它们自己的 evidence_id，热点与生态
   * 证据复用上面的预览快照（证据 ID 可点开原文），生成结果真的写进 jobs /
   * jobDetails，详情抽屉能立刻打开核对来源。
   */
  if (parts[0] === 'emerging-jobs' && parts[1] === 'generate' && method === 'POST' && parts.length === 2) {
    const direction = String(body?.direction ?? '').split(/\s+/u).filter(Boolean).join(' ')
    if (direction.length < 8) {
      return fail(400, 'JOB_GENERATION_INVALID_EVIDENCE', '岗位方向至少需要 8 个有效字符')
    }
    const targetField = body?.field
      ?? jobs.find((item) => item.status === 'published')?.field
      ?? fields[0].code
    const references = jobs
      .filter((item) => item.field === targetField && item.status === 'published')
      .slice(0, 3)
      .map((item) => jobDetails.get(item.job_id))
      .filter(Boolean)
    if (references.length === 0) {
      return fail(409, 'JOB_GENERATION_EVIDENCE_INSUFFICIENT', '岗位库中没有与目标方向匹配的已发布岗位；禁止无证据生成')
    }
    const topics = previewEcosystemSnapshot().topics.slice(0, 2)
    const referenceSkills = [...new Map(
      references
        .flatMap((item) => [...item.required_skills, ...item.preferred_skills])
        .map((skill) => [skill.skill_id, skill]),
    ).values()]
    const generatedSkills = referenceSkills.map((skill, index) => ({
      skill_id: skill.skill_id,
      name: skill.skill_name,
      category: skill.category,
      category_name: skill.category_name,
      requirement_type: index < Math.max(1, referenceSkills.length - 1) ? 'required' : 'preferred',
      weight: skill.weight,
      confidence: skill.confidence,
      evidence_ids: [...(skill.evidence_ids ?? [])],
      ecosystem_evidence_ids: index === 0 ? [...(topics[0]?.evidence_ids ?? [])] : [],
      source_job_version_ids: references
        .filter((item) => [...item.required_skills, ...item.preferred_skills]
          .some((each) => each.skill_id === skill.skill_id))
        .map((item) => item.job_version_id),
      source_skill_candidate_ids: [],
      source_topic_ids: index === 0 && topics[0] ? [topics[0].topic_id] : [],
      reason: index === 0
        ? '参考岗位的技能证据与跨源验证过的技术热点同时支持该项要求。'
        : '来自参考岗位已核验的技能证据。',
    }))
    const timestamp = now()
    const generatedJobId = nextId('job')
    const generatedVersionId = nextId('jv')
    const jobNumber = `JOB-PREVIEW-${String(sequence).padStart(4, '0')}`
    const generatedName = `${direction.slice(0, 16)}（AI 生成）`
    const generatedLevel = body?.level ?? 'senior'
    const generatedDefinition = `面向「${direction}」的新兴岗位：能力要求由已发布岗位的技能证据与跨源验证过的技术热点共同定义。`
    const generatedResponsibilities = [
      `围绕${direction}设计并落地端到端方案。`,
      '沉淀可复用的工程规范与评测口径。',
      '跟踪技术热点变化并持续更新岗位能力要求。',
    ]
    const generatedScenarios = ['企业知识库问答与检索增强。', '智能体工作流编排与流程自动化。']
    const generatedQuality = {
      evaluation_id: nextId('gjqe'),
      rubric_version: 'generated_role_quality_v1.0',
      schema_version: '1.0.0',
      evaluator_version: 'generated-role-quality/1.0.1',
      score_scope: 'generated_role',
      score_status: 'scored',
      overall_score: 90.6,
      content_detail_score: 91,
      skill_profile_score: 89,
      direction_alignment_score: 92,
      scored_at: timestamp,
      excluded_dimensions: ['temporal', 'extraction_evidence'],
      weights: { content_detail: 0.45, skill_profile: 0.35, direction_alignment: 0.2 },
      metrics: {
        definition_char_count: generatedDefinition.length,
        responsibility_count: generatedResponsibilities.length,
        responsibility_average_char_count: 24,
        scenario_count: generatedScenarios.length,
        scenario_average_char_count: 18,
        skill_count: generatedSkills.length,
        required_skill_count: generatedSkills.filter((skill) => skill.requirement_type === 'required').length,
        preferred_skill_count: generatedSkills.filter((skill) => skill.requirement_type === 'preferred').length,
        skill_category_count: new Set(generatedSkills.map((skill) => skill.category)).size,
        direction_term_count: 8,
        covered_direction_term_count: 6,
        direction_term_coverage: 0.75,
        title_direction_aligned: true,
        direction_aligned_skill_ratio: 0.5,
      },
      findings: [],
      generation_basis: {
        direction,
        summary: '复用同领域已发布岗位的技能证据，并结合跨源验证过的技术热点生成。',
        reference_job_names: references.map((item) => item.job_name),
        skill_rationales: generatedSkills.map((skill) => ({
          name: skill.name,
          requirement_type: skill.requirement_type,
          reason: skill.reason,
        })),
      },
      limitations: ['招聘时效不适用且不参与评分。', '抽取证据分不适用且不参与评分。'],
    }
    const toDetailSkill = (skill) => ({
      skill_id: skill.skill_id,
      skill_name: skill.name,
      category: skill.category,
      category_name: skill.category_name,
      weight: skill.weight,
      confidence: skill.confidence,
      evidence_ids: [...skill.evidence_ids],
      ecosystem_evidence_ids: [...skill.ecosystem_evidence_ids],
      ecosystem_skill_candidate_ids: [],
    })
    const generatedSummary = jobs.find((item) => item.job_id === references[0].job_id)
    jobs.unshift({
      job_id: generatedJobId,
      job_number: jobNumber,
      note: null,
      job_name: generatedName,
      normalized_name: `generated_role_${sequence}`,
      field: targetField,
      level: generatedLevel,
      status: 'published',
      confidence: generatedSummary?.confidence ?? 0.9,
      published_at: timestamp,
      updated_at: timestamp,
    })
    jobDetails.set(generatedJobId, {
      job_id: generatedJobId,
      job_number: jobNumber,
      note: null,
      job_name: generatedName,
      normalized_name: `generated_role_${sequence}`,
      job_version_id: generatedVersionId,
      field: targetField,
      field_name: fields.find((item) => item.code === targetField)?.display_name ?? targetField,
      level: generatedLevel,
      status: 'published',
      review_status: 'published',
      confidence: 0.9,
      version: 1,
      definition: generatedDefinition,
      change_reason: `AI 定向生成：${direction}`,
      core_responsibilities: generatedResponsibilities,
      application_scenarios: generatedScenarios,
      sources: [{
        source_id: 'src_preview_ai_job_discovery',
        source_name: 'AI 新岗位发现',
        source_type: 'manual',
      }],
      required_skills: generatedSkills
        .filter((skill) => skill.requirement_type === 'required')
        .map(toDetailSkill),
      preferred_skills: generatedSkills
        .filter((skill) => skill.requirement_type === 'preferred')
        .map(toDetailSkill),
      quality_scores: null,
      generated_quality: generatedQuality,
      published_at: timestamp,
      created_at: timestamp,
      updated_at: timestamp,
    })
    return {
      status: 201,
      body: ok({
        job_id: generatedJobId,
        job_number: jobNumber,
        job_name: generatedName,
        field: targetField,
        level: generatedLevel,
        status: 'published',
        source_id: 'src_preview_ai_job_discovery',
        source_name: 'AI 新岗位发现',
        job_version_id: generatedVersionId,
        version: 1,
        extraction_revision_id: nextId('revision'),
        extraction_revision_no: 1,
        definition: generatedDefinition,
        responsibilities: generatedResponsibilities,
        application_scenarios: generatedScenarios,
        skills: generatedSkills.map(({ category_name, ...skill }) => skill),
        direction,
        generation_summary: `复用 ${references.length} 个同领域已发布岗位的技能证据，并结合 ${topics.length} 个技术热点生成。`,
        generated_quality: generatedQuality,
        reference_jobs: references.map((item) => ({
          job_id: item.job_id,
          job_version_id: item.job_version_id,
          name: item.job_name,
          field: item.field,
        })),
        matched_topics: topics.map((topic) => ({
          topic_id: topic.topic_id,
          topic_name: topic.topic_name,
          capability_name: topic.capability_name,
          robust_cross_source: topic.robust_cross_source,
          evidence_count: topic.evidence_ids.length,
        })),
        web_sources: body?.allow_web_search === false ? [] : [{
          title: '检索增强与智能体编排的工程实践',
          url: 'https://example.com/posts/10231',
          snippet: '把召回从单路向量改成向量+BM25 混合之后，命中率上去了，但延迟也上去了。',
          source: 'example.com',
        }],
        discovery_candidate_count: 2,
        model_name: 'qwen3-32b-preview',
        prompt_version: 'directed-job-generation/1.5.0',
        llm_requests: 1,
        input_tokens: 2480,
        output_tokens: 1360,
        latency_ms: 8420,
        estimated_cost_cny: 0.03,
        idempotent_replay: false,
      }, 'req_preview_emerging_job_generated'),
    }
  }

  if (parts[0] === 'jobs') {
    if (method === 'GET' && parts.length === 1) {
      let filtered = jobs
      const keyword = requestUrl.searchParams.get('keyword')?.toLowerCase()
      const field = requestUrl.searchParams.get('field')
      const level = requestUrl.searchParams.get('level')
      const status = requestUrl.searchParams.get('status')
      if (keyword) filtered = filtered.filter((item) => item.job_name.toLowerCase().includes(keyword))
      if (field) filtered = filtered.filter((item) => item.field === field)
      if (level) filtered = filtered.filter((item) => item.level === level)
      if (status) filtered = filtered.filter((item) => item.status === status)
      return { status: 200, body: ok(pageData(filtered, requestUrl), 'req_preview_jobs') }
    }
    if (method === 'POST' && parts.length === 1) {
      const jobId = nextId('job')
      const timestamp = now()
      const jobNumber = `JOB-PREVIEW-${String(sequence).padStart(4, '0')}`
      const payload = body.extraction ?? {
        title: body.job_name ?? '未命名岗位',
        field: body.field ?? fields[0].code,
        level: body.level ?? 'intermediate',
        definition: extractionText(body.definition, 0.5),
        responsibilities: (body.core_responsibilities ?? []).map((text) => extractionText(text, 0.5)),
        application_scenarios: (body.application_scenarios ?? []).map((text) => extractionText(text, 0.5)),
        skills: [
          ...(body.required_skills ?? []).map((skill) => ({ ...skill, name: skill.skill_id, required: true, evidence_ids: [...(skill.evidence_ids ?? [])], evidence_texts: [] })),
          ...(body.preferred_skills ?? []).map((skill) => ({ ...skill, name: skill.skill_id, required: false, evidence_ids: [...(skill.evidence_ids ?? [])], evidence_texts: [] })),
        ],
        overall_confidence: 0.5,
        warnings: [],
      }
      const job = { job_id: jobId, job_number: jobNumber, note: body.note ?? null, job_name: payload.title, normalized_name: String(payload.title ?? 'job').toLowerCase().replace(/\s+/g, '_'), field: payload.field, level: payload.level, status: 'published', confidence: payload.overall_confidence ?? 0.5, published_at: null, updated_at: timestamp }
      jobs.unshift(job)
      const detail = {
        ...job,
        job_version_id: nextId('jv'),
        version: 1,
        definition: payload.definition?.text ?? '',
        review_status: 'published',
        change_reason: '初始岗位信息',
        core_responsibilities: (payload.responsibilities ?? []).map((item) => item.text),
        application_scenarios: (payload.application_scenarios ?? []).map((item) => item.text),
        required_skills: (payload.skills ?? []).filter((skill) => skill.required).map((skill) => ({ skill_id: skill.skill_id, skill_name: skill.name, category: skill.category ?? 'domain_knowledge', category_name: skill.category ?? '未分类', weight: skill.weight, confidence: skill.confidence, evidence_ids: [...(skill.evidence_ids ?? [])] })),
        preferred_skills: (payload.skills ?? []).filter((skill) => !skill.required).map((skill) => ({ skill_id: skill.skill_id, skill_name: skill.name, category: skill.category ?? 'domain_knowledge', category_name: skill.category ?? '未分类', weight: skill.weight, confidence: skill.confidence, evidence_ids: [...(skill.evidence_ids ?? [])] })),
        quality_scores: null,
        generated_quality: null,
        created_at: timestamp,
        updated_at: timestamp,
      }
      jobDetails.set(jobId, detail)
      storeExtractionRevision(jobId, buildExtractionRevision(detail, payload, 1, 'human', '初始岗位信息'))
      return { status: 201, body: ok({ job_id: jobId, job_number: jobNumber, status: 'published', version: 1, change_log_id: nextId('change'), note: job.note }, 'req_preview_job_created') }
    }
    if (parts[1] && method === 'GET' && parts[2] === 'extraction' && parts[3] === 'evidence' && parts.length === 4) {
      const revision = extractionRevisions.get(parts[1])
      return revision
        ? { status: 200, body: ok({ claims: extractionEvidenceClaims(revision) }, 'req_preview_current_extraction_evidence') }
        : fail(404, 'EXTRACTION_NOT_FOUND', '当前抽取结果不存在')
    }
    if (parts[1] && method === 'GET' && parts[2] === 'extraction' && parts[3] === 'revisions' && parts.length === 4) {
      const history = extractionRevisionHistory.get(parts[1]) ?? []
      const page = Number(requestUrl.searchParams.get('page') ?? '1')
      const pageSize = Number(requestUrl.searchParams.get('page_size') ?? '20')
      const start = Math.max(0, (page - 1) * pageSize)
      const items = history.slice(start, start + pageSize).map(({ payload, ...metadata }) => metadata)
      return {
        status: 200,
        body: ok({
          items,
          page,
          page_size: pageSize,
          total: history.length,
          has_next: start + pageSize < history.length,
        }, 'req_preview_extraction_revisions'),
      }
    }
    if (parts[1] && method === 'GET' && parts[2] === 'extraction' && parts[3] === 'revisions' && parts.length === 5) {
      const revisionNo = Number(parts[4])
      const revision = (extractionRevisionHistory.get(parts[1]) ?? []).find((item) => item.revision_no === revisionNo)
      return revision
        ? { status: 200, body: ok(revision, 'req_preview_extraction_revision') }
        : fail(404, 'EXTRACTION_REVISION_NOT_FOUND', '抽取修订不存在')
    }
    if (parts[1] && method === 'POST' && parts[2] === 'extraction' && parts[3] === 'revisions' && parts[5] === 'restore' && parts.length === 6) {
      const detail = jobDetails.get(parts[1])
      if (!detail) return fail(404, 'JOB_NOT_FOUND', '岗位不存在')
      const current = extractionRevisions.get(parts[1])
      const expectedRevision = Number(String(request.headers['if-match'] ?? '').replaceAll('"', ''))
      if (!Number.isInteger(expectedRevision) || expectedRevision !== (current?.revision_no ?? 0)) {
        return fail(409, 'EXTRACTION_REVISION_CONFLICT', '岗位当前版本已变化，请刷新后重试')
      }
      const targetRevisionNo = Number(parts[4])
      const target = (extractionRevisionHistory.get(parts[1]) ?? []).find((item) => item.revision_no === targetRevisionNo)
      if (!target) return fail(404, 'EXTRACTION_REVISION_NOT_FOUND', '抽取修订不存在')
      const nextRevision = buildExtractionRevision(
        detail,
        target.payload,
        (current?.revision_no ?? 0) + 1,
        'restore',
        body?.reason ?? `恢复抽取修订 r${targetRevisionNo}`,
        {
          restoredFromRevisionId: target.revision_id,
          sourceRevisionId: target.revision_id,
          previousPayload: current?.payload ?? null,
        },
      )
      storeExtractionRevision(parts[1], nextRevision)
      const restoredRequiredSkills = (target.payload.skills ?? []).filter((skill) => skill.required).map((skill) => ({ skill_id: skill.skill_id, skill_name: skill.name, category: skill.category ?? 'domain_knowledge', category_name: skill.category ?? '未分类', weight: skill.weight, confidence: skill.confidence, evidence_ids: [...skill.evidence_ids] }))
      const restoredPreferredSkills = (target.payload.skills ?? []).filter((skill) => !skill.required).map((skill) => ({ skill_id: skill.skill_id, skill_name: skill.name, category: skill.category ?? 'domain_knowledge', category_name: skill.category ?? '未分类', weight: skill.weight, confidence: skill.confidence, evidence_ids: [...skill.evidence_ids] }))
      Object.assign(detail, {
        job_name: target.payload.title,
        normalized_name: target.payload.title.toLowerCase().replace(/\s+/g, '_'),
        field: target.payload.field,
        level: target.payload.level,
        definition: target.payload.definition.text,
        core_responsibilities: target.payload.responsibilities.map((item) => item.text),
        application_scenarios: target.payload.application_scenarios.map((item) => item.text),
        required_skills: restoredRequiredSkills,
        preferred_skills: restoredPreferredSkills,
        job_version_id: nextId('jv'),
        version: detail.version + 1,
        change_reason: nextRevision.change_reason,
        quality_scores: null,
        generated_quality: null,
        updated_at: now(),
      })
      const summary = jobs.find((item) => item.job_id === parts[1])
      if (summary) Object.assign(summary, { job_name: detail.job_name, normalized_name: detail.normalized_name, field: detail.field, level: detail.level, confidence: target.payload.overall_confidence, updated_at: detail.updated_at })
      return { status: 200, body: ok({ changed: true, current: nextRevision, revision: nextRevision }, 'req_preview_extraction_restored'), headers: { ETag: `"${nextRevision.revision_no}"` } }
    }
    // 当前已发布能力画像：从岗位自己的已发布技能推出来，保证与详情页看到的一致。
    if (parts[1] && method === 'GET' && parts[2] === 'evolution' && parts[3] === 'profile' && parts.length === 4) {
      const detail = jobDetails.get(parts[1])
      if (!detail) return fail(404, 'JOB_NOT_FOUND', '岗位不存在')
      const items = [
        ...(detail.required_skills ?? []).map((skill) => ({ skill, level: 'required' })),
        ...(detail.preferred_skills ?? []).map((skill) => ({ skill, level: 'preferred' })),
      ].map(({ skill, level }, index) => ({
        item_type: 'skill',
        item_id: skill.skill_id,
        name: skill.skill_name,
        requirement_level: level,
        trend_state: index === 0 ? 'rising' : 'stable',
        scope: 'job',
        confidence: skill.confidence ?? 0.8,
        details: { weight: skill.weight ?? 0 },
      }))
      return {
        status: 200,
        body: ok({
          job_id: detail.job_id,
          profile_version_id: `capprof_${detail.job_id}_v1`,
          version: 1,
          profile_hash: createHash('sha256').update(JSON.stringify(items)).digest('hex'),
          algorithm_version: 'capability-profile/preview',
          source_evolution_id: null,
          previous_profile_version_id: null,
          published_by: 'preview_user',
          publish_note: '本地演示画像，由岗位已发布技能推导。',
          published_at: detail.updated_at ?? now(),
          items,
        }, 'req_preview_capability_profile'),
      }
    }
    if (parts[1] && method === 'GET' && parts[2] === 'extraction' && parts.length === 3) {
      const revision = extractionRevisions.get(parts[1])
      return revision
        ? { status: 200, body: ok(revision, 'req_preview_current_extraction'), headers: { ETag: `"${revision.revision_no}"` } }
        : fail(404, 'EXTRACTION_NOT_FOUND', '当前抽取结果不存在')
    }
    if (parts[1] && method === 'PUT' && parts[2] === 'extraction' && parts.length === 3) {
      const detail = jobDetails.get(parts[1])
      if (!detail) return fail(404, 'JOB_NOT_FOUND', '岗位不存在')
      const current = extractionRevisions.get(parts[1])
      const expectedRevision = Number(String(request.headers['if-match'] ?? '').replaceAll('"', ''))
      if (!Number.isInteger(expectedRevision) || expectedRevision !== (current?.revision_no ?? 0)) {
        return fail(409, 'EXTRACTION_REVISION_CONFLICT', '岗位当前版本已变化，请刷新后重试')
      }
      const payload = body.payload
      const nextRevision = buildExtractionRevision(detail, payload, (current?.revision_no ?? 0) + 1, 'human', body.reason ?? null, { previousPayload: current?.payload ?? null })
      storeExtractionRevision(parts[1], nextRevision)
      const requiredSkills = (payload.skills ?? []).filter((skill) => skill.required).map((skill) => ({ skill_id: skill.skill_id, skill_name: skill.name, category: skill.category ?? 'domain_knowledge', category_name: skill.category ?? '未分类', weight: skill.weight, confidence: skill.confidence, evidence_ids: [...skill.evidence_ids] }))
      const preferredSkills = (payload.skills ?? []).filter((skill) => !skill.required).map((skill) => ({ skill_id: skill.skill_id, skill_name: skill.name, category: skill.category ?? 'domain_knowledge', category_name: skill.category ?? '未分类', weight: skill.weight, confidence: skill.confidence, evidence_ids: [...skill.evidence_ids] }))
      Object.assign(detail, { job_name: payload.title, normalized_name: payload.title.toLowerCase().replace(/\s+/g, '_'), field: payload.field, level: payload.level, definition: payload.definition.text, core_responsibilities: payload.responsibilities.map((item) => item.text), application_scenarios: payload.application_scenarios.map((item) => item.text), required_skills: requiredSkills, preferred_skills: preferredSkills, job_version_id: nextId('jv'), version: detail.version + 1, change_reason: body.reason ?? null, quality_scores: null, generated_quality: null, updated_at: now() })
      const summary = jobs.find((item) => item.job_id === parts[1])
      if (summary) Object.assign(summary, { job_name: detail.job_name, normalized_name: detail.normalized_name, field: detail.field, level: detail.level, confidence: payload.overall_confidence, updated_at: detail.updated_at })
      return { status: 200, body: ok({ changed: true, current: nextRevision, revision: nextRevision }, 'req_preview_extraction_updated'), headers: { ETag: `"${nextRevision.revision_no}"` } }
    }
    if (parts[1] && method === 'GET' && parts[2] === 'evidence-quality' && parts.length === 3) {
      const report = evidenceQualityReports.get(`${access.workspace.workspace_id}:${parts[1]}`)
      return report
        ? { status: 200, body: ok(report, 'req_preview_job_evidence_quality') }
        : fail(404, 'JOB_NOT_FOUND', '岗位不存在')
    }
    if (parts[1] && method === 'GET' && parts.length === 2) {
      const detail = jobDetails.get(parts[1])
      return detail ? { status: 200, body: ok(detail, 'req_preview_job_detail') } : fail(404, 'JOB_NOT_FOUND', '岗位不存在')
    }
    if (parts[1] && method === 'PATCH' && parts.length === 2) {
      const detail = jobDetails.get(parts[1])
      if (!detail) return fail(404, 'JOB_NOT_FOUND', '岗位不存在')
      const note = Object.hasOwn(body, 'note') ? body.note : detail.note
      Object.assign(detail, { note, updated_at: now() })
      const summary = jobs.find((item) => item.job_id === parts[1])
      if (summary) Object.assign(summary, { note, updated_at: detail.updated_at })
      return { status: 200, body: ok({ job_id: detail.job_id, job_number: detail.job_number, note }, 'req_preview_job_note_updated') }
    }
  }

  if (parts[0] === 'skills') {
    if (method === 'GET' && parts.length === 1) {
      let filtered = skills
      const keyword = requestUrl.searchParams.get('keyword')?.toLowerCase()
      const category = requestUrl.searchParams.get('category')
      const status = requestUrl.searchParams.get('status')
      if (keyword) filtered = filtered.filter((item) => `${item.skill_name} ${item.normalized_name} ${(item.aliases ?? []).join(' ')}`.toLowerCase().includes(keyword))
      if (category) filtered = filtered.filter((item) => item.category === category)
      if (status) filtered = filtered.filter((item) => item.status === status)
      const ordered = [...filtered].sort((left, right) => Number(left.status === 'archived') - Number(right.status === 'archived'))
      return { status: 200, body: ok(pageData(ordered, requestUrl), 'req_preview_skills') }
    }
    if (method === 'POST' && parts[1] === 'merge') {
      const target = skills.find((item) => item.skill_id === body.target_skill_id)
      const merged = skills.filter((item) => body.merged_skill_ids?.includes(item.skill_id))
      if (!target || merged.length !== (body.merged_skill_ids?.length ?? 0)) return fail(404, 'SKILL_NOT_FOUND', '目标技能或待合并技能不存在')
      const migratedAliases = merged.flatMap((item) => [item.skill_name, ...(item.aliases ?? [])])
      target.aliases = [...new Set([...(target.aliases ?? []), ...migratedAliases])]
      for (const item of merged) Object.assign(item, { status: 'archived', merged_into_skill_id: target.skill_id })
      return { status: 200, body: ok({ target_skill_id: target.skill_id, merged_skill_ids: merged.map((item) => item.skill_id), migrated_alias_count: migratedAliases.length, migrated_relation_count: 0, migrated_evidence_count: 0, collapsed_relation_count: 0, status: 'succeeded' }, 'req_preview_skill_merge') }
    }
    if (method === 'POST' && parts.length === 1) {
      const item = { skill_id: nextId('skill'), skill_name: body.skill_name ?? '新技能', normalized_name: body.normalized_name ?? String(body.skill_name ?? 'new_skill').toLowerCase().replace(/\s+/g, '_'), category: body.category ?? 'other', description: body.description ?? null, aliases: body.aliases ?? [], status: 'published', merged_into_skill_id: null }
      skills.unshift(item)
      return { status: 201, body: ok({ skill_id: item.skill_id, status: item.status }, 'req_preview_skill_created') }
    }
  }

  if (parts[0] === 'agent') {
    const workspaceId = access.workspace.workspace_id
    if (!canRunAgent(workspaceId, access.workspace.role)) {
      return fail(403, 'HTTP_403', '当前角色没有 Agent 运行权限')
    }

    if (method === 'GET' && parts[1] === 'configuration' && parts.length === 2) {
      return {
        status: 200,
        body: ok(agentConfigurationCapabilities(), 'req_preview_agent_configuration'),
      }
    }

    if (method === 'GET' && parts[1] === 'operations' &&
      parts[2] === 'readiness' && parts.length === 3) {
      return {
        status: 200,
        body: ok({ accepts_runs: true, missing_components: [] }, 'req_preview_agent_readiness'),
      }
    }

    if (method === 'GET' && parts[1] === 'sessions' && parts.length === 2) {
      const limit = Math.max(1, Math.min(Number(requestUrl.searchParams.get('limit') ?? 30), 100))
      const includeArchived = requestUrl.searchParams.get('archived') === 'true'
      const items = [...agentSessions.values()]
        .filter((session) => ownsAgentSession(
          session,
          workspaceId,
          access.user.user_id,
        ) && Boolean(session.archived_at) === includeArchived)
        .map(agentSessionSummary)
        .sort((left, right) => {
          const pinOrder = Number(Boolean(right.pinned_at)) - Number(Boolean(left.pinned_at))
          return pinOrder || right.updated_at.localeCompare(left.updated_at)
        })
        .slice(0, limit)
      return {
        status: 200,
        body: ok({ items, next_cursor: null, has_more: false }, 'req_preview_agent_sessions'),
      }
    }

    if (method === 'POST' && parts[1] === 'sessions' && parts.length === 2) {
      if (body !== null &&
        (typeof body !== 'object' || Array.isArray(body) ||
          Object.keys(body).some((field) => !['title', 'configuration'].includes(field)) ||
          (body.title !== undefined && body.title !== null &&
            (typeof body.title !== 'string' || !body.title.trim() || body.title.trim().length > 200)) ||
          (body.configuration !== undefined && body.configuration !== null &&
            (typeof body.configuration !== 'object' || Array.isArray(body.configuration))))) {
        return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
      }
      const configured = body?.configuration === undefined || body.configuration === null
        ? null
        : mergeAgentConfiguration(defaultAgentConfiguration, body.configuration)
      if (configured?.error === 'validation') {
        return fail(400, 'VALIDATION_ERROR', configured.message)
      }
      if (configured?.error === 'conflict') {
        return fail(409, 'AGENT_CONFIGURATION_CONFLICT', configured.message)
      }
      const createdAt = now()
      const session = {
        session_id: nextId('sess'),
        workspace_id: workspaceId,
        created_by_actor_id: access.user.user_id,
        title: typeof body?.title === 'string' && body.title.trim() ? body.title.trim() : null,
        created_at: createdAt,
        updated_at: createdAt,
        pinned_at: null,
        archived_at: null,
        configuration: configured ? cloneAgentConfiguration(configured.value) : null,
      }
      agentSessions.set(session.session_id, session)
      if (configured) {
        agentSessionConfigurations.set(session.session_id, {
          revision: 1,
          configuration: cloneAgentConfiguration(configured.value),
          updated_at: createdAt,
        })
      }
      return { status: 201, body: ok(session, 'req_preview_agent_session') }
    }

    if (method === 'POST' && parts[1] === 'sessions' && parts[2] &&
      ['pin', 'unpin', 'archive', 'unarchive'].includes(parts[3]) &&
      parts.length === 4) {
      const session = agentSessions.get(decodeURIComponent(parts[2]))
      if (!ownsAgentSession(session, workspaceId, access.user.user_id)) {
        return fail(404, 'AGENT_SESSION_NOT_FOUND', 'Agent Session 不存在')
      }
      const action = parts[3]
      if (action === 'pin' && session.archived_at) {
        return fail(409, 'AGENT_SESSION_STATE_CONFLICT', '已归档的 Agent 会话不能置顶')
      }
      if (action === 'archive' && activeAgentRunForSession(session.session_id)) {
        return fail(409, 'AGENT_SESSION_STATE_CONFLICT', '运行中的 Agent 会话不能归档')
      }
      if (action === 'pin') session.pinned_at = now()
      if (action === 'unpin') session.pinned_at = null
      if (action === 'archive') {
        session.archived_at = now()
        session.pinned_at = null
      }
      if (action === 'unarchive') session.archived_at = null
      return { status: 200, body: ok(session, `req_preview_agent_session_${action}`) }
    }

    if (parts[1] === 'sessions' && parts[2] &&
      parts[3] === 'configuration' && parts.length === 4) {
      const session = agentSessions.get(decodeURIComponent(parts[2]))
      if (!ownsAgentSession(session, workspaceId, access.user.user_id)) {
        return fail(404, 'AGENT_SESSION_NOT_FOUND', 'Agent Session 不存在')
      }

      if (method === 'GET') {
        return {
          status: 200,
          body: ok(
            agentSessionConfigurationResponse(session),
            'req_preview_agent_session_configuration',
          ),
        }
      }

      if (method === 'PATCH') {
        if (body === null || typeof body !== 'object' || Array.isArray(body) ||
          Object.keys(body).some((field) =>
            !['expected_revision', 'configuration'].includes(field)) ||
          !Object.hasOwn(body, 'expected_revision') ||
          !Number.isInteger(body.expected_revision) || body.expected_revision < 0 ||
          !Object.hasOwn(body, 'configuration')) {
          return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
        }
        const updates = body.configuration
        const current = agentSessionConfigurationState(session)
        const merged = mergeAgentConfiguration(current.configuration, updates)
        if (merged.error === 'validation') {
          return fail(400, 'VALIDATION_ERROR', merged.message)
        }
        if (merged.error === 'conflict') {
          return fail(409, 'AGENT_CONFIGURATION_CONFLICT', merged.message)
        }
        const changed = JSON.stringify(merged.value) !== JSON.stringify(current.configuration)
        if (changed && body.expected_revision !== current.revision) {
          return fail(
            409,
            'AGENT_CONFIGURATION_REVISION_CONFLICT',
            'Agent Session 配置已被其他请求更新，请重新读取后再保存',
          )
        }
        if (changed) {
          const updatedAt = now()
          session.updated_at = updatedAt
          session.configuration = cloneAgentConfiguration(merged.value)
          agentSessionConfigurations.set(session.session_id, {
            revision: current.revision + 1,
            configuration: cloneAgentConfiguration(merged.value),
            updated_at: updatedAt,
          })
        }
        return {
          status: 200,
          body: ok(
            agentSessionConfigurationResponse(session),
            'req_preview_agent_session_configuration_updated',
          ),
        }
      }
    }

    if (method === 'POST' && parts[1] === 'sessions' && parts[3] === 'runs' && parts.length === 4) {
      const session = agentSessions.get(decodeURIComponent(parts[2]))
      if (!ownsAgentSession(session, workspaceId, access.user.user_id)) {
        return fail(404, 'AGENT_SESSION_NOT_FOUND', 'Agent Session 不存在')
      }
      if (session.archived_at) {
        return fail(
          409,
          'AGENT_RUN_STATE_CONFLICT',
          '已归档的 Agent 会话不能创建新 Run；请先恢复会话',
        )
      }
      const idempotencyKey = request.headers['idempotency-key']
      if (typeof idempotencyKey !== 'string' || !idempotencyKey.trim() || idempotencyKey.length > 200) {
        return fail(400, 'VALIDATION_ERROR', '缺少或非法的 Idempotency-Key')
      }
      if (body === null || typeof body !== 'object' || Array.isArray(body) ||
        Object.keys(body).some((field) => !agentRunRequestFields.has(field)) ||
        typeof body.workflow_name !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9_.:-]*$/.test(body.workflow_name) ||
        typeof body.workflow_version !== 'string' || !/^[1-9][0-9]*(?:\.[0-9]+){0,2}$/.test(body.workflow_version) ||
        typeof body.purpose !== 'string' || !body.purpose.trim() || body.purpose.length > 20000 ||
        typeof body.user_message !== 'string' || !body.user_message.trim() || body.user_message.length > 20000 ||
        (body.mode !== undefined && body.mode !== 'ask_me') ||
        (body.model !== undefined && body.model !== null &&
          (typeof body.model !== 'string' || !body.model.trim() || body.model.length > 300 ||
            !/^[A-Za-z0-9][A-Za-z0-9_.:/#-]*$/.test(body.model.trim()))) ||
        (body.reasoning_effort !== undefined && body.reasoning_effort !== null &&
          !agentReasoningEfforts.has(body.reasoning_effort)) ||
        (body.approval_policy !== undefined && body.approval_policy !== null &&
          body.approval_policy !== 'always_ask')) {
        return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
      }

      const normalizedIdempotencyKey = idempotencyKey.trim()
      const requestSignature = agentRunRequestSignature(session.session_id, body)
      const idempotencyScope = agentRunIdempotencyScope(
        workspaceId,
        session.session_id,
        access.user.user_id,
        normalizedIdempotencyKey,
      )
      const existingRunId = agentRunIdempotency.get(idempotencyScope)
      if (existingRunId) {
        const existing = agentRuns.get(existingRunId)
        if (existing) {
          if (agentRunIdempotencySignatures.get(idempotencyScope) !== requestSignature) {
            return fail(409, 'AGENT_RUN_IDEMPOTENCY_CONFLICT', '幂等键已用于不同的请求')
          }
          return { status: 202, body: ok(existing, 'req_preview_agent_run_replay') }
        }
      }

      if (activeAgentRunForSession(session.session_id)) {
        return fail(
          409,
          'AGENT_RUN_STATE_CONFLICT',
          '同一 Agent 会话已有进行中的 Run；请等待其结束或先取消',
        )
      }

      const sessionConfiguration = agentSessionConfigurationState(session).configuration
      const runConfigurationUpdates = {}
      if (body.model !== undefined && body.model !== null) {
        runConfigurationUpdates.model = body.model
      }
      if (body.reasoning_effort !== undefined && body.reasoning_effort !== null) {
        runConfigurationUpdates.reasoning_effort = body.reasoning_effort
      }
      if (body.approval_policy !== undefined && body.approval_policy !== null) {
        runConfigurationUpdates.approval_policy = body.approval_policy
      }
      const effectiveConfiguration = mergeAgentConfiguration(
        sessionConfiguration,
        runConfigurationUpdates,
      )
      if (effectiveConfiguration.error) {
        return fail(409, 'AGENT_RUN_STATE_CONFLICT', effectiveConfiguration.message)
      }

      const runId = nextId('run')
      const createdAt = now()
      const run = {
        run_id: runId,
        session_id: session.session_id,
        supervision_session_id: nextId('sup'),
        workspace_id: workspaceId,
        created_by_actor_id: access.user.user_id,
        workflow_name: body.workflow_name,
        workflow_version: body.workflow_version,
        purpose: body.purpose.trim(),
        requested_mode: 'ask_me',
        effective_mode: 'ask_me',
        requested_reasoning_effort: body.reasoning_effort ?? null,
        effective_reasoning_effort: effectiveConfiguration.value.reasoning_effort,
        requested_model: body.model?.trim() ?? null,
        effective_model: effectiveConfiguration.value.model,
        approval_policy: effectiveConfiguration.value.approval_policy,
        status: 'queued',
        revision: 1,
        command_sequence: 0,
        last_event_sequence: 0,
        pending_input_id: null,
        pending_input_version: null,
        pending_action_id: null,
        pending_action_version: null,
        checkpoint_version: null,
        budget_limits: { ...defaultAgentBudget },
        budget_usage: { turns: 0, llm_requests: 0, input_tokens: 0, output_tokens: 0, tool_calls: 0 },
        terminal_reason: null,
        error_code: null,
        created_at: createdAt,
        updated_at: createdAt,
      }
      agentRuns.set(runId, run)
      agentRunEvents.set(runId, [])
      agentRunIdempotency.set(idempotencyScope, runId)
      agentRunIdempotencySignatures.set(idempotencyScope, requestSignature)
      const userMessage = appendAgentMessage(run, {
        role: 'user',
        messageType: 'user_message',
        content: {
          text: body.user_message.trim(),
          requested_model: run.requested_model,
          effective_model: run.effective_model,
          approval_policy: run.approval_policy,
        },
      })
      appendAgentEvent(runId, 'run.created', { purpose: run.purpose }, userMessage)
      scheduleAgentRunProgress(runId)
      return { status: 202, body: ok(run, 'req_preview_agent_run') }
    }

    if (method === 'GET' && parts[1] === 'sessions' && parts[3] === 'messages' && parts.length === 4) {
      const session = agentSessions.get(decodeURIComponent(parts[2]))
      if (!ownsAgentSession(session, workspaceId, access.user.user_id)) {
        return fail(404, 'AGENT_SESSION_NOT_FOUND', 'Agent Session 不存在')
      }
      const afterSequence = Math.max(0, Number(requestUrl.searchParams.get('after_sequence') ?? '0'))
      const limit = Math.max(1, Math.min(200, Number(requestUrl.searchParams.get('limit') ?? '100')))
      const all = agentSessionMessages.get(session.session_id) ?? []
      const pending = all.filter((item) => item.sequence > afterSequence)
      const items = pending.slice(0, limit)
      return {
        status: 200,
        body: ok({
          items,
          after_sequence: afterSequence,
          next_after_sequence: items.length > 0 ? items[items.length - 1].sequence : afterSequence,
          has_more: pending.length > items.length,
        }, 'req_preview_agent_messages'),
      }
    }

    if (method === 'GET' && parts[1] === 'events' && parts.length === 2) {
      const afterSequence = Math.max(0, Number(requestUrl.searchParams.get('after_sequence') ?? '0'))
      const limit = Math.max(1, Math.min(200, Number(requestUrl.searchParams.get('limit') ?? '100')))
      const all = agentWorkspaceEvents.get(workspaceId) ?? []
      const pending = all.filter((item) => item.stream_sequence > afterSequence)
      // The real stream scans a workspace-global page and advances across events
      // owned by other actors, but projects only the current actor's Runs.
      const scanned = pending.slice(0, limit)
      const items = scanned.filter((item) =>
        ownsAgentWorkspaceEvent(item, access.user.user_id))
      return {
        status: 200,
        body: ok({
          items,
          after_sequence: afterSequence,
          next_after_sequence: scanned.length > 0
            ? scanned[scanned.length - 1].stream_sequence
            : afterSequence,
          has_more: pending.length > scanned.length,
          head_sequence: workspaceEventHead(workspaceId),
        }, 'req_preview_agent_workspace_events'),
      }
    }

    if (parts[1] === 'actions' && parts[2]) {
      const action = agentActions.get(decodeURIComponent(parts[2]))
      const actionRun = action ? agentRuns.get(action.run_id) : null
      if (!action || !ownsAgentRun(actionRun, workspaceId, access.user.user_id)) {
        return fail(404, 'AGENT_ACTION_NOT_FOUND', '待审批操作不存在')
      }

      if (method === 'GET' && parts.length === 3) {
        return {
          status: 200,
          body: ok(action, 'req_preview_agent_action'),
        }
      }

      if (method === 'POST' && parts[3] === 'decision' && parts.length === 4) {
        const idempotencyKey = request.headers['idempotency-key']
        if (typeof idempotencyKey !== 'string' || !idempotencyKey.trim() || idempotencyKey.length > 200) {
          return fail(400, 'VALIDATION_ERROR', '缺少或非法的 Idempotency-Key')
        }
        if (body === null || typeof body !== 'object' || Array.isArray(body) ||
          Object.keys(body).some((field) => ![
            'outcome', 'expected_action_digest', 'expected_action_version', 'reason',
          ].includes(field)) ||
          !['approve', 'deny'].includes(body.outcome) ||
          typeof body.expected_action_digest !== 'string' ||
          !Number.isInteger(body.expected_action_version) ||
          body.expected_action_version < 1 ||
          (body.reason !== undefined &&
            (typeof body.reason !== 'string' || body.reason.length > 1000))) {
          return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
        }

        const decisionScope = agentOperationIdempotencyScope(
          'decision',
          workspaceId,
          action.action_id,
          access.user.user_id,
          idempotencyKey.trim(),
        )
        const requestSignature = JSON.stringify(body)
        const replay = agentDecisionIdempotency.get(decisionScope)
        if (replay) {
          if (replay.signature !== requestSignature) {
            return fail(
              409,
              'AGENT_DECISION_IDEMPOTENCY_CONFLICT',
              '幂等键已用于不同的审批请求',
            )
          }
          return {
            status: 202,
            body: ok(action, 'req_preview_agent_decision_replay'),
          }
        }

        if (action.status !== 'waiting_decision' ||
          actionRun.status !== 'waiting_decision' ||
          actionRun.pending_action_id !== action.action_id ||
          body.expected_action_digest !== action.action_digest ||
          body.expected_action_version !== action.action_version) {
          return fail(
            409,
            'AGENT_ACTION_STATE_CONFLICT',
            '审批状态已经变化，请重新读取后再决定',
          )
        }

        agentDecisionIdempotency.set(decisionScope, { signature: requestSignature })
        const decidedAt = now()
        action.action_version += 1
        action.status = body.outcome === 'approve' ? 'approved' : 'denied'
        action.current_decision_id = nextId('agdec')
        action.current_decision_source = 'human'
        action.current_decision_outcome = body.outcome
        action.updated_at = decidedAt
        actionRun.status = 'running'
        actionRun.pending_action_id = null
        actionRun.pending_action_version = null
        appendAgentEvent(actionRun.run_id, 'run.action_decided', {
          action_id: action.action_id,
          action_version: action.action_version,
          outcome: body.outcome,
          reason: typeof body.reason === 'string' && body.reason.trim()
            ? body.reason.trim()
            : null,
        })

        if (body.outcome === 'approve') {
          setTimeout(() => {
            const currentRun = agentRuns.get(actionRun.run_id)
            const currentAction = agentActions.get(action.action_id)
            if (!currentRun || !currentAction || currentRun.status !== 'running') return
            currentAction.status = 'executing'
            currentAction.action_version += 1
            currentAction.updated_at = now()
            appendAgentEvent(currentRun.run_id, 'run.tool_called', {
              action_id: currentAction.action_id,
              invocation_id: currentAction.invocation_id,
              tool_name: currentAction.tool_name,
              tool_version: currentAction.tool_version,
              summary: '正在生成本地预览结果',
            })
            setTimeout(() => {
              if (currentRun.status !== 'running') return
              currentAction.status = 'succeeded'
              currentAction.action_version += 1
              currentAction.updated_at = now()
              appendAgentEvent(currentRun.run_id, 'run.tool_succeeded', {
                action_id: currentAction.action_id,
                invocation_id: currentAction.invocation_id,
                tool_name: currentAction.tool_name,
                tool_version: currentAction.tool_version,
                summary: '本地预览结果已生成',
              })
              completePreviewAgentRun(
                currentRun,
                '预览运行已完成。追问与审批链路均已通过，本地预览未写入业务数据。',
              )
            }, 500)
          }, 400)
        } else {
          setTimeout(() => {
            const currentRun = agentRuns.get(actionRun.run_id)
            if (!currentRun || currentRun.status !== 'running') return
            currentRun.status = 'cancelled'
            currentRun.terminal_reason = 'action_denied'
            appendAgentEvent(currentRun.run_id, 'run.cancelled', {
              reason: '人工驳回待审批操作',
            })
          }, 300)
        }

        return {
          status: 202,
          body: ok(action, 'req_preview_agent_decision'),
        }
      }
    }

    if (parts[1] === 'runs' && parts[2]) {
      const run = agentRuns.get(decodeURIComponent(parts[2]))
      if (!ownsAgentRun(run, workspaceId, access.user.user_id)) {
        return fail(404, 'AGENT_RUN_NOT_FOUND', 'Agent Run 不存在')
      }

      if (method === 'GET' && parts.length === 3) {
        return { status: 200, body: ok(run, 'req_preview_agent_run_detail') }
      }

      if (method === 'GET' && parts[3] === 'events' && parts.length === 4) {
        const afterSequence = Math.max(0, Number(requestUrl.searchParams.get('after_sequence') ?? '0'))
        const limit = Math.max(1, Math.min(200, Number(requestUrl.searchParams.get('limit') ?? '100')))
        const all = agentRunEvents.get(run.run_id) ?? []
        const pending = all.filter((event) => event.sequence > afterSequence)
        const items = pending.slice(0, limit)
        return {
          status: 200,
          body: ok({
            items,
            after_sequence: afterSequence,
            next_after_sequence: items.length > 0 ? items[items.length - 1].sequence : afterSequence,
            has_more: pending.length > items.length,
          }, 'req_preview_agent_events'),
        }
      }

      if (method === 'POST' && parts[3] === 'messages' && parts.length === 4) {
        const idempotencyKey = request.headers['idempotency-key']
        if (typeof idempotencyKey !== 'string' || !idempotencyKey.trim() || idempotencyKey.length > 200) {
          return fail(400, 'VALIDATION_ERROR', '缺少或非法的 Idempotency-Key')
        }
        if (body === null || typeof body !== 'object' || Array.isArray(body) ||
          Object.keys(body).some((field) => ![
            'pending_input_id', 'pending_input_version',
            'expected_checkpoint_version', 'answers',
          ].includes(field)) ||
          typeof body.pending_input_id !== 'string' ||
          !Number.isInteger(body.pending_input_version) || body.pending_input_version < 1 ||
          !Number.isInteger(body.expected_checkpoint_version) || body.expected_checkpoint_version < 1 ||
          body.answers === null || typeof body.answers !== 'object' || Array.isArray(body.answers)) {
          return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
        }
        const requestSignature = JSON.stringify(body)
        const answerScope = agentOperationIdempotencyScope(
          'answer',
          workspaceId,
          run.run_id,
          access.user.user_id,
          idempotencyKey.trim(),
        )
        const replay = agentAnswerIdempotency.get(answerScope)
        if (replay) {
          if (replay.signature !== requestSignature) {
            return fail(
              409,
              'AGENT_MESSAGE_IDEMPOTENCY_CONFLICT',
              '幂等键已用于不同的输入回答',
            )
          }
          return { status: 202, body: ok(run, 'req_preview_agent_answer_replay') }
        }
        if (run.status !== 'waiting_input' || !run.pending_input_id) {
          return fail(409, 'AGENT_INPUT_STATE_CONFLICT', '当前运行没有等待回答的追问')
        }
        // 追问身份必须完全匹配，否则说明界面渲染的是过期的挂起点。
        if (body.pending_input_id !== run.pending_input_id ||
          body.pending_input_version !== run.pending_input_version ||
          body.expected_checkpoint_version !== run.checkpoint_version) {
          return fail(409, 'AGENT_INPUT_STATE_CONFLICT', '追问已过期，请重新读取运行状态')
        }

        const messages = agentSessionMessages.get(run.session_id) ?? []
        const questionMessage = [...messages].reverse().find((message) =>
          message.run_id === run.run_id &&
          message.message_type === 'input_request' &&
          message.pending_input_id === run.pending_input_id)
        const expectedQuestionIds = (questionMessage?.content?.questions ?? [])
          .map((question) => question?.question_id)
          .filter((questionId) => typeof questionId === 'string')
        const answerEntries = Object.entries(body.answers)
        if (expectedQuestionIds.length === 0 ||
          answerEntries.length !== expectedQuestionIds.length ||
          answerEntries.some(([questionId, value]) =>
            !expectedQuestionIds.includes(questionId) ||
            typeof value !== 'string' || !value.trim() || value.length > 20000)) {
          return fail(400, 'VALIDATION_ERROR', '回答必须完整覆盖当前追问且内容不能为空')
        }

        agentAnswerIdempotency.set(answerScope, { signature: requestSignature })
        const answerMessage = appendAgentMessage(run, {
          role: 'user',
          messageType: 'input_response',
          content: { answers: body.answers },
          pendingInputId: run.pending_input_id,
        })
        const answeredInputId = run.pending_input_id
        run.status = 'running'
        run.pending_input_id = null
        run.pending_input_version = null
        appendAgentEvent(run.run_id, 'run.input_received', { pending_input_id: answeredInputId }, answerMessage)

        if (agentActionAutoplayEnabled) {
          schedulePreviewAgentAction(run.run_id)
        } else {
          setTimeout(() => completePreviewAgentRun(run), 900)
        }

        return { status: 202, body: ok(run, 'req_preview_agent_answer') }
      }

      if (method === 'POST' && parts.length === 4) {
        const terminal = new Set(['completed', 'failed', 'cancelled', 'manual_repair'])
        const reason = typeof body?.reason === 'string' && body.reason.trim() ? body.reason.trim() : null
        const controlKey = request.headers['idempotency-key']
        if (typeof controlKey !== 'string' || !controlKey.trim() || controlKey.length > 200) {
          return fail(400, 'VALIDATION_ERROR', '缺少或非法的 Idempotency-Key')
        }
        if (body !== null && typeof body === 'object' && !Array.isArray(body) &&
          Object.keys(body).some((field) => field !== 'reason')) {
          return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
        }

        const controlAction = parts[3]
        if (!['pause', 'resume', 'cancel'].includes(controlAction)) {
          return fail(404, 'HTTP_404', '资源不存在')
        }
        const controlScope = agentOperationIdempotencyScope(
          `control:${controlAction}`,
          workspaceId,
          run.run_id,
          access.user.user_id,
          controlKey.trim(),
        )
        const requestDigest = stableAgentDigest({
          workspace_id: workspaceId,
          actor_id: access.user.user_id,
          run_id: run.run_id,
          action: controlAction,
          reason,
        })
        const receipt = agentControlIdempotency.get(controlScope)
        if (receipt) {
          if (receipt.requestDigest !== requestDigest) {
            return fail(
              409,
              'AGENT_CONTROL_IDEMPOTENCY_CONFLICT',
              '幂等键已用于不同的 Run 控制请求',
            )
          }
          return {
            status: 202,
            body: ok(run, `req_preview_agent_${controlAction}_replay`),
          }
        }
        const acceptControl = (requestId) => {
          agentControlIdempotency.set(controlScope, { requestDigest })
          return { status: 202, body: ok(run, requestId) }
        }

        if (controlAction === 'pause') {
          if (run.status === 'paused') {
            return acceptControl('req_preview_agent_pause_noop')
          }
          if (terminal.has(run.status) || ['waiting_input', 'waiting_decision'].includes(run.status)) {
            return fail(409, 'AGENT_RUN_STATE_CONFLICT', '当前状态不允许暂停')
          }
          run.status = 'paused'
          run.command_sequence += 1
          appendAgentEvent(run.run_id, 'run.paused', reason ? { reason } : {})
          return acceptControl('req_preview_agent_pause')
        }

        if (controlAction === 'resume') {
          if (['queued', 'running'].includes(run.status)) {
            return acceptControl('req_preview_agent_resume_noop')
          }
          if (run.status !== 'paused') {
            return fail(409, 'AGENT_RUN_STATE_CONFLICT', '只有已暂停的运行可以恢复')
          }
          run.status = 'running'
          run.command_sequence += 1
          appendAgentEvent(run.run_id, 'run.resumed', reason ? { reason } : {})
          return acceptControl('req_preview_agent_resume')
        }

        if (controlAction === 'cancel') {
          if (run.status === 'cancelled') {
            return acceptControl('req_preview_agent_cancel_noop')
          }
          if (terminal.has(run.status)) {
            return fail(409, 'AGENT_RUN_STATE_CONFLICT', '运行已结束')
          }
          if (run.pending_action_id) {
            const pendingAction = agentActions.get(run.pending_action_id)
            if (pendingAction?.status === 'waiting_decision') {
              pendingAction.status = 'invalidated'
              pendingAction.action_version += 1
              pendingAction.updated_at = now()
            }
          }
          run.status = 'cancelled'
          run.pending_input_id = null
          run.pending_input_version = null
          run.pending_action_id = null
          run.pending_action_version = null
          run.terminal_reason = reason ?? 'cancelled_by_user'
          run.command_sequence += 1
          appendAgentEvent(run.run_id, 'run.cancelled', reason ? { reason } : {})
          return acceptControl('req_preview_agent_cancel')
        }
      }
    }
  }

  if (parts[0] === 'workspaces' && parts[1]) {
    const targetId = decodeURIComponent(parts[1])
    const record = workspaceRecords.get(targetId)
    const targetAccess = access.user.workspaces.find(
      (item) => item.workspace_id === targetId,
    )
    if (!record || !targetAccess) {
      return fail(404, 'HTTP_404', 'Workspace 不存在')
    }
    const role = targetAccess.role

    if (method === 'GET' && parts.length === 2) {
      return { status: 200, body: ok(workspaceResponseData(record, role), 'req_preview_workspace') }
    }

    if (method === 'PATCH' && parts.length === 2) {
      if (!memberManageRoles.has(role)) return fail(403, 'HTTP_403', '当前角色不能配置工作区')
      if (
        body === null || typeof body !== 'object' || Array.isArray(body) ||
        Object.keys(body).some((field) => !workspaceUpdateFields.has(field)) ||
        (body.name !== undefined && (typeof body.name !== 'string' || !body.name.trim() || body.name.trim().length > 200)) ||
        (body.reviewer_can_run_agent !== undefined && typeof body.reviewer_can_run_agent !== 'boolean')
      ) {
        return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
      }
      if (body.name !== undefined) {
        record.name = body.name.trim()
        for (const user of usersById.values()) {
          const item = user.workspaces?.find((entry) => entry.workspace_id === targetId)
          if (item) item.workspace_name = record.name
        }
      }
      if (body.reviewer_can_run_agent !== undefined) {
        record.reviewer_can_run_agent = body.reviewer_can_run_agent
      }
      return { status: 200, body: ok(workspaceResponseData(record, role), 'req_preview_workspace_updated') }
    }

    if (method === 'DELETE' && parts.length === 2) {
      if (role !== 'owner') return fail(403, 'HTTP_403', '只有所有者可以删除工作区')
      workspaceRecords.delete(targetId)
      workspaceApiKeys.delete(targetId)
      for (const user of usersById.values()) {
        if (!user.workspaces) continue
        const index = user.workspaces.findIndex((entry) => entry.workspace_id === targetId)
        if (index >= 0) user.workspaces.splice(index, 1)
      }
      return { status: 204 }
    }

    if (method === 'POST' && parts[2] === 'transfer' && parts.length === 3) {
      if (role !== 'owner') return fail(403, 'HTTP_403', '只有所有者可以移交工作区')
      if (body === null || typeof body !== 'object' || Array.isArray(body) ||
        Object.keys(body).some((field) => field !== 'target_user_id') ||
        typeof body.target_user_id !== 'string' || !body.target_user_id.trim()) {
        return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
      }
      const target = usersById.get(body.target_user_id.trim())
      const targetMembership = target?.workspaces?.find((entry) => entry.workspace_id === targetId)
      if (!target || !targetMembership) return fail(404, 'HTTP_404', '目标成员不存在')
      if (target.user_id === access.user.user_id) {
        return fail(409, 'HTTP_409', '不能把所有权移交给自己')
      }
      targetMembership.role = 'owner'
      targetAccess.role = 'admin'
      return { status: 204 }
    }

    if (parts[2] === 'members') {
      if (!memberManageRoles.has(role)) return fail(403, 'HTTP_403', '当前角色不能管理成员')

      if (method === 'GET' && parts.length === 3) {
        return { status: 200, body: ok(workspaceMembers(targetId), 'req_preview_members') }
      }

      if (parts[3] && parts.length === 4) {
        const memberId = decodeURIComponent(parts[3])
        const member = usersById.get(memberId)
        const membership = member?.workspaces?.find((entry) => entry.workspace_id === targetId)
        if (!member || !membership) return fail(404, 'HTTP_404', '成员不存在')
        if (membership.role === 'owner') {
          return fail(409, 'HTTP_409', '所有者角色只能通过移交变更')
        }

        if (method === 'PATCH') {
          if (body === null || typeof body !== 'object' || Array.isArray(body) ||
            Object.keys(body).some((field) => field !== 'role') ||
            !assignableRoles.has(body.role)) {
            return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
          }
          membership.role = body.role
          return { status: 204 }
        }

        if (method === 'DELETE') {
          member.workspaces.splice(member.workspaces.indexOf(membership), 1)
          return { status: 204 }
        }
      }
    }

    if (parts[2] === 'invitations') {
      if (!memberManageRoles.has(role)) return fail(403, 'HTTP_403', '当前角色不能邀请成员')
      const invitationWorkspace = {
        organization_id: record.organization_id,
        organization_name: targetAccess.organization_name,
        workspace_id: targetId,
        workspace_name: record.name,
      }
      const invitedBy = access.user.user_id

      if (method === 'GET' && parts.length === 3) {
        const rows = [...invitations.values()]
          .filter((item) => item.workspace.workspace_id === targetId)
          .sort((left, right) => Date.parse(right.created_at) - Date.parse(left.created_at))
          .map(invitationSummary)
        return { status: 200, body: ok(rows, 'req_preview_invitations') }
      }

      if (method === 'POST' && parts.length === 3) {
        if (body === null || typeof body !== 'object' || Array.isArray(body) ||
          Object.keys(body).some((field) => !memberRequestFields.has(field)) ||
          typeof body.email !== 'string' || !emailPattern.test(body.email.trim()) ||
          !assignableRoles.has(body.role)) {
          return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
        }
        const email = body.email.trim()
        const existing = usersByEmail.get(email.toLowerCase())
        if (existing?.workspaces?.some((entry) => entry.workspace_id === targetId)) {
          return fail(409, 'HTTP_409', '该账号已经是工作区成员')
        }
        const issued = issueInvitation({
          email,
          role: body.role,
          workspace: invitationWorkspace,
          invitedBy,
        })
        return {
          status: 201,
          body: ok({
            invitation_id: issued.invitation.invitation_id,
            email,
            role: body.role,
            token: issued.token,
            expires_at: issued.invitation.expires_at,
          }, 'req_preview_invitation_created'),
        }
      }

      if (method === 'POST' && parts.length === 4 && parts[3] === 'batch') {
        if (body === null || typeof body !== 'object' || Array.isArray(body) ||
          Object.keys(body).some((field) => !batchInviteRequestFields.has(field)) ||
          !Array.isArray(body.emails) || body.emails.length === 0 ||
          body.emails.length > INVITE_BATCH_MAX_EMAILS ||
          body.emails.some((email) => typeof email !== 'string' || !emailPattern.test(email.trim())) ||
          !assignableRoles.has(body.role)) {
          return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
        }
        const issued = []
        const skipped = []
        const seen = new Set()
        for (const raw of body.emails) {
          const email = raw.trim()
          const key = email.toLowerCase()
          if (seen.has(key)) {
            skipped.push({ email: key, reason: '本次名单中重复出现' })
            continue
          }
          seen.add(key)
          const existing = usersByEmail.get(key)
          if (existing?.workspaces?.some((entry) => entry.workspace_id === targetId)) {
            skipped.push({ email: key, reason: '该用户已经是 Workspace 成员' })
            continue
          }
          const result = issueInvitation({
            email,
            role: body.role,
            workspace: invitationWorkspace,
            invitedBy,
          })
          issued.push({
            invitation_id: result.invitation.invitation_id,
            email,
            role: body.role,
            token: result.token,
            expires_at: result.invitation.expires_at,
          })
        }
        return {
          status: 201,
          body: ok({ issued, skipped }, 'req_preview_invitations_batch'),
        }
      }

      if (parts.length >= 4) {
        const found = findInvitation(targetId, decodeURIComponent(parts[3]))
        if (!found) return fail(404, 'HTTP_404', '邀请不存在')

        if (method === 'POST' && parts.length === 5 && parts[4] === 'resend') {
          if (found.invitation.accepted) {
            return fail(409, 'HTTP_409', '邀请已被接受，无法重发')
          }
          const reissued = issueInvitation({
            email: found.invitation.email,
            role: found.invitation.role,
            workspace: invitationWorkspace,
            invitedBy,
          })
          return {
            status: 200,
            body: ok({
              invitation_id: reissued.invitation.invitation_id,
              email: reissued.invitation.email,
              role: reissued.invitation.role,
              token: reissued.token,
              expires_at: reissued.invitation.expires_at,
            }, 'req_preview_invitation_resent'),
          }
        }

        if (method === 'DELETE' && parts.length === 4) {
          if (found.invitation.accepted) {
            return fail(409, 'HTTP_409', '邀请已被接受，请改为移除成员')
          }
          found.invitation.revoked_at ??= now()
          return { status: 204 }
        }
      }
    }

    if (parts[2] === 'invite-links') {
      if (!memberManageRoles.has(role)) return fail(403, 'HTTP_403', '当前角色不能管理邀请码')

      if (method === 'GET' && parts.length === 3) {
        const rows = [...workspaceInviteLinks.values()]
          .filter((link) => link.workspace_id === targetId)
          .sort((left, right) => Date.parse(right.created_at) - Date.parse(left.created_at))
          .map((link) => inviteLinkData(link))
        return { status: 200, body: ok(rows, 'req_preview_invite_links') }
      }

      if (method === 'POST' && parts.length === 3) {
        if (body === null || typeof body !== 'object' || Array.isArray(body) ||
          Object.keys(body).some((field) => !inviteLinkRequestFields.has(field)) ||
          typeof body.label !== 'string' || !body.label.trim() || body.label.trim().length > 200 ||
          !inviteLinkRoleValues.has(body.role) ||
          (body.max_uses !== undefined && body.max_uses !== null &&
            (!Number.isInteger(body.max_uses) || body.max_uses < 1 || body.max_uses > 1000)) ||
          (body.expires_at !== undefined && body.expires_at !== null &&
            (typeof body.expires_at !== 'string' || Number.isNaN(Date.parse(body.expires_at))))) {
          return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
        }
        const inviteLinkId = nextId('ilk')
        const link = {
          invite_link_id: inviteLinkId,
          workspace_id: targetId,
          label: body.label.trim(),
          code: `il_preview_${inviteLinkId}_${'0'.repeat(24)}`,
          role: body.role,
          max_uses: body.max_uses ?? null,
          used_count: 0,
          expires_at: body.expires_at ?? null,
          revoked_at: null,
          last_used_at: null,
          created_by_user_id: access.user.user_id,
          created_at: now(),
        }
        workspaceInviteLinks.set(inviteLinkId, link)
        return {
          status: 201,
          body: ok(inviteLinkData(link, link.code), 'req_preview_invite_link_created'),
        }
      }

      if (parts.length >= 4) {
        const link = workspaceInviteLinks.get(decodeURIComponent(parts[3]))
        if (!link || link.workspace_id !== targetId) {
          return fail(404, 'HTTP_404', '邀请码不存在')
        }

        if (method === 'POST' && parts.length === 5 && parts[4] === 'rotate') {
          if (link.revoked_at) return fail(409, 'HTTP_409', '邀请码已吊销，请新建一条')
          link.code = `il_preview_${link.invite_link_id}_${nextId('rot')}`
          return {
            status: 200,
            body: ok(inviteLinkData(link, link.code), 'req_preview_invite_link_rotated'),
          }
        }

        if (method === 'DELETE' && parts.length === 4) {
          link.revoked_at ??= now()
          return { status: 204 }
        }
      }
    }

    if (parts[2] === 'api-keys') {
      if (!memberManageRoles.has(role)) return fail(403, 'HTTP_403', '当前角色不能管理 API 密钥')
      const keys = workspaceApiKeys.get(targetId) ?? []

      if (method === 'GET' && parts.length === 3) {
        return { status: 200, body: ok(keys, 'req_preview_api_keys') }
      }

      if (method === 'POST' && parts.length === 3) {
        if (body === null || typeof body !== 'object' || Array.isArray(body) ||
          Object.keys(body).some((field) => !apiKeyRequestFields.has(field)) ||
          typeof body.name !== 'string' || !body.name.trim() || body.name.trim().length > 200 ||
          !apiKeyRoleValues.has(body.role) ||
          (body.expires_at !== undefined && body.expires_at !== null &&
            (typeof body.expires_at !== 'string' || Number.isNaN(Date.parse(body.expires_at))))) {
          return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
        }
        const apiKeyId = nextId('apikey')
        const created = {
          api_key_id: apiKeyId,
          name: body.name.trim(),
          token_prefix: `ak_preview_${apiKeyId.slice(-6)}`,
          role: body.role,
          expires_at: body.expires_at ?? null,
          revoked_at: null,
          last_used_at: null,
          created_at: now(),
        }
        workspaceApiKeys.set(targetId, [...keys, created])
        return {
          status: 201,
          body: ok({ ...created, token: `${created.token_prefix}.${nextId('secret')}` }, 'req_preview_api_key_created'),
        }
      }

      if (method === 'DELETE' && parts[3] && parts.length === 4) {
        const apiKeyId = decodeURIComponent(parts[3])
        const target = keys.find((item) => item.api_key_id === apiKeyId)
        if (!target) return fail(404, 'HTTP_404', 'API 密钥不存在')
        if (target.revoked_at) return fail(409, 'HTTP_409', 'API 密钥已吊销')
        target.revoked_at = now()
        return { status: 204 }
      }
    }
  }

  if (parts[0] === 'resume-skill-candidates') {
    if (method === 'GET' && parts.length === 1) {
      const status = requestUrl.searchParams.get('status')
      const filtered = status
        ? resumeSkillCandidates.filter((item) => item.status === status)
        : resumeSkillCandidates
      return { status: 200, body: ok(pageData(filtered, requestUrl), 'req_preview_resume_skill_candidates') }
    }

    if (method === 'POST' && parts[1] && (parts[2] === 'approve' || parts[2] === 'reject') && parts.length === 3) {
      if (!reviewRoles.has(access.workspace.role)) {
        return fail(403, 'HTTP_403', '当前角色不能复核候选技能')
      }

      const candidate = resumeSkillCandidates.find((item) => item.candidate_id === parts[1])
      if (!candidate) return fail(404, 'RESUME_SKILL_CANDIDATE_NOT_FOUND', '候选技能不存在')
      if (candidate.status !== 'pending') {
        return fail(409, 'RESUME_SKILL_REVIEW_CONFLICT', '候选技能已被复核')
      }
      if (body === null || typeof body !== 'object' || Array.isArray(body)) {
        return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
      }

      if (parts[2] === 'reject') {
        if (Object.keys(body).some((field) => field !== 'note') || typeof body.note !== 'string' || !body.note.trim()) {
          return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
        }
        candidate.status = 'rejected'
        candidate.review_note = body.note.trim()
        candidate.reviewed_by = access.user.user_id
        candidate.reviewed_at = now()
        candidate.updated_at = now()
        return { status: 200, body: ok({ ...candidate }, 'req_preview_resume_skill_reject') }
      }

      const approveFields = new Set(['canonical_name', 'category', 'aliases', 'description', 'note'])
      const aliases = body.aliases ?? []
      if (
        Object.keys(body).some((field) => !approveFields.has(field)) ||
        typeof body.canonical_name !== 'string' || !body.canonical_name.trim() ||
        typeof body.category !== 'string' || !skillCategories.has(body.category) ||
        !Array.isArray(aliases) ||
        aliases.some((alias) => typeof alias !== 'string' || !alias.trim()) ||
        new Set(aliases.map((alias) => alias.toLowerCase())).size !== aliases.length
      ) {
        return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
      }

      const approvedSkillId = nextId('skill')
      skills.push({
        skill_id: approvedSkillId,
        skill_name: body.canonical_name.trim(),
        normalized_name: candidate.normalized_name,
        category: body.category,
        description: body.description ?? null,
        aliases,
        status: 'draft',
        merged_into_skill_id: null,
      })
      candidate.status = 'approved'
      candidate.approved_resume_skill_id = approvedSkillId
      candidate.review_note = body.note?.trim() ?? null
      candidate.reviewed_by = access.user.user_id
      candidate.reviewed_at = now()
      candidate.updated_at = now()
      return { status: 200, body: ok({ ...candidate }, 'req_preview_resume_skill_approve') }
    }
  }

  if (parts[0] === 'review-items') {
    if (method === 'GET' && parts.length === 1) {
      let filtered = reviews
      const resourceType = requestUrl.searchParams.get('resource_type')
      const status = requestUrl.searchParams.get('status')
      if (resourceType) filtered = filtered.filter((item) => item.resource_type === resourceType)
      if (status) filtered = filtered.filter((item) => item.status === status)
      return { status: 200, body: ok(pageData(filtered, requestUrl), 'req_preview_reviews') }
    }
    if (method === 'POST' && parts[1] && parts[3] === 'transitions') {
      if (
        body === null ||
        typeof body !== 'object' ||
        Array.isArray(body) ||
        Object.keys(body).some((field) => !reviewRequestFields.has(field)) ||
        !reviewActions.has(body.action) ||
        !reviewStatuses.has(body.expected_status) ||
        (
          body.note !== undefined &&
          body.note !== null &&
          (typeof body.note !== 'string' || !body.note.trim())
        )
      ) {
        return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
      }
      if (!canRunReviewTransition(access.workspace.role, body.action)) {
        return fail(403, 'HTTP_403', '当前角色不能执行该审核状态迁移')
      }
      const item = reviews.find((entry) => entry.resource_type === parts[1] && entry.resource_id === parts[2])
      if (!item) return fail(404, 'REVIEW_ITEM_NOT_FOUND', '审核资源不存在')
      if (body.expected_status !== item.status) {
        return fail(409, 'REVIEW_STATUS_CONFLICT', '审核资源状态已变化')
      }
      const targetStatus = reviewTransitions[item.status]?.[body.action]
      if (!targetStatus) {
        return fail(409, 'REVIEW_TRANSITION_CONFLICT', '当前状态不允许执行该审核动作')
      }
      if (['reject', 'archive'].includes(body.action) && body.note == null) {
        return fail(400, 'REVIEW_NOTE_REQUIRED', '该审核动作必须填写说明')
      }
      const from = item.status
      item.status = targetStatus
      item.allowed_actions = reviewAllowedActions(item.status)
      const auditId = nextId('audit')
      audits.unshift({
        audit_id: auditId,
        actor_type: 'user',
        actor_id: access.user.user_id,
        action: `review.${body.action}`,
        resource_type: item.resource_type,
        resource_id: item.resource_id,
        before_data: { status: from },
        after_data: {
          status: item.status,
          ...(body.note ? { note: body.note.trim() } : {}),
        },
        request_id: null,
        created_at: now(),
      })
      return { status: 200, body: ok({ resource_type: item.resource_type, resource_id: item.resource_id, action: body.action, from_status: from, status: item.status, allowed_actions: item.allowed_actions, audit_id: auditId }, 'req_preview_review_transition') }
    }
  }

  if (parts[0] === 'audit-logs' && method === 'GET') {
    let filtered = audits
    const resourceType = requestUrl.searchParams.get('resource_type')
    const resourceId = requestUrl.searchParams.get('resource_id')
    if (resourceType) filtered = filtered.filter((item) => item.resource_type === resourceType)
    if (resourceId) filtered = filtered.filter((item) => item.resource_id === resourceId)
    return { status: 200, body: ok(pageData(filtered, requestUrl), 'req_preview_audit') }
  }

  if (parts[0] === 'graphs') {
    if (method === 'GET' && parts[1] === 'jobs' && parts[2]) {
      const graph = graphJob(parts[2])
      return graph ? { status: 200, body: ok(graph, 'req_preview_job_graph') } : fail(404, 'JOB_GRAPH_NOT_FOUND', '岗位图谱不存在')
    }
    if (method === 'GET' && parts[1] === 'fields' && parts[2]) {
      const graph = graphField(parts[2])
      return graph ? { status: 200, body: ok(graph, 'req_preview_field_graph') } : fail(404, 'FIELD_GRAPH_NOT_FOUND', '领域图谱不存在')
    }
    if (method === 'POST' && parts[1] === 'snapshots') {
      const snapshotId = nextId('snapshot')
      const content = buildGraphSnapshotContent()
      const snapshot = { snapshot_id: snapshotId, label: body.label ?? null, created_at: now(), ...content }
      graphSnapshots.set(snapshotId, snapshot)
      return { status: 201, body: ok({ snapshot_id: snapshotId, ...snapshot.stats, created_at: snapshot.created_at, rebuild_performed: body.rebuild === true }, 'req_preview_snapshot') }
    }
    if (method === 'GET' && parts[1] === 'snapshots' && parts[3] === 'export') {
      const snapshot = graphSnapshots.get(parts[2])
      return snapshot ? { status: 200, body: ok(snapshot, 'req_preview_snapshot_export') } : fail(404, 'GRAPH_SNAPSHOT_NOT_FOUND', '图谱快照不存在')
    }
  }

  return fail(404, 'NOT_FOUND', '本地演示接口未提供该路径')
}

function sendJson(response, statusCode, payload, headers = {}) {
  response.writeHead(statusCode, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store', ...headers })
  response.end(JSON.stringify(payload))
}

function sendEmpty(response, statusCode, headers = {}) {
  response.writeHead(statusCode, { 'Cache-Control': 'no-store', ...headers })
  response.end()
}

function sendBinary(response, statusCode, payload, headers = {}) {
  response.writeHead(statusCode, { 'Cache-Control': 'no-store', ...headers })
  response.end(payload)
}

const server = createServer(async (request, response) => {
  const requestUrl = new URL(request.url ?? '/', `http://${host}:${port}`)
  let body = {}
  try {
    if (request.method !== 'GET' && request.method !== 'HEAD') body = await readRequestBody(request)
    const result = handleRoute(request.method ?? 'GET', requestUrl.pathname, requestUrl, body, request)
    if (result.redirect) {
      sendEmpty(response, result.status ?? 303, {
        ...result.headers,
        Location: result.redirect,
      })
    } else if (result.binary !== undefined) sendBinary(response, result.status ?? 200, result.binary, result.headers)
    else if (result.body === undefined) sendEmpty(response, result.status ?? 204, result.headers)
    else sendJson(response, result.status ?? 200, result.body, result.headers)
  } catch (error) {
    console.error(error)
    sendJson(response, 400, fail(400, 'PREVIEW_REQUEST_ERROR', '本地演示请求无法解析').body)
  }
})

/**
 * Workspace 事件流。真实后端同样是只下行：创建、回答、暂停、恢复和取消一律走 HTTP。
 * 这里手写 RFC 6455 的服务端帧，避免为预览服务引入 ws 依赖。
 */
function rejectUpgrade(socket, status, message) {
  socket.write(`HTTP/1.1 ${status} ${message}\r\nConnection: close\r\n\r\n`)
  socket.destroy()
}

server.on('upgrade', (request, socket) => {
  const requestUrl = new URL(request.url ?? '/', `http://${host}:${port}`)
  if (requestUrl.pathname !== `${apiPrefix}/agent/events`) {
    return rejectUpgrade(socket, 404, 'Not Found')
  }
  const key = request.headers['sec-websocket-key']
  if (typeof key !== 'string' || !key) {
    return rejectUpgrade(socket, 400, 'Bad Request')
  }

  const auth = currentSession(request)
  if (auth.status) return rejectUpgrade(socket, 401, 'Unauthorized')

  const workspaceId = requestUrl.searchParams.get('workspace_id')
  const membership = workspaceId
    ? auth.user.workspaces?.find((item) => item.workspace_id === workspaceId)
    : null
  if (!membership) return rejectUpgrade(socket, 403, 'Forbidden')
  if (!canRunAgent(workspaceId, membership.role)) {
    return rejectUpgrade(socket, 403, 'Forbidden')
  }

  const accept = createHash('sha1')
    .update(`${key}258EAFA5-E914-47DA-95CA-C5AB0DC85B11`)
    .digest('base64')
  socket.write([
    'HTTP/1.1 101 Switching Protocols',
    'Upgrade: websocket',
    'Connection: Upgrade',
    `Sec-WebSocket-Accept: ${accept}`,
    '\r\n',
  ].join('\r\n'))
  socket.setNoDelay(true)

  const client = { socket, workspaceId, actorId: auth.user.user_id }
  agentStreamClients.add(client)

  const afterSequence = Math.max(0, Number(requestUrl.searchParams.get('after_sequence') ?? '0'))
  const log = agentWorkspaceEvents.get(workspaceId) ?? []
  const head = workspaceEventHead(workspaceId)
  sendStreamFrame(client, {
    type: 'connection.ready',
    schema_version: AGENT_STREAM_SCHEMA_VERSION,
    connection_id: nextId('conn'),
    generation: 1,
    workspace_id: workspaceId,
    head_sequence: head,
    heartbeat_interval_ms: AGENT_STREAM_HEARTBEAT_MS,
  })

  if (afterSequence > head) {
    // 客户端游标超前于服务端，只能让它按 HTTP 重放后重连，不能假装同步。
    sendStreamFrame(client, {
      type: 'connection.resync_required',
      schema_version: AGENT_STREAM_SCHEMA_VERSION,
      reason: 'cursor_ahead_of_head',
      requested_after_sequence: afterSequence,
      available_from_sequence: 0,
      head_sequence: head,
    })
  } else {
    for (const event of log.filter((item) =>
      item.stream_sequence > afterSequence &&
      ownsAgentWorkspaceEvent(item, auth.user.user_id))) {
      sendStreamFrame(client, {
        type: 'agent.event',
        schema_version: AGENT_STREAM_SCHEMA_VERSION,
        event,
      })
    }
  }

  const heartbeat = setInterval(() => {
    sendStreamFrame(client, {
      type: 'connection.heartbeat',
      schema_version: AGENT_STREAM_SCHEMA_VERSION,
      head_sequence: workspaceEventHead(workspaceId),
      sent_at: now(),
    })
  }, AGENT_STREAM_HEARTBEAT_MS)

  const teardown = () => {
    clearInterval(heartbeat)
    agentStreamClients.delete(client)
    socket.destroy()
  }
  // 只下行：客户端发来的任何数据帧都会终止连接，与真实后端一致。
  socket.on('data', (chunk) => {
    const opcode = chunk.length > 0 ? chunk[0] & 0x0f : 0x8
    if (opcode === 0x8) return teardown()
    teardown()
  })
  socket.on('error', teardown)
  socket.on('close', teardown)
})

server.listen(port, host, () => console.log(`ARTIFEX preview API running at http://${host}:${port}`))
