import { useEffect, useState } from 'react'
import { ChevronRight, Layers3, Plus, RefreshCw } from 'lucide-react'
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
  sortFieldsByLifecycle,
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

export type OccupationFieldsPageProps = {
  /** Mirrors the server's catalog.edit guard on POST /fields and PATCH /fields/{code}. */
  canEdit?: boolean
}

export function OccupationFieldsPage({
  canEdit = true,
}: OccupationFieldsPageProps = {}) {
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

  function applyStatusFilter(next: OccupationFieldStatus | '') {
    if (next === statusFilter) {
      return
    }

    setState({ status: 'loading' })
    setPage(1)
    setStatusFilter(next)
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
          canEdit ? (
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
          ) : undefined
        }
      />

      {feedback && (
        <ResourceFeedback
          tone="success"
          title="领域信息已保存"
          action={
            <button
              className="rw-button rw-button--quiet"
              type="button"
              onClick={() => setFeedback(null)}
            >
              关闭
            </button>
          }
        >
          {feedback}
        </ResourceFeedback>
      )}

      <div className="rw-commandbar">
        <div className="rw-commandbar__lead">
          <strong>治理视图</strong>
          <span>按生命周期筛选当前领域边界</span>
        </div>
        <div
          className="rw-segmented"
          role="group"
          aria-label="生命周期筛选"
        >
          <button
            type="button"
            aria-pressed={statusFilter === ''}
            className={statusFilter === '' ? 'is-active' : ''}
            onClick={() => applyStatusFilter('')}
          >
            全部
          </button>
          {occupationFieldStatusOrder.map((status) => (
            <button
              key={status}
              type="button"
              aria-pressed={statusFilter === status}
              className={statusFilter === status ? 'is-active' : ''}
              onClick={() => applyStatusFilter(status)}
            >
              {getOccupationFieldStatusMeta(status).label}
            </button>
          ))}
        </div>
      </div>

      <div className="rw-collection field-directory">
        <div className="rw-collection__titlebar">
          <div>
            <h2 id="occupation-fields-list-heading">领域清单</h2>
            <p>稳定代码是岗位抽取与图谱引用的锚点</p>
          </div>
          <div className="rw-directory__tools">
            {state.status === 'success' && (
              <span className="rw-count">{state.data.total} 个领域</span>
            )}
            <button
              className="rw-icon-button"
              type="button"
              onClick={reloadFields}
              aria-label="刷新领域字典"
              title="刷新"
            >
              <RefreshCw size={15} aria-hidden="true" />
            </button>
          </div>
        </div>

        {state.status === 'loading' && (
          <div className="field-directory__feedback">
            <ResourceFeedback tone="loading">
              正在读取领域字典……
            </ResourceFeedback>
          </div>
        )}

        {state.status === 'error' && (
          <div className="field-directory__feedback">
            <ResourceFeedback
              tone="error"
              title="领域字典不可用"
              action={
                <button
                  className="rw-button"
                  type="button"
                  onClick={reloadFields}
                >
                  重新加载
                </button>
              }
            >
              {state.message}
            </ResourceFeedback>
          </div>
        )}

        {state.status === 'success' &&
          (state.data.items.length === 0 ? (
            <div className="field-directory__empty">
              <ResourceEmpty
                title="当前阶段没有领域"
                description={canEdit ? '切换生命周期，或新建一个领域草稿。' : '切换生命周期后重试。'}
                action={
                  canEdit ? (
                    <button
                      className="rw-button rw-button--primary"
                      type="button"
                      onClick={() => setEditor({ mode: 'create' })}
                    >
                      <Plus size={16} aria-hidden="true" />新建领域
                    </button>
                  ) : undefined
                }
              />
            </div>
          ) : (
            <div
              className="field-directory__table"
              role="table"
              aria-labelledby="occupation-fields-list-heading"
            >
              <div role="rowgroup">
                <div
                  className="rw-directory__head field-directory__head"
                  role="row"
                >
                  <span role="columnheader">领域</span>
                  <span role="columnheader">稳定代码</span>
                  <span role="columnheader">领域说明</span>
                  <span role="columnheader">生命周期</span>
                  <span role="columnheader" aria-label="操作" />
                </div>
              </div>

              <div role="rowgroup">
                {sortFieldsByLifecycle(state.data.items).map((field) => {
                  const statusMeta = getOccupationFieldStatusMeta(field.status)
                  const pillTone =
                    statusMeta.tone === 'unknown' ? 'warning' : field.status

                  return (
                    <div
                      className="field-row"
                      role="row"
                      key={field.code}
                      onClick={(event) => {
                        const interactiveTarget = (
                          event.target as HTMLElement
                        ).closest('button, a, input, select, textarea')
                        const selection = window.getSelection()
                        const rowContainsSelection = Boolean(
                          selection &&
                            !selection.isCollapsed &&
                            selection.anchorNode &&
                            event.currentTarget.contains(selection.anchorNode),
                        )

                        if (interactiveTarget || rowContainsSelection) {
                          return
                        }

                        setSelectedFieldCode(field.code)
                      }}
                    >
                      <span
                        className="field-row__name"
                        role="cell"
                        title={field.display_name}
                      >
                        <strong>{field.display_name}</strong>
                      </span>
                      <span className="field-row__code" role="cell">
                        <code>{field.code}</code>
                      </span>
                      <span
                        className="field-row__description"
                        role="cell"
                        title={field.description ?? '尚未补充领域说明。'}
                      >
                        {field.description ?? '尚未补充领域说明。'}
                      </span>
                      <span className="field-row__status" role="cell">
                        <span className={`rw-pill rw-pill--${pillTone}`}>
                          {statusMeta.label}
                        </span>
                      </span>
                      <span className="field-row__action" role="cell">
                        <button
                          className="rw-icon-button field-row__open"
                          type="button"
                          onClick={() => setSelectedFieldCode(field.code)}
                          aria-label={`打开领域 ${field.display_name}`}
                          title="打开领域"
                        >
                          <ChevronRight size={16} aria-hidden="true" />
                        </button>
                      </span>
                    </div>
                  )
                })}
              </div>
            </div>
          ))}
      </div>

      {state.status === 'success' &&
        (state.data.page > 1 || state.data.has_next) && (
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
          onEdit={
            canEdit
              ? (field) => {
                  setSelectedFieldCode(null)
                  setFeedback(null)
                  setEditor({ mode: 'edit', field })
                }
              : undefined
          }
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
