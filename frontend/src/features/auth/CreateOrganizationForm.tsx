import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { Building2, LoaderCircle, Plus } from 'lucide-react'

import { ApiRequestError } from '../../api/client'
import {
  createOrganization,
  validateCreateOrganization,
  type CreatedOrganization,
  type CreateOrganizationErrors,
  type CreateOrganizationValues,
} from './accountApi'
import './CreateOrganizationForm.css'

export type CreateOrganizationFormProps = {
  onCreated: (organization: CreatedOrganization) => void
  onCancel?: () => void
}

const initialValues: CreateOrganizationValues = {
  organizationName: '',
  workspaceName: '',
}

function getCreateOrganizationError(error: unknown): string {
  if (error instanceof ApiRequestError) {
    const message = error.message.trim()
    return message || '暂时无法创建组织，请稍后重试。'
  }
  return '暂时无法创建组织，请稍后重试。'
}

export function CreateOrganizationForm({
  onCreated,
  onCancel,
}: CreateOrganizationFormProps) {
  const requestRef = useRef<AbortController | null>(null)
  const formRef = useRef<HTMLFormElement>(null)
  const organizationNameId = useId()
  const workspaceNameId = useId()
  const [values, setValues] = useState(initialValues)
  const [errors, setErrors] = useState<CreateOrganizationErrors>({})
  const [requestError, setRequestError] = useState<string | null>(null)
  const [successMessage, setSuccessMessage] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => () => requestRef.current?.abort(), [])

  function updateValue(
    key: keyof CreateOrganizationValues,
    value: string,
  ) {
    setValues((current) => ({ ...current, [key]: value }))
    setErrors((current) => ({ ...current, [key]: undefined }))
    setRequestError(null)
    setSuccessMessage(null)
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (submitting || requestRef.current) return

    const validation = validateCreateOrganization(values)
    if (!validation.valid) {
      setErrors(validation.errors)
      setRequestError(null)
      setSuccessMessage(null)
      window.requestAnimationFrame(() => {
        formRef.current
          ?.querySelector<HTMLElement>('[aria-invalid="true"]')
          ?.focus()
      })
      return
    }

    const controller = new AbortController()
    requestRef.current = controller
    setSubmitting(true)
    setErrors({})
    setRequestError(null)
    setSuccessMessage(null)

    try {
      const result = await createOrganization(validation.input, controller.signal)
      if (controller.signal.aborted) return

      onCreated(result.organization)
      setValues(initialValues)
      setSuccessMessage(`组织“${result.organization.name}”已创建。`)
    } catch (error: unknown) {
      if (!controller.signal.aborted) {
        setRequestError(getCreateOrganizationError(error))
      }
    } finally {
      if (!controller.signal.aborted) {
        requestRef.current = null
        setSubmitting(false)
      }
    }
  }

  return (
    <section
      className="create-organization-form"
      aria-labelledby={`${organizationNameId}-heading`}
    >
      <header className="create-organization-form__header">
        <span className="create-organization-form__icon" aria-hidden="true">
          <Building2 size={19} strokeWidth={1.8} />
        </span>
        <div>
          <p>工作区权限</p>
          <h2 id={`${organizationNameId}-heading`}>创建新组织</h2>
          <span>你将成为首个工作区的所有者，创建后可继续邀请成员。</span>
        </div>
      </header>

      <form
        ref={formRef}
        className="create-organization-form__body"
        onSubmit={(event) => void handleSubmit(event)}
        noValidate
      >
        {requestError && (
          <div className="create-organization-form__notice create-organization-form__notice--error" role="alert">
            {requestError}
          </div>
        )}

        {successMessage && (
          <div className="create-organization-form__notice create-organization-form__notice--success" role="status">
            {successMessage}
          </div>
        )}

        <label className="create-organization-form__field" htmlFor={organizationNameId}>
          <span>
            组织名称 <em>必填</em>
          </span>
          <input
            id={organizationNameId}
            name="organization_name"
            value={values.organizationName}
            maxLength={200}
            autoComplete="organization"
            autoFocus
            disabled={submitting}
            aria-invalid={Boolean(errors.organizationName)}
            aria-describedby={
              errors.organizationName
                ? `${organizationNameId}-error`
                : `${organizationNameId}-help`
            }
            onChange={(event) => {
              updateValue('organizationName', event.target.value)
            }}
            placeholder="例如：智造人才研究院"
          />
          <small id={`${organizationNameId}-help`}>
            1–200 个字符，保存前会自动移除首尾空格。
          </small>
          {errors.organizationName && (
            <small id={`${organizationNameId}-error`} className="create-organization-form__field-error" role="alert">
              {errors.organizationName}
            </small>
          )}
        </label>

        <label className="create-organization-form__field" htmlFor={workspaceNameId}>
          <span>
            首个工作区名称 <em>必填</em>
          </span>
          <input
            id={workspaceNameId}
            name="workspace_name"
            value={values.workspaceName}
            maxLength={200}
            disabled={submitting}
            aria-invalid={Boolean(errors.workspaceName)}
            aria-describedby={
              errors.workspaceName
                ? `${workspaceNameId}-error`
                : `${workspaceNameId}-help`
            }
            onChange={(event) => {
              updateValue('workspaceName', event.target.value)
            }}
            placeholder="例如：岗位研究"
          />
          <small id={`${workspaceNameId}-help`}>
            创建后可在该工作区内管理岗位、技能与审核流程。
          </small>
          {errors.workspaceName && (
            <small id={`${workspaceNameId}-error`} className="create-organization-form__field-error" role="alert">
              {errors.workspaceName}
            </small>
          )}
        </label>

        <footer className="create-organization-form__actions">
          {onCancel && (
            <button
              className="create-organization-form__button create-organization-form__button--secondary"
              type="button"
              disabled={submitting}
              onClick={onCancel}
            >
              取消
            </button>
          )}
          <button
            className="create-organization-form__button create-organization-form__button--primary"
            type="submit"
            disabled={submitting}
          >
            {submitting ? (
              <LoaderCircle className="create-organization-form__spinner" aria-hidden="true" size={16} />
            ) : (
              <Plus aria-hidden="true" size={16} strokeWidth={1.9} />
            )}
            {submitting ? '正在创建…' : '创建组织与工作区'}
          </button>
        </footer>
      </form>
    </section>
  )
}
