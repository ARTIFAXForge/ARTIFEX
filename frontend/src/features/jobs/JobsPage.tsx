import { useEffect, useState } from 'react'
import {
  ApiRequestError,
  formatApiRequestError,
} from '../../api/client'
import {
  getReviewStatusMeta,
  reviewStatusOrder,
} from '../reviews/reviewPresentation'
import {
  getJobs,
  type JobLevel,
  type JobPage,
  type JobReviewStatus,
} from './api'
import { JobDetail } from './JobDetail'
import {
  formatJobPercentage,
  formatJobTimestamp,
  getJobFieldLabel,
  getJobLevelLabel,
  jobLevelOptions,
} from './jobPresentation'
import './JobsPage.css'

type JobsState =
  | { status: 'loading' }
  | { status: 'success'; data: JobPage }
  | { status: 'error'; message: string }

function getJobsErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    return formatApiRequestError(error)
  }

  if (error instanceof TypeError) {
    return '无法连接岗位服务，请确认共享服务或后端已启动'
  }

  if (error instanceof Error) {
    return error.message
  }

  return '加载岗位列表时发生未知错误'
}

export function JobsPage() {
  const [keywordInput, setKeywordInput] = useState('')
  const [keyword, setKeyword] = useState('')
  const [levelFilter, setLevelFilter] = useState<JobLevel | ''>('')
  const [statusFilter, setStatusFilter] = useState<
    JobReviewStatus | ''
  >('')
  const [page, setPage] = useState(1)
  const [requestVersion, setRequestVersion] = useState(0)
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null)
  const [state, setState] = useState<JobsState>({ status: 'loading' })

  useEffect(() => {
    const controller = new AbortController()

    void getJobs({
      page,
      keyword: keyword || undefined,
      level: levelFilter || undefined,
      status: statusFilter || undefined,
      signal: controller.signal,
    })
      .then((data) => {
        if (!controller.signal.aborted) {
          setState({ status: 'success', data })
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setState({
            status: 'error',
            message: getJobsErrorMessage(error),
          })
        }
      })

    return () => controller.abort()
  }, [keyword, levelFilter, page, requestVersion, statusFilter])

  function reloadJobs() {
    setState({ status: 'loading' })
    setRequestVersion((version) => version + 1)
  }

  function applyKeyword() {
    const nextKeyword = keywordInput.trim()

    setState({ status: 'loading' })
    setPage(1)

    if (nextKeyword === keyword && page === 1) {
      setRequestVersion((version) => version + 1)
    } else {
      setKeyword(nextKeyword)
    }
  }

  function resetFilters() {
    const appliedFiltersAlreadyReset =
      keyword === '' &&
      levelFilter === '' &&
      statusFilter === '' &&
      page === 1

    setKeywordInput('')
    setKeyword('')
    setLevelFilter('')
    setStatusFilter('')
    setPage(1)
    setState({ status: 'loading' })

    if (appliedFiltersAlreadyReset) {
      setRequestVersion((version) => version + 1)
    }
  }

  return (
    <section
      className="workspace-page jobs-page"
      aria-labelledby="jobs-heading"
      aria-busy={state.status === 'loading'}
    >
      <header className="workspace-page__header jobs-page__header">
        <div>
          <p>岗位洞察</p>
          <h2 id="jobs-heading">岗位库</h2>
          <p>查看岗位定义、职责、应用场景和关联技能证据。</p>
        </div>
        <span>只读视图</span>
      </header>

      <form
        className="workspace-panel workspace-toolbar jobs-filter"
        onSubmit={(event) => {
          event.preventDefault()
          applyKeyword()
        }}
      >
        <div className="workspace-toolbar__lead">
          <div>
            <strong>岗位筛选</strong>
            <small>按关键词、岗位级别与审核状态快速定位岗位</small>
          </div>
        </div>

        <div className="jobs-filter__controls">
          <div className="jobs-filter__control jobs-filter__control--keyword">
            <label htmlFor="jobs-keyword-filter">关键词</label>
            <input
              id="jobs-keyword-filter"
              type="search"
              value={keywordInput}
              placeholder="岗位名称或规范名称"
              onChange={(event) => setKeywordInput(event.target.value)}
            />
          </div>

          <div className="jobs-filter__control">
            <label htmlFor="jobs-level-filter">岗位级别</label>
            <select
              id="jobs-level-filter"
              value={levelFilter}
              onChange={(event) => {
                setState({ status: 'loading' })
                setPage(1)
                setLevelFilter(event.target.value as JobLevel | '')
              }}
            >
              <option value="">全部级别</option>
              {jobLevelOptions.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>

          <div className="jobs-filter__control">
            <label htmlFor="jobs-status-filter">审核状态</label>
            <select
              id="jobs-status-filter"
              value={statusFilter}
              onChange={(event) => {
                setState({ status: 'loading' })
                setPage(1)
                setStatusFilter(
                  event.target.value as JobReviewStatus | '',
                )
              }}
            >
              <option value="">全部状态</option>
              {reviewStatusOrder.map((status) => (
                <option key={status} value={status}>
                  {getReviewStatusMeta(status).label}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="jobs-filter__actions">
          <button type="submit">查询</button>
          <button type="button" onClick={resetFilters}>重置</button>
          <button type="button" onClick={reloadJobs}>刷新</button>
        </div>
      </form>

      {state.status === 'loading' && (
        <p role="status">正在加载岗位列表……</p>
      )}

      {state.status === 'error' && (
        <div className="jobs-error">
          <p role="alert">无法加载岗位列表：{state.message}</p>
          <button type="button" onClick={reloadJobs}>重新加载</button>
        </div>
      )}

      {state.status === 'success' &&
        (state.data.items.length === 0 ? (
          <div className="workspace-panel workspace-empty-state">
            <h3>当前条件下暂无岗位</h3>
            <p>调整关键词、级别或审核状态后重新查询。</p>
          </div>
        ) : (
          <div className="workspace-panel resource-table-panel">
            <div className="resource-table-panel__header">
              <div>
                <h3>岗位列表</h3>
                <p>
                  当前显示第 {state.data.page} 页，每页 {state.data.page_size} 项
                </p>
              </div>
              <span className="resource-table-panel__count">
                共 {state.data.total} 个岗位
              </span>
            </div>

            <div className="resource-table-shell">
              <table className="resource-table jobs-table">
                <thead>
                  <tr>
                    <th scope="col">岗位</th>
                    <th scope="col">领域</th>
                    <th scope="col">级别</th>
                    <th scope="col">状态</th>
                    <th scope="col">置信度</th>
                    <th scope="col">更新时间</th>
                    <th scope="col">操作</th>
                  </tr>
                </thead>
                <tbody>
                  {state.data.items.map((job) => {
                    const statusMeta = getReviewStatusMeta(job.status)

                    return (
                      <tr key={job.job_id}>
                        <td data-label="岗位">
                          <div className="resource-table__primary jobs-table__identity">
                            <strong>{job.job_name}</strong>
                            <span>{job.normalized_name}</span>
                            <code title={job.job_id}>{job.job_id}</code>
                          </div>
                        </td>
                        <td data-label="领域">
                          <span title={job.field}>
                            {getJobFieldLabel(job.field)}
                          </span>
                        </td>
                        <td data-label="级别">
                          {getJobLevelLabel(job.level)}
                        </td>
                        <td data-label="状态">
                          <span
                            className={`job-status job-status--${statusMeta.tone}`}
                          >
                            {statusMeta.label}
                          </span>
                        </td>
                        <td data-label="置信度">
                          {formatJobPercentage(job.confidence)}
                        </td>
                        <td data-label="更新时间">
                          {formatJobTimestamp(job.updated_at)}
                        </td>
                        <td data-label="操作">
                          <button
                            className="resource-table__action"
                            type="button"
                            onClick={() => setSelectedJobId(job.job_id)}
                          >
                            查看详情
                            <span aria-hidden="true">›</span>
                          </button>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </div>
        ))}

      {state.status === 'success' && state.data.total > 0 && (
        <nav className="jobs-pagination" aria-label="岗位分页">
          <button
            type="button"
            disabled={page === 1}
            onClick={() => {
              setState({ status: 'loading' })
              setPage((currentPage) => Math.max(1, currentPage - 1))
            }}
          >
            上一页
          </button>
          <span>第 {state.data.page} 页</span>
          <button
            type="button"
            disabled={!state.data.has_next}
            onClick={() => {
              setState({ status: 'loading' })
              setPage((currentPage) => currentPage + 1)
            }}
          >
            下一页
          </button>
        </nav>
      )}

      {selectedJobId && (
        <JobDetail
          jobId={selectedJobId}
          onClose={() => setSelectedJobId(null)}
        />
      )}
    </section>
  )
}
