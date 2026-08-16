import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { CheckCheck, RefreshCw, ScanSearch } from 'lucide-react'
import { ApiRequestError } from '../../api/client'
import {
  ResourceDrawer,
  ResourceEmpty,
  ResourceFeedback,
  ResourcePageHeader,
  ResourcePagination,
} from '../../components/workspace/ResourceWorkspace'
import {
  getSkillCategoryLabel,
  skillCategoryOrder,
} from '../skills/skillPresentation'
import {
  approveResumeSkillCandidate,
  getResumeSkillCandidates,
  rejectResumeSkillCandidate,
} from './api'
import {
  buildApproveFormDefaults,
  formatConfidence,
  getResumeSkillReviewStatusClassName,
  getResumeSkillReviewStatusLabel,
  isResumeSkillCandidateActionable,
  resumeSkillReviewStatusOrder,
  validateApproveForm,
  validateRejectForm,
  type ApproveFormValues,
} from './reviewLogic'
import type {
  ResumeSkillCandidatePage,
  ResumeSkillReviewCandidate,
  ResumeSkillReviewStatus,
} from './types'
import './ResumeSkillReviewPage.css'

type ListState =
  | { status: 'loading' }
  | { status: 'success'; data: ResumeSkillCandidatePage }
  | { status: 'error'; message: string }

type DecisionState =
  | { status: 'idle' }
  | { status: 'submitting' }
  | { status: 'error'; message: string }

type Editor =
  | { mode: 'approve'; candidate: ResumeSkillReviewCandidate }
  | { mode: 'reject'; candidate: ResumeSkillReviewCandidate }

const pageSize = 20

function getErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    if (error.status === 403) {
      return '当前角色没有技能复核权限，请联系工作区管理员。'
    }
    if (error.status === 404) {
      return '该候选技能已不存在，可能已被其他复核人处理。'
    }
    if (error.status === 409) {
      return `${error.message}（该候选可能已被处理，请刷新后重试）`
    }
    return `${error.message}（${error.code}）`
  }

  if (error instanceof TypeError) {
    return '无法连接技能复核服务，请确认后端服务已启动'
  }

  if (error instanceof Error) {
    return error.message
  }

  return '发生未知错误'
}

export type ResumeSkillReviewPageProps = {
  /** Mirrors the server's catalog.review guard on approve and reject. */
  canReview?: boolean
}

export function ResumeSkillReviewPage({
  canReview = true,
}: ResumeSkillReviewPageProps = {}) {
  const [statusFilter, setStatusFilter] = useState<ResumeSkillReviewStatus | ''>(
    'pending',
  )
  const [page, setPage] = useState(1)
  const [requestVersion, setRequestVersion] = useState(0)
  const [state, setState] = useState<ListState>({ status: 'loading' })
  const [editor, setEditor] = useState<Editor | null>(null)
  const [decision, setDecision] = useState<DecisionState>({ status: 'idle' })
  const [feedback, setFeedback] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()

    void getResumeSkillCandidates({
      page,
      pageSize,
      status: statusFilter || undefined,
      signal: controller.signal,
    })
      .then((data) => {
        if (controller.signal.aborted) return
        setState({ status: 'success', data })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setState({ status: 'error', message: getErrorMessage(error) })
      })

    return () => controller.abort()
  }, [page, requestVersion, statusFilter])

  // The fetch effect never sets state synchronously; every entry point that
  // triggers a refetch shows the loading state itself.
  const reload = useCallback(() => {
    setState({ status: 'loading' })
    setRequestVersion((version) => version + 1)
  }, [])

  const applyStatusFilter = useCallback(
    (next: ResumeSkillReviewStatus | '') => {
      setState({ status: 'loading' })
      setStatusFilter(next)
      setPage(1)
    },
    [],
  )

  const goToPage = useCallback((next: number) => {
    setState({ status: 'loading' })
    setPage(next)
  }, [])

  function closeEditor() {
    setEditor(null)
    setDecision({ status: 'idle' })
  }

  async function submitApprove(
    candidate: ResumeSkillReviewCandidate,
    values: ApproveFormValues,
  ) {
    const validated = validateApproveForm(values)
    if (!validated.ok) return validated.errors

    setDecision({ status: 'submitting' })
    try {
      const result = await approveResumeSkillCandidate(
        candidate.candidate_id,
        validated.value,
      )
      setFeedback(
        `候选技能「${candidate.proposed_name}」已通过，规范技能 ${result.approved_resume_skill_id ?? result.candidate_id} 已入库。`,
      )
      closeEditor()
      reload()
    } catch (error) {
      setDecision({ status: 'error', message: getErrorMessage(error) })
    }
    return null
  }

  async function submitReject(
    candidate: ResumeSkillReviewCandidate,
    note: string,
  ) {
    const validated = validateRejectForm(note)
    if (!validated.ok) return validated.errors

    setDecision({ status: 'submitting' })
    try {
      await rejectResumeSkillCandidate(candidate.candidate_id, validated.value)
      setFeedback(`候选技能「${candidate.proposed_name}」已驳回。`)
      closeEditor()
      reload()
    } catch (error) {
      setDecision({ status: 'error', message: getErrorMessage(error) })
    }
    return null
  }

  const items = state.status === 'success' ? state.data.items : []

  return (
    <section className="rw-page" aria-labelledby="resume-skill-review-title">
      <ResourcePageHeader
        icon={ScanSearch}
        headingId="resume-skill-review-title"
        eyebrow="简历解析 / 技能复核"
        title="简历技能复核"
        description="简历解析选择人工复核时产生的候选技能在这里裁决；通过后写入规范技能库，驳回需要说明理由。"
        actions={
          <button className="rw-button" type="button" onClick={reload}>
            <RefreshCw size={15} aria-hidden="true" />刷新
          </button>
        }
      />

      {!canReview && (
        <ResourceFeedback tone="notice" title="只读视图">
          当前角色可以查看候选技能，但只有所有者、管理员和审核员可以通过或驳回。
        </ResourceFeedback>
      )}

      {feedback && (
        <ResourceFeedback
          tone="success"
          title="复核已提交"
          action={
            <button
              className="rw-button rw-button--quiet"
              type="button"
              onClick={() => setFeedback(null)}
            >
              关闭
            </button>
          }
        >
          {feedback}
        </ResourceFeedback>
      )}

      <div className="resume-skill-review__filters" role="group" aria-label="按复核状态筛选">
        <button
          type="button"
          className={statusFilter === '' ? 'is-active' : ''}
          onClick={() => applyStatusFilter('')}
        >
          全部
        </button>
        {resumeSkillReviewStatusOrder.map((status) => (
          <button
            key={status}
            type="button"
            className={statusFilter === status ? 'is-active' : ''}
            onClick={() => applyStatusFilter(status)}
          >
            {getResumeSkillReviewStatusLabel(status)}
          </button>
        ))}
      </div>

      {state.status === 'loading' && (
        <ResourceFeedback tone="loading">正在读取候选技能……</ResourceFeedback>
      )}

      {state.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title="候选技能不可用"
          action={
            <button className="rw-button" type="button" onClick={reload}>
              <RefreshCw size={15} aria-hidden="true" />重新加载
            </button>
          }
        >
          {state.message}
        </ResourceFeedback>
      )}

      {state.status === 'success' && (
        items.length === 0 ? (
          <ResourceEmpty
            title={statusFilter === 'pending' ? '没有待复核的候选技能' : '当前筛选没有候选技能'}
            description="上传简历时选择「人工复核」，解析出的新技能会进入这里等待裁决。"
          />
        ) : (
          <>
            <ul className="resume-skill-review__list">
              {items.map((candidate) => {
                const actionable = canReview && isResumeSkillCandidateActionable(candidate)
                return (
                  <li key={candidate.candidate_id} className="resume-skill-review__item">
                    <div className="resume-skill-review__item-head">
                      <div>
                        <h3>{candidate.proposed_name}</h3>
                        <p className="resume-skill-review__meta">
                          <code>{candidate.normalized_name}</code>
                          <span>
                            {candidate.proposed_category
                              ? getSkillCategoryLabel(candidate.proposed_category)
                              : '未提出分类'}
                          </span>
                          <span>置信度 {formatConfidence(candidate.confidence)}</span>
                          <span>出现 {candidate.occurrence_count} 次</span>
                        </p>
                      </div>
                      <span
                        className={`resume-skill-review__status resume-skill-review__status--${getResumeSkillReviewStatusClassName(candidate.status)}`}
                      >
                        {getResumeSkillReviewStatusLabel(candidate.status)}
                      </span>
                    </div>

                    {candidate.evidence_examples.length > 0 && (
                      <details className="resume-skill-review__evidence">
                        <summary>
                          证据片段（{candidate.evidence_examples.length}）
                        </summary>
                        <ul>
                          {candidate.evidence_examples.map((evidence, index) => (
                            <li key={`${evidence.resume_id}-${evidence.parse_run_id}-${index}`}>
                              <p>{evidence.evidence_text}</p>
                              <small>
                                简历 <code>{evidence.resume_id}</code> · 解析
                                <code>{evidence.parse_run_id}</code> · 置信度
                                {formatConfidence(evidence.confidence)}
                              </small>
                            </li>
                          ))}
                        </ul>
                      </details>
                    )}

                    {candidate.status !== 'pending' && candidate.review_note && (
                      <p className="resume-skill-review__note">
                        复核说明：{candidate.review_note}
                      </p>
                    )}

                    {actionable && (
                      <div className="resume-skill-review__actions">
                        <button
                          className="rw-button rw-button--primary"
                          type="button"
                          onClick={() => {
                            setFeedback(null)
                            setDecision({ status: 'idle' })
                            setEditor({ mode: 'approve', candidate })
                          }}
                        >
                          <CheckCheck size={15} aria-hidden="true" />通过并入库
                        </button>
                        <button
                          className="rw-button"
                          type="button"
                          onClick={() => {
                            setFeedback(null)
                            setDecision({ status: 'idle' })
                            setEditor({ mode: 'reject', candidate })
                          }}
                        >
                          驳回
                        </button>
                      </div>
                    )}
                  </li>
                )
              })}
            </ul>

            <ResourcePagination
              label="候选技能分页"
              page={state.data.page}
              total={state.data.total}
              hasNext={state.data.has_next}
              onPrevious={() => goToPage(Math.max(1, state.data.page - 1))}
              onNext={() => goToPage(state.data.page + 1)}
            />
          </>
        )
      )}

      {editor?.mode === 'approve' && (
        <ApproveCandidateDrawer
          candidate={editor.candidate}
          decision={decision}
          onClose={closeEditor}
          onSubmit={(values) => submitApprove(editor.candidate, values)}
        />
      )}

      {editor?.mode === 'reject' && (
        <RejectCandidateDrawer
          candidate={editor.candidate}
          decision={decision}
          onClose={closeEditor}
          onSubmit={(note) => submitReject(editor.candidate, note)}
        />
      )}
    </section>
  )
}

type ApproveDrawerProps = {
  candidate: ResumeSkillReviewCandidate
  decision: DecisionState
  onClose: () => void
  onSubmit: (
    values: ApproveFormValues,
  ) => Promise<Record<string, string> | null>
}

function ApproveCandidateDrawer({
  candidate,
  decision,
  onClose,
  onSubmit,
}: ApproveDrawerProps) {
  const [values, setValues] = useState<ApproveFormValues>(() =>
    buildApproveFormDefaults(candidate),
  )
  const [errors, setErrors] = useState<Record<string, string>>({})
  const isSubmitting = decision.status === 'submitting'

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (isSubmitting) return
    const nextErrors = await onSubmit(values)
    setErrors(nextErrors ?? {})
  }

  return (
    <ResourceDrawer
      eyebrow="技能复核"
      title="通过并写入规范技能"
      description={`候选「${candidate.proposed_name}」在 ${candidate.occurrence_count} 份简历证据中出现。`}
      onClose={onClose}
    >
      <form className="resume-skill-review__form" onSubmit={handleSubmit} noValidate>
        <label>
          <span>规范技能名称</span>
          <input
            value={values.canonicalName}
            maxLength={200}
            required
            aria-invalid={Boolean(errors.canonicalName)}
            onChange={(event) =>
              setValues((current) => ({
                ...current,
                canonicalName: event.target.value,
              }))
            }
          />
          {errors.canonicalName && <small role="alert">{errors.canonicalName}</small>}
        </label>

        <label>
          <span>技能分类</span>
          <select
            value={values.category}
            required
            aria-invalid={Boolean(errors.category)}
            onChange={(event) =>
              setValues((current) => ({
                ...current,
                category: event.target.value as ApproveFormValues['category'],
              }))
            }
          >
            <option value="">请选择分类</option>
            {skillCategoryOrder.map((category) => (
              <option key={category} value={category}>
                {getSkillCategoryLabel(category)}
              </option>
            ))}
          </select>
          {errors.category && <small role="alert">{errors.category}</small>}
        </label>

        <label>
          <span>别名<small>（可选，换行或逗号分隔）</small></span>
          <textarea
            value={values.aliasesText}
            rows={3}
            aria-invalid={Boolean(errors.aliasesText)}
            onChange={(event) =>
              setValues((current) => ({
                ...current,
                aliasesText: event.target.value,
              }))
            }
          />
          {errors.aliasesText && <small role="alert">{errors.aliasesText}</small>}
        </label>

        <label>
          <span>技能说明<small>（可选）</small></span>
          <textarea
            value={values.description}
            rows={3}
            onChange={(event) =>
              setValues((current) => ({
                ...current,
                description: event.target.value,
              }))
            }
          />
        </label>

        <label>
          <span>复核说明<small>（可选，会写入审计）</small></span>
          <input
            value={values.note}
            onChange={(event) =>
              setValues((current) => ({ ...current, note: event.target.value }))
            }
          />
        </label>

        {decision.status === 'error' && (
          <p className="resume-skill-review__form-error" role="alert">
            {decision.message}
          </p>
        )}

        <footer>
          <button type="button" onClick={onClose} disabled={isSubmitting}>
            取消
          </button>
          <button
            className="rw-button rw-button--primary"
            type="submit"
            disabled={isSubmitting}
          >
            {isSubmitting ? '提交中…' : '通过并入库'}
          </button>
        </footer>
      </form>
    </ResourceDrawer>
  )
}

type RejectDrawerProps = {
  candidate: ResumeSkillReviewCandidate
  decision: DecisionState
  onClose: () => void
  onSubmit: (note: string) => Promise<Record<string, string> | null>
}

function RejectCandidateDrawer({
  candidate,
  decision,
  onClose,
  onSubmit,
}: RejectDrawerProps) {
  const [note, setNote] = useState('')
  const [errors, setErrors] = useState<Record<string, string>>({})
  const isSubmitting = decision.status === 'submitting'

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (isSubmitting) return
    const nextErrors = await onSubmit(note)
    setErrors(nextErrors ?? {})
  }

  return (
    <ResourceDrawer
      eyebrow="技能复核"
      title="驳回候选技能"
      description={`候选「${candidate.proposed_name}」不会写入规范技能库。`}
      onClose={onClose}
    >
      <form className="resume-skill-review__form" onSubmit={handleSubmit} noValidate>
        <label>
          <span>驳回理由<small>（必填，会写入审计）</small></span>
          <textarea
            value={note}
            rows={4}
            required
            aria-invalid={Boolean(errors.note)}
            onChange={(event) => setNote(event.target.value)}
          />
          {errors.note && <small role="alert">{errors.note}</small>}
        </label>

        {decision.status === 'error' && (
          <p className="resume-skill-review__form-error" role="alert">
            {decision.message}
          </p>
        )}

        <footer>
          <button type="button" onClick={onClose} disabled={isSubmitting}>
            取消
          </button>
          <button
            className="rw-button rw-button--primary"
            type="submit"
            disabled={isSubmitting}
          >
            {isSubmitting ? '提交中…' : '确认驳回'}
          </button>
        </footer>
      </form>
    </ResourceDrawer>
  )
}
