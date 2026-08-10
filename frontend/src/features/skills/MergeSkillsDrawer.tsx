import { useEffect, useRef, useState, type FormEvent } from 'react'
import { mergeSkills } from './api'
import { getSkillRequestErrorMessage } from './skillErrors'
import {
  validateMergeSkillsForm,
  type MergeSkillsFormErrors,
  type MergeSkillsFormValues,
} from './skillLogic'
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
          <p>
            待合并技能将被归档，其别名、关系和证据会迁移到保留技能；重复关系可能被折叠。请先核对技能编号。
          </p>
          <p>
            当前候选只包含本页未驳回、未归档且未被合并的技能；手工输入的其他编号仍由后端执行最终状态校验。
          </p>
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
              保留技能编号 <em>必填</em>
            </span>
            <input
              autoFocus
              list="merge-skill-options"
              value={values.targetSkillId}
              aria-invalid={Boolean(errors.targetSkillId)}
              onChange={(event) => {
                updateValue('targetSkillId', event.target.value)
              }}
              placeholder="输入最终保留的 skill_id"
            />
            <datalist id="merge-skill-options">
              {skillOptions.map((skill) => (
                <option key={skill.skill_id} value={skill.skill_id}>
                  {skill.skill_name}
                </option>
              ))}
            </datalist>
            {errors.targetSkillId && (
              <small className="skill-form__field-error" role="alert">
                {errors.targetSkillId}
              </small>
            )}
          </label>

          <label className="skill-form__field">
            <span>
              待合并技能编号 <em>必填</em>
            </span>
            <textarea
              value={values.mergedSkillIdsText}
              rows={5}
              aria-invalid={Boolean(errors.mergedSkillIds)}
              onChange={(event) => {
                updateValue('mergedSkillIdsText', event.target.value)
              }}
              placeholder={'每行一个 skill_id，例如：\nskill_py\nskill_python3'}
            />
            <small>支持换行、空格或逗号分隔。</small>
            {errors.mergedSkillIds && (
              <small className="skill-form__field-error" role="alert">
                {errors.mergedSkillIds}
              </small>
            )}
          </label>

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
                “{targetSkill?.skill_name ?? confirmation.target_skill_id}”？
              </h3>
              <dl>
                <div>
                  <dt>保留技能</dt>
                  <dd>
                    <code>{confirmation.target_skill_id}</code>
                    {targetSkill && (
                      <span>当前状态：{targetSkill.status}</span>
                    )}
                  </dd>
                </div>
                <div>
                  <dt>归档并迁移</dt>
                  <dd>
                    {confirmation.merged_skill_ids.map((skillId) => (
                      <code key={skillId}>{skillId}</code>
                    ))}
                  </dd>
                </div>
                <div>
                  <dt>操作原因</dt>
                  <dd>{confirmation.reason}</dd>
                </div>
              </dl>
              <p className="skill-merge-confirm__notice">
                此操作影响已有关系和证据。点击“确认合并技能”后才会向后端提交。
              </p>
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
