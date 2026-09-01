import { ThemedSelect } from '../../components/forms/ThemedSelect'
import { useUiLanguage } from '../../i18n/uiLanguage'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { mergeSkills } from './api'
import { getSkillRequestErrorMessage } from './skillErrors'
import {
  parseMergedSkillIds,
  validateMergeSkillsForm,
  type MergeSkillsFormErrors,
  type MergeSkillsFormValues,
} from './skillLogic'
import {
  getSkillCategoryLabel,
  getSkillStatusLabel,
} from './skillPresentation'
import type {
  MergeSkillsInput,
  MergeSkillsResult,
  SkillItem,
  SkillRequestErrorHandler,
} from './types'

export type MergeSkillsDrawerProps = {
  skillOptions: SkillItem[]
  onClose: () => void
  onMerged: (result: MergeSkillsResult) => void
  onRequestError?: SkillRequestErrorHandler
}

const initialValues: MergeSkillsFormValues = {
  targetSkillId: '',
  mergedSkillIdsText: '',
  reason: '',
}

export function MergeSkillsDrawer({
  skillOptions,
  onClose,
  onMerged,
  onRequestError,
}: MergeSkillsDrawerProps) {
  const { language, text } = useUiLanguage()
  const dialogRef = useRef<HTMLDialogElement>(null)
  const requestRef = useRef<AbortController | null>(null)
  const [values, setValues] = useState(initialValues)
  const [errors, setErrors] = useState<MergeSkillsFormErrors>({})
  const [confirmation, setConfirmation] = useState<MergeSkillsInput | null>(
    null,
  )
  const [requestError, setRequestError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    const dialog = dialogRef.current

    if (dialog && !dialog.open) {
      dialog.showModal()
    }

    return () => requestRef.current?.abort()
  }, [])

  function updateValue<Key extends keyof MergeSkillsFormValues>(
    key: Key,
    value: MergeSkillsFormValues[Key],
  ) {
    const errorKey =
      key === 'mergedSkillIdsText' ? 'mergedSkillIds' : key

    setValues((current) => ({ ...current, [key]: value }))
    setErrors((current) => ({ ...current, [errorKey]: undefined }))
    setConfirmation(null)
    setRequestError(null)
  }

  function selectTargetSkill(skillId: string) {
    setValues((current) => ({
      ...current,
      targetSkillId: skillId,
      mergedSkillIdsText: parseMergedSkillIds(current.mergedSkillIdsText)
        .filter((candidateId) => candidateId !== skillId)
        .join('\n'),
    }))
    setErrors((current) => ({
      ...current,
      targetSkillId: undefined,
      mergedSkillIds: undefined,
    }))
    setConfirmation(null)
    setRequestError(null)
  }

  function toggleMergedSkill(skillId: string, selected: boolean) {
    const selectedIds = new Set(parseMergedSkillIds(values.mergedSkillIdsText))

    if (selected) selectedIds.add(skillId)
    else selectedIds.delete(skillId)

    updateValue('mergedSkillIdsText', [...selectedIds].join('\n'))
  }

  function getVisibleSkillLabel(skill: SkillItem): string {
    const duplicates = skillOptions.filter(
      (candidate) => candidate.skill_name === skill.skill_name,
    )

    if (duplicates.length === 1) return skill.skill_name

    const sameCategoryCount = duplicates.filter(
      (candidate) => candidate.category === skill.category,
    ).length
    const category = getSkillCategoryLabel(skill.category, language)

    return sameCategoryCount > 1
      ? `${skill.skill_name} · ${category} · ${skill.skill_id}`
      : `${skill.skill_name} · ${category}`
  }

  function reviewMerge(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()

    const validation = validateMergeSkillsForm(values, language)

    if (!validation.valid) {
      setErrors(validation.errors)
      setConfirmation(null)
      return
    }

    setErrors({})
    setConfirmation(validation.input)
  }

  async function confirmMerge() {
    if (!confirmation || submitting) {
      return
    }

    const controller = new AbortController()
    requestRef.current = controller
    setSubmitting(true)
    setRequestError(null)

    try {
      const result = await mergeSkills(confirmation, controller.signal)

      if (!controller.signal.aborted) {
        onMerged(result)
      }
    } catch (error: unknown) {
      if (!controller.signal.aborted) {
        setRequestError(getSkillRequestErrorMessage(error, 'merge', language))
        onRequestError?.(error, 'merge')
      }
    } finally {
      if (!controller.signal.aborted) {
        setSubmitting(false)
      }
    }
  }

  const targetSkill = confirmation
    ? skillOptions.find(
        (skill) => skill.skill_id === confirmation.target_skill_id,
      )
    : null
  const selectedMergedSkillIds = parseMergedSkillIds(
    values.mergedSkillIdsText,
  )
  const confirmedMergedSkills = confirmation
    ? confirmation.merged_skill_ids
        .map((skillId) =>
          skillOptions.find((skill) => skill.skill_id === skillId),
        )
        .filter((skill): skill is SkillItem => Boolean(skill))
    : []

  return (
    <dialog
      ref={dialogRef}
      className="skill-drawer skill-drawer--merge"
      aria-labelledby="merge-skills-heading"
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
            <p>{text('高影响操作', 'High-impact action')}</p>
            <h2 id="merge-skills-heading">{text('合并技能', 'Merge skills')}</h2>
            <span>{text('将重复技能迁移到一个保留技能，并归档原技能。', 'Move duplicate skills into one retained skill and archive the originals.')}</span>
          </div>
          <button
            type="button"
            disabled={submitting}
            onClick={() => dialogRef.current?.close()}
          >
            {text('关闭', 'Close')}
          </button>
        </header>

        <div className="skill-merge-warning" role="note">
          <strong>{text('合并会改变技能引用关系', 'Merging changes skill references')}</strong>
          <p>{text('待合并技能会归档，别名、关系和证据将迁移到保留技能。', 'Merged skills are archived; aliases, relations, and evidence move to the retained skill.')}</p>
        </div>

        <form className="skill-form" onSubmit={reviewMerge} noValidate>
          {requestError && (
            <div className="skill-form__request-error" role="alert">
              <strong>{text('合并失败', 'Merge failed')}</strong>
              <span>{requestError}</span>
            </div>
          )}

          <label className="skill-form__field">
            <span>
              {text('保留技能', 'Retained skill')} <em>{text('必填', 'Required')}</em>
            </span>
            <ThemedSelect
              autoFocus
              value={values.targetSkillId}
              aria-invalid={Boolean(errors.targetSkillId)}
              onChange={(event) => {
                selectTargetSkill(event.target.value)
              }}
            >
              <option value="">{text('请选择保留技能', 'Select the retained skill')}</option>
              {skillOptions.map((skill) => (
                <option key={skill.skill_id} value={skill.skill_id}>
                  {getVisibleSkillLabel(skill)}
                </option>
              ))}
            </ThemedSelect>
            {errors.targetSkillId && (
              <small className="skill-form__field-error" role="alert">
                {errors.targetSkillId}
              </small>
            )}
          </label>

          <fieldset className="skill-form__field skill-merge-fieldset">
            <span>
              {text('待合并技能', 'Skills to merge')} <em>{text('必填', 'Required')}</em>
            </span>
            <div
              className="skill-merge-options"
              aria-invalid={Boolean(errors.mergedSkillIds)}
            >
              {skillOptions.length === 0 ? (
                <p>{text('当前页没有可合并的技能。', 'There are no mergeable skills on this page.')}</p>
              ) : skillOptions.map((skill) => {
                const disabled = values.targetSkillId === skill.skill_id
                const checked = selectedMergedSkillIds.includes(skill.skill_id)

                return (
                  <label className="skill-merge-option" key={skill.skill_id}>
                    <input
                      type="checkbox"
                      checked={checked}
                      disabled={disabled}
                      onChange={(event) =>
                        toggleMergedSkill(skill.skill_id, event.target.checked)
                      }
                    />
                    <span>
                      <strong>{getVisibleSkillLabel(skill)}</strong>
                      <small>{getSkillStatusLabel(skill.status, language)}</small>
                    </span>
                  </label>
                )
              })}
            </div>
            {errors.mergedSkillIds && (
              <small className="skill-form__field-error" role="alert">
                {errors.mergedSkillIds}
              </small>
            )}
          </fieldset>

          <label className="skill-form__field">
            <span>
              {text('合并原因', 'Reason for merging')} <em>{text('必填', 'Required')}</em>
            </span>
            <textarea
              value={values.reason}
              rows={3}
              aria-invalid={Boolean(errors.reason)}
              onChange={(event) => {
                updateValue('reason', event.target.value)
              }}
              placeholder={text('说明为什么这些技能应视为同一技能', 'Explain why these should be treated as the same skill')}
            />
            {errors.reason && (
              <small className="skill-form__field-error" role="alert">
                {errors.reason}
              </small>
            )}
          </label>

          {confirmation && (
            <section
              className="skill-merge-confirm"
              aria-labelledby="skill-merge-confirm-heading"
            >
              <p>{text('最终确认', 'Final confirmation')}</p>
              <h3 id="skill-merge-confirm-heading">
                {text(
                  `确认将 ${confirmation.merged_skill_ids.length} 个技能合并到“${targetSkill ? getVisibleSkillLabel(targetSkill) : '所选技能'}”？`,
                  `Merge ${confirmation.merged_skill_ids.length} skills into “${targetSkill ? getVisibleSkillLabel(targetSkill) : 'the selected skill'}”?`,
                )}
              </h3>
              <dl>
                <div>
                  <dt>{text('保留技能', 'Retained skill')}</dt>
                  <dd>
                    {targetSkill && (
                      <span>
                        {getVisibleSkillLabel(targetSkill)} · {getSkillStatusLabel(targetSkill.status, language)}
                      </span>
                    )}
                  </dd>
                </div>
                <div>
                  <dt>{text('归档并迁移', 'Archive and migrate')}</dt>
                  <dd>
                    {confirmedMergedSkills.map((skill) => (
                      <span key={skill.skill_id}>{getVisibleSkillLabel(skill)}</span>
                    ))}
                  </dd>
                </div>
                <div>
                  <dt>{text('操作原因', 'Reason')}</dt>
                  <dd>{confirmation.reason}</dd>
                </div>
              </dl>
              <div className="skill-merge-confirm__actions">
                <button
                  className="skill-button skill-button--secondary"
                  type="button"
                  disabled={submitting}
                  onClick={() => setConfirmation(null)}
                >
                  {text('返回修改', 'Back to edit')}
                </button>
                <button
                  className="skill-button skill-button--danger"
                  type="button"
                  disabled={submitting}
                  onClick={() => void confirmMerge()}
                >
                  {submitting ? text('正在合并……', 'Merging…') : text('确认合并技能', 'Merge skills')}
                </button>
              </div>
            </section>
          )}

          {!confirmation && (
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
                {text('核对合并范围', 'Review merge scope')}
              </button>
            </footer>
          )}
        </form>
      </article>
    </dialog>
  )
}
