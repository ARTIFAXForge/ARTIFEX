import { ThemedSelect } from '../../components/forms/ThemedSelect'
import { useUiLanguage } from '../../i18n/uiLanguage'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { createSkill } from './api'
import { getSkillRequestErrorMessage } from './skillErrors'
import {
  validateCreateSkillForm,
  type CreateSkillFormErrors,
  type CreateSkillFormValues,
} from './skillLogic'
import {
  getSkillCategoryLabel,
  skillCategoryOrder,
} from './skillPresentation'
import type {
  SkillMutationResult,
  SkillRequestErrorHandler,
} from './types'

export type CreateSkillDrawerProps = {
  onClose: () => void
  onCreated: (result: SkillMutationResult) => void
  onRequestError?: SkillRequestErrorHandler
}

const initialValues: CreateSkillFormValues = {
  skillName: '',
  category: 'software_development',
  description: '',
  aliasesText: '',
}

export function CreateSkillDrawer({
  onClose,
  onCreated,
  onRequestError,
}: CreateSkillDrawerProps) {
  const { language, text } = useUiLanguage()
  const dialogRef = useRef<HTMLDialogElement>(null)
  const requestRef = useRef<AbortController | null>(null)
  const [values, setValues] = useState(initialValues)
  const [errors, setErrors] = useState<CreateSkillFormErrors>({})
  const [requestError, setRequestError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    const dialog = dialogRef.current

    if (dialog && !dialog.open) {
      dialog.showModal()
    }

    return () => requestRef.current?.abort()
  }, [])

  function updateValue<Key extends keyof CreateSkillFormValues>(
    key: Key,
    value: CreateSkillFormValues[Key],
  ) {
    const errorKey = key === 'aliasesText' ? 'aliases' : key

    setValues((current) => ({ ...current, [key]: value }))
    setErrors((current) => ({ ...current, [errorKey]: undefined }))
    setRequestError(null)
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()

    if (submitting) {
      return
    }

    const validation = validateCreateSkillForm(values, language)

    if (!validation.valid) {
      setErrors(validation.errors)
      return
    }

    const controller = new AbortController()
    requestRef.current = controller
    setSubmitting(true)
    setRequestError(null)

    try {
      const result = await createSkill(validation.input, controller.signal)

      if (!controller.signal.aborted) {
        onCreated(result)
      }
    } catch (error: unknown) {
      if (!controller.signal.aborted) {
        setRequestError(getSkillRequestErrorMessage(error, 'create', language))
        onRequestError?.(error, 'create')
      }
    } finally {
      if (!controller.signal.aborted) {
        setSubmitting(false)
      }
    }
  }

  return (
    <dialog
      ref={dialogRef}
      className="skill-drawer"
      aria-labelledby="create-skill-heading"
      onCancel={(event) => {
        if (submitting) {
          event.preventDefault()
        }
      }}
      onClose={onClose}
    >
      <article className="skill-drawer__panel">
        <header className="skill-drawer__header">
          <div>
            <p>{text('技能库', 'Skills catalog')}</p>
            <h2 id="create-skill-heading">{text('新建技能', 'New skill')}</h2>
          </div>
          <button
            type="button"
            disabled={submitting}
            onClick={() => dialogRef.current?.close()}
          >
            {text('关闭', 'Close')}
          </button>
        </header>

        <form className="skill-form" onSubmit={handleSubmit} noValidate>
          {requestError && (
            <div className="skill-form__request-error" role="alert">
              <strong>{text('创建失败', 'Creation failed')}</strong>
              <span>{requestError}</span>
            </div>
          )}

          <label className="skill-form__field">
            <span>
              {text('技能名称', 'Skill name')} <em>{text('必填', 'Required')}</em>
            </span>
            <input
              autoFocus
              value={values.skillName}
              maxLength={200}
              aria-invalid={Boolean(errors.skillName)}
              aria-describedby={
                errors.skillName ? 'create-skill-name-error' : undefined
              }
              onChange={(event) => {
                updateValue('skillName', event.target.value)
              }}
              placeholder={text('例如：Python', 'For example: Python')}
            />
            {errors.skillName && (
              <small id="create-skill-name-error" role="alert">
                {errors.skillName}
              </small>
            )}
          </label>

          <label className="skill-form__field">
            <span>
              {text('技能分类', 'Skill category')} <em>{text('必填', 'Required')}</em>
            </span>
            <ThemedSelect
              value={values.category}
              aria-invalid={Boolean(errors.category)}
              onChange={(event) => {
                updateValue(
                  'category',
                  event.target.value as CreateSkillFormValues['category'],
                )
              }}
            >
              {skillCategoryOrder.map((category) => (
                <option key={category} value={category}>
                  {getSkillCategoryLabel(category, language)}
                </option>
              ))}
            </ThemedSelect>
          </label>

          <label className="skill-form__field">
            <span>{text('技能说明', 'Skill description')}</span>
            <textarea
              value={values.description}
              rows={4}
              onChange={(event) => {
                updateValue('description', event.target.value)
              }}
              placeholder={text('说明技能的适用范围或边界', 'Describe the scope or boundaries of this skill')}
            />
          </label>

          <label className="skill-form__field">
            <span>{text('技能别名', 'Skill aliases')}</span>
            <textarea
              value={values.aliasesText}
              rows={4}
              aria-invalid={Boolean(errors.aliases)}
              aria-describedby="create-skill-aliases-help"
              onChange={(event) => {
                updateValue('aliasesText', event.target.value)
              }}
              placeholder={text('每行一个别名，例如：\nPy\nPython 3', 'One alias per line, for example:\nPy\nPython 3')}
            />
            <small id="create-skill-aliases-help">
              {text('支持换行或逗号分隔；同一技能内不能重复。', 'Separate aliases with line breaks or commas; duplicates are not allowed.')}
            </small>
            {errors.aliases && (
              <small className="skill-form__field-error" role="alert">
                {errors.aliases}
              </small>
            )}
          </label>

          <footer className="skill-drawer__footer">
            <button
              className="skill-button skill-button--secondary"
              type="button"
              disabled={submitting}
              onClick={() => dialogRef.current?.close()}
            >
              {text('取消', 'Cancel')}
            </button>
            <button
              className="skill-button skill-button--primary"
              type="submit"
              disabled={submitting}
            >
              {submitting ? text('正在创建……', 'Creating…') : text('创建技能', 'Create skill')}
            </button>
          </footer>
        </form>
      </article>
    </dialog>
  )
}
