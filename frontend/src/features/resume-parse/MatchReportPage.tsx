import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { ApiRequestError } from '../../api/client.ts'
import { generateLearningPlan, getMatchReport } from './api.ts'
import { formatPercent } from './format.ts'
import type {
  GapRequired,
  LearningPlanResult,
  MatchReport,
} from './types.ts'
import './resumeParseShared.css'
import './MatchReportPage.css'
import { useUiLanguage } from '../../i18n/uiLanguage.ts'

export type MatchReportPageProps = {
  reportId: string
  onOpenTalent: (talentId: string) => void
}

function errorText(error: unknown): string {
  if (error instanceof ApiRequestError) return error.message || '请求失败'
  if (error instanceof Error && error.message) return error.message
  return '服务暂时不可用，请稍后重试。'
}

function isAbortError(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError'
}

/** ISO 时间 → 「2026-08-27 10:41」（设计稿诊断时间格式）。解析失败原样返回。 */
function formatDateTimeMinute(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  const hours = String(date.getHours()).padStart(2, '0')
  const minutes = String(date.getMinutes()).padStart(2, '0')
  return `${year}-${month}-${day} ${hours}:${minutes}`
}

/*
 * 差距列折叠：超过 4 条即折叠为「… 其余 N 项 展开」。
 * 折叠后可见条数按设计稿文案定：单行条目（已具备/缺失）留 4 条，
 * 双行条目（待提升）留 3 条——与设计稿「… 其余 8 项 / … 其余 2 项」逐字对应。
 */
const gapFoldThreshold = 4

function foldGap<T>(
  items: T[],
  collapsedLimit: number,
  expanded: boolean,
): { visible: T[]; rest: number } {
  const folded = items.length > gapFoldThreshold
  return {
    visible: folded && !expanded ? items.slice(0, collapsedLimit) : items,
    rest: folded ? items.length - collapsedLimit : 0,
  }
}

/**
 * 必备 / 加分标签。required 为 null 表示这条匹配记录没有携带岗位要求标注
 * （历史记录），此时什么都不渲染——把未知画成「加分」就是在编结论。
 */
function GapTag({ required }: { required: GapRequired }) {
  const { text } = useUiLanguage()
  if (required === null) return null
  return (
    <span className={`rpx-report__tag rpx-report__tag--${required}`}>
      {required === 'must' ? text('必备', 'Required') : text('加分', 'Preferred')}
    </span>
  )
}

/**
 * 阶段明细的紧凑清单（学习主题 / 实练任务 / 验收标准 / 交付物）。
 * 规划引擎没产出这一项时整块不渲染——留一个空标题等于告诉读者「这里本该有东西」。
 */
function StageDetail({ label, items }: { label: string; items: string[] }) {
  if (items.length === 0) return null
  return (
    <div className="rpx-report__stage-detail">
      <span className="rpx-report__stage-detail-label">{label}</span>
      <ul className="rpx-report__stage-detail-list">
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </div>
  )
}

type GapTone = 'green' | 'amber' | 'red'

function GapColumn({
  tone,
  title,
  count,
  rest,
  expanded,
  onToggleExpand,
  children,
}: {
  tone: GapTone
  title: string
  count: number
  /** 折叠隐藏的条数；0 = 不显示折叠行。 */
  rest: number
  expanded: boolean
  onToggleExpand: () => void
  children: ReactNode
}) {
  const { text } = useUiLanguage()
  return (
    <section
      className={`rpx-report__gap-col rpx-report__gap-col--${tone}`}
      aria-label={title}
    >
      <header className="rpx-report__gap-head">
        <h2 className="rpx-report__gap-title">{title}</h2>
        <span className="rpx-report__gap-count">{`${count} ${text('项', 'items')}`}</span>
      </header>
      <div className="rpx-report__gap-body">
        <ul className="rpx-report__gap-list">{children}</ul>
        {rest > 0 && (
          <p className="rpx-report__fold">
            {text(`… 其余 ${rest} 项 `, `… ${rest} more `)}
            <button
              type="button"
              className="rpx-link"
              aria-expanded={expanded}
              onClick={onToggleExpand}
            >
              {expanded ? text('收起', 'Collapse') : text('展开', 'Expand')}
            </button>
          </p>
        )}
      </div>
    </section>
  )
}

/**
 * UI-W5 匹配诊断报告：头部候选人 ↔ 岗位、总分卡（综合分 + 四维权重）、
 * 差距三列（已具备/待提升/缺失，含图谱依据回溯）、学习路径三阶段时间线。
 */
export function MatchReportPage({ reportId, onOpenTalent }: MatchReportPageProps) {
  const { text } = useUiLanguage()
  const [report, setReport] = useState<MatchReport | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [reloadToken, setReloadToken] = useState(0)
  const [ownedExpanded, setOwnedExpanded] = useState(false)
  const [improveExpanded, setImproveExpanded] = useState(false)
  const [missingExpanded, setMissingExpanded] = useState(false)
  /** 展开图谱依据小卡的缺失项（README 状态：expandedGapItem）。 */
  const [evidenceSkill, setEvidenceSkill] = useState<string | null>(null)
  const [plan, setPlan] = useState<LearningPlanResult | null>(null)
  const [planPending, setPlanPending] = useState(false)
  const [planError, setPlanError] = useState('')

  // loading/loadError 的重置发生在触发方（初始值 / 重试按钮），effect 只做取数。
  useEffect(() => {
    const controller = new AbortController()
    getMatchReport(reportId, controller.signal)
      .then((data) => {
        setReport(data)
        setLoading(false)
      })
      .catch((error: unknown) => {
        if (isAbortError(error)) return
        setLoadError(errorText(error))
        setLoading(false)
      })
    return () => controller.abort()
  }, [reportId, reloadToken])

  const handleGeneratePlan = async () => {
    setPlanPending(true)
    setPlanError('')
    try {
      const generatedPlan = await generateLearningPlan(reportId)
      setPlan(generatedPlan)
    } catch (error) {
      setPlanError(errorText(error))
    } finally {
      setPlanPending(false)
    }
  }

  if (!report) {
    return (
      <div className="rpx rpx-report">
        {loading ? (
          <p className="rpx-loading">{text('诊断报告加载中…', 'Loading diagnosis report…')}</p>
        ) : (
          <p className="rpx-error">
            {loadError || text('诊断报告加载失败，请稍后重试。', 'Unable to load the diagnosis report. Try again later.')}{' '}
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

  const owned = foldGap(report.gaps.owned, 4, ownedExpanded)
  const improve = foldGap(report.gaps.improve, 3, improveExpanded)
  const missing = foldGap(report.gaps.missing, 4, missingExpanded)
  // 刚生成的计划优先于报告里的旧计划；整体替换而不是只挑 strategy/stages，
  // 否则来源标记会退回上一份计划的取值，把兜底方案说成 AI 规划。
  const displayedPath = plan ?? report.path

  return (
    <div className="rpx rpx-report">
      <header className="rpx-report__header">
        <h1 className="rpx-report__pair">
          <span className="rpx-report__pair-name">{report.talent_name}</span>
          <span className="rpx-report__pair-arrow" aria-hidden="true">
            ↔
          </span>
          <span className="rpx-report__pair-name">{report.job_name}</span>
        </h1>
        {report.graph_version !== null && (
          <span className="rpx-badge rpx-badge--gray">
            {`${text('图谱', 'Graph')} ${report.graph_version}`}
          </span>
        )}
        <span className="rpx-report__time">
          {`${text('诊断时间', 'Diagnosed')} ${formatDateTimeMinute(report.created_at)}`}
        </span>
        <div className="rpx-report__actions rpx-report__no-print">
          {/*
            * 报告归属人才线，人才画像就是它的上一级：这个按钮既是返回路径，
            * 也是换一个岗位重新匹配的入口（岗位在画像页选）。原来只写「更换
            * 岗位」，读者无法预期点下去会离开报告。
            */}
          <button
            type="button"
            className="rpx-btn"
            onClick={() => onOpenTalent(report.talent_id)}
          >
            {text('返回人才画像', 'Back to talent profile')}
          </button>
          <button
            type="button"
            className="rpx-btn rpx-btn--primary rpx-report__export"
            onClick={() => window.print()}
          >
            {text('导出报告 PDF', 'Export report PDF')}
          </button>
        </div>
      </header>

      <section className="rpx-report__summary" aria-label={text('综合匹配度', 'Overall match')}>
        <div className="rpx-report__score-block">
          <p className="rpx-report__score">
            <span className="rpx-report__score-value">{report.total_score}</span>
            <span className="rpx-report__score-denominator">/100</span>
          </p>
          <p className="rpx-report__score-label">{text('综合匹配度', 'Overall match')}</p>
          <span className="rpx-badge rpx-badge--amber rpx-report__verdict">
            {report.verdict}
          </span>
        </div>
        <div className="rpx-report__dims">
          {report.dims.map((dim) => (
            <div key={dim.key} className="rpx-report__dim">
              <div className="rpx-report__dim-head">
                <span className="rpx-report__dim-name">
                  <span className="rpx-report__dim-label">{dim.label}</span>
                  {dim.weight !== null && (
                    <span className="rpx-report__dim-weight">
                      {`${text('权重', 'Weight')} ${formatPercent(dim.weight, 0)}`}
                    </span>
                  )}
                </span>
                <span className="rpx-report__dim-score">{dim.score}</span>
              </div>
              <div
                className="rpx-report__dim-bar"
                role="progressbar"
                aria-label={dim.label}
                aria-valuenow={dim.score}
                aria-valuemin={0}
                aria-valuemax={100}
              >
                <div
                  className="rpx-report__dim-fill"
                  style={{ width: `${dim.score}%` }}
                />
              </div>
            </div>
          ))}
        </div>
      </section>

      <div className="rpx-report__gaps">
        <GapColumn
          tone="green"
          title={text('已具备', 'Owned')}
          count={report.gaps.owned.length}
          rest={owned.rest}
          expanded={ownedExpanded}
          onToggleExpand={() => setOwnedExpanded((value) => !value)}
        >
          {owned.visible.map((item) => (
            <li key={item.skill} className="rpx-report__gap-item">
              <div className="rpx-report__gap-row">
                <span
                  className="rpx-report__gap-icon rpx-report__gap-icon--green"
                  aria-hidden="true"
                >
                  ✓
                </span>
                <span className="rpx-report__gap-skill">{item.skill}</span>
                <span className="rpx-report__gap-note">{item.note}</span>
              </div>
            </li>
          ))}
        </GapColumn>

        <GapColumn
          tone="amber"
          title={text('待提升', 'Needs improvement')}
          count={report.gaps.improve.length}
          rest={improve.rest}
          expanded={improveExpanded}
          onToggleExpand={() => setImproveExpanded((value) => !value)}
        >
          {improve.visible.map((item) => (
            <li key={item.skill} className="rpx-report__gap-item">
              <div className="rpx-report__gap-row">
                <span
                  className="rpx-report__gap-icon rpx-report__gap-icon--amber"
                  aria-hidden="true"
                >
                  ↗
                </span>
                <span className="rpx-report__gap-skill">{item.skill}</span>
                <GapTag required={item.required} />
              </div>
              <div className="rpx-report__gap-sub">{item.note}</div>
            </li>
          ))}
        </GapColumn>

        <GapColumn
          tone="red"
          title={text('缺失', 'Missing')}
          count={report.gaps.missing.length}
          rest={missing.rest}
          expanded={missingExpanded}
          onToggleExpand={() => setMissingExpanded((value) => !value)}
        >
          {missing.visible.map((item) => (
            <li key={item.skill} className="rpx-report__gap-item">
              <div className="rpx-report__gap-row">
                <span
                  className="rpx-report__gap-icon rpx-report__gap-icon--red"
                  aria-hidden="true"
                >
                  ✕
                </span>
                <span className="rpx-report__gap-skill">{item.skill}</span>
                <GapTag required={item.required} />
              </div>
              <div className="rpx-report__gap-sub">
                {item.note}
                {item.jd_evidence_count !== null && (
                  <>
                    {' · '}
                    <button
                      type="button"
                      className="rpx-link"
                      aria-expanded={evidenceSkill === item.skill}
                      onClick={() =>
                        setEvidenceSkill((skill) =>
                          skill === item.skill ? null : item.skill,
                        )
                      }
                    >
                      {text(`图谱依据：${item.jd_evidence_count} 条 JD ›`, `Graph evidence: ${item.jd_evidence_count} JD items ›`)}
                    </button>
                  </>
                )}
              </div>
              {evidenceSkill === item.skill &&
                item.jd_evidence_count !== null && (
                  <div className="rpx-report__evidence">
                    <p className="rpx-report__evidence-main">
                      {text(
                        `「${item.skill}」在 ${item.jd_evidence_count} 条 JD 中被标注为必备要求 · 图谱 ${report.graph_version}`,
                        `“${item.skill}” is marked as required in ${item.jd_evidence_count} job descriptions · Graph ${report.graph_version}`,
                      )}
                    </p>
                  </div>
                )}
            </li>
          ))}
        </GapColumn>
      </div>

      {report.gaps.advantage.length > 0 && (
        <section
          className="rpx-report__advantage"
          aria-label={text('额外优势', 'Extra advantages')}
        >
          <header className="rpx-report__advantage-head">
            <h2 className="rpx-report__advantage-title">{text('额外优势', 'Extra advantages')}</h2>
            <span className="rpx-report__advantage-count">
              {`${report.gaps.advantage.length} ${text('项', 'items')}`}
            </span>
          </header>
          {/* 岗位没有要求、候选人却具备的技能。刻意不并进上面三列：那三列是岗位
              要求集合的划分，混进来会让「已具备」看起来覆盖了并不存在的要求。 */}
          <p className="rpx-report__advantage-hint">
            {text('岗位未要求，候选人具备；不计入上方三列的要求覆盖。', 'Not required by the job but present in the resume; excluded from the three requirement columns above.')}
          </p>
          <ul className="rpx-report__advantage-list">
            {report.gaps.advantage.map((item) => (
              <li key={item.skill} className="rpx-report__advantage-item">
                <span className="rpx-report__gap-skill">{item.skill}</span>
                <span className="rpx-report__gap-note">{item.note}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="rpx-report__path" aria-label={text('学习路径规划', 'Learning path planning')}>
        <header className="rpx-report__path-head">
          <h2 className="rpx-report__path-title">{text('学习路径规划', 'Learning path planning')}</h2>
          {displayedPath && (
            <span className="rpx-report__path-strategy">
              {displayedPath.strategy}
            </span>
          )}
          {displayedPath?.generator === 'evidence_fallback' && (
            <span
              className="rpx-badge rpx-badge--amber rpx-report__path-generator"
              title={
                displayedPath.generation_warning ??
                text(
                  '无可用规划模型，按既有证据拼出的保守方案',
                  'No planning model available; assembled conservatively from existing evidence',
                )
              }
            >
              {text('保守兜底方案', 'Conservative fallback plan')}
            </span>
          )}
          <button
            type="button"
            className="rpx-btn rpx-btn--primary rpx-report__path-generate rpx-report__no-print"
            disabled={planPending}
            onClick={() => void handleGeneratePlan()}
          >
            {text('生成详细学习计划', 'Generate detailed learning plan')}
          </button>
        </header>
        {plan && (
          <p className="rpx-report__plan-notice" role="status">
            {text(`已生成详细学习计划（${plan.learning_path_id}）`, `Detailed learning plan generated (${plan.learning_path_id})`)}
          </p>
        )}
        {planError && (
          <p className="rpx-report__plan-error" role="alert">
            {planError}
          </p>
        )}
        {displayedPath?.generation_warning && (
          <p className="rpx-report__plan-warning">
            {displayedPath.generation_warning}
          </p>
        )}
        {displayedPath ? (
          <ol className="rpx-report__stages">
            {displayedPath.stages.map((stage) => (
              <li key={stage.label} className="rpx-report__stage">
                <div className="rpx-report__stage-node">
                  <span className="rpx-report__stage-dot" aria-hidden="true" />
                  <span className="rpx-report__stage-label">{stage.label}</span>
                </div>
                <div className="rpx-report__stage-body">
                  <p className="rpx-report__stage-title">{stage.title}</p>
                  <p className="rpx-report__stage-content">{stage.content}</p>
                  <StageDetail
                    label={text('学习主题', 'Topics')}
                    items={stage.topics}
                  />
                  <StageDetail
                    label={text('实练任务', 'Tasks')}
                    items={stage.tasks}
                  />
                  <StageDetail
                    label={text('验收标准', 'Acceptance criteria')}
                    items={stage.acceptance_criteria}
                  />
                  <StageDetail
                    label={text('交付物', 'Deliverables')}
                    items={stage.deliverables}
                  />
                  {stage.retest_from !== null && stage.retest_to !== null ? (
                    <p className="rpx-report__stage-resources">
                      {text(`预估复测：${stage.retest_from} → `, `Estimated retest: ${stage.retest_from} → `)}
                      <span className="rpx-report__stage-retest">
                        {stage.retest_to}
                      </span>
                    </p>
                  ) : (
                    stage.resources && (
                      <p className="rpx-report__stage-resources">
                        {stage.resources}
                      </p>
                    )
                  )
                  }
                </div>
              </li>
            ))}
          </ol>
        ) : (
          <p className="rpx-report__plan-notice">{text('尚未生成学习路径', 'No learning path has been generated')}</p>
        )}
      </section>
    </div>
  )
}
