import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from 'react'
import {
  Merge,
  Plus,
  RefreshCw,
  Search,
  Tags,
} from 'lucide-react'
import {
  ResourceEmpty,
  ResourceFeedback,
  ResourcePageHeader,
  ResourcePagination,
} from '../../components/workspace/ResourceWorkspace'
import { getSkills } from './api'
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
        description="检索规范技能、别名和分类；创建新概念，或以可确认的迁移流程收敛重复项。"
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
          <span>关键词、分类与治理状态可以组合筛选</span>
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
                  {skill.merged_into_skill_id ? <code title={skill.merged_into_skill_id}>已合并</code> : <span>规范项</span>}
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
    </section>
  )
}
