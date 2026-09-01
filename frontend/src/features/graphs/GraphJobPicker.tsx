/**
 * 侧栏的岗位下钻面板。
 *
 * 从 GraphExplorer 拆出来的原因是计数：这块界面同时要说清「本页显示了多少」
 * 「整个筛选结果共多少」「关键词是什么」「无命中时是没有岗位还是没有匹配」，
 * 四个事实纠缠在一起，混在一个 500 行的组件里没人看得出它们有没有对齐。
 *
 * 这里只负责呈现，取数与防抖都在宿主：面板不知道请求长什么样，宿主不知道
 * 空态该写哪句话。
 */

import { Search } from 'lucide-react'

import {
  ResourceEmpty,
  ResourceFeedback,
  ResourcePagination,
} from '../../components/workspace/ResourceWorkspace.tsx'
import { GraphApiErrorNotice } from './GraphApiErrorNotice.tsx'
import { jobMeta, jobTitle } from './jobLabels.ts'
import type { JobPage, JobSummary } from '../jobs/api.ts'
import { useUiLanguage } from '../../i18n/uiLanguage.ts'

export type GraphJobPickerProps = {
  /** 输入框里的原始文本（未防抖）。 */
  query: string
  onQueryChange: (value: string) => void
  /** 已经生效、真正发给服务端的那个关键词，空态文案按它写。 */
  appliedQuery: string
  page: JobPage | null
  isLoading: boolean
  hasFailed: boolean
  error: unknown
  onRetry: () => void
  selectedJobId: string
  onSelectJob: (job: JobSummary) => void
  onChangePage: (next: number) => void
}

function GraphJobPickerEmpty({
  appliedQuery,
  page,
  onChangePage,
}: {
  appliedQuery: string
  page: JobPage
  onChangePage: (next: number) => void
}) {
  const { text } = useUiLanguage()
  if (page.total === 0) {
    return appliedQuery === '' ? (
      <ResourceEmpty
        headingLevel={4}
        title={text('当前领域没有岗位', 'This field has no jobs')}
        description={text('该领域暂时没有可下钻的岗位节点。', 'This field has no job nodes to explore.')}
      />
    ) : (
      <ResourceEmpty
        headingLevel={4}
        title={text('没有匹配岗位', 'No matching jobs')}
        description={`${text('该领域没有匹配', 'No jobs in this field match')} 「${appliedQuery}」.`}
      />
    )
  }

  return (
    <ResourceEmpty
      headingLevel={4}
      title={text('这一页没有岗位', 'No jobs on this page')}
      description={text('匹配结果不足以铺满当前页码，请回到第一页。', 'The matching results do not reach this page. Return to the first page.')}
      action={(
        <button type="button" onClick={() => onChangePage(1)}>
          {text('回到第一页', 'Back to first page')}
        </button>
      )}
    />
  )
}

export function GraphJobPicker({
  query,
  onQueryChange,
  appliedQuery,
  page,
  isLoading,
  hasFailed,
  error,
  onRetry,
  selectedJobId,
  onSelectJob,
  onChangePage,
}: GraphJobPickerProps) {
  const { text } = useUiLanguage()
  const jobs = page?.items ?? []

  return (
    <div className="graph-explorer__source-content">
      <div className="graph-explorer__source-heading">
        <span>{text('岗位入口', 'Job entry points')}</span>
        <span className="graph-explorer__source-heading-actions">
          {page !== null && (
            /*
             * 两个数字缺一不可：只写「共 N 项」时，输入关键词后计数纹丝不动；
             * 只写当前条数时，用户不知道翻页还剩多少。
             */
            <small className="graph-explorer__source-count">
              {text('显示', 'Showing')} {jobs.length}
              <span className="graph-explorer__source-count-total">
                {' '}/ {text('共', 'total')} {page.total}
              </span>
            </small>
          )}
          {/* 搜索框始终渲染：旧实现只在 total > 12 时才给入口，小领域根本搜不了。 */}
          <label className="graph-explorer__inline-search">
            <Search size={13} aria-hidden="true" />
            <span className="sr-only">{text('筛选岗位列表', 'Filter job list')}</span>
            <input
              type="search"
              aria-label={text('筛选岗位列表', 'Filter job list')}
              placeholder={text('筛选岗位', 'Filter jobs')}
              value={query}
              onChange={(event) => onQueryChange(event.target.value)}
            />
          </label>
        </span>
      </div>

      {isLoading && (
        <ResourceFeedback tone="loading">{text('正在读取岗位列表……', 'Loading job list…')}</ResourceFeedback>
      )}
      {hasFailed && (
        <GraphApiErrorNotice
          error={error}
          classifyOptions={{ resource: text('岗位列表', 'job list') }}
          onRetry={onRetry}
        />
      )}
      {page !== null && jobs.length === 0 && (
        <GraphJobPickerEmpty
          appliedQuery={appliedQuery}
          page={page}
          onChangePage={onChangePage}
        />
      )}
      {jobs.length > 0 && (
        <ul className="graph-explorer__drilldown-list graph-explorer__job-list">
          {jobs.map((job) => (
            <li key={job.job_id}>
              <button
                type="button"
                className={selectedJobId === job.job_id ? 'is-selected' : undefined}
                aria-pressed={selectedJobId === job.job_id}
                onClick={() => onSelectJob(job)}
              >
                <strong>{jobTitle(job)}</strong>
                <span>{jobMeta(job)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {page !== null && (page.page > 1 || page.has_next) && (
        <ResourcePagination
          page={page.page}
          total={page.total}
          hasNext={page.has_next}
          label={text('图谱岗位分页', 'Graph job pagination')}
          onPrevious={() => onChangePage(Math.max(1, page.page - 1))}
          onNext={() => onChangePage(page.page + 1)}
        />
      )}
    </div>
  )
}
