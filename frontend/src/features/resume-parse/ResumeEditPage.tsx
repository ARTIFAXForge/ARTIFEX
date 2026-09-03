import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from 'react'
import { ApiRequestError } from '../../api/client.ts'
import { getResume } from '../candidate-workflow/api.ts'
import type { ResumeDetail } from '../candidate-workflow/types.ts'
import { createResumeEditVersion } from './api.ts'
import type {
  ResumeEditEducationInput,
  ResumeEditExperienceInput,
  ResumeEditInput,
  ResumeEditProjectInput,
  ResumeEditSkill,
} from './types.ts'
import {
  emptyEducationDraft,
  emptyExperienceDraft,
  emptyProjectDraft,
  normalizeEntries,
  toEducationDraft,
  toExperienceDraft,
  toProjectDraft,
  type EducationDraft,
  type ExperienceDraft,
  type ProjectDraft,
} from './resumeEditEntries.ts'
import { useUiLanguage } from '../../i18n/uiLanguage.ts'
import './resumeParseShared.css'
import './ResumeEditPage.css'

export type ResumeEditPageProps = {
  talentId: string
  canEdit: boolean
  onBack: () => void
  onSaved: () => void
  onOpenVersions: () => void
}

type Draft = {
  candidate_name: string
  work_experience_years: number
  education: EducationDraft[]
  work_experiences: ExperienceDraft[]
  project_experiences: ProjectDraft[]
  skills: ResumeEditSkill[]
  change_reason: string
}

function errorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiRequestError && error.message) return error.message
  return fallback
}

function initialDraft(detail: ResumeDetail): Draft {
  const profile = detail.candidate_profile
  return {
    candidate_name: detail.candidate_name?.trim()
      || detail.file_name.replace(/\.[^.]+$/, ''),
    work_experience_years: profile?.work_experience_years ?? 0,
    education: (profile?.education ?? []).map(toEducationDraft),
    work_experiences: (profile?.work_experiences ?? []).map(toExperienceDraft),
    project_experiences: (profile?.project_experiences ?? []).map(toProjectDraft),
    skills: (profile?.skills ?? []).map((skill) => ({
      name: skill.skill_name,
      level: skill.level ?? null,
    })),
    change_reason: '',
  }
}

/**
 * 一条经历的结构化编辑卡片。
 *
 * 此前这里是一个 textarea：教育/工作/项目都被 recordText 拼成一行 " · " 文本，
 * 保存时后端再把整行塞进单个键，学校、专业、公司、职位、起止时间在新版本里
 * 永久取不回来。现在每个字段各占一格，原记录的 source_index 一路带到后端。
 */
function EntryCard({
  title,
  index,
  onRemove,
  children,
}: {
  title: string
  index: number
  onRemove: () => void
  children: ReactNode
}) {
  const { text } = useUiLanguage()
  return (
    <article className="resume-edit__entry">
      <div className="resume-edit__entry-head">
        <span className="resume-edit__entry-index">{String(index + 1).padStart(2, '0')}</span>
        <button
          type="button"
          className="resume-edit__remove"
          aria-label={`${text('删除', 'Remove')}${title} ${index + 1}`}
          onClick={onRemove}
        >
          {text('删除', 'Remove')}
        </button>
      </div>
      <div className="resume-edit__entry-grid">{children}</div>
    </article>
  )
}

function EntryField({
  label,
  value,
  onChange,
  wide = false,
  multiline = false,
}: {
  label: string
  value: string
  onChange: (next: string) => void
  wide?: boolean
  multiline?: boolean
}) {
  return (
    <label className={wide ? 'resume-edit__field resume-edit__field--wide' : 'resume-edit__field'}>
      {label}
      {multiline ? (
        <textarea rows={2} value={value} onChange={(event) => onChange(event.target.value)} />
      ) : (
        <input value={value} onChange={(event) => onChange(event.target.value)} />
      )}
    </label>
  )
}

function EntrySection<T>({
  title,
  addLabel,
  emptyLabel,
  values,
  createEmpty,
  onChange,
  renderFields,
}: {
  title: string
  addLabel: string
  emptyLabel: string
  values: T[]
  createEmpty: () => T
  onChange: (values: T[]) => void
  renderFields: (value: T, update: (patch: Partial<T>) => void) => ReactNode
}) {
  return (
    <section className="resume-edit__section">
      <div className="resume-edit__section-head">
        <h2>{title}</h2>
        <button type="button" className="rpx-btn" onClick={() => onChange([...values, createEmpty()])}>
          + {addLabel}
        </button>
      </div>
      {values.length === 0 ? (
        <p className="resume-edit__empty">{emptyLabel}</p>
      ) : (
        <div className="resume-edit__entries">
          {values.map((value, index) => (
            <EntryCard
              key={`${title}-${index}`}
              title={title}
              index={index}
              onRemove={() => onChange(values.filter((_, itemIndex) => itemIndex !== index))}
            >
              {renderFields(value, (patch) => {
                const next = [...values]
                next[index] = { ...values[index], ...patch }
                onChange(next)
              })}
            </EntryCard>
          ))}
        </div>
      )}
    </section>
  )
}

export function ResumeEditPage({
  talentId,
  canEdit,
  onBack,
  onSaved,
  onOpenVersions,
}: ResumeEditPageProps) {
  const { text } = useUiLanguage()
  const [detail, setDetail] = useState<ResumeDetail | null>(null)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    getResume(talentId, controller.signal)
      .then((result) => {
        setDetail(result)
        setDraft(initialDraft(result))
        setLoading(false)
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setLoadError(errorMessage(error, text('简历编辑数据加载失败。', 'Unable to load resume editor data.')))
        setLoading(false)
      })
    return () => controller.abort()
  }, [talentId, text])

  const expectedParseRunId = detail?.latest_run?.parse_run_id
  const valid = useMemo(() => Boolean(
    canEdit
    && draft?.candidate_name.trim()
    && draft?.change_reason.trim()
    && expectedParseRunId,
  ), [canEdit, draft, expectedParseRunId])

  const updateSkill = (index: number, patch: Partial<ResumeEditSkill>) => {
    setDraft((current) => {
      if (!current) return current
      const skills = [...current.skills]
      skills[index] = { ...skills[index], ...patch }
      return { ...current, skills }
    })
  }

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (!draft || !expectedParseRunId || !valid || saving) return
    setSaving(true)
    setSaveError('')
    try {
      const payload: ResumeEditInput = {
        candidate_name: draft.candidate_name.trim(),
        work_experience_years: draft.work_experience_years,
        education: normalizeEntries(draft.education) as unknown as ResumeEditEducationInput[],
        work_experiences: normalizeEntries(draft.work_experiences) as unknown as ResumeEditExperienceInput[],
        project_experiences: normalizeEntries(draft.project_experiences) as unknown as ResumeEditProjectInput[],
        skills: draft.skills
          .map((skill) => ({ name: skill.name.trim(), level: skill.level?.trim() || null }))
          .filter((skill) => skill.name),
        change_reason: draft.change_reason.trim(),
        expected_parse_run_id: expectedParseRunId,
      }
      await createResumeEditVersion(talentId, payload)
      onSaved()
    } catch (error) {
      setSaveError(errorMessage(error, text('保存新版本失败，请稍后重试。', 'Unable to save a new version. Try again later.')))
    } finally {
      setSaving(false)
    }
  }

  if (loading || !draft || !detail) {
    return (
      <div className="rpx resume-edit">
        <button type="button" className="rpx-profile__back" onClick={onBack}>‹ {text('人才详情', 'Talent details')}</button>
        <p className={loadError ? 'rpx-error' : 'rpx-loading'}>{loadError || text('正在读取当前简历版本…', 'Loading the current resume version…')}</p>
      </div>
    )
  }

  const educationTitle = `02 · ${text('教育经历', 'Education')}`
  const experienceTitle = `03 · ${text('工作 / 实习经历', 'Work / internship experience')}`
  const projectTitle = `04 · ${text('项目经历', 'Project experience')}`
  const startLabel = text('开始时间', 'Start')
  const endLabel = text('结束时间', 'End')
  const descriptionLabel = text('说明', 'Description')

  return (
    <div className="rpx resume-edit">
      <header className="resume-edit__header">
        <div>
          <button type="button" className="rpx-profile__back" onClick={onBack}>‹ {text('人才详情', 'Talent details')}</button>
          <span className="resume-edit__eyebrow">Structured editor</span>
          <h1>{text('编辑简历', 'Edit resume')}</h1>
          <p>{detail.file_name} · {text('当前版本', 'Current version')} v{detail.latest_run?.run_no ?? '—'}</p>
        </div>
        <button type="button" className="rpx-btn" onClick={onOpenVersions}>{text('版本管理', 'Version management')}</button>
      </header>

      <form className="resume-edit__form" onSubmit={(event) => void submit(event)}>
        <section className="resume-edit__section resume-edit__section--basics">
          <div className="resume-edit__section-head"><h2>01 · {text('基本信息', 'Basic information')}</h2></div>
          <label>{text('姓名', 'Name')}<input value={draft.candidate_name} onChange={(event) => setDraft({ ...draft, candidate_name: event.target.value })} /></label>
          <label>{text('工作年限', 'Years of experience')}<input type="number" min="0" max="100" step="0.1" value={draft.work_experience_years} onChange={(event) => setDraft({ ...draft, work_experience_years: Number(event.target.value) })} /></label>
        </section>

        <EntrySection<EducationDraft>
          title={educationTitle}
          addLabel={text('添加教育经历', 'Add education')}
          emptyLabel={text('暂无教育经历，可手工补充。', 'No education entries yet. Add one manually.')}
          values={draft.education}
          createEmpty={emptyEducationDraft}
          onChange={(values) => setDraft({ ...draft, education: values })}
          renderFields={(value, update) => (
            <>
              <EntryField label={text('学校', 'School')} value={value.school} onChange={(school) => update({ school })} />
              <EntryField label={text('专业', 'Major')} value={value.major} onChange={(major) => update({ major })} />
              <EntryField label={text('学历', 'Degree')} value={value.degree} onChange={(degree) => update({ degree })} />
              <EntryField label={startLabel} value={value.start_date} onChange={(start_date) => update({ start_date })} />
              <EntryField label={endLabel} value={value.end_date} onChange={(end_date) => update({ end_date })} />
              <EntryField label={descriptionLabel} value={value.description} wide multiline onChange={(description) => update({ description })} />
            </>
          )}
        />

        <EntrySection<ExperienceDraft>
          title={experienceTitle}
          addLabel={text('添加经历', 'Add experience')}
          emptyLabel={text('暂无工作经历，可手工补充。', 'No work entries yet. Add one manually.')}
          values={draft.work_experiences}
          createEmpty={emptyExperienceDraft}
          onChange={(values) => setDraft({ ...draft, work_experiences: values })}
          renderFields={(value, update) => (
            <>
              <EntryField label={text('公司 / 机构', 'Company')} value={value.company} onChange={(company) => update({ company })} />
              <EntryField label={text('职位', 'Title')} value={value.title} onChange={(title) => update({ title })} />
              <EntryField label={startLabel} value={value.start_date} onChange={(start_date) => update({ start_date })} />
              <EntryField label={endLabel} value={value.end_date} onChange={(end_date) => update({ end_date })} />
              <EntryField label={descriptionLabel} value={value.description} wide multiline onChange={(description) => update({ description })} />
            </>
          )}
        />

        <EntrySection<ProjectDraft>
          title={projectTitle}
          addLabel={text('添加项目', 'Add project')}
          emptyLabel={text('暂无项目经历，可手工补充。', 'No project entries yet. Add one manually.')}
          values={draft.project_experiences}
          createEmpty={emptyProjectDraft}
          onChange={(values) => setDraft({ ...draft, project_experiences: values })}
          renderFields={(value, update) => (
            <>
              <EntryField label={text('项目名称', 'Project name')} value={value.project_name} onChange={(project_name) => update({ project_name })} />
              <EntryField label={text('承担角色', 'Role')} value={value.role} onChange={(role) => update({ role })} />
              <EntryField label={startLabel} value={value.start_date} onChange={(start_date) => update({ start_date })} />
              <EntryField label={endLabel} value={value.end_date} onChange={(end_date) => update({ end_date })} />
              <EntryField label={descriptionLabel} value={value.description} wide multiline onChange={(description) => update({ description })} />
            </>
          )}
        />

        <section className="resume-edit__section">
          <div className="resume-edit__section-head">
            <h2>05 · {text('技能', 'Skills')}</h2>
            <button type="button" className="rpx-btn" onClick={() => setDraft({ ...draft, skills: [...draft.skills, { name: '', level: null }] })}>+ {text('添加技能', 'Add skill')}</button>
          </div>
          <div className="resume-edit__skills">
            {draft.skills.map((skill, index) => (
              <div className="resume-edit__skill" key={`skill-${index}`}>
                <input aria-label={`${text('技能名称', 'Skill name')} ${index + 1}`} placeholder={text('技能名称', 'Skill name')} value={skill.name} onChange={(event) => updateSkill(index, { name: event.target.value })} />
                <input aria-label={`${text('熟练度', 'Level')} ${index + 1}`} placeholder={text('熟练度（可选）', 'Level (optional)')} value={skill.level ?? ''} onChange={(event) => updateSkill(index, { level: event.target.value || null })} />
                <button type="button" className="resume-edit__remove" onClick={() => setDraft({ ...draft, skills: draft.skills.filter((_, itemIndex) => itemIndex !== index) })}>{text('删除', 'Remove')}</button>
              </div>
            ))}
          </div>
        </section>

        <section className="resume-edit__section resume-edit__section--reason">
          <div className="resume-edit__section-head"><h2>06 · {text('版本说明', 'Version note')}</h2></div>
          <label>{text('修改说明', 'Change reason')}<textarea rows={3} value={draft.change_reason} placeholder={text('说明本次修改内容；该说明会进入版本时间线。', 'Describe this change; it will appear in version history.')} onChange={(event) => setDraft({ ...draft, change_reason: event.target.value })} /></label>
        </section>

        {saveError && <p className="rpx-error" role="alert">{saveError}</p>}
        <footer className="resume-edit__footer">
          <button type="button" className="rpx-btn" onClick={onBack}>{text('取消', 'Cancel')}</button>
          <button type="submit" className="rpx-btn rpx-btn--primary" disabled={!valid || saving}>{saving ? text('保存中…', 'Saving…') : text('保存为新版本', 'Save as new version')}</button>
        </footer>
      </form>
    </div>
  )
}
