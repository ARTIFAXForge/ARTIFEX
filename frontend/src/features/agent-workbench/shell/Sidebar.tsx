import { useEffect, useRef, useState } from 'react'
import {
  Archive,
  ArchiveRestore,
  ChevronRight,
  Folder,
  LayoutGrid,
  PanelLeft,
  Pin,
  Plus,
  Search,
  Settings,
  SlidersHorizontal,
  SquarePen,
} from 'lucide-react'
import type { AgentSessionSummary } from '../../agent/types'
import { StateDot } from '../ui/atoms'
import { Tooltip } from '../ui/Tooltip'
import { cx } from '../ui/cx'
import { useAgentWorkbenchLanguage } from '../i18n'
import {
  describeSessionMeta,
  formatClockTime,
  getAgentSessionTitle,
  getAgentTaskDotKind,
} from '../workbenchLogic'
import './shell.css'

/** 展开内容卸载的延迟，和 150ms 的淡出时长对齐。 */
const collapseSettleMs = 150

/**
 * 指针离开列之后滚动条继续画多久。
 *
 * 这里的滚动条是指针可供性，在 leave 事件当场收掉会让它在「指针只是擦过列
 * 边缘」（去对话区的路上、绕过一个浮层）时闪一下。
 */
const scrollbarLingerMs = 2000

const dotState = {
  running: 'ongoing',
  waiting: 'warning',
  done: 'done',
  failed: 'error',
} as const

export type SidebarProps = {
  collapsed: boolean
  width: number
  /** 展开态下这一栏会有多宽；收起动画期间内容冻结在这个宽度上淡出。 */
  expandedWidth: number
  workspaceName: string
  sessions: AgentSessionSummary[]
  activeSessionId: string | null
  showingArchived: boolean
  mutationSessionId: string | null
  isLoading: boolean
  error: string | null
  hasMore: boolean
  isLoadingMore: boolean
  canStartSession: boolean
  startBlockedReason: string | null
  onToggle: () => void
  onNewSession: () => void
  onSelectSession: (session: AgentSessionSummary) => void
  onToggleArchived: () => void
  onToggleSessionPin: (session: AgentSessionSummary) => void
  onToggleSessionArchive: (session: AgentSessionSummary) => void
  onLoadMore: () => void
  onRetry: () => void
  onOpenSettings: () => void
  onExit?: () => void
}

/**
 * 侧栏外壳。
 *
 * 收起是「滑动 + 交叉淡出」：内容先在冻结的展开宽度上原地淡出，滑动的列把它
 * 裁掉；落定后展开内容卸载，四个上部控件从原来的导轨位置滑入。整个过程没有
 * 中途重排——这正是它看起来是一个动作而不是两个的原因。
 */
export function Sidebar({
  collapsed,
  width,
  expandedWidth,
  workspaceName,
  sessions,
  activeSessionId,
  showingArchived,
  mutationSessionId,
  isLoading,
  error,
  hasMore,
  isLoadingMore,
  canStartSession,
  startBlockedReason,
  onToggle,
  onNewSession,
  onSelectSession,
  onToggleArchived,
  onToggleSessionPin,
  onToggleSessionArchive,
  onLoadMore,
  onRetry,
  onOpenSettings,
  onExit,
}: SidebarProps) {
  const { language, locale, text } = useAgentWorkbenchLanguage()
  /*
   * 导轨态的三档：
   *   null       展开，或收起动画的淡出阶段（内容还挂着）
   *   'cold'     一进来就是收起的（刷新后），静态渲染，不播动画
   *   'animated' 由一次真实的收起动作落定，播放导轨滑入
   *
   * 两次状态变化都从回调里发出（定时器 / rAF），而不是同步写在 effect 体里：
   * 同步 setState 会引出一次级联渲染。rAF 那一帧在视觉上看不出来——`wide` 在
   * 展开时本来就已经为真。
   */
  const [rail, setRail] = useState<'cold' | 'animated' | null>(
    collapsed ? 'cold' : null,
  )
  useEffect(() => {
    if (!collapsed) {
      const frame = requestAnimationFrame(() => setRail(null))
      return () => cancelAnimationFrame(frame)
    }
    if (rail !== null) return
    const timer = window.setTimeout(() => setRail('animated'), collapseSettleMs)
    return () => window.clearTimeout(timer)
  }, [collapsed, rail])

  const wide = !collapsed || rail === null

  const column = useRef<HTMLDivElement | null>(null)
  const [pointerInside, setPointerInside] = useState(false)
  const lingerTimer = useRef<number | undefined>(undefined)

  function armLinger(): void {
    if (lingerTimer.current !== undefined) return
    lingerTimer.current = window.setTimeout(() => {
      lingerTimer.current = undefined
      setPointerInside(false)
    }, scrollbarLingerMs)
  }

  function cancelLinger(): void {
    window.clearTimeout(lingerTimer.current)
    lingerTimer.current = undefined
  }

  // 「离开」由列的**盒子**判定，而不是 DOM 包含关系：设置面板是这一列的后代
  // 但铺满视口，指针移上去不会触发 pointerleave，滚动条就会一直画在一列没人
  // 指着的列上。元素自身的 leave 仍然保留——指针离开窗口时不再有 move 事件。
  useEffect(() => {
    if (!pointerInside) return
    const onMove = (event: PointerEvent): void => {
      const rect = column.current?.getBoundingClientRect()
      if (rect === undefined) return
      const inside =
        event.clientX >= rect.left &&
        event.clientX < rect.right &&
        event.clientY >= rect.top &&
        event.clientY < rect.bottom
      if (inside) cancelLinger()
      else armLinger()
    }
    document.addEventListener('pointermove', onMove)
    return () => {
      document.removeEventListener('pointermove', onMove)
      cancelLinger()
    }
  }, [pointerInside])

  const newSessionLabel = text('新建对话', 'New chat')
  const [workspaceExpanded, setWorkspaceExpanded] = useState(true)
  const [searchOpen, setSearchOpen] = useState(false)
  const [searchQuery, setSearchQuery] = useState('')
  const search = useRef<HTMLDivElement | null>(null)
  const [sortByTitle, setSortByTitle] = useState(false)

  function closeSearch(): void {
    setSearchOpen(false)
    // 收起后不能继续用一个看不见的条件过滤会话列表。
    setSearchQuery('')
  }

  useEffect(() => {
    if (!searchOpen) return
    const closeOnOutsidePointer = (event: PointerEvent): void => {
      const target = event.target
      if (target instanceof Node && search.current?.contains(target)) return
      closeSearch()
    }
    document.addEventListener('pointerdown', closeOnOutsidePointer)
    return () => document.removeEventListener('pointerdown', closeOnOutsidePointer)
  }, [searchOpen])

  const needle = searchQuery.trim().toLocaleLowerCase()
  const matchingSessions = needle === ''
    ? sessions
    : sessions.filter((session) =>
        getAgentSessionTitle(session, language).toLocaleLowerCase().includes(needle),
      )
  const visibleSessions = sortByTitle
    ? [...matchingSessions].sort((left, right) =>
        getAgentSessionTitle(left, language).localeCompare(
          getAgentSessionTitle(right, language),
          locale,
        ),
      )
    : matchingSessions

  return (
    <div
      ref={column}
      className={cx(
        'dsh-sidebar',
        !wide && 'is-collapsed',
        !wide && rail === 'animated' && 'is-rail-in',
        collapsed && wide && 'is-fading',
        !pointerInside && 'is-quiet-bars',
      )}
      style={wide ? { width: collapsed ? expandedWidth : width } : undefined}
      onPointerEnter={() => {
        cancelLinger()
        setPointerInside(true)
      }}
      onPointerLeave={armLinger}
    >
      <div className="dsh-sidebar__logo-row">
        {/* 展开态下品牌位兼作「新建对话」的快捷入口；收起后这个角色交给下面的
            切换控件（它在导轨上静息为品牌方块）。 */}
        {wide && (
          <button
            type="button"
            className={cx('dsh-sidebar__brand', 'dsh-sidebar__wide')}
            /* 和下面那颗「新建对话」是同一个动作，但可访问名必须不同：
               同名的两颗按钮在读屏里是分不开的。 */
            aria-label={`${text('岗位智能体', 'Job Agent')}, ${newSessionLabel}`}
            onClick={onNewSession}
          >
            <img
              className="dsh-sidebar__brand-mark"
              src="/artifex-agent-mark.png"
              alt=""
              aria-hidden="true"
            />
            <span className="dsh-sidebar__brand-name">{text('岗位智能体', 'Job Agent')}</span>
          </button>
        )}
        <Tooltip
          label={collapsed ? text('展开侧栏', 'Expand sidebar') : text('收起侧栏', 'Collapse sidebar')}
          delayMs={500}
          dismissOnClick
        >
          <button
            type="button"
            className="dsh-sidebar__icon-btn dsh-sidebar__toggle"
            aria-label={collapsed ? text('展开侧栏', 'Expand sidebar') : text('收起侧栏', 'Collapse sidebar')}
            aria-expanded={!collapsed}
            onClick={onToggle}
          >
            {!wide && (
              <span className="dsh-sidebar__rail-mark" aria-hidden="true">
                <BrandMark />
              </span>
            )}
            <span className="dsh-sidebar__panel-icon" aria-hidden="true">
              <PanelLeft size={wide ? 16 : 18} strokeWidth={1.7} />
            </span>
          </button>
        </Tooltip>
      </div>

      {/* 展开态按钮自带文字，只有导轨形态需要提示气泡。 */}
      <Tooltip label={newSessionLabel} delayMs={500} disabled={wide}>
        <button
          type="button"
          className="dsh-sidebar__new"
          aria-label={newSessionLabel}
          disabled={!canStartSession}
          title={startBlockedReason ?? undefined}
          onClick={onNewSession}
        >
          <SquarePen size={wide ? 14 : 18} strokeWidth={1.7} />
          {wide && (
            <span className="dsh-sidebar__new-label dsh-sidebar__wide">
              {newSessionLabel}
            </span>
          )}
        </button>
      </Tooltip>

      <div className="dsh-sidebar__region">
        {wide ? (
          <div className="dsh-sidebar__scroll dsh-sidebar__wide">
            <div className="dsh-workspaces__header">
              <span className={cx(
                'dsh-workspaces__label',
                searchOpen && 'is-hidden',
              )}>
                {text('工作区', 'Workspace')}
              </span>
              <div
                ref={search}
                className={cx(
                  'dsh-workspaces__search',
                  searchOpen && 'is-expanded',
                )}
                onBlur={(event) => {
                  const next = event.relatedTarget
                  if (!(next instanceof Node) || !event.currentTarget.contains(next)) {
                    closeSearch()
                  }
                }}
                onKeyDown={(event) => {
                  if (event.key !== 'Escape') return
                  event.preventDefault()
                  closeSearch()
                }}
              >
                <button
                  type="button"
                  className="dsh-workspaces__icon-button"
                  aria-label={searchOpen ? text('关闭会话搜索', 'Close chat search') : text('搜索会话', 'Search chats')}
                  onClick={() => {
                    if (searchOpen) closeSearch()
                    else setSearchOpen(true)
                  }}
                >
                  <Search size={16} strokeWidth={1.7} />
                </button>
                <input
                  value={searchQuery}
                  aria-label={text('搜索会话', 'Search chats')}
                  placeholder={text('搜索', 'Search')}
                  onChange={(event) => setSearchQuery(event.target.value)}
                />
              </div>
              {!searchOpen && (
                <>
                  <button
                    type="button"
                    className="dsh-workspaces__icon-button"
                    aria-label={showingArchived ? text('返回最近对话', 'Back to recent chats') : text('查看已归档对话', 'View archived chats')}
                    aria-pressed={showingArchived}
                    title={showingArchived ? text('返回最近对话', 'Back to recent chats') : text('已归档对话', 'Archived chats')}
                    onClick={onToggleArchived}
                  >
                    {showingArchived
                      ? <ArchiveRestore size={16} strokeWidth={1.7} />
                      : <Archive size={16} strokeWidth={1.7} />}
                  </button>
                  <button
                    type="button"
                    className="dsh-workspaces__icon-button"
                    aria-label={text('视图选项', 'View options')}
                    aria-pressed={sortByTitle}
                    title={sortByTitle ? text('按最近更新排列', 'Sort by recent activity') : text('按标题排列', 'Sort by title')}
                    onClick={() => setSortByTitle((current) => !current)}
                  >
                    <SlidersHorizontal size={16} strokeWidth={1.7} />
                  </button>
                </>
              )}
            </div>

            {isLoading && (
              <div aria-label={text('对话列表加载中', 'Loading chats')}>
                {[0, 1, 2, 3, 4].map((row) => (
                  <div key={row} className="dsh-sidebar__skeleton" />
                ))}
              </div>
            )}

            {!isLoading && error !== null && (
              <div className="dsh-sidebar__status dsh-sidebar__status--error">
                <div>{text('对话列表读取失败', 'Could not load chats')}</div>
                <div>{error}</div>
                <button
                  type="button"
                  className="dsh-sidebar__more"
                  onClick={onRetry}
                >
                  {text('重试', 'Retry')}
                </button>
              </div>
            )}

            {!isLoading && error === null && (
              <div className="dsh-workspaces__group" role="tree">
                <div
                  className="dsh-workspaces__project-row"
                  role="treeitem"
                  aria-expanded={workspaceExpanded}
                  onClick={() => setWorkspaceExpanded((current) => !current)}
                >
                  <span className="dsh-workspaces__project-leading">
                    <Folder className="dsh-workspaces__folder" size={16} strokeWidth={1.6} />
                    <ChevronRight
                      className={cx(
                        'dsh-workspaces__chevron',
                        workspaceExpanded && 'is-open',
                      )}
                      size={14}
                      strokeWidth={2}
                    />
                  </span>
                  <span className="dsh-workspaces__project-title" title={workspaceName}>
                    {workspaceName}
                  </span>
                  <span className="dsh-workspaces__project-actions">
                    <button
                      type="button"
                      className="dsh-workspaces__row-action"
                      aria-label={text(`在 ${workspaceName} 中新建会话`, `Start a new chat in ${workspaceName}`)}
                      disabled={!canStartSession}
                      onClick={(event) => {
                        event.stopPropagation()
                        onNewSession()
                      }}
                    >
                      <Plus size={16} strokeWidth={1.8} />
                    </button>
                  </span>
                </div>

                {workspaceExpanded && visibleSessions.map((session) => (
                  <SessionRow
                    key={session.session_id}
                    session={session}
                    selected={session.session_id === activeSessionId}
                    pending={session.session_id === mutationSessionId}
                    onSelect={onSelectSession}
                    onTogglePin={onToggleSessionPin}
                    onToggleArchive={onToggleSessionArchive}
                    language={language}
                  />
                ))}

                {workspaceExpanded && sessions.length === 0 && (
                  <div className="dsh-workspaces__empty">
                    {showingArchived
                      ? text('暂无已归档对话', 'No archived chats')
                      : text('暂无会话', 'No chats yet')}
                  </div>
                )}
                {workspaceExpanded && sessions.length > 0 && visibleSessions.length === 0 && (
                  <div className="dsh-workspaces__empty">{text('没有匹配的会话', 'No matching chats')}</div>
                )}
              </div>
            )}

            {hasMore && (
              <button
                type="button"
                className="dsh-sidebar__more"
                disabled={isLoadingMore}
                onClick={onLoadMore}
              >
                {isLoadingMore ? text('加载中…', 'Loading…') : text('加载更多', 'Load more')}
              </button>
            )}
          </div>
        ) : null}
      </div>

      <div className="dsh-sidebar__foot">
        {onExit !== undefined && (
          <Tooltip label={text('返回 ARTIFEX 工作区', 'Back to ARTIFEX workspace')} delayMs={500} disabled={wide}>
            <button
              type="button"
              className="dsh-sidebar__foot-item"
              aria-label={text('返回 ARTIFEX 工作区', 'Back to ARTIFEX workspace')}
              onClick={onExit}
            >
              <span className="dsh-sidebar__foot-icon" aria-hidden="true">
                <LayoutGrid size={16} strokeWidth={1.7} />
              </span>
              {wide && <span className="dsh-sidebar__foot-label">{text('ARTIFEX 工作区', 'ARTIFEX workspace')}</span>}
            </button>
          </Tooltip>
        )}
        <Tooltip label={text('Agent 设置', 'Agent settings')} delayMs={500} disabled={wide}>
          <button
            type="button"
            className="dsh-sidebar__foot-item"
            aria-label={text('Agent 设置', 'Agent settings')}
            onClick={onOpenSettings}
          >
            <span className="dsh-sidebar__foot-icon" aria-hidden="true">
              <Settings size={16} strokeWidth={1.7} />
            </span>
            {wide && <span className="dsh-sidebar__foot-label">{text('Agent 设置', 'Agent settings')}</span>}
          </button>
        </Tooltip>
      </div>
    </div>
  )
}

/**
 * 一条会话。左侧状态点 → 标题 → 尾部时间；悬停时尾部换成 meta
 * （运行中给工具数与计时，已结束给收尾状态）。
 */
function SessionRow({
  session,
  selected,
  pending,
  onSelect,
  onTogglePin,
  onToggleArchive,
  language,
}: {
  session: AgentSessionSummary
  selected: boolean
  pending: boolean
  onSelect: (session: AgentSessionSummary) => void
  onTogglePin: (session: AgentSessionSummary) => void
  onToggleArchive: (session: AgentSessionSummary) => void
  language: 'zh-CN' | 'en-US'
}) {
  const kind = getAgentTaskDotKind(session.latest_run?.status ?? null)
  const title = getAgentSessionTitle(session, language)
  const english = language === 'en-US'
  const pinLabel = session.pinned_at
    ? (english ? 'Unpin chat' : '取消置顶')
    : (english ? 'Pin chat' : '置顶聊天')
  const archiveLabel = session.archived_at
    ? (english ? 'Restore chat' : '恢复聊天')
    : (english ? 'Archive chat' : '归档聊天')
  return (
    <div
      className={cx(
        'dsh-session-row',
        selected && 'is-selected',
        session.pinned_at && 'is-pinned',
        pending && 'is-pending',
      )}
    >
      <button
        type="button"
        className="dsh-session-row__select"
        aria-current={selected ? 'true' : undefined}
        onClick={() => onSelect(session)}
      >
        <span className="dsh-session-row__slot">
          <StateDot state={dotState[kind]} size={kind === 'running' ? 10 : 8} />
        </span>
        <span className="dsh-session-row__title" title={title}>
          {title}
        </span>
        <span className="dsh-session-row__time">
          {formatClockTime(session.updated_at, language)}
        </span>
        <span className="dsh-session-row__meta">
          {describeSessionMeta(session, new Date(), language)}
        </span>
      </button>
      <span className="dsh-session-row__actions">
        {!session.archived_at && (
          <Tooltip label={pinLabel} side="top" delayMs={350} dismissOnClick>
            <button
              type="button"
              className="dsh-session-row__action"
              aria-label={pinLabel}
              aria-pressed={Boolean(session.pinned_at)}
              disabled={pending}
              onClick={() => onTogglePin(session)}
            >
              <Pin
                size={14}
                strokeWidth={1.8}
                fill={session.pinned_at ? 'currentColor' : 'none'}
              />
            </button>
          </Tooltip>
        )}
        <Tooltip label={archiveLabel} side="top" delayMs={350} dismissOnClick>
          <button
            type="button"
            className="dsh-session-row__action"
            aria-label={archiveLabel}
            disabled={pending || (!session.archived_at && session.active_run_count > 0)}
            title={!session.archived_at && session.active_run_count > 0
              ? (english ? 'A running chat cannot be archived' : '运行中的聊天不能归档')
              : undefined}
            onClick={() => onToggleArchive(session)}
          >
            {session.archived_at
              ? <ArchiveRestore size={14} strokeWidth={1.8} />
              : <Archive size={14} strokeWidth={1.8} />}
          </button>
        </Tooltip>
      </span>
    </div>
  )
}

/**
 * 品牌标记。
 *
 * 上游那条鲸鱼是 DeepSeek 的品牌资产，其品牌规范明确要求第三方不要在自己的
 * 产品里使用，所以这里换成本产品自己的标记：一个几何图元，形状语义是「把
 * 岗位与能力连起来」。几何尺寸（24px 方块 / 7px 圆角）保持一致，这样导轨的
 * 网格不用重算。
 */
function BrandMark() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
      <path
        d="M4.4 11.6V8.2c0-1.2.9-2.1 2.1-2.1h3c1.2 0 2.1-.9 2.1-2.1"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinecap="round"
      />
      <circle cx="4.4" cy="12.2" r="1.7" fill="currentColor" />
      <circle cx="11.6" cy="3.8" r="1.7" fill="currentColor" />
    </svg>
  )
}
