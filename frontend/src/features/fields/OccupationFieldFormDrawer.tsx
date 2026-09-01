import { useEffect, useRef, useState } from 'react'
import { ApiRequestError } from '../../api/client'
import {
  createOccupationField,
  updateOccupationField,
  type OccupationField,
} from './api'
import {
  validateOccupationFieldForm,
  type OccupationFieldFormErrors,
  type OccupationFieldFormValues,
} from './fieldForm'
import { useUiLanguage } from '../../i18n/uiLanguage'

type OccupationFieldFormDrawerProps = {
  onClose: () => void
  onSaved: (field: OccupationField) => void
} & (
  | { mode: 'create'; field?: never }
  | { mode: 'edit'; field: OccupationField }
)

function getInitialValues(
  props: OccupationFieldFormDrawerProps,
): OccupationFieldFormValues {
  if (props.mode === 'edit') {
    return {
      code: props.field.code,
      displayName: props.field.display_name,
      description: props.field.description ?? '',
    }
  }

  return {
    code: '',
    displayName: '',
    description: '',
  }
}

function getFormErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError && error.status === 404) {
    return '没有找到该领域，请刷新列表后重试'
  }

  if (
    error instanceof ApiRequestError &&
    error.code === 'FIELD_INVALID_TRANSITION'
  ) {
    return '领域状态已经变化，当前状态不允许编辑，请刷新列表后重试'
  }

  if (
    error instanceof ApiRequestError &&
    error.code === 'FIELD_CODE_CONFLICT'
  ) {
    return '该领域代码已经存在，请更换后重试'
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

  return '保存领域时发生未知错误'
}

function getFieldErrors(
  error: ApiRequestError,
): OccupationFieldFormErrors {
  const errors: OccupationFieldFormErrors = {}

  if (error.code === 'FIELD_CODE_CONFLICT') {
    errors.code = '该领域代码已经存在，请使用其他代码'
  }

  for (const detail of error.details) {
    if (!detail.reason) {
      continue
    }

    if (detail.field === 'code') {
      errors.code = detail.reason
    } else if (detail.field === 'display_name') {
      errors.displayName = detail.reason
    } else if (detail.field === 'description') {
      errors.description = detail.reason
    }
  }

  return errors
}

export function OccupationFieldFormDrawer(
  props: OccupationFieldFormDrawerProps,
) {
  const { text } = useUiLanguage()
  const { mode, onClose, onSaved } = props
  const dialogRef = useRef<HTMLDialogElement>(null)
  const submitControllerRef = useRef<AbortController | null>(null)
  const isSubmittingRef = useRef(false)
  const [values, setValues] = useState<OccupationFieldFormValues>(() =>
    getInitialValues(props),
  )
  const [errors, setErrors] = useState<OccupationFieldFormErrors>({})
  const [formError, setFormError] = useState<string | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)

  useEffect(() => {
    const dialog = dialogRef.current

    if (dialog && !dialog.open) {
      dialog.showModal()
    }

    return () => submitControllerRef.current?.abort()
  }, [])

  function updateValue(
    key: keyof OccupationFieldFormValues,
    value: string,
  ) {
    setValues((current) => ({ ...current, [key]: value }))
    setErrors((current) => ({ ...current, [key]: undefined }))
    setFormError(null)
  }

  async function submitForm() {
    if (isSubmittingRef.current) {
      return
    }

    let submitRequest: (signal: AbortSignal) => Promise<OccupationField>

    if (props.mode === 'create') {
      const result = validateOccupationFieldForm('create', values)

      if (!result.valid) {
        setErrors(result.errors)
        return
      }

      submitRequest = (signal) =>
        createOccupationField(result.input, signal)
    } else {
      const result = validateOccupationFieldForm('edit', values)

      if (!result.valid) {
        setErrors(result.errors)
        return
      }

      submitRequest = (signal) =>
        updateOccupationField(props.field.code, result.input, signal)
    }

    isSubmittingRef.current = true

    const controller = new AbortController()
    submitControllerRef.current = controller
    setErrors({})
    setFormError(null)
    setIsSubmitting(true)

    try {
      const savedField = await submitRequest(controller.signal)

      onSaved(savedField)
    } catch (error) {
      if (controller.signal.aborted) {
        return
      }

      if (error instanceof ApiRequestError) {
        setErrors(getFieldErrors(error))
      }
      setFormError(getFormErrorMessage(error))
    } finally {
      if (submitControllerRef.current === controller) {
        submitControllerRef.current = null
        isSubmittingRef.current = false

        if (!controller.signal.aborted) {
          setIsSubmitting(false)
        }
      }
    }
  }

  const title = mode === 'create' ? text('新建已发布领域', 'Create published field') : text('编辑领域信息', 'Edit field information')
  let submitLabel = mode === 'create' ? text('创建领域', 'Create field') : text('保存领域信息', 'Save field information')

  if (isSubmitting) {
    submitLabel = text('正在保存……', 'Saving…')
  }

  return (
    <dialog
      ref={dialogRef}
      className="occupation-field-form"
      aria-labelledby="occupation-field-form-heading"
      onCancel={(event) => {
        if (isSubmitting) {
          event.preventDefault()
        }
      }}
      onClose={onClose}
    >
      <form
        className="occupation-field-form__panel"
        onSubmit={(event) => {
          event.preventDefault()
          void submitForm()
        }}
      >
        <header className="occupation-field-form__header">
          <div>
            <p>{text('领域字典', 'Field catalog')}</p>
            <h2 id="occupation-field-form-heading">{title}</h2>
          </div>
          <button
            type="button"
            disabled={isSubmitting}
            onClick={() => dialogRef.current?.close()}
          >
            {text('关闭', 'Close')}
          </button>
        </header>

        <div className="occupation-field-form__notice">
          <strong>
            {mode === 'create' ? text('创建后直接发布', 'Published immediately after creation') : text('领域代码不可修改', 'Field code cannot be changed')}
          </strong>
        </div>

        <div className="occupation-field-form__body">
          <label className="occupation-field-form__field">
            <span>{text('领域代码', 'Field code')}</span>
            <input
              type="text"
              value={values.code}
              readOnly={mode === 'edit'}
              aria-invalid={Boolean(errors.code)}
              aria-describedby="occupation-field-code-help"
              onChange={(event) => updateValue('code', event.target.value)}
                  placeholder={text('例如 data_engineering', 'Example: data_engineering')}
              autoFocus={mode === 'create'}
            />
            <small id="occupation-field-code-help">
              {text('小写字母开头，仅使用小写字母、数字和下划线。', 'Start with a lowercase letter; use lowercase letters, numbers, and underscores only.')}
            </small>
            {errors.code && <em role="alert">{errors.code}</em>}
          </label>

          <label className="occupation-field-form__field">
            <span>{text('显示名称', 'Display name')}</span>
            <input
              type="text"
              value={values.displayName}
              maxLength={100}
              autoFocus={mode === 'edit'}
              aria-invalid={Boolean(errors.displayName)}
              onChange={(event) =>
                updateValue('displayName', event.target.value)
              }
              placeholder={text('例如 数据工程', 'For example: Data Engineering')}
            />
            {errors.displayName && (
              <em role="alert">{errors.displayName}</em>
            )}
          </label>

          <label className="occupation-field-form__field">
            <span>{text('领域说明', 'Field description')} <i>{text('选填', 'Optional')}</i></span>
            <textarea
              value={values.description}
              aria-invalid={Boolean(errors.description)}
              onChange={(event) =>
                updateValue('description', event.target.value)
              }
              placeholder={text('说明该领域覆盖的岗位方向和使用边界', 'Describe the job families and usage boundaries covered by this field')}
              rows={7}
            />
            {errors.description && (
              <em role="alert">{errors.description}</em>
            )}
          </label>

          {formError && (
            <div className="occupation-field-form__error" role="alert">
              {text('保存失败：', 'Save failed: ')}{formError}
            </div>
          )}
        </div>

        <footer className="occupation-field-form__footer">
          <button
            type="button"
            disabled={isSubmitting}
            onClick={() => dialogRef.current?.close()}
          >
            {text('取消', 'Cancel')}
          </button>
          <button type="submit" disabled={isSubmitting}>
            {submitLabel}
          </button>
        </footer>
      </form>
    </dialog>
  )
}
