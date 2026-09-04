import type { ResumeEditEntryDraft } from './types.ts'

/*
 * 人工编辑的结构化经历条目：从当前版本的 parsed_result 读出草稿，再原样提交回去。
 *
 * 此前编辑器把每段经历压成一行字符串（recordText 拼 " · "），后端再写成
 * `{"degree": <整行>}` / `{"name": <整行>}`，学校、专业、公司、职位、起止时间
 * 在新版本里永久取不回来。现在按字段读写，并带上 source_index 指回原记录，
 * 让后端以原记录为底改写——编辑器没有暴露的键（证据锚点、block_id、条目级
 * 置信度）不会因为一次人工编辑而消失。
 *
 * 读取用的别名列表与 adapters.ts 保持同一套：抽取结果的键名并不统一，
 * 只认 `school` 会让一半简历在编辑器里显示成空白。
 */

type FreeRecord = Record<string, unknown>

const companyKeys = ['company', 'organization', 'employer', 'org', '公司', '单位', '机构']
const roleKeys = ['title', 'position', 'role', 'job_title', '职位', '岗位', '职务', '角色']
const projectNameKeys = ['project_name', 'name', 'project', 'title', '项目', '项目名称']
const projectRoleKeys = ['role', 'position', '角色', '职责']
const schoolKeys = ['school', 'university', 'college', 'institution', '学校', '院校']
const majorKeys = ['major', 'field', 'discipline', '专业']
const degreeKeys = ['degree', 'education', 'level', '学历', '学位']
const startKeys = ['start_date', 'start', 'from', 'begin', '开始时间', '开始']
const endKeys = ['end_date', 'end', 'to', 'until', '结束时间', '结束']
const descriptionKeys = ['description', 'summary', 'detail', 'details', 'text', '描述', '说明']

function readText(record: FreeRecord, keys: string[]): string {
  for (const key of keys) {
    const value = record[key]
    if (typeof value === 'string' && value.trim()) return value.trim()
  }
  return ''
}

/*
 * 这里刻意不做「读不到就取第一个剩余字符串」的兜底：抽取记录里同时存在
 * block_id 这类内部编号，猜错一次就会把编号当成描述写回记录，等于替用户编内容。
 * 别名之外的键仍然安全——后端以原记录为底改写，它们只是不可编辑，不会丢失。
 */

export type EducationDraft = ResumeEditEntryDraft & {
  school: string
  major: string
  degree: string
}

export type ExperienceDraft = ResumeEditEntryDraft & {
  company: string
  title: string
}

export type ProjectDraft = ResumeEditEntryDraft & {
  project_name: string
  role: string
}

function baseDraft(record: FreeRecord, index: number): ResumeEditEntryDraft {
  return {
    source_index: index,
    start_date: readText(record, startKeys),
    end_date: readText(record, endKeys),
    description: readText(record, descriptionKeys),
  }
}

export function toEducationDraft(record: FreeRecord, index: number): EducationDraft {
  return {
    ...baseDraft(record, index),
    school: readText(record, schoolKeys),
    major: readText(record, majorKeys),
    degree: readText(record, degreeKeys),
  }
}

export function toExperienceDraft(record: FreeRecord, index: number): ExperienceDraft {
  return {
    ...baseDraft(record, index),
    company: readText(record, companyKeys),
    title: readText(record, roleKeys),
  }
}

export function toProjectDraft(record: FreeRecord, index: number): ProjectDraft {
  return {
    ...baseDraft(record, index),
    project_name: readText(record, projectNameKeys),
    role: readText(record, projectRoleKeys),
  }
}

export const emptyEducationDraft = (): EducationDraft => ({
  source_index: null, school: '', major: '', degree: '', start_date: '', end_date: '', description: '',
})

export const emptyExperienceDraft = (): ExperienceDraft => ({
  source_index: null, company: '', title: '', start_date: '', end_date: '', description: '',
})

export const emptyProjectDraft = (): ProjectDraft => ({
  source_index: null, project_name: '', role: '', start_date: '', end_date: '', description: '',
})

/** 提交前把空串收敛成 null，并丢掉所有可编辑字段都为空的行（等于用户删了这一行）。 */
export function normalizeEntries<T extends ResumeEditEntryDraft>(
  entries: T[],
): Array<Record<string, string | number | null>> {
  const normalized: Array<Record<string, string | number | null>> = []
  for (const entry of entries) {
    const row: Record<string, string | number | null> = {
      source_index: entry.source_index,
    }
    let hasValue = false
    for (const [key, value] of Object.entries(entry)) {
      if (key === 'source_index') continue
      const text = typeof value === 'string' ? value.trim() : ''
      row[key] = text || null
      if (text) hasValue = true
    }
    if (hasValue) normalized.push(row)
  }
  return normalized
}
