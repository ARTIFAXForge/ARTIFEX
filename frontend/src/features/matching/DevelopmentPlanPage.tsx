import {
  ArrowUpRight,
  BookOpen,
  CheckCircle2,
  ListChecks,
  RefreshCw,
  Route,
  Target,
  TriangleAlert,
  X,
} from 'lucide-react'
import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from 'react'

import {
  ResourceEmpty,
  ResourceFeedback,
  ResourcePageHeader,
  ResourcePagination,
} from '../../components/workspace/ResourceWorkspace.tsx'
import {
  createLearningPath,
  createRecommendation,
  getLearningPath,
  getMatch,
  getMatchLearningPath,
  getMatchRecommendation,
  getMatches,
  getRecommendation,
} from './api.ts'
import {
  formatDateTime,
  formatGenerationLabel,
  formatScore,
  formatWeeklyHours,
  getMatchingErrorMessage,
  isDerivedResultMissing,
  matchLevelLabels,
  recommendationPriorityLabels,
} from './presentation.ts'
import type {
  LearningPath,
  DevelopmentPlanView,
  MatchDetail,
  MatchPage,
  Recommendation,
  RecommendationPriority,
} from './types.ts'
import './DevelopmentPlanPage.css'

export type DevelopmentPlanPageProps = {
  initialMatchId?: string
  initialRecommendationId?: string
  initialLearningPathId?: string
  initialView?: DevelopmentPlanView
  canAnalyze?: boolean
  onMatchSelected: (matchId: string) => void
  onMatchClosed: () => void
  onViewChange: (view: DevelopmentPlanView) => void
  onArtifactSelected: (view: DevelopmentPlanView, artifactId: string) => void
  onOpenMatch: (matchId: string) => void
  onStartMatching: () => void
}

type ListState =
  | { status: 'loading' }
  | { status: 'success'; data: MatchPage }
  | { status: 'error'; message: string }

type DetailState =
  | { status: 'idle' }
  | { status: 'loading'; matchId: string }
  | { status: 'success'; matchId: string; data: MatchDetail }
  | { status: 'error'; matchId: string; message: string }

type DerivedState<T> =
  | { status: 'idle' }
  | { status: 'loading'; matchId: string }
  | { status: 'absent'; matchId: string }
  | { status: 'success'; matchId: string; data: T }
  | { status: 'error'; matchId: string; message: string }

const recommendationPriorities: RecommendationPriority[] = [
  'high',
  'medium',
  'low',
]

function MatchPlanItem({
  item,
  selected,
  onSelect,
}: {
  item: MatchPage['items'][number]
  selected: boolean
  onSelect: () => void
}) {
  return (
    <li>
      <button
        type="button"
        className="development-plan-record"
        aria-current={selected ? 'page' : undefined}
        onClick={onSelect}
      >
        <span className="development-plan-record__heading">
          <strong>{item.candidate_name || item.resume_id || '人工候选人'}</strong>
          <b>{formatScore(item.overall_score)}</b>
        </span>
        <span className="development-plan-record__job">
          {item.target_job_title || item.target_job_id}
        </span>
        <span className="development-plan-record__meta">
          <span>{matchLevelLabels[item.match_level]}</span>
          <time dateTime={item.created_at}>{formatDateTime(item.created_at)}</time>
        </span>
      </button>
    </li>
  )
}

function EvidenceReferences({ ids }: { ids: string[] }) {
  if (ids.length === 0) return null
  return (
    <div className="development-evidence" aria-label="岗位证据">
      <span>岗位证据</span>
      <div>{ids.map((id) => <code key={id}>{id}</code>)}</div>
    </div>
  )
}

function RecommendationWorkspace({
  matchId,
  state,
  maxItems,
  fieldError,
  actionError,
  readError,
  isReading,
  isCreating,
  onMaxItemsChange,
  onGenerate,
  onReload,
}: {
  matchId: string
  state: DerivedState<Recommendation>
  maxItems: string
  fieldError: string | null
  actionError: string | null
  readError: string | null
  isReading: boolean
  isCreating: boolean
  onMaxItemsChange: (value: string) => void
  onGenerate: (event: FormEvent<HTMLFormElement>) => void
  onReload: () => void
}) {
  const visibleState = 'matchId' in state && state.matchId === matchId
    ? state
    : { status: 'loading' as const, matchId }

  return (
    <section
      id="development-recommendations-panel"
      className="development-workspace"
      aria-busy={visibleState.status === 'loading' || isReading || isCreating}
    >
      <form className="development-generation-form development-generation-form--recommendation" onSubmit={onGenerate}>
        <div>
          <h3>改进建议</h3>
          <p>按能力差距的重要程度生成可执行行动，建议内容不会修改岗位或技能事实。</p>
        </div>
        <label htmlFor="development-recommendation-count">
          <span>建议条数</span>
          <input
            id="development-recommendation-count"
            type="number"
            min="1"
            max="20"
            inputMode="numeric"
            value={maxItems}
            aria-invalid={fieldError ? 'true' : undefined}
            aria-describedby={fieldError ? 'development-recommendation-count-error' : undefined}
            onChange={(event) => onMaxItemsChange(event.target.value)}
          />
        </label>
        <button className="rw-button rw-button--primary" type="submit" disabled={isCreating}>
          <ListChecks size={15} aria-hidden="true" />
          {isCreating
            ? '正在生成'
            : visibleState.status === 'success'
              ? '重新生成建议'
              : '生成建议'}
        </button>
        {fieldError && <p id="development-recommendation-count-error" className="development-form-error" role="alert">{fieldError}</p>}
        {actionError && <p className="development-form-error" role="alert">{actionError}</p>}
      </form>

      {isReading && visibleState.status === 'success' && (
        <p className="development-read-status" role="status">正在读取指定建议版本，当前版本仍可查看。</p>
      )}
      {readError && visibleState.status === 'success' && (
        <ResourceFeedback tone="error" title="指定建议版本读取失败" action={<button className="rw-button" type="button" onClick={onReload}>重试</button>}>
          {readError} 当前仍展示上一份可用建议。
        </ResourceFeedback>
      )}

      {visibleState.status === 'loading' && (
        <ResourceFeedback tone="loading">正在读取已记录的改进建议。</ResourceFeedback>
      )}
      {visibleState.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title="改进建议不可用"
          action={<button className="rw-button" type="button" onClick={onReload}>重新读取</button>}
        >
          {visibleState.message}
        </ResourceFeedback>
      )}
      {visibleState.status === 'absent' && (
        <ResourceEmpty
          title="当前没有可恢复的改进建议"
          description="基线后端只支持按建议编号读取；当前浏览器没有记录编号时，可设置建议条数重新生成。"
          headingLevel={4}
        />
      )}
      {visibleState.status === 'success' && (
        <div className="development-recommendation-result">
          <header className="development-result-intro">
            <div>
              <p>{visibleState.data.summary}</p>
              <span>
                {formatGenerationLabel(visibleState.data.generation)}，生成于 {formatDateTime(visibleState.data.created_at)}
              </span>
              <code className="development-artifact-id">建议编号 {visibleState.data.recommendation_id}</code>
            </div>
            <dl>
              <div><dt>诊断得分</dt><dd>{formatScore(visibleState.data.overall_score)}</dd></div>
              <div><dt>行动数量</dt><dd>{visibleState.data.items.length}</dd></div>
            </dl>
          </header>

          {visibleState.data.items.length === 0 ? (
            <div className="development-positive-empty">
              <CheckCircle2 size={20} aria-hidden="true" />
              <div>
                <strong>当前没有需要补齐的技能项</strong>
                <p>该结论只对应本次匹配诊断，不会替代后续人工复核。</p>
              </div>
            </div>
          ) : (
            <div className="development-priority-groups">
              {recommendationPriorities.map((priority) => {
                const items = visibleState.data.items.filter((item) => item.priority === priority)
                if (items.length === 0) return null
                return (
                  <section
                    key={priority}
                    className={`development-priority-group development-priority-group--${priority}`}
                    aria-labelledby={`development-priority-${priority}`}
                  >
                    <header>
                      <h4 id={`development-priority-${priority}`}>{recommendationPriorityLabels[priority]}</h4>
                      <span>{items.length} 项</span>
                    </header>
                    <ol>
                      {items.map((item) => (
                        <li key={item.item_id}>
                          <div className="development-action-heading">
                            <strong>{item.title}</strong>
                            {item.skill_id && <code>{item.skill_id}</code>}
                          </div>
                          <p>{item.reason}</p>
                          {item.suggested_actions.length > 0 && (
                            <ul className="development-action-steps">
                              {item.suggested_actions.map((action) => <li key={action}>{action}</li>)}
                            </ul>
                          )}
                          <EvidenceReferences ids={item.evidence_ids} />
                        </li>
                      ))}
                    </ol>
                  </section>
                )
              })}
            </div>
          )}
        </div>
      )}
    </section>
  )
}

function LearningPathWorkspace({
  matchId,
  state,
  timeBudgetWeeks,
  weeklyHours,
  useAutomaticTimeBudget,
  timeBudgetError,
  weeklyHoursError,
  actionError,
  readError,
  isReading,
  isCreating,
  onTimeBudgetWeeksChange,
  onWeeklyHoursChange,
  onAutomaticTimeBudgetChange,
  onGenerate,
  onReload,
}: {
  matchId: string
  state: DerivedState<LearningPath>
  timeBudgetWeeks: string
  weeklyHours: string
  useAutomaticTimeBudget: boolean
  timeBudgetError: string | null
  weeklyHoursError: string | null
  actionError: string | null
  readError: string | null
  isReading: boolean
  isCreating: boolean
  onTimeBudgetWeeksChange: (value: string) => void
  onWeeklyHoursChange: (value: string) => void
  onAutomaticTimeBudgetChange: (value: boolean) => void
  onGenerate: (event: FormEvent<HTMLFormElement>) => void
  onReload: () => void
}) {
  const visibleState = 'matchId' in state && state.matchId === matchId
    ? state
    : { status: 'loading' as const, matchId }

  return (
    <section
      id="development-learning-path-panel"
      className="development-workspace"
      aria-busy={visibleState.status === 'loading' || isReading || isCreating}
    >
      <form className="development-generation-form development-generation-form--learning" onSubmit={onGenerate}>
        <div>
          <h3>学习路径</h3>
          <p>将能力差距安排到真实时间预算中；生成后保存服务端返回的路径编号用于后续读取。</p>
          <label className="development-auto-budget">
            <input
              type="checkbox"
              checked={useAutomaticTimeBudget}
              onChange={(event) => onAutomaticTimeBudgetChange(event.target.checked)}
            />
            <span>由系统自动安排计划周期</span>
          </label>
        </div>
        <label htmlFor="development-learning-weeks">
          <span>计划周期</span>
          <input
            id="development-learning-weeks"
            type="number"
            min="1"
            max="52"
            inputMode="numeric"
            value={timeBudgetWeeks}
            disabled={useAutomaticTimeBudget}
            aria-invalid={timeBudgetError ? 'true' : undefined}
            aria-describedby={`development-learning-weeks-help${timeBudgetError ? ' development-learning-weeks-error' : ''}`}
            onChange={(event) => onTimeBudgetWeeksChange(event.target.value)}
          />
          <small id="development-learning-weeks-help">1-52 周</small>
        </label>
        <label htmlFor="development-learning-hours">
          <span>每周投入</span>
          <input
            id="development-learning-hours"
            type="number"
            min="1"
            max="60"
            inputMode="numeric"
            value={weeklyHours}
            aria-invalid={weeklyHoursError ? 'true' : undefined}
            aria-describedby={`development-learning-hours-help${weeklyHoursError ? ' development-learning-hours-error' : ''}`}
            onChange={(event) => onWeeklyHoursChange(event.target.value)}
          />
          <small id="development-learning-hours-help">1-60 小时</small>
        </label>
        <button className="rw-button rw-button--primary" type="submit" disabled={isCreating}>
          <Route size={15} aria-hidden="true" />
          {isCreating
            ? '正在编排'
            : visibleState.status === 'success'
              ? '重新生成路径'
              : '生成学习路径'}
        </button>
        {timeBudgetError && <p id="development-learning-weeks-error" className="development-form-error" role="alert">{timeBudgetError}</p>}
        {weeklyHoursError && <p id="development-learning-hours-error" className="development-form-error" role="alert">{weeklyHoursError}</p>}
        {actionError && <p className="development-form-error" role="alert">{actionError}</p>}
      </form>

      {isReading && visibleState.status === 'success' && (
        <p className="development-read-status" role="status">正在读取指定学习路径版本，当前版本仍可查看。</p>
      )}
      {readError && visibleState.status === 'success' && (
        <ResourceFeedback tone="error" title="指定学习路径版本读取失败" action={<button className="rw-button" type="button" onClick={onReload}>重试</button>}>
          {readError} 当前仍展示上一份可用路径。
        </ResourceFeedback>
      )}

      {visibleState.status === 'loading' && (
        <ResourceFeedback tone="loading">正在读取已记录的学习路径。</ResourceFeedback>
      )}
      {visibleState.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title="学习路径不可用"
          action={<button className="rw-button" type="button" onClick={onReload}>重新读取</button>}
        >
          {visibleState.message}
        </ResourceFeedback>
      )}
      {visibleState.status === 'absent' && (
        <ResourceEmpty
          title="当前没有可恢复的学习路径"
          description="基线后端只支持按路径编号读取；当前浏览器没有记录编号时，可按当前差距重新生成。"
          headingLevel={4}
        />
      )}
      {visibleState.status === 'success' && (
        <div className="development-learning-result">
          <header className="development-path-summary">
            <dl>
              <div><dt>预计周期</dt><dd>{visibleState.data.expected_duration}</dd></div>
              <div><dt>每周投入</dt><dd>{formatWeeklyHours(visibleState.data.weekly_hours)}</dd></div>
              <div><dt>总投入</dt><dd>{visibleState.data.total_hours} 小时</dd></div>
              <div><dt>方案版本</dt><dd>{formatGenerationLabel(visibleState.data.generation)}</dd></div>
            </dl>
            <time dateTime={visibleState.data.created_at}>
              生成于 {formatDateTime(visibleState.data.created_at)}
            </time>
            <code className="development-artifact-id">路径编号 {visibleState.data.learning_path_id}</code>
          </header>

          {visibleState.data.steps.length === 0 ? (
            <div className="development-positive-empty">
              <CheckCircle2 size={20} aria-hidden="true" />
              <div>
                <strong>当前没有需要安排的学习步骤</strong>
                <p>本次匹配没有形成需要补齐的技能差距。</p>
              </div>
            </div>
          ) : (
            <ol className="development-path-timeline">
              {visibleState.data.steps.map((step) => (
                <li key={`${step.order}-${step.title}`}>
                  <span className="development-path-timeline__marker" aria-hidden="true">{step.order}</span>
                  <article>
                    <header>
                      <div>
                        <h4>{step.title}</h4>
                        {step.target_skills.length > 0 && <span>{step.target_skills.join('、')}</span>}
                      </div>
                      <b>{step.estimated_weeks} 周，每周 {formatWeeklyHours(step.weekly_hours)}</b>
                    </header>
                    <div className="development-path-deliverable">
                      <span>交付物</span>
                      <p>{step.deliverable}</p>
                    </div>
                    {step.resources.length > 0 && (
                      <details>
                        <summary>查看学习资源</summary>
                        <ul>{step.resources.map((resource) => <li key={resource}>{resource}</li>)}</ul>
                      </details>
                    )}
                  </article>
                </li>
              ))}
            </ol>
          )}
        </div>
      )}
    </section>
  )
}

function DevelopmentPlanPageContent({
  initialMatchId,
  initialRecommendationId,
  initialLearningPathId,
  initialView = 'recommendations',
  onMatchSelected,
  onMatchClosed,
  onViewChange,
  onArtifactSelected,
  onOpenMatch,
  onStartMatching,
}: Omit<DevelopmentPlanPageProps, 'canAnalyze'>) {
  const [page, setPage] = useState(1)
  const [listVersion, setListVersion] = useState(0)
  const [listState, setListState] = useState<ListState>({ status: 'loading' })
  const [detailVersion, setDetailVersion] = useState(0)
  const [recommendationVersion, setRecommendationVersion] = useState(0)
  const [learningPathVersion, setLearningPathVersion] = useState(0)
  const [detailState, setDetailState] = useState<DetailState>({ status: 'idle' })
  const [recommendationState, setRecommendationState] = useState<DerivedState<Recommendation>>({ status: 'idle' })
  const [learningPathState, setLearningPathState] = useState<DerivedState<LearningPath>>({ status: 'idle' })
  const [recommendationMaxItems, setRecommendationMaxItems] = useState('5')
  const [recommendationFieldError, setRecommendationFieldError] = useState<string | null>(null)
  const [recommendationActionError, setRecommendationActionError] = useState<string | null>(null)
  const [recommendationReadError, setRecommendationReadError] = useState<string | null>(null)
  const [timeBudgetWeeks, setTimeBudgetWeeks] = useState('8')
  const [weeklyHours, setWeeklyHours] = useState('10')
  const [useAutomaticTimeBudget, setUseAutomaticTimeBudget] = useState(false)
  const [timeBudgetError, setTimeBudgetError] = useState<string | null>(null)
  const [weeklyHoursError, setWeeklyHoursError] = useState<string | null>(null)
  const [learningPathActionError, setLearningPathActionError] = useState<string | null>(null)
  const [learningPathReadError, setLearningPathReadError] = useState<string | null>(null)
  const [isReadingRecommendation, setIsReadingRecommendation] = useState(false)
  const [isReadingLearningPath, setIsReadingLearningPath] = useState(false)
  const [isCreatingRecommendation, setIsCreatingRecommendation] = useState(false)
  const [isCreatingLearningPath, setIsCreatingLearningPath] = useState(false)
  const [generationNotice, setGenerationNotice] = useState<string | null>(null)

  const detailPanelRef = useRef<HTMLElement | null>(null)
  const activeMatchIdRef = useRef(initialMatchId)
  const recommendationMutationControllerRef = useRef<AbortController | null>(null)
  const learningPathMutationControllerRef = useRef<AbortController | null>(null)

  useEffect(() => {
    activeMatchIdRef.current = initialMatchId
  }, [initialMatchId])

  useEffect(() => {
    const controller = new AbortController()
    void getMatches({
      page,
      pageSize: 20,
      status: 'succeeded',
      signal: controller.signal,
    })
      .then((data) => {
        if (!controller.signal.aborted) setListState({ status: 'success', data })
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setListState({ status: 'error', message: getMatchingErrorMessage(error) })
        }
      })
    return () => controller.abort()
  }, [listVersion, page])

  useEffect(() => {
    if (!initialMatchId) return

    const controller = new AbortController()
    const requestedMatchId = initialMatchId
    void getMatch(requestedMatchId, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted && activeMatchIdRef.current === requestedMatchId) {
          setDetailState({ status: 'success', matchId: requestedMatchId, data })
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted && activeMatchIdRef.current === requestedMatchId) {
          setDetailState({ status: 'error', matchId: requestedMatchId, message: getMatchingErrorMessage(error) })
        }
      })

    return () => controller.abort()
  }, [detailVersion, initialMatchId])

  useEffect(() => {
    if (!initialMatchId) return

    const controller = new AbortController()
    const requestedMatchId = initialMatchId
    const requestedRecommendationId = initialRecommendationId?.trim()
    void Promise.resolve().then(() => {
      if (controller.signal.aborted) return
      setIsReadingRecommendation(true)
      setRecommendationReadError(null)
      setRecommendationState((current) => (
        current.status === 'success' && current.matchId === requestedMatchId
          ? current
          : { status: 'loading', matchId: requestedMatchId }
      ))
    })

    const request = requestedRecommendationId
      ? getRecommendation(requestedRecommendationId, controller.signal)
      : getMatchRecommendation(requestedMatchId, controller.signal)

    void request
      .then((data) => {
        if (!controller.signal.aborted && activeMatchIdRef.current === requestedMatchId) {
          if (data.match_id !== requestedMatchId) {
            const message = '该建议版本不属于当前匹配诊断。'
            setRecommendationReadError(message)
            setRecommendationState((current) => (
              current.status === 'success' && current.matchId === requestedMatchId
                ? current
                : { status: 'error', matchId: requestedMatchId, message }
            ))
            return
          }
          setRecommendationState({ status: 'success', matchId: requestedMatchId, data })
          setRecommendationReadError(null)
        }
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted || activeMatchIdRef.current !== requestedMatchId) return
        const message = getMatchingErrorMessage(error)
        setRecommendationReadError(message)
        setRecommendationState((current) => {
          if (current.status === 'success' && current.matchId === requestedMatchId) return current
          return !requestedRecommendationId && isDerivedResultMissing(error)
            ? { status: 'absent', matchId: requestedMatchId }
            : { status: 'error', matchId: requestedMatchId, message }
        })
      })
      .finally(() => {
        if (!controller.signal.aborted && activeMatchIdRef.current === requestedMatchId) {
          setIsReadingRecommendation(false)
        }
      })

    return () => controller.abort()
  }, [initialMatchId, initialRecommendationId, recommendationVersion])

  useEffect(() => {
    if (!initialMatchId) return

    const controller = new AbortController()
    const requestedMatchId = initialMatchId
    const requestedLearningPathId = initialLearningPathId?.trim()
    void Promise.resolve().then(() => {
      if (controller.signal.aborted) return
      setIsReadingLearningPath(true)
      setLearningPathReadError(null)
      setLearningPathState((current) => (
        current.status === 'success' && current.matchId === requestedMatchId
          ? current
          : { status: 'loading', matchId: requestedMatchId }
      ))
    })

    const request = requestedLearningPathId
      ? getLearningPath(requestedLearningPathId, controller.signal)
      : getMatchLearningPath(requestedMatchId, controller.signal)

    void request
      .then((data) => {
        if (!controller.signal.aborted && activeMatchIdRef.current === requestedMatchId) {
          if (data.match_id !== requestedMatchId) {
            const message = '该学习路径版本不属于当前匹配诊断。'
            setLearningPathReadError(message)
            setLearningPathState((current) => (
              current.status === 'success' && current.matchId === requestedMatchId
                ? current
                : { status: 'error', matchId: requestedMatchId, message }
            ))
            return
          }
          setLearningPathState({ status: 'success', matchId: requestedMatchId, data })
          setLearningPathReadError(null)
          setUseAutomaticTimeBudget(data.requested_time_budget_weeks === null)
          setTimeBudgetWeeks(String(data.requested_time_budget_weeks ?? (data.total_weeks > 0 ? data.total_weeks : 8)))
          setWeeklyHours(String(data.weekly_hours ?? 10))
        }
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted || activeMatchIdRef.current !== requestedMatchId) return
        const message = getMatchingErrorMessage(error)
        setLearningPathReadError(message)
        setLearningPathState((current) => {
          if (current.status === 'success' && current.matchId === requestedMatchId) return current
          return !requestedLearningPathId && isDerivedResultMissing(error)
            ? { status: 'absent', matchId: requestedMatchId }
            : { status: 'error', matchId: requestedMatchId, message }
        })
      })
      .finally(() => {
        if (!controller.signal.aborted && activeMatchIdRef.current === requestedMatchId) {
          setIsReadingLearningPath(false)
        }
      })

    return () => controller.abort()
  }, [initialLearningPathId, initialMatchId, learningPathVersion])

  useEffect(() => {
    if (!initialMatchId || typeof window.matchMedia !== 'function') return
    if (!window.matchMedia('(max-width: 900px)').matches) return
    const frame = window.requestAnimationFrame(() => {
      detailPanelRef.current?.focus({ preventScroll: true })
      detailPanelRef.current?.scrollIntoView({ block: 'start' })
    })
    return () => window.cancelAnimationFrame(frame)
  }, [initialMatchId])

  useEffect(() => () => {
    recommendationMutationControllerRef.current?.abort()
    learningPathMutationControllerRef.current?.abort()
  }, [])

  async function handleGenerateRecommendation(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const matchId = initialMatchId
    if (!matchId || isCreatingRecommendation || recommendationMutationControllerRef.current) return
    const targetJobId = detailState.status === 'success' && detailState.matchId === matchId
      ? detailState.data.target_job_id
      : null
    if (!targetJobId) {
      setRecommendationActionError('请等待匹配诊断读取完成后再生成建议。')
      return
    }
    const maxItems = Number(recommendationMaxItems)
    if (!Number.isInteger(maxItems) || maxItems < 1 || maxItems > 20) {
      setRecommendationFieldError('建议条数必须在 1-20 之间。')
      return
    }

    const controller = new AbortController()
    recommendationMutationControllerRef.current = controller
    setRecommendationFieldError(null)
    setRecommendationActionError(null)
    setGenerationNotice(null)
    setIsCreatingRecommendation(true)
    try {
      const data = await createRecommendation({
        match_id: matchId,
        target_job_id: targetJobId,
        max_items: maxItems,
      }, controller.signal)
      if (!controller.signal.aborted && activeMatchIdRef.current === matchId) {
        setRecommendationState({ status: 'success', matchId, data })
        setGenerationNotice(
          data.generation === null
            ? '改进建议已生成。'
            : `改进建议第 ${data.generation} 版已生成。`,
        )
        onArtifactSelected('recommendations', data.recommendation_id)
      }
    } catch (error) {
      if (!controller.signal.aborted && activeMatchIdRef.current === matchId) {
        setRecommendationActionError(`生成失败：${getMatchingErrorMessage(error)}`)
      }
    } finally {
      if (recommendationMutationControllerRef.current === controller) {
        recommendationMutationControllerRef.current = null
        setIsCreatingRecommendation(false)
      }
    }
  }

  async function handleGenerateLearningPath(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const matchId = initialMatchId
    if (!matchId || isCreatingLearningPath || learningPathMutationControllerRef.current) return
    const targetJobId = detailState.status === 'success' && detailState.matchId === matchId
      ? detailState.data.target_job_id
      : null
    if (!targetJobId) {
      setLearningPathActionError('请等待匹配诊断读取完成后再生成学习路径。')
      return
    }
    const weeks = useAutomaticTimeBudget ? null : Number(timeBudgetWeeks)
    const hours = Number(weeklyHours)
    if (weeks !== null && (!Number.isInteger(weeks) || weeks < 1 || weeks > 52)) {
      setTimeBudgetError('计划周期必须在 1-52 周之间。')
      return
    }
    if (!Number.isInteger(hours) || hours < 1 || hours > 60) {
      setWeeklyHoursError('每周投入必须在 1-60 小时之间。')
      return
    }

    const controller = new AbortController()
    learningPathMutationControllerRef.current = controller
    setTimeBudgetError(null)
    setWeeklyHoursError(null)
    setLearningPathActionError(null)
    setGenerationNotice(null)
    setIsCreatingLearningPath(true)
    try {
      const data = await createLearningPath({
        match_id: matchId,
        target_job_id: targetJobId,
        time_budget_weeks: weeks,
        weekly_hours: hours,
      }, controller.signal)
      if (!controller.signal.aborted && activeMatchIdRef.current === matchId) {
        setLearningPathState({ status: 'success', matchId, data })
        setGenerationNotice(
          data.generation === null
            ? '学习路径已生成。'
            : `学习路径第 ${data.generation} 版已生成。`,
        )
        onArtifactSelected('learning-path', data.learning_path_id)
      }
    } catch (error) {
      if (!controller.signal.aborted && activeMatchIdRef.current === matchId) {
        setLearningPathActionError(`生成失败：${getMatchingErrorMessage(error)}`)
      }
    } finally {
      if (learningPathMutationControllerRef.current === controller) {
        learningPathMutationControllerRef.current = null
        setIsCreatingLearningPath(false)
      }
    }
  }

  const visibleDetailState: DetailState = initialMatchId
    ? ('matchId' in detailState && detailState.matchId === initialMatchId
        ? detailState
        : { status: 'loading', matchId: initialMatchId })
    : { status: 'idle' }

  function refreshDevelopmentPlan() {
    setDetailVersion((version) => version + 1)
    setRecommendationVersion((version) => version + 1)
    setLearningPathVersion((version) => version + 1)
  }

  return (
    <section className="resource-page development-plan-page" aria-labelledby="development-plan-heading">
      <ResourcePageHeader
        icon={Route}
        headingId="development-plan-heading"
        eyebrow="Development plan"
        title="建议与学习路径"
        description="把已完成的人岗诊断转为有依据的改进行动和可执行学习安排。"
        actions={
          <button className="rw-button" type="button" onClick={onStartMatching}>
            <Target size={15} aria-hidden="true" />新建匹配诊断
          </button>
        }
      />

      {generationNotice && (
        <p className="development-generation-notice" role="status" aria-live="polite">
          {generationNotice}
        </p>
      )}

      <div className="development-plan-browser">
        <aside className="development-plan-list" aria-labelledby="development-plan-list-heading">
          <header>
            <div>
              <h2 id="development-plan-list-heading">可用诊断</h2>
              <p>仅显示已完成、可生成方案的记录。</p>
            </div>
            <button
              className="rw-icon-button"
              type="button"
              onClick={() => setListVersion((version) => version + 1)}
              aria-label="刷新可用诊断"
              title="刷新可用诊断"
            >
              <RefreshCw size={16} aria-hidden="true" />
            </button>
          </header>

          {listState.status === 'loading' && <ResourceFeedback tone="loading">正在读取可用诊断。</ResourceFeedback>}
          {listState.status === 'error' && (
            <ResourceFeedback
              tone="error"
              title="诊断记录不可用"
              action={<button className="rw-button" type="button" onClick={() => setListVersion((version) => version + 1)}>重试</button>}
            >
              {listState.message}
            </ResourceFeedback>
          )}
          {listState.status === 'success' && listState.data.items.length === 0 && (
            <ResourceEmpty
              title="暂无可用诊断"
              description="先完成人岗匹配，再从真实能力差距生成建议和学习路径。"
              action={<button className="rw-button rw-button--primary" type="button" onClick={onStartMatching}>创建匹配诊断</button>}
            />
          )}
          {listState.status === 'success' && listState.data.items.length > 0 && (
            <ul className="development-plan-records">
              {listState.data.items.map((item) => (
                <MatchPlanItem
                  key={item.match_id}
                  item={item}
                  selected={item.match_id === initialMatchId}
                  onSelect={() => {
                    activeMatchIdRef.current = item.match_id
                    recommendationMutationControllerRef.current?.abort()
                    learningPathMutationControllerRef.current?.abort()
                    onMatchSelected(item.match_id)
                  }}
                />
              ))}
            </ul>
          )}
          {listState.status === 'success' && listState.data.total > 0 && (
            <ResourcePagination
              page={listState.data.page}
              total={listState.data.total}
              hasNext={listState.data.has_next}
              onPrevious={() => setPage((current) => Math.max(1, current - 1))}
              onNext={() => setPage((current) => current + 1)}
              label="成长方案诊断分页"
            />
          )}
        </aside>

        <section
          className="development-plan-detail"
          aria-label="成长方案详情"
          aria-busy={visibleDetailState.status === 'loading'}
          ref={detailPanelRef}
          tabIndex={-1}
        >
          {visibleDetailState.status === 'idle' && (
            <ResourceEmpty
              title="选择一条匹配诊断"
              description="从左侧记录进入建议与学习路径；页面会优先读取 URL 或当前浏览器保存的服务端成果编号。"
              action={<button className="rw-button rw-button--primary" type="button" onClick={onStartMatching}>创建匹配诊断</button>}
            />
          )}
          {visibleDetailState.status === 'loading' && <ResourceFeedback tone="loading">正在读取诊断和成长方案。</ResourceFeedback>}
          {visibleDetailState.status === 'error' && (
            <ResourceFeedback
              tone="error"
              title="成长方案上下文不可用"
              action={<button className="rw-button" type="button" onClick={() => setDetailVersion((version) => version + 1)}>重新读取</button>}
            >
              {visibleDetailState.message}
            </ResourceFeedback>
          )}
          {visibleDetailState.status === 'success' && (
            <>
              <header className="development-plan-detail__header">
                <div>
                  <span>成长方案</span>
                  <h2>{visibleDetailState.data.candidate_name || visibleDetailState.data.resume_id || '人工候选人'}</h2>
                  <p>
                    <code>{visibleDetailState.data.match_id}</code>
                    <span>目标岗位 <code>{visibleDetailState.data.target_job_id}</code></span>
                  </p>
                </div>
                <div className="development-plan-detail__actions">
                  <button className="rw-button rw-button--quiet" type="button" onClick={() => onOpenMatch(visibleDetailState.data.match_id)}>
                    <ArrowUpRight size={15} aria-hidden="true" />打开匹配诊断
                  </button>
                  <button className="rw-icon-button" type="button" onClick={refreshDevelopmentPlan} aria-label="刷新成长方案" title="刷新成长方案">
                    <RefreshCw size={16} aria-hidden="true" />
                  </button>
                  <button className="rw-icon-button" type="button" onClick={onMatchClosed} aria-label="关闭成长方案" title="关闭成长方案">
                    <X size={16} aria-hidden="true" />
                  </button>
                </div>
              </header>

              <dl className="development-context-summary">
                <div><dt>综合匹配度</dt><dd>{formatScore(visibleDetailState.data.overall_score)}</dd></div>
                <div><dt>匹配结论</dt><dd>{matchLevelLabels[visibleDetailState.data.match_level]}</dd></div>
                <div><dt>能力差距</dt><dd>{visibleDetailState.data.missing_skills.length} 项</dd></div>
                <div><dt>诊断时间</dt><dd>{formatDateTime(visibleDetailState.data.updated_at)}</dd></div>
              </dl>

              {visibleDetailState.data.status !== 'succeeded' ? (
                <ResourceFeedback tone="notice" title="当前诊断尚不可生成方案">
                  请先回到匹配诊断确认其已成功完成。
                </ResourceFeedback>
              ) : (
                <>
                  <div className="development-plan-tabs" role="group" aria-label="成长方案视图">
                    <button
                      type="button"
                      aria-pressed={initialView === 'recommendations'}
                      onClick={() => onViewChange('recommendations')}
                    >
                      <TriangleAlert size={16} aria-hidden="true" />改进建议
                      {recommendationState.status === 'success' && <span>{recommendationState.data.items.length}</span>}
                    </button>
                    <button
                      type="button"
                      aria-pressed={initialView === 'learning-path'}
                      onClick={() => onViewChange('learning-path')}
                    >
                      <BookOpen size={16} aria-hidden="true" />学习路径
                      {learningPathState.status === 'success' && <span>{learningPathState.data.steps.length}</span>}
                    </button>
                  </div>

                  {initialView === 'recommendations' ? (
                    <RecommendationWorkspace
                      matchId={visibleDetailState.data.match_id}
                      state={recommendationState}
                      maxItems={recommendationMaxItems}
                      fieldError={recommendationFieldError}
                      actionError={recommendationActionError}
                      readError={recommendationReadError}
                      isReading={isReadingRecommendation}
                      isCreating={isCreatingRecommendation}
                      onMaxItemsChange={(value) => {
                        setRecommendationMaxItems(value)
                        setRecommendationFieldError(null)
                        setRecommendationActionError(null)
                      }}
                      onGenerate={(event) => void handleGenerateRecommendation(event)}
                      onReload={() => setRecommendationVersion((version) => version + 1)}
                    />
                  ) : (
                    <LearningPathWorkspace
                      matchId={visibleDetailState.data.match_id}
                      state={learningPathState}
                      timeBudgetWeeks={timeBudgetWeeks}
                      weeklyHours={weeklyHours}
                      useAutomaticTimeBudget={useAutomaticTimeBudget}
                      timeBudgetError={timeBudgetError}
                      weeklyHoursError={weeklyHoursError}
                      actionError={learningPathActionError}
                      readError={learningPathReadError}
                      isReading={isReadingLearningPath}
                      isCreating={isCreatingLearningPath}
                      onTimeBudgetWeeksChange={(value) => {
                        setTimeBudgetWeeks(value)
                        setTimeBudgetError(null)
                        setLearningPathActionError(null)
                      }}
                      onWeeklyHoursChange={(value) => {
                        setWeeklyHours(value)
                        setWeeklyHoursError(null)
                        setLearningPathActionError(null)
                      }}
                      onAutomaticTimeBudgetChange={(value) => {
                        setUseAutomaticTimeBudget(value)
                        setTimeBudgetError(null)
                        setLearningPathActionError(null)
                      }}
                      onGenerate={(event) => void handleGenerateLearningPath(event)}
                      onReload={() => setLearningPathVersion((version) => version + 1)}
                    />
                  )}
                </>
              )}
            </>
          )}
        </section>
      </div>
    </section>
  )
}

export function DevelopmentPlanPage({ canAnalyze = true, ...props }: DevelopmentPlanPageProps) {
  if (!canAnalyze) {
    return (
      <section className="resource-page development-plan-page" aria-labelledby="development-plan-heading">
        <ResourcePageHeader
          icon={Route}
          headingId="development-plan-heading"
          eyebrow="Development plan"
          title="建议与学习路径"
          description="把已完成的人岗诊断转为有依据的改进行动和可执行学习安排。"
        />
        <ResourceFeedback tone="notice" title="当前角色没有成长方案权限">
          请联系工作区管理员授予分析权限；页面不会发送诊断、建议或学习路径请求。
        </ResourceFeedback>
      </section>
    )
  }

  return <DevelopmentPlanPageContent {...props} />
}
