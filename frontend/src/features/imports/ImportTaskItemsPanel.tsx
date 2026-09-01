import { ThemedSelect } from '../../components/forms/ThemedSelect'
import { useEffect, useState } from 'react'
import { ApiRequestError } from '../../api/client'
import {
  getImportTaskItems,
  type ImportItemStatus,
  type ImportTaskItemPage,
} from './api'
import { useUiLanguage } from '../../i18n/uiLanguage'

const itemStatusLabels: Record<ImportItemStatus, string> = {
  pending_review: '待选择',
  accepted: '已接收',
  rejected: '已拒绝',
  processing: '处理中',
  succeeded: '已完成',
  failed: '失败',
}

const itemStatusOrder: ImportItemStatus[] = [
  'pending_review',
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
  selectable?: boolean
  canManage?: boolean
  selectedItemIds?: ReadonlySet<number>
  onSelectedItemIdsChange?: (itemIds: Set<number>) => void
  onReviewableTotalChange?: (count: number | null) => void
}

const emptySelectedItemIds = new Set<number>()

function getItemsErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    return error.message
  }

  if (error instanceof TypeError) {
    return '无法连接条目明细服务'
  }

  if (error instanceof Error) {
    return error.message
  }

  return '加载条目明细时发生未知错误'
}

function formatDateTime(value: string, locale = 'zh-CN'): string {
  const date = new Date(value)

  if (Number.isNaN(date.getTime())) {
    return value
  }

  return new Intl.DateTimeFormat(locale, {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date)
}

export function ImportTaskItemsPanel({
  taskId,
  refreshVersion,
  onFailedCountChange,
  selectable = false,
  canManage = false,
  selectedItemIds = emptySelectedItemIds,
  onSelectedItemIdsChange,
  onReviewableTotalChange,
}: ImportTaskItemsPanelProps) {
  const { english, locale, text } = useUiLanguage()
  const statusLabel = (status: ImportItemStatus) => english
    ? ({ pending_review: 'Pending review', accepted: 'Accepted', rejected: 'Rejected', processing: 'Processing', succeeded: 'Completed', failed: 'Failed' } as const)[status]
    : itemStatusLabels[status]
  const [requestVersion, setRequestVersion] = useState(0)
  const [page, setPage] = useState(1)
  const [statusFilter, setStatusFilter] =
    useState<ImportItemStatus | ''>('')
  const [state, setState] = useState<ItemsState>({ status: 'loading' })

  useEffect(() => {
    const controller = new AbortController()
    if (selectable) {
      onReviewableTotalChange?.(null)
    }

    void getImportTaskItems(taskId, {
      page,
      pageSize: selectable ? 100 : 20,
      status: selectable ? 'pending_review' : statusFilter || undefined,
      signal: controller.signal,
    })
      .then((data) => {
        if (!controller.signal.aborted) {
          setState({ status: 'success', data })
          if (selectable) {
            onReviewableTotalChange?.(data.total)
          }
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setState({ status: 'error', message: getItemsErrorMessage(error) })
          if (selectable) {
            onReviewableTotalChange?.(null)
          }
        }
      })

    return () => controller.abort()
  }, [
    onReviewableTotalChange,
    page,
    refreshVersion,
    requestVersion,
    selectable,
    statusFilter,
    taskId,
  ])

  useEffect(() => {
    if (selectable) {
      onFailedCountChange({ status: 'success', count: 0 })
      return
    }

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
  }, [onFailedCountChange, refreshVersion, selectable, taskId])

  const reviewableItemIds =
    state.status === 'success'
      ? state.data.items
          .filter((item) => item.status === 'pending_review')
          .map((item) => item.item_id)
      : []
  const allReviewableSelected =
    reviewableItemIds.length > 0 &&
    reviewableItemIds.every((itemId) => selectedItemIds.has(itemId))

  function toggleCurrentPageSelection() {
    const next = new Set(selectedItemIds)
    for (const itemId of reviewableItemIds) {
      if (allReviewableSelected) {
        next.delete(itemId)
      } else {
        next.add(itemId)
      }
    }
    onSelectedItemIdsChange?.(next)
  }

  function toggleItem(itemId: number) {
    const next = new Set(selectedItemIds)
    if (next.has(itemId)) {
      next.delete(itemId)
    } else {
      next.add(itemId)
    }
    onSelectedItemIdsChange?.(next)
  }

  return (
    <section className="import-task-detail-dialog__items">
      <div className="import-task-detail-dialog__section-heading">
        <div>
          <h3>{text('条目明细', 'Item details')}</h3>
          {!selectable && <p>{text('处理状态和失败原因', 'Processing status and failure reason')}</p>}
        </div>
        {selectable && canManage ? (
          <button
            type="button"
            className="import-task-detail-dialog__select-all"
            disabled={reviewableItemIds.length === 0}
            onClick={toggleCurrentPageSelection}
          >
            {allReviewableSelected
              ? text('清除本页选择', 'Clear page selection')
              : `${text('全选本页', 'Select all on this page')} (${reviewableItemIds.length})`}
          </button>
        ) : (
          <label>
            {text('状态', 'Status')}
            <ThemedSelect
              value={statusFilter}
              onChange={(event) => {
                setState({ status: 'loading' })
                setPage(1)
                setStatusFilter(event.target.value as ImportItemStatus | '')
              }}
            >
              <option value="">{text('全部', 'All')}</option>
              {itemStatusOrder.map((status) => (
                <option key={status} value={status}>
                  {statusLabel(status)}
                </option>
              ))}
            </ThemedSelect>
          </label>
        )}
      </div>

      {state.status === 'loading' && <p role="status">{text('正在加载条目明细……', 'Loading item details…')}</p>}
      {state.status === 'error' && (
        <div className="import-task-detail-dialog__items-error">
          <p role="alert">{text('条目明细暂不可用：', 'Item details unavailable: ')}{state.message}</p>
          <button
            type="button"
            onClick={() => {
              setState({ status: 'loading' })
              setRequestVersion((version) => version + 1)
            }}
          >
            {text('重新加载', 'Reload')}
          </button>
        </div>
      )}
      {state.status === 'success' && (
        state.data.items.length === 0 ? (
          <p className="import-task-detail-dialog__items-empty">{text('暂无符合条件的条目。', 'No items match the current filter.')}</p>
        ) : (
          <>
            <ul className="import-task-detail-dialog__item-list">
              {state.data.items.map((item) => (
                <li
                  key={item.item_id}
                  className={
                    selectedItemIds.has(item.item_id)
                      ? 'import-task-detail-dialog__item--selected'
                      : undefined
                  }
                >
                  {selectable && item.status === 'pending_review' && (
                    <label className="import-task-detail-dialog__item-choice">
                      <input
                        type="checkbox"
                        checked={selectedItemIds.has(item.item_id)}
                        disabled={!canManage}
                        onChange={() => toggleItem(item.item_id)}
                      />
                      <span>{text('导入此岗位', 'Import this job')}</span>
                    </label>
                  )}
                  <div>
                    <strong>{item.title ?? text('未提取岗位名称', 'Job title not extracted')}</strong>
                  </div>
                  <span className={`import-item-status import-item-status--${item.status}`}>
                    {statusLabel(item.status)}
                  </span>
                  {(item.error_code || item.error_message) && (
                    <p>
                      {item.error_message ?? text('处理失败，暂无详细原因', 'Processing failed without a detailed reason')}
                    </p>
                  )}
                  {(item.location || item.published_at || item.source_url) && (
                    <p className="import-task-detail-dialog__item-context">
                      {item.location && <span>{item.location}</span>}
                      {item.published_at && (
                        <span>{text('发布于', 'Published')} {formatDateTime(item.published_at, locale)}</span>
                      )}
                      {item.source_url && (
                        <a
                          href={item.source_url}
                          target="_blank"
                          rel="noreferrer"
                        >
                          {text('查看来源', 'View source')}
                        </a>
                      )}
                    </p>
                  )}
                  <small>{text('更新于', 'Updated')} {formatDateTime(item.updated_at, locale)}</small>
                </li>
              ))}
            </ul>
            {(page > 1 || state.data.has_next) && (
              <nav className="import-task-detail-dialog__item-pagination" aria-label={text('任务条目分页', 'Task item pagination')}>
                <button
                  type="button"
                  disabled={page === 1}
                  onClick={() => {
                    setState({ status: 'loading' })
                    setPage((currentPage) => Math.max(1, currentPage - 1))
                  }}
                >
                  {text('上一页', 'Previous')}
                </button>
                <span>{text('第', 'Page')} {state.data.page} · {state.data.total} {text('条', 'items')}</span>
                <button
                  type="button"
                  disabled={!state.data.has_next}
                  onClick={() => {
                    setState({ status: 'loading' })
                    setPage((currentPage) => currentPage + 1)
                  }}
                >
                  {text('下一页', 'Next')}
                </button>
              </nav>
            )}
          </>
        )
      )}
    </section>
  )
}
