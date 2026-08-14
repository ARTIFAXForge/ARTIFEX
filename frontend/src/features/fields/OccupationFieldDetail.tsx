import { useEffect, useRef, useState } from 'react'
import { ApiRequestError } from '../../api/client'
import {
  getOccupationField,
  type OccupationField,
} from './api'
import { canEditOccupationField } from './fieldActions'
import { getOccupationFieldStatusMeta } from './fieldStatus'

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
    return '没有找到该领域，它可能已被移除或领域代码已经失效'
  }

  if (error instanceof ApiRequestError) {
    return `${error.message}（${error.code}）`
  }

  if (error instanceof TypeError) {
    return '无法连接领域服务，请确认共享 Mock 或后端服务已启动'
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
      ? getOccupationFieldStatusMeta(visibleState.data.status)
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
            <p>领域详情</p>
            <h2 id="occupation-field-detail-heading">
              {visibleState.status === 'success'
                ? visibleState.data.display_name
                : '岗位领域'}
            </h2>
          </div>
          <button
            type="button"
            onClick={() => dialogRef.current?.close()}
          >
            关闭
          </button>
        </header>

        <div className="occupation-field-detail__code">
          <span>领域代码</span>
          <code>{code}</code>
        </div>

        {visibleState.status === 'loading' && (
          <p className="occupation-field-detail__loading" role="status">
            正在加载领域详情……
          </p>
        )}

        {visibleState.status === 'error' && (
          <div className="occupation-field-detail__error">
            <p role="alert">无法加载领域详情：{visibleState.message}</p>
            <button
              type="button"
              onClick={() => {
                setState({ status: 'loading', code })
                setRequestVersion((version) => version + 1)
              }}
            >
              重新加载
            </button>
          </div>
        )}

        {visibleState.status === 'success' && statusMeta && (
          <div className="occupation-field-detail__content">
            <section aria-labelledby="occupation-field-overview-heading">
              <h3 id="occupation-field-overview-heading">基本信息</h3>
              <dl>
                <div>
                  <dt>显示名称</dt>
                  <dd>{visibleState.data.display_name}</dd>
                </div>
                <div>
                  <dt>当前状态</dt>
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
                  <dt>领域说明</dt>
                  <dd>{visibleState.data.description ?? '—'}</dd>
                </div>
              </dl>
            </section>

            <section aria-labelledby="occupation-field-scope-heading">
              <h3 id="occupation-field-scope-heading">生效范围</h3>
              <p>{statusMeta.scope}</p>
              <small>
                领域代码是岗位、抽取结果和图谱使用的稳定标识，创建后不可修改。
              </small>
            </section>

            <section
              className="occupation-field-detail__actions"
              aria-labelledby="occupation-field-actions-heading"
            >
              <div>
                <h3 id="occupation-field-actions-heading">领域操作</h3>
                <p>
                  基本信息仅可在草稿或已驳回状态编辑；生命周期操作统一在独立审核页面处理。
                </p>
              </div>

              {onEdit && canEditOccupationField(visibleState.data.status) && (
                <div className="occupation-field-detail__action-buttons">
                  <button
                    type="button"
                    onClick={() => onEdit(visibleState.data)}
                  >
                    编辑信息
                  </button>
                </div>
              )}

              {visibleState.data.status === 'rejected' ? (
                <small>
                  保存修改后，服务端会将该领域状态自动恢复为草稿。
                </small>
              ) : (
                !canEditOccupationField(visibleState.data.status) && (
                  <small>
                    当前状态不可在领域详情中修改，请前往独立审核页面处理允许的后续动作。
                  </small>
                )
              )}
            </section>
          </div>
        )}
      </article>
    </dialog>
  )
}
