import { useCallback, useId, useMemo, useState } from 'react'
import { Check, RefreshCw, Sparkles, X } from 'lucide-react'
import { ApiRequestError } from '../../api/client.ts'
import { usePanel } from '../../components/data-display/index.ts'
import {
  ResourceEmpty,
  ResourceFeedback,
  ResourcePageHeader,
  ResourcePagination,
} from '../../components/workspace/ResourceWorkspace.tsx'
import {
  analyzeEmergingRoles,
  editEmergingRoleCandidate,
  getEmergingRoleCandidate,
  listEmergingRoleCandidates,
  type EmergingRoleAnalyzeData,
  type EmergingRoleCandidateDetail,
  type EmergingRoleStatus,
} from './api.ts'
import './EmergingJobsPage.css'

const pageSize = 20

const emergingRoleStatusLabels: Record<EmergingRoleStatus, string> = {
  draft: '待复核',
  needs_review: '待复核',
  approved: '已采纳',
  rejected: '已驳回',
  published: '已发布',
}

/**
 * 可排序的数值列。
 *
 * 这几个数正是「该采纳哪一条」的判断依据。把它们排成列、右对齐、等宽数字，一眼就能
 * 比出来；之前竖排卡片的写法恰恰让最该对齐的东西对不齐。
 */
type SortKey = 'novelty' | 'coherence' | 'growing_share' | 'member_count'

export type EmergingJobsPageProps = {
  /** 镜像后端对 analyze 与 PATCH 的 catalog.edit 守卫；服务端始终是最终权威。 */
  canReview?: boolean | undefined
}

function describeError(error: unknown, fallback: string): string {
  if (error instanceof ApiRequestError) {
    if (error.status === 403) return '当前角色没有这项操作的权限。'
    if (error.status === 404) return '这条候选已经不存在，请刷新列表。'
    return error.message
  }
  if (error instanceof Error) return error.message
  return fallback
}

function formatRatio(value: number): string {
  return `${Math.round(value * 100)}%`
}

function statusTone(status: EmergingRoleStatus): 'good' | 'bad' | null {
  if (status === 'approved' || status === 'published') return 'good'
  if (status === 'rejected') return 'bad'
  return null
}

function StatusPill({ status }: { status: EmergingRoleStatus }) {
  const tone = statusTone(status)
  return (
    <span className="rw-picker__pill" {...(tone ? { 'data-tone': tone } : {})}>
      {emergingRoleStatusLabels[status] ?? status}
    </span>
  )
}

export function EmergingJobsPage({ canReview = false }: EmergingJobsPageProps) {
  const [page, setPage] = useState(1)
  /*
   * 列表和详情各自一个刷新令牌。复核成功后 PATCH 已经返回了最新的候选，只有列表里
   * 的状态角标需要重读；共用一个令牌会让详情立刻发起一次多余的 GET，并把刚拿到的
   * 结果覆盖回去。
   */
  const [listToken, setListToken] = useState(0)
  const [detailToken, setDetailToken] = useState(0)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  /** 复核成功后 PATCH 返回的最新候选。只有 id 对得上当前选中项时才生效。 */
  const [reviewed, setReviewed] = useState<EmergingRoleCandidateDetail | null>(null)
  const [analysis, setAnalysis] = useState<EmergingRoleAnalyzeData | null>(null)
  const [analysisError, setAnalysisError] = useState<string | null>(null)
  const [isAnalyzing, setIsAnalyzing] = useState(false)
  const [reviewError, setReviewError] = useState<string | null>(null)
  const [pendingStatus, setPendingStatus] = useState<EmergingRoleStatus | null>(null)
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({
    key: 'novelty',
    desc: true,
  })
  const headingId = useId()

  const loadCandidates = useCallback(
    (signal: AbortSignal) => listEmergingRoleCandidates({ page, pageSize, signal }),
    [page],
  )
  const loadDetail = useCallback(
    (signal: AbortSignal) => (selectedId === null
      ? Promise.resolve(null)
      : getEmergingRoleCandidate(selectedId, signal)),
    [selectedId],
  )

  const list = usePanel(loadCandidates, listToken)
  const detail = usePanel(loadDetail, detailToken)

  const refresh = useCallback(() => {
    setReviewError(null)
    setReviewed(null)
    setListToken((token) => token + 1)
    setDetailToken((token) => token + 1)
  }, [])

  async function runAnalysis() {
    setIsAnalyzing(true)
    setAnalysisError(null)
    try {
      // 后端同步返回运行摘要，不排队；拿到结果直接刷新候选池即可。
      const data = await analyzeEmergingRoles()
      setAnalysis(data)
      setPage(1)
      refresh()
    } catch (error: unknown) {
      setAnalysisError(describeError(error, '发现分析没有跑起来'))
    } finally {
      setIsAnalyzing(false)
    }
  }

  async function review(candidateId: string, status: EmergingRoleStatus) {
    setPendingStatus(status)
    setReviewError(null)
    try {
      const updated = await editEmergingRoleCandidate(candidateId, { status })
      setReviewed(updated)
      // 列表里的状态角标必须跟着变，否则复核完还停在「待复核」。
      setListToken((token) => token + 1)
    } catch (error: unknown) {
      setReviewError(describeError(error, '复核结论没有保存成功'))
    } finally {
      setPendingStatus(null)
    }
  }

  const items = useMemo(() => {
    // 只对当前这一页排序：契约没有排序参数，跨页排序会骗人。
    const rows = [...(list.data?.items ?? [])]
    rows.sort((left, right) => {
      const delta = left[sort.key] - right[sort.key]
      return sort.desc ? -delta : delta
    })
    return rows
  }, [list.data, sort])

  // PATCH 的返回值比 GET 新，但只在它讲的是当前这条候选时才采信。
  const activeDetail = reviewed?.candidate_id === selectedId ? reviewed : detail.data

  function toggleSort(key: SortKey) {
    setSort((current) => (
      current.key === key ? { key, desc: !current.desc } : { key, desc: true }
    ))
  }

  function sortableHeader(key: SortKey, label: string) {
    const active = sort.key === key
    return (
      <th
        scope="col"
        className="is-numeric"
        {...(active
          ? ({ 'aria-sort': sort.desc ? 'descending' : 'ascending' } as const)
          : {})}
      >
        <button type="button" onClick={() => toggleSort(key)}>
          {label}
          <span className="rw-picker__sort" aria-hidden="true">
            {active ? (sort.desc ? '▼' : '▲') : '⇅'}
          </span>
        </button>
      </th>
    )
  }

  return (
    <section className="resource-page emerging-jobs-page" aria-labelledby={headingId}>
      <ResourcePageHeader
        icon={Sparkles}
        headingId={headingId}
        eyebrow="岗位工作流"
        title="新岗位发现"
        actions={(
          <>
            <button className="rw-button rw-button--quiet" type="button" onClick={refresh}>
              <RefreshCw size={15} aria-hidden="true" />刷新
            </button>
            {canReview && (
              <button
                className="rw-button rw-button--primary"
                type="button"
                disabled={isAnalyzing}
                onClick={() => { void runAnalysis() }}
              >
                <Sparkles size={15} aria-hidden="true" />
                {isAnalyzing ? '正在分析…' : '运行发现分析'}
              </button>
            )}
          </>
        )}
      />

      {/*
        说明文字不放进 ResourcePageHeader 的 context 槽：那个槽是右上角的紧凑元信息位
        （`.rw-header__side` 是 align-items: flex-end 的窄列），塞一整段话会挤在标题右边
        折成几行。整段说明按页面正文渲染。
      */}
      <p className="emerging-jobs-page__lead">
        对已发布岗位聚类，按各领域「多数派技能画像」识别新颖主题，产出待人工复核的新兴岗位候选。采纳只改候选状态，不会直接写进岗位库。
      </p>

      {analysisError && (
        <ResourceFeedback tone="error" title="发现分析失败">{analysisError}</ResourceFeedback>
      )}

      {analysis && (
        <dl className="emerging-jobs-run" role="group" aria-label="本轮发现分析结果">
          <div><dt>参与岗位</dt><dd>{analysis.listed_count}</dd></div>
          <div><dt>判为新颖</dt><dd>{analysis.novel_count}</dd></div>
          <div><dt>聚出主题</dt><dd>{analysis.cluster_count}</dd></div>
          <div><dt>产生候选</dt><dd>{analysis.candidate_count}</dd></div>
          <div><dt>新颖度阈值</dt><dd>{analysis.novelty_threshold}</dd></div>
          <div><dt>最小成员数</dt><dd>{analysis.min_cluster_members}</dd></div>
        </dl>
      )}

      {list.status === 'loading' && (
        <ResourceFeedback tone="loading" title="正在读取新岗位候选">请稍候</ResourceFeedback>
      )}
      {list.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title="新岗位候选不可用"
          action={<button className="rw-button" type="button" onClick={list.reload}>重试</button>}
        >
          {list.error}
        </ResourceFeedback>
      )}

      {list.status === 'ready' && items.length === 0 && (
        <ResourceEmpty
          title="还没有新岗位候选"
          description={canReview
            ? '运行一次发现分析，系统会从已发布岗位里聚类出待复核的新兴主题。'
            : '发现分析尚未产出候选。具备岗位编辑权限的成员可以发起一轮分析。'}
        />
      )}

      {list.status === 'ready' && items.length > 0 && (
        <>
          <div className="rw-picker">
            <table aria-label="新岗位候选">
              <thead>
                <tr>
                  <th scope="col"><span>候选</span></th>
                  <th scope="col"><span>领域线索</span></th>
                  {sortableHeader('member_count', '成员岗位')}
                  {sortableHeader('novelty', '新颖度')}
                  {sortableHeader('coherence', '内聚度')}
                  {sortableHeader('growing_share', '增长份额')}
                  <th scope="col"><span>状态</span></th>
                </tr>
              </thead>
              <tbody>
                {items.map((item) => (
                  <tr
                    key={item.candidate_id}
                    {...(item.candidate_id === selectedId
                      ? ({ 'aria-current': 'true' } as const)
                      : {})}
                  >
                    <td>
                      <button
                        type="button"
                        className="rw-picker__name"
                        onClick={() => setSelectedId(item.candidate_id)}
                      >
                        {item.name}
                      </button>
                    </td>
                    <td className="is-muted">{item.field_hint ?? '未归入领域'}</td>
                    <td className="is-numeric">{item.member_count}</td>
                    <td className="is-numeric">{formatRatio(item.novelty)}</td>
                    <td className="is-numeric">{formatRatio(item.coherence)}</td>
                    <td className="is-numeric">
                      {item.growing_share > 0 ? formatRatio(item.growing_share) : '—'}
                    </td>
                    <td><StatusPill status={item.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <ResourcePagination
            page={list.data?.page ?? 1}
            total={list.data?.total ?? 0}
            hasNext={list.data?.has_next ?? false}
            onPrevious={() => setPage((value) => Math.max(1, value - 1))}
            onNext={() => setPage((value) => value + 1)}
            label="新岗位候选分页"
          />

          <div aria-live="polite">
            {selectedId === null && (
              <p className="emerging-jobs-page__hint">
                从上表选择一条候选，查看它的成员岗位与技能画像，并记录复核结论。
              </p>
            )}
            {selectedId !== null && detail.status === 'loading' && activeDetail === null && (
              <ResourceFeedback tone="loading" title="正在读取候选详情">请稍候</ResourceFeedback>
            )}
            {selectedId !== null && detail.status === 'error' && (
              <ResourceFeedback tone="error" title="候选详情不可用">{detail.error}</ResourceFeedback>
            )}
            {selectedId !== null && activeDetail !== null && (
              <CandidateDetail
                detail={activeDetail}
                canReview={canReview}
                pendingStatus={pendingStatus}
                error={reviewError}
                onReview={(status) => { void review(activeDetail.candidate_id, status) }}
              />
            )}
          </div>
        </>
      )}
    </section>
  )
}

function CandidateDetail({
  detail,
  canReview,
  pendingStatus,
  error,
  onReview,
}: {
  detail: EmergingRoleCandidateDetail
  canReview: boolean
  pendingStatus: EmergingRoleStatus | null
  error: string | null
  onReview: (status: EmergingRoleStatus) => void
}) {
  const isDecided = detail.status === 'approved' || detail.status === 'rejected'

  return (
    <article className="rw-detail emerging-jobs-candidate">
      <header className="rw-detail__head">
        <div>
          <span className="rw-detail__kicker">新岗位候选</span>
          <h2>{detail.name}</h2>
        </div>
        <StatusPill status={detail.status} />
      </header>

      <p className="emerging-jobs-candidate__summary">{detail.summary}</p>

      <dl className="rw-detail__facts">
        <div><dt>领域线索</dt><dd>{detail.field_hint ?? '未归入领域'}</dd></div>
        <div><dt>新颖度</dt><dd>{formatRatio(detail.novelty)}</dd></div>
        <div><dt>内聚度</dt><dd>{formatRatio(detail.coherence)}</dd></div>
        <div><dt>成员岗位</dt><dd>{detail.member_count}</dd></div>
        <div>
          <dt>动态样本</dt>
          <dd>
            {detail.dynamic_sample_available
              ? `${detail.dynamic_evaluated_skills} 项技能有动态证据`
              : '本轮没有可用动态样本'}
          </dd>
        </div>
      </dl>

      <div className="rw-detail__columns">
        <section>
          <h3>技能画像</h3>
          {detail.skills.length > 0 ? (
            <ul className="emerging-jobs-candidate__list">
              {detail.skills.map((skill) => (
                <li key={skill.skill_id}>
                  <strong>{skill.name}</strong>
                  <small>
                    {skill.requirement_type} · 权重 {skill.weight.toFixed(2)} ·{' '}
                    {skill.member_count} 个成员岗位要求
                  </small>
                </li>
              ))}
            </ul>
          ) : <p>这条候选还没有解析出技能画像。</p>}
        </section>

        <section>
          <h3>成员岗位</h3>
          {detail.members.length > 0 ? (
            <ul className="emerging-jobs-candidate__list">
              {detail.members.map((member) => (
                <li key={member.job_id}>
                  <strong>{member.name}</strong>
                  <small>
                    {member.field} · 新颖度 {formatRatio(member.novelty)} · 权重{' '}
                    {member.weight.toFixed(2)}
                  </small>
                </li>
              ))}
            </ul>
          ) : <p>这条候选没有列出成员岗位。</p>}
        </section>
      </div>

      {error && (
        <ResourceFeedback tone="error" title="复核未保存">{error}</ResourceFeedback>
      )}

      <footer className="emerging-jobs-candidate__review">
        {canReview ? (
          <>
            <button
              className="rw-button rw-button--primary"
              type="button"
              disabled={pendingStatus !== null}
              onClick={() => onReview('approved')}
            >
              <Check size={15} aria-hidden="true" />
              {pendingStatus === 'approved' ? '正在采纳…' : '采纳为新岗位候选'}
            </button>
            <button
              className="rw-button"
              type="button"
              disabled={pendingStatus !== null}
              onClick={() => onReview('rejected')}
            >
              <X size={15} aria-hidden="true" />
              {pendingStatus === 'rejected' ? '正在驳回…' : '驳回'}
            </button>
            {isDecided && (
              <button
                className="rw-button rw-button--quiet"
                type="button"
                disabled={pendingStatus !== null}
                onClick={() => onReview('needs_review')}
              >
                退回待复核
              </button>
            )}
            <small>
              采纳只记录复核结论，不会自动写进岗位库；正式发布仍走岗位库的生成与发布流程。
            </small>
          </>
        ) : (
          <small>当前角色只能查看候选，复核需要岗位编辑权限。</small>
        )}
      </footer>
    </article>
  )
}
