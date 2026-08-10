import { useEffect, useState } from 'react'
import { Layers3, Plus, RefreshCw } from 'lucide-react'
import { ApiRequestError } from '../../api/client'
import {
  ResourceEmpty,
  ResourceFeedback,
  ResourcePageHeader,
  ResourcePagination,
} from '../../components/workspace/ResourceWorkspace'
import {
  getOccupationFields,
  type OccupationField,
  type OccupationFieldPage,
  type OccupationFieldStatus,
} from './api'
import {
  getOccupationFieldStatusMeta,
  occupationFieldStatusOrder,
} from './fieldStatus'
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

  function handleFieldSaved(field: OccupationField) {
    let message = `领域“${field.display_name}”的信息已更新`

    if (editor?.mode === 'create') {
      message = `领域“${field.display_name}”已创建为草稿`
    }

    setEditor(null)
    refreshAfterMutation(field, message)
  }

  return (
    <section
      className="resource-page occupation-fields-page"
      aria-labelledby="occupation-fields-heading"
    >
      <ResourcePageHeader
        icon={Layers3}
        headingId="occupation-fields-heading"
        eyebrow="Knowledge taxonomy"
        title="领域字典"
        description="用稳定代码组织岗位知识边界；编辑显示信息，生命周期状态交由统一审核。"
        actions={
          <button
            className="rw-button rw-button--primary"
            type="button"
            onClick={() => {
              setFeedback(null)
              setEditor({ mode: 'create' })
            }}
          >
            <Plus size={16} aria-hidden="true" />新建领域
          </button>
        }
      />

      {feedback && (
        <ResourceFeedback
          tone="success"
          title="领域信息已保存"
          action={<button className="rw-button rw-button--quiet" type="button" onClick={() => setFeedback(null)}>关闭</button>}
        >
          {feedback}
        </ResourceFeedback>
      )}

      <div className="rw-commandbar">
        <div className="rw-commandbar__lead">
          <strong>分类地图</strong>
          <span>按治理阶段查看当前领域边界</span>
        </div>
        <label className="rw-control" htmlFor="occupation-field-status-filter">
          <span>生命周期</span>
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
        </label>
        <button
          className="rw-button rw-button--quiet"
          type="button"
          onClick={reloadFields}
        >
          <RefreshCw size={15} aria-hidden="true" />刷新
        </button>
      </div>

      {state.status === 'loading' && (
        <ResourceFeedback tone="loading">正在读取领域字典……</ResourceFeedback>
      )}

      {state.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title="领域字典不可用"
          action={<button className="rw-button" type="button" onClick={reloadFields}>重新加载</button>}
        >
          {state.message}
        </ResourceFeedback>
      )}

      {state.status === 'success' &&
        (state.data.items.length === 0 ? (
          <ResourceEmpty
            title="当前阶段没有领域"
            description="切换生命周期，或新建一个领域草稿。"
            action={<button className="rw-button rw-button--primary" type="button" onClick={() => setEditor({ mode: 'create' })}><Plus size={16} aria-hidden="true" />新建领域</button>}
          />
        ) : (
          <div className="rw-card-grid rw-field-grid">
            {state.data.items.map((field) => {
              const statusMeta = getOccupationFieldStatusMeta(field.status)

              return (
                <article className="rw-field-card" key={field.code}>
                  <div className="rw-field-card__top">
                    <div className="rw-field-card__identity">
                      <strong>{field.display_name}</strong>
                      <code>{field.code}</code>
                    </div>
                    <span className={`rw-pill rw-pill--${field.status}`}>{statusMeta.label}</span>
                  </div>
                  <p className="rw-field-card__description">{field.description ?? '尚未补充领域说明。'}</p>
                  <div className="rw-field-card__meta">
                    <span>生效范围</span>
                    <strong>{statusMeta.scope}</strong>
                  </div>
                  <footer className="rw-field-card__footer">
                    <span>稳定代码不可编辑</span>
                    <button className="rw-button rw-button--quiet" type="button" onClick={() => setSelectedFieldCode(field.code)}>
                      打开领域
                    </button>
                  </footer>
                </article>
              )
            })}
          </div>
        ))}

      {state.status === 'success' && state.data.total > 0 && (
        <ResourcePagination
          page={state.data.page}
          total={state.data.total}
          hasNext={state.data.has_next}
          label="领域分页"
          onPrevious={() => {
            setState({ status: 'loading' })
            setPage((currentPage) => Math.max(1, currentPage - 1))
          }}
          onNext={() => {
            setState({ status: 'loading' })
            setPage((currentPage) => currentPage + 1)
          }}
        />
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
        />
      )}

      {editor?.mode === 'create' && (
        <OccupationFieldFormDrawer
          mode="create"
          onClose={() => setEditor(null)}
          onSaved={handleFieldSaved}
        />
      )}

      {editor?.mode === 'edit' && (
        <OccupationFieldFormDrawer
          mode="edit"
          field={editor.field}
          onClose={() => setEditor(null)}
          onSaved={handleFieldSaved}
        />
      )}

    </section>
  )
}
