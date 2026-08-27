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
import { getJobErrorMessage } from './jobErrors.ts'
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

function formatDateTime(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? '时间未知'
    : new Intl.DateTimeFormat('zh-CN', {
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
          <small>版本恢复</small>
          <h2 id="job-version-restore-title">恢复修订 {revision.revision_no}</h2>
        </div>
      </header>
      <p>将以该修订创建新的当前版本，原有历史不会被覆盖。</p>
      <label>
        <span>变更原因</span>
        <textarea
          rows={3}
          value={reason}
          disabled={busy}
          onChange={(event) => onReasonChange(event.target.value)}
        />
      </label>
      {error && <ResourceFeedback tone="error" title="恢复失败">{error}</ResourceFeedback>}
      <footer>
        <button className="rw-button" type="button" disabled={busy} onClick={onCancel}>取消</button>
        <button className="rw-button rw-button--primary" type="button" disabled={busy} onClick={onConfirm}>
          {busy ? '正在恢复…' : '确认恢复'}
        </button>
      </footer>
    </dialog>
  )
}

function RevisionPreview({
  revision,
  fieldName,
}: {
  revision: ExtractionRevisionData
  fieldName: string
}) {
  const requiredSkills = revision.payload.skills.filter((skill) => skill.required)
  const preferredSkills = revision.payload.skills.filter((skill) => !skill.required)

  return (
    <article className="job-version-preview">
      <header>
        <div>
          <span className="job-version-preview__kicker">修订 {revision.revision_no}</span>
          <h2>{revision.payload.title}</h2>
        </div>
        <time dateTime={revision.created_at}>{formatDateTime(revision.created_at)}</time>
      </header>

      <dl className="job-version-preview__facts">
        <div><dt>来源</dt><dd>{revisionSourceLabels[revision.source]}</dd></div>
        <div><dt>领域</dt><dd>{fieldName}</dd></div>
        <div><dt>层级</dt><dd>{levelLabels[revision.payload.level]}</dd></div>
        <div><dt>技能</dt><dd>必备 {requiredSkills.length} · 加分 {preferredSkills.length}</dd></div>
        <div><dt>证据</dt><dd>{evidenceCount(revision.payload)} 条</dd></div>
      </dl>

      <section>
        <h3>岗位定义</h3>
        <p>{revision.payload.definition.text || '暂无岗位定义'}</p>
      </section>

      <section>
        <h3>核心职责</h3>
        {revision.payload.responsibilities.length > 0 ? (
          <ul>{revision.payload.responsibilities.map((item, index) => (
            <li key={`${item.text}-${index}`}>{item.text}</li>
          ))}</ul>
        ) : <p>暂无核心职责</p>}
      </section>

      <section>
        <h3>技能构成</h3>
        {revision.payload.skills.length > 0 ? (
          <ul className="job-version-preview__skills">
            {revision.payload.skills.map((skill) => (
              <li key={skill.skill_id}>
                <span>{skill.required ? '必备' : '加分'}</span>
                <strong>{skill.name}</strong>
              </li>
            ))}
          </ul>
        ) : <p>暂无技能</p>}
      </section>

      {revision.payload.application_scenarios.length > 0 && (
        <section>
          <h3>应用场景</h3>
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
    setRestoreReason(`恢复修订 ${revision.revision_no}`)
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
      const current = await getCurrentExtraction(jobId, controller.signal)
      await restoreExtractionRevision(
        jobId,
        restoreTarget.revision_no,
        { reason: restoreReason.trim() || `恢复修订 ${restoreTarget.revision_no}` },
        {
          revisionNo: current.revision_no,
          idempotencyKey: createIdempotencyKey(),
          signal: controller.signal,
        },
      )
      if (controller.signal.aborted) return
      setFeedback(`修订 ${restoreTarget.revision_no} 已恢复为新的当前版本`)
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
        eyebrow="岗位库"
        title="版本管理"
        context={data ? <span>{data.job.job_name} · 当前岗位版本 {data.job.version}</span> : undefined}
        actions={(
          <button className="rw-button job-version-page__back" type="button" onClick={onBack}>
            <ArrowLeft size={16} aria-hidden="true" />返回岗位详情
          </button>
        )}
      />

      {feedback && <ResourceFeedback tone="success" title="版本已恢复">{feedback}</ResourceFeedback>}
      {pageState.status === 'loading' && (
        <ResourceFeedback tone="loading" title="正在读取版本">请稍候</ResourceFeedback>
      )}
      {pageState.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title="版本管理不可用"
          action={<button className="rw-button" type="button" onClick={() => setReloadVersion((value) => value + 1)}>重试</button>}
        >
          {pageState.message}
        </ResourceFeedback>
      )}

      {data && (
        <>
          <section className="job-version-overview" aria-label="当前版本概览">
            <div>
              <span aria-hidden="true"><Check size={18} /></span>
              <div><small>当前岗位版本</small><strong>{data.job.version}</strong></div>
            </div>
            <div>
              <span aria-hidden="true"><History size={18} /></span>
              <div><small>当前内容修订</small><strong>{data.current ? data.current.revision_no : '—'}</strong></div>
            </div>
            <div>
              <span aria-hidden="true"><Clock3 size={18} /></span>
              <div><small>历史修订</small><strong>{data.history.total}</strong></div>
            </div>
          </section>

          {data.history.items.length === 0 ? (
            <ResourceEmpty title="暂无版本记录" description="该岗位还没有可查看的内容修订。" />
          ) : (
            <div className="job-version-workspace">
              <section className="job-version-timeline" aria-labelledby="job-version-list-heading">
                <header>
                  <div>
                    <span className="rw-eyebrow">修订时间线</span>
                    <h2 id="job-version-list-heading">选择版本</h2>
                  </div>
                  <span>{data.history.total} 项</span>
                </header>
                <ol>
                  {data.history.items.map((revision) => {
                    const isCurrent = revision.revision_no === data.current?.revision_no
                    const isSelected = revision.revision_no === selectedRevisionNo
                    return (
                      <li key={revision.revision_id} className={isSelected ? 'is-selected' : undefined}>
                        <button type="button" aria-current={isCurrent ? 'step' : undefined} onClick={() => selectRevision(revision)}>
                          <span className="job-version-timeline__marker" aria-hidden="true" />
                          <span className="job-version-timeline__body">
                            <span className="job-version-timeline__title">
                              <strong>修订 {revision.revision_no}</strong>
                              {isCurrent && <em>当前</em>}
                            </span>
                            <span>{revisionSourceLabels[revision.source]} · {formatDateTime(revision.created_at)}</span>
                            <small>{revision.diff_summary || '内容已更新'}</small>
                          </span>
                        </button>
                        {canEdit && !isCurrent && (
                          <button className="rw-button rw-button--quiet job-version-timeline__restore" type="button" onClick={() => requestRestore(revision)}>
                            <RotateCcw size={14} aria-hidden="true" />恢复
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
                    label="版本分页"
                  />
                )}
              </section>

              <section className="job-version-detail" aria-live="polite">
                {previewState?.status === 'loading' && (
                  <ResourceFeedback tone="loading" title={`正在读取修订 ${previewState.revisionNo}`}>请稍候</ResourceFeedback>
                )}
                {previewState?.status === 'error' && (
                  <ResourceFeedback tone="error" title={`修订 ${previewState.revisionNo} 不可用`}>{previewState.message}</ResourceFeedback>
                )}
                {previewState?.status === 'success' && (
                  <RevisionPreview revision={previewState.data} fieldName={data.job.field_name} />
                )}
                {!previewState && (
                  <ResourceEmpty title="选择一个修订" description="从左侧时间线查看当时的岗位内容。" headingLevel={3} />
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
