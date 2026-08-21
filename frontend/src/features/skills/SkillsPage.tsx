import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from 'react'
import {
  Archive,
  ArchiveRestore,
  Merge,
  Plus,
  RefreshCw,
  Search,
  Tags,
} from 'lucide-react'
import {
  ResourceEmpty,
  ResourceDrawer,
  ResourceFeedback,
  ResourcePageHeader,
  ResourcePagination,
} from '../../components/workspace/ResourceWorkspace'
import { archiveSkill, getSkills, unarchiveSkill } from './api'
import { CreateSkillDrawer } from './CreateSkillDrawer'
import { MergeSkillsDrawer } from './MergeSkillsDrawer'
import { getSkillRequestErrorMessage } from './skillErrors'
import {
  getSkillCategoryLabel,
  getSkillStatusLabel,
  skillCategoryOrder,
  skillStatusOrder,
} from './skillPresentation'
import type {
  MergeSkillsResult,
  SkillCategory,
  SkillMutationResult,
  SkillPage,
  SkillRequestErrorHandler,
  SkillItem,
  SkillReviewStatus,
} from './types'
import './SkillsPage.css'

const PAGE_SIZE = 20

type SkillsPageState =
  | { status: 'loading' }
  | { status: 'success'; data: SkillPage }
  | { status: 'error'; message: string }

type SkillFilters = {
  keyword: string
  category: SkillCategory | ''
  status: SkillReviewStatus | ''
}

type ArchiveTarget = Pick<SkillItem, 'skill_id' | 'skill_name' | 'status'>

const emptyFilters: SkillFilters = {
  keyword: '',
  category: '',
  status: '',
}

export type SkillsPageProps = {
  /** Mirrors the server's catalog.edit guard on POST /skills and /skills/merge. */
  canEdit?: boolean
  onRequestError?: SkillRequestErrorHandler
}

export function SkillsPage({ canEdit = true, onRequestError }: SkillsPageProps) {
  const requestErrorHandlerRef = useRef(onRequestError)
  const [filterForm, setFilterForm] = useState<SkillFilters>(emptyFilters)
  const [activeFilters, setActiveFilters] =
    useState<SkillFilters>(emptyFilters)
  const [page, setPage] = useState(1)
  const [requestVersion, setRequestVersion] = useState(0)
  const [state, setState] = useState<SkillsPageState>({ status: 'loading' })
  const [createOpen, setCreateOpen] = useState(false)
  const [mergeOpen, setMergeOpen] = useState(false)
  const [createdSkill, setCreatedSkill] =
    useState<SkillMutationResult | null>(null)
  const [mergeResult, setMergeResult] =
    useState<MergeSkillsResult | null>(null)
  const [archiveTarget, setArchiveTarget] = useState<ArchiveTarget | null>(null)
  const [archiveError, setArchiveError] = useState<string | null>(null)
  const [isArchiving, setIsArchiving] = useState(false)
  const archiveControllerRef = useRef<AbortController | null>(null)

  useEffect(() => {
    requestErrorHandlerRef.current = onRequestError
  }, [onRequestError])

  useEffect(() => {
    const controller = new AbortController()

    async function loadSkills() {
      try {
        const data = await getSkills({
          page,
          pageSize: PAGE_SIZE,
          keyword: activeFilters.keyword || undefined,
          category: activeFilters.category || undefined,
          status: activeFilters.status || undefined,
          signal: controller.signal,
        })

        if (!controller.signal.aborted) {
          setState({ status: 'success', data })
        }
      } catch (error: unknown) {
        if (!controller.signal.aborted) {
          setState({
            status: 'error',
            message: getSkillRequestErrorMessage(error, 'list'),
          })
          requestErrorHandlerRef.current?.(error, 'list')
        }
      }
    }

    void loadSkills()

    return () => controller.abort()
  }, [
    activeFilters.category,
    activeFilters.keyword,
    activeFilters.status,
    page,
    requestVersion,
  ])

  useEffect(() => {
    return () => archiveControllerRef.current?.abort()
  }, [])

  function startReload({ fromFirstPage = false } = {}) {
    setState({ status: 'loading' })

    if (fromFirstPage) {
      setPage(1)
    }

    setRequestVersion((version) => version + 1)
  }

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setActiveFilters({
      ...filterForm,
      keyword: filterForm.keyword.trim(),
    })
    startReload({ fromFirstPage: true })
  }

  function resetFilters() {
    setFilterForm(emptyFilters)
    setActiveFilters(emptyFilters)
    startReload({ fromFirstPage: true })
  }

  function handleCreated(result: SkillMutationResult) {
    setCreateOpen(false)
    setCreatedSkill(result)
    setMergeResult(null)
    startReload({ fromFirstPage: true })
  }

  function handleMerged(result: MergeSkillsResult) {
    setMergeOpen(false)
    setMergeResult(result)
    setCreatedSkill(null)
    startReload({ fromFirstPage: true })
  }

  function requestArchive(skill: ArchiveTarget) {
    setArchiveError(null)
    setArchiveTarget(skill)
  }

  async function confirmArchive() {
    if (!archiveTarget) return
    archiveControllerRef.current?.abort()
    const controller = new AbortController()
    archiveControllerRef.current = controller
    setIsArchiving(true)
    setArchiveError(null)

    try {
      if (archiveTarget.status === 'archived') {
        await unarchiveSkill(archiveTarget.skill_id, controller.signal)
      } else {
        await archiveSkill(archiveTarget.skill_id, controller.signal)
      }

      if (controller.signal.aborted) return
      setCreatedSkill(null)
      setMergeResult(null)
      setArchiveTarget(null)
      startReload({ fromFirstPage: true })
    } catch (error: unknown) {
      if (!controller.signal.aborted) {
        setArchiveError(
          getSkillRequestErrorMessage(
            error,
            archiveTarget.status === 'archived' ? 'unarchive' : 'archive',
          ),
        )
      }
    } finally {
      if (archiveControllerRef.current === controller) {
        archiveControllerRef.current = null
        setIsArchiving(false)
      }
    }
  }

  const hasActiveFilters = Boolean(
    activeFilters.keyword || activeFilters.category || activeFilters.status,
  )
  const visibleSkills = state.status === 'success' ? state.data.items : []
  const mergeEligibleSkills = visibleSkills.filter(
    (skill) =>
      skill.status !== 'rejected' &&
      skill.status !== 'archived' &&
      skill.merged_into_skill_id === null,
  )

  return (
    <section
      className="resource-page skills-page"
      aria-labelledby="skills-page-heading"
    >
      <ResourcePageHeader
        icon={Tags}
        headingId="skills-page-heading"
        eyebrow="Capability atlas"
        title="技能库"
        actions={
          canEdit ? (
            <>
            <button
              className="rw-button"
              type="button"
              onClick={() => setMergeOpen(true)}
            >
              <Merge size={15} aria-hidden="true" />合并技能
            </button>
            <button
              className="rw-button rw-button--primary"
              type="button"
              onClick={() => setCreateOpen(true)}
            >
              <Plus size={16} aria-hidden="true" />新建技能
            </button>
            </>
          ) : undefined
        }
      />

      {createdSkill && (
        <ResourceFeedback
          tone="success"
          title="技能创建成功"
          action={<button className="rw-button rw-button--quiet" type="button" onClick={() => setCreatedSkill(null)}>关闭</button>}
        >
          编号 <code>{createdSkill.skill_id}</code>，当前状态：{getSkillStatusLabel(createdSkill.status)}。
        </ResourceFeedback>
      )}

      {mergeResult && (
        <section
          className="rw-merge-receipt"
          aria-labelledby="skill-merge-result-heading"
        >
          <div className="skill-merge-result__header">
            <div>
              <p>合并已完成</p>
              <h3 id="skill-merge-result-heading">
                {mergeResult.merged_skill_ids.length} 个技能已迁移到保留技能
              </h3>
              <code>{mergeResult.target_skill_id}</code>
            </div>
            <button className="rw-button rw-button--quiet" type="button" onClick={() => setMergeResult(null)}>
              关闭
            </button>
          </div>
          <dl className="skill-merge-result__stats">
            <div>
              <dt>迁移别名</dt>
              <dd>{mergeResult.migrated_alias_count}</dd>
            </div>
            <div>
              <dt>迁移关系</dt>
              <dd>{mergeResult.migrated_relation_count}</dd>
            </div>
            <div>
              <dt>迁移证据</dt>
              <dd>{mergeResult.migrated_evidence_count}</dd>
            </div>
            <div>
              <dt>折叠关系</dt>
              <dd>{mergeResult.collapsed_relation_count}</dd>
            </div>
          </dl>
          <div className="skill-merge-result__sources">
            <span>已归档技能</span>
            <div>
              {mergeResult.merged_skill_ids.map((skillId) => (
                <code key={skillId}>{skillId}</code>
              ))}
            </div>
          </div>
        </section>
      )}

      <form
        className="rw-commandbar"
        onSubmit={applyFilters}
        role="search"
      >
        <div className="rw-commandbar__lead">
          <strong>技能图册</strong>
        </div>

        <label className="rw-control rw-control--wide">
          <span>关键词</span>
          <input
            value={filterForm.keyword}
            onChange={(event) => {
              setFilterForm((current) => ({
                ...current,
                keyword: event.target.value,
              }))
            }}
            placeholder="名称、规范名或别名"
          />
        </label>

        <label className="rw-control">
          <span>分类</span>
          <select
            value={filterForm.category}
            onChange={(event) => {
              setFilterForm((current) => ({
                ...current,
                category: event.target.value as SkillCategory | '',
              }))
            }}
          >
            <option value="">全部分类</option>
            {skillCategoryOrder.map((category) => (
              <option key={category} value={category}>
                {getSkillCategoryLabel(category)}
              </option>
            ))}
          </select>
        </label>

        <label className="rw-control">
          <span>状态</span>
          <select
            value={filterForm.status}
            onChange={(event) => {
              setFilterForm((current) => ({
                ...current,
                status: event.target.value as SkillReviewStatus | '',
              }))
            }}
          >
            <option value="">全部状态</option>
            {skillStatusOrder.map((status) => (
              <option key={status} value={status}>
                {getSkillStatusLabel(status)}
              </option>
            ))}
          </select>
        </label>

        <div className="rw-inline-actions">
          {hasActiveFilters && (
            <button
              className="rw-button rw-button--quiet"
              type="button"
              onClick={resetFilters}
            >
              清除
            </button>
          )}
          <button
            className="rw-button"
            type="submit"
          >
            <Search size={15} aria-hidden="true" />应用筛选
          </button>
        </div>
      </form>

      {state.status === 'loading' && (
        <ResourceFeedback tone="loading">正在读取技能图册……</ResourceFeedback>
      )}

      {state.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title="技能图册不可用"
          action={<button className="rw-button" type="button" onClick={() => startReload()}><RefreshCw size={15} aria-hidden="true" />重新加载</button>}
        >
          {state.message}
        </ResourceFeedback>
      )}

      {state.status === 'success' &&
        (state.data.items.length === 0 ? (
          <ResourceEmpty
            title={hasActiveFilters ? '没有匹配的技能' : '技能库暂时为空'}
            description={
              hasActiveFilters
                ? '调整或清除筛选条件后重试。'
                : canEdit
                  ? '创建第一个规范技能，开始沉淀技能知识。'
                  : '技能库还没有内容，请等待数据管理员创建。'
            }
            action={hasActiveFilters ? (
              <button
                className="rw-button"
                type="button"
                onClick={resetFilters}
              >
                清除筛选
              </button>
            ) : canEdit ? (
              <button
                className="rw-button rw-button--primary"
                type="button"
                onClick={() => setCreateOpen(true)}
              >
                <Plus size={16} aria-hidden="true" />新建技能
              </button>
            ) : undefined}
          />
        ) : (
          <div className="rw-card-grid rw-skill-grid" aria-live="polite">
            {state.data.items.map((skill) => (
              <article className="rw-skill-card" key={skill.skill_id}>
                <div className="rw-skill-card__top">
                  <div className="rw-skill-card__identity">
                    <strong>{skill.skill_name}</strong>
                    <code title={skill.skill_id}>{skill.skill_id}</code>
                  </div>
                  <span className={`rw-pill rw-pill--${skill.status}`}>
                    {getSkillStatusLabel(skill.status)}
                  </span>
                </div>
                <div className="rw-skill-card__meta">
                  <span>{getSkillCategoryLabel(skill.category)}</span>
                  {skill.normalized_name !== skill.skill_name && <span>规范名：{skill.normalized_name}</span>}
                </div>
                <p className="rw-skill-card__description">{skill.description || '暂无技能说明。'}</p>
                <footer className="rw-skill-card__footer">
                  <div className="rw-skill-card__aliases">
                    {skill.aliases.length > 0 ? skill.aliases.slice(0, 3).map((alias) => <span key={alias}>{alias}</span>) : <span>无别名</span>}
                    {skill.aliases.length > 3 && <span>+{skill.aliases.length - 3}</span>}
                  </div>
                  <div className="skills-page__card-actions">
                    {skill.merged_into_skill_id ? <code title={skill.merged_into_skill_id}>已合并</code> : <span>规范项</span>}
                    {canEdit && (
                      <button className="rw-button rw-button--quiet" type="button" onClick={() => requestArchive(skill)}>
                        {skill.status === 'archived' ? <ArchiveRestore size={14} aria-hidden="true" /> : <Archive size={14} aria-hidden="true" />}
                        {skill.status === 'archived' ? '取消归档' : '归档'}
                      </button>
                    )}
                  </div>
                </footer>
              </article>
            ))}
          </div>
        ))}

      {state.status === 'success' && state.data.total > 0 && (
        <ResourcePagination
          page={state.data.page}
          total={state.data.total}
          rangeLabel={`当前显示 ${(state.data.page - 1) * state.data.page_size + 1}–${Math.min(state.data.page * state.data.page_size, state.data.total)}`}
          hasNext={state.data.has_next}
          label="技能列表分页"
          onPrevious={() => {
            setState({ status: 'loading' })
            setPage((current) => Math.max(1, current - 1))
          }}
          onNext={() => {
            setState({ status: 'loading' })
            setPage((current) => current + 1)
          }}
        />
      )}

      {createOpen && (
        <CreateSkillDrawer
          onClose={() => setCreateOpen(false)}
          onCreated={handleCreated}
          onRequestError={onRequestError}
        />
      )}

      {mergeOpen && (
        <MergeSkillsDrawer
          skillOptions={mergeEligibleSkills}
          onClose={() => setMergeOpen(false)}
          onMerged={handleMerged}
          onRequestError={onRequestError}
        />
      )}

      {archiveTarget && (
        <ResourceDrawer
          eyebrow="确认技能操作"
          title={archiveTarget.status === 'archived' ? '取消归档技能' : '归档技能'}
          labelledBy="skill-archive-heading"
          description={archiveTarget.status === 'archived' ? '技能将恢复为已发布状态。' : '归档后技能不再作为当前规范项，但历史引用会保留。'}
          onClose={() => { if (!isArchiving) setArchiveTarget(null) }}
        >
          <div className="skills-page__archive-confirm">
            <p><strong>{archiveTarget.skill_name}</strong>（<code>{archiveTarget.skill_id}</code>）</p>
            {archiveError && <ResourceFeedback tone="error" title="操作失败">{archiveError}</ResourceFeedback>}
            <footer><button className="rw-button" type="button" disabled={isArchiving} onClick={() => setArchiveTarget(null)}>取消</button><button className="rw-button rw-button--primary" type="button" disabled={isArchiving} onClick={() => { void confirmArchive() }}>{isArchiving ? '处理中……' : archiveTarget.status === 'archived' ? '确认取消归档' : '确认归档'}</button></footer>
          </div>
        </ResourceDrawer>
      )}
    </section>
  )
}
