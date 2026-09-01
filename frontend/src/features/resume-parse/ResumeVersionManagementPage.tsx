import { useEffect, useMemo, useState } from 'react'
import { ApiRequestError } from '../../api/client.ts'
import type { ResumeDetail } from '../candidate-workflow/types.ts'
import { getResumeVersion, getResumeVersions, restoreResumeVersion } from './api.ts'
import { formatConfidence, formatDateTimeMinute } from './format.ts'
import type { TalentVersion } from './types.ts'
import { useUiLanguage } from '../../i18n/uiLanguage.ts'
import './resumeParseShared.css'
import './ResumeVersionManagementPage.css'

export type ResumeVersionManagementPageProps = {
  talentId: string
  canEdit: boolean
  onBack: () => void
  onEdit: () => void
}

const triggerLabels = {
  upload: '初次解析',
  retry: '解析重试',
  reparse: '重新解析',
  edit: '人工编辑',
  restore: '版本恢复',
} as const

function message(error: unknown, fallback: string): string {
  return error instanceof ApiRequestError && error.message ? error.message : fallback
}

function runNo(version: TalentVersion): number | null {
  if (typeof version.run_no === 'number') return version.run_no
  const parsed = Number(version.version.replace(/^v/i, ''))
  return Number.isInteger(parsed) && parsed > 0 ? parsed : null
}

function itemText(value: Record<string, unknown>): string {
  const values = Object.values(value)
    .filter((item): item is string => typeof item === 'string' && Boolean(item.trim()))
    .map((item) => item.trim())
  return [...new Set(values)].join(' · ')
}

function VersionPreview({ detail }: { detail: ResumeDetail }) {
  const { text } = useUiLanguage()
  const profile = detail.candidate_profile
  return (
    <article className="resume-version__preview">
      <header>
        <div><span>VERSION SNAPSHOT</span><h2>{detail.candidate_name || detail.file_name}</h2></div>
        <strong>v{detail.latest_run?.run_no ?? '—'}</strong>
      </header>
      <dl>
        <div><dt>{text('工作年限', 'Experience')}</dt><dd>{profile?.work_experience_years ?? 0} {text('年', 'years')}</dd></div>
        <div><dt>{text('技能', 'Skills')}</dt><dd>{profile?.skills.length ?? 0}</dd></div>
        <div><dt>{text('整体置信度', 'Confidence')}</dt><dd>{formatConfidence(profile?.overall_confidence ?? null)}</dd></div>
      </dl>
      {([
        ['教育经历', profile?.education ?? []],
        ['工作 / 实习经历', profile?.work_experiences ?? []],
        ['项目经历', profile?.project_experiences ?? []],
      ] as const).map(([title, items]) => (
        <section key={title}>
          <h3>{title}</h3>
          {items.length ? <ul>{items.map((item, index) => <li key={`${title}-${index}`}>{itemText(item)}</li>)}</ul> : <p>{text('暂无内容', 'No content')}</p>}
        </section>
      ))}
      <section>
        <h3>{text('技能', 'Skills')}</h3>
        {profile?.skills.length ? (
          <div className="resume-version__skills">{profile.skills.map((skill, index) => <span key={`${skill.skill_name}-${index}`}>{skill.skill_name}{skill.level ? ` · ${skill.level}` : ''}</span>)}</div>
        ) : <p>{text('暂无技能', 'No skills')}</p>}
      </section>
    </article>
  )
}

export function ResumeVersionManagementPage({ talentId, canEdit, onBack, onEdit }: ResumeVersionManagementPageProps) {
  const { english, text } = useUiLanguage()
  const [versions, setVersions] = useState<TalentVersion[]>([])
  const [selected, setSelected] = useState<number | null>(null)
  const [preview, setPreview] = useState<{ runNo: number; detail: ResumeDetail } | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [restoreTarget, setRestoreTarget] = useState<number | null>(null)
  const [restoreReason, setRestoreReason] = useState('')
  const [restoring, setRestoring] = useState(false)
  const [reload, setReload] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    getResumeVersions(talentId, controller.signal)
      .then((items) => {
        setVersions(items)
        const initial = runNo(items.find((item) => item.current) ?? items[0])
        setSelected((current) => current ?? initial)
        setError('')
      })
      .catch((cause: unknown) => {
        if (!controller.signal.aborted) setError(message(cause, text('版本列表加载失败。', 'Unable to load versions.')))
      })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [reload, talentId, text])

  useEffect(() => {
    if (selected === null) return
    const controller = new AbortController()
    getResumeVersion(talentId, selected, controller.signal)
      .then((detail) => setPreview({ runNo: selected, detail }))
      .catch((cause: unknown) => {
        if (!controller.signal.aborted) setError(message(cause, text('版本预览加载失败。', 'Unable to load version preview.')))
      })
    return () => controller.abort()
  }, [selected, talentId, text])

  const currentRunNo = useMemo(() => runNo(versions.find((item) => item.current) ?? versions[0]), [versions])

  const restore = async () => {
    if (restoreTarget === null || !restoreReason.trim() || restoring) return
    setRestoring(true)
    setError('')
    try {
      const result = await restoreResumeVersion(talentId, restoreTarget, restoreReason.trim())
      setRestoreTarget(null)
      setRestoreReason('')
      setSelected(result.run_no)
      setLoading(true)
      setReload((value) => value + 1)
    } catch (cause) {
      setError(message(cause, text('恢复版本失败，请稍后重试。', 'Unable to restore the version. Try again later.')))
    } finally {
      setRestoring(false)
    }
  }

  return (
    <div className="rpx resume-version">
      <header className="resume-version__header">
        <div><button type="button" className="rpx-profile__back" onClick={onBack}>‹ {text('返回人才详情', 'Back to talent details')}</button><span>Talent library</span><h1>{text('简历版本管理', 'Resume version management')}</h1></div>
        <button type="button" className="rpx-btn rpx-btn--primary" disabled={!canEdit} onClick={onEdit}>{text('编辑当前版本', 'Edit current version')}</button>
      </header>
      {error && <p className="rpx-error" role="alert">{error}</p>}
      {loading ? <p className="rpx-loading">{text('正在读取版本…', 'Loading versions…')}</p> : (
        <div className="resume-version__workspace">
          <aside className="resume-version__timeline">
            <div className="resume-version__timeline-head"><h2>{text('版本时间线', 'Version timeline')}</h2><span>{versions.length}</span></div>
            {versions.map((version) => {
              const number = runNo(version)
              if (number === null) return null
              return (
                <article key={version.parse_run_id ?? number} className={selected === number ? 'is-selected' : undefined}>
                  <button type="button" className="resume-version__select" onClick={() => setSelected(number)}>
                    <span><strong>v{number}</strong>{version.current && <em>{text('当前', 'Current')}</em>}</span>
                    <small>{version.trigger ? (english ? ({ upload: 'Initial parse', retry: 'Parse retry', reparse: 'Reparse', edit: 'Manual edit', restore: 'Version restore' } as const)[version.trigger] : triggerLabels[version.trigger]) : text('解析版本', 'Parse version')} · {version.date ? formatDateTimeMinute(version.date) : '—'}</small>
                    <p>{version.change_reason || text('解析生成版本', 'Generated by parsing')}</p>
                  </button>
                  {canEdit && version.status === 'succeeded' && number !== currentRunNo && (
                    <button type="button" className="resume-version__restore" onClick={() => { setRestoreTarget(number); setRestoreReason(text(`恢复 v${number}`, `Restore v${number}`)) }}>{text('恢复', 'Restore')}</button>
                  )}
                </article>
              )
            })}
          </aside>
          <main className="resume-version__detail">{preview?.runNo === selected ? <VersionPreview detail={preview.detail} /> : <p className="rpx-loading">{text('正在读取版本内容…', 'Loading version content…')}</p>}</main>
        </div>
      )}
      {restoreTarget !== null && (
        <div className="resume-version__dialog" role="dialog" aria-modal="true" aria-label={text('恢复简历版本', 'Restore resume version')}>
          <div><h2>{text(`恢复 v${restoreTarget} 为新版本`, `Restore v${restoreTarget} as a new version`)}</h2><p>{text('历史内容不会被覆盖；系统会生成一个新的当前版本。', 'History is preserved; a new current version will be created.')}</p><label>{text('恢复说明', 'Restore reason')}<textarea rows={3} value={restoreReason} onChange={(event) => setRestoreReason(event.target.value)} /></label><footer><button type="button" className="rpx-btn" disabled={restoring} onClick={() => setRestoreTarget(null)}>{text('取消', 'Cancel')}</button><button type="button" className="rpx-btn rpx-btn--primary" disabled={restoring || !restoreReason.trim()} onClick={() => void restore()}>{restoring ? text('恢复中…', 'Restoring…') : text('恢复为新版本', 'Restore as new version')}</button></footer></div>
        </div>
      )}
    </div>
  )
}
