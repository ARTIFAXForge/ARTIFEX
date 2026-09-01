import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { LoaderCircle, Plus } from 'lucide-react'

import { ApiRequestError } from '../../api/client'
import {
  createOrganization,
  validateCreateOrganization,
  type CreatedOrganization,
  type CreateOrganizationErrors,
  type CreateOrganizationValues,
} from './accountApi'
import { useLanguagePreference } from '../settings/useLanguagePreference'
import './CreateOrganizationForm.css'

export type CreateOrganizationFormProps = {
  onCreated: (organization: CreatedOrganization) => void | Promise<void>
  onCancel?: () => void
}

type CreationAttempt = {
  normalizedName: string
  idempotencyKey: string
}

const initialValues: CreateOrganizationValues = { organizationName: '' }

function createOrganizationIdempotencyKey(): string {
  const suffix =
    typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
      ? crypto.randomUUID()
      : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`
  return `artifex-organization-create-${suffix}`
}

function describeCreateOrganizationError(
  error: unknown,
  english: boolean,
): { message: string; safeToRetry: boolean } {
  if (error instanceof ApiRequestError) {
    if (error.status === 0 || error.status >= 500) {
      return {
        message: english
          ? 'The result is uncertain. You can safely retry this same organization request.'
          : '本次创建结果尚不明确，可以安全重试同一次组织创建请求。',
        safeToRetry: true,
      }
    }
    return { message: error.message, safeToRetry: false }
  }
  if (error instanceof TypeError) {
    return {
      message: english
        ? 'The result is uncertain. You can safely retry this same organization request.'
        : '本次创建结果尚不明确，可以安全重试同一次组织创建请求。',
      safeToRetry: true,
    }
  }
  return {
    message: english
      ? 'Could not create the organization. Try again.'
      : '暂时无法创建组织，请稍后重试。',
    safeToRetry: false,
  }
}

export function CreateOrganizationForm({
  onCreated,
  onCancel,
}: CreateOrganizationFormProps) {
  const language = useLanguagePreference()
  const english = language === 'en-US'
  const text = (zh: string, en: string) => english ? en : zh
  const requestRef = useRef<AbortController | null>(null)
  const attemptRef = useRef<CreationAttempt | null>(null)
  const formRef = useRef<HTMLFormElement>(null)
  const organizationNameId = useId()
  const [values, setValues] = useState(initialValues)
  const [errors, setErrors] = useState<CreateOrganizationErrors>({})
  const [requestError, setRequestError] = useState<string | null>(null)
  const [safeToRetry, setSafeToRetry] = useState(false)
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => () => requestRef.current?.abort(), [])

  function updateName(value: string) {
    setValues({ organizationName: value })
    setErrors({})
    setRequestError(null)
    setSafeToRetry(false)
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (submitting || requestRef.current) return

    const validation = validateCreateOrganization(values)
    if (!validation.valid) {
      setErrors(validation.errors)
      setRequestError(null)
      window.requestAnimationFrame(() => {
        formRef.current
          ?.querySelector<HTMLElement>('[aria-invalid="true"]')
          ?.focus()
      })
      return
    }

    const normalizedName = validation.input.organization_name
    const previousAttempt = attemptRef.current
    const idempotencyKey =
      previousAttempt?.normalizedName === normalizedName
        ? previousAttempt.idempotencyKey
        : createOrganizationIdempotencyKey()
    attemptRef.current = { normalizedName, idempotencyKey }

    const controller = new AbortController()
    requestRef.current = controller
    setSubmitting(true)
    setErrors({})
    setRequestError(null)
    setSafeToRetry(false)

    try {
      const result = await createOrganization(validation.input, {
        idempotencyKey,
        signal: controller.signal,
      })
      if (controller.signal.aborted) return

      attemptRef.current = null
      setValues(initialValues)
      await onCreated(result.organization)
    } catch (error: unknown) {
      if (!controller.signal.aborted) {
        const described = describeCreateOrganizationError(error, english)
        setRequestError(described.message)
        setSafeToRetry(described.safeToRetry)
      }
    } finally {
      if (!controller.signal.aborted) {
        requestRef.current = null
        setSubmitting(false)
      }
    }
  }

  return (
    <form
      ref={formRef}
      className="create-organization-form"
      onSubmit={(event) => void handleSubmit(event)}
      noValidate
    >
      {requestError && (
        <div className="create-organization-form__notice create-organization-form__notice--error" role="alert">
          {requestError}
        </div>
      )}

      <label className="create-organization-form__field" htmlFor={organizationNameId}>
        <span>
          {text('组织名称', 'Organization name')} <em>{text('必填', 'Required')}</em>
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
          onChange={(event) => updateName(event.target.value)}
          placeholder={text('例如：智造人才研究院', 'For example: Talent Research Lab')}
        />
        <small id={`${organizationNameId}-help`}>
          {text(
            '组织负责成员与治理边界；工作区将在下一步按需创建。',
            'The organization owns membership and governance. Workspaces can be created next.',
          )}
        </small>
        {errors.organizationName && (
          <small id={`${organizationNameId}-error`} className="create-organization-form__field-error" role="alert">
            {english ? 'Enter an organization name.' : errors.organizationName}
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
            {text('取消', 'Cancel')}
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
          {submitting
            ? text('正在创建…', 'Creating…')
            : safeToRetry
              ? text('安全重试本次创建', 'Safely retry creation')
              : text('创建组织', 'Create organization')}
        </button>
      </footer>
    </form>
  )
}
