import { useEffect, useRef, useState } from 'react'
import { ApiRequestError } from '../../api/client'
import {
  archiveOccupationField,
  publishOccupationField,
  type OccupationField,
} from './api'
import {
  getOccupationFieldActionLabel,
  type OccupationFieldAction,
} from './fieldActions'

type OccupationFieldActionDialogProps = {
  action: OccupationFieldAction
  field: OccupationField
  onClose: () => void
  onCompleted: (field: OccupationField) => void
}

function getActionErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError && error.status === 404) {
    return '没有找到该领域，请刷新列表后重试'
  }

  if (
    error instanceof ApiRequestError &&
    error.code === 'FIELD_INVALID_TRANSITION'
  ) {
    return '领域状态已经变化，当前操作不再适用，请刷新列表确认最新状态'
  }

  if (error instanceof ApiRequestError && error.status === 409) {
    return `操作与当前领域状态冲突：${error.message}`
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

  return '更新领域状态时发生未知错误'
}

export function OccupationFieldActionDialog({
  action,
  field,
  onClose,
  onCompleted,
}: OccupationFieldActionDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const submitControllerRef = useRef<AbortController | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)

  useEffect(() => {
    const dialog = dialogRef.current

    if (dialog && !dialog.open) {
      dialog.showModal()
    }

    return () => submitControllerRef.current?.abort()
  }, [])

  async function confirmAction() {
    const controller = new AbortController()
    submitControllerRef.current = controller
    setErrorMessage(null)
    setIsSubmitting(true)

    try {
      const updatedField =
        action === 'publish'
          ? await publishOccupationField(field.code, controller.signal)
          : await archiveOccupationField(field.code, controller.signal)

      onCompleted(updatedField)
    } catch (error) {
      if (controller.signal.aborted) {
        return
      }

      setErrorMessage(getActionErrorMessage(error))
      setIsSubmitting(false)
    }
  }

  const actionLabel = getOccupationFieldActionLabel(action)

  return (
    <dialog
      ref={dialogRef}
      className="occupation-field-action-dialog"
      aria-labelledby="occupation-field-action-heading"
      onCancel={(event) => {
        if (isSubmitting) {
          event.preventDefault()
        }
      }}
      onClose={onClose}
    >
      <article>
        <header>
          <span aria-hidden="true">{action === 'publish' ? '✓' : '!'}</span>
          <div>
            <p>领域状态变更</p>
            <h2 id="occupation-field-action-heading">
              确认{actionLabel}？
            </h2>
          </div>
        </header>

        <div className="occupation-field-action-dialog__body">
          <p>
            <strong>{field.display_name}</strong>
            <code>{field.code}</code>
          </p>
          {action === 'publish' ? (
            <p>
              发布后，该领域将进入可用范围，可被后续岗位导入和领域筛选引用。
              领域代码仍保持不变。
            </p>
          ) : (
            <p>
              归档后，该领域将不再用于创建新的业务数据；历史引用会保留。
              当前接口不支持恢复，请确认后再继续。
            </p>
          )}
          {errorMessage && (
            <p className="occupation-field-action-dialog__error" role="alert">
              操作失败：{errorMessage}
            </p>
          )}
        </div>

        <footer>
          <button
            type="button"
            disabled={isSubmitting}
            onClick={() => dialogRef.current?.close()}
          >
            取消
          </button>
          <button
            className={
              action === 'archive'
                ? 'occupation-field-action-dialog__danger'
                : undefined
            }
            type="button"
            disabled={isSubmitting}
            onClick={() => void confirmAction()}
          >
            {isSubmitting ? '正在处理……' : actionLabel}
          </button>
        </footer>
      </article>
    </dialog>
  )
}
