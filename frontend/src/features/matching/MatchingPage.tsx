import {
  ArrowUpRight,
  BookOpen,
  BriefcaseBusiness,
  CheckCircle2,
  FileText,
  Plus,
  RefreshCw,
  Route,
  Search,
  Target,
  Trash2,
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
import { getJob, getJobs, type JobDetail, type JobPage } from '../jobs/api.ts'
import {
  createLearningPath,
  createMatch,
  createRecommendation,
  getMatch,
  getMatchLearningPath,
  getMatchRecommendation,
  getMatches,
} from './api.ts'
import {
  formatDateTime,
  formatGenerationLabel,
  formatScore,
  formatWeeklyHours,
  candidateSkillEvidenceSourceLabels,
  getMatchingErrorMessage,
  isDerivedResultMissing,
  matchLevelLabels,
  matchStatusLabels,
  normalizeCandidateSkills,
  recommendationPriorityLabels,
  skillMatchTypeLabels,
  validateCandidateSkills,
  type CandidateSkillDraft,
  type CandidateSource,
} from './presentation.ts'
import type {
  CandidateSkillEvidenceSource,
  DevelopmentPlanView,
  LearningPath,
  MatchDetail,
  MatchPage,
  MatchStatus,
  Recommendation,
} from './types.ts'
import './MatchingPage.css'

export type MatchingPageProps = {
  initialMatchId?: string
  initialResumeId?: string
  canAnalyze?: boolean
  canUseResume: boolean
  onMatchSelected: (matchId: string) => void
  onMatchClosed: () => void
  onOpenResume?: (resumeId: string) => void
  onOpenDevelopmentPlan?: (
    matchId: string,
    view: DevelopmentPlanView,
    artifactId?: string,
  ) => void
}

type MatchingPageContentProps = Omit<MatchingPageProps, 'canAnalyze'>

type MatchListState =
  | { status: 'loading' }
  | { status: 'success'; data: MatchPage }
  | { status: 'error'; message: string }

type MatchDetailState =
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

type JobsState =
  | { status: 'loading' }
  | { status: 'success'; data: JobPage }
  | { status: 'error'; message: string }

type JobDetailState =
  | { status: 'idle' }
  | { status: 'loading'; jobId: string }
  | { status: 'success'; jobId: string; data: JobDetail }
  | { status: 'error'; jobId: string; message: string }

type CreateState =
  | { status: 'idle' }
  | { status: 'submitting' }
  | { status: 'error'; message: string }

const statusOptions: MatchStatus[] = [
  'pending',
  'running',
  'succeeded',
  'failed',
]

const dimensionLabels: Array<{
  key: keyof MatchDetail['dimension_scores']
  label: string
}> = [
  { key: 'required_skills', label: '必备技能' },
  { key: 'preferred_skills', label: '优选技能' },
  { key: 'project_experience', label: '项目经验' },
  { key: 'domain_experience', label: '领域经验' },
]

function createSkillDraft(rowId: string): CandidateSkillDraft {
  return {
    rowId,
    skillId: '',
    skillName: '',
    source: 'skills',
    proficiencyLevel: '',
    yearsExperience: '',
    evidence: '',
  }
}

function MatchHistoryItem({
  item,
  isSelected,
  onSelect,
}: {
  item: MatchPage['items'][number]
  isSelected: boolean
  onSelect: () => void
}) {
  return (
    <li>
      <button
        type="button"
        className="matching-history-item"
        aria-current={isSelected ? 'page' : undefined}
        onClick={onSelect}
      >
        <span className="matching-history-item__topline">
          <strong>{item.candidate_name || item.resume_id || '人工候选人'}</strong>
          <span className={`rw-pill rw-pill--${item.status}`}>
            {matchStatusLabels[item.status]}
          </span>
        </span>
        <span className="matching-history-item__job">
          {item.target_job_title || item.target_job_id}
        </span>
        <span className="matching-history-item__meta">
          <b>{formatScore(item.overall_score)}</b>
          <span>{matchLevelLabels[item.match_level]}</span>
          <time dateTime={item.created_at}>{formatDateTime(item.created_at)}</time>
        </span>
      </button>
    </li>
  )
}

function EvidenceIds({ ids }: { ids: string[] }) {
  if (ids.length === 0) return null
  return (
    <span className="matching-evidence-ids">
      岗位证据：{ids.map((id) => <code key={id}>{id}</code>)}
    </span>
  )
}

function RecommendationPanel({
  matchId,
  state,
  isGenerating,
  generationError,
  onGenerate,
  onReload,
}: {
  matchId: string
  state: DerivedState<Recommendation>
  isGenerating: boolean
  generationError: string | null
  onGenerate: () => void
  onReload: () => void
}) {
  const visibleState = 'matchId' in state && state.matchId === matchId
    ? state
    : { status: 'loading' as const, matchId }

  if (visibleState.status === 'loading') {
    return <ResourceFeedback tone="loading">正在读取改进建议。</ResourceFeedback>
  }
  if (visibleState.status === 'absent') {
    return (
      <div aria-busy={isGenerating}>
        <ResourceEmpty
          title="当前没有可恢复的改进建议"
          description="基线后端只支持按建议编号读取；如果当前浏览器没有记录编号，可根据当前技能差距重新生成。"
          action={
            <button className="rw-button rw-button--primary" type="button" onClick={onGenerate} disabled={isGenerating}>
              <Plus size={15} aria-hidden="true" />{isGenerating ? '正在生成' : '生成建议'}
            </button>
          }
        />
        {generationError && <p className="matching-form-error" role="alert">{generationError}</p>}
      </div>
    )
  }
  if (visibleState.status === 'error') {
    return (
      <ResourceFeedback
        tone="error"
        title="改进建议不可用"
        action={<button className="rw-button" type="button" onClick={onReload}>重新读取</button>}
      >
        {visibleState.message}
      </ResourceFeedback>
    )
  }

  const recommendation = visibleState.data
  return (
    <div className="matching-recommendation" aria-busy={isGenerating}>
      <div className="matching-recommendation__toolbar">
        <p className="matching-recommendation__summary">{recommendation.summary}</p>
        <span className="matching-generation-label">{formatGenerationLabel(recommendation.generation)}</span>
        <button className="rw-button rw-button--quiet" type="button" onClick={onGenerate} disabled={isGenerating}>
          <RefreshCw size={14} aria-hidden="true" />{isGenerating ? '正在生成新版' : '重新生成建议'}
        </button>
      </div>
      {generationError && <p className="matching-form-error" role="alert">{generationError}</p>}
      {recommendation.items.length === 0 ? (
        <p className="matching-muted-copy">当前诊断没有需要补齐的技能项。</p>
      ) : (
        <ol className="matching-action-list">
          {recommendation.items.map((item) => (
            <li key={item.item_id}>
              <header>
                <strong>{item.title}</strong>
                <span className={`rw-pill rw-pill--${item.priority}`}>
                  {recommendationPriorityLabels[item.priority]}
                </span>
              </header>
              <p>{item.reason}</p>
              {item.suggested_actions.length > 0 && (
                <ul>
                  {item.suggested_actions.map((action) => <li key={action}>{action}</li>)}
                </ul>
              )}
              <EvidenceIds ids={item.evidence_ids} />
            </li>
          ))}
        </ol>
      )}
    </div>
  )
}

function LearningPathPanel({
  matchId,
  state,
  timeBudgetWeeks,
  weeklyHours,
  formError,
  isGenerating,
  onTimeBudgetWeeksChange,
  onWeeklyHoursChange,
  onGenerate,
  onReload,
}: {
  matchId: string
  state: DerivedState<LearningPath>
  timeBudgetWeeks: string
  weeklyHours: string
  formError: string | null
  isGenerating: boolean
  onTimeBudgetWeeksChange: (value: string) => void
  onWeeklyHoursChange: (value: string) => void
  onGenerate: () => void
  onReload: () => void
}) {
  const visibleState = 'matchId' in state && state.matchId === matchId
    ? state
    : { status: 'loading' as const, matchId }

  if (visibleState.status === 'loading') {
    return <ResourceFeedback tone="loading">正在读取学习路径。</ResourceFeedback>
  }
  if (visibleState.status === 'error') {
    return (
      <ResourceFeedback
        tone="error"
        title="学习路径不可用"
        action={<button className="rw-button" type="button" onClick={onReload}>重新读取</button>}
      >
        {visibleState.message}
      </ResourceFeedback>
    )
  }
  if (visibleState.status === 'absent') {
    return (
      <div className="matching-path-composer">
        <div>
          <strong>当前没有可恢复的学习路径</strong>
          <p>基线后端只支持按路径编号读取；设置投入周期和每周时间后可重新生成分步计划。</p>
        </div>
        <label>
          <span>计划周期</span>
          <input
            type="number"
            min="1"
            max="52"
            inputMode="numeric"
            value={timeBudgetWeeks}
            onChange={(event) => onTimeBudgetWeeksChange(event.target.value)}
          />
          <small>1-52 周</small>
        </label>
        <label>
          <span>每周投入</span>
          <input
            type="number"
            min="1"
            max="60"
            inputMode="numeric"
            value={weeklyHours}
            onChange={(event) => onWeeklyHoursChange(event.target.value)}
          />
          <small>1-60 小时</small>
        </label>
        <button className="rw-button rw-button--primary" type="button" onClick={onGenerate} disabled={isGenerating}>
          <Route size={15} aria-hidden="true" />{isGenerating ? '正在编排' : '生成路径'}
        </button>
        {formError && <p className="matching-form-error matching-path-composer__error" role="alert">{formError}</p>}
      </div>
    )
  }

  const learningPath = visibleState.data
  return (
    <div className="matching-learning-path" aria-busy={isGenerating}>
      <header className="matching-learning-path__summary">
        <div>
          <span>预计周期</span>
          <strong>{learningPath.expected_duration}</strong>
        </div>
        <div>
          <span>总投入</span>
          <strong>{learningPath.total_hours} 小时</strong>
        </div>
        <div>
          <span>方案代次</span>
          <strong>{formatGenerationLabel(learningPath.generation)}</strong>
        </div>
      </header>
      <div className="matching-path-adjuster">
        <div>
          <strong>调整计划</strong>
          <p>修改投入后会生成一个新的学习路径代次。</p>
        </div>
        <label>
          <span>计划周期</span>
          <input
            type="number"
            min="1"
            max="52"
            inputMode="numeric"
            value={timeBudgetWeeks}
            onChange={(event) => onTimeBudgetWeeksChange(event.target.value)}
          />
        </label>
        <label>
          <span>每周投入</span>
          <input
            type="number"
            min="1"
            max="60"
            inputMode="numeric"
            value={weeklyHours}
            onChange={(event) => onWeeklyHoursChange(event.target.value)}
          />
        </label>
        <button className="rw-button rw-button--quiet" type="button" onClick={onGenerate} disabled={isGenerating}>
          <RefreshCw size={14} aria-hidden="true" />{isGenerating ? '正在生成新版' : '重新生成路径'}
        </button>
        {formError && <p className="matching-form-error matching-path-adjuster__error" role="alert">{formError}</p>}
      </div>
      {learningPath.steps.length === 0 ? (
        <div className="matching-inline-empty">
          <CheckCircle2 size={19} aria-hidden="true" />
          <span>当前没有需要安排的学习步骤。</span>
        </div>
      ) : (
        <ol className="matching-path-steps">
          {learningPath.steps.map((step) => (
          <li key={`${step.order}-${step.title}`}>
            <span className="matching-path-steps__order" aria-hidden="true">{step.order}</span>
            <div>
              <header>
                <strong>{step.title}</strong>
                <span>{step.estimated_weeks} 周 · 每周 {formatWeeklyHours(step.weekly_hours)}</span>
              </header>
              {step.target_skills.length > 0 && (
                <p className="matching-path-steps__skills">目标技能：{step.target_skills.join('、')}</p>
              )}
              <p>{step.deliverable}</p>
              {step.resources.length > 0 && (
                <details>
                  <summary>查看学习资源</summary>
                  <ul>{step.resources.map((resource) => <li key={resource}>{resource}</li>)}</ul>
                </details>
              )}
            </div>
          </li>
          ))}
        </ol>
      )}
    </div>
  )
}

function MatchResult({
  detail,
  recommendationState,
  learningPathState,
  timeBudgetWeeks,
  weeklyHours,
  learningPathFormError,
  recommendationGenerationError,
  isGeneratingRecommendation,
  isGeneratingLearningPath,
  onTimeBudgetWeeksChange,
  onWeeklyHoursChange,
  onClose,
  onRefresh,
  onOpenResume,
  onOpenDevelopmentPlan,
  onGenerateRecommendation,
  onGenerateLearningPath,
  onReloadDerived,
}: {
  detail: MatchDetail
  recommendationState: DerivedState<Recommendation>
  learningPathState: DerivedState<LearningPath>
  timeBudgetWeeks: string
  weeklyHours: string
  learningPathFormError: string | null
  recommendationGenerationError: string | null
  isGeneratingRecommendation: boolean
  isGeneratingLearningPath: boolean
  onTimeBudgetWeeksChange: (value: string) => void
  onWeeklyHoursChange: (value: string) => void
  onClose: () => void
  onRefresh: () => void
  onOpenResume?: (resumeId: string) => void
  onOpenDevelopmentPlan?: (
    matchId: string,
    view: DevelopmentPlanView,
    artifactId?: string,
  ) => void
  onGenerateRecommendation: () => void
  onGenerateLearningPath: () => void
  onReloadDerived: () => void
}) {
  const isComplete = detail.status === 'succeeded'

  return (
    <article className="matching-result" aria-labelledby="matching-result-heading">
      <header className="matching-result__header">
        <div>
          <span className="matching-result__label">匹配诊断</span>
          <h2 id="matching-result-heading">
            {detail.candidate_name || detail.resume_id || '人工候选人'}
          </h2>
          <p>
            目标岗位 <code>{detail.target_job_id}</code>
            {detail.resume_id && <>，简历 <code>{detail.resume_id}</code></>}
          </p>
        </div>
        <div className="matching-result__actions">
          {detail.resume_id && onOpenResume && (
            <button className="rw-button rw-button--quiet" type="button" onClick={() => onOpenResume(detail.resume_id as string)}>
              <FileText size={15} aria-hidden="true" />打开简历
            </button>
          )}
          <button className="rw-icon-button" type="button" onClick={onRefresh} aria-label="刷新匹配结果" title="刷新匹配结果">
            <RefreshCw size={17} aria-hidden="true" />
          </button>
          <button className="rw-icon-button" type="button" onClick={onClose} aria-label="关闭匹配结果" title="关闭匹配结果">
            <X size={17} aria-hidden="true" />
          </button>
        </div>
      </header>

      <section className="matching-score-summary" aria-label="匹配结论">
        <div className="matching-score-summary__score">
          <span>综合匹配度</span>
          <strong>{formatScore(detail.overall_score)}</strong>
          <meter min="0" max="1" value={detail.overall_score} aria-label={`综合匹配度 ${formatScore(detail.overall_score)}`} />
        </div>
        <dl>
          <div>
            <dt>匹配结论</dt>
            <dd>{matchLevelLabels[detail.match_level]}</dd>
          </div>
          <div>
            <dt>诊断状态</dt>
            <dd><span className={`rw-pill rw-pill--${detail.status}`}>{matchStatusLabels[detail.status]}</span></dd>
          </div>
          <div>
            <dt>完成时间</dt>
            <dd>{formatDateTime(detail.updated_at)}</dd>
          </div>
        </dl>
      </section>

      {detail.status === 'failed' && (
        <ResourceFeedback tone="error" title="这次匹配没有完成">
          {detail.error_message || '服务端没有提供失败原因，请重新创建诊断。'}
        </ResourceFeedback>
      )}
      {(detail.status === 'pending' || detail.status === 'running') && (
        <ResourceFeedback tone="loading">
          当前记录仍在计算，请稍后手动刷新。页面不会伪造进度。
        </ResourceFeedback>
      )}

      <section className="matching-result-section" aria-labelledby="matching-dimensions-heading">
        <header className="matching-section-heading">
          <div>
            <h3 id="matching-dimensions-heading">能力维度</h3>
            <p>从岗位要求拆解当前匹配水平。</p>
          </div>
        </header>
        <dl className="matching-dimensions">
          {dimensionLabels.map(({ key, label }) => {
            const value = detail.dimension_scores[key]
            return (
              <div key={key}>
                <dt>{label}</dt>
                <dd>{formatScore(value)}</dd>
                <meter min="0" max="1" value={value} aria-label={`${label} ${formatScore(value)}`} />
              </div>
            )
          })}
        </dl>
      </section>

      <section className="matching-result-section" aria-labelledby="matching-gaps-heading">
        <header className="matching-section-heading">
          <div>
            <h3 id="matching-gaps-heading">能力差距</h3>
            <p>优先处理岗位权重更高、证据不足的技能。</p>
          </div>
          <span className="matching-section-count">{detail.missing_skills.length} 项</span>
        </header>
        {detail.missing_skills.length === 0 ? (
          <div className="matching-inline-empty">
            <CheckCircle2 size={19} aria-hidden="true" />
            <span>当前岗位技能没有识别到明确缺口。</span>
          </div>
        ) : (
          <ol className="matching-gap-list">
            {detail.missing_skills.map((skill) => (
              <li key={skill.skill_id}>
                <header>
                  <div>
                    <strong>{skill.skill_name}</strong>
                    <code>{skill.skill_id}</code>
                  </div>
                  <span>{formatScore(skill.importance)} 权重</span>
                </header>
                <p>{skill.reason}</p>
                <EvidenceIds ids={skill.job_evidence_ids} />
              </li>
            ))}
          </ol>
        )}
      </section>

      <div className="matching-skill-columns">
        <section className="matching-result-section" aria-labelledby="matching-covered-heading">
          <header className="matching-section-heading">
            <div>
              <h3 id="matching-covered-heading">已覆盖技能</h3>
              <p>查看候选证据和岗位证据的对应关系。</p>
            </div>
            <span className="matching-section-count">{detail.matched_skills.length} 项</span>
          </header>
          {detail.matched_skills.length === 0 ? (
            <p className="matching-muted-copy">当前没有识别到已覆盖技能。</p>
          ) : (
            <div className="matching-disclosure-list">
              {detail.matched_skills.map((skill) => (
                <details key={skill.skill_id}>
                  <summary>
                    <span><strong>{skill.skill_name}</strong><small>{skillMatchTypeLabels[skill.match_type]}</small></span>
                    <b>{formatScore(skill.score)}</b>
                  </summary>
                  <div>
                    <p>{skill.candidate_evidence || '未提供候选人证据文本。'}</p>
                    <EvidenceIds ids={skill.job_evidence_ids} />
                  </div>
                </details>
              ))}
            </div>
          )}
        </section>

        <section className="matching-result-section" aria-labelledby="matching-advantages-heading">
          <header className="matching-section-heading">
            <div>
              <h3 id="matching-advantages-heading">候选优势</h3>
              <p>岗位未明确要求但可形成增量价值的能力。</p>
            </div>
            <span className="matching-section-count">{detail.advantage_skills.length} 项</span>
          </header>
          {detail.advantage_skills.length === 0 ? (
            <p className="matching-muted-copy">当前没有识别到额外优势技能。</p>
          ) : (
            <ul className="matching-advantage-list">
              {detail.advantage_skills.map((skill) => (
                <li key={skill.skill_id}>
                  <strong>{skill.skill_name}</strong>
                  <p>{skill.reason}</p>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      {isComplete && (
        <>
          <section className="matching-result-section" aria-labelledby="matching-recommendation-heading">
            <header className="matching-section-heading">
              <div>
                <h3 id="matching-recommendation-heading"><TriangleAlert size={17} aria-hidden="true" />改进建议</h3>
                <p>把差距转换为有优先级的行动项。</p>
              </div>
              {onOpenDevelopmentPlan && (
                <button
                  className="rw-button rw-button--quiet"
                  type="button"
                  onClick={() => onOpenDevelopmentPlan(
                    detail.match_id,
                    'recommendations',
                    recommendationState.status === 'success'
                      ? recommendationState.data.recommendation_id
                      : detail.recommendation_id ?? undefined,
                  )}
                >
                  打开完整建议<ArrowUpRight size={14} aria-hidden="true" />
                </button>
              )}
            </header>
            <RecommendationPanel
              matchId={detail.match_id}
              state={recommendationState}
              isGenerating={isGeneratingRecommendation}
              generationError={recommendationGenerationError}
              onGenerate={onGenerateRecommendation}
              onReload={onReloadDerived}
            />
          </section>

          <section className="matching-result-section" aria-labelledby="matching-path-heading">
            <header className="matching-section-heading">
              <div>
                <h3 id="matching-path-heading"><BookOpen size={17} aria-hidden="true" />学习路径</h3>
                <p>按时间预算组织技能学习和项目交付。</p>
              </div>
              {onOpenDevelopmentPlan && (
                <button
                  className="rw-button rw-button--quiet"
                  type="button"
                  onClick={() => onOpenDevelopmentPlan(
                    detail.match_id,
                    'learning-path',
                    learningPathState.status === 'success'
                      ? learningPathState.data.learning_path_id
                      : detail.learning_path_id ?? undefined,
                  )}
                >
                  打开完整路径<ArrowUpRight size={14} aria-hidden="true" />
                </button>
              )}
            </header>
            <LearningPathPanel
              matchId={detail.match_id}
              state={learningPathState}
              timeBudgetWeeks={timeBudgetWeeks}
              weeklyHours={weeklyHours}
              formError={learningPathFormError}
              isGenerating={isGeneratingLearningPath}
              onTimeBudgetWeeksChange={onTimeBudgetWeeksChange}
              onWeeklyHoursChange={onWeeklyHoursChange}
              onGenerate={onGenerateLearningPath}
              onReload={onReloadDerived}
            />
          </section>
        </>
      )}
    </article>
  )
}

function MatchingPageContent({
  initialMatchId,
  initialResumeId,
  canUseResume,
  onMatchSelected,
  onMatchClosed,
  onOpenResume,
  onOpenDevelopmentPlan,
}: MatchingPageContentProps) {
  const [isComposerOpen, setIsComposerOpen] = useState(
    () => !initialMatchId || Boolean(initialResumeId),
  )
  const [jobsState, setJobsState] = useState<JobsState>({ status: 'loading' })
  const [jobsVersion, setJobsVersion] = useState(0)
  const [jobKeywordInput, setJobKeywordInput] = useState('')
  const [jobKeyword, setJobKeyword] = useState('')
  const [targetJobId, setTargetJobId] = useState('')
  const [jobDetailState, setJobDetailState] = useState<JobDetailState>({ status: 'idle' })
  const [candidateSource, setCandidateSource] = useState<CandidateSource>(
    canUseResume ? 'resume' : 'manual',
  )
  const [resumeId, setResumeId] = useState(initialResumeId ?? '')
  const [candidateName, setCandidateName] = useState('')
  const skillRowSequence = useRef(1)
  const [candidateSkills, setCandidateSkills] = useState<CandidateSkillDraft[]>([
    createSkillDraft('skill-row-0'),
  ])
  const [createState, setCreateState] = useState<CreateState>({ status: 'idle' })
  const [createFeedback, setCreateFeedback] = useState<string | null>(null)

  const [page, setPage] = useState(1)
  const [statusFilter, setStatusFilter] = useState<MatchStatus | ''>('')
  const [jobIdFilterInput, setJobIdFilterInput] = useState('')
  const [resumeIdFilterInput, setResumeIdFilterInput] = useState('')
  const [jobIdFilter, setJobIdFilter] = useState('')
  const [resumeIdFilter, setResumeIdFilter] = useState('')
  const [listVersion, setListVersion] = useState(0)
  const [listState, setListState] = useState<MatchListState>({ status: 'loading' })

  const [detailVersion, setDetailVersion] = useState(0)
  const [detailState, setDetailState] = useState<MatchDetailState>({ status: 'idle' })
  const [recommendationState, setRecommendationState] = useState<DerivedState<Recommendation>>({ status: 'idle' })
  const [learningPathState, setLearningPathState] = useState<DerivedState<LearningPath>>({ status: 'idle' })
  const [timeBudgetWeeks, setTimeBudgetWeeks] = useState('8')
  const [weeklyHours, setWeeklyHours] = useState('10')
  const [learningPathFormError, setLearningPathFormError] = useState<string | null>(null)
  const [recommendationGenerationError, setRecommendationGenerationError] = useState<string | null>(null)
  const [isGeneratingRecommendation, setIsGeneratingRecommendation] = useState(false)
  const [isGeneratingLearningPath, setIsGeneratingLearningPath] = useState(false)

  const composerRef = useRef<HTMLElement>(null)
  const createControllerRef = useRef<AbortController | null>(null)
  const recommendationControllerRef = useRef<AbortController | null>(null)
  const learningPathControllerRef = useRef<AbortController | null>(null)
  const detailPanelRef = useRef<HTMLElement | null>(null)
  const focusedMatchIdRef = useRef<string | null>(null)
  const activeMatchIdRef = useRef(initialMatchId)
  const activeCandidateSource: CandidateSource = canUseResume ? candidateSource : 'manual'

  useEffect(() => {
    activeMatchIdRef.current = initialMatchId
  }, [initialMatchId])

  useEffect(() => {
    if (!initialMatchId || focusedMatchIdRef.current === initialMatchId) return
    focusedMatchIdRef.current = initialMatchId
    if (
      typeof window.matchMedia !== 'function' ||
      !window.matchMedia('(max-width: 860px)').matches
    ) return

    const frame = window.requestAnimationFrame(() => {
      detailPanelRef.current?.focus({ preventScroll: true })
      detailPanelRef.current?.scrollIntoView({ block: 'start' })
    })
    return () => window.cancelAnimationFrame(frame)
  }, [initialMatchId])

  useEffect(() => {
    const controller = new AbortController()
    void getJobs({
      pageSize: 100,
      keyword: jobKeyword || undefined,
      status: 'published',
      signal: controller.signal,
    })
      .then((data) => {
        if (!controller.signal.aborted) setJobsState({ status: 'success', data })
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setJobsState({ status: 'error', message: getMatchingErrorMessage(error) })
        }
      })
    return () => controller.abort()
  }, [jobKeyword, jobsVersion])

  useEffect(() => {
    if (!targetJobId) return
    const controller = new AbortController()
    const requestedJobId = targetJobId
    void getJob(requestedJobId, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setJobDetailState({ status: 'success', jobId: requestedJobId, data })
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setJobDetailState({
            status: 'error',
            jobId: requestedJobId,
            message: getMatchingErrorMessage(error),
          })
        }
      })
    return () => controller.abort()
  }, [targetJobId])

  useEffect(() => {
    const controller = new AbortController()
    void getMatches({
      page,
      pageSize: 20,
      jobId: jobIdFilter || undefined,
      resumeId: resumeIdFilter || undefined,
      status: statusFilter || undefined,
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
  }, [jobIdFilter, listVersion, page, resumeIdFilter, statusFilter])

  useEffect(() => {
    recommendationControllerRef.current?.abort()
    learningPathControllerRef.current?.abort()

    if (!initialMatchId) {
      return
    }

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
          setDetailState({
            status: 'error',
            matchId: requestedMatchId,
            message: getMatchingErrorMessage(error),
          })
        }
      })

    void getMatchRecommendation(requestedMatchId, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted && activeMatchIdRef.current === requestedMatchId) {
          setRecommendationState({ status: 'success', matchId: requestedMatchId, data })
        }
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted || activeMatchIdRef.current !== requestedMatchId) return
        setRecommendationState(
          isDerivedResultMissing(error)
            ? { status: 'absent', matchId: requestedMatchId }
            : { status: 'error', matchId: requestedMatchId, message: getMatchingErrorMessage(error) },
        )
      })

    void getMatchLearningPath(requestedMatchId, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted && activeMatchIdRef.current === requestedMatchId) {
          setLearningPathState({ status: 'success', matchId: requestedMatchId, data })
          setTimeBudgetWeeks(String(data.requested_time_budget_weeks ?? (data.total_weeks > 0 ? data.total_weeks : 8)))
          setWeeklyHours(String(data.weekly_hours ?? 10))
        }
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted || activeMatchIdRef.current !== requestedMatchId) return
        setLearningPathState(
          isDerivedResultMissing(error)
            ? { status: 'absent', matchId: requestedMatchId }
            : { status: 'error', matchId: requestedMatchId, message: getMatchingErrorMessage(error) },
        )
      })

    return () => controller.abort()
  }, [detailVersion, initialMatchId])

  useEffect(() => () => {
    createControllerRef.current?.abort()
    recommendationControllerRef.current?.abort()
    learningPathControllerRef.current?.abort()
  }, [])

  function updateCandidateSkill(
    rowId: string,
    field: keyof Omit<CandidateSkillDraft, 'rowId'>,
    value: string,
  ) {
    setCandidateSkills((current) => current.map((skill) => (
      skill.rowId === rowId ? { ...skill, [field]: value } : skill
    )))
  }

  function addCandidateSkill() {
    const rowId = `skill-row-${skillRowSequence.current}`
    skillRowSequence.current += 1
    setCandidateSkills((current) => [...current, createSkillDraft(rowId)])
  }

  function removeCandidateSkill(rowId: string) {
    setCandidateSkills((current) => {
      const remaining = current.filter((skill) => skill.rowId !== rowId)
      return remaining.length > 0 ? remaining : [createSkillDraft(`skill-row-${skillRowSequence.current++}`)]
    })
  }

  async function handleCreateMatch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (createState.status === 'submitting' || createControllerRef.current) return

    if (!targetJobId) {
      setCreateState({ status: 'error', message: '请选择一个已发布岗位。' })
      return
    }
    if (visibleJobDetail.status !== 'success') {
      setCreateState({ status: 'error', message: '请等待岗位要求读取完成后再开始匹配。' })
      return
    }
    if (visibleJobDetail.data.status !== 'published') {
      setCreateState({ status: 'error', message: '只能使用已发布岗位创建匹配诊断。' })
      return
    }
    if (activeCandidateSource === 'resume' && !resumeId.trim()) {
      setCreateState({ status: 'error', message: '请输入已完成解析的简历 ID。' })
      return
    }
    if (activeCandidateSource === 'manual') {
      const skillError = validateCandidateSkills(candidateSkills)
      if (skillError) {
        setCreateState({ status: 'error', message: skillError })
        return
      }
    }

    const controller = new AbortController()
    createControllerRef.current = controller
    setCreateState({ status: 'submitting' })
    setCreateFeedback(null)

    try {
      const result = await createMatch({
        target_job_id: targetJobId,
        ...(candidateName.trim() ? { candidate_name: candidateName.trim() } : {}),
        ...(activeCandidateSource === 'resume'
          ? { resume_id: resumeId.trim() }
          : { candidate_skills: normalizeCandidateSkills(candidateSkills) }),
        options: {
          include_recommendations: false,
          include_learning_path: false,
        },
      }, controller.signal)

      if (controller.signal.aborted) return
      const [recommendationResult, learningPathResult] = await Promise.allSettled([
        createRecommendation({
          match_id: result.match_id,
          target_job_id: result.target_job_id,
        }, controller.signal),
        createLearningPath({
          match_id: result.match_id,
          target_job_id: result.target_job_id,
          time_budget_weeks: 8,
          weekly_hours: 10,
        }, controller.signal),
      ])
      if (controller.signal.aborted) return

      activeMatchIdRef.current = result.match_id
      if (recommendationResult.status === 'fulfilled') {
        setRecommendationState({
          status: 'success',
          matchId: result.match_id,
          data: recommendationResult.value,
        })
      }
      if (learningPathResult.status === 'fulfilled') {
        setLearningPathState({
          status: 'success',
          matchId: result.match_id,
          data: learningPathResult.value,
        })
      }

      const failedDerivedLabels = [
        recommendationResult.status === 'rejected' ? '改进建议' : null,
        learningPathResult.status === 'rejected' ? '学习路径' : null,
      ].filter((label): label is string => Boolean(label))
      setCreateState({ status: 'idle' })
      setCreateFeedback(
        failedDerivedLabels.length === 0
          ? `匹配诊断 ${result.match_id}、改进建议与学习路径已完成。`
          : `匹配诊断 ${result.match_id} 已完成；${failedDerivedLabels.join('、')}可在详情中重试。`,
      )
      setIsComposerOpen(false)
      setListVersion((version) => version + 1)
      onMatchSelected(result.match_id)
    } catch (error) {
      if (!controller.signal.aborted) {
        setCreateState({ status: 'error', message: getMatchingErrorMessage(error) })
      }
    } finally {
      if (createControllerRef.current === controller) createControllerRef.current = null
    }
  }

  async function handleGenerateRecommendation() {
    const matchId = initialMatchId
    if (!matchId || isGeneratingRecommendation || recommendationControllerRef.current) return
    const targetJobId = detailState.status === 'success' && detailState.matchId === matchId
      ? detailState.data.target_job_id
      : null
    if (!targetJobId) {
      setRecommendationGenerationError('请等待匹配详情读取完成后再生成建议。')
      return
    }
    const controller = new AbortController()
    recommendationControllerRef.current = controller
    setRecommendationGenerationError(null)
    setIsGeneratingRecommendation(true)
    try {
      const data = await createRecommendation({
        match_id: matchId,
        target_job_id: targetJobId,
      }, controller.signal)
      if (!controller.signal.aborted && activeMatchIdRef.current === matchId) {
        setRecommendationState({ status: 'success', matchId, data })
      }
    } catch (error) {
      if (!controller.signal.aborted && activeMatchIdRef.current === matchId) {
        setRecommendationGenerationError(`生成失败：${getMatchingErrorMessage(error)}`)
      }
    } finally {
      if (recommendationControllerRef.current === controller) {
        recommendationControllerRef.current = null
        setIsGeneratingRecommendation(false)
      }
    }
  }

  async function handleGenerateLearningPath() {
    const matchId = initialMatchId
    if (!matchId || isGeneratingLearningPath || learningPathControllerRef.current) return
    const targetJobId = detailState.status === 'success' && detailState.matchId === matchId
      ? detailState.data.target_job_id
      : null
    if (!targetJobId) {
      setLearningPathFormError('请等待匹配详情读取完成后再生成学习路径。')
      return
    }
    const weeks = Number(timeBudgetWeeks)
    const hours = Number(weeklyHours)
    if (!Number.isInteger(weeks) || weeks < 1 || weeks > 52) {
      setLearningPathFormError('计划周期必须在 1-52 周之间。')
      return
    }
    if (!Number.isInteger(hours) || hours < 1 || hours > 60) {
      setLearningPathFormError('每周投入必须在 1-60 小时之间。')
      return
    }

    setLearningPathFormError(null)
    const controller = new AbortController()
    learningPathControllerRef.current = controller
    setIsGeneratingLearningPath(true)
    try {
      const data = await createLearningPath({
        match_id: matchId,
        target_job_id: targetJobId,
        time_budget_weeks: weeks,
        weekly_hours: hours,
      }, controller.signal)
      if (!controller.signal.aborted && activeMatchIdRef.current === matchId) {
        setLearningPathState({ status: 'success', matchId, data })
      }
    } catch (error) {
      if (!controller.signal.aborted && activeMatchIdRef.current === matchId) {
        setLearningPathFormError(`生成失败：${getMatchingErrorMessage(error)}`)
      }
    } finally {
      if (learningPathControllerRef.current === controller) {
        learningPathControllerRef.current = null
        setIsGeneratingLearningPath(false)
      }
    }
  }

  const visibleDetailState: MatchDetailState = initialMatchId
    ? ('matchId' in detailState && detailState.matchId === initialMatchId
        ? detailState
        : { status: 'loading', matchId: initialMatchId })
    : { status: 'idle' }
  const visibleJobDetail = targetJobId && 'jobId' in jobDetailState && jobDetailState.jobId === targetJobId
    ? jobDetailState
    : targetJobId
      ? { status: 'loading' as const, jobId: targetJobId }
      : { status: 'idle' as const }

  return (
    <section className="resource-page matching-page" aria-labelledby="matching-heading">
      <ResourcePageHeader
        icon={Target}
        headingId="matching-heading"
        eyebrow="Talent fit"
        title="人岗匹配与能力差距"
        description="从真实岗位与简历或人工技能出发，形成可追溯的匹配诊断、改进建议和学习路径。"
        actions={
          <button
            className="rw-button rw-button--primary"
            type="button"
            aria-expanded={isComposerOpen}
            aria-controls="matching-composer"
            onClick={() => {
              setIsComposerOpen((open) => !open)
              window.requestAnimationFrame(() => composerRef.current?.focus())
            }}
          >
            <Plus size={16} aria-hidden="true" />新建诊断
          </button>
        }
      />

      {createFeedback && (
        <ResourceFeedback tone="success" title="诊断已创建">{createFeedback}</ResourceFeedback>
      )}

      {isComposerOpen && (
        <section
          id="matching-composer"
          className="matching-composer"
          aria-labelledby="matching-composer-heading"
          ref={composerRef}
          tabIndex={-1}
        >
          <header className="matching-composer__header">
            <div>
              <h2 id="matching-composer-heading">创建匹配诊断</h2>
              <p>选择一个已发布岗位，再从简历或人工技能中选择唯一候选来源。</p>
            </div>
            <button className="rw-icon-button" type="button" onClick={() => setIsComposerOpen(false)} aria-label="收起创建诊断" title="收起创建诊断">
              <X size={17} aria-hidden="true" />
            </button>
          </header>

          <form className="matching-composer__form" onSubmit={handleCreateMatch}>
            <fieldset className="matching-composer__group">
              <legend><BriefcaseBusiness size={16} aria-hidden="true" />目标岗位</legend>
              <div className="matching-job-search">
                <label>
                  <span>搜索已发布岗位</span>
                  <input
                    value={jobKeywordInput}
                    onChange={(event) => setJobKeywordInput(event.target.value)}
                    placeholder="岗位名称"
                  />
                </label>
                <button className="rw-button" type="button" onClick={() => setJobKeyword(jobKeywordInput.trim())}>
                  <Search size={15} aria-hidden="true" />搜索
                </button>
                <button className="rw-icon-button" type="button" onClick={() => setJobsVersion((version) => version + 1)} aria-label="刷新岗位列表" title="刷新岗位列表">
                  <RefreshCw size={16} aria-hidden="true" />
                </button>
              </div>

              {jobsState.status === 'loading' && <ResourceFeedback tone="loading">正在读取已发布岗位。</ResourceFeedback>}
              {jobsState.status === 'error' && (
                <ResourceFeedback tone="error" title="岗位列表不可用">{jobsState.message}</ResourceFeedback>
              )}
              {jobsState.status === 'success' && (
                <label className="matching-field">
                  <span>目标岗位</span>
                  <select value={targetJobId} onChange={(event) => setTargetJobId(event.target.value)} required>
                    <option value="">请选择岗位</option>
                    {jobsState.data.items.map((job) => (
                      <option key={job.job_id} value={job.job_id}>{job.job_name}</option>
                    ))}
                  </select>
                  <small>
                    {jobsState.data.items.length === 0
                      ? '没有符合条件的已发布岗位。'
                      : `当前可选 ${jobsState.data.total} 个已发布岗位。`}
                  </small>
                </label>
              )}

              {visibleJobDetail.status === 'loading' && <p className="matching-inline-status">正在读取岗位要求。</p>}
              {visibleJobDetail.status === 'error' && <p className="matching-form-error" role="alert">{visibleJobDetail.message}</p>}
              {visibleJobDetail.status === 'success' && (
                <div className="matching-job-preview">
                  <strong>{visibleJobDetail.data.job_name}</strong>
                  <span>{visibleJobDetail.data.field}，{visibleJobDetail.data.level}</span>
                  <p>{visibleJobDetail.data.definition}</p>
                  <small>
                    必备技能 {visibleJobDetail.data.required_skills.length} 项，优选技能 {visibleJobDetail.data.preferred_skills.length} 项
                  </small>
                </div>
              )}
            </fieldset>

            <fieldset className="matching-composer__group">
              <legend><FileText size={16} aria-hidden="true" />候选来源</legend>
              <div className="matching-source-options" role="radiogroup" aria-label="候选来源">
                <label>
                  <input
                    type="radio"
                    name="candidate-source"
                    value="resume"
                    checked={activeCandidateSource === 'resume'}
                    disabled={!canUseResume}
                    onChange={() => setCandidateSource('resume')}
                  />
                  <span><strong>已解析简历</strong><small>{canUseResume ? '使用真实解析结果和技能映射' : '当前角色没有人岗分析权限'}</small></span>
                </label>
                <label>
                  <input
                    type="radio"
                    name="candidate-source"
                    value="manual"
                    checked={activeCandidateSource === 'manual'}
                    onChange={() => setCandidateSource('manual')}
                  />
                  <span><strong>人工技能</strong><small>按技能 ID 或名称录入候选能力</small></span>
                </label>
              </div>

              <label className="matching-field">
                <span>候选人名称（选填）</span>
                <input value={candidateName} onChange={(event) => setCandidateName(event.target.value)} maxLength={200} />
              </label>

              {activeCandidateSource === 'resume' ? (
                <label className="matching-field">
                  <span>简历 ID</span>
                  <input
                    value={resumeId}
                    onChange={(event) => setResumeId(event.target.value)}
                    placeholder="resume_xxx"
                    required
                  />
                  <small>系统没有伪造简历列表，请使用简历解析页返回的真实 ID。</small>
                </label>
              ) : (
                <div className="matching-manual-skills">
                  <header>
                    <div>
                      <strong>候选技能</strong>
                      <small>每项至少填写技能 ID 或技能名称。</small>
                    </div>
                    <button className="rw-button rw-button--quiet" type="button" onClick={addCandidateSkill}>
                      <Plus size={14} aria-hidden="true" />添加技能
                    </button>
                  </header>
                  <div className="matching-manual-skills__rows">
                    {candidateSkills.map((skill, index) => (
                      <fieldset key={skill.rowId} className="matching-skill-row">
                        <legend>技能 {index + 1}</legend>
                        <label><span>技能 ID</span><input value={skill.skillId} onChange={(event) => updateCandidateSkill(skill.rowId, 'skillId', event.target.value)} placeholder="skill_python" /></label>
                        <label><span>技能名称</span><input value={skill.skillName} onChange={(event) => updateCandidateSkill(skill.rowId, 'skillName', event.target.value)} placeholder="Python" /></label>
                        <label>
                          <span>证据来源</span>
                          <select
                            value={skill.source}
                            onChange={(event) => updateCandidateSkill(
                              skill.rowId,
                              'source',
                              event.target.value as CandidateSkillEvidenceSource,
                            )}
                          >
                            {Object.entries(candidateSkillEvidenceSourceLabels).map(([value, label]) => (
                              <option key={value} value={value}>{label}</option>
                            ))}
                          </select>
                        </label>
                        <label><span>熟练度（选填）</span><input value={skill.proficiencyLevel} onChange={(event) => updateCandidateSkill(skill.rowId, 'proficiencyLevel', event.target.value)} placeholder="如：熟练" /></label>
                        <label><span>经验年限（选填）</span><input type="number" min="0" step="0.5" inputMode="decimal" value={skill.yearsExperience} onChange={(event) => updateCandidateSkill(skill.rowId, 'yearsExperience', event.target.value)} placeholder="2.5" /></label>
                        <label className="matching-skill-row__evidence"><span>候选证据（选填）</span><textarea value={skill.evidence} onChange={(event) => updateCandidateSkill(skill.rowId, 'evidence', event.target.value)} placeholder="说明在项目或任职经历中的实际应用" rows={2} /></label>
                        <button className="rw-icon-button" type="button" onClick={() => removeCandidateSkill(skill.rowId)} aria-label={`删除技能 ${index + 1}`} title={`删除技能 ${index + 1}`}>
                          <Trash2 size={15} aria-hidden="true" />
                        </button>
                      </fieldset>
                    ))}
                  </div>
                  <p className="matching-manual-skills__note">
                    项目经历或任职经历需同时填写具体证据，才会计入项目经验或领域经验维度；技能清单只参与技能匹配。
                  </p>
                </div>
              )}
            </fieldset>

            <footer className="matching-composer__footer">
              <p>先完成匹配诊断，再调用现有接口生成改进建议和学习路径。</p>
              <button className="rw-button rw-button--primary" type="submit" disabled={createState.status === 'submitting'}>
                <Target size={15} aria-hidden="true" />
                {createState.status === 'submitting' ? '正在诊断' : '开始匹配'}
              </button>
            </footer>
            {createState.status === 'error' && <p className="matching-form-error matching-composer__error" role="alert">{createState.message}</p>}
          </form>
        </section>
      )}

      <div className="matching-browser">
        <aside className="matching-history" aria-labelledby="matching-history-heading">
          <header className="matching-history__header">
            <div>
              <h2 id="matching-history-heading">诊断记录</h2>
              <p>按最近创建时间排列。</p>
            </div>
            <button className="rw-icon-button" type="button" onClick={() => setListVersion((version) => version + 1)} aria-label="刷新诊断记录" title="刷新诊断记录">
              <RefreshCw size={16} aria-hidden="true" />
            </button>
          </header>

          <details className="matching-history-filter">
            <summary>筛选记录</summary>
            <form onSubmit={(event) => {
              event.preventDefault()
              setPage(1)
              setJobIdFilter(jobIdFilterInput.trim())
              setResumeIdFilter(resumeIdFilterInput.trim())
            }}>
              <label><span>状态</span><select value={statusFilter} onChange={(event) => { setPage(1); setStatusFilter(event.target.value as MatchStatus | '') }}><option value="">全部状态</option>{statusOptions.map((status) => <option key={status} value={status}>{matchStatusLabels[status]}</option>)}</select></label>
              <label><span>岗位 ID</span><input value={jobIdFilterInput} onChange={(event) => setJobIdFilterInput(event.target.value)} /></label>
              <label><span>简历 ID</span><input value={resumeIdFilterInput} onChange={(event) => setResumeIdFilterInput(event.target.value)} /></label>
              <button className="rw-button" type="submit">应用筛选</button>
            </form>
          </details>

          {listState.status === 'loading' && <ResourceFeedback tone="loading">正在读取诊断记录。</ResourceFeedback>}
          {listState.status === 'error' && (
            <ResourceFeedback tone="error" title="诊断记录不可用" action={<button className="rw-button" type="button" onClick={() => setListVersion((version) => version + 1)}>重试</button>}>
              {listState.message}
            </ResourceFeedback>
          )}
          {listState.status === 'success' && listState.data.items.length === 0 && (
            <ResourceEmpty title="暂无匹配诊断" description="创建第一条真实匹配诊断，结果会出现在这里。" />
          )}
          {listState.status === 'success' && listState.data.recovery_mode === 'exact_id_fallback' && (
            <ResourceFeedback tone="notice" title="当前为本机记录回读">
              服务端列表暂时不可用，仅显示此浏览器记录过 ID 且仍可读取的真实匹配；这里不是完整历史。
            </ResourceFeedback>
          )}
          {listState.status === 'success' && listState.data.items.length > 0 && (
            <ul className="matching-history-list">
              {listState.data.items.map((item) => (
                <MatchHistoryItem
                  key={item.match_id}
                  item={item}
                  isSelected={item.match_id === initialMatchId}
                  onSelect={() => {
                    activeMatchIdRef.current = item.match_id
                    recommendationControllerRef.current?.abort()
                    learningPathControllerRef.current?.abort()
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
              label="匹配诊断分页"
            />
          )}
        </aside>

        <section
          className="matching-detail-panel"
          aria-label="匹配详情"
          aria-busy={visibleDetailState.status === 'loading'}
          ref={detailPanelRef}
          tabIndex={-1}
        >
          {visibleDetailState.status === 'idle' && (
            <ResourceEmpty
              title="选择一条诊断"
              description="从左侧打开历史记录，或创建新的匹配诊断。"
              action={<button className="rw-button rw-button--primary" type="button" onClick={() => { setIsComposerOpen(true); window.requestAnimationFrame(() => composerRef.current?.focus()) }}><Plus size={15} aria-hidden="true" />新建诊断</button>}
            />
          )}
          {visibleDetailState.status === 'loading' && <ResourceFeedback tone="loading">正在读取匹配详情和派生结果。</ResourceFeedback>}
          {visibleDetailState.status === 'error' && (
            <ResourceFeedback tone="error" title="匹配详情不可用" action={<button className="rw-button" type="button" onClick={() => setDetailVersion((version) => version + 1)}>重新读取</button>}>
              {visibleDetailState.message}
            </ResourceFeedback>
          )}
          {visibleDetailState.status === 'success' && (
            <MatchResult
              detail={visibleDetailState.data}
              recommendationState={recommendationState}
              learningPathState={learningPathState}
              timeBudgetWeeks={timeBudgetWeeks}
              weeklyHours={weeklyHours}
              learningPathFormError={learningPathFormError}
              recommendationGenerationError={recommendationGenerationError}
              isGeneratingRecommendation={isGeneratingRecommendation}
              isGeneratingLearningPath={isGeneratingLearningPath}
              onTimeBudgetWeeksChange={(value) => { setTimeBudgetWeeks(value); setLearningPathFormError(null) }}
              onWeeklyHoursChange={(value) => { setWeeklyHours(value); setLearningPathFormError(null) }}
              onClose={onMatchClosed}
              onRefresh={() => setDetailVersion((version) => version + 1)}
              onOpenResume={onOpenResume}
              onOpenDevelopmentPlan={onOpenDevelopmentPlan}
              onGenerateRecommendation={() => void handleGenerateRecommendation()}
              onGenerateLearningPath={() => void handleGenerateLearningPath()}
              onReloadDerived={() => setDetailVersion((version) => version + 1)}
            />
          )}
        </section>
      </div>
    </section>
  )
}

export function MatchingPage({ canAnalyze = true, ...props }: MatchingPageProps) {
  if (!canAnalyze) {
    return (
      <section className="resource-page matching-page" aria-labelledby="matching-heading">
        <ResourcePageHeader
          icon={Target}
          headingId="matching-heading"
          eyebrow="Talent fit"
          title="人岗匹配与能力差距"
          description="从真实岗位与候选证据形成可追溯的匹配诊断。"
        />
        <ResourceFeedback tone="notice" title="当前角色没有人岗分析权限">
          请联系工作区管理员授予分析权限；页面不会发送匹配、建议或学习路径请求。
        </ResourceFeedback>
      </section>
    )
  }
  return <MatchingPageContent {...props} />
}
