import { ThemedSelect } from '../../components/forms/ThemedSelect'
import { useState, type FormEvent } from 'react'
import { Plus, Trash2 } from 'lucide-react'
import type { OccupationField } from '../fields/api.ts'
import type { SkillItem } from '../skills/types.ts'
import type { JobLevel } from './api.ts'
import { useUiLanguage } from '../../i18n/uiLanguage.ts'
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
  const { text } = useUiLanguage()
  const displayLabel = label === '置信度' ? text('置信度', 'Confidence') : label
  return (
    <label className="jobs-form__confidence-field">
      <span>{displayLabel}</span>
      <div className="jobs-form__percent-control">
        <input
          aria-label={displayLabel}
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
  const { text } = useUiLanguage()
  return (
    <div className="jobs-form__evidence-editor">
      <div className="jobs-form__evidence-heading">
        <div>
          <span>{text('证据原文（可选）', 'Source evidence (optional)')}</span>
        </div>
        <button className="rw-button rw-button--quiet" type="button" onClick={onAdd}>
          <Plus size={15} aria-hidden="true" />{text('添加证据原文', 'Add source evidence')}
        </button>
      </div>
      {linkedItems.length > 0 && (
        <details className="jobs-form__linked-evidence">
          <summary>{text('已关联证据', 'Linked evidence')} {linkedItems.length} {text('条（只读）', '(read-only)')}</summary>
          <ul>
          {linkedItems.map((evidenceText, index) => (
              <li key={`${label}-linked-${index}`}>{evidenceText}</li>
            ))}
          </ul>
        </details>
      )}
      {items.map((evidenceText, index) => (
        <div className="jobs-form__evidence-row" key={`${label}-${index}`}>
          <textarea
            aria-label={`${label} ${text('证据原文', 'source evidence')} ${index + 1}`}
            rows={2}
            value={evidenceText}
            onChange={(event) => onChange(index, event.target.value)}
            placeholder={text('例如：负责搭建检索增强生成链路并持续优化。', 'For example: Build and continuously optimize a retrieval-augmented generation pipeline.')}
          />
          <button
            className="jobs-form__remove-button"
            type="button"
            onClick={() => onRemove(index)}
            aria-label={`${text('删除', 'Remove')} ${label} ${text('证据原文', 'source evidence')} ${index + 1}`}
          >
            <Trash2 size={15} aria-hidden="true" />
          </button>
        </div>
      ))}
      {items.length === 0 && (
        <p className="jobs-form__evidence-empty">{text('暂未添加证据原文；新建岗位可以留空。', 'No source evidence has been added. It may be left empty when creating a job.')}</p>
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
  const { text } = useUiLanguage()
  return (
    <section className="jobs-form__section" aria-labelledby={`jobs-form-${label}`}>
      <div className="jobs-form__section-heading">
        <div>
          <h4 id={`jobs-form-${label}`}>{label}</h4>
          <p>{hint}</p>
        </div>
        <button className="rw-button rw-button--quiet" type="button" onClick={onAdd}>
          <Plus size={15} aria-hidden="true" />{text('添加一项', 'Add item')}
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
                aria-label={`${text('删除', 'Remove')} ${label} ${index + 1}`}
              >
                <Trash2 size={15} aria-hidden="true" />
              </button>
            </div>
            <textarea
              rows={2}
              value={item.text}
              onChange={(event) => onChange(index, { text: event.target.value })}
              placeholder={`${text('填写', 'Enter')} ${label}`}
            />
            <div className="jobs-form__claim-controls">
              <ConfidenceInput
                label={text(`${label}${index + 1}置信度`, `${label} ${index + 1} confidence`)}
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
        {items.length === 0 && <p className="jobs-form__empty">{text('暂未添加', 'No')} {label} {text('。', 'added.')}</p>}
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
  const { text } = useUiLanguage()
  const selectedIds = new Set(items.map((item) => item.skill_id).filter(Boolean))

  return (
    <section className="jobs-form__subsection" aria-labelledby={`jobs-form-${required ? 'required' : 'preferred'}-skills`}>
      <div className="jobs-form__section-heading">
        <div>
          <h4 id={`jobs-form-${required ? 'required' : 'preferred'}-skills`}>{title}</h4>
          <p>{required ? text('岗位必须具备的能力。', 'Capabilities required for the job.') : text('具备后更有竞争力，但不是硬性要求。', 'Capabilities that improve competitiveness but are not mandatory.')}</p>
        </div>
        <button className="rw-button rw-button--quiet" type="button" onClick={onAdd} disabled={skills.length === 0}>
          <Plus size={15} aria-hidden="true" />{text('添加技能', 'Add skill')}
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
                  aria-label={`${text('删除', 'Remove')} ${title} ${index + 1}`}
                >
                  <Trash2 size={15} aria-hidden="true" />
                </button>
              </div>
              <label>
                <span>{text('技能名称', 'Skill name')}</span>
                <ThemedSelect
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
                  <option value="">{text('选择已发布技能', 'Select a published skill')}</option>
                  {item.skill_id && !currentOption && (
                    <option key={item.skill_id} value={item.skill_id}>{item.name || text('当前技能', 'Current skill')} ({text('当前技能', 'current')})</option>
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
                </ThemedSelect>
              </label>
              <div className="jobs-form__skill-controls">
                <label>
                  <span>{text('权重（百分比）', 'Weight (percent)')}</span>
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
                  label={text(`${title}${index + 1}置信度`, `${title} ${index + 1} confidence`)}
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
        {items.length === 0 && <p className="jobs-form__empty">{text('暂未添加', 'No')} {title} {text('。', 'added.')}</p>}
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
  const { english, text } = useUiLanguage()
  const [draft, setDraft] = useState<JobFormDraft>(() => cloneDraft(initialValue))
  const [reason, setReason] = useState(() => text('岗位详情页人工修改', 'Manual edit from job details'))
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
          ecosystem_evidence_ids: [],
          ecosystem_skill_candidate_ids: [],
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
      const translatedValidation = english
        ? validationError
          .replace('请输入岗位名称。', 'Enter a job name.')
          .replace('请选择岗位领域。', 'Select a job field.')
          .replace('请输入岗位定义。', 'Enter a job definition.')
          .replace('请为每个技能关系选择技能。', 'Select a skill for every skill relation.')
          .replace('不能重复添加。', ' cannot be added more than once.')
          .replace('置信度必须填写 0% 到 100% 之间的数值。', 'Confidence must be between 0% and 100%.')
          .replace('岗位备注不能超过 2000 个字符。', 'Job notes cannot exceed 2,000 characters.')
        : validationError
      setLocalError(translatedValidation)
      return
    }
    if (mode === 'edit' && !reason.trim()) {
      setLocalError(text('请填写本次修改说明。', 'Describe this change.'))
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
          <h3>{mode === 'create' ? text('创建岗位信息', 'Create job information') : text('修改岗位信息', 'Edit job information')}</h3>
        </div>
        <p>{text('维护岗位信息、置信度与证据原文。', 'Maintain job information, confidence, and source evidence.')}</p>
      </div>

      {(error || localError) && (
        <div className="jobs-form__error" role="alert">
          {error ?? localError}
        </div>
      )}

      <section className="jobs-form__section jobs-form__section--identity" aria-labelledby="jobs-form-identity">
        <div className="jobs-form__section-heading">
          <div>
            <h4 id="jobs-form-identity">{text('基本信息', 'Basic information')}</h4>
            <p>{text('岗位名称、领域和层级用于目录检索与能力图谱归类。', 'Name, field, and level determine catalog search and capability-graph classification.')}</p>
          </div>
        </div>
        <div className="jobs-form__grid">
          <label>
            <span>{text('岗位名称', 'Job name')}</span>
            <input
              autoFocus
              required
              value={draft.job_name}
              onChange={(event) => setDraft((current) => ({ ...current, job_name: event.target.value }))}
              placeholder={text('例如：AI 应用工程师', 'For example: AI Application Engineer')}
            />
          </label>
          <label>
            <span>{mode === 'create' ? text('岗位领域（已发布）', 'Job field (published)') : text('岗位领域', 'Job field')}</span>
            <ThemedSelect
              required
              value={draft.field}
              onChange={(event) => setDraft((current) => ({ ...current, field: event.target.value }))}
            >
              <option value="">{mode === 'create' ? text('选择已发布领域', 'Select a published field') : text('选择岗位领域', 'Select a job field')}</option>
              {fields.map((field) => (
                <option key={field.code} value={field.code}>{field.display_name}</option>
              ))}
            </ThemedSelect>
          </label>
          <label>
            <span>{text('岗位层级', 'Job level')}</span>
            <ThemedSelect
              value={draft.level}
              onChange={(event) => setDraft((current) => ({ ...current, level: event.target.value as JobLevel }))}
            >
              <option value="intern">{text('实习', 'Intern')}</option>
              <option value="junior">{text('初级', 'Junior')}</option>
              <option value="intermediate">{text('中级', 'Intermediate')}</option>
              <option value="senior">{text('高级', 'Senior')}</option>
              <option value="expert">{text('专家', 'Expert')}</option>
            </ThemedSelect>
          </label>
        </div>
        <div className="jobs-form__claim-controls jobs-form__claim-controls--identity">
          <ConfidenceInput
            label={text('整体置信度', 'Overall confidence')}
            value={draft.overall_confidence}
            onChange={(overall_confidence) => setDraft((current) => ({ ...current, overall_confidence }))}
          />
        </div>
        <label>
          <span>{text('岗位定义', 'Job definition')}</span>
          <textarea
            required
            rows={4}
            value={draft.definition.text}
            onChange={(event) => updateDefinition({ text: event.target.value })}
            placeholder={text('用一到两句话说明这个岗位解决什么问题。', 'Describe in one or two sentences what problem this job solves.')}
          />
        </label>
        <div className="jobs-form__claim-controls">
          <ConfidenceInput
            value={draft.definition.confidence}
            onChange={(confidence) => updateDefinition({ confidence })}
          />
        </div>
        <EvidenceEditor
          label={text('岗位定义', 'Job definition')}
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
          <span>{text('岗位备注', 'Job notes')} <small>{text('选填，最多 2000 个字符', 'Optional, up to 2,000 characters')}</small></span>
          <textarea
            rows={3}
            maxLength={2000}
            value={draft.note}
            onChange={(event) => setDraft((current) => ({ ...current, note: event.target.value }))}
            placeholder={text('记录人工判断、维护说明或后续核验事项。', 'Record manual judgment, maintenance notes, or follow-up verification items.')}
          />
        </label>
      </section>

      <TextListEditor
        label={text('核心职责', 'Core responsibility')}
        hint={text('每项职责可单独调整。', 'Each responsibility can be adjusted independently.')}
        items={draft.responsibilities}
        onChange={(index, value) => updateTextList('responsibilities', index, value)}
        onEvidenceChange={(index, value) => updateTextEvidence('responsibilities', index, value)}
        onAdd={() => addTextItem('responsibilities')}
        onRemove={(index) => removeTextItem('responsibilities', index)}
      />
      <TextListEditor
        label={text('应用场景', 'Application scenario')}
        hint={text('填写岗位实际服务的业务、产品或工作场景。', 'Describe the business, product, or work scenarios served by this job.')}
        items={draft.application_scenarios}
        onChange={(index, value) => updateTextList('application_scenarios', index, value)}
        onEvidenceChange={(index, value) => updateTextEvidence('application_scenarios', index, value)}
        onAdd={() => addTextItem('application_scenarios')}
        onRemove={(index) => removeTextItem('application_scenarios', index)}
      />

      <section className="jobs-form__section" aria-labelledby="jobs-form-skills">
        <div className="jobs-form__section-heading">
          <div>
            <h4 id="jobs-form-skills">{text('能力要求', 'Capability requirements')}</h4>
            <p>{text('调整技能权重、置信度和证据原文。', 'Adjust skill weight, confidence, and source evidence.')}</p>
          </div>
        </div>
        {skills.length === 0 && (
          <p className="jobs-form__notice">{text('暂未读取到已发布技能。可先保存文字信息，技能字典可用后再添加技能。', 'No published skills are available. Save the text first and add skills when the skill catalog is ready.')}</p>
        )}
        <SkillListEditor
          title={text('必备技能', 'Required skill')}
          required
          items={draft.required_skills}
          skills={skills}
          onAdd={() => addSkill('required_skills', true)}
          onChange={(index, value) => updateSkill('required_skills', index, value)}
          onRemove={(index) => removeSkill('required_skills', index)}
        />
        <SkillListEditor
          title={text('加分技能', 'Preferred skill')}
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
          <span>{text('本次修改说明', 'Change description')}</span>
          <input
            required
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            placeholder={text('例如：补充职责并调整技能权重', 'For example: Add responsibilities and adjust skill weights')}
          />
        </label>
      )}

      {mode === 'edit' && (
        <p className="jobs-form__version-note">
          {text('当前整体置信度', 'Current overall confidence')} {Math.round(draft.overall_confidence * 100)}%. {text('保存后会生成新的人工修订版本，旧版本仍可审计。', 'Saving creates a new manual revision; previous versions remain auditable.')}
        </p>
      )}

      <footer className="jobs-form__actions">
        <button className="rw-button" type="button" onClick={onCancel} disabled={busy}>{text('取消', 'Cancel')}</button>
        <button className="rw-button rw-button--primary" type="submit" disabled={busy || (mode === 'create' && fields.length === 0)}>
          {busy ? text('保存中……', 'Saving…') : mode === 'create' ? text('创建岗位', 'Create job') : text('保存岗位信息', 'Save job information')}
        </button>
      </footer>
    </form>
  )
}
