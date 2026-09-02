/*
 * GET /resumes/{id} → 校对工作台（UI-W3）视图形状的纯推导层。
 *
 * 队列 / 今日概览 / 人才库 / 画像 / 匹配报告的推导已全部由后端
 * /resume-workbench/* 聚合接口承担，api.ts 直接拿服务端算好的形状；这里只
 * 保留 toReviewResume 这一条前端仍需自己拼装的链路。后端缺失的能力在这里
 * 显式置空，由视图降级，不伪造。
 */

import { skillCategoryLabels } from '../graphs/graphAxis.ts'
import type {
  CandidateExperienceEpisode,
  CandidateProfile,
  CandidateResumeSkill,
  ResumeDetail,
} from '../candidate-workflow/types.ts'
import type {
  EvidenceAnchor,
  ReviewEducation,
  ReviewBlock,
  ReviewEvidenceRegion,
  ReviewExperience,
  ReviewField,
  ReviewItemOrigin,
  ReviewPage,
  ReviewProject,
  ReviewResume,
  ReviewSkill,
  ReviewSkillGroup,
} from './types.ts'

// —— 基础推导 ——

/** 从「张明_大模型算法工程师_简历.pdf」这类命名里取 2–4 字中文姓名。 */
export function deriveCandidateName(fileName: string): string | null {
  const match = /^([一-龥]{2,4})(?=[_\-–—.·（(\s]|简历)/u.exec(fileName)
  return match ? match[1] : null
}

type FreeRecord = Record<string, unknown>

function dictText(record: FreeRecord, keys: string[]): string | null {
  for (const key of keys) {
    const value = record[key]
    if (typeof value === 'string' && value.trim()) return value.trim()
  }
  return null
}

function firstStringValue(record: FreeRecord): string | null {
  for (const value of Object.values(record)) {
    if (typeof value === 'string' && value.trim()) return value.trim()
  }
  return null
}

function recordNumber(record: FreeRecord, keys: string[]): number | null {
  for (const key of keys) {
    const raw = record[key]
    // 后端用 null 明确表示「没有该数值」（如 basic_fields 的字段级置信度）。
    // Number(null) === 0 且 Number.isFinite(0) === true，直接转换会把「无值」
    // 伪造成 0，页面就会渲染出「0%」这种后端从未给过的结论。
    if (raw === null || raw === undefined || raw === '') continue
    const value = Number(raw)
    if (Number.isFinite(value)) return value
  }
  return null
}

function recordBoolean(record: FreeRecord, keys: string[]): boolean | null {
  for (const key of keys) {
    if (typeof record[key] === 'boolean') return record[key]
  }
  return null
}

const companyKeys = ['company', 'organization', 'employer', 'org', '公司', '单位', '机构']
const roleKeys = ['title', 'position', 'role', 'job_title', '职位', '岗位', '职务', '角色']
const nameKeys = ['name', 'project', 'project_name', '名称', '项目', '项目名称']
const startKeys = ['start', 'start_date', 'from', 'begin', '开始时间', '开始']
const endKeys = ['end', 'end_date', 'to', 'until', '结束时间', '结束']
const periodKeys = ['period', 'duration', 'time', 'date_range', '时间', '时间段', '起止时间']
const schoolKeys = ['school', 'university', 'college', 'institution', '学校', '院校']
const majorKeys = ['major', 'field', 'discipline', '专业']
const degreeKeys = ['degree', 'education', 'level', '学历', '学位']

function periodText(record: FreeRecord): string | null {
  const start = dictText(record, startKeys)
  const end = dictText(record, endKeys)
  if (start && end) return `${start} – ${end}`
  if (start) return `${start} 起`
  return dictText(record, periodKeys)
}

/**
 * 后端的 review_status 只有 confirmed 才是「有人确认过」。unreviewed 是默认值，
 * 必须原样落成 pending，不能像以前那样把未知当成已确认。
 */
function reviewItemStatus(record: FreeRecord): 'pending' | 'confirmed' {
  return dictText(record, ['review_status', 'status']) === 'confirmed'
    ? 'confirmed'
    : 'pending'
}

function reviewItemOrigin(record: FreeRecord): ReviewItemOrigin {
  return dictText(record, ['origin']) === 'manual' ? 'manual' : 'extracted'
}

function stringIds(value: unknown): string[] {
  if (!Array.isArray(value)) return []
  return value.filter((item): item is string => typeof item === 'string' && item.length > 0)
}

function addItemId(
  map: Map<string, string[]>,
  segmentId: string,
  itemId: string,
): void {
  const bucket = map.get(segmentId) ?? []
  if (!bucket.includes(itemId)) bucket.push(itemId)
  map.set(segmentId, bucket)
}

function episodeSegmentIds(
  profile: CandidateProfile | null | undefined,
  title: string,
  types: CandidateExperienceEpisode['episode_type'][],
): string[] {
  const episodes = profile?.evidence_profile?.episodes ?? []
  const tokens = title
    .split(/[·•|,/]/)
    .map((part) => part.trim().toLowerCase())
    .filter((part) => part.length >= 2)
  if (!tokens.length) return []
  const ranked = episodes
    .filter((episode) => types.includes(episode.episode_type))
    .map((episode) => {
      const hay = [episode.title, episode.organization ?? '', episode.role ?? '']
        .join(' ')
        .toLowerCase()
      return {
        episode,
        hits: tokens.filter((token) => hay.includes(token)).length,
      }
    })
    .filter((entry) => entry.hits > 0)
    .sort((left, right) => right.hits - left.hits)
  return ranked[0]?.episode.evidence_segment_ids ?? []
}

function withEpisodeEvidence<T extends { title: string; evidence_segment_ids: string[] }>(
  items: T[],
  profile: CandidateProfile | null | undefined,
  types: CandidateExperienceEpisode['episode_type'][],
): T[] {
  return items.map((item) => {
    if (item.evidence_segment_ids.length) return item
    const inferred = episodeSegmentIds(profile, item.title, types)
    return inferred.length ? { ...item, evidence_segment_ids: inferred } : item
  })
}

export function toReviewExperience(
  record: FreeRecord,
  index: number,
): ReviewExperience {
  const reviewValue = dictText(record, ['review_value'])
  const company = dictText(record, companyKeys)
  const role = dictText(record, roleKeys)
  const parts = [company, role].filter((part): part is string => part !== null)
  const title =
    reviewValue ?? (parts.length > 0
      ? parts.join(' · ')
      : (dictText(record, nameKeys) ?? firstStringValue(record) ?? `经历 ${index + 1}`))
  return {
    id: dictText(record, ['review_id', 'experience_id', 'id']) ?? `exp_${index}`,
    title,
    period: periodText(record),
    // 抽取层不产出履历级置信度：读不到就是 null，不补 1。
    confidence: recordNumber(record, ['confidence']),
    status: reviewItemStatus(record),
    origin: reviewItemOrigin(record),
    warning: dictText(record, ['review_warning', 'warning']),
    block_id: dictText(record, ['block_id']) ?? 'b_exp',
    evidence_segment_ids: stringIds(record.evidence_segment_ids),
  }
}

export function toReviewEducation(
  record: FreeRecord,
  index: number,
): ReviewEducation {
  const reviewValue = dictText(record, ['review_value'])
  const parts = [
    dictText(record, schoolKeys),
    dictText(record, majorKeys),
    dictText(record, degreeKeys),
  ].filter((part): part is string => part !== null)
  const title =
    reviewValue ?? (parts.length > 0
      ? parts.join(' · ')
      : (firstStringValue(record) ?? `教育经历 ${index + 1}`))
  return {
    id: dictText(record, ['review_id', 'education_id', 'id']) ?? `edu_${index}`,
    title,
    period: periodText(record),
    confidence: recordNumber(record, ['confidence']),
    block_id: dictText(record, ['block_id']) ?? 'b_edu',
    status: reviewItemStatus(record),
    origin: reviewItemOrigin(record),
    warning: dictText(record, ['review_warning', 'warning']),
    evidence_segment_ids: stringIds(record.evidence_segment_ids),
  }
}

const projectNameKeys = ['project_name', 'name', 'project', 'title', '项目', '项目名称']

export function toReviewProject(
  record: FreeRecord,
  index: number,
): ReviewProject {
  const reviewValue = dictText(record, ['review_value'])
  const title =
    reviewValue ??
    dictText(record, projectNameKeys) ??
    firstStringValue(record) ??
    `项目 ${index + 1}`
  return {
    id: dictText(record, ['review_id', 'project_id', 'id']) ?? `proj_${index}`,
    title,
    period: periodText(record),
    confidence: recordNumber(record, ['confidence']),
    block_id: dictText(record, ['block_id']) ?? 'b_proj',
    status: reviewItemStatus(record),
    origin: reviewItemOrigin(record),
    warning: dictText(record, ['review_warning', 'warning']),
    evidence_segment_ids: stringIds(record.evidence_segment_ids),
  }
}

const degreeWords = ['博士后', '博士', '硕士', 'MBA', '本科', '学士', '大专', '专科']

/** 从自由结构的教育经历里识别最高学历。 */
export function deriveDegree(education: FreeRecord[]): string | null {
  const corpus = JSON.stringify(education)
  for (const word of degreeWords) {
    if (corpus.includes(word)) return word
  }
  return null
}

// —— 技能推导 ——

export function skillCategoryLabel(category: string | null): string {
  if (!category) return '未分类'
  return skillCategoryLabels[category] ?? category
}

const normalizedMethods = new Set(['alias', 'normalized_name', 'fuzzy'])

/** 技能是否需要人工确认：归一状态未落定，或置信度低于阈值。 */
export function skillNeedsReview(
  skill: CandidateResumeSkill,
  threshold: number,
): boolean {
  return skill.resolution_status !== 'resolved' || skill.confidence < threshold
}

export function reviewSkillId(
  skill: CandidateResumeSkill,
  index: number,
): string {
  return skill.resume_run_skill_id ?? skill.resume_skill_id ?? `skill_${index}`
}

function toReviewSkill(
  skill: CandidateResumeSkill,
  index: number,
  threshold: number,
): ReviewSkill {
  const id = reviewSkillId(skill, index)
  const manuallyConfirmed = skill.manually_confirmed === true
  const pending =
    skill.review_status === 'pending' ||
    ((skill.review_status === undefined || skill.review_status === 'unreviewed') &&
      skillNeedsReview(skill, threshold) &&
      !manuallyConfirmed)
  const normalized =
    skill.resolution_status === 'resolved' &&
    skill.resolution_method !== null &&
    normalizedMethods.has(skill.resolution_method)
  const note = pending
    ? skill.resolution_status !== 'resolved'
      ? '待归一确认'
      : '置信度低'
    : null
  return {
    id,
    name: skill.display_name?.trim() || skill.skill_name,
    confidence: skill.confidence,
    // 后端映射只给图谱 skill_id，不给规范名；不能伪造归一目标。
    state: pending ? 'low' : 'default',
    normalized_to: null,
    note: note ?? (normalized ? '已归一' : null),
    status: pending ? 'pending' : 'confirmed',
    evidence_count: Math.max(
      skill.evidence_segment_ids.length,
      skill.evidence_text.trim() ? 1 : 0,
    ),
    evidence_snippet: skill.evidence_text.trim() || null,
    manually_confirmed: manuallyConfirmed,
    block_id: skill.block_id?.trim() || 'b_skill',
    level: skill.level,
  }
}

type VisibleSkill = { source: CandidateResumeSkill; view: ReviewSkill }

function visibleSkills(
  detail: ResumeDetail,
  threshold: number,
): VisibleSkill[] {
  const profile = detail.candidate_profile
  if (!profile) return []
  return profile.skills
    .map((skill, index) => ({
      source: skill,
      view: toReviewSkill(skill, index, threshold),
    }))
    .filter((entry) => entry.source.review_status !== 'removed')
}

function groupReviewSkills(entries: VisibleSkill[]): ReviewSkillGroup[] {
  const groups = new Map<string, ReviewSkill[]>()
  for (const entry of entries) {
    const label = skillCategoryLabel(entry.source.category)
    const bucket = groups.get(label) ?? []
    bucket.push(entry.view)
    groups.set(label, bucket)
  }
  return [...groups.entries()].map(([label, skills]) => ({ label, skills }))
}

// —— 校对工作台（UI-W3）——

export function toReviewResume(
  detail: ResumeDetail,
  threshold: number,
  prevId: string | null,
  nextId: string | null,
): ReviewResume {
  const profile = detail.candidate_profile
  if (!profile) {
    throw new Error('该简历尚未完成解析，无法进入校对')
  }
  const entries = visibleSkills(detail, threshold)
  const anchors: EvidenceAnchor[] = entries
    .filter((entry) => entry.view.evidence_snippet !== null)
    .map((entry, index) => ({
      id: `anchor_${index}`,
      label: entry.view.name,
      snippet: entry.view.evidence_snippet ?? '',
      skill_id: entry.view.id,
      state: entry.view.status === 'pending' ? 'review' : 'high',
    }))

  const detailRecord = detail as unknown as FreeRecord
  const embeddedReview =
    detail.review && typeof detail.review === 'object'
      ? detail.review
      : detailRecord.review_resume && typeof detailRecord.review_resume === 'object'
        ? (detailRecord.review_resume as FreeRecord)
        : null
  const review = embeddedReview ?? detailRecord
  const profileRecord = profile as unknown as FreeRecord
  const reviewFieldOverrides =
    profileRecord.review_fields &&
    typeof profileRecord.review_fields === 'object' &&
    !Array.isArray(profileRecord.review_fields)
      ? (profileRecord.review_fields as FreeRecord)
      : null
  const fieldLabels: Record<string, string> = {
    candidate_name: '姓名',
    name: '姓名',
    years: '工作年限',
    work_experience_years: '工作年限',
    degree: '最高学历',
  }
  const rawFields: FreeRecord[] = Array.isArray(review.basic_fields)
    ? (review.basic_fields as FreeRecord[])
    : reviewFieldOverrides
      ? Object.entries(reviewFieldOverrides).flatMap(([key, value]) => {
          if (!value || typeof value !== 'object' || Array.isArray(value)) return []
          const patch = value as FreeRecord
          if (patch.action === 'remove') return []
          return [{
            key,
            label: fieldLabels[key] ?? key,
            value: patch.value,
            // 有 patch 就说明有人经手过这个字段。
            confirmed: true,
            derived: false,
          }]
        })
      : []
  const basicFields: ReviewField[] = rawFields.flatMap((field, index) => {
    const key = dictText(field, ['key', 'id']) ?? `field_${index}`
    const value = dictText(field, ['value'])
    if (value === null) return []
    const derived = recordBoolean(field, ['derived']) ?? false
    return [{
      key,
      label: dictText(field, ['label']) ?? key,
      value,
      confidence: recordNumber(field, ['confidence']),
      confirmed: recordBoolean(field, ['confirmed']) ?? false,
      derived,
      block_id: dictText(field, ['block_id']) ?? 'b_basic',
      evidence_segment_ids: stringIds(field.evidence_segment_ids),
    }]
  })
  // 后端不再回传 basic_fields 时才走本地兜底（老响应）。这些兜底行都是从画像
  // 推导出来的摘要，标成 derived，界面不会把它们画成待确认项。
  if (basicFields.length === 0) basicFields.push({
    key: 'years',
    label: '工作年限',
    value: `${trimNumber(profile.work_experience_years)} 年`,
    confidence: null,
    confirmed: false,
    derived: false,
    block_id: 'b_basic',
    evidence_segment_ids: [],
  })
  const degree = deriveDegree(profile.education)
  if (degree && rawFields.length === 0) {
    basicFields.push({
      key: 'degree',
      label: '最高学历',
      value: degree,
      confidence: null,
      confirmed: false,
      derived: false,
      block_id: 'b_basic',
      evidence_segment_ids: [],
    })
  }
  if (rawFields.length === 0) basicFields.push({
    key: 'experiences',
    label: '工作经历',
    value: `${profile.work_experiences.length} 段`,
    confidence: null,
    confirmed: true,
    derived: true,
    block_id: 'b_exp',
    evidence_segment_ids: [],
  })
  if (rawFields.length === 0) basicFields.push({
    key: 'projects',
    label: '项目经历',
    value: `${profile.project_experiences.length} 段`,
    confidence: null,
    confirmed: true,
    derived: true,
    block_id: 'b_proj',
    evidence_segment_ids: [],
  })

  const rawExperiences = Array.isArray(review.experiences)
    ? (review.experiences as FreeRecord[])
    : profile.work_experiences
  const rawEducations = Array.isArray(review.educations)
    ? (review.educations as FreeRecord[])
    : profile.education
  const rawProjects = Array.isArray(review.projects)
    ? (review.projects as FreeRecord[])
    : profile.project_experiences
  const experiences = withEpisodeEvidence(
    rawExperiences.map(toReviewExperience),
    profile,
    ['work', 'internship'],
  )
  const educations = withEpisodeEvidence(
    rawEducations.map(toReviewEducation),
    profile,
    ['academic_course'],
  )
  const projects = withEpisodeEvidence(
    rawProjects.map(toReviewProject),
    profile,
    ['project', 'research', 'competition', 'open_source'],
  )
  const rawBlocks = Array.isArray(review.blocks)
    ? (review.blocks as FreeRecord[])
    : []
  const blocks: ReviewBlock[] = rawBlocks.flatMap((block) => {
    const rect = block.rect
    if (!rect || typeof rect !== 'object') return []
    const rectRecord = rect as FreeRecord
    const id = dictText(block, ['id'])
    if (!id) return []
    return [{
      id,
      label: dictText(block, ['label']) ?? id,
      page: recordNumber(block, ['page']) ?? 1,
      confidence: recordNumber(block, ['confidence']) ?? 1,
      state:
        block.state === 'review' || block.state === 'unused'
          ? block.state
          : 'high',
      rect: {
        left: recordNumber(rectRecord, ['left']) ?? 0,
        top: recordNumber(rectRecord, ['top']) ?? 0,
        width: recordNumber(rectRecord, ['width']) ?? 0,
        height: recordNumber(rectRecord, ['height']) ?? 0,
      },
    }]
  })
  // 页面预览与坐标标注：后端按 segment 给出归一化位置，这里把它和引用了该
  // segment 的校对项连起来，实现「点编辑项框选原件 / 点框选中编辑项」。
  const skillIdsBySegment = new Map<string, string[]>()
  const itemIdsBySegment = new Map<string, string[]>()
  for (const entry of entries) {
    for (const segmentId of entry.source.evidence_segment_ids) {
      addItemId(skillIdsBySegment, segmentId, entry.view.id)
      addItemId(itemIdsBySegment, segmentId, entry.view.id)
    }
  }
  for (const item of experiences) {
    for (const segmentId of item.evidence_segment_ids) addItemId(itemIdsBySegment, segmentId, item.id)
  }
  for (const item of educations) {
    for (const segmentId of item.evidence_segment_ids) addItemId(itemIdsBySegment, segmentId, item.id)
  }
  for (const item of projects) {
    for (const segmentId of item.evidence_segment_ids) addItemId(itemIdsBySegment, segmentId, item.id)
  }
  for (const field of basicFields) {
    for (const segmentId of field.evidence_segment_ids) addItemId(itemIdsBySegment, segmentId, field.key)
  }
  const pendingSkillIds = new Set(
    entries
      .filter((entry) => entry.view.status === 'pending')
      .map((entry) => entry.view.id),
  )
  const pages: ReviewPage[] = (detail.pages ?? []).map((page) => ({
    page_no: page.page_no,
    width: page.width,
    height: page.height,
    image_available: page.image_available,
  }))
  const regions: ReviewEvidenceRegion[] = (detail.evidence_boxes ?? []).map(
    (box) => {
      const skillIds = skillIdsBySegment.get(box.segment_id) ?? []
      const itemIds = itemIdsBySegment.get(box.segment_id) ?? skillIds
      return {
        segment_id: box.segment_id,
        page_no: box.page_no,
        rect: {
          left: box.left,
          top: box.top,
          width: box.width,
          height: box.height,
        },
        skill_ids: skillIds,
        item_ids: itemIds,
        state: skillIds.some((id) => pendingSkillIds.has(id))
          ? 'review'
          : 'high',
      }
    },
  )

  const run = detail.latest_run ?? detail.run ?? null
  const pendingFromBackend = recordNumber(review, ['pending_count'])
  // 阻塞入库的待处理项由服务端判定（低置信 / 未归一技能）。后端没给时才本地
  // 兜底，且只数技能——基本信息与履历项没有字段级置信度，凭空判低置信就是编。
  const pending =
    pendingFromBackend ??
    entries.filter((entry) => entry.view.status === 'pending').length
  // 「还没人逐项确认」是提示，不阻塞确认，因此与 pending 分开统计。
  const unreviewed =
    recordNumber(review, ['unreviewed_count']) ??
    basicFields.filter((item) => !item.derived && !item.confirmed).length +
      [...experiences, ...educations, ...projects].filter(
        (item) => item.status !== 'confirmed',
      ).length
  const reviewRevision =
    recordNumber(review, ['review_revision']) ??
    (run?.review_revision ?? null)

  return {
    id: detail.resume_id,
    file_name: detail.file_name,
    candidate_name: detail.candidate_name ?? deriveCandidateName(detail.file_name),
    overall_confidence: profile.overall_confidence,
    parse_seconds:
      run?.latency_ms !== null && run?.latency_ms !== undefined
        ? run.latency_ms / 1000
        : null,
    page_count: recordNumber(review, ['page_count']) ?? 1,
    graph_version: dictText(review, ['graph_version']) ?? '当前版本',
    pending_count: pending,
    skills_extracted: profile.skills.length,
    skills_normalized: profile.skills.filter(
      (skill) => skill.resolution_status === 'resolved',
    ).length,
    // run 级与 profile 级 warning 大量重合（同一条诊断两边都会带），直接拼接
    // 会让界面把同一句话显示两遍，也会因为用文案当 React key 而报重复键。
    // 去重后保持首次出现的顺序。
    warnings: [...new Set([...detail.warnings, ...profile.warnings])],
    blocks,
    anchors,
    pages,
    regions,
    layout_source: detail.layout_source ?? null,
    basic_fields: basicFields,
    experiences,
    educations,
    projects,
    unreviewed_count: unreviewed,
    review_revision: reviewRevision,
    skill_groups: groupReviewSkills(entries),
    completed:
      detail.review_status === 'confirmed' ||
      run?.review_status === 'confirmed',
    prev_id: prevId,
    next_id: nextId,
  }
}

function trimNumber(value: number): string {
  return Number.isInteger(value) ? String(value) : value.toFixed(1)
}
