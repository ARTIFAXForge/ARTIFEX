import { useEffect, useState } from 'react'
import {
  ApiRequestError,
  formatApiRequestError,
} from '../../api/client'
import {
  getReviewItems,
  type ReviewItemPage,
  type ReviewResourceType,
  type ReviewStatus,
} from './api'
import {
  getReviewActionLabel,
  getReviewResourceTypeMeta,
  getReviewStatusMeta,
  reviewResourceTypeOrder,
  reviewStatusOrder,
} from './reviewPresentation'
import './ReviewCenterPage.css'

type ReviewCenterState =
  | { status: 'loading' }
  | { status: 'success'; data: ReviewItemPage }
  | { status: 'error'; message: string }

function getReviewListErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    return formatApiRequestError(error)
  }

  if (error instanceof TypeError) {
    return '无法连接审核服务，请确认共享服务或后端已启动'
  }

  if (error instanceof Error) {
    return error.message
  }

  return '加载审核队列时发生未知错误'
}

function formatDateTime(value: string): string {
  const date = new Date(value)

  if (Number.isNaN(date.getTime())) {
    return value
  }

  return date.toLocaleString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  })
}

export function ReviewCenterPage() {
  const [resourceTypeFilter, setResourceTypeFilter] = useState<
    ReviewResourceType | ''
  >('')
  const [statusFilter, setStatusFilter] = useState<
    ReviewStatus | ''
  >('')
  const [page, setPage] = useState(1)
  const [requestVersion, setRequestVersion] = useState(0)
  const [state, setState] = useState<ReviewCenterState>({
    status: 'loading',
  })

  useEffect(() => {
    const controller = new AbortController()

    async function loadReviewItems() {
      try {
        const data = await getReviewItems({
          page,
          resourceType: resourceTypeFilter || undefined,
          status: statusFilter || undefined,
          signal: controller.signal,
        })

        if (controller.signal.aborted) {
          return
        }

        setState({ status: 'success', data })
      } catch (error: unknown) {
        if (controller.signal.aborted) {
          return
        }

        setState({
          status: 'error',
          message: getReviewListErrorMessage(error),
        })
      }
    }

    void loadReviewItems()

    return () => controller.abort()
  }, [page, requestVersion, resourceTypeFilter, statusFilter])

  function reloadReviewItems() {
    setState({ status: 'loading' })

    if (page === 1) {
      setRequestVersion((version) => version + 1)
    } else {
      setPage(1)
    }
  }

  function updateResourceTypeFilter(value: ReviewResourceType | '') {
    setState({ status: 'loading' })
    setPage(1)
    setResourceTypeFilter(value)
  }

  function updateStatusFilter(value: ReviewStatus | '') {
    setState({ status: 'loading' })
    setPage(1)
    setStatusFilter(value)
  }

  return (
    <section
      className="workspace-page review-center-page"
      aria-labelledby="review-center-heading"
    >
      <header className="workspace-page__header">
        <p>统一审核</p>
        <h2 id="review-center-heading">审核中心</h2>
        <p>集中查看岗位版本、技能与领域的审核状态和可执行动作。</p>
      </header>

      <div className="review-center-notice" role="note">
        <strong>当前为只读队列</strong>
        <span>
          身份服务尚未接入；页面仅展示后端计算的可执行动作，不会发送状态迁移请求。
        </span>
      </div>

      <div className="workspace-panel workspace-toolbar review-center-filter">
        <div className="workspace-toolbar__lead">
          <div>
            <strong>队列筛选</strong>
            <small>按资源类型与审核状态定位</small>
          </div>
        </div>

        <div className="workspace-toolbar__control review-center-filter__field">
          <label htmlFor="review-resource-type-filter">资源类型</label>
          <select
            id="review-resource-type-filter"
            value={resourceTypeFilter}
            onChange={(event) => {
              updateResourceTypeFilter(
                event.target.value as ReviewResourceType | '',
              )
            }}
          >
            <option value="">全部类型</option>
            {reviewResourceTypeOrder.map((resourceType) => (
              <option key={resourceType} value={resourceType}>
                {getReviewResourceTypeMeta(resourceType).label}
              </option>
            ))}
          </select>
        </div>

        <div className="workspace-toolbar__control review-center-filter__field">
          <label htmlFor="review-status-filter">审核状态</label>
          <select
            id="review-status-filter"
            value={statusFilter}
            onChange={(event) => {
              updateStatusFilter(
                event.target.value as ReviewStatus | '',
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

        <button
          className="review-center-filter__refresh"
          type="button"
          onClick={reloadReviewItems}
        >
          刷新列表
        </button>
      </div>

      {state.status === 'loading' && (
        <p className="review-center-loading" role="status">
          正在加载审核队列……
        </p>
      )}

      {state.status === 'error' && (
        <div className="review-center-error">
          <p role="alert">无法加载审核队列：{state.message}</p>
          <button type="button" onClick={reloadReviewItems}>
            重新加载
          </button>
        </div>
      )}

      {state.status === 'success' &&
        (state.data.items.length === 0 ? (
          <div className="workspace-panel workspace-empty-state">
            <h3>当前筛选下暂无审核资源</h3>
            <p>调整资源类型或审核状态，查看其他队列记录。</p>
          </div>
        ) : (
          <div className="workspace-panel resource-table-panel">
            <div className="resource-table-panel__header">
              <div>
                <h3>审核队列</h3>
                <p>动作由后端根据资源当前状态统一计算</p>
              </div>
              <span
                className="resource-table-panel__count"
                aria-live="polite"
              >
                共 {state.data.total} 条
              </span>
            </div>

            <div className="resource-table-shell">
              <table className="resource-table review-center-table">
                <thead>
                  <tr>
                    <th scope="col">审核对象</th>
                    <th scope="col">资源类型</th>
                    <th scope="col">状态</th>
                    <th scope="col">创建时间</th>
                    <th scope="col">可执行动作</th>
                  </tr>
                </thead>
                <tbody>
                  {state.data.items.map((item) => {
                    const resourceTypeMeta =
                      getReviewResourceTypeMeta(item.resource_type)
                    const statusMeta = getReviewStatusMeta(item.status)

                    return (
                      <tr
                        key={`${item.resource_type}:${item.resource_id}`}
                      >
                        <td data-label="审核对象">
                          <div className="resource-table__primary review-center-table__identity">
                            <strong>{item.title}</strong>
                            <code title={item.resource_id}>
                              {item.resource_id}
                            </code>
                          </div>
                        </td>
                        <td data-label="资源类型">
                          <span className="review-resource-type">
                            {resourceTypeMeta.shortLabel}
                          </span>
                        </td>
                        <td data-label="状态">
                          <span
                            className={
                              'review-status ' +
                              `review-status--${statusMeta.tone}`
                            }
                          >
                            {statusMeta.label}
                          </span>
                        </td>
                        <td data-label="创建时间">
                          <time dateTime={item.created_at}>
                            {formatDateTime(item.created_at)}
                          </time>
                        </td>
                        <td data-label="可执行动作">
                          {item.allowed_actions.length > 0 ? (
                            <div className="review-action-list">
                              {item.allowed_actions.map((action) => (
                                <span key={action}>
                                  {getReviewActionLabel(action)}
                                </span>
                              ))}
                            </div>
                          ) : (
                            <span className="review-action-list__empty">
                              无后续动作
                            </span>
                          )}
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
        <nav className="review-center-pagination" aria-label="审核队列分页">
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
    </section>
  )
}
