/* 简历解析工作台视图契约。所有可变状态均来自真实后端 API。 */

export type ParseQueueStatus =
  | 'waiting'
  | 'parsing'
  | 'confirmed'
  | 'failed'

export type ParseFailure = {
  code: string
  message: string
  detail: string | null
  retry_count: number
  max_retries: number | null
  retryable: boolean
}

export type ParseQueueItem = {
  /** 即后端 resume_id。 */
  id: string
  file_name: string
  /** 小写扩展名，如 'pdf' | 'docx'。 */
  file_type: string
  /** 从文件名/画像推导；推导不出为 null。 */
  candidate_name: string | null
  status: ParseQueueStatus
  /**
   * 1 起的排队名次（队首那份就是 1，后端 schema 用 ge=1 固化），**不是**
   * 「前方还有几份」。渲染一律走 format.ts 的 formatQueuePosition。
   */
  queue_position: number | null
  /** 0–1，由最新解析 run 返回。 */
  progress: number | null
  stage: string | null
  stage_label: string | null
  /** 整体置信度 0–1，解析成功后存在。 */
  confidence: number | null
  /** 待确认技能数（succeeded 且未完成校对时存在）。 */
  low_confidence_count: number | null
  skill_count: number | null
  submitted_at: string
  /** confirmed 后即本简历 id（人才库以简历为主体）。 */
  talent_id: string | null
  error: ParseFailure | null
}

export type ParseQueueCounts = {
  all: number
  parsing: number
  confirmed: number
  failed: number
}

export type ParseQueuePage = {
  items: ParseQueueItem[]
  counts: ParseQueueCounts
  page: number
  page_size: number
  total: number
  has_next: boolean
  /** 后端本次用于聚合的记录数。 */
  snapshot_limit: number
  /** 后端聚合结果是否被截断。 */
  snapshot_truncated: boolean
}

export type TodayStats = {
  parsed_count: number
  /** 成功解析并直接写入人才库的版本数。 */
  imported_count: number
  /** 0–1；今日无完成条目时为 null。 */
  success_rate: number | null
  /** 成功解析任务的平均耗时（秒）；无有效样本时为 null。 */
  avg_seconds: number | null
  snapshot_limit: number
  snapshot_truncated: boolean
}

export type ParseSettings = {
  normalize_skills: boolean
  hallucination_guard: boolean
}

export type UploadRejection = { file_name: string; reason: string }

export type UploadReceipt = {
  accepted: number
  items: Array<{
    resume_id: string
    file_name: string
    parse_status: 'pending' | 'running'
  }>
  rejected: UploadRejection[]
}

// —— 校对工作台（UI-W3）——

/** 左栏证据锚点：来自技能的 evidence_text（真实原文片段）。 */
export type EvidenceAnchor = {
  id: string
  /** 归属技能名。 */
  label: string
  snippet: string
  /** 该锚点关联的待确认项 id（与右侧联动）。 */
  skill_id: string
  state: 'high' | 'review'
}

export type ReviewBlock = {
  id: string
  label: string
  page: number
  confidence: number
  state: 'high' | 'review' | 'unused'
  rect: { left: number; top: number; width: number; height: number }
}

/** 一页可叠加坐标标注的底图。 */
export type ReviewPage = {
  page_no: number
  /** 宽高比用，源单位。 */
  width: number
  height: number
  /**
   * 该页是否有底图可取。为 false 时视图只画框不画底图，不要用占位图冒充
   * 「这页是空白的」。
   *
   * 注意底图必须走 fetch 取 blob：图片端点受工作区隔离保护，而 `<img src>`
   * 带不上 X-Workspace-ID 头。
   */
  image_available: boolean
}

/**
 * 证据在页面上的位置。一个 segment 可能被多个校对项引用，因此 item_ids 是数组；
 * 为空表示这块原文没有被任何编辑项引用（仍可展示，但不参与联动）。
 */
export type ReviewEvidenceRegion = {
  segment_id: string
  page_no: number
  rect: { left: number; top: number; width: number; height: number }
  /** 关联的技能 id；兼容旧调用。 */
  skill_ids: string[]
  /** 关联的全部校对项 id（技能、经历、教育、项目、字段）。 */
  item_ids: string[]
  /** 被引用技能里是否存在待确认项，决定高亮配色。 */
  state: 'high' | 'review'
}

/** 坐标来源。ocr 是模型推断，界面需如实标注可信度差异。 */
export type ReviewLayoutSource = 'digital_pdf' | 'ocr'

export type ReviewField = {
  key: string
  label: string
  value: string
  /**
   * 后端 _build_basic_fields 对每个基本信息字段都返回 null，即「无字段级置信度」。
   * 视图必须按 null 降级（隐藏 chip 或显示「—」），不能落成 0 再渲染出「0%」。
   */
  confidence: number | null
  confirmed: boolean
  /**
   * 「工作经历 3 段」这类由下方列表推导出的摘要行。它们不是可确认目标
   * （patch_review 也不接受），视图不得把它们画成待确认项。
   */
  derived: boolean
  block_id: string
  evidence_segment_ids: string[]
}

export type ReviewItemStatus = 'pending' | 'confirmed'

export type ReviewItemOrigin = 'extracted' | 'manual'

export type ReviewExperience = {
  id: string
  /** 如「讯智科技 · 算法实习生」，从自由结构尽力解析。 */
  title: string
  period: string | null
  /**
   * 抽取层不产出履历级置信度，后端因此回传 null。视图必须按 null 降级，
   * 不能补一个 1 再渲染出「100%」这种后端从未算过的结论。
   */
  confidence: number | null
  status: ReviewItemStatus
  origin: ReviewItemOrigin
  warning: string | null
  block_id: string
  evidence_segment_ids: string[]
}

export type ReviewEducation = {
  id: string
  title: string
  period: string | null
  confidence: number | null
  block_id: string
  status: ReviewItemStatus
  origin: ReviewItemOrigin
  warning: string | null
  evidence_segment_ids: string[]
}

/** 项目经历与工作/教育经历共用一套校对语义。 */
export type ReviewProject = ReviewEducation

export type ReviewSkillState = 'default' | 'normalized' | 'low'

export type ReviewSkill = {
  id: string
  name: string
  confidence: number
  state: ReviewSkillState
  /** 已归一到图谱的技能（resolution_method 为归一类时）。 */
  normalized_to: string | null
  /** 低置信附注，如「待归一确认」。 */
  note: string | null
  status: ReviewItemStatus
  evidence_count: number
  evidence_snippet: string | null
  manually_confirmed: boolean
  block_id: string
  level?: string | null
}

export type ReviewSkillGroup = { label: string; skills: ReviewSkill[] }

export type ReviewResume = {
  id: string
  file_name: string
  candidate_name: string | null
  overall_confidence: number
  parse_seconds: number | null
  page_count: number
  graph_version: string
  pending_count: number
  skills_extracted: number
  skills_normalized: number
  warnings: string[]
  blocks: ReviewBlock[]
  anchors: EvidenceAnchor[]
  /** 可叠加标注的页面；为空表示后端没有恢复出版面几何。 */
  pages: ReviewPage[]
  /** 页面上的证据区域；为空表示无坐标可标注。 */
  regions: ReviewEvidenceRegion[]
  /** 坐标来源；无坐标时为 null。 */
  layout_source: ReviewLayoutSource | null
  basic_fields: ReviewField[]
  experiences: ReviewExperience[]
  educations: ReviewEducation[]
  projects: ReviewProject[]
  skill_groups: ReviewSkillGroup[]
  /**
   * 尚未逐项确认的履历项数量。与 pending_count 不同：这些项没有证据表明必须
   * 人工介入，只做提示，不阻塞确认入库。
   */
  unreviewed_count: number
  /** 乐观并发版本号；每次 mutation 都必须带上，成功后用响应值刷新。 */
  review_revision: number | null
  completed: boolean
  prev_id: string | null
  next_id: string | null
}

export type ReviewTargetType =
  | 'field'
  | 'experience'
  | 'education'
  | 'project'
  | 'skill'

export type ReviewPatchInput = {
  target_type: ReviewTargetType
  target_id: string
  action: 'confirm' | 'update' | 'remove'
  value?: string
  level?: string | null
  /** 乐观并发版本号；省略即放弃冲突检测，视图层一律显式传入。 */
  expected_revision?: number | null
}

export type AddReviewProfileItemInput = {
  target_type: 'experience' | 'education' | 'project'
  value: string
  expected_revision?: number | null
}

export type ReviewPatchResult = {
  pending_count: number
  unreviewed_count?: number
  review_revision?: number
  review_status?: 'pending' | 'confirmed'
  resume_run_skill_id?: string | null
}

export type AddReviewSkillInput = {
  name: string
  level?: string | null
  evidence_text?: string | null
  expected_revision?: number | null
}

export type AddReviewSkillResult = {
  /** 部分聚合接口回传完整技能；基础 /resumes 契约回传新条目 id。 */
  skill?: ReviewSkill
  pending_count: number
  unreviewed_count?: number
  review_revision?: number
  review_status?: 'pending' | 'confirmed'
  resume_run_skill_id?: string | null
}

export type ConfirmResumeResult = {
  status: 'confirmed'
  talent_id: string
  version: string
  parse_run_id?: string
  review_revision?: number
  confirmed_at?: string
}

// —— 人才库（UI-W6）与技能画像（UI-W4）——

export type TalentRow = {
  /** 即 resume_id。 */
  id: string
  name: string
  /** 最近一次匹配的目标岗位；从未匹配为 null。 */
  target_job: string | null
  top_skills: string[]
  skill_total: number
  /** 解析未产出整体置信度时为 null；渲染必须降级，不能显示 0%。 */
  confidence: number | null
  manual_confirmed: boolean
  /** 最近匹配综合分（0–100）；从未匹配为 null。 */
  last_score: number | null
  /** 简历上传导入时间。 */
  imported_at: string
}

export type TalentPage = {
  items: TalentRow[]
  page: number
  page_size: number
  total: number
  has_next: boolean
  /** 已确认人才快照的扫描上限；被截断时 total 与分页只覆盖快照内的记录。 */
  snapshot_limit: number
  snapshot_truncated: boolean
  /** 补齐 last_score / target_job 时扫描的成功匹配记录上限。 */
  match_snapshot_limit: number
  match_snapshot_truncated: boolean
}

export type TalentSkillLevel = 1 | 2 | 3

export type TalentSkill = {
  name: string
  level: TalentSkillLevel
  evidence_count: number
  /** 证据原文片段（真实 evidence_text）。 */
  evidence_snippet: string | null
}

export type TalentSkillGroup = { label: string; skills: TalentSkill[] }

export type TalentVersion = {
  parse_run_id?: string
  run_no?: number
  version: string
  date: string
  /** 该运行未产出整体置信度时为 null。 */
  confidence: number | null
  current: boolean
  status?: string
  trigger?: 'upload' | 'retry' | 'reparse' | 'edit' | 'restore'
  change_reason?: string | null
}

export type ResumeEditSkill = { name: string; level: string | null }

/**
 * 编辑器里一条结构化经历的公共字段。
 *
 * `source_index` 指回当前版本 parsed_result 里那条记录的下标，后端据此以原记录
 * 为底改写，编辑器没有暴露的键（证据锚点、block_id、条目级置信度）因此不会在
 * 一次人工编辑后消失；手工新增的行为 null。
 */
export type ResumeEditEntryDraft = {
  source_index: number | null
  start_date: string
  end_date: string
  description: string
}

export type ResumeEditEducationInput = {
  source_index: number | null
  school: string | null
  major: string | null
  degree: string | null
  start_date: string | null
  end_date: string | null
  description: string | null
}

export type ResumeEditExperienceInput = {
  source_index: number | null
  company: string | null
  title: string | null
  start_date: string | null
  end_date: string | null
  description: string | null
}

export type ResumeEditProjectInput = {
  source_index: number | null
  project_name: string | null
  role: string | null
  start_date: string | null
  end_date: string | null
  description: string | null
}

export type ResumeEditInput = {
  candidate_name: string
  work_experience_years: number
  education: ResumeEditEducationInput[]
  work_experiences: ResumeEditExperienceInput[]
  project_experiences: ResumeEditProjectInput[]
  skills: ResumeEditSkill[]
  change_reason: string
  expected_parse_run_id: string
}

export type ResumeVersionMutation = {
  resume_id: string
  parse_run_id: string
  run_no: number
  version: string
  status: 'confirmed'
  change_reason: string
}

export type ReparseResumeResult = {
  resume_id: string
  parse_run_id?: string
  parse_status: 'pending' | 'running'
  version?: string
}

export type TalentHistoryReport = {
  /** 即 match_id。 */
  report_id: string
  job_name: string
  score: number
  date: string
}

export type TalentLatestReport = {
  report_id: string
  score: number
  job_name: string
  missing: number
  improve: number
  owned: number
}

export type TalentProfile = {
  id: string
  name: string
  status_label: string
  /** 解析未产出整体置信度时为 null。 */
  confidence: number | null
  manual_confirmed: boolean
  /** 从教育经历推导；推导不出为 null。 */
  degree: string | null
  /** 后端已按 :g 去尾零；缺少画像时为「工作年限未知」。 */
  years_label: string
  /** years_label 的数值来源；缺少画像时为 null。 */
  work_experience_years: number | null
  /** 后端无结构化城市字段 → null。 */
  city: string | null
  target_job: string | null
  skill_total: number
  skill_groups: TalentSkillGroup[]
  versions: TalentVersion[]
  history_reports: TalentHistoryReport[]
  /** 该候选人的匹配历史超过 history_limit 时为 true。 */
  history_truncated: boolean
  /** 匹配历史一次最多回传的条数；提示文案里的数字取自这里，不要写死。 */
  history_limit: number
  latest_report: TalentLatestReport | null
}

export type GraphJob = {
  /** 即 job_id。 */
  id: string
  name: string
  /** 岗位版本，如「v3」。 */
  graph_version: string
  required_count: number
  must_count: number
  bonus_count: number
  /** 后端无预估匹配能力 → null（视图隐藏）。 */
  estimated_score: null
}

/** /resume-workbench/jobs 是分页查询，不是「全部已发布岗位」。 */
export type GraphJobPage = {
  items: GraphJob[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export type CreateMatchReportResult = {
  /** 即真实后端返回的 match_id。 */
  report_id: string
}

// —— 匹配诊断报告（UI-W5）——

export type ReportDimension = {
  key: string
  label: string
  /** 后端不公开维度权重 → null（视图隐藏权重标注）。 */
  weight: number | null
  /** 0–100。 */
  score: number
}

/**
 * 取自岗位版本上真实的 required/preferred 标注。历史匹配记录没有这个标注时
 * 为 null——匹配类型只说明技能怎么对上的，不能拿来推断岗位要不要。
 */
export type GapRequired = 'must' | 'bonus' | null

export type OwnedGapItem = { skill: string; note: string }

export type ImproveGapItem = {
  skill: string
  required: GapRequired
  note: string
}

export type MissingGapItem = {
  skill: string
  required: GapRequired
  note: string
  jd_evidence_count: number | null
}

/** 岗位没要求、候选人却具备的技能：单列展示，不进三列差距。 */
export type AdvantageGapItem = { skill: string; note: string }

/**
 * 学习路径来源。evidence_fallback 是后端没有模型时按既有证据拼出的保守兜底方案，
 * 界面必须显式标注，不能把它画成 AI 规划。
 */
export type LearningPathGenerator = 'structured_llm' | 'evidence_fallback'

export type LearningStage = {
  /** 如「阶段一 · 实践强化」。 */
  label: string
  title: string
  content: string
  resources: string
  /** 规划引擎给出的学习主题。 */
  topics: string[]
  /** 实练任务。 */
  tasks: string[]
  /** 验收标准。 */
  acceptance_criteria: string[]
  /** 交付物；引擎每阶段只产出一条，可能为空数组。 */
  deliverables: string[]
  /** 需要沉淀的验收证据。 */
  evidence_to_collect: string[]
  retest_from: number | null
  retest_to: number | null
}

export type LearningPathView = {
  strategy: string
  stages: LearningStage[]
  generator: LearningPathGenerator
  /** 兜底或降级时规划引擎给出的说明；正常生成为 null。 */
  generation_warning: string | null
}

export type MatchReport = {
  /** 即 match_id。 */
  id: string
  talent_id: string
  talent_name: string
  job_id: string
  job_name: string
  /** 岗位已不在目录中时为 null。 */
  graph_version: string | null
  created_at: string
  /** 0–100。 */
  total_score: number
  verdict: string
  dims: ReportDimension[]
  /**
   * 三列差距只覆盖岗位要求集合（必备 + 加分），已具备 / 待提升按证据引擎的
   * 裁定强度归类；额外优势另列，不计入三列。
   */
  gaps: {
    owned: OwnedGapItem[]
    improve: ImproveGapItem[]
    missing: MissingGapItem[]
    advantage: AdvantageGapItem[]
  }
  /** 尚未生成学习路径时为 null（按钮触发真实生成）。 */
  path: LearningPathView | null
}

export type LearningPlanResult = LearningPathView & {
  learning_path_id: string
}
