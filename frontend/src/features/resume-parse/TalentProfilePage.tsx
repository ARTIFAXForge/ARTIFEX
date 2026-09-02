import { useEffect, useState } from 'react'
import { ApiRequestError } from '../../api/client.ts'
import {
  createMatchReport,
  getTalentProfile,
  reparseResume,
  searchGraphJobs,
} from './api.ts'
import {
  formatConfidence,
  formatDateMD,
  formatDateTimeMinute,
  formatTruncationNotice,
  formatYearsLabel,
  talentSkillLevelNotice,
  unknownValueText,
} from './format.ts'
import type { GraphJob, TalentProfile, TalentSkillLevel } from './types.ts'
import './resumeParseShared.css'
import './TalentProfilePage.css'
import { useUiLanguage } from '../../i18n/uiLanguage.ts'

export type TalentProfilePageProps = {
  talentId: string
  canEdit: boolean
  canAnalyze: boolean
  onBack: () => void
  onEdit: () => void
  onOpenVersions: () => void
  onOpenReport: (reportId: string) => void
}

/** 搜索输入 220ms 防抖（与队列页约定一致）。 */
const searchDebounceMs = 220
const loadErrorFallback = '技能画像加载失败，请稍后重试。'
const jobsErrorFallback = '图谱岗位加载失败，请稍后重试。'
const matchErrorFallback = '发起匹配诊断失败，请稍后重试。'

const levelWords: Record<TalentSkillLevel, string> = {
  1: '了解',
  2: '熟练',
  3: '精通',
}

function toErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiRequestError && error.message) return error.message
  return fallback
}

function isAbortError(error: unknown): boolean {
  return (
    typeof error === 'object' &&
    error !== null &&
    'name' in error &&
    (error as { name?: unknown }).name === 'AbortError'
  )
}

/** 0.932 → 「93.2%」；置信度固定一位小数（对齐设计稿「95.0%」写法）。 */
/** Blob 下载（导出 JSON）。 */
function downloadBlob(fileName: string, blob: Blob): void {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = fileName
  document.body.append(anchor)
  anchor.click()
  anchor.remove()
  URL.revokeObjectURL(url)
}

/**
 * UI-W4 技能画像 + 匹配诊断入口：候选人横幅、三段等级条技能画像
 * （证据可展开）、图谱岗位单选 + 发起匹配诊断、历史诊断列表。
 */
export function TalentProfilePage({
  talentId,
  canEdit,
  canAnalyze,
  onBack,
  onEdit,
  onOpenVersions,
  onOpenReport,
}: TalentProfilePageProps) {
  const { english, text } = useUiLanguage()
  const [profile, setProfile] = useState<TalentProfile | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [reloadToken, setReloadToken] = useState(0)
  const [expandedEvidence, setExpandedEvidence] = useState<string | null>(null)
  const [jobQueryInput, setJobQueryInput] = useState('')
  const [jobQuery, setJobQuery] = useState('')
  const [jobs, setJobs] = useState<GraphJob[]>([])
  /** 已发布岗位总数；结果被截断时要说清楚这只是一页，不是全部。 */
  const [jobTotal, setJobTotal] = useState<number | null>(null)
  const [jobsError, setJobsError] = useState('')
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null)
  const [matchPending, setMatchPending] = useState(false)
  const [matchError, setMatchError] = useState('')
  const [reparsePending, setReparsePending] = useState(false)
  const [reparseMessage, setReparseMessage] = useState('')

  // 画像主加载。loading/loadError 的重置发生在触发方（初始值 / 重试按钮）。
  useEffect(() => {
    const controller = new AbortController()
    getTalentProfile(talentId, controller.signal)
      .then((data) => {
        setProfile(data)
        setLoading(false)
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted || isAbortError(error)) return
        setLoadError(toErrorMessage(error, loadErrorFallback))
        setLoading(false)
      })
    return () => controller.abort()
  }, [talentId, reloadToken])

  // 岗位搜索防抖：停止输入 220ms 后生效。
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setJobQuery(jobQueryInput)
    }, searchDebounceMs)
    return () => window.clearTimeout(timer)
  }, [jobQueryInput])

  // 图谱岗位加载（首载 + 搜索词变化）。
  useEffect(() => {
    const controller = new AbortController()
    searchGraphJobs(jobQuery, { signal: controller.signal })
      .then((data) => {
        // 成功后再清错误：失败提示保留到下一次成功加载。
        setJobsError('')
        setJobs(data.items)
        setJobTotal(data.total)
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted || isAbortError(error)) return
        setJobsError(toErrorMessage(error, jobsErrorFallback))
      })
    return () => controller.abort()
  }, [jobQuery])

  const handleExportJson = () => {
    if (!profile) return
    downloadBlob(
      `${profile.name}_技能画像.json`,
      new Blob([JSON.stringify(profile, null, 2)], {
        type: 'application/json',
      }),
    )
  }

  const handleStartMatch = async () => {
    if (!selectedJobId) return
    setMatchPending(true)
    setMatchError('')
    try {
      const result = await createMatchReport(talentId, selectedJobId)
      onOpenReport(result.report_id)
    } catch (error) {
      setMatchError(toErrorMessage(error, matchErrorFallback))
    } finally {
      setMatchPending(false)
    }
  }

  const handleReparse = async () => {
    if (reparsePending) return
    setReparsePending(true)
    setReparseMessage('')
    try {
      await reparseResume(talentId)
      setReparseMessage(text('已提交新解析版本，可在解析队列查看进度。', 'A new parse version was submitted. Track it in the parsing queue.'))
      setReloadToken((token) => token + 1)
    } catch (error) {
      setReparseMessage(toErrorMessage(error, text('重新解析提交失败，请稍后重试。', 'Unable to submit a reparse. Try again later.')))
    } finally {
      setReparsePending(false)
    }
  }

  if (!profile) {
    return (
      <div className="rpx rpx-profile">
        <button type="button" className="rpx-profile__back" onClick={onBack}>
          ‹ {text('人才库', 'Talent library')}
        </button>
        {loading ? (
          <p className="rpx-loading">{text('技能画像加载中…', 'Loading skill profile…')}</p>
        ) : (
          <p className="rpx-error">
            {loadError || loadErrorFallback}{' '}
            <button
              type="button"
              className="rpx-link"
              onClick={() => {
                setLoadError('')
                setLoading(true)
                setReloadToken((token) => token + 1)
              }}
            >
              {text('重试', 'Retry')}
            </button>
          </p>
        )}
      </div>
    )
  }

  const confidenceBadge = profile.manual_confirmed
    ? `${text('解析置信度', 'Parse confidence')} ${formatConfidence(profile.confidence)}*${text('人工确认', 'manually confirmed')}`
    : `${text('解析置信度', 'Parse confidence')} ${formatConfidence(profile.confidence)}`
  const profileMeta = [
    profile.degree,
    formatYearsLabel(profile.years_label),
    profile.city,
    profile.target_job ? text(`意向：${profile.target_job}`, `Target: ${profile.target_job}`) : null,
  ].filter((value): value is string => Boolean(value))

  return (
    <div className="rpx rpx-profile">
      <button type="button" className="rpx-profile__back" onClick={onBack}>
        ‹ {text('人才库', 'Talent library')}
      </button>

      <section className="rpx-profile__banner" aria-label={text('候选人信息', 'Candidate information')}>
        <span className="rpx-profile__avatar" aria-hidden="true">
          {profile.name.charAt(0)}
        </span>
        <div className="rpx-profile__ident">
          <div className="rpx-profile__name-row">
            <h1 className="rpx-profile__name">{profile.name}</h1>
            <span className="rpx-badge rpx-badge--green">
              {profile.status_label}
            </span>
            <span
              className={`rpx-badge ${
                profile.manual_confirmed ? 'rpx-badge--amber' : 'rpx-badge--gray'
              }`}
            >
              {confidenceBadge}
            </span>
          </div>
          {profileMeta.length > 0 && (
            <p className="rpx-profile__sub">{profileMeta.join(' · ')}</p>
          )}
        </div>
        <div className="rpx-profile__actions">
          <button
            type="button"
            className="rpx-btn rpx-btn--primary"
            disabled={!canEdit}
            onClick={onEdit}
          >
            {text('编辑简历', 'Edit resume')}
          </button>
          <button type="button" className="rpx-btn" onClick={onOpenVersions}>
            {text('版本管理', 'Version management')}
          </button>
          <button
            type="button"
            className="rpx-btn"
            disabled={reparsePending}
            onClick={() => void handleReparse()}
          >
            {reparsePending ? text('提交中…', 'Submitting…') : text('重新解析（保留版本）', 'Reparse (keep versions)')}
          </button>
          <button type="button" className="rpx-btn" onClick={handleExportJson}>
            {text('导出 JSON', 'Export JSON')}
          </button>
        </div>
      </section>
      {reparseMessage && (
        <p className="rpx-profile__match-error" role="status">{reparseMessage}</p>
      )}

      <div className="rpx-profile__columns">
        <section className="rpx-profile__skill-card" aria-label={text('技能画像', 'Skill profile')}>
          <header className="rpx-profile__card-head">
            <h2 className="rpx-profile__card-title">{text('技能画像', 'Skill profile')}</h2>
            <span className="rpx-profile__card-note rpx-mono">
              {/* 后端 _talent_skill_level 只匹配等级字符串，不看证据条数也不看
                  置信度；说成「由证据推断」是在给这个数字编一个来源。 */}
              {`${profile.skill_total} ${text('项', 'skills')} · ${english ? 'levels are inferred from parsed proficiency labels' : talentSkillLevelNotice}`}
            </span>
            <span className="rpx-profile__legend rpx-mono">
              {text('了解 ▪ 熟练 ▪▪ 精通 ▪▪▪', 'Familiar ▪ Proficient ▪▪ Expert ▪▪▪')}
            </span>
          </header>

          {profile.skill_groups.map((group) => (
            <div key={group.label} className="rpx-profile__group">
              <p className="rpx-profile__group-label rpx-mono">{group.label}</p>
              {group.skills.map((skill) => {
                const evidenceKey = `${group.label}::${skill.name}`
                const expanded = expandedEvidence === evidenceKey
                return (
                  <div key={skill.name} className="rpx-profile__skill">
                    <div className="rpx-profile__skill-row">
                      <span className="rpx-profile__skill-name">
                        {skill.name}
                      </span>
                      <span className="rpx-profile__level-bar" aria-hidden="true">
                        {([1, 2, 3] as const).map((step) => (
                          <span
                            key={step}
                            className={`rpx-profile__level-cell${
                              skill.level >= step ? ' is-on' : ''
                            }`}
                          />
                        ))}
                      </span>
                      <span className="rpx-profile__level-word">
                        {english ? ({ 1: 'Familiar', 2: 'Proficient', 3: 'Expert' } as const)[skill.level] : levelWords[skill.level]}
                      </span>
                      <button
                        type="button"
                        className="rpx-profile__evidence-link"
                        aria-expanded={expanded}
                        onClick={() =>
                          setExpandedEvidence((key) =>
                            key === evidenceKey ? null : evidenceKey,
                          )
                        }
                      >
                        {`${text('证据', 'Evidence')} ${skill.evidence_count} ›`}
                      </button>
                    </div>
                    {expanded && (
                      <div className="rpx-profile__evidence-card rpx-mono">
                        {skill.evidence_snippet !== null && (
                          <p className="rpx-profile__evidence-line">
                            {skill.evidence_snippet}
                          </p>
                        )}
                        <p className="rpx-profile__evidence-line">
                          {text(`共 ${skill.evidence_count} 处证据`, `${skill.evidence_count} evidence references`)}
                        </p>
                      </div>
                    )}
                  </div>
                )
              })}
            </div>
          ))}

          <p className="rpx-profile__hint">
            {text('证据卡展示后端返回的简历原文片段与关联证据数量。', 'Evidence cards show resume excerpts and related evidence counts returned by the backend.')}
          </p>
        </section>

        <div className="rpx-profile__side">
          <section className="rpx-profile__history-card" aria-label={text('解析版本', 'Parse versions')}>
            <h2 className="rpx-profile__side-title rpx-profile__side-title--history">
              {text('解析版本', 'Parse versions')}
            </h2>
            {profile.versions.length === 0 ? (
              <p className="rpx-profile__jobs-empty">{text('暂无版本记录', 'No version history')}</p>
            ) : (
              profile.versions.map((version) => (
                <div key={version.parse_run_id ?? version.version} className="rpx-profile__history-row">
                  <span className="rpx-profile__history-job">
                    {version.version}{version.current ? ` · ${text('当前', 'Current')}` : ''}
                  </span>
                  <span className="rpx-profile__history-score rpx-mono">
                    {formatConfidence(version.confidence)}
                  </span>
                  <span className="rpx-profile__history-date rpx-mono">
                    {version.date
                      ? formatDateTimeMinute(version.date)
                      : unknownValueText}
                  </span>
                </div>
              ))
            )}
          </section>
          <section className="rpx-profile__match-card" aria-label={text('发起匹配诊断', 'Start match diagnosis')}>
            <h2 className="rpx-profile__side-title">{text('发起匹配诊断', 'Start match diagnosis')}</h2>
            <input
              type="search"
              className="rpx-profile__search"
              placeholder={text('搜索图谱岗位，如「大模型」「数据开发」…', 'Search graph jobs…')}
              aria-label={text('搜索图谱岗位', 'Search graph jobs')}
              value={jobQueryInput}
              onChange={(event) => setJobQueryInput(event.target.value)}
            />
            {jobsError ? (
              <p className="rpx-profile__jobs-empty" role="alert">
                {jobsError}
              </p>
            ) : jobs.length === 0 ? (
              <p className="rpx-profile__jobs-empty">{text('未找到匹配的图谱岗位', 'No matching graph jobs')}</p>
            ) : (
              <div role="radiogroup" aria-label={text('图谱岗位', 'Graph jobs')}>
                {jobTotal !== null && jobTotal > jobs.length && (
                  <p className="rpx-profile__jobs-empty" role="status">
                    {`共 ${jobTotal} 个已发布岗位，这里只列出前 ${jobs.length} 个；请用搜索缩小范围。`}
                  </p>
                )}
                {jobs.map((job) => {
                  const selected = job.id === selectedJobId
                  return (
                    <button
                      key={job.id}
                      type="button"
                      role="radio"
                      aria-checked={selected}
                      className={`rpx-profile__job-card${
                        selected ? ' is-selected' : ''
                      }`}
                      onClick={() => setSelectedJobId(job.id)}
                    >
                      <span className="rpx-profile__job-head">
                        <span
                          className="rpx-profile__job-radio"
                          aria-hidden="true"
                        />
                        <span className="rpx-profile__job-name">{job.name}</span>
                        <span className="rpx-profile__job-version rpx-mono">
                          {`${text('图谱', 'Graph')} ${job.graph_version}`}
                        </span>
                      </span>
                      <span className="rpx-profile__job-sub rpx-mono">
                        {text(
                          `技能要求 ${job.required_count} 项 · 必备 ${job.must_count} · 加分 ${job.bonus_count}`,
                          `${job.required_count} skill requirements · ${job.must_count} required · ${job.bonus_count} preferred`,
                        )}
                      </span>
                    </button>
                  )
                })}
              </div>
            )}
            <button
              type="button"
              className="rpx-btn rpx-btn--primary rpx-profile__start"
              disabled={!selectedJobId || !canAnalyze || matchPending}
              onClick={() => void handleStartMatch()}
            >
              {text('开始匹配诊断', 'Start match diagnosis')} →
            </button>
            {matchError && (
              <p className="rpx-profile__match-error" role="alert">
                {matchError}
              </p>
            )}
          </section>

          <section className="rpx-profile__history-card" aria-label={text('历史诊断', 'Diagnosis history')}>
            <h2 className="rpx-profile__side-title rpx-profile__side-title--history">
              {text('历史诊断', 'Diagnosis history')}
            </h2>
            {profile.history_truncated && (
              <p className="rpx-profile__history-scope">
                {/* 条数取自后端的 history_limit，不在页面里写死。 */}
                {formatTruncationNotice(profile.history_limit)}
              </p>
            )}
            {profile.history_reports.length === 0 ? (
              <p className="rpx-profile__jobs-empty">{text('暂无诊断记录', 'No diagnosis records')}</p>
            ) : (
              profile.history_reports.map((report) => (
                <div key={report.report_id} className="rpx-profile__history-row">
                  <span className="rpx-profile__history-job">
                    {report.job_name}
                  </span>
                  <span className="rpx-profile__history-score rpx-mono">
                    {report.score}
                  </span>
                  <span className="rpx-profile__history-date rpx-mono">
                    {formatDateMD(report.date)}
                  </span>
                  <button
                    type="button"
                    className="rpx-link rpx-profile__history-link"
                    onClick={() => onOpenReport(report.report_id)}
                  >
                    {text('报告', 'Report')} ›
                  </button>
                </div>
              ))
            )}
          </section>
        </div>
      </div>
    </div>
  )
}
