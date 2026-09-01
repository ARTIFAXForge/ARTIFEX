import { ThemedSelect } from '../../components/forms/ThemedSelect'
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
import { useUiLanguage } from '../../i18n/uiLanguage'
import {
  getSkillCategoryLabel,
  getSkillStatusLabel,
  skillCategoryOrder,
  skillStatusOrder,
  sortSkillsByLifecycle,
} from './skillPresentation'
import type {
  MergeSkillsResult,
  SkillCategory,
  SkillMutationResult,
  SkillPage,
  SkillRequestErrorHandler,
  SkillItem,
  SkillLibraryStatus,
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
  status: SkillLibraryStatus | ''
}

type ArchiveTarget = Pick<SkillItem, 'skill_id' | 'skill_name' | 'status'>

const emptyFilters: SkillFilters = {
  keyword: '',
  category: '',
  status: '',
}

async function loadAllMergeSkills(
  filters: SkillFilters,
  signal: AbortSignal,
): Promise<SkillItem[]> {
  const items: SkillItem[] = []
  let page = await getSkills({
    pageSize: 100,
    keyword: filters.keyword || undefined,
    category: filters.category || undefined,
    status: filters.status || undefined,
    signal,
  })
  items.push(...page.items)
  let pageNo = page.page
  while (page.has_next && pageNo < 1_000) {
    pageNo += 1
    page = await getSkills({
      page: pageNo,
      pageSize: 100,
      keyword: filters.keyword || undefined,
      category: filters.category || undefined,
      status: filters.status || undefined,
      signal,
    })
    items.push(...page.items)
  }
  return items
}

export type SkillsPageProps = {
  /** Mirrors the server's catalog.edit guard on POST /skills and /skills/merge. */
  canEdit?: boolean
  onRequestError?: SkillRequestErrorHandler
}

export function SkillsPage({ canEdit = true, onRequestError }: SkillsPageProps) {
  const { language, text } = useUiLanguage()
  const requestErrorHandlerRef = useRef(onRequestError)
  const [filterForm, setFilterForm] = useState<SkillFilters>(emptyFilters)
  const [activeFilters, setActiveFilters] =
    useState<SkillFilters>(emptyFilters)
  const [page, setPage] = useState(1)
  const [requestVersion, setRequestVersion] = useState(0)
  const [state, setState] = useState<SkillsPageState>({ status: 'loading' })
  const [createOpen, setCreateOpen] = useState(false)
  const [mergeOpen, setMergeOpen] = useState(false)
  const [mergeSkills, setMergeSkills] = useState<SkillItem[] | null>(null)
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
            message: getSkillRequestErrorMessage(error, 'list', language),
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
    language,
  ])

  useEffect(() => {
    return () => archiveControllerRef.current?.abort()
  }, [])

  useEffect(() => {
    if (!mergeOpen) return

    const controller = new AbortController()
    void loadAllMergeSkills(activeFilters, controller.signal)
      .then((items) => {
        if (!controller.signal.aborted) {
          setMergeSkills(items.filter((skill) => (
            skill.status !== 'rejected'
            && skill.status !== 'archived'
            && skill.merged_into_skill_id === null
          )))
        }
      })
      .catch(() => {
        // 抽屉先用当前页选项保持可操作；列表请求失败不会覆盖主页面错误态。
      })
    return () => controller.abort()
  }, [activeFilters, mergeOpen])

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
    setMergeSkills(null)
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
      const nextStatus: SkillLibraryStatus =
        archiveTarget.status === 'archived' ? 'published' : 'archived'

      if (
        activeFilters.status &&
        activeFilters.status !== nextStatus
      ) {
        setState({ status: 'loading' })
        setPage(1)
        setFilterForm((current) => ({ ...current, status: nextStatus }))
        setActiveFilters((current) => ({ ...current, status: nextStatus }))
      } else {
        startReload({ fromFirstPage: true })
      }
    } catch (error: unknown) {
      if (!controller.signal.aborted) {
        setArchiveError(
          getSkillRequestErrorMessage(
            error,
            archiveTarget.status === 'archived' ? 'unarchive' : 'archive',
            language,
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
  const visibleSkills = state.status === 'success'
    ? sortSkillsByLifecycle(state.data.items)
    : []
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
        eyebrow={text('标准与治理', 'Standards and governance')}
        title={text('技能库', 'Skills catalog')}
        actions={
          canEdit ? (
            <>
            <button
              className="rw-button"
              type="button"
              onClick={() => {
                setMergeSkills(null)
                setMergeOpen(true)
              }}
            >
              <Merge size={15} aria-hidden="true" />{text('合并技能', 'Merge skills')}
            </button>
            <button
              className="rw-button rw-button--primary"
              type="button"
              onClick={() => setCreateOpen(true)}
            >
              <Plus size={16} aria-hidden="true" />{text('新建技能', 'New skill')}
            </button>
            </>
          ) : undefined
        }
      />

      {createdSkill && (
        <ResourceFeedback
          tone="success"
          title={text('技能创建成功', 'Skill created')}
          action={<button className="rw-button rw-button--quiet" type="button" onClick={() => setCreatedSkill(null)}>{text('关闭', 'Close')}</button>}
        >
          {text('当前状态：', 'Current status: ')}{getSkillStatusLabel(createdSkill.status, language)}。
        </ResourceFeedback>
      )}

      {mergeResult && (
        <section
          className="rw-merge-receipt"
          aria-labelledby="skill-merge-result-heading"
        >
          <div className="skill-merge-result__header">
            <div>
              <p>{text('合并已完成', 'Merge completed')}</p>
              <h3 id="skill-merge-result-heading">
                {text(`${mergeResult.merged_skill_ids.length} 个技能已迁移到保留技能`, `${mergeResult.merged_skill_ids.length} skills migrated to the retained skill`)}
              </h3>
            </div>
            <button className="rw-button rw-button--quiet" type="button" onClick={() => setMergeResult(null)}>
              {text('关闭', 'Close')}
            </button>
          </div>
          <dl className="skill-merge-result__stats">
            <div>
              <dt>{text('迁移别名', 'Aliases migrated')}</dt>
              <dd>{mergeResult.migrated_alias_count}</dd>
            </div>
            <div>
              <dt>{text('迁移关系', 'Relations migrated')}</dt>
              <dd>{mergeResult.migrated_relation_count}</dd>
            </div>
            <div>
              <dt>{text('迁移证据', 'Evidence migrated')}</dt>
              <dd>{mergeResult.migrated_evidence_count}</dd>
            </div>
            <div>
              <dt>{text('折叠关系', 'Relations collapsed')}</dt>
              <dd>{mergeResult.collapsed_relation_count}</dd>
            </div>
          </dl>
        </section>
      )}

      <form
        className="rw-commandbar"
        onSubmit={applyFilters}
        role="search"
      >
        <div className="rw-commandbar__lead">
          <strong>{text('技能图册', 'Skills catalog')}</strong>
        </div>

        <label className="rw-control rw-control--wide">
          <span>{text('关键词', 'Keyword')}</span>
          <input
            value={filterForm.keyword}
            onChange={(event) => {
              setFilterForm((current) => ({
                ...current,
                keyword: event.target.value,
              }))
            }}
            placeholder={text('名称或别名', 'Name or alias')}
          />
        </label>

        <label className="rw-control">
          <span>{text('分类', 'Category')}</span>
          <ThemedSelect
            value={filterForm.category}
            onChange={(event) => {
              setFilterForm((current) => ({
                ...current,
                category: event.target.value as SkillCategory | '',
              }))
            }}
          >
            <option value="">{text('全部分类', 'All categories')}</option>
            {skillCategoryOrder.map((category) => (
              <option key={category} value={category}>
                {getSkillCategoryLabel(category, language)}
              </option>
            ))}
          </ThemedSelect>
        </label>

        <label className="rw-control">
          <span>{text('状态', 'Status')}</span>
          <ThemedSelect
            value={filterForm.status}
            onChange={(event) => {
              setFilterForm((current) => ({
                ...current,
                status: event.target.value as SkillLibraryStatus | '',
              }))
            }}
          >
            <option value="">{text('全部', 'All')}</option>
            {skillStatusOrder.map((status) => (
              <option key={status} value={status}>
                {getSkillStatusLabel(status, language)}
              </option>
            ))}
          </ThemedSelect>
        </label>

        <div className="rw-inline-actions">
          {hasActiveFilters && (
            <button
              className="rw-button rw-button--quiet"
              type="button"
              onClick={resetFilters}
            >
              {text('清除', 'Clear')}
            </button>
          )}
          <button
            className="rw-button"
            type="submit"
          >
            <Search size={15} aria-hidden="true" />{text('应用筛选', 'Apply filters')}
          </button>
        </div>
      </form>

      {state.status === 'loading' && (
        <ResourceFeedback tone="loading">{text('正在读取技能图册……', 'Loading skills catalog…')}</ResourceFeedback>
      )}

      {state.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title={text('技能图册不可用', 'Skills catalog unavailable')}
          action={<button className="rw-button" type="button" onClick={() => startReload()}><RefreshCw size={15} aria-hidden="true" />{text('重新加载', 'Reload')}</button>}
        >
          {state.message}
        </ResourceFeedback>
      )}

      {state.status === 'success' &&
        (state.data.items.length === 0 ? (
          <ResourceEmpty
            title={hasActiveFilters ? text('没有匹配的技能', 'No matching skills') : text('技能库暂时为空', 'Skills catalog is empty')}
            description={
              hasActiveFilters
                ? text('调整筛选条件后重试。', 'Adjust the filters and try again.')
                : canEdit
                  ? text('创建第一个技能。', 'Create the first skill.')
                  : text('技能库还没有内容。', 'The skills catalog has no content yet.')
            }
            action={hasActiveFilters ? (
              <button
                className="rw-button"
                type="button"
                onClick={resetFilters}
              >
                {text('清除筛选', 'Clear filters')}
              </button>
            ) : canEdit ? (
              <button
                className="rw-button rw-button--primary"
                type="button"
                onClick={() => setCreateOpen(true)}
              >
                <Plus size={16} aria-hidden="true" />{text('新建技能', 'New skill')}
              </button>
            ) : undefined}
          />
        ) : (
          <div className="rw-card-grid rw-skill-grid" aria-live="polite">
            {visibleSkills.map((skill) => (
              <article className="rw-skill-card" key={skill.skill_id}>
                <div className="rw-skill-card__top">
                  <div className="rw-skill-card__identity">
                    <strong>{skill.skill_name}</strong>
                  </div>
                  <span className={`rw-pill rw-pill--${skill.status}`}>
                    {getSkillStatusLabel(skill.status, language)}
                  </span>
                </div>
                <div className="rw-skill-card__meta">
                  <span>{getSkillCategoryLabel(skill.category, language)}</span>
                </div>
                <p className="rw-skill-card__description">{skill.description || text('暂无技能说明。', 'No skill description.')}</p>
                <footer className="rw-skill-card__footer">
                  <div className="rw-skill-card__aliases">
                    {skill.aliases.length > 0 ? skill.aliases.slice(0, 3).map((alias) => <span key={alias}>{alias}</span>) : <span>{text('无别名', 'No aliases')}</span>}
                    {skill.aliases.length > 3 && <span>+{skill.aliases.length - 3}</span>}
                  </div>
                  <div className="skills-page__card-actions">
                    <span>{skill.merged_into_skill_id ? text('已合并', 'Merged') : text('规范技能', 'Canonical skill')}</span>
                    {canEdit && (
                      <button className="rw-button rw-button--quiet" type="button" onClick={() => requestArchive(skill)}>
                        {skill.status === 'archived' ? <ArchiveRestore size={14} aria-hidden="true" /> : <Archive size={14} aria-hidden="true" />}
                        {skill.status === 'archived' ? text('取消归档', 'Unarchive') : text('归档', 'Archive')}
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
          rangeLabel={text(`当前显示 ${(state.data.page - 1) * state.data.page_size + 1}–${Math.min(state.data.page * state.data.page_size, state.data.total)}`, `Showing ${(state.data.page - 1) * state.data.page_size + 1}–${Math.min(state.data.page * state.data.page_size, state.data.total)}`)}
          hasNext={state.data.has_next}
          label={text('技能列表分页', 'Skills pagination')}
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
          skillOptions={mergeSkills ?? mergeEligibleSkills}
          onClose={() => {
            setMergeSkills(null)
            setMergeOpen(false)
          }}
          onMerged={handleMerged}
          onRequestError={onRequestError}
        />
      )}

      {archiveTarget && (
        <ResourceDrawer
          eyebrow={text('确认技能操作', 'Confirm skill action')}
          title={archiveTarget.status === 'archived' ? text('取消归档技能', 'Unarchive skill') : text('归档技能', 'Archive skill')}
          labelledBy="skill-archive-heading"
          description={archiveTarget.status === 'archived' ? text('技能将恢复为已发布状态。', 'The skill will return to published status.') : text('归档后技能不再作为当前规范项，但历史引用会保留。', 'The skill will no longer be canonical, but historical references will remain.')}
          onClose={() => { if (!isArchiving) setArchiveTarget(null) }}
        >
          <div className="skills-page__archive-confirm">
            <p><strong>{archiveTarget.skill_name}</strong></p>
            {archiveError && <ResourceFeedback tone="error" title={text('操作失败', 'Action failed')}>{archiveError}</ResourceFeedback>}
            <footer><button className="rw-button" type="button" disabled={isArchiving} onClick={() => setArchiveTarget(null)}>{text('取消', 'Cancel')}</button><button className="rw-button rw-button--primary" type="button" disabled={isArchiving} onClick={() => { void confirmArchive() }}>{isArchiving ? text('处理中……', 'Processing…') : archiveTarget.status === 'archived' ? text('确认取消归档', 'Unarchive') : text('确认归档', 'Archive')}</button></footer>
          </div>
        </ResourceDrawer>
      )}
    </section>
  )
}
