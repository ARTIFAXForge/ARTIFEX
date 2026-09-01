import { useEffect, useRef, useState } from 'react'
import { Archive, ArchiveRestore, ChevronRight, Layers3, Plus, RefreshCw } from 'lucide-react'
import { ApiRequestError } from '../../api/client'
import { useUiLanguage } from '../../i18n/uiLanguage'
import {
  ResourceEmpty,
  ResourceDrawer,
  ResourceFeedback,
  ResourcePageHeader,
  ResourcePagination,
} from '../../components/workspace/ResourceWorkspace'
import {
  archiveOccupationField,
  getOccupationFields,
  unarchiveOccupationField,
  type OccupationField,
  type OccupationFieldLifecycleStatus,
  type OccupationFieldPage,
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

type ArchiveTarget = OccupationField

function getListErrorMessage(error: unknown, english = false): string {
  if (error instanceof ApiRequestError) {
    return error.message
  }

  if (error instanceof TypeError) {
    return english ? 'The field service is temporarily unavailable. Try again later.' : '领域服务暂不可用，请稍后重试'
  }

  if (error instanceof Error) {
    return error.message
  }

  return english ? 'An unknown error occurred while loading the field dictionary' : '加载领域字典时发生未知错误'
}

export type OccupationFieldsPageProps = {
  /** Mirrors the server's catalog.edit guard on POST /fields and PATCH /fields/{code}. */
  canEdit?: boolean
}

export function OccupationFieldsPage({
  canEdit = true,
}: OccupationFieldsPageProps = {}) {
  const { english, language, text } = useUiLanguage()
  const [statusFilter, setStatusFilter] = useState<
    OccupationFieldLifecycleStatus | ''
  >('')
  const [page, setPage] = useState(1)
  const [requestVersion, setRequestVersion] = useState(0)
  const [selectedFieldCode, setSelectedFieldCode] = useState<
    string | null
  >(null)
  const [editor, setEditor] = useState<FieldEditorState | null>(null)
  const [feedback, setFeedback] = useState<string | null>(null)
  const [archiveTarget, setArchiveTarget] = useState<ArchiveTarget | null>(null)
  const [archiveError, setArchiveError] = useState<string | null>(null)
  const [isArchiving, setIsArchiving] = useState(false)
  const archiveControllerRef = useRef<AbortController | null>(null)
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
          message: getListErrorMessage(error, english),
        })
      })

    return () => controller.abort()
  }, [english, page, requestVersion, statusFilter])

  useEffect(() => {
    return () => archiveControllerRef.current?.abort()
  }, [])

  function reloadFields() {
    setState({ status: 'loading' })
    setRequestVersion((version) => version + 1)
  }

  function applyStatusFilter(next: OccupationFieldLifecycleStatus | '') {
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
      setStatusFilter(field.status === 'archived' ? 'archived' : 'published')
      return
    }

    reloadFields()
  }

  function handleFieldSaved(field: OccupationField) {
    let message = text(`领域“${field.display_name}”的信息已更新`, `Field “${field.display_name}” was updated`)

    if (editor?.mode === 'create') {
      message = text(`领域“${field.display_name}”已创建并发布`, `Field “${field.display_name}” was created and published`)
    }

    setEditor(null)
    refreshAfterMutation(field, message)
  }

  function requestArchive(field: OccupationField) {
    if (field.status !== 'published' && field.status !== 'archived') {
      return
    }

    setArchiveError(null)
    setArchiveTarget(field)
  }

  async function confirmArchive() {
    if (!archiveTarget) return
    archiveControllerRef.current?.abort()
    const controller = new AbortController()
    archiveControllerRef.current = controller
    setIsArchiving(true)
    setArchiveError(null)

    try {
      if (archiveTarget.status === 'archived') {
        await unarchiveOccupationField(archiveTarget.code, controller.signal)
      } else {
        await archiveOccupationField(archiveTarget.code, controller.signal)
      }

      if (controller.signal.aborted) return
      setFeedback(
        archiveTarget.status === 'archived'
          ? text(`领域“${archiveTarget.display_name}”已恢复发布`, `Field “${archiveTarget.display_name}” was restored to published`)
          : text(`领域“${archiveTarget.display_name}”已归档`, `Field “${archiveTarget.display_name}” was archived`),
      )
      const nextStatus =
        archiveTarget.status === 'archived' ? 'published' : 'archived'
      setArchiveTarget(null)

      if (statusFilter && statusFilter !== nextStatus) {
        setState({ status: 'loading' })
        setPage(1)
        setStatusFilter(nextStatus)
      } else {
        reloadFields()
      }
    } catch (error: unknown) {
      if (!controller.signal.aborted) {
        setArchiveError(
          error instanceof ApiRequestError
            ? error.message
            : error instanceof Error
              ? error.message
              : text('领域归档操作失败', 'Field archive action failed'),
        )
      }
    } finally {
      if (archiveControllerRef.current === controller) {
        archiveControllerRef.current = null
        setIsArchiving(false)
      }
    }
  }

  return (
    <section
      className="resource-page occupation-fields-page"
      aria-labelledby="occupation-fields-heading"
    >
      <ResourcePageHeader
        icon={Layers3}
        headingId="occupation-fields-heading"
        eyebrow={text('知识分类', 'Knowledge taxonomy')}
        title={text('领域字典', 'Field dictionary')}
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
              <Plus size={16} aria-hidden="true" />{text('新建领域', 'New field')}
            </button>
          ) : undefined
        }
      />

      {feedback && (
        <ResourceFeedback
          tone="success"
          title={text('领域信息已保存', 'Field saved')}
          action={
            <button
              className="rw-button rw-button--quiet"
              type="button"
              onClick={() => setFeedback(null)}
            >
              {text('关闭', 'Close')}
            </button>
          }
        >
          {feedback}
        </ResourceFeedback>
      )}

      <div className="rw-collection field-directory">
        <div className="field-directory__filters">
          <div
            className="rw-segmented"
            role="group"
            aria-label={text('生命周期筛选', 'Lifecycle filter')}
          >
            <button
              type="button"
              aria-pressed={statusFilter === ''}
              className={statusFilter === '' ? 'is-active' : ''}
              onClick={() => applyStatusFilter('')}
            >
              {text('全部', 'All')}
            </button>
            {occupationFieldStatusOrder.map((status) => (
              <button
                key={status}
                type="button"
                aria-pressed={statusFilter === status}
                className={statusFilter === status ? 'is-active' : ''}
                onClick={() => applyStatusFilter(status)}
              >
                {getOccupationFieldStatusMeta(status, language).label}
              </button>
            ))}
          </div>
        </div>

        <div className="rw-collection__titlebar">
          <div>
            <h2 id="occupation-fields-list-heading">{text('领域清单', 'Fields')}</h2>
          </div>
          <div className="rw-directory__tools">
            {state.status === 'success' && (
              <span className="rw-count">{text(`${state.data.total} 个领域`, `${state.data.total} fields`)}</span>
            )}
            <button
              className="rw-icon-button"
              type="button"
              onClick={reloadFields}
              aria-label={text('刷新领域字典', 'Refresh field dictionary')}
              title={text('刷新', 'Refresh')}
            >
              <RefreshCw size={15} aria-hidden="true" />
            </button>
          </div>
        </div>

        {state.status === 'loading' && (
          <div className="field-directory__feedback">
            <ResourceFeedback tone="loading">
              {text('正在读取领域字典……', 'Loading field dictionary…')}
            </ResourceFeedback>
          </div>
        )}

        {state.status === 'error' && (
          <div className="field-directory__feedback">
            <ResourceFeedback
              tone="error"
              title={text('领域字典不可用', 'Field dictionary unavailable')}
              action={
                <button
                  className="rw-button"
                  type="button"
                  onClick={reloadFields}
                >
                  {text('重新加载', 'Reload')}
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
                title={text('当前阶段没有领域', 'No fields in this lifecycle')}
                description={canEdit ? text('切换生命周期，或新建一个已发布领域。', 'Switch lifecycle or create a published field.') : text('切换生命周期后重试。', 'Switch lifecycle and try again.')}
                action={
                  canEdit ? (
                    <button
                      className="rw-button rw-button--primary"
                      type="button"
                      onClick={() => setEditor({ mode: 'create' })}
                    >
                      <Plus size={16} aria-hidden="true" />{text('新建领域', 'New field')}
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
                  <span role="columnheader">{text('领域', 'Field')}</span>
                  <span role="columnheader">{text('领域代码', 'Field code')}</span>
                  <span role="columnheader">{text('领域说明', 'Description')}</span>
                  <span role="columnheader">{text('生命周期', 'Lifecycle')}</span>
                  <span role="columnheader" aria-label={text('操作', 'Actions')} />
                </div>
              </div>

              <div role="rowgroup">
                {sortFieldsByLifecycle(state.data.items).map((field) => {
                  const statusMeta = getOccupationFieldStatusMeta(field.status, language)
                  const pillTone =
                    statusMeta.tone === 'unknown' ? 'warning' : statusMeta.tone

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
                        title={field.description ?? text('暂无说明', 'No description')}
                      >
                        {field.description ?? '—'}
                      </span>
                      <span className="field-row__status" role="cell">
                        <span className={`rw-pill rw-pill--${pillTone}`}>
                          {statusMeta.label}
                        </span>
                      </span>
                      <span className="field-row__action" role="cell">
                        {canEdit &&
                          (field.status === 'published' || field.status === 'archived') && (
                          <button
                            className="rw-button rw-button--quiet field-row__archive"
                            type="button"
                            onClick={() => requestArchive(field)}
                          >
                            {field.status === 'archived' ? <ArchiveRestore size={14} aria-hidden="true" /> : <Archive size={14} aria-hidden="true" />}
                            {field.status === 'archived' ? text('取消归档', 'Unarchive') : text('归档', 'Archive')}
                          </button>
                        )}
                        <button
                          className="rw-icon-button field-row__open"
                          type="button"
                          onClick={() => setSelectedFieldCode(field.code)}
                          aria-label={text(`打开领域 ${field.display_name}`, `Open field ${field.display_name}`)}
                          title={text('打开领域', 'Open field')}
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
            label={text('领域分页', 'Field pagination')}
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

      {archiveTarget && (
        <ResourceDrawer
          eyebrow={text('确认领域操作', 'Confirm field action')}
          title={archiveTarget.status === 'archived' ? text('取消归档领域', 'Unarchive field') : text('归档领域', 'Archive field')}
          labelledBy="field-archive-heading"
          description={archiveTarget.status === 'archived' ? text('恢复后可用于新任务。', 'Once restored, this field can be used in new tasks.') : text('归档后不再用于新任务，历史引用仍会保留。', 'Archived fields are excluded from new tasks while historical references remain.')}
          onClose={() => { if (!isArchiving) setArchiveTarget(null) }}
        >
          <div className="occupation-fields-page__archive-confirm">
            <p><strong>{archiveTarget.display_name}</strong>（<code>{archiveTarget.code}</code>）</p>
            {archiveError && <ResourceFeedback tone="error" title={text('操作失败', 'Action failed')}>{archiveError}</ResourceFeedback>}
            <footer><button className="rw-button" type="button" disabled={isArchiving} onClick={() => setArchiveTarget(null)}>{text('取消', 'Cancel')}</button><button className="rw-button rw-button--primary" type="button" disabled={isArchiving} onClick={() => { void confirmArchive() }}>{isArchiving ? text('处理中……', 'Processing…') : archiveTarget.status === 'archived' ? text('确认取消归档', 'Unarchive') : text('确认归档', 'Archive')}</button></footer>
          </div>
        </ResourceDrawer>
      )}
    </section>
  )
}
