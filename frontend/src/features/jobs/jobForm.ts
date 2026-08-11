export type JobSkillInput = {
  skill_id: string
  weight: number
  confidence: number
  evidence_ids: string[]
}

type JobSkillLike = JobSkillInput & { skill_name?: string }

function isUnitInterval(value: unknown): value is number {
  return typeof value === 'number' && value >= 0 && value <= 1
}

export function parseJobSkillInputs(
  value: string,
  label: string,
): JobSkillInput[] | undefined {
  const normalized = value.trim()
  if (!normalized) return undefined

  let parsed: unknown
  try {
    parsed = JSON.parse(normalized)
  } catch {
    throw new Error(`${label}必须是有效的 JSON 数组`)
  }

  if (!Array.isArray(parsed)) {
    throw new Error(`${label}必须是 JSON 数组`)
  }

  const seen = new Set<string>()
  return parsed.map((item, index) => {
    if (!item || typeof item !== 'object') {
      throw new Error(`${label}第 ${index + 1} 项必须是对象`)
    }
    const candidate = item as Partial<JobSkillInput>
    const skillId =
      typeof candidate.skill_id === 'string' ? candidate.skill_id.trim() : ''
    if (!skillId) throw new Error(`${label}第 ${index + 1} 项缺少 skill_id`)
    if (seen.has(skillId)) throw new Error(`${label}包含重复的 skill_id：${skillId}`)
    if (!isUnitInterval(candidate.weight)) {
      throw new Error(`${label}中 ${skillId} 的 weight 必须在 0 到 1 之间`)
    }
    if (!isUnitInterval(candidate.confidence)) {
      throw new Error(`${label}中 ${skillId} 的 confidence 必须在 0 到 1 之间`)
    }
    if (
      !Array.isArray(candidate.evidence_ids) ||
      candidate.evidence_ids.length === 0 ||
      candidate.evidence_ids.some(
        (evidenceId) => typeof evidenceId !== 'string' || !evidenceId.trim(),
      )
    ) {
      throw new Error(`${label}中 ${skillId} 必须包含至少一个真实 evidence_id`)
    }
    const evidenceIds = candidate.evidence_ids.map((evidenceId) =>
      evidenceId.trim(),
    )
    if (new Set(evidenceIds).size !== evidenceIds.length) {
      throw new Error(`${label}中 ${skillId} 的 evidence_ids 不能重复`)
    }
    seen.add(skillId)
    return {
      skill_id: skillId,
      weight: candidate.weight,
      confidence: candidate.confidence,
      evidence_ids: evidenceIds,
    }
  })
}

export function serializeJobSkillInputs(skills: JobSkillLike[]): string {
  if (skills.length === 0) return ''
  return JSON.stringify(
    skills.map(({ skill_id, weight, confidence, evidence_ids }) => ({
      skill_id,
      weight,
      confidence,
      evidence_ids,
    })),
    null,
    2,
  )
}
