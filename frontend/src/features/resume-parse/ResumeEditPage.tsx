import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { ApiRequestError } from '../../api/client.ts'
import { getResume } from '../candidate-workflow/api.ts'
import type { ResumeDetail } from '../candidate-workflow/types.ts'
import { createResumeEditVersion } from './api.ts'
import type { ResumeEditInput, ResumeEditSkill } from './types.ts'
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

type EditableCollection = 'education' | 'work_experiences' | 'project_experiences'

type Draft = Omit<ResumeEditInput, 'expected_parse_run_id'>

function errorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiRequestError && error.message) return error.message
  return fallback
}

function recordText(value: Record<string, unknown>): string {
  const priority = [
    'degree', 'school', 'name', 'title', 'company', 'organization', 'role',
    'project_name', 'period', 'description', 'summary', 'text',
  ]
  const seen = new Set<string>()
  const parts: string[] = []
  for (const key of priority) {
    const raw = value[key]
    if (typeof raw === 'string' && raw.trim() && !seen.has(raw.trim())) {
      seen.add(raw.trim())
      parts.push(raw.trim())
    }
  }
  if (parts.length) return parts.join(' · ')
  return Object.values(value)
    .filter((item): item is string => typeof item === 'string' && Boolean(item.trim()))
    .map((item) => item.trim())
    .join(' · ')
}

function initialDraft(detail: ResumeDetail): Draft {
  const profile = detail.candidate_profile
  return {
    candidate_name: detail.candidate_name?.trim()
      || detail.file_name.replace(/\.[^.]+$/, ''),
    work_experience_years: profile?.work_experience_years ?? 0,
    education: (profile?.education ?? []).map(recordText),
    work_experiences: (profile?.work_experiences ?? []).map(recordText),
    project_experiences: (profile?.project_experiences ?? []).map(recordText),
    skills: (profile?.skills ?? []).map((skill) => ({
      name: skill.skill_name,
      level: skill.level ?? null,
    })),
    change_reason: '',
  }
}

function CollectionEditor({
  title,
  values,
  addLabel,
  onChange,
}: {
  title: string
  values: string[]
  addLabel: string
  onChange: (values: string[]) => void
}) {
  return (
    <section className="resume-edit__section">
      <div className="resume-edit__section-head">
        <h2>{title}</h2>
        <button type="button" className="rpx-btn" onClick={() => onChange([...values, ''])}>
          + {addLabel}
        </button>
      </div>
      {values.length === 0 ? (
        <p className="resume-edit__empty">暂无内容，可手工补充。</p>
      ) : values.map((value, index) => (
        <div className="resume-edit__row" key={`${title}-${index}`}>
          <textarea
            value={value}
            rows={2}
            aria-label={`${title} ${index + 1}`}
            onChange={(event) => {
              const next = [...values]
              next[index] = event.target.value
              onChange(next)
            }}
          />
          <button
            type="button"
            className="resume-edit__remove"
            aria-label={`删除${title} ${index + 1}`}
            onClick={() => onChange(values.filter((_, itemIndex) => itemIndex !== index))}
          >
            删除
          </button>
        </div>
      ))}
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

  const updateCollection = (key: EditableCollection, values: string[]) => {
    setDraft((current) => current ? { ...current, [key]: values } : current)
  }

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
      await createResumeEditVersion(talentId, {
        ...draft,
        candidate_name: draft.candidate_name.trim(),
        education: draft.education.map((value) => value.trim()).filter(Boolean),
        work_experiences: draft.work_experiences.map((value) => value.trim()).filter(Boolean),
        project_experiences: draft.project_experiences.map((value) => value.trim()).filter(Boolean),
        skills: draft.skills
          .map((skill) => ({ name: skill.name.trim(), level: skill.level?.trim() || null }))
          .filter((skill) => skill.name),
        change_reason: draft.change_reason.trim(),
        expected_parse_run_id: expectedParseRunId,
      })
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

        <CollectionEditor title={`02 · ${text('教育经历', 'Education')}`} addLabel={text('添加教育经历', 'Add education')} values={draft.education} onChange={(values) => updateCollection('education', values)} />
        <CollectionEditor title={`03 · ${text('工作 / 实习经历', 'Work / internship experience')}`} addLabel={text('添加经历', 'Add experience')} values={draft.work_experiences} onChange={(values) => updateCollection('work_experiences', values)} />
        <CollectionEditor title={`04 · ${text('项目经历', 'Project experience')}`} addLabel={text('添加项目', 'Add project')} values={draft.project_experiences} onChange={(values) => updateCollection('project_experiences', values)} />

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
