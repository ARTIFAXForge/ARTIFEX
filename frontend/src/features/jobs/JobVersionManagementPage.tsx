import { useEffect, useRef, useState } from 'react'
import {
  ArrowLeft,
  Check,
  Clock3,
  History,
  RotateCcw,
} from 'lucide-react'
import { ApiRequestError } from '../../api/client.ts'
import {
  ResourceEmpty,
  ResourceFeedback,
  ResourcePageHeader,
  ResourcePagination,
} from '../../components/workspace/ResourceWorkspace.tsx'
import { getJob, type JobDetail, type JobLevel } from './api.ts'
import {
  createIdempotencyKey,
  getCurrentExtraction,
  getExtractionRevision,
  getExtractionRevisions,
  restoreExtractionRevision,
  type ExtractionPayload,
  type ExtractionRevisionData,
  type ExtractionRevisionMetadata,
  type ExtractionRevisionPage,
} from './extractionApi.ts'
import {
  countExtractionDiff,
  describeExtractionDiffCounts,
  formatExtractionDiffValue,
  getExtractionDiffFieldLabel,
  getExtractionDiffOperationLabel,
  getExtractionDiffSkillFieldLabel,
  isEmptyExtractionDiff,
  parseExtractionDiff,
  type ExtractionDiff,
  type ExtractionDiffChange,
  type ExtractionDiffSkillRef,
} from './extractionDiff.ts'
import { getJobErrorMessage } from './jobErrors.ts'
import { useUiLanguage } from '../../i18n/uiLanguage.ts'
import './JobVersionManagementPage.css'

type JobVersionManagementPageProps = {
  jobId: string
  canEdit?: boolean
  onBack: () => void
}

type PageData = {
  job: JobDetail
  current: ExtractionRevisionData | null
  history: ExtractionRevisionPage
}

type PageState =
  | { status: 'loading' }
  | { status: 'success'; data: PageData }
  | { status: 'error'; message: string }

type PreviewState =
  | { status: 'loading'; revisionNo: number }
  | { status: 'success'; data: ExtractionRevisionData }
  | { status: 'error'; revisionNo: number; message: string }

const pageSize = 20

const levelLabels: Record<JobLevel, string> = {
  intern: '实习',
  junior: '初级',
  intermediate: '中级',
  senior: '高级',
  expert: '专家',
}

const revisionSourceLabels: Record<ExtractionRevisionMetadata['source'], string> = {
  ai: 'AI 抽取',
  human: '人工修订',
  import: '导入基线',
  restore: '版本恢复',
}

function formatDateTime(value: string, locale = 'zh-CN'): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? (locale === 'en-US' ? 'Unknown time' : '时间未知')
    : new Intl.DateTimeFormat(locale, {
        dateStyle: 'medium',
        timeStyle: 'short',
      }).format(date)
}

function evidenceCount(payload: ExtractionPayload): number {
  return new Set([
    ...payload.definition.evidence_ids,
    ...payload.responsibilities.flatMap((item) => item.evidence_ids),
    ...payload.application_scenarios.flatMap((item) => item.evidence_ids),
    ...payload.skills.flatMap((item) => item.evidence_ids),
  ]).size
}

function emptyHistory(page: number): ExtractionRevisionPage {
  return { items: [], page, page_size: pageSize, total: 0, has_next: false }
}

async function allowMissingCurrent(
  jobId: string,
  signal: AbortSignal,
): Promise<ExtractionRevisionData | null> {
  try {
    return await getCurrentExtraction(jobId, signal)
  } catch (error) {
    if (error instanceof ApiRequestError && error.status === 404) return null
    throw error
  }
}

async function allowMissingHistory(
  jobId: string,
  page: number,
  signal: AbortSignal,
): Promise<ExtractionRevisionPage> {
  try {
    return await getExtractionRevisions(jobId, { page, pageSize, signal })
  } catch (error) {
    if (error instanceof ApiRequestError && error.status === 404) {
      return emptyHistory(page)
    }
    throw error
  }
}

function RestoreDialog({
  revision,
  busy,
  error,
  reason,
  onReasonChange,
  onCancel,
  onConfirm,
}: {
  revision: ExtractionRevisionMetadata
  busy: boolean
  error: string | null
  reason: string
  onReasonChange: (value: string) => void
  onCancel: () => void
  onConfirm: () => void
}) {
  const { text } = useUiLanguage()
  const dialogRef = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    const dialog = dialogRef.current
    if (dialog && !dialog.open) dialog.showModal()
    return () => {
      if (dialog?.open) dialog.close()
    }
  }, [])

  return (
    <dialog
      ref={dialogRef}
      className="job-version-restore"
      aria-labelledby="job-version-restore-title"
      onCancel={(event) => {
        event.preventDefault()
        if (!busy) onCancel()
      }}
    >
      <header>
        <span aria-hidden="true"><RotateCcw size={19} /></span>
        <div>
          <small>{text('版本恢复', 'Version restore')}</small>
          <h2 id="job-version-restore-title">{text('恢复修订', 'Restore revision')} {revision.revision_no}</h2>
        </div>
      </header>
      <p>{text('将以该修订创建新的当前版本，原有历史不会被覆盖。', 'A new current version will be created from this revision without overwriting history.')}</p>
      <label>
        <span>{text('变更原因', 'Reason for change')}</span>
        <textarea
          rows={3}
          value={reason}
          disabled={busy}
          onChange={(event) => onReasonChange(event.target.value)}
        />
      </label>
      {error && <ResourceFeedback tone="error" title={text('恢复失败', 'Restore failed')}>{error}</ResourceFeedback>}
      <footer>
        <button className="rw-button" type="button" disabled={busy} onClick={onCancel}>{text('取消', 'Cancel')}</button>
        <button className="rw-button rw-button--primary" type="button" disabled={busy} onClick={onConfirm}>
          {busy ? text('正在恢复…', 'Restoring…') : text('确认恢复', 'Confirm restore')}
        </button>
      </footer>
    </dialog>
  )
}

function ChangeValue({ change }: { change: ExtractionDiffChange }) {
  if (change.operation === 'add') {
    return <ins>{formatExtractionDiffValue(change.after)}</ins>
  }
  if (change.operation === 'remove') {
    return <del>{formatExtractionDiffValue(change.before)}</del>
  }
  return (
    <>
      <del>{formatExtractionDiffValue(change.before)}</del>
      <span className="job-version-change__arrow" aria-hidden="true">→</span>
      <ins>{formatExtractionDiffValue(change.after)}</ins>
    </>
  )
}

function SkillChip({
  skill,
  tone,
}: {
  skill: ExtractionDiffSkillRef
  tone: 'added' | 'removed'
}) {
  const { text } = useUiLanguage()
  return (
    <li className={`job-version-change__skill job-version-change__skill--${tone}`}>
      <span aria-hidden="true">{tone === 'added' ? '+' : '−'}</span>
      <strong>{skill.name}</strong>
      <small>{skill.required ? text('必备', 'Required') : text('加分', 'Preferred')}</small>
    </li>
  )
}

/**
 * 「这一版改了什么」。
 *
 * 赛题要求岗位能力更新必须明确标注新增 / 删除 / 修改的能力项，后端每条修订都算好了
 * `diff_from_previous`；这里把它渲染出来，让读者不必肉眼比对两份全量快照。
 * 右侧那份完整快照仍然保留：变更区讲的是「差异」，快照讲的是「当时的全貌」。
 */
function RevisionChangeSummary({
  diff,
  skillNames,
}: {
  diff: ExtractionDiff
  skillNames: Map<string, string>
}) {
  const { english, text } = useUiLanguage()
  const counts = countExtractionDiff(diff)
  const { added, removed, updated } = diff.skills

  return (
    <section className="job-version-change" aria-labelledby="job-version-change-heading">
      <header className="job-version-change__header">
        <h3 id="job-version-change-heading">{text('相对上一版的变更', 'Changes from previous revision')}</h3>
        <span className="job-version-change__counts">
          {english ? `Skills +${counts.addedSkills} -${counts.removedSkills} ~${counts.updatedSkills} · ${counts.changedFields} fields` : describeExtractionDiffCounts(counts)}
        </span>
      </header>

      {(added.length > 0 || removed.length > 0) && (
        <div className="job-version-change__group">
          <h4>{text('能力项增删', 'Capability additions and removals')}</h4>
          <ul className="job-version-change__skills">
            {added.map((skill) => (
              <SkillChip key={`added-${skill.skill_id}`} skill={skill} tone="added" />
            ))}
            {removed.map((skill) => (
              <SkillChip key={`removed-${skill.skill_id}`} skill={skill} tone="removed" />
            ))}
          </ul>
        </div>
      )}

      {updated.length > 0 && (
        <div className="job-version-change__group">
          <h4>{text('能力项修改', 'Capability updates')}</h4>
          <ul className="job-version-change__rows">
            {updated.map((item) => (
              <li key={item.skill_id}>
                <strong>{skillNames.get(item.skill_id) ?? item.skill_id}</strong>
                <ul>
                  {item.changes.map((change) => (
                    <li key={`${item.skill_id}${change.path}`}>
                      <span className="job-version-change__field">
                        {getExtractionDiffSkillFieldLabel(change.path)}
                      </span>
                      <ChangeValue change={change} />
                    </li>
                  ))}
                </ul>
              </li>
            ))}
          </ul>
        </div>
      )}

      {diff.changes.length > 0 && (
        <div className="job-version-change__group">
          <h4>{text('岗位信息变更', 'Job information changes')}</h4>
          <ul className="job-version-change__rows">
            {diff.changes.map((change) => (
              <li key={`${change.operation}${change.path}`}>
                <span className="job-version-change__field">
                  {getExtractionDiffFieldLabel(change.path)}
                </span>
                <small className="job-version-change__op">
                  {getExtractionDiffOperationLabel(change.operation)}
                </small>
                <ChangeValue change={change} />
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}

function RevisionPreview({
  revision,
  fieldName,
}: {
  revision: ExtractionRevisionData
  fieldName: string
}) {
  const { english, locale, text } = useUiLanguage()
  const requiredSkills = revision.payload.skills.filter((skill) => skill.required)
  const preferredSkills = revision.payload.skills.filter((skill) => !skill.required)
  const diff = parseExtractionDiff(revision.diff_from_previous)
  // updated 项只带 skill_id；名字从这份修订自己的 payload 里取（被修改的技能一定还在）。
  const skillNames = new Map(
    revision.payload.skills.map((skill) => [skill.skill_id, skill.name]),
  )

  return (
    <article className="job-version-preview">
      <header>
        <div>
          <span className="job-version-preview__kicker">{text('修订', 'Revision')} {revision.revision_no}</span>
          <h2>{revision.payload.title}</h2>
        </div>
        <time dateTime={revision.created_at}>{formatDateTime(revision.created_at, locale)}</time>
      </header>

      <dl className="job-version-preview__facts">
        <div><dt>{text('来源', 'Source')}</dt><dd>{english ? ({ ai: 'AI extraction', human: 'Manual revision', import: 'Import baseline', restore: 'Version restore' } as const)[revision.source] : revisionSourceLabels[revision.source]}</dd></div>
        <div><dt>{text('领域', 'Field')}</dt><dd>{fieldName}</dd></div>
        <div><dt>{text('层级', 'Level')}</dt><dd>{english ? ({ intern: 'Intern', junior: 'Junior', intermediate: 'Intermediate', senior: 'Senior', expert: 'Expert' } as const)[revision.payload.level] : levelLabels[revision.payload.level]}</dd></div>
        <div><dt>{text('技能', 'Skills')}</dt><dd>{text('必备', 'Required')} {requiredSkills.length} · {text('加分', 'Preferred')} {preferredSkills.length}</dd></div>
        <div><dt>{text('证据', 'Evidence')}</dt><dd>{evidenceCount(revision.payload)} {text('条', 'items')}</dd></div>
      </dl>

      {revision.change_reason && (
        <p className="job-version-preview__reason">
          <span>{text('变更原因', 'Reason for change')}</span>{revision.change_reason}
        </p>
      )}

      {revision.diff_from_previous === null ||
      revision.diff_from_previous === undefined ? (
        <p className="job-version-change__none">
          {text('这是第一条修订，没有可比对的上一版。', 'This is the first revision, so there is no previous version to compare.')}
        </p>
      ) : diff === null ? (
        // 服务端换了 diff 结构而前端还没跟上时，说清楚是「读不懂」而不是「没变化」。
        <p className="job-version-change__none">
          {text('这一版的差异数据不是当前界面认识的格式，无法逐项展示。下方是这条修订的完整内容。', 'This revision uses an unsupported diff format. Its complete content is shown below instead.')}
        </p>
      ) : isEmptyExtractionDiff(diff) ? (
        <p className="job-version-change__none">
          {text('这一版与上一版内容一致，没有产生实际变更。', 'This revision is identical to the previous version.')}
        </p>
      ) : (
        <RevisionChangeSummary diff={diff} skillNames={skillNames} />
      )}

      <section>
        <h3>{text('岗位定义', 'Job definition')}</h3>
        <p>{revision.payload.definition.text || text('暂无岗位定义', 'No job definition')}</p>
      </section>

      <section>
        <h3>{text('核心职责', 'Core responsibilities')}</h3>
        {revision.payload.responsibilities.length > 0 ? (
          <ul>{revision.payload.responsibilities.map((item, index) => (
            <li key={`${item.text}-${index}`}>{item.text}</li>
          ))}</ul>
        ) : <p>{text('暂无核心职责', 'No core responsibilities')}</p>}
      </section>

      <section>
        <h3>{text('技能构成', 'Skill composition')}</h3>
        {revision.payload.skills.length > 0 ? (
          <ul className="job-version-preview__skills">
            {revision.payload.skills.map((skill) => (
              <li key={skill.skill_id}>
                <span>{skill.required ? text('必备', 'Required') : text('加分', 'Preferred')}</span>
                <strong>{skill.name}</strong>
              </li>
            ))}
          </ul>
        ) : <p>{text('暂无技能', 'No skills')}</p>}
      </section>

      {revision.payload.application_scenarios.length > 0 && (
        <section>
          <h3>{text('应用场景', 'Application scenarios')}</h3>
          <ul>{revision.payload.application_scenarios.map((item, index) => (
            <li key={`${item.text}-${index}`}>{item.text}</li>
          ))}</ul>
        </section>
      )}
    </article>
  )
}

export function JobVersionManagementPage({
  jobId,
  canEdit = true,
  onBack,
}: JobVersionManagementPageProps) {
  const { english, locale, text } = useUiLanguage()
  const [page, setPage] = useState(1)
  const [reloadVersion, setReloadVersion] = useState(0)
  const [pageState, setPageState] = useState<PageState>({ status: 'loading' })
  const [previewState, setPreviewState] = useState<PreviewState | null>(null)
  const [restoreTarget, setRestoreTarget] = useState<ExtractionRevisionMetadata | null>(null)
  const [restoreReason, setRestoreReason] = useState('')
  const [restoreError, setRestoreError] = useState<string | null>(null)
  const [isRestoring, setIsRestoring] = useState(false)
  const [feedback, setFeedback] = useState<string | null>(null)
  const previewControllerRef = useRef<AbortController | null>(null)
  const restoreControllerRef = useRef<AbortController | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    void Promise.resolve().then(() => {
      if (!controller.signal.aborted) setPageState({ status: 'loading' })
    })
    void Promise.all([
      getJob(jobId, controller.signal),
      allowMissingCurrent(jobId, controller.signal),
      allowMissingHistory(jobId, page, controller.signal),
    ])
      .then(([job, current, history]) => {
        if (controller.signal.aborted) return
        setPageState({ status: 'success', data: { job, current, history } })
        setPreviewState(current ? { status: 'success', data: current } : null)
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setPageState({ status: 'error', message: getJobErrorMessage(error) })
        }
      })
    return () => controller.abort()
  }, [jobId, page, reloadVersion])

  useEffect(() => () => {
    previewControllerRef.current?.abort()
    restoreControllerRef.current?.abort()
  }, [])

  function selectRevision(revision: ExtractionRevisionMetadata) {
    const current = pageState.status === 'success' ? pageState.data.current : null
    if (current?.revision_no === revision.revision_no) {
      previewControllerRef.current?.abort()
      setPreviewState({ status: 'success', data: current })
      return
    }

    previewControllerRef.current?.abort()
    const controller = new AbortController()
    previewControllerRef.current = controller
    setPreviewState({ status: 'loading', revisionNo: revision.revision_no })
    void getExtractionRevision(jobId, revision.revision_no, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setPreviewState({ status: 'success', data })
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setPreviewState({
            status: 'error',
            revisionNo: revision.revision_no,
            message: getJobErrorMessage(error),
          })
        }
      })
      .finally(() => {
        if (previewControllerRef.current === controller) previewControllerRef.current = null
      })
  }

  function requestRestore(revision: ExtractionRevisionMetadata) {
    setRestoreTarget(revision)
    setRestoreReason(`${text('恢复修订', 'Restore revision')} ${revision.revision_no}`)
    setRestoreError(null)
  }

  async function confirmRestore() {
    if (!restoreTarget || isRestoring) return
    restoreControllerRef.current?.abort()
    const controller = new AbortController()
    restoreControllerRef.current = controller
    setIsRestoring(true)
    setRestoreError(null)

    try {
      // If-Match 必须用用户打开页面时看到的当前修订号，而不是此刻再拉一次：重新拉取会让
      // 服务端的 409 乐观并发守卫永远打不中——别人刚发布的修订会被无声覆盖。
      const expectedCurrent = pageState.status === 'success' ? pageState.data.current : null
      if (!expectedCurrent) {
        setRestoreError(text('当前内容修订未知，请刷新页面后重试。', 'The current revision is unknown. Reload the page and try again.'))
        return
      }
      await restoreExtractionRevision(
        jobId,
        restoreTarget.revision_no,
        { reason: restoreReason.trim() || `${text('恢复修订', 'Restore revision')} ${restoreTarget.revision_no}` },
        {
          revisionNo: expectedCurrent.revision_no,
          idempotencyKey: createIdempotencyKey(),
          signal: controller.signal,
        },
      )
      if (controller.signal.aborted) return
      setFeedback(`${text('修订', 'Revision')} ${restoreTarget.revision_no} ${text('已恢复为新的当前版本', 'was restored as the new current version')}`)
      setRestoreTarget(null)
      setRestoreReason('')
      setReloadVersion((version) => version + 1)
    } catch (error: unknown) {
      if (!controller.signal.aborted) setRestoreError(getJobErrorMessage(error))
    } finally {
      if (restoreControllerRef.current === controller) restoreControllerRef.current = null
      setIsRestoring(false)
    }
  }

  const data = pageState.status === 'success' ? pageState.data : null
  const selectedRevisionNo = previewState?.status === 'success'
    ? previewState.data.revision_no
    : previewState?.revisionNo

  return (
    <section className="resource-page job-version-page" aria-labelledby="job-version-heading">
      <ResourcePageHeader
        icon={History}
        headingId="job-version-heading"
        eyebrow={text('岗位库', 'Job catalog')}
        title={text('版本管理', 'Version management')}
        context={data ? <span>{data.job.job_name} · {text('当前岗位版本', 'Current job version')} {data.job.version}</span> : undefined}
        actions={(
          <button className="rw-button job-version-page__back" type="button" onClick={onBack}>
            <ArrowLeft size={16} aria-hidden="true" />{text('返回岗位详情', 'Back to job details')}
          </button>
        )}
      />

      {feedback && <ResourceFeedback tone="success" title={text('版本已恢复', 'Version restored')}>{feedback}</ResourceFeedback>}
      {pageState.status === 'loading' && (
        <ResourceFeedback tone="loading" title={text('正在读取版本', 'Loading versions')}>{text('请稍候', 'Please wait')}</ResourceFeedback>
      )}
      {pageState.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title={text('版本管理不可用', 'Version management unavailable')}
          action={<button className="rw-button" type="button" onClick={() => setReloadVersion((value) => value + 1)}>{text('重试', 'Retry')}</button>}
        >
          {pageState.message}
        </ResourceFeedback>
      )}

      {data && (
        <>
          <section className="job-version-overview" aria-label={text('当前版本概览', 'Current version overview')}>
            <div>
              <span aria-hidden="true"><Check size={18} /></span>
              <div><small>{text('当前岗位版本', 'Current job version')}</small><strong>{data.job.version}</strong></div>
            </div>
            <div>
              <span aria-hidden="true"><History size={18} /></span>
              <div><small>{text('当前内容修订', 'Current content revision')}</small><strong>{data.current ? data.current.revision_no : '—'}</strong></div>
            </div>
            <div>
              <span aria-hidden="true"><Clock3 size={18} /></span>
              <div><small>{text('历史修订', 'Historical revisions')}</small><strong>{data.history.total}</strong></div>
            </div>
          </section>

          {data.history.items.length === 0 ? (
            <ResourceEmpty title={text('暂无版本记录', 'No version history')} description={text('该岗位还没有可查看的内容修订。', 'This job has no content revisions yet.')} />
          ) : (
            <div className="job-version-workspace">
              <section className="job-version-timeline" aria-labelledby="job-version-list-heading">
                <header>
                  <div>
                    <span className="rw-eyebrow">{text('修订时间线', 'Revision timeline')}</span>
                    <h2 id="job-version-list-heading">{text('选择版本', 'Select a version')}</h2>
                  </div>
                  <span>{data.history.total} {text('项', 'items')}</span>
                </header>
                <ol>
                  {data.history.items.map((revision) => {
                    const isCurrent = revision.revision_no === data.current?.revision_no
                    const isSelected = revision.revision_no === selectedRevisionNo
                    // 摘要讲「改了什么」，计数讲「改了多少」：扫一列修订时找的是后者。
                    const revisionDiff = parseExtractionDiff(revision.diff_from_previous)
                    const countsLabel = revisionDiff
                      ? (english ? `Skills +${countExtractionDiff(revisionDiff).addedSkills} -${countExtractionDiff(revisionDiff).removedSkills} ~${countExtractionDiff(revisionDiff).updatedSkills} · ${countExtractionDiff(revisionDiff).changedFields} fields` : describeExtractionDiffCounts(countExtractionDiff(revisionDiff)))
                      : ''
                    return (
                      <li key={revision.revision_id} className={isSelected ? 'is-selected' : undefined}>
                        <button type="button" aria-current={isCurrent ? 'step' : undefined} onClick={() => selectRevision(revision)}>
                          <span className="job-version-timeline__marker" aria-hidden="true" />
                          <span className="job-version-timeline__body">
                            <span className="job-version-timeline__title">
                              <strong>{text('修订', 'Revision')} {revision.revision_no}</strong>
                              {isCurrent && <em>{text('当前', 'Current')}</em>}
                            </span>
                            <span>{english ? ({ ai: 'AI extraction', human: 'Manual revision', import: 'Import baseline', restore: 'Version restore' } as const)[revision.source] : revisionSourceLabels[revision.source]} · {formatDateTime(revision.created_at, locale)}</span>
                            {countsLabel && (
                              <span className="job-version-timeline__counts">{countsLabel}</span>
                            )}
                            <small>{revision.diff_summary || text('内容已更新', 'Content updated')}</small>
                          </span>
                        </button>
                        {canEdit && !isCurrent && (
                          <button className="rw-button rw-button--quiet job-version-timeline__restore" type="button" onClick={() => requestRestore(revision)}>
                            <RotateCcw size={14} aria-hidden="true" />{text('恢复', 'Restore')}
                          </button>
                        )}
                      </li>
                    )
                  })}
                </ol>
                {data.history.total > pageSize && (
                  <ResourcePagination
                    page={data.history.page}
                    total={data.history.total}
                    hasNext={data.history.has_next}
                    onPrevious={() => setPage((value) => Math.max(1, value - 1))}
                    onNext={() => setPage((value) => value + 1)}
                    label={text('版本分页', 'Version pagination')}
                  />
                )}
              </section>

              <section className="job-version-detail" aria-live="polite">
                {previewState?.status === 'loading' && (
                  <ResourceFeedback tone="loading" title={`${text('正在读取修订', 'Loading revision')} ${previewState.revisionNo}`}>{text('请稍候', 'Please wait')}</ResourceFeedback>
                )}
                {previewState?.status === 'error' && (
                  <ResourceFeedback tone="error" title={`${text('修订', 'Revision')} ${previewState.revisionNo} ${text('不可用', 'unavailable')}`}>{previewState.message}</ResourceFeedback>
                )}
                {previewState?.status === 'success' && (
                  <RevisionPreview revision={previewState.data} fieldName={data.job.field_name} />
                )}
                {!previewState && (
                  <ResourceEmpty title={text('选择一个修订', 'Select a revision')} description={text('从左侧时间线查看当时的岗位内容。', 'Select the timeline on the left to inspect a previous job version.')} headingLevel={3} />
                )}
              </section>
            </div>
          )}
        </>
      )}

      {restoreTarget && (
        <RestoreDialog
          revision={restoreTarget}
          busy={isRestoring}
          error={restoreError}
          reason={restoreReason}
          onReasonChange={setRestoreReason}
          onCancel={() => {
            if (!isRestoring) setRestoreTarget(null)
          }}
          onConfirm={() => { void confirmRestore() }}
        />
      )}
    </section>
  )
}
