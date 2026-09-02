import { ThemedSelect } from '../../components/forms/ThemedSelect'
import { useEffect, useMemo, useRef, useState } from 'react'
import { ApiRequestError } from '../../api/client.ts'
import {
  addReviewProfileItem,
  addReviewSkill,
  confirmResume,
  getReviewResume,
  patchReviewItem,
} from './api.ts'
import { formatPercent } from './format.ts'
import type {
  ReviewExperience,
  ReviewEducation,
  ReviewField,
  ReviewPatchResult,
  ReviewProject,
  ReviewResume,
  ReviewSkill,
} from './types.ts'
import './ReviewView.css'
import { useUiLanguage } from '../../i18n/uiLanguage.ts'
import { ResumePageViewer } from './ResumePageViewer.tsx'

export type ReviewViewProps = {
  resumeId: string
  canManage: boolean
  onBackToQueue: () => void
  /** 覆盖返回按钮文案。人才库编辑入口需要回到人才库，而不是解析队列。 */
  backLabel?: string
  /** 「上一份 / 下一份」在待校对队列内连续处理。 */
  onOpenReview: (resumeId: string) => void
  /** 最后一份确认完成后进入对应人才档案。 */
  onOpenTalent: (talentId: string) => void
}

function toErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiRequestError && error.message) return error.message
  if (error instanceof Error && error.message) return error.message
  return fallback
}

/**
 * 校对写操作的乐观并发冲突：服务端 expected_revision 与当前版本不一致时返回
 * REVIEW_CONFLICT，说明这份简历在我们编辑期间被别人改过——必须重新拉取，
 * 绝不能覆盖。
 *
 * 只认这一个错误码。/resumes 的 409 还用于 REVIEW_PENDING、
 * MANUAL_ENTRY_INCOMPLETE、RESUME_NOT_REVIEWABLE 等完全不同的情况，
 * 把它们一律说成「已被其他操作更新」就是在编造原因。
 */
const reviewConflictCode = 'REVIEW_CONFLICT'

function isReviewConflict(error: unknown): boolean {
  return error instanceof ApiRequestError && error.code === reviewConflictCode
}

const conflictMessage =
  '这份简历已被其他操作更新，刚才的修改没有保存。已重新载入最新内容，请确认后重试。'

function isAbortError(error: unknown): boolean {
  return (
    typeof error === 'object' &&
    error !== null &&
    'name' in error &&
    (error as { name?: unknown }).name === 'AbortError'
  )
}

function scrollElementIntoView(element: HTMLElement | undefined): void {
  if (element && typeof element.scrollIntoView === 'function') {
    element.scrollIntoView({ block: 'nearest' })
  }
}

function skillAccessibleName(skill: ReviewSkill): string {
  const parts = [skill.name, `置信度 ${formatPercent(skill.confidence)}`]
  if (skill.status === 'pending') parts.push('待确认')
  if (skill.manually_confirmed) parts.push('人工确认')
  return parts.join('，')
}

/**
 * 「工作经历 3 段」这类摘要行由后端标记为 derived：它们是下方列表的计数，
 * 不是可确认目标（patch_review 也不接受）。老响应没有该标记时按 key 兜底。
 */
function isDerivedCountField(field: ReviewField): boolean {
  return field.derived || field.key === 'experiences' || field.key === 'projects'
}

/**
 * 真实后端校对工作台。
 *
 * 左右对照：左栏是简历原件（页面标注或原文片段），右栏是可编辑的结构化结果。
 * 点击右侧任一编辑项时，左栏自动框选对应证据。
 */
export function ReviewView({
  resumeId,
  canManage,
  onBackToQueue,
  backLabel,
  onOpenReview,
  onOpenTalent,
}: ReviewViewProps) {
  const { text } = useUiLanguage()
  const [resume, setResume] = useState<ReviewResume | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [reloadToken, setReloadToken] = useState(0)
  const [pendingCount, setPendingCount] = useState(0)
  const [activeSkillId, setActiveSkillId] = useState<string | null>(null)
  const [activeItemId, setActiveItemId] = useState<string | null>(null)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [confirmBusy, setConfirmBusy] = useState(false)
  const [inlineError, setInlineError] = useState('')
  const [editingSkillId, setEditingSkillId] = useState<string | null>(null)
  const [editingValue, setEditingValue] = useState('')
  const [editingFieldKey, setEditingFieldKey] = useState<string | null>(null)
  const [editingExperienceId, setEditingExperienceId] = useState<string | null>(null)
  const [editingEducationId, setEditingEducationId] = useState<string | null>(null)
  const [editingProjectId, setEditingProjectId] = useState<string | null>(null)
  const [addingProfileType, setAddingProfileType] = useState<
    'experience' | 'education' | 'project' | null
  >(null)
  const [newProfileValue, setNewProfileValue] = useState('')
  const [addingSkill, setAddingSkill] = useState(false)
  const [newSkillName, setNewSkillName] = useState('')
  const [newSkillLevel, setNewSkillLevel] = useState('')
  /**
   * 左栏视图。有页面标注时默认看页面——那是「这条结论从原件哪儿来的」最直接的
   * 回答；文本片段仍然保留，OCR 框偏了的时候还能靠它核对。
   */
  const [docMode, setDocMode] = useState<'page' | 'text'>('page')

  const anchorRefs = useRef(new Map<string, HTMLElement>())
  const skillRefs = useRef(new Map<string, HTMLElement>())
  /**
   * 当前校对版本号。每次写操作都带上它，服务端不匹配就返回 409。用 ref 而不是
   * state 读取，避免连续操作时闭包里拿到过期的版本号。
   */
  const revisionRef = useRef<number | null>(null)
  const [unreviewedCount, setUnreviewedCount] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    let disposed = false

    getReviewResume(resumeId, controller.signal)
      .then((data) => {
        if (disposed) return
        const skills = data.skill_groups.flatMap((group) => group.skills)
        const firstPending = skills.find((skill) => skill.status === 'pending')
        setResume(data)
        setPendingCount(data.pending_count)
        setUnreviewedCount(data.unreviewed_count)
        revisionRef.current = data.review_revision
        setActiveSkillId(
          firstPending?.id ?? data.anchors[0]?.skill_id ?? skills[0]?.id ?? null,
        )
        setActiveItemId(
          firstPending?.id ?? data.anchors[0]?.skill_id ?? skills[0]?.id ?? null,
        )
        setEditingSkillId(null)
        setEditingFieldKey(null)
        setEditingExperienceId(null)
        setEditingEducationId(null)
        setAddingProfileType(null)
        setNewProfileValue('')
        setLoading(false)
      })
      .catch((error: unknown) => {
        if (disposed || isAbortError(error)) return
        setLoadError(toErrorMessage(error, '校对数据加载失败，请稍后重试'))
        setLoading(false)
      })

    return () => {
      disposed = true
      controller.abort()
    }
  }, [resumeId, reloadToken])

  // 只有底图和标注都在时才谈得上「页面标注」：光有页码没有框，叠加层是空的。
  const hasPagePreview =
    (resume?.pages.length ?? 0) > 0 && (resume?.regions.length ?? 0) > 0

  const firstAnchorIdBySkill = useMemo(() => {
    const map = new Map<string, string>()
    for (const anchor of resume?.anchors ?? []) {
      if (!map.has(anchor.skill_id)) map.set(anchor.skill_id, anchor.id)
    }
    return map
  }, [resume])

  const skillIdSet = useMemo(() => {
    const ids = new Set<string>()
    for (const group of resume?.skill_groups ?? []) {
      for (const skill of group.skills) ids.add(skill.id)
    }
    return ids
  }, [resume])

  const focusItem = (itemId: string) => {
    setActiveItemId(itemId)
    setEditingSkillId(null)
    if (hasPagePreview) setDocMode('page')
    if (skillIdSet.has(itemId)) {
      setActiveSkillId(itemId)
      const anchorId = firstAnchorIdBySkill.get(itemId)
      if (anchorId) scrollElementIntoView(anchorRefs.current.get(anchorId))
      scrollElementIntoView(skillRefs.current.get(itemId))
      return
    }
    setActiveSkillId(null)
  }

  const selectFromAnchor = (skillId: string) => {
    focusItem(skillId)
  }

  const selectFromSkill = (skillId: string) => {
    focusItem(skillId)
  }

  /** 重新拉取最新内容；冲突后必须走这里，绝不能把本地状态当权威。 */
  const reloadAfterConflict = () => {
    setInlineError(conflictMessage)
    setEditingSkillId(null)
    setEditingFieldKey(null)
    setEditingExperienceId(null)
    setEditingEducationId(null)
    setEditingProjectId(null)
    setAddingProfileType(null)
    setLoading(true)
    setReloadToken((token) => token + 1)
  }

  /** 写操作成功后用服务端回传的版本号与计数刷新本地视图。 */
  const applyMutationResult = (result: ReviewPatchResult) => {
    if (typeof result.review_revision === 'number') {
      revisionRef.current = result.review_revision
    }
    setPendingCount(result.pending_count)
    if (typeof result.unreviewed_count === 'number') {
      setUnreviewedCount(result.unreviewed_count)
    }
    setResume((current) =>
      current
        ? {
            ...current,
            pending_count: result.pending_count,
            unreviewed_count: result.unreviewed_count ?? current.unreviewed_count,
            review_revision:
              result.review_revision ?? current.review_revision,
          }
        : current,
    )
  }

  const patchSkill = async (
    skill: ReviewSkill,
    action: 'confirm' | 'update' | 'remove',
    value?: string,
  ) => {
    if (!canManage || busyId !== null) return
    const normalizedValue = action === 'update' ? value?.trim() : undefined
    if (action === 'update' && !normalizedValue) {
      setInlineError(text('技能名称不能为空', 'Skill name cannot be empty'))
      return
    }

    setInlineError('')
    setBusyId(skill.id)
    try {
      const result = await patchReviewItem(resumeId, {
        target_type: 'skill',
        target_id: skill.id,
        action,
        ...(normalizedValue ? { value: normalizedValue } : {}),
        expected_revision: revisionRef.current,
      })
      applyMutationResult(result)
      setResume((current) => {
        if (!current) return current
        const nextGroups = current.skill_groups.map((group) => ({
          ...group,
          skills:
            action === 'remove'
              ? group.skills.filter((item) => item.id !== skill.id)
              : group.skills.map((item) =>
                  item.id === skill.id
                    ? {
                        ...item,
                        name: normalizedValue ?? item.name,
                        status: 'confirmed' as const,
                        state: item.state === 'low' ? ('default' as const) : item.state,
                        note: null,
                        manually_confirmed: true,
                      }
                    : item,
                ),
        }))
        return {
          ...current,
          pending_count: result.pending_count,
          skills_extracted:
            action === 'remove'
              ? Math.max(0, current.skills_extracted - 1)
              : current.skills_extracted,
          anchors:
            action === 'remove'
              ? current.anchors.filter((anchor) => anchor.skill_id !== skill.id)
              : current.anchors.map((anchor) =>
                  anchor.skill_id === skill.id
                    ? {
                        ...anchor,
                        label: normalizedValue ?? anchor.label,
                        state: 'high' as const,
                      }
                    : anchor,
                ),
          skill_groups: nextGroups,
        }
      })
      if (action === 'remove') setActiveSkillId(null)
      setEditingSkillId(null)
      setEditingValue('')
    } catch (error) {
      if (isReviewConflict(error)) {
        reloadAfterConflict()
        return
      }
      setInlineError(toErrorMessage(error, '技能校对失败，请稍后重试'))
    } finally {
      setBusyId(null)
    }
  }

  const patchField = async (
    field: ReviewField,
    action: 'confirm' | 'update',
    value?: string,
  ) => {
    const nextValue = value?.trim()
    if (!canManage || busyId !== null) return
    if (action === 'update' && !nextValue) {
      setInlineError(text('字段内容不能为空', 'Field content cannot be empty'))
      return
    }
    setInlineError('')
    setBusyId(field.key)
    try {
      const result = await patchReviewItem(resumeId, {
        target_type: 'field',
        target_id: field.key,
        action,
        ...(nextValue ? { value: nextValue } : {}),
        expected_revision: revisionRef.current,
      })
      applyMutationResult(result)
      setResume((current) => current ? {
        ...current,
        basic_fields: current.basic_fields.map((item) =>
          item.key === field.key
            ? { ...item, value: nextValue ?? item.value, confirmed: true }
            : item,
        ),
      } : current)
      setEditingFieldKey(null)
      setEditingValue('')
    } catch (error) {
      if (isReviewConflict(error)) {
        reloadAfterConflict()
        return
      }
      setInlineError(toErrorMessage(error, '字段校对失败，请稍后重试'))
    } finally {
      setBusyId(null)
    }
  }

  const patchExperience = async (
    experience: ReviewExperience,
    action: 'confirm' | 'update' | 'remove',
    value?: string,
  ) => {
    const nextValue = value?.trim()
    if (!canManage || busyId !== null) return
    if (action === 'update' && !nextValue) {
      setInlineError(text('经历内容不能为空', 'Experience content cannot be empty'))
      return
    }
    setInlineError('')
    setBusyId(experience.id)
    try {
      const result = await patchReviewItem(resumeId, {
        target_type: 'experience',
        target_id: experience.id,
        action,
        ...(nextValue ? { value: nextValue } : {}),
        expected_revision: revisionRef.current,
      })
      applyMutationResult(result)
      setResume((current) => current ? {
        ...current,
        experiences: action === 'remove'
          ? current.experiences.filter((item) => item.id !== experience.id)
          : current.experiences.map((item) =>
              item.id === experience.id
                ? {
                    ...item,
                    title: nextValue ?? item.title,
                    status: 'confirmed',
                    warning: null,
                  }
                : item,
            ),
      } : current)
      setEditingExperienceId(null)
      setEditingValue('')
    } catch (error) {
      if (isReviewConflict(error)) {
        reloadAfterConflict()
        return
      }
      setInlineError(toErrorMessage(error, '经历校对失败，请稍后重试'))
    } finally {
      setBusyId(null)
    }
  }

  const patchEducation = async (
    education: ReviewEducation,
    action: 'confirm' | 'update' | 'remove',
    value?: string,
  ) => {
    const nextValue = value?.trim()
    if (!canManage || busyId !== null) return
    if (action === 'update' && !nextValue) {
      setInlineError(text('教育经历内容不能为空', 'Education content cannot be empty'))
      return
    }
    setInlineError('')
    setBusyId(education.id)
    try {
      const result = await patchReviewItem(resumeId, {
        target_type: 'education',
        target_id: education.id,
        action,
        ...(nextValue ? { value: nextValue } : {}),
        expected_revision: revisionRef.current,
      })
      applyMutationResult(result)
      setResume((current) => current ? {
        ...current,
        educations: action === 'remove'
          ? current.educations.filter((item) => item.id !== education.id)
          : current.educations.map((item) =>
              item.id === education.id
                ? { ...item, title: nextValue ?? item.title, status: 'confirmed', warning: null }
                : item,
            ),
      } : current)
      setEditingEducationId(null)
      setEditingValue('')
    } catch (error) {
      if (isReviewConflict(error)) {
        reloadAfterConflict()
        return
      }
      setInlineError(toErrorMessage(error, '教育经历校对失败，请稍后重试'))
    } finally {
      setBusyId(null)
    }
  }

  /**
   * 项目经历。后端一直支持 target_type=project 的校对写操作，桌面端此前没有
   * 对应的编辑区，项目经历因此只能看不能改。
   */
  const patchProject = async (
    project: ReviewProject,
    action: 'confirm' | 'update' | 'remove',
    value?: string,
  ) => {
    const nextValue = value?.trim()
    if (!canManage || busyId !== null) return
    if (action === 'update' && !nextValue) {
      setInlineError(text('项目经历内容不能为空', 'Project content cannot be empty'))
      return
    }
    setInlineError('')
    setBusyId(project.id)
    try {
      const result = await patchReviewItem(resumeId, {
        target_type: 'project',
        target_id: project.id,
        action,
        ...(nextValue ? { value: nextValue } : {}),
        expected_revision: revisionRef.current,
      })
      applyMutationResult(result)
      setResume((current) => current ? {
        ...current,
        projects: action === 'remove'
          ? current.projects.filter((item) => item.id !== project.id)
          : current.projects.map((item) =>
              item.id === project.id
                ? { ...item, title: nextValue ?? item.title, status: 'confirmed', warning: null }
                : item,
            ),
      } : current)
      setEditingProjectId(null)
      setEditingValue('')
    } catch (error) {
      if (isReviewConflict(error)) {
        reloadAfterConflict()
        return
      }
      setInlineError(toErrorMessage(error, '项目经历校对失败，请稍后重试'))
    } finally {
      setBusyId(null)
    }
  }

  const commitAddedProfileItem = async (
    targetType: 'experience' | 'education' | 'project',
  ) => {
    const value = newProfileValue.trim()
    if (!value || !canManage || busyId !== null) return
    setInlineError('')
    setBusyId(`new_${targetType}`)
    try {
      const result = await addReviewProfileItem(resumeId, {
        target_type: targetType,
        value,
        expected_revision: revisionRef.current,
      })
      applyMutationResult(result)
      setNewProfileValue('')
      setAddingProfileType(null)
      setLoading(true)
      setReloadToken((token) => token + 1)
    } catch (error) {
      if (isReviewConflict(error)) {
        reloadAfterConflict()
        return
      }
      setInlineError(toErrorMessage(error, '新增履历信息失败，请稍后重试'))
    } finally {
      setBusyId(null)
    }
  }

  const commitAddedSkill = async () => {
    const name = newSkillName.trim()
    if (!name || !canManage || busyId !== null) return
    setInlineError('')
    setBusyId('new_skill')
    try {
      const result = await addReviewSkill(resumeId, {
        name,
        ...(newSkillLevel ? { level: newSkillLevel } : {}),
        expected_revision: revisionRef.current,
      })
      applyMutationResult(result)
      setNewSkillName('')
      setNewSkillLevel('')
      setAddingSkill(false)
      setLoading(true)
      setReloadToken((token) => token + 1)
    } catch (error) {
      if (isReviewConflict(error)) {
        reloadAfterConflict()
        return
      }
      setInlineError(toErrorMessage(error, '添加技能失败，请稍后重试'))
    } finally {
      setBusyId(null)
    }
  }

  const handleConfirmResume = async () => {
    if (!resume || pendingCount > 0 || !canManage || confirmBusy) return
    setInlineError('')
    setConfirmBusy(true)
    try {
      // confirm 也参与乐观并发：期间有人改过就必须失败，而不是把一份已经
      // 变化的简历直接入库。
      const result = await confirmResume(resumeId, revisionRef.current)
      revisionRef.current = result.review_revision ?? revisionRef.current
      setResume((current) => (current ? { ...current, completed: true } : current))
      if (resume.next_id) {
        onOpenReview(resume.next_id)
      } else {
        onOpenTalent(result.talent_id)
      }
    } catch (error) {
      if (isReviewConflict(error)) {
        reloadAfterConflict()
        return
      }
      setInlineError(toErrorMessage(error, '完成校对失败，请稍后重试'))
    } finally {
      setConfirmBusy(false)
    }
  }

  if (loading) {
    return (
      <div className="rpx rpx-review">
        <p className="rpx-loading">{text('校对数据加载中…', 'Loading review data…')}</p>
      </div>
    )
  }

  if (loadError || !resume) {
    return (
      <div className="rpx rpx-review">
        <p className="rpx-error" role="alert">
          {loadError || text('校对数据加载失败，请稍后重试', 'Unable to load review data. Try again later.')}{' '}
          <button
            type="button"
            className="rpx-link rpx-review__error-action"
            onClick={() => {
              setLoading(true)
              setLoadError('')
              setInlineError('')
              setReloadToken((token) => token + 1)
            }}
          >
            {text('重试', 'Retry')}
          </button>
        </p>
      </div>
    )
  }

  return (
    <div className="rpx rpx-review">
      <header className="rpx-review__topbar">
        <button type="button" className="rpx-review__back" onClick={onBackToQueue}>
          ‹ {backLabel ?? text('解析队列', 'Parsing queue')}
        </button>
        <h1 className="rpx-review__file">{resume.file_name}</h1>
        {resume.candidate_name && (
          <span className="rpx-badge rpx-badge--gray rpx-review__badge">
            {resume.candidate_name}
          </span>
        )}
        <span className="rpx-badge rpx-badge--amber rpx-review__badge">
          {text('整体置信度', 'Overall confidence')} {formatPercent(resume.overall_confidence)}
        </span>
        <span className="rpx-badge rpx-badge--amber rpx-review__badge">
          {text(`待确认 ${pendingCount} 项`, `${pendingCount} pending confirmation`)}
        </span>
        {unreviewedCount > 0 && (
          <span className="rpx-badge rpx-badge--gray rpx-review__badge">
            {/* 未逐项确认只是提示，不阻塞入库，所以和待确认分开显示。 */}
            {text('未逐项确认', 'Not individually reviewed')} {unreviewedCount}
          </span>
        )}
        <div className="rpx-review__actions">
          {inlineError && (
            <span className="rpx-review__inline-error" role="alert">
              {inlineError}
            </span>
          )}
          <button
            type="button"
            className="rpx-btn"
            disabled={!resume.prev_id}
            onClick={() => resume.prev_id && onOpenReview(resume.prev_id)}
          >
            ‹ {text('上一份', 'Previous')}
          </button>
          <button
            type="button"
            className="rpx-btn"
            disabled={!resume.next_id}
            onClick={() => resume.next_id && onOpenReview(resume.next_id)}
          >
            {text('下一份', 'Next')} ›
          </button>
          <button
            type="button"
            className="rpx-btn rpx-btn--primary rpx-review__confirm-btn"
            disabled={
              pendingCount > 0 || !canManage || confirmBusy || resume.completed
            }
            onClick={() => void handleConfirmResume()}
          >
            {resume.completed ? text('已确认入库', 'Confirmed') : text('确认入库', 'Confirm and save')}
          </button>
        </div>
      </header>

      <div className="rpx-review__body">
        <section className="rpx-review__doc" aria-label={text('简历原件', 'Original resume')}>
          <div className="rpx-review__doc-toolbar">
            <h2 className="rpx-review__doc-title">
              {hasPagePreview ? text('简历原件', 'Original resume') : text('原文证据片段', 'Source evidence excerpts')}
            </h2>
            {hasPagePreview && (
              <div className="rpx-review__doc-tabs" role="tablist">
                <button
                  type="button"
                  role="tab"
                  aria-selected={docMode === 'page'}
                  className={`rpx-ghost-button${docMode === 'page' ? ' is-active' : ''}`}
                  onClick={() => setDocMode('page')}
                >
                  {text('页面标注', 'Page annotations')}
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={docMode === 'text'}
                  className={`rpx-ghost-button${docMode === 'text' ? ' is-active' : ''}`}
                  onClick={() => setDocMode('text')}
                >
                  {text('文本片段', 'Text excerpts')}
                </button>
              </div>
            )}
          </div>
          {!hasPagePreview && (
            <p className="rpx-review__skills-note">
              {text('这份简历没有恢复出版面坐标（扫描件以外的格式或识别未给出文本框），仅显示技能级原文证据。', 'Page coordinates are unavailable for this resume, so only skill-level source evidence is shown.')}
            </p>
          )}
          {hasPagePreview && docMode === 'page' ? (
            <ResumePageViewer
              resumeId={resume.id}
              pages={resume.pages}
              regions={resume.regions}
              layoutSource={resume.layout_source}
              activeItemId={activeItemId}
              onSelectItem={focusItem}
            />
          ) : resume.anchors.length === 0 ? (
            <p className="rpx-loading">{text('当前解析结果没有可展示的原文证据。', 'The current parse result has no source evidence to display.')}</p>
          ) : (
            <div className="rpx-review__exp-list">
              {resume.anchors.map((anchor) => {
                const active = anchor.skill_id === activeSkillId
                return (
                  <button
                    key={anchor.id}
                    ref={(element) => {
                      if (element) anchorRefs.current.set(anchor.id, element)
                      else anchorRefs.current.delete(anchor.id)
                    }}
                    type="button"
                    className={`rpx-review__exp${active ? ' is-active' : ''}`}
                    aria-label={`${anchor.label}：${anchor.snippet}`}
                    aria-pressed={active}
                    onClick={() => selectFromAnchor(anchor.skill_id)}
                  >
                    <span className="rpx-review__exp-title">{anchor.label}</span>
                    <span className="rpx-review__evidence-snippet">
                      {anchor.snippet}
                    </span>
                    <span
                      className={`rpx-badge ${
                        anchor.state === 'review'
                          ? 'rpx-badge--amber'
                          : 'rpx-badge--green'
                      }`}
                    >
                      {anchor.state === 'review' ? text('待确认', 'Pending review') : text('已提取', 'Extracted')}
                    </span>
                  </button>
                )
              })}
            </div>
          )}
        </section>

        <section className="rpx-review__panel" aria-label={text('编辑简历', 'Edit resume')}>
          <header className="rpx-review__panel-head">
            <h2 className="rpx-review__doc-title">{text('编辑简历', 'Edit resume')}</h2>
            <p className="rpx-review__panel-hint">
              {text('点击一项即可在左侧原件上框选对应证据。', 'Select an item to highlight its evidence on the original resume.')}
            </p>
          </header>
          <section className="rpx-review__card" aria-label={text('基本信息', 'Basic information')}>
            <header className="rpx-review__card-head">
              <h2 className="rpx-review__card-title">{text('基本信息', 'Basic information')}</h2>
              <span className="rpx-review__card-count rpx-mono">{text('解析结果', 'Parse result')}</span>
            </header>
            <div className="rpx-review__fields">
              {resume.basic_fields.map((field) => (
                <div
                  key={field.key}
                  className={`rpx-review__field${activeItemId === field.key ? ' is-active' : ''}`}
                  onClick={() => focusItem(field.key)}
                >
                  <span className="rpx-review__field-label">{field.label}</span>
                  {editingFieldKey === field.key && !isDerivedCountField(field) ? (
                    <input
                      className="rpx-review__add-input"
                      aria-label={text(`修改${field.label}`, `Edit ${field.label}`)}
                      value={editingValue}
                      autoFocus
                      onChange={(event) => setEditingValue(event.target.value)}
                      onKeyDown={(event) => {
                        if (event.key === 'Enter') void patchField(field, 'update', editingValue)
                        if (event.key === 'Escape') setEditingFieldKey(null)
                      }}
                    />
                  ) : (
                    <span className="rpx-review__field-value">{field.value}</span>
                  )}
                  {field.confidence !== null && (
                    <span className="rpx-review__field-conf rpx-mono">
                      {formatPercent(field.confidence)}
                    </span>
                  )}
                  {editingFieldKey === field.key && !isDerivedCountField(field) ? (
                    <button
                      type="button"
                      className="rpx-review__mini-btn rpx-review__mini-btn--dark"
                      disabled={busyId === field.key}
                      onClick={() => void patchField(field, 'update', editingValue)}
                    >{text('保存', 'Save')}</button>
                  ) : !isDerivedCountField(field) ? (
                    <>
                      <button
                        type="button"
                        className="rpx-review__mini-btn"
                        disabled={!canManage || busyId !== null}
                        onClick={(event) => {
                          event.stopPropagation()
                          setEditingFieldKey(field.key)
                          setEditingValue(field.value)
                          focusItem(field.key)
                        }}
                      >{text('修改', 'Edit')}</button>
                      {!field.confirmed && (
                        <button
                          type="button"
                          className="rpx-review__mini-btn rpx-review__mini-btn--dark"
                          disabled={!canManage || busyId !== null}
                          onClick={() => void patchField(field, 'confirm')}
                        >{text('确认', 'Confirm')}</button>
                      )}
                    </>
                  ) : null}
                </div>
              ))}
            </div>
          </section>

          <section className="rpx-review__card" aria-label={text('工作 / 实习经历', 'Work / internship experience')}>
            <header className="rpx-review__card-head">
              <h2 className="rpx-review__card-title">{text('工作 / 实习经历', 'Work / internship experience')}</h2>
              <span className="rpx-review__card-count rpx-mono">
                {resume.experiences.length} {text('段', 'items')}
              </span>
              <button
                type="button"
                className="rpx-review__mini-btn rpx-review__card-add"
                disabled={!canManage || busyId !== null}
                onClick={() => {
                  setAddingProfileType('experience')
                  setNewProfileValue('')
                }}
              >＋ {text('添加经历', 'Add experience')}</button>
            </header>
            <div className="rpx-review__exp-list">
              {resume.experiences.length === 0 ? (
                <p className="rpx-loading">{text('未提取到工作或实习经历', 'No work or internship experience extracted')}</p>
              ) : (
                resume.experiences.map((experience) => (
                  <div key={experience.id}>
                    <div
                      className={`rpx-review__exp${activeItemId === experience.id ? ' is-active' : ''}`}
                      onClick={() => focusItem(experience.id)}
                    >
                      {editingExperienceId === experience.id ? (
                        <input
                          className="rpx-review__exp-input"
                          aria-label={text('修改经历', 'Edit experience')}
                          value={editingValue}
                          autoFocus
                          onChange={(event) => setEditingValue(event.target.value)}
                          onKeyDown={(event) => {
                            if (event.key === 'Enter') {
                              void patchExperience(experience, 'update', editingValue)
                            }
                            if (event.key === 'Escape') setEditingExperienceId(null)
                          }}
                        />
                      ) : (
                        <span className="rpx-review__exp-title">{experience.title}</span>
                      )}
                      {experience.period && (
                        <span className="rpx-review__exp-period rpx-mono">
                          {experience.period}
                        </span>
                      )}
                      {editingExperienceId === experience.id ? (
                        <button
                          type="button"
                          className="rpx-review__mini-btn rpx-review__mini-btn--dark"
                          disabled={busyId === experience.id}
                          onClick={() => void patchExperience(experience, 'update', editingValue)}
                        >{text('保存', 'Save')}</button>
                      ) : (
                        <>
                          <button
                            type="button"
                            className="rpx-review__mini-btn"
                            disabled={!canManage || busyId !== null}
                            onClick={(event) => {
                              event.stopPropagation()
                              setEditingExperienceId(experience.id)
                              setEditingValue(experience.title)
                              focusItem(experience.id)
                            }}
                          >{text('修改', 'Edit')}</button>
                          {experience.status === 'pending' && (
                            <button
                              type="button"
                              className="rpx-review__mini-btn rpx-review__mini-btn--dark"
                              disabled={!canManage || busyId !== null}
                              onClick={() => void patchExperience(experience, 'confirm')}
                              >{text('确认', 'Confirm')}</button>
                          )}
                          <button
                            type="button"
                            className="rpx-review__mini-btn"
                            disabled={!canManage || busyId !== null}
                            onClick={() => void patchExperience(experience, 'remove')}
                          >{text('移除', 'Remove')}</button>
                        </>
                      )}
                    </div>
                    {experience.warning && (
                      <p className="rpx-review__exp-warning">⚠ {experience.warning}</p>
                    )}
                  </div>
                ))
              )}
              {addingProfileType === 'experience' && (
                <div className="rpx-review__profile-add">
                  <input
                    className="rpx-review__exp-input"
                    aria-label={text('新增工作或实习经历', 'Add work or internship experience')}
                    placeholder={text('例如：示例科技 · 算法实习生 · 2025.06–2025.09', 'For example: Example Tech · Algorithm Intern · 2025.06–2025.09')}
                    value={newProfileValue}
                    autoFocus
                    onChange={(event) => setNewProfileValue(event.target.value)}
                    onKeyDown={(event) => {
                      if (event.key === 'Enter') void commitAddedProfileItem('experience')
                      if (event.key === 'Escape') setAddingProfileType(null)
                    }}
                  />
                  <button
                    type="button"
                    className="rpx-review__mini-btn rpx-review__mini-btn--dark"
                    disabled={!newProfileValue.trim() || busyId !== null}
                    onClick={() => void commitAddedProfileItem('experience')}
                  >{text('添加', 'Add')}</button>
                  <button
                    type="button"
                    className="rpx-review__mini-btn"
                    disabled={busyId !== null}
                    onClick={() => setAddingProfileType(null)}
                  >{text('取消', 'Cancel')}</button>
                </div>
              )}
            </div>
          </section>

          <section className="rpx-review__card" aria-label={text('教育经历', 'Education')}>
            <header className="rpx-review__card-head">
              <h2 className="rpx-review__card-title">{text('教育经历', 'Education')}</h2>
              <span className="rpx-review__card-count rpx-mono">
                {resume.educations.length} {text('段', 'items')}
              </span>
              <button
                type="button"
                className="rpx-review__mini-btn rpx-review__card-add"
                disabled={!canManage || busyId !== null}
                onClick={() => {
                  setAddingProfileType('education')
                  setNewProfileValue('')
                }}
              >＋ {text('添加教育', 'Add education')}</button>
            </header>
            <div className="rpx-review__edu-list">
              {resume.educations.length === 0 ? (
                <p className="rpx-loading">{text('未提取到教育经历', 'No education extracted')}</p>
              ) : (
                resume.educations.map((education) => (
                  <div
                    key={education.id}
                    className={`rpx-review__edu${activeItemId === education.id ? ' is-active' : ''}`}
                    onClick={() => focusItem(education.id)}
                  >
                    {editingEducationId === education.id ? (
                      <input
                        className="rpx-review__exp-input"
                        aria-label={text('修改教育经历', 'Edit education')}
                        value={editingValue}
                        autoFocus
                        onChange={(event) => setEditingValue(event.target.value)}
                        onKeyDown={(event) => {
                          if (event.key === 'Enter') {
                            void patchEducation(education, 'update', editingValue)
                          }
                          if (event.key === 'Escape') setEditingEducationId(null)
                        }}
                      />
                    ) : (
                      <span className="rpx-review__edu-title">{education.title}</span>
                    )}
                    {education.period && (
                      <span className="rpx-review__edu-period rpx-mono">
                        {education.period}
                      </span>
                    )}
                    {editingEducationId === education.id ? (
                      <button
                        type="button"
                        className="rpx-review__mini-btn rpx-review__mini-btn--dark"
                        disabled={busyId === education.id}
                        onClick={() => void patchEducation(education, 'update', editingValue)}
                      >{text('保存', 'Save')}</button>
                    ) : (
                      <>
                        <button
                          type="button"
                          className="rpx-review__mini-btn"
                          disabled={!canManage || busyId !== null}
                          onClick={(event) => {
                            event.stopPropagation()
                            setEditingEducationId(education.id)
                            setEditingValue(education.title)
                            focusItem(education.id)
                          }}
                        >{text('修改', 'Edit')}</button>
                        {education.status !== 'confirmed' && (
                          <button
                            type="button"
                            className="rpx-review__mini-btn rpx-review__mini-btn--dark"
                            disabled={!canManage || busyId !== null}
                            onClick={() => void patchEducation(education, 'confirm')}
                          >{text('确认', 'Confirm')}</button>
                        )}
                        <button
                          type="button"
                          className="rpx-review__mini-btn"
                          disabled={!canManage || busyId !== null}
                          onClick={() => void patchEducation(education, 'remove')}
                        >{text('移除', 'Remove')}</button>
                      </>
                    )}
                  </div>
                ))
              )}
              {addingProfileType === 'education' && (
                <div className="rpx-review__profile-add">
                  <input
                    className="rpx-review__exp-input"
                    aria-label={text('新增教育经历', 'Add education')}
                    placeholder={text(
                      '例如：示例大学 · 计算机科学 · 硕士 · 2022–2025',
                      'Example: Sample University · Computer Science · Master · 2022–2025',
                    )}
                    value={newProfileValue}
                    autoFocus
                    onChange={(event) => setNewProfileValue(event.target.value)}
                    onKeyDown={(event) => {
                      if (event.key === 'Enter') void commitAddedProfileItem('education')
                      if (event.key === 'Escape') setAddingProfileType(null)
                    }}
                  />
                  <button
                    type="button"
                    className="rpx-review__mini-btn rpx-review__mini-btn--dark"
                    disabled={!newProfileValue.trim() || busyId !== null}
                    onClick={() => void commitAddedProfileItem('education')}
                  >{text('添加', 'Add')}</button>
                  <button
                    type="button"
                    className="rpx-review__mini-btn"
                    disabled={busyId !== null}
                    onClick={() => setAddingProfileType(null)}
                  >{text('取消', 'Cancel')}</button>
                </div>
              )}
            </div>
          </section>

          <section className="rpx-review__card" aria-label={text('项目经历', 'Project experience')}>
            <header className="rpx-review__card-head">
              <h2 className="rpx-review__card-title">{text('项目经历', 'Project experience')}</h2>
              <span className="rpx-review__card-count rpx-mono">
                {resume.projects.length} {text('段', 'items')}
              </span>
              <button
                type="button"
                className="rpx-review__mini-btn rpx-review__card-add"
                disabled={!canManage || busyId !== null}
                onClick={() => {
                  setAddingProfileType('project')
                  setNewProfileValue('')
                }}
              >＋ {text('添加项目', 'Add project')}</button>
            </header>
            <div className="rpx-review__edu-list">
              {resume.projects.length === 0 ? (
                <p className="rpx-loading">{text('未提取到项目经历', 'No project experience extracted')}</p>
              ) : (
                resume.projects.map((project) => (
                  <div
                    key={project.id}
                    className={`rpx-review__edu${activeItemId === project.id ? ' is-active' : ''}`}
                    onClick={() => focusItem(project.id)}
                  >
                    {editingProjectId === project.id ? (
                      <input
                        className="rpx-review__exp-input"
                        aria-label={text('修改项目经历', 'Edit project experience')}
                        value={editingValue}
                        autoFocus
                        onChange={(event) => setEditingValue(event.target.value)}
                        onKeyDown={(event) => {
                          if (event.key === 'Enter') {
                            void patchProject(project, 'update', editingValue)
                          }
                          if (event.key === 'Escape') setEditingProjectId(null)
                        }}
                      />
                    ) : (
                      <span className="rpx-review__edu-title">{project.title}</span>
                    )}
                    {project.period && (
                      <span className="rpx-review__edu-period rpx-mono">
                        {project.period}
                      </span>
                    )}
                    {editingProjectId === project.id ? (
                      <button
                        type="button"
                        className="rpx-review__mini-btn rpx-review__mini-btn--dark"
                        disabled={busyId === project.id}
                        onClick={() => void patchProject(project, 'update', editingValue)}
                      >{text('保存', 'Save')}</button>
                    ) : (
                      <>
                        <button
                          type="button"
                          className="rpx-review__mini-btn"
                          disabled={!canManage || busyId !== null}
                          onClick={(event) => {
                            event.stopPropagation()
                            setEditingProjectId(project.id)
                            setEditingValue(project.title)
                            focusItem(project.id)
                          }}
                        >{text('修改', 'Edit')}</button>
                        {project.status !== 'confirmed' && (
                          <button
                            type="button"
                            className="rpx-review__mini-btn rpx-review__mini-btn--dark"
                            disabled={!canManage || busyId !== null}
                            onClick={() => void patchProject(project, 'confirm')}
                          >{text('确认', 'Confirm')}</button>
                        )}
                        <button
                          type="button"
                          className="rpx-review__mini-btn"
                          disabled={!canManage || busyId !== null}
                          onClick={() => void patchProject(project, 'remove')}
                        >{text('移除', 'Remove')}</button>
                      </>
                    )}
                  </div>
                ))
              )}
              {addingProfileType === 'project' && (
                <div className="rpx-review__profile-add">
                  <input
                    className="rpx-review__exp-input"
                    aria-label={text('新增项目经历', 'Add project experience')}
                    placeholder={text('例如：技能图谱平台 · 后端负责人 · 2025.03–2025.08', 'For example: Skill Graph Platform · Backend Lead · 2025.03–2025.08')}
                    value={newProfileValue}
                    autoFocus
                    onChange={(event) => setNewProfileValue(event.target.value)}
                    onKeyDown={(event) => {
                      if (event.key === 'Enter') void commitAddedProfileItem('project')
                      if (event.key === 'Escape') setAddingProfileType(null)
                    }}
                  />
                  <button
                    type="button"
                    className="rpx-review__mini-btn rpx-review__mini-btn--dark"
                    disabled={!newProfileValue.trim() || busyId !== null}
                    onClick={() => void commitAddedProfileItem('project')}
                  >{text('添加', 'Add')}</button>
                  <button
                    type="button"
                    className="rpx-review__mini-btn"
                    disabled={busyId !== null}
                    onClick={() => setAddingProfileType(null)}
                  >{text('取消', 'Cancel')}</button>
                </div>
              )}
            </div>
          </section>

          {resume.warnings.length > 0 && (
            <section className="rpx-review__card" aria-label={text('解析提示', 'Parse warnings')}>
              <header className="rpx-review__card-head">
                <h2 className="rpx-review__card-title">{text('解析提示', 'Parse warnings')}</h2>
              </header>
              <ul className="rpx-review__skills-note">
                {resume.warnings.map((warning) => (
                  <li key={warning}>{warning}</li>
                ))}
              </ul>
            </section>
          )}

          <section className="rpx-review__card" aria-label={text('技能要素', 'Skill elements')}>
            <header className="rpx-review__card-head">
              <h2 className="rpx-review__card-title">{text('技能要素', 'Skill elements')}</h2>
              <span className="rpx-review__skill-meta rpx-mono">
                {text(
                  `抽取 ${resume.skills_extracted} 项 · 已归一 ${resume.skills_normalized} 项`,
                  `${resume.skills_extracted} extracted · ${resume.skills_normalized} normalized`,
                )}
              </span>
              {pendingCount > 0 && (
                <span className="rpx-review__card-count rpx-review__card-count--amber rpx-review__skill-pending rpx-mono">
                  {pendingCount} {text('项待确认', 'pending confirmation')}
                </span>
              )}
            </header>
            <div className="rpx-review__skills">
              {resume.skill_groups.length === 0 ? (
                <p className="rpx-loading">{text('未提取到技能', 'No skills extracted')}</p>
              ) : (
                resume.skill_groups.map((group) => {
                  const activeSkill = group.skills.find(
                    (skill) => skill.id === activeSkillId,
                  )
                  return (
                    <div key={group.label} className="rpx-review__skill-group">
                      <p className="rpx-review__skill-group-label rpx-mono">
                        {group.label}
                      </p>
                      <div className="rpx-review__chips">
                        {group.skills.map((skill) => {
                          const active = skill.id === activeSkillId
                          const toneClass =
                            skill.state === 'low'
                              ? ' rpx-review__chip--low'
                              : skill.state === 'normalized'
                                ? ' rpx-review__chip--normalized'
                                : ''
                          return (
                            <button
                              key={skill.id}
                              ref={(element) => {
                                if (element) skillRefs.current.set(skill.id, element)
                                else skillRefs.current.delete(skill.id)
                              }}
                              type="button"
                              className={`rpx-review__chip${toneClass}${
                                active ? ' is-active' : ''
                              }`}
                              aria-label={skillAccessibleName(skill)}
                              aria-pressed={active}
                              onClick={() => selectFromSkill(skill.id)}
                            >
                              <span>{skill.name}</span>
                              {skill.normalized_to && (
                                <span className="rpx-review__chip-norm">
                                  → {skill.normalized_to}
                                </span>
                              )}
                              <span className="rpx-review__chip-conf rpx-mono">
                                {Math.round(skill.confidence * 100)}
                              </span>
                              {skill.note && (
                                <span className="rpx-review__chip-low-note">
                                  · {skill.note}
                                </span>
                              )}
                              {skill.manually_confirmed && (
                                <span className="rpx-review__chip-norm">{text('人工确认', 'Manually confirmed')}</span>
                              )}
                            </button>
                          )
                        })}
                      </div>

                      {activeSkill && (
                        <div className="rpx-review__evidence">
                          <p className="rpx-review__evidence-snippet">
                            {activeSkill.evidence_snippet ??
                              text('后端未提供该技能的原文证据片段。', 'The backend did not provide a source excerpt for this skill.')}
                          </p>
                          <p className="rpx-review__skill-group-label rpx-mono">
                            {activeSkill.evidence_count > 0
                              ? `${text('关联', 'Linked')} ${activeSkill.evidence_count} ${text('处证据', 'evidence references')}`
                              : text('无关联证据', 'No linked evidence')}
                          </p>
                          {editingSkillId === activeSkill.id ? (
                            <form
                              className="rpx-review__evidence-actions"
                              onSubmit={(event) => {
                                event.preventDefault()
                                void patchSkill(activeSkill, 'update', editingValue)
                              }}
                            >
                              <input
                                className="rpx-review__add-input"
                                aria-label={text('技能名称', 'Skill name')}
                                value={editingValue}
                                autoFocus
                                onChange={(event) => setEditingValue(event.target.value)}
                              />
                              <button
                                type="submit"
                                className="rpx-review__mini-btn rpx-review__mini-btn--dark"
                                disabled={!canManage || busyId === activeSkill.id}
                              >
                                {text('保存', 'Save')}
                              </button>
                              <button
                                type="button"
                                className="rpx-review__mini-btn"
                                onClick={() => setEditingSkillId(null)}
                              >
                                {text('取消', 'Cancel')}
                              </button>
                            </form>
                          ) : (
                            <div className="rpx-review__evidence-actions">
                              {activeSkill.status === 'pending' && (
                                <button
                                  type="button"
                                  className="rpx-review__mini-btn rpx-review__mini-btn--dark"
                                  disabled={!canManage || busyId === activeSkill.id}
                                  onClick={() => void patchSkill(activeSkill, 'confirm')}
                                >
                                  {text('确认技能', 'Confirm skill')}
                                </button>
                              )}
                              <button
                                type="button"
                                className="rpx-review__mini-btn"
                                disabled={!canManage || busyId === activeSkill.id}
                                onClick={() => {
                                  setEditingSkillId(activeSkill.id)
                                  setEditingValue(activeSkill.name)
                                }}
                              >
                                {text('修改名称', 'Rename')}
                              </button>
                              <button
                                type="button"
                                className="rpx-review__mini-btn rpx-review__mini-btn--plain"
                                disabled={!canManage || busyId === activeSkill.id}
                                onClick={() => void patchSkill(activeSkill, 'remove')}
                              >
                                {text('移除技能', 'Remove skill')}
                              </button>
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  )
                })
              )}
              <div className="rpx-review__skill-group">
                <p className="rpx-review__skill-group-label rpx-mono">{text('人工补充', 'Manual addition')}</p>
                {addingSkill ? (
                  <div className="rpx-review__evidence-actions">
                    <input
                      className="rpx-review__add-input"
                      aria-label={text('添加技能', 'Add skill')}
                      placeholder={text('输入技能名', 'Enter skill name')}
                      value={newSkillName}
                      autoFocus
                      onChange={(event) => setNewSkillName(event.target.value)}
                      onKeyDown={(event) => {
                        if (event.key === 'Enter') void commitAddedSkill()
                        if (event.key === 'Escape') setAddingSkill(false)
                      }}
                    />
                    <ThemedSelect
                      className="rpx-review__add-input"
                      aria-label={text('技能熟练度', 'Skill proficiency')}
                      value={newSkillLevel}
                      onChange={(event) => setNewSkillLevel(event.target.value)}
                    >
                      <option value="">{text('未设置熟练度', 'No proficiency')}</option>
                      <option value="了解">{text('了解', 'Familiar')}</option>
                      <option value="熟练">{text('熟练', 'Proficient')}</option>
                      <option value="精通">{text('精通', 'Expert')}</option>
                    </ThemedSelect>
                    <button
                      type="button"
                      className="rpx-review__mini-btn rpx-review__mini-btn--dark"
                      disabled={!newSkillName.trim() || busyId !== null}
                      onClick={() => void commitAddedSkill()}
                    >{text('添加', 'Add')}</button>
                    <button
                      type="button"
                      className="rpx-review__mini-btn"
                      disabled={busyId !== null}
                      onClick={() => {
                        setAddingSkill(false)
                        setNewSkillName('')
                        setNewSkillLevel('')
                      }}
                    >{text('取消', 'Cancel')}</button>
                  </div>
                ) : (
                  <button
                    type="button"
                    className="rpx-review__chip rpx-review__chip--add"
                    disabled={!canManage}
                    onClick={() => setAddingSkill(true)}
                  >＋ {text('添加技能', 'Add skill')}</button>
                )}
              </div>
              <p className="rpx-review__skills-note">
                {text('技能置信度与证据均来自真实解析结果；确认、修改、移除与人工补充均会写入服务端校对版本。', 'Skill confidence and evidence come from actual parse results; every confirmation, edit, removal, and manual addition is written to the server-side review version.')}
              </p>
            </div>
          </section>
        </section>
      </div>
    </div>
  )
}
