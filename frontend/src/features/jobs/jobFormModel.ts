import type { OccupationField } from '../fields/api.ts'
import type { CreateJobInput, JobDetail, JobLevel, JobSkill } from './api.ts'
import type { ExtractionPayload, ExtractionSkill, ExtractionText } from './extractionApi.ts'

export type JobFormTextItem = {
  id: string
  text: string
  confidence: number
  /** Kept privately so an existing graph relation is not dropped on edit. */
  evidence_ids: string[]
  /** Resolved from evidence_ids for read-only context; never persisted as manual evidence. */
  linked_evidence_texts: string[]
  evidence_texts: string[]
}

export type JobFormSkillItem = {
  id: string
  skill_id: string
  name: string
  required: boolean
  weight: number
  confidence: number
  /** Kept privately so an existing graph relation is not dropped on edit. */
  evidence_ids: string[]
  /** Resolved from evidence_ids for read-only context; never persisted as manual evidence. */
  linked_evidence_texts: string[]
  evidence_texts: string[]
  /** Preserved when a published skill is edited so ecosystem lineage is not dropped. */
  ecosystem_evidence_ids: string[]
  ecosystem_skill_candidate_ids: string[]
  category?: string | null
}

export type JobFormDraft = {
  job_name: string
  field: string
  level: JobLevel
  definition: JobFormTextItem
  note: string
  responsibilities: JobFormTextItem[]
  application_scenarios: JobFormTextItem[]
  required_skills: JobFormSkillItem[]
  preferred_skills: JobFormSkillItem[]
  overall_confidence: number
  warnings: string[]
}

let rowSequence = 0

export function rowId(prefix: string): string {
  rowSequence += 1
  return `${prefix}-${rowSequence}`
}

export function makeTextItem(
  text: string,
  confidence: number,
  evidenceIds: string[] = [],
  evidenceTexts: string[] = [],
  linkedEvidenceTexts: string[] = [],
): JobFormTextItem {
  return {
    id: rowId('text'),
    text,
    confidence,
    evidence_ids: [...evidenceIds],
    linked_evidence_texts: [...linkedEvidenceTexts],
    evidence_texts: [...evidenceTexts],
  }
}

function evidenceTextsForIds(
  evidenceIds: string[],
  evidenceById: ReadonlyMap<string, string>,
): string[] {
  return evidenceIds.flatMap((evidenceId) => {
    const text = evidenceById.get(evidenceId)?.trim()
    return text ? [text] : []
  })
}

function evidenceTextKey(value: string): string {
  return value.normalize('NFKC').trim().replace(/\s+/g, ' ')
}

function manualEvidenceTexts(
  evidenceTexts: string[],
  linkedEvidenceTexts: string[],
): string[] {
  const linkedKeys = new Set(linkedEvidenceTexts.map(evidenceTextKey))
  return evidenceTexts.filter((text) => !linkedKeys.has(evidenceTextKey(text)))
}

function makeSkillItem(
  skill: JobSkill | ExtractionSkill,
  required: boolean,
  evidenceById: ReadonlyMap<string, string> = new Map(),
): JobFormSkillItem {
  const name = 'skill_name' in skill ? skill.skill_name : skill.name
  const evidenceIds = [...skill.evidence_ids]
  const extractionEvidenceTexts = 'evidence_texts' in skill
    ? (skill.evidence_texts ?? [])
    : []
  const linkedEvidenceTexts = evidenceTextsForIds(evidenceIds, evidenceById)
  return {
    id: rowId('skill'),
    skill_id: skill.skill_id,
    name,
    required,
    weight: skill.weight,
    confidence: skill.confidence,
    evidence_ids: evidenceIds,
    linked_evidence_texts: linkedEvidenceTexts,
    evidence_texts: manualEvidenceTexts(extractionEvidenceTexts, linkedEvidenceTexts),
    ecosystem_evidence_ids: [...(skill.ecosystem_evidence_ids ?? [])],
    ecosystem_skill_candidate_ids: [...(skill.ecosystem_skill_candidate_ids ?? [])],
    category: skill.category,
  }
}

function textItemFromExtraction(
  item: ExtractionText,
  evidenceById: ReadonlyMap<string, string>,
): JobFormTextItem {
  const evidenceIds = [...item.evidence_ids]
  const evidenceTexts = [...(item.evidence_texts ?? [])]
  const linkedEvidenceTexts = evidenceTextsForIds(evidenceIds, evidenceById)
  return makeTextItem(
    item.text,
    item.confidence,
    evidenceIds,
    manualEvidenceTexts(evidenceTexts, linkedEvidenceTexts),
    linkedEvidenceTexts,
  )
}

export function makeEmptyJobFormDraft(fields: OccupationField[]): JobFormDraft {
  return {
    job_name: '',
    field: fields[0]?.code ?? '',
    level: 'intermediate',
    definition: makeTextItem('', 1),
    note: '',
    responsibilities: [],
    application_scenarios: [],
    required_skills: [],
    preferred_skills: [],
    overall_confidence: 1,
    warnings: [],
  }
}

export function makeJobFormDraftFromDetail(detail: JobDetail): JobFormDraft {
  const confidence = detail.confidence
  return {
    job_name: detail.job_name,
    field: detail.field,
    level: detail.level,
    definition: makeTextItem(detail.definition, confidence),
    note: detail.note ?? '',
    responsibilities: detail.core_responsibilities.map((text) =>
      makeTextItem(text, confidence),
    ),
    application_scenarios: detail.application_scenarios.map((text) =>
      makeTextItem(text, confidence),
    ),
    required_skills: detail.required_skills.map((skill) =>
      makeSkillItem(skill, true),
    ),
    preferred_skills: detail.preferred_skills.map((skill) =>
      makeSkillItem(skill, false),
    ),
    overall_confidence: confidence,
    warnings: [],
  }
}

export function makeJobFormDraftFromExtraction(
  payload: ExtractionPayload,
  note: string,
  evidenceById: ReadonlyMap<string, string> = new Map(),
): JobFormDraft {
  return {
    job_name: payload.title,
    field: payload.field,
    level: payload.level,
    definition: textItemFromExtraction(payload.definition, evidenceById),
    note,
    responsibilities: payload.responsibilities.map((item) =>
      textItemFromExtraction(item, evidenceById),
    ),
    application_scenarios: payload.application_scenarios.map((item) =>
      textItemFromExtraction(item, evidenceById),
    ),
    required_skills: payload.skills
      .filter((skill) => skill.required)
      .map((skill) => makeSkillItem(skill, true, evidenceById)),
    preferred_skills: payload.skills
      .filter((skill) => !skill.required)
      .map((skill) => makeSkillItem(skill, false, evidenceById)),
    overall_confidence: payload.overall_confidence,
    warnings: [...payload.warnings],
  }
}

export function toExtractionPayload(draft: JobFormDraft): ExtractionPayload {
  const toExtractionText = (item: JobFormTextItem): ExtractionText => ({
    text: item.text.trim(),
    confidence: item.confidence,
    evidence_ids: [...item.evidence_ids],
    evidence_texts: item.evidence_texts.map((text) => text.trim()).filter(Boolean),
  })

  return {
    title: draft.job_name.trim(),
    field: draft.field,
    level: draft.level,
    definition: toExtractionText(draft.definition),
    responsibilities: draft.responsibilities.map(toExtractionText),
    application_scenarios: draft.application_scenarios.map(toExtractionText),
    skills: [...draft.required_skills, ...draft.preferred_skills].map((skill) => ({
      skill_id: skill.skill_id,
      name: skill.name.trim(),
      required: skill.required,
      weight: skill.weight,
      confidence: skill.confidence,
      evidence_ids: [...skill.evidence_ids],
      evidence_texts: skill.evidence_texts.map((text) => text.trim()).filter(Boolean),
      ...(skill.ecosystem_evidence_ids.length > 0
        ? { ecosystem_evidence_ids: [...skill.ecosystem_evidence_ids] }
        : {}),
      ...(skill.ecosystem_skill_candidate_ids.length > 0
        ? { ecosystem_skill_candidate_ids: [...skill.ecosystem_skill_candidate_ids] }
        : {}),
      category: skill.category ?? null,
    })),
    overall_confidence: draft.overall_confidence,
    warnings: [...draft.warnings],
  }
}

export function toCreateJobInput(draft: JobFormDraft): CreateJobInput {
  const toCreateSkill = (skill: JobFormSkillItem) => ({
    skill_id: skill.skill_id,
    weight: skill.weight,
    confidence: skill.confidence,
    ...(skill.evidence_ids.length > 0
      ? { evidence_ids: [...skill.evidence_ids] }
      : {}),
  })

  return {
    job_name: draft.job_name.trim(),
    field: draft.field,
    level: draft.level,
    definition: draft.definition.text.trim(),
    note: draft.note.trim() || undefined,
    core_responsibilities: draft.responsibilities.map((item) => item.text.trim()),
    application_scenarios: draft.application_scenarios.map((item) => item.text.trim()),
    required_skills: draft.required_skills.map(toCreateSkill),
    preferred_skills: draft.preferred_skills.map(toCreateSkill),
    extraction: toExtractionPayload(draft),
  }
}

export function cloneDraft(value: JobFormDraft): JobFormDraft {
  return {
    ...value,
    definition: {
      ...value.definition,
      evidence_ids: [...value.definition.evidence_ids],
      linked_evidence_texts: [...value.definition.linked_evidence_texts],
      evidence_texts: [...value.definition.evidence_texts],
    },
    responsibilities: value.responsibilities.map((item) => ({
      ...item,
      evidence_ids: [...item.evidence_ids],
      linked_evidence_texts: [...item.linked_evidence_texts],
      evidence_texts: [...item.evidence_texts],
    })),
    application_scenarios: value.application_scenarios.map((item) => ({
      ...item,
      evidence_ids: [...item.evidence_ids],
      linked_evidence_texts: [...item.linked_evidence_texts],
      evidence_texts: [...item.evidence_texts],
    })),
    required_skills: value.required_skills.map((item) => ({
      ...item,
      evidence_ids: [...item.evidence_ids],
      linked_evidence_texts: [...item.linked_evidence_texts],
      evidence_texts: [...item.evidence_texts],
      ecosystem_evidence_ids: [...item.ecosystem_evidence_ids],
      ecosystem_skill_candidate_ids: [...item.ecosystem_skill_candidate_ids],
    })),
    preferred_skills: value.preferred_skills.map((item) => ({
      ...item,
      evidence_ids: [...item.evidence_ids],
      linked_evidence_texts: [...item.linked_evidence_texts],
      evidence_texts: [...item.evidence_texts],
      ecosystem_evidence_ids: [...item.ecosystem_evidence_ids],
      ecosystem_skill_candidate_ids: [...item.ecosystem_skill_candidate_ids],
    })),
    warnings: [...value.warnings],
  }
}

export function validateDraft(draft: JobFormDraft): string | null {
  if (!draft.job_name.trim()) return '请输入岗位名称。'
  if (!draft.field) return '请选择岗位领域。'
  if (!draft.definition.text.trim()) return '请输入岗位定义。'

  const skills = [...draft.required_skills, ...draft.preferred_skills]
  const seen = new Set<string>()
  for (const skill of skills) {
    if (!skill.skill_id || !skill.name.trim()) return '请为每个技能关系选择技能。'
    if (seen.has(skill.skill_id)) return `技能“${skill.name}”不能重复添加。`
    seen.add(skill.skill_id)
  }

  const confidenceValues = [
    draft.overall_confidence,
    draft.definition.confidence,
    ...draft.responsibilities.map((item) => item.confidence),
    ...draft.application_scenarios.map((item) => item.confidence),
    ...skills.map((item) => item.confidence),
  ]
  if (confidenceValues.some((value) => !Number.isFinite(value) || value < 0 || value > 1)) {
    return '置信度必须填写 0% 到 100% 之间的数值。'
  }

  if (draft.note.length > 2000) return '岗位备注不能超过 2000 个字符。'
  return null
}
