import { useEffect, useState } from 'react'
import {
  ApiRequestError,
  formatApiRequestError,
} from '../../api/client'
import {
  getImportTaskItems,
  type ImportItemStatus,
  type ImportTaskItemPage,
} from './api'

const itemStatusLabels: Record<ImportItemStatus, string> = {
  accepted: '已接收',
  rejected: '已拒绝',
  processing: '处理中',
  succeeded: '已完成',
  failed: '失败',
}

const itemStatusOrder: ImportItemStatus[] = [
  'accepted',
  'processing',
  'succeeded',
  'failed',
  'rejected',
]

type ItemsState =
  | { status: 'loading' }
  | { status: 'success'; data: ImportTaskItemPage }
  | { status: 'error'; message: string }

export type FailedCountState =
  | { status: 'loading' }
  | { status: 'success'; count: number }
  | { status: 'error' }

type ImportTaskItemsPanelProps = {
  taskId: string
  refreshVersion: number
  onFailedCountChange: (state: FailedCountState) => void
}

function getItemsErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    return formatApiRequestError(error)
  }

  if (error instanceof TypeError) {
    return '无法连接条目明细服务'
  }

  if (error instanceof Error) {
    return error.message
  }

  return '加载条目明细时发生未知错误'
}

function formatDateTime(value: string): string {
  const date = new Date(value)

  if (Number.isNaN(date.getTime())) {
    return value
  }

  return new Intl.DateTimeFormat('zh-CN', {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date)
}

export function ImportTaskItemsPanel({
  taskId,
  refreshVersion,
  onFailedCountChange,
}: ImportTaskItemsPanelProps) {
  const [requestVersion, setRequestVersion] = useState(0)
  const [page, setPage] = useState(1)
  const [statusFilter, setStatusFilter] =
    useState<ImportItemStatus | ''>('')
  const [state, setState] = useState<ItemsState>({ status: 'loading' })

  useEffect(() => {
    const controller = new AbortController()

    void getImportTaskItems(taskId, {
      page,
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
          setState({ status: 'error', message: getItemsErrorMessage(error) })
        }
      })

    return () => controller.abort()
  }, [page, refreshVersion, requestVersion, statusFilter, taskId])

  useEffect(() => {
    const controller = new AbortController()
    onFailedCountChange({ status: 'loading' })

    void getImportTaskItems(taskId, {
      page: 1,
      pageSize: 1,
      status: 'failed',
      signal: controller.signal,
    })
      .then((data) => {
        if (!controller.signal.aborted) {
          onFailedCountChange({ status: 'success', count: data.total })
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          onFailedCountChange({ status: 'error' })
        }
      })

    return () => controller.abort()
  }, [onFailedCountChange, refreshVersion, taskId])

  return (
    <section className="import-task-detail-dialog__items">
      <div className="import-task-detail-dialog__section-heading">
        <div>
          <h3>条目明细</h3>
          <p>查看每条岗位数据的处理状态和失败原因。</p>
        </div>
        <label>
          状态
          <select
            value={statusFilter}
            onChange={(event) => {
              setState({ status: 'loading' })
              setPage(1)
              setStatusFilter(event.target.value as ImportItemStatus | '')
            }}
          >
            <option value="">全部</option>
            {itemStatusOrder.map((status) => (
              <option key={status} value={status}>
                {itemStatusLabels[status]}
              </option>
            ))}
          </select>
        </label>
      </div>

      {state.status === 'loading' && <p role="status">正在加载条目明细……</p>}
      {state.status === 'error' && (
        <div className="import-task-detail-dialog__items-error">
          <p role="alert">条目明细暂不可用：{state.message}</p>
          <button
            type="button"
            onClick={() => {
              setState({ status: 'loading' })
              setRequestVersion((version) => version + 1)
            }}
          >
            重新加载
          </button>
        </div>
      )}
      {state.status === 'success' && (
        state.data.items.length === 0 ? (
          <p className="import-task-detail-dialog__items-empty">暂无符合条件的条目。</p>
        ) : (
          <>
            <ul className="import-task-detail-dialog__item-list">
              {state.data.items.map((item) => (
                <li key={item.item_id}>
                  <div>
                    <strong>{item.title ?? '未提取岗位名称'}</strong>
                    <code>{item.external_id}</code>
                  </div>
                  <span className={`import-item-status import-item-status--${item.status}`}>
                    {itemStatusLabels[item.status]}
                  </span>
                  {(item.error_code || item.error_message) && (
                    <p>
                      {item.error_code && <code>{item.error_code}</code>}
                      {item.error_message ?? '处理失败，后端未返回详细原因'}
                    </p>
                  )}
                  <small>更新于 {formatDateTime(item.updated_at)}</small>
                </li>
              ))}
            </ul>
            <nav className="import-task-detail-dialog__item-pagination" aria-label="任务条目分页">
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
              <span>第 {state.data.page} 页 · 共 {state.data.total} 条</span>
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
          </>
        )
      )}
    </section>
  )
}
