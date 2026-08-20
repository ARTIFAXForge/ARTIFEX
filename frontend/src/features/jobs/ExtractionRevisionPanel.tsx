import { useEffect, useMemo, useRef, useState } from 'react'
import { RefreshCw, RotateCcw, Save, X } from 'lucide-react'
import {
  ResourceDrawer,
  ResourceFeedback,
  ResourcePagination,
} from '../../components/workspace/ResourceWorkspace.tsx'
import {
  createIdempotencyKey,
  extractionChangeGroupLabels,
  extractionSourceLabels,
  formatExtractionDiffValue,
  getExtractionDiff,
  getExtractionPathLabel,
  hasExtractionDiffChanges,
  getScalarChanges,
  getSkillChanges,
} from './extractionDiff.ts'
import {
  getCurrentExtraction,
  getExtractionRevision,
  getExtractionRevisions,
  restoreExtractionRevision,
  updateCurrentExtraction,
  type ExtractionDiff,
  type ExtractionMutationData,
  type ExtractionPayload,
  type ExtractionRevisionData,
  type ExtractionRevisionMetadata,
  type ExtractionRevisionPage,
  type ExtractionRevisionSource,
  type ExtractionSkill,
  type ExtractionSkillUpdate,
} from './extractionApi.ts'
import {
  getExtractionErrorMessage,
  getExtractionMutationErrorKind,
} from './extractionErrors.ts'
import './ExtractionRevisionPanel.css'

type ExtractionRevisionPanelProps = {
  jobId: string
  canEdit?: boolean
  onChanged?: (current: ExtractionRevisionData) => void
}

type CurrentState =
  | { status: 'loading' }
  | { status: 'success'; data: ExtractionRevisionData }
  | { status: 'error'; message: string }

type RevisionsState =
  | { status: 'loading' }
  | { status: 'success'; data: ExtractionRevisionPage }
  | { status: 'error'; message: string }

type SelectedRevisionState =
  | { status: 'idle' }
  | { status: 'loading'; revisionNo: number }
  | { status: 'success'; data: ExtractionRevisionData }
  | { status: 'error'; revisionNo: number; message: string }

type RestoreTarget = ExtractionRevisionData

const PAGE_SIZE = 20

const sourceOrder: ExtractionRevisionSource[] = [
  'ai',
  'human',
  'import',
  'restore',
]

function formatDateTime(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat('zh-CN', {
        dateStyle: 'medium',
        timeStyle: 'short',
      }).format(date)
}

function isPayload(value: unknown): value is ExtractionPayload {
  if (!value || typeof value !== 'object') return false
  const candidate = value as Partial<ExtractionPayload>
  return (
    typeof candidate.title === 'string' &&
    typeof candidate.field === 'string' &&
    typeof candidate.level === 'string' &&
    Boolean(candidate.definition && typeof candidate.definition === 'object') &&
    Array.isArray(candidate.responsibilities) &&
    Array.isArray(candidate.application_scenarios) &&
    Array.isArray(candidate.skills) &&
    typeof candidate.overall_confidence === 'number' &&
    Array.isArray(candidate.warnings)
  )
}

function clonePayload(payload: ExtractionPayload): string {
  return JSON.stringify(payload, null, 2)
}

function RevisionSourceBadge({ source }: { source: ExtractionRevisionSource }) {
  return (
    <span className={`extraction-revision__source extraction-revision__source--${source}`}>
      {extractionSourceLabels[source]}
    </span>
  )
}

function RevisionMetadata({
  revision,
  compact = false,
}: {
  revision: ExtractionRevisionMetadata
  compact?: boolean
}) {
  return (
    <div className={`extraction-revision__metadata${compact ? ' is-compact' : ''}`}>
      <div>
        <strong>Revision #{revision.revision_no}</strong>
        <RevisionSourceBadge source={revision.source} />
      </div>
      <span>{formatDateTime(revision.created_at)}</span>
      <span>操作者：{revision.created_by ?? '—'}</span>
      <span>原因：{revision.change_reason ?? '—'}</span>
      {revision.run_id && <span>Run：{revision.run_id}</span>}
    </div>
  )
}

function SkillSummary({
  name,
  required,
  weight,
  confidence,
  evidenceIds,
}: {
  name: string
  required: boolean
  weight: number
  confidence: number
  evidenceIds: string[]
}) {
  return (
    <div className="extraction-revision__skill-summary">
      <div>
        <strong>{name}</strong>
        <span>{required ? '必备技能' : '加分技能'}</span>
      </div>
      <span>
        权重 {Math.round(weight * 100)}% · 置信度 {Math.round(confidence * 100)}% ·{' '}
        证据 {evidenceIds.length} 条
      </span>
    </div>
  )
}

function ScalarChanges({ changes }: { changes: ReturnType<typeof getScalarChanges> }) {
  if (changes.length === 0) return null

  return (
    <section className="extraction-revision__diff-group" aria-labelledby="extraction-scalar-diff-heading">
      <h4 id="extraction-scalar-diff-heading">结构化字段变更</h4>
      <ul>
        {changes.map((change, index) => (
          <li key={`${change.path}-${index}`}>
            <strong>{getExtractionPathLabel(change.path)}</strong>
            <span className="extraction-revision__change-values">
              <code>{formatExtractionDiffValue(change.before)}</code>
              <span aria-hidden="true">→</span>
              <code>{formatExtractionDiffValue(change.after)}</code>
            </span>
          </li>
        ))}
      </ul>
    </section>
  )
}

function SkillChanges({ diff }: { diff: ExtractionDiff | null }) {
  const skills = getSkillChanges(diff)
  const groups: Array<
    | { key: 'added' | 'removed'; items: ExtractionSkill[] }
    | { key: 'updated'; items: ExtractionSkillUpdate[] }
  > = [
    { key: 'added', items: skills.added },
    { key: 'removed', items: skills.removed },
    { key: 'updated', items: skills.updated },
  ]

  return (
    <>
      {groups.map(({ key, items }) => (
        <section
          className={`extraction-revision__diff-group extraction-revision__diff-group--${key}`}
          key={key}
          aria-labelledby={`extraction-${key}-skills-heading`}
        >
          <h4 id={`extraction-${key}-skills-heading`}>
            {extractionChangeGroupLabels[key]}
            <span>{items.length}</span>
          </h4>
          {items.length === 0 ? (
            <p className="extraction-revision__muted">本版本没有{extractionChangeGroupLabels[key]}。</p>
          ) : key === 'updated' ? (
            <ul>
              {items.map((skill) => (
                <li key={skill.skill_id}>
                  <strong>{skill.skill_id}</strong>
                  <ul className="extraction-revision__nested-changes">
                    {skill.changes.map((change, index) => (
                      <li key={`${change.path}-${index}`}>
                        <span>{getExtractionPathLabel(change.path)}</span>
                        <span className="extraction-revision__change-values">
                          <code>{formatExtractionDiffValue(change.before)}</code>
                          <span aria-hidden="true">→</span>
                          <code>{formatExtractionDiffValue(change.after)}</code>
                        </span>
                      </li>
                    ))}
                  </ul>
                </li>
              ))}
            </ul>
          ) : (
            <ul>
              {items.map((skill) => (
                <li key={skill.skill_id}>
                  <SkillSummary
                    name={skill.name}
                    required={skill.required}
                    weight={skill.weight}
                    confidence={skill.confidence}
                    evidenceIds={skill.evidence_ids}
                  />
                </li>
              ))}
            </ul>
          )}
        </section>
      ))}
    </>
  )
}

function DiffContent({ revision }: { revision: ExtractionRevisionData }) {
  const diff = getExtractionDiff(revision)
  const scalarChanges = getScalarChanges(diff)
  const hasChanges = hasExtractionDiffChanges(diff)

  return (
    <section className="extraction-revision__diff" aria-labelledby="extraction-diff-heading">
      <div className="extraction-revision__section-heading">
        <div>
          <span className="rw-eyebrow">Revision diff</span>
          <h3 id="extraction-diff-heading">能力变更</h3>
        </div>
        <span className="extraction-revision__diff-version">
          {diff?.version ? `Diff ${diff.version}` : '首个版本'}
        </span>
      </div>
      <p className="extraction-revision__diff-summary">
        {revision.diff_summary || '后端未提供该版本的变更摘要。'}
      </p>
      {!diff ? (
        <p className="extraction-revision__muted">该版本没有可展示的结构化变更。</p>
      ) : (
        <>
          <div className="extraction-revision__diff-groups">
            <SkillChanges diff={diff} />
            <ScalarChanges changes={scalarChanges} />
          </div>
          {!hasChanges && (
            <p className="extraction-revision__muted">该版本没有可展示的结构化变更。</p>
          )}
        </>
      )}
    </section>
  )
}

function CurrentSnapshot({ revision }: { revision: ExtractionRevisionData }) {
  const { payload } = revision
  const requiredSkills = payload.skills.filter((skill) => skill.required)
  const preferredSkills = payload.skills.filter((skill) => !skill.required)

  return (
    <section className="extraction-revision__snapshot" aria-labelledby="extraction-snapshot-heading">
      <div className="extraction-revision__section-heading">
        <div>
          <span className="rw-eyebrow">Current snapshot</span>
          <h3 id="extraction-snapshot-heading">当前生效抽取</h3>
        </div>
        <strong>{Math.round(payload.overall_confidence * 100)}%</strong>
      </div>
      <dl className="extraction-revision__snapshot-meta">
        <div><dt>岗位名称</dt><dd>{payload.title}</dd></div>
        <div><dt>领域</dt><dd><code>{payload.field}</code></dd></div>
        <div><dt>等级</dt><dd>{payload.level}</dd></div>
        <div><dt>岗位职责</dt><dd>{payload.responsibilities.length} 项</dd></div>
        <div><dt>应用场景</dt><dd>{payload.application_scenarios.length} 项</dd></div>
        <div><dt>能力项</dt><dd>{requiredSkills.length} 必备 · {preferredSkills.length} 加分</dd></div>
      </dl>
      {payload.warnings.length > 0 && (
        <p className="extraction-revision__warnings">警告：{payload.warnings.join('；')}</p>
      )}
    </section>
  )
}

export function ExtractionRevisionPanel({
  jobId,
  canEdit = false,
  onChanged,
}: ExtractionRevisionPanelProps) {
  const [currentState, setCurrentState] = useState<CurrentState>({ status: 'loading' })
  const [revisionsState, setRevisionsState] = useState<RevisionsState>({ status: 'loading' })
  const [selectedRevisionState, setSelectedRevisionState] = useState<SelectedRevisionState>({ status: 'idle' })
  const [currentLoadedJobId, setCurrentLoadedJobId] = useState<string | null>(null)
  const [page, setPage] = useState(1)
  const [requestVersion, setRequestVersion] = useState(0)
  const [isEditing, setIsEditing] = useState(false)
  const [editorText, setEditorText] = useState('')
  const [reason, setReason] = useState('')
  const [feedback, setFeedback] = useState<string | null>(null)
  const [feedbackTone, setFeedbackTone] = useState<'success' | 'notice'>('success')
  const [mutationError, setMutationError] = useState<string | null>(null)
  const [mutationErrorKind, setMutationErrorKind] = useState<'refresh' | 'retry' | 'other' | null>(null)
  const [restoreTarget, setRestoreTarget] = useState<RestoreTarget | null>(null)
  const [restoreReason, setRestoreReason] = useState('')
  const updateControllerRef = useRef<AbortController | null>(null)
  const restoreControllerRef = useRef<AbortController | null>(null)
  const updateIdempotencyKeyRef = useRef<string | null>(null)
  const restoreIdempotencyKeyRef = useRef<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()

    void getCurrentExtraction(jobId, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setCurrentLoadedJobId(jobId)
          setCurrentState({ status: 'success', data })
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setCurrentState({ status: 'error', message: getExtractionErrorMessage(error) })
      })

    return () => controller.abort()
  }, [jobId, requestVersion])

  useEffect(() => {
    const controller = new AbortController()

    void getExtractionRevisions(jobId, page, PAGE_SIZE, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setRevisionsState({ status: 'success', data })
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setRevisionsState({ status: 'error', message: getExtractionErrorMessage(error) })
      })

    return () => controller.abort()
  }, [jobId, page, requestVersion])

  useEffect(() => {
    return () => {
      updateControllerRef.current?.abort()
      restoreControllerRef.current?.abort()
    }
  }, [])

  useEffect(() => {
    if (selectedRevisionState.status !== 'loading') return

    const controller = new AbortController()
    const revisionNo = selectedRevisionState.revisionNo

    void getExtractionRevision(jobId, revisionNo, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setSelectedRevisionState({ status: 'success', data })
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setSelectedRevisionState({ status: 'error', revisionNo, message: getExtractionErrorMessage(error) })
        }
      })

    return () => controller.abort()
  }, [jobId, selectedRevisionState, requestVersion])

  const currentRevision = currentState.status === 'success' && currentLoadedJobId === jobId ? currentState.data : null
  const selectedRevision = selectedRevisionState.status === 'success' ? selectedRevisionState.data : null
  const sourceLegend = useMemo(() => sourceOrder.map((source) => ({ source, label: extractionSourceLabels[source] })), [])

  function refresh() {
    updateControllerRef.current?.abort()
    restoreControllerRef.current?.abort()
    updateIdempotencyKeyRef.current = null
    restoreIdempotencyKeyRef.current = null
    setIsEditing(false)
    setRestoreTarget(null)
    setRestoreReason('')
    setSelectedRevisionState({ status: 'idle' })
    setFeedback(null)
    setFeedbackTone('success')
    setMutationError(null)
    setMutationErrorKind(null)
    setCurrentState({ status: 'loading' })
    setRevisionsState({ status: 'loading' })
    setRequestVersion((version) => version + 1)
  }

  function openRevision(revisionNo: number) {
    setSelectedRevisionState({ status: 'loading', revisionNo })
    setFeedback(null)
    setFeedbackTone('success')
    setMutationError(null)
    setMutationErrorKind(null)
  }

  function beginEdit() {
    if (!currentRevision) return
    setEditorText(clonePayload(currentRevision.payload))
    setReason('')
    setFeedback(null)
    setFeedbackTone('success')
    setMutationError(null)
    setMutationErrorKind(null)
    updateIdempotencyKeyRef.current = null
    setIsEditing(true)
  }

  function cancelEdit() {
    updateControllerRef.current?.abort()
    updateIdempotencyKeyRef.current = null
    setIsEditing(false)
    setMutationError(null)
    setMutationErrorKind(null)
  }

  async function submitEdit() {
    if (!currentRevision) return
    const normalizedReason = reason.trim()

    if (!normalizedReason) {
      setMutationError('请填写本次人工优化原因。')
      setMutationErrorKind('other')
      return
    }

    let payload: ExtractionPayload
    try {
      const parsed: unknown = JSON.parse(editorText)
      if (!isPayload(parsed)) throw new Error('快照缺少后端要求的字段')
      payload = parsed
    } catch (error) {
      setMutationError(error instanceof Error ? `抽取快照 JSON 无效：${error.message}` : '抽取快照 JSON 无效')
      setMutationErrorKind('other')
      return
    }

    const controller = new AbortController()
    updateControllerRef.current = controller
    const idempotencyKey = updateIdempotencyKeyRef.current ?? createIdempotencyKey()
    updateIdempotencyKeyRef.current = idempotencyKey
    setMutationError(null)
    setMutationErrorKind(null)
    setFeedback(null)

    try {
      const result = await updateCurrentExtraction(
        jobId,
        { payload, reason: normalizedReason },
        {
          revisionNo: currentRevision.revision_no,
          idempotencyKey,
          signal: controller.signal,
        },
      )
      if (controller.signal.aborted) return
      handleMutationResult(result, '人工优化')
      setIsEditing(false)
      updateIdempotencyKeyRef.current = null
    } catch (error: unknown) {
      if (controller.signal.aborted) return
      setMutationError(getExtractionErrorMessage(error))
      setMutationErrorKind(getExtractionMutationErrorKind(error))
    } finally {
      if (updateControllerRef.current === controller) updateControllerRef.current = null
    }
  }

  function handleMutationResult(result: ExtractionMutationData, action: string) {
    setCurrentState({ status: 'success', data: result.current })
    setSelectedRevisionState({ status: 'idle' })
    setPage(1)
    setRequestVersion((version) => version + 1)
    onChanged?.(result.current)
    if (result.changed && result.revision) {
      setFeedbackTone('success')
      setFeedback(`${action}已创建 Revision #${result.revision.revision_no}，当前版本已生效。`)
    } else {
      setFeedbackTone('notice')
      setFeedback(`${action}内容与当前版本一致，未创建新版本。`)
    }
  }

  function requestRestore(revision: ExtractionRevisionData) {
    if (!currentRevision || revision.revision_no === currentRevision.revision_no) return
    setRestoreTarget(revision)
    setRestoreReason('')
    setMutationError(null)
    setMutationErrorKind(null)
    restoreIdempotencyKeyRef.current = null
  }

  function closeRestore() {
    restoreControllerRef.current?.abort()
    restoreIdempotencyKeyRef.current = null
    setRestoreTarget(null)
    setRestoreReason('')
  }

  async function confirmRestore() {
    if (!currentRevision || !restoreTarget) return
    const controller = new AbortController()
    restoreControllerRef.current = controller
    const idempotencyKey = restoreIdempotencyKeyRef.current ?? createIdempotencyKey()
    restoreIdempotencyKeyRef.current = idempotencyKey
    setMutationError(null)
    setMutationErrorKind(null)

    try {
      const result = await restoreExtractionRevision(
        jobId,
        restoreTarget.revision_no,
        restoreReason.trim() ? { reason: restoreReason.trim() } : undefined,
        {
          revisionNo: currentRevision.revision_no,
          idempotencyKey,
          signal: controller.signal,
        },
      )
      if (controller.signal.aborted) return
      closeRestore()
      handleMutationResult(result, `恢复 Revision #${restoreTarget.revision_no}`)
      restoreIdempotencyKeyRef.current = null
    } catch (error: unknown) {
      if (controller.signal.aborted) return
      setMutationError(getExtractionErrorMessage(error))
      setMutationErrorKind(getExtractionMutationErrorKind(error))
    } finally {
      if (restoreControllerRef.current === controller) restoreControllerRef.current = null
    }
  }

  const listError = revisionsState.status === 'error' ? revisionsState.message : null

  return (
    <section className="extraction-revision-panel" aria-labelledby="extraction-revision-heading">
      <header className="extraction-revision__header">
        <div>
          <span className="rw-eyebrow">Versioned extraction</span>
          <h3 id="extraction-revision-heading">抽取版本与能力变更</h3>
          <p>每次人工优化和恢复都会创建可审计的新 Revision，不覆盖历史快照。</p>
        </div>
        <div className="extraction-revision__header-actions">
          <button className="rw-button rw-button--quiet" type="button" onClick={refresh}>
            <RefreshCw size={15} aria-hidden="true" />刷新版本
          </button>
          {canEdit && currentRevision && !isEditing && (
            <button className="rw-button rw-button--primary" type="button" onClick={beginEdit}>
              <Save size={15} aria-hidden="true" />人工优化当前抽取
            </button>
          )}
        </div>
      </header>

      <div className="extraction-revision__legend" aria-label="版本来源说明">
        {sourceLegend.map(({ source, label }) => <span key={source}><RevisionSourceBadge source={source} />{label}</span>)}
      </div>

      {feedback && (
        <ResourceFeedback tone={feedbackTone} title="抽取版本结果">
          {feedback}
        </ResourceFeedback>
      )}

      {currentState.status === 'loading' && (
        <ResourceFeedback tone="loading">正在读取当前抽取版本……</ResourceFeedback>
      )}
      {currentState.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title="当前抽取版本不可用"
          action={<button className="rw-button" type="button" onClick={refresh}><RefreshCw size={15} aria-hidden="true" />重新加载</button>}
        >
          {currentState.message}
        </ResourceFeedback>
      )}

      {currentRevision && (
        <>
          <RevisionMetadata revision={currentRevision} />
          {isEditing ? (
            <section className="extraction-revision__editor" aria-labelledby="extraction-editor-heading">
              <div className="extraction-revision__section-heading">
                <div><span className="rw-eyebrow">Human decision</span><h3 id="extraction-editor-heading">编辑当前抽取快照</h3></div>
                <button className="rw-button rw-button--quiet" type="button" onClick={cancelEdit}><X size={15} aria-hidden="true" />取消编辑</button>
              </div>
              <p className="extraction-revision__editor-note">完整快照会原样提交给真实后端；请保留每个能力项的 evidence_ids、confidence 与 required 信息。</p>
              {mutationError && (
                <ResourceFeedback
                  tone="error"
                  title="人工优化未提交"
                  action={mutationErrorKind === 'refresh' || mutationErrorKind === 'retry' ? <button className="rw-button" type="button" onClick={refresh}><RefreshCw size={15} aria-hidden="true" />刷新最新版本</button> : undefined}
                >
                  {mutationError}
                </ResourceFeedback>
              )}
              <label className="extraction-revision__field">
                <span>抽取快照 JSON</span>
                <textarea aria-label="抽取快照 JSON" value={editorText} onChange={(event) => { setEditorText(event.target.value); updateIdempotencyKeyRef.current = null }} rows={18} spellCheck={false} />
              </label>
              <label className="extraction-revision__field">
                <span>人工优化原因 <em>必填</em></span>
                <input aria-label="人工优化原因" value={reason} onChange={(event) => { setReason(event.target.value); updateIdempotencyKeyRef.current = null }} required />
              </label>
              <footer className="extraction-revision__form-actions">
                <button className="rw-button" type="button" onClick={cancelEdit}>取消</button>
                <button className="rw-button rw-button--primary" type="button" onClick={() => { void submitEdit() }}><Save size={15} aria-hidden="true" />保存新版本</button>
              </footer>
            </section>
          ) : (
            <CurrentSnapshot revision={currentRevision} />
          )}

          {currentRevision && !selectedRevision && !isEditing && <DiffContent revision={currentRevision} />}
        </>
      )}

      <section className="extraction-revision__timeline" aria-labelledby="extraction-timeline-heading">
        <div className="extraction-revision__section-heading">
          <div><span className="rw-eyebrow">Audit trail</span><h3 id="extraction-timeline-heading">版本时间线</h3></div>
          {revisionsState.status === 'success' && <span>{revisionsState.data.total} 个版本</span>}
        </div>
        {revisionsState.status === 'loading' && <ResourceFeedback tone="loading">正在读取 Revision 历史……</ResourceFeedback>}
        {listError && <ResourceFeedback tone="error" title="Revision 历史不可用" action={<button className="rw-button" type="button" onClick={refresh}>重新加载</button>}>{listError}</ResourceFeedback>}
        {revisionsState.status === 'success' && revisionsState.data.items.length === 0 && <p className="extraction-revision__muted">暂时没有抽取版本。</p>}
        {revisionsState.status === 'success' && revisionsState.data.items.length > 0 && (
          <ol className="extraction-revision__timeline-list">
            {revisionsState.data.items.map((revision) => {
              const isCurrent = currentRevision?.revision_no === revision.revision_no
              const isSelected = selectedRevision?.revision_no === revision.revision_no
              return (
                <li className={isCurrent ? 'is-current' : ''} key={revision.revision_id}>
                  <button className={`extraction-revision__timeline-item${isSelected ? ' is-selected' : ''}`} type="button" onClick={() => openRevision(revision.revision_no)} aria-pressed={isSelected}>
                    <span className="extraction-revision__timeline-dot" aria-hidden="true" />
                    <span className="extraction-revision__timeline-content">
                      <RevisionMetadata revision={revision} compact />
                      <span className="extraction-revision__timeline-summary">{revision.diff_summary || '无变更摘要'}</span>
                      {isCurrent && <span className="extraction-revision__current-label">当前生效</span>}
                    </span>
                  </button>
                </li>
              )
            })}
          </ol>
        )}
        {selectedRevisionState.status === 'loading' && <ResourceFeedback tone="loading">正在读取指定 Revision……</ResourceFeedback>}
        {selectedRevisionState.status === 'error' && <ResourceFeedback tone="error" title={`Revision #${selectedRevisionState.revisionNo} 不可用`}>{selectedRevisionState.message}</ResourceFeedback>}
        {selectedRevision && (
          <div className="extraction-revision__selected-detail">
            <RevisionMetadata revision={selectedRevision} />
            <DiffContent revision={selectedRevision} />
            {canEdit && currentRevision && selectedRevision.revision_no !== currentRevision.revision_no && (
              <button className="rw-button" type="button" onClick={() => requestRestore(selectedRevision)}><RotateCcw size={15} aria-hidden="true" />恢复到 Revision #{selectedRevision.revision_no}</button>
            )}
          </div>
        )}
        {revisionsState.status === 'success' && (revisionsState.data.page > 1 || revisionsState.data.has_next) && (
          <ResourcePagination
            page={revisionsState.data.page}
            total={revisionsState.data.total}
            hasNext={revisionsState.data.has_next}
            label="抽取版本分页"
            onPrevious={() => {
              setRevisionsState({ status: 'loading' })
              setPage((value) => Math.max(1, value - 1))
            }}
            onNext={() => {
              setRevisionsState({ status: 'loading' })
              setPage((value) => value + 1)
            }}
          />
        )}
      </section>

      {restoreTarget && (
        <ResourceDrawer
          className="extraction-revision__confirm-drawer"
          eyebrow="确认版本恢复"
          title={`恢复到 Revision #${restoreTarget.revision_no}`}
          labelledBy="extraction-restore-heading"
          description="恢复会创建一个新的 restore Revision，并立即替换当前生效抽取。历史版本不会被删除。"
          onClose={closeRestore}
        >
          <div className="extraction-revision__restore-confirm">
            <RevisionMetadata revision={restoreTarget} />
            <blockquote>{restoreTarget.diff_summary || '后端未提供该版本的变更摘要。'}</blockquote>
            {mutationError && <ResourceFeedback tone="error" title="恢复未提交" action={mutationErrorKind === 'refresh' || mutationErrorKind === 'retry' ? <button className="rw-button" type="button" onClick={refresh}>刷新最新版本</button> : undefined}>{mutationError}</ResourceFeedback>}
            <label className="extraction-revision__field"><span>恢复原因 <em>选填</em></span><input value={restoreReason} onChange={(event) => { setRestoreReason(event.target.value); restoreIdempotencyKeyRef.current = null }} placeholder="例如：回退到评审通过的岗位能力版本" /></label>
            <footer className="extraction-revision__form-actions"><button className="rw-button" type="button" onClick={closeRestore}><X size={15} aria-hidden="true" />取消</button><button className="rw-button rw-button--primary" type="button" onClick={() => { void confirmRestore() }}><RotateCcw size={15} aria-hidden="true" />确认恢复</button></footer>
          </div>
        </ResourceDrawer>
      )}
    </section>
  )
}
