import { ThemedSelect } from '../../components/forms/ThemedSelect'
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
    const category = getSkillCategoryLabel(skill.category)

    return sameCategoryCount > 1
      ? `${skill.skill_name} · ${category} · ${skill.skill_id}`
      : `${skill.skill_name} · ${category}`
  }

  function reviewMerge(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()

    const validation = validateMergeSkillsForm(values)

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
        setRequestError(getSkillRequestErrorMessage(error, 'merge'))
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
            <p>高影响操作</p>
            <h2 id="merge-skills-heading">合并技能</h2>
            <span>将重复技能迁移到一个保留技能，并归档原技能。</span>
          </div>
          <button
            type="button"
            disabled={submitting}
            onClick={() => dialogRef.current?.close()}
          >
            关闭
          </button>
        </header>

        <div className="skill-merge-warning" role="note">
          <strong>合并会改变技能引用关系</strong>
          <p>待合并技能会归档，别名、关系和证据将迁移到保留技能。</p>
        </div>

        <form className="skill-form" onSubmit={reviewMerge} noValidate>
          {requestError && (
            <div className="skill-form__request-error" role="alert">
              <strong>合并失败</strong>
              <span>{requestError}</span>
            </div>
          )}

          <label className="skill-form__field">
            <span>
              保留技能 <em>必填</em>
            </span>
            <ThemedSelect
              autoFocus
              value={values.targetSkillId}
              aria-invalid={Boolean(errors.targetSkillId)}
              onChange={(event) => {
                selectTargetSkill(event.target.value)
              }}
            >
              <option value="">请选择保留技能</option>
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
              待合并技能 <em>必填</em>
            </span>
            <div
              className="skill-merge-options"
              aria-invalid={Boolean(errors.mergedSkillIds)}
            >
              {skillOptions.length === 0 ? (
                <p>当前页没有可合并的技能。</p>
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
                      <small>{getSkillStatusLabel(skill.status)}</small>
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
              合并原因 <em>必填</em>
            </span>
            <textarea
              value={values.reason}
              rows={3}
              aria-invalid={Boolean(errors.reason)}
              onChange={(event) => {
                updateValue('reason', event.target.value)
              }}
              placeholder="说明为什么这些技能应视为同一技能"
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
              <p>最终确认</p>
              <h3 id="skill-merge-confirm-heading">
                确认将 {confirmation.merged_skill_ids.length} 个技能合并到
                “{targetSkill ? getVisibleSkillLabel(targetSkill) : '所选技能'}”？
              </h3>
              <dl>
                <div>
                  <dt>保留技能</dt>
                  <dd>
                    {targetSkill && (
                      <span>
                        {getVisibleSkillLabel(targetSkill)} · {getSkillStatusLabel(targetSkill.status)}
                      </span>
                    )}
                  </dd>
                </div>
                <div>
                  <dt>归档并迁移</dt>
                  <dd>
                    {confirmedMergedSkills.map((skill) => (
                      <span key={skill.skill_id}>{getVisibleSkillLabel(skill)}</span>
                    ))}
                  </dd>
                </div>
                <div>
                  <dt>操作原因</dt>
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
                  返回修改
                </button>
                <button
                  className="skill-button skill-button--danger"
                  type="button"
                  disabled={submitting}
                  onClick={() => void confirmMerge()}
                >
                  {submitting ? '正在合并……' : '确认合并技能'}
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
                取消
              </button>
              <button
                className="skill-button skill-button--primary"
                type="submit"
                disabled={submitting}
              >
                核对合并范围
              </button>
            </footer>
          )}
        </form>
      </article>
    </dialog>
  )
}
