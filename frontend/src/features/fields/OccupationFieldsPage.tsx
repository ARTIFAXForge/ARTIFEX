import { useEffect, useState } from 'react'
import { ApiRequestError } from '../../api/client'
import {
  getOccupationFields,
  type OccupationField,
  type OccupationFieldPage,
  type OccupationFieldStatus,
} from './api'
import {
  type OccupationFieldAction,
} from './fieldActions'
import {
  getOccupationFieldStatusMeta,
  occupationFieldStatusOrder,
} from './fieldStatus'
import { OccupationFieldActionDialog } from './OccupationFieldActionDialog'
import { OccupationFieldDetail } from './OccupationFieldDetail'
import { OccupationFieldFormDrawer } from './OccupationFieldFormDrawer'
import './OccupationFieldsPage.css'

type FieldsState =
  | { status: 'loading' }
  | { status: 'success'; data: OccupationFieldPage }
  | { status: 'error'; message: string }

type FieldEditorState =
  | { mode: 'create' }
  | { mode: 'edit'; field: OccupationField }

type FieldActionState = {
  action: OccupationFieldAction
  field: OccupationField
}

function getListErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    return `${error.message}（${error.code}）`
  }

  if (error instanceof TypeError) {
    return '无法连接领域服务，请确认共享 Mock 或后端服务已启动'
  }

  if (error instanceof Error) {
    return error.message
  }

  return '加载领域字典时发生未知错误'
}

export function OccupationFieldsPage() {
  const [statusFilter, setStatusFilter] = useState<
    OccupationFieldStatus | ''
  >('')
  const [page, setPage] = useState(1)
  const [requestVersion, setRequestVersion] = useState(0)
  const [selectedFieldCode, setSelectedFieldCode] = useState<
    string | null
  >(null)
  const [editor, setEditor] = useState<FieldEditorState | null>(null)
  const [pendingAction, setPendingAction] =
    useState<FieldActionState | null>(null)
  const [feedback, setFeedback] = useState<string | null>(null)
  const [state, setState] = useState<FieldsState>({
    status: 'loading',
  })

  useEffect(() => {
    const controller = new AbortController()

    void getOccupationFields({
      page,
      status: statusFilter || undefined,
      signal: controller.signal,
    })
      .then((data) => {
        if (controller.signal.aborted) {
          return
        }

        setState({ status: 'success', data })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) {
          return
        }

        setState({
          status: 'error',
          message: getListErrorMessage(error),
        })
      })

    return () => controller.abort()
  }, [page, requestVersion, statusFilter])

  function reloadFields() {
    setState({ status: 'loading' })
    setRequestVersion((version) => version + 1)
  }

  function refreshAfterMutation(field: OccupationField, message: string) {
    setFeedback(message)
    setSelectedFieldCode(field.code)

    if (statusFilter && statusFilter !== field.status) {
      setState({ status: 'loading' })
      setPage(1)
      setStatusFilter('')
      return
    }

    reloadFields()
  }

  return (
    <section
      className="workspace-page occupation-fields-page"
      aria-labelledby="occupation-fields-heading"
    >
      <header className="workspace-page__header occupation-fields-page__header">
        <div>
          <p>数据治理</p>
          <h2 id="occupation-fields-heading">领域字典</h2>
          <p>
            维护岗位抽取与图谱使用的全局领域代码及发布状态。
          </p>
        </div>
        <button
          className="occupation-fields-page__create"
          type="button"
          onClick={() => {
            setFeedback(null)
            setEditor({ mode: 'create' })
          }}
        >
          新建领域
        </button>
      </header>

      {feedback && (
        <div className="occupation-field-feedback" role="status">
          <span>{feedback}</span>
          <button type="button" onClick={() => setFeedback(null)}>
            关闭
          </button>
        </div>
      )}

      <div className="workspace-panel workspace-toolbar occupation-field-filter">
        <div className="workspace-toolbar__lead">
          <div>
            <strong>筛选条件</strong>
            <small>按领域生命周期快速定位</small>
          </div>
        </div>

        <div className="workspace-toolbar__control">
          <label htmlFor="occupation-field-status-filter">
            领域状态
          </label>
          <select
            id="occupation-field-status-filter"
            value={statusFilter}
            onChange={(event) => {
              setState({ status: 'loading' })
              setPage(1)
              setStatusFilter(
                event.target.value as OccupationFieldStatus | '',
              )
            }}
          >
            <option value="">全部状态</option>
            {occupationFieldStatusOrder.map((status) => (
              <option key={status} value={status}>
                {getOccupationFieldStatusMeta(status).label}
              </option>
            ))}
          </select>
        </div>

        <button
          className="occupation-field-filter__refresh"
          type="button"
          onClick={reloadFields}
        >
          刷新列表
        </button>
      </div>

      {state.status === 'loading' && (
        <p role="status">正在加载领域字典……</p>
      )}

      {state.status === 'error' && (
        <div className="occupation-field-error">
          <p role="alert">无法加载领域字典：{state.message}</p>
          <button type="button" onClick={reloadFields}>
            重新加载
          </button>
        </div>
      )}

      {state.status === 'success' &&
        (state.data.items.length === 0 ? (
          <div className="workspace-panel workspace-empty-state">
            <h3>当前状态下暂无领域</h3>
            <p>调整状态筛选，查看其他生命周期中的领域。</p>
          </div>
        ) : (
          <div className="workspace-panel resource-table-panel">
            <div className="resource-table-panel__header">
              <div>
                <h3>领域列表</h3>
                <p>领域代码是岗位归类与图谱引用的稳定标识</p>
              </div>
              <span className="resource-table-panel__count">
                共 {state.data.total} 个领域
              </span>
            </div>

            <div className="resource-table-shell">
              <table className="resource-table occupation-field-table">
                <thead>
                  <tr>
                    <th scope="col">领域</th>
                    <th scope="col">状态</th>
                    <th scope="col">领域说明</th>
                    <th scope="col">生效范围</th>
                    <th scope="col">操作</th>
                  </tr>
                </thead>
                <tbody>
                  {state.data.items.map((field) => {
                    const statusMeta = getOccupationFieldStatusMeta(
                      field.status,
                    )

                    return (
                      <tr key={field.code}>
                        <td data-label="领域">
                          <div className="resource-table__primary">
                            <strong>{field.display_name}</strong>
                            <code>{field.code}</code>
                          </div>
                        </td>
                        <td data-label="状态">
                          <span
                            className={
                              'occupation-field-status ' +
                              `occupation-field-status--${statusMeta.tone}`
                            }
                          >
                            {statusMeta.label}
                          </span>
                        </td>
                        <td data-label="领域说明">
                          <span className="occupation-field-table__description">
                            {field.description ?? '—'}
                          </span>
                        </td>
                        <td data-label="生效范围">
                          <span className="occupation-field-table__scope">
                            {statusMeta.scope}
                          </span>
                        </td>
                        <td data-label="操作">
                          <button
                            className="resource-table__action"
                            type="button"
                            onClick={() => {
                              setSelectedFieldCode(field.code)
                            }}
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
        <nav
          className="occupation-field-pagination"
          aria-label="领域分页"
        >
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

      {selectedFieldCode && (
        <OccupationFieldDetail
          code={selectedFieldCode}
          onClose={() => {
            setSelectedFieldCode(null)
          }}
          onEdit={(field) => {
            setSelectedFieldCode(null)
            setFeedback(null)
            setEditor({ mode: 'edit', field })
          }}
          onRequestAction={(action, field) => {
            setSelectedFieldCode(null)
            setFeedback(null)
            setPendingAction({ action, field })
          }}
        />
      )}

      {editor && (
        <OccupationFieldFormDrawer
          mode={editor.mode}
          field={editor.mode === 'edit' ? editor.field : undefined}
          onClose={() => setEditor(null)}
          onSaved={(field) => {
            const message =
              editor.mode === 'create'
                ? `领域“${field.display_name}”已创建为草稿`
                : `领域“${field.display_name}”的信息已更新`
            setEditor(null)
            refreshAfterMutation(field, message)
          }}
        />
      )}

      {pendingAction && (
        <OccupationFieldActionDialog
          action={pendingAction.action}
          field={pendingAction.field}
          onClose={() => setPendingAction(null)}
          onCompleted={(field) => {
            const completedLabel =
              pendingAction.action === 'publish' ? '已发布' : '已归档'
            setPendingAction(null)
            refreshAfterMutation(
              field,
              `领域“${field.display_name}”${completedLabel}`,
            )
          }}
        />
      )}
    </section>
  )
}
