import { useState, type FormEvent } from 'react'
import { Plus, Trash2 } from 'lucide-react'
import type { OccupationField } from '../fields/api.ts'
import type { SkillItem } from '../skills/types.ts'
import type { JobLevel } from './api.ts'
import {
  cloneDraft,
  makeTextItem,
  rowId,
  validateDraft,
  type JobFormDraft,
  type JobFormSkillItem,
  type JobFormTextItem,
} from './jobFormModel.ts'
import './JobInformationForm.css'

export type { JobFormDraft, JobFormSkillItem, JobFormTextItem } from './jobFormModel.ts'

type JobInformationFormProps = {
  initialValue: JobFormDraft
  fields: OccupationField[]
  skills: SkillItem[]
  mode: 'create' | 'edit'
  busy?: boolean
  error?: string | null
  onCancel: () => void
  onSubmit: (draft: JobFormDraft, reason: string) => void
}

function clampPercent(value: string): number {
  const parsed = Number(value)
  if (!Number.isFinite(parsed)) return 0
  return Math.min(100, Math.max(0, parsed)) / 100
}

function ConfidenceInput({
  value,
  onChange,
  label = '置信度',
}: {
  value: number
  onChange: (value: number) => void
  label?: string
}) {
  return (
    <label className="jobs-form__confidence-field">
      <span>{label}</span>
      <div className="jobs-form__percent-control">
        <input
          aria-label={label}
          type="number"
          min="0"
          max="100"
          step="1"
          value={Math.round(value * 100)}
          onChange={(event) => onChange(clampPercent(event.target.value))}
        />
        <span>%</span>
      </div>
    </label>
  )
}

function EvidenceEditor({
  label,
  items,
  linkedItems = [],
  onChange,
  onAdd,
  onRemove,
}: {
  label: string
  items: string[]
  linkedItems?: string[]
  onChange: (index: number, value: string) => void
  onAdd: () => void
  onRemove: (index: number) => void
}) {
  return (
    <div className="jobs-form__evidence-editor">
      <div className="jobs-form__evidence-heading">
        <div>
          <span>证据原文（可选）</span>
          <small>填写支持这条内容的原始句子，不需要填写证据编号。</small>
        </div>
        <button className="rw-button rw-button--quiet" type="button" onClick={onAdd}>
          <Plus size={15} aria-hidden="true" />添加证据原文
        </button>
      </div>
      {linkedItems.length > 0 && (
        <details className="jobs-form__linked-evidence">
          <summary>已关联证据 {linkedItems.length} 条（只读）</summary>
          <p>这些原文来自现有 evidence ID，仅供核对，保存时不会复制为人工证据。</p>
          <ul>
            {linkedItems.map((text, index) => (
              <li key={`${label}-linked-${index}`}>{text}</li>
            ))}
          </ul>
        </details>
      )}
      {items.map((text, index) => (
        <div className="jobs-form__evidence-row" key={`${label}-${index}`}>
          <textarea
            aria-label={`${label}证据原文${index + 1}`}
            rows={2}
            value={text}
            onChange={(event) => onChange(index, event.target.value)}
            placeholder="例如：负责搭建检索增强生成链路并持续优化。"
          />
          <button
            className="jobs-form__remove-button"
            type="button"
            onClick={() => onRemove(index)}
            aria-label={`删除${label}证据原文${index + 1}`}
          >
            <Trash2 size={15} aria-hidden="true" />
          </button>
        </div>
      ))}
      {items.length === 0 && (
        <p className="jobs-form__evidence-empty">暂未添加证据原文；新建岗位可以留空。</p>
      )}
    </div>
  )
}

function TextListEditor({
  label,
  hint,
  items,
  onChange,
  onEvidenceChange,
  onAdd,
  onRemove,
}: {
  label: string
  hint: string
  items: JobFormTextItem[]
  onChange: (index: number, value: Partial<JobFormTextItem>) => void
  onEvidenceChange: (index: number, value: string[]) => void
  onAdd: () => void
  onRemove: (index: number) => void
}) {
  return (
    <section className="jobs-form__section" aria-labelledby={`jobs-form-${label}`}>
      <div className="jobs-form__section-heading">
        <div>
          <h4 id={`jobs-form-${label}`}>{label}</h4>
          <p>{hint}</p>
        </div>
        <button className="rw-button rw-button--quiet" type="button" onClick={onAdd}>
          <Plus size={15} aria-hidden="true" />添加一项
        </button>
      </div>
      <div className="jobs-form__text-list">
        {items.map((item, index) => (
          <div className="jobs-form__text-row" key={item.id}>
            <div className="jobs-form__row-heading">
              <span>{label}{index + 1}</span>
              <button
                className="jobs-form__remove-button"
                type="button"
                onClick={() => onRemove(index)}
                aria-label={`删除${label}${index + 1}`}
              >
                <Trash2 size={15} aria-hidden="true" />
              </button>
            </div>
            <textarea
              rows={2}
              value={item.text}
              onChange={(event) => onChange(index, { text: event.target.value })}
              placeholder={`填写${label}内容`}
            />
            <div className="jobs-form__claim-controls">
              <ConfidenceInput
                label={`${label}${index + 1}置信度`}
                value={item.confidence}
                onChange={(confidence) => onChange(index, { confidence })}
              />
            </div>
            <EvidenceEditor
              label={`${label}${index + 1}`}
              items={item.evidence_texts}
              linkedItems={item.linked_evidence_texts}
              onChange={(evidenceIndex, text) => {
                onEvidenceChange(index, item.evidence_texts.map((value, index) => (
                  index === evidenceIndex ? text : value
                )))
              }}
              onAdd={() => onEvidenceChange(index, [...item.evidence_texts, ''])}
              onRemove={(evidenceIndex) => onEvidenceChange(
                index,
                item.evidence_texts.filter((_, itemIndex) => itemIndex !== evidenceIndex),
              )}
            />
          </div>
        ))}
        {items.length === 0 && <p className="jobs-form__empty">暂未添加{label}。</p>}
      </div>
    </section>
  )
}

function SkillListEditor({
  title,
  required,
  items,
  skills,
  onAdd,
  onChange,
  onRemove,
}: {
  title: string
  required: boolean
  items: JobFormSkillItem[]
  skills: SkillItem[]
  onAdd: () => void
  onChange: (index: number, value: Partial<JobFormSkillItem>) => void
  onRemove: (index: number) => void
}) {
  const selectedIds = new Set(items.map((item) => item.skill_id).filter(Boolean))

  return (
    <section className="jobs-form__subsection" aria-labelledby={`jobs-form-${required ? 'required' : 'preferred'}-skills`}>
      <div className="jobs-form__section-heading">
        <div>
          <h4 id={`jobs-form-${required ? 'required' : 'preferred'}-skills`}>{title}</h4>
          <p>{required ? '岗位必须具备的能力。' : '具备后更有竞争力，但不是硬性要求。'}</p>
        </div>
        <button className="rw-button rw-button--quiet" type="button" onClick={onAdd} disabled={skills.length === 0}>
          <Plus size={15} aria-hidden="true" />添加技能
        </button>
      </div>
      <div className="jobs-form__skill-list">
        {items.map((item, index) => {
          const currentOption = skills.find((skill) => skill.skill_id === item.skill_id)
          return (
            <div className="jobs-form__skill-row" key={item.id}>
              <div className="jobs-form__row-heading">
                <span>{title}{index + 1}</span>
                <button
                  className="jobs-form__remove-button"
                  type="button"
                  onClick={() => onRemove(index)}
                  aria-label={`删除${title}${index + 1}`}
                >
                  <Trash2 size={15} aria-hidden="true" />
                </button>
              </div>
              <label>
                <span>技能名称</span>
                <select
                  value={item.skill_id}
                  onChange={(event) => {
                    const nextId = event.target.value
                    const next = skills.find((skill) => skill.skill_id === nextId)
                    onChange(index, {
                      skill_id: nextId,
                      name: next?.skill_name ?? item.name,
                      category: next?.category ?? item.category,
                    })
                  }}
                >
                  <option value="">选择已发布技能</option>
                  {item.skill_id && !currentOption && (
                    <option key={item.skill_id} value={item.skill_id}>{item.name || item.skill_id}（当前技能）</option>
                  )}
                  {skills.map((skill) => (
                    <option
                      key={skill.skill_id}
                      value={skill.skill_id}
                      disabled={selectedIds.has(skill.skill_id) && skill.skill_id !== item.skill_id}
                    >
                      {skill.skill_name}
                    </option>
                  ))}
                </select>
              </label>
              <div className="jobs-form__skill-controls">
                <label>
                  <span>权重（百分比）</span>
                  <div className="jobs-form__percent-control">
                    <input
                      type="number"
                      min="0"
                      max="100"
                      step="1"
                      value={Math.round(item.weight * 100)}
                      onChange={(event) => onChange(index, {
                        weight: clampPercent(event.target.value),
                      })}
                    />
                    <span>%</span>
                  </div>
                </label>
                <ConfidenceInput
                  label={`${title}${index + 1}置信度`}
                  value={item.confidence}
                  onChange={(confidence) => onChange(index, { confidence })}
                />
              </div>
              <EvidenceEditor
                label={`${title}${index + 1}`}
                items={item.evidence_texts}
                linkedItems={item.linked_evidence_texts}
                onChange={(evidenceIndex, text) => onChange(index, {
                  evidence_texts: item.evidence_texts.map((value, index) => (
                    index === evidenceIndex ? text : value
                  )),
                })}
                onAdd={() => onChange(index, {
                  evidence_texts: [...item.evidence_texts, ''],
                })}
                onRemove={(evidenceIndex) => onChange(index, {
                  evidence_texts: item.evidence_texts.filter((_, itemIndex) => itemIndex !== evidenceIndex),
                })}
              />
            </div>
          )
        })}
        {items.length === 0 && <p className="jobs-form__empty">暂未添加{title}。</p>}
      </div>
    </section>
  )
}

export function JobInformationForm({
  initialValue,
  fields,
  skills,
  mode,
  busy = false,
  error,
  onCancel,
  onSubmit,
}: JobInformationFormProps) {
  const [draft, setDraft] = useState<JobFormDraft>(() => cloneDraft(initialValue))
  const [reason, setReason] = useState('岗位详情页人工修改')
  const [localError, setLocalError] = useState<string | null>(null)

  function updateTextList(
    key: 'responsibilities' | 'application_scenarios',
    index: number,
    value: Partial<JobFormTextItem>,
  ) {
    setDraft((current) => ({
      ...current,
      [key]: current[key].map((item, itemIndex) =>
        itemIndex === index ? { ...item, ...value } : item,
      ),
    }))
  }

  function updateTextEvidence(
    key: 'responsibilities' | 'application_scenarios',
    index: number,
    evidence_texts: string[],
  ) {
    updateTextList(key, index, { evidence_texts })
  }

  function addTextItem(key: 'responsibilities' | 'application_scenarios') {
    setDraft((current) => ({
      ...current,
      [key]: [...current[key], makeTextItem('', current.overall_confidence)],
    }))
  }

  function removeTextItem(key: 'responsibilities' | 'application_scenarios', index: number) {
    setDraft((current) => ({
      ...current,
      [key]: current[key].filter((_, itemIndex) => itemIndex !== index),
    }))
  }

  function updateSkill(
    key: 'required_skills' | 'preferred_skills',
    index: number,
    value: Partial<JobFormSkillItem>,
  ) {
    setDraft((current) => ({
      ...current,
      [key]: current[key].map((item, itemIndex) =>
        itemIndex === index ? { ...item, ...value } : item,
      ),
    }))
  }

  function addSkill(key: 'required_skills' | 'preferred_skills', required: boolean) {
    setDraft((current) => ({
      ...current,
      [key]: [
        ...current[key],
        {
          id: rowId('skill'),
          skill_id: '',
          name: '',
          required,
          weight: 1,
          confidence: 1,
          evidence_ids: [],
          linked_evidence_texts: [],
          evidence_texts: [],
          category: null,
        },
      ],
    }))
  }

  function removeSkill(key: 'required_skills' | 'preferred_skills', index: number) {
    setDraft((current) => ({
      ...current,
      [key]: current[key].filter((_, itemIndex) => itemIndex !== index),
    }))
  }

  function updateDefinition(value: Partial<JobFormTextItem>) {
    setDraft((current) => ({
      ...current,
      definition: { ...current.definition, ...value },
    }))
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const normalizeEvidenceTexts = (items: string[]) => [...new Set(
      items.map((item) => item.trim()).filter(Boolean),
    )]
    const normalized: JobFormDraft = {
      ...draft,
      job_name: draft.job_name.trim(),
      field: draft.field.trim(),
      note: draft.note.trim(),
      definition: {
        ...draft.definition,
        text: draft.definition.text.trim(),
        evidence_texts: normalizeEvidenceTexts(draft.definition.evidence_texts),
      },
      responsibilities: draft.responsibilities
        .map((item) => ({
          ...item,
          text: item.text.trim(),
          evidence_texts: normalizeEvidenceTexts(item.evidence_texts),
        }))
        .filter((item) => item.text),
      application_scenarios: draft.application_scenarios
        .map((item) => ({
          ...item,
          text: item.text.trim(),
          evidence_texts: normalizeEvidenceTexts(item.evidence_texts),
        }))
        .filter((item) => item.text),
      required_skills: draft.required_skills.map((item) => ({
        ...item,
        name: item.name.trim(),
        evidence_texts: normalizeEvidenceTexts(item.evidence_texts),
      })),
      preferred_skills: draft.preferred_skills.map((item) => ({
        ...item,
        name: item.name.trim(),
        evidence_texts: normalizeEvidenceTexts(item.evidence_texts),
      })),
    }
    const validationError = validateDraft(normalized)
    if (validationError) {
      setLocalError(validationError)
      return
    }
    if (mode === 'edit' && !reason.trim()) {
      setLocalError('请填写本次修改说明。')
      return
    }
    setLocalError(null)
    onSubmit(normalized, reason.trim())
  }

  return (
    <form className="jobs-form" onSubmit={submit}>
      <div className="jobs-form__intro">
        <div>
          <span className="rw-eyebrow">Structured editor</span>
          <h3>{mode === 'create' ? '创建岗位信息' : '修改岗位信息'}</h3>
        </div>
        <p>使用表单维护岗位字段。置信度可以直接调整，证据填写原文即可，证据不是必填项。</p>
      </div>

      {(error || localError) && (
        <div className="jobs-form__error" role="alert">
          {error ?? localError}
        </div>
      )}

      <section className="jobs-form__section jobs-form__section--identity" aria-labelledby="jobs-form-identity">
        <div className="jobs-form__section-heading">
          <div>
            <h4 id="jobs-form-identity">基本信息</h4>
            <p>岗位名称、领域和层级用于目录检索与能力图谱归类。</p>
          </div>
        </div>
        <div className="jobs-form__grid">
          <label>
            <span>岗位名称</span>
            <input
              autoFocus
              required
              value={draft.job_name}
              onChange={(event) => setDraft((current) => ({ ...current, job_name: event.target.value }))}
              placeholder="例如：AI 应用工程师"
            />
          </label>
          <label>
            <span>{mode === 'create' ? '岗位领域（已发布）' : '岗位领域'}</span>
            <select
              required
              value={draft.field}
              onChange={(event) => setDraft((current) => ({ ...current, field: event.target.value }))}
            >
              <option value="">{mode === 'create' ? '选择已发布领域' : '选择岗位领域'}</option>
              {fields.map((field) => (
                <option key={field.code} value={field.code}>{field.display_name}</option>
              ))}
            </select>
          </label>
          <label>
            <span>岗位层级</span>
            <select
              value={draft.level}
              onChange={(event) => setDraft((current) => ({ ...current, level: event.target.value as JobLevel }))}
            >
              <option value="intern">实习</option>
              <option value="junior">初级</option>
              <option value="intermediate">中级</option>
              <option value="senior">高级</option>
              <option value="expert">专家</option>
            </select>
          </label>
        </div>
        <div className="jobs-form__claim-controls jobs-form__claim-controls--identity">
          <ConfidenceInput
            label="整体置信度"
            value={draft.overall_confidence}
            onChange={(overall_confidence) => setDraft((current) => ({ ...current, overall_confidence }))}
          />
        </div>
        <label>
          <span>岗位定义</span>
          <textarea
            required
            rows={4}
            value={draft.definition.text}
            onChange={(event) => updateDefinition({ text: event.target.value })}
            placeholder="用一到两句话说明这个岗位解决什么问题。"
          />
        </label>
        <div className="jobs-form__claim-controls">
          <ConfidenceInput
            value={draft.definition.confidence}
            onChange={(confidence) => updateDefinition({ confidence })}
          />
        </div>
        <EvidenceEditor
          label="岗位定义"
          items={draft.definition.evidence_texts}
          linkedItems={draft.definition.linked_evidence_texts}
          onChange={(index, text) => updateDefinition({
            evidence_texts: draft.definition.evidence_texts.map((value, itemIndex) => (
              itemIndex === index ? text : value
            )),
          })}
          onAdd={() => updateDefinition({ evidence_texts: [...draft.definition.evidence_texts, ''] })}
          onRemove={(index) => updateDefinition({
            evidence_texts: draft.definition.evidence_texts.filter((_, itemIndex) => itemIndex !== index),
          })}
        />
        <label>
          <span>岗位备注 <small>选填，最多 2000 个字符</small></span>
          <textarea
            rows={3}
            maxLength={2000}
            value={draft.note}
            onChange={(event) => setDraft((current) => ({ ...current, note: event.target.value }))}
            placeholder="记录人工判断、维护说明或后续核验事项。"
          />
        </label>
      </section>

      <TextListEditor
        label="核心职责"
        hint="每一项职责单独维护，置信度和证据原文都可以按项调整。"
        items={draft.responsibilities}
        onChange={(index, value) => updateTextList('responsibilities', index, value)}
        onEvidenceChange={(index, value) => updateTextEvidence('responsibilities', index, value)}
        onAdd={() => addTextItem('responsibilities')}
        onRemove={(index) => removeTextItem('responsibilities', index)}
      />
      <TextListEditor
        label="应用场景"
        hint="填写岗位实际服务的业务、产品或工作场景。"
        items={draft.application_scenarios}
        onChange={(index, value) => updateTextList('application_scenarios', index, value)}
        onEvidenceChange={(index, value) => updateTextEvidence('application_scenarios', index, value)}
        onAdd={() => addTextItem('application_scenarios')}
        onRemove={(index) => removeTextItem('application_scenarios', index)}
      />

      <section className="jobs-form__section" aria-labelledby="jobs-form-skills">
        <div className="jobs-form__section-heading">
          <div>
            <h4 id="jobs-form-skills">能力要求</h4>
            <p>技能关系的权重和置信度可调整；证据只填写原文，可不添加。</p>
          </div>
        </div>
        {skills.length === 0 && (
          <p className="jobs-form__notice">暂未读取到已发布技能。可先保存文字信息，技能字典可用后再添加技能。</p>
        )}
        <SkillListEditor
          title="必备技能"
          required
          items={draft.required_skills}
          skills={skills}
          onAdd={() => addSkill('required_skills', true)}
          onChange={(index, value) => updateSkill('required_skills', index, value)}
          onRemove={(index) => removeSkill('required_skills', index)}
        />
        <SkillListEditor
          title="加分技能"
          required={false}
          items={draft.preferred_skills}
          skills={skills}
          onAdd={() => addSkill('preferred_skills', false)}
          onChange={(index, value) => updateSkill('preferred_skills', index, value)}
          onRemove={(index) => removeSkill('preferred_skills', index)}
        />
      </section>

      {mode === 'edit' && (
        <label className="jobs-form__reason">
          <span>本次修改说明</span>
          <input
            required
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            placeholder="例如：补充职责并调整技能权重"
          />
        </label>
      )}

      {mode === 'edit' && (
        <p className="jobs-form__version-note">
          当前整体置信度 {Math.round(draft.overall_confidence * 100)}%。保存后会生成新的人工修订版本，旧版本仍可审计。
        </p>
      )}

      <footer className="jobs-form__actions">
        <button className="rw-button" type="button" onClick={onCancel} disabled={busy}>取消</button>
        <button className="rw-button rw-button--primary" type="submit" disabled={busy || (mode === 'create' && fields.length === 0)}>
          {busy ? '保存中……' : mode === 'create' ? '创建岗位' : '保存岗位信息'}
        </button>
      </footer>
    </form>
  )
}
