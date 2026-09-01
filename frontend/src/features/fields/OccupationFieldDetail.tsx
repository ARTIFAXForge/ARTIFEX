import { useEffect, useRef, useState } from 'react'
import { ApiRequestError } from '../../api/client'
import {
  getOccupationField,
  type OccupationField,
} from './api'
import { canEditOccupationField } from './fieldActions'
import { getOccupationFieldStatusMeta } from './fieldStatus'
import { useUiLanguage } from '../../i18n/uiLanguage'

type OccupationFieldDetailProps = {
  code: string
  onClose: () => void
  /** Omitted when the current role lacks catalog.edit. */
  onEdit?: (field: OccupationField) => void
}

type DetailState =
  | { status: 'loading'; code: string }
  | { status: 'success'; code: string; data: OccupationField }
  | { status: 'error'; code: string; message: string }

function getDetailErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError && error.status === 404) {
    return '没有找到该领域，它可能已被移除'
  }

  if (error instanceof ApiRequestError) {
    return error.message
  }

  if (error instanceof TypeError) {
    return '领域服务暂不可用，请稍后重试'
  }

  if (error instanceof Error) {
    return error.message
  }

  return '加载领域详情时发生未知错误'
}

export function OccupationFieldDetail({
  code,
  onClose,
  onEdit,
}: OccupationFieldDetailProps) {
  const { language, text } = useUiLanguage()
  const dialogRef = useRef<HTMLDialogElement>(null)
  const [requestVersion, setRequestVersion] = useState(0)
  const [state, setState] = useState<DetailState>({
    status: 'loading',
    code,
  })

  useEffect(() => {
    const dialog = dialogRef.current

    if (dialog && !dialog.open) {
      dialog.showModal()
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()

    void getOccupationField(code, controller.signal)
      .then((data) => {
        if (controller.signal.aborted) {
          return
        }

        setState({ status: 'success', code, data })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) {
          return
        }

        setState({
          status: 'error',
          code,
          message: getDetailErrorMessage(error),
        })
      })

    return () => controller.abort()
  }, [code, requestVersion])

  const visibleState: DetailState =
    state.code === code ? state : { status: 'loading', code }
  const statusMeta =
    visibleState.status === 'success'
      ? getOccupationFieldStatusMeta(visibleState.data.status, language)
      : null

  return (
    <dialog
      ref={dialogRef}
      className="occupation-field-detail"
      aria-labelledby="occupation-field-detail-heading"
      onClose={onClose}
    >
      <article className="occupation-field-detail__panel">
        <header className="occupation-field-detail__header">
          <div>
            <p>{text('领域详情', 'Field details')}</p>
            <h2 id="occupation-field-detail-heading">
              {visibleState.status === 'success'
                ? visibleState.data.display_name
                : text('岗位领域', 'Job field')}
            </h2>
          </div>
          <button
            type="button"
            onClick={() => dialogRef.current?.close()}
          >
            {text('关闭', 'Close')}
          </button>
        </header>

        <div className="occupation-field-detail__code">
          <span>{text('领域代码', 'Field code')}</span>
          <code>{code}</code>
        </div>

        {visibleState.status === 'loading' && (
          <p className="occupation-field-detail__loading" role="status">
            {text('正在加载领域详情……', 'Loading field details…')}
          </p>
        )}

        {visibleState.status === 'error' && (
          <div className="occupation-field-detail__error">
            <p role="alert">{text('无法加载领域详情：', 'Unable to load field details: ')}{visibleState.message}</p>
            <button
              type="button"
              onClick={() => {
                setState({ status: 'loading', code })
                setRequestVersion((version) => version + 1)
              }}
            >
              {text('重新加载', 'Reload')}
            </button>
          </div>
        )}

        {visibleState.status === 'success' && statusMeta && (
          <div className="occupation-field-detail__content">
            <section aria-labelledby="occupation-field-overview-heading">
              <h3 id="occupation-field-overview-heading">{text('基本信息', 'Basic information')}</h3>
              <dl>
                <div>
                  <dt>{text('显示名称', 'Display name')}</dt>
                  <dd>{visibleState.data.display_name}</dd>
                </div>
                <div>
                  <dt>{text('当前状态', 'Current status')}</dt>
                  <dd>
                    <span
                      className={
                        'occupation-field-status ' +
                        `occupation-field-status--${statusMeta.tone}`
                      }
                    >
                      {statusMeta.label}
                    </span>
                  </dd>
                </div>
                <div className="occupation-field-detail__description">
                  <dt>{text('领域说明', 'Field description')}</dt>
                  <dd>{visibleState.data.description ?? '—'}</dd>
                </div>
              </dl>
            </section>

            <section aria-labelledby="occupation-field-scope-heading">
              <h3 id="occupation-field-scope-heading">{text('生效范围', 'Effective scope')}</h3>
              <p>{statusMeta.scope}</p>
              <small>{text('领域代码创建后不可修改。', 'The field code cannot be changed after creation.')}</small>
            </section>

            <section
              className="occupation-field-detail__actions"
              aria-labelledby="occupation-field-actions-heading"
            >
              <div>
                <h3 id="occupation-field-actions-heading">{text('领域操作', 'Field actions')}</h3>
                <p>{text('编辑名称与说明，或在领域清单中调整发布状态。', 'Edit the name and description, or change publication status in the field list.')}</p>
              </div>

              {onEdit && canEditOccupationField(visibleState.data.status) && (
                <div className="occupation-field-detail__action-buttons">
                  <button
                    type="button"
                    onClick={() => onEdit(visibleState.data)}
                  >
                    {text('编辑信息', 'Edit information')}
                  </button>
                </div>
              )}

              {!canEditOccupationField(visibleState.data.status) && (
                <small>
                  {visibleState.data.status === 'archived'
                    ? text('已归档领域不可直接修改，请先取消归档后再编辑。', 'Archived fields cannot be edited. Restore the field first.')
                    : text('当前领域状态不可直接修改，请先完成状态治理后再编辑。', 'This field status cannot be edited until its lifecycle state is resolved.')}
                </small>
              )}
            </section>
          </div>
        )}
      </article>
    </dialog>
  )
}
