import { useEffect, useMemo, useRef, useState } from 'react'
import { NavigationIcon } from './NavigationIcon'
import {
  navigationItemBySection,
  workspaceSectionGroups,
  type WorkspaceSection,
} from './navigationConfig'
import type { RecentNavigationEntry } from './recentNavigation'
import { useNavigationDialog } from './useNavigationDialog'

type RecentNavigationPanelProps = {
  activeSection: WorkspaceSection
  entries: RecentNavigationEntry[]
  focusOnOpen: boolean
  isHidden: boolean
  onClear: () => void
  onClose: () => void
  onHoverEnter: () => void
  onHoverLeave: () => void
  onSelectSection: (section: WorkspaceSection) => void
  onToggleHidden: () => void
}

type RecentNavigationGroup = {
  dateKey: string
  dateLabel: string
  isToday: boolean
  entries: RecentNavigationEntry[]
}

const applicationTimeZone = 'Asia/Shanghai'

function toLocalDateKey(timestamp: number): string {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone: applicationTimeZone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(new Date(timestamp))
  const year = parts.find((part) => part.type === 'year')?.value
  const month = parts.find((part) => part.type === 'month')?.value
  const day = parts.find((part) => part.type === 'day')?.value

  return `${year}-${month}-${day}`
}

function createDateLabel(timestamp: number): string {
  const date = new Date(timestamp)
  const weekday = new Intl.DateTimeFormat('zh-CN', {
    weekday: 'long',
    timeZone: applicationTimeZone,
  }).format(date)

  return `${toLocalDateKey(timestamp)} ${weekday}`
}

function createRecentGroups(
  entries: RecentNavigationEntry[],
): RecentNavigationGroup[] {
  const todayKey = toLocalDateKey(Date.now())
  const groups = new Map<string, RecentNavigationGroup>()

  entries.forEach((entry) => {
    const dateKey = toLocalDateKey(entry.visitedAt)
    const existingGroup = groups.get(dateKey)

    if (existingGroup) {
      existingGroup.entries.push(entry)
      return
    }

    groups.set(dateKey, {
      dateKey,
      dateLabel: createDateLabel(entry.visitedAt),
      isToday: dateKey === todayKey,
      entries: [entry],
    })
  })

  return Array.from(groups.values())
}

function formatVisitTime(timestamp: number): string {
  return new Intl.DateTimeFormat('zh-CN', {
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
    timeZone: applicationTimeZone,
  }).format(new Date(timestamp))
}

export function RecentNavigationPanel({
  activeSection,
  entries,
  focusOnOpen,
  isHidden,
  onClear,
  onClose,
  onHoverEnter,
  onHoverLeave,
  onSelectSection,
  onToggleHidden,
}: RecentNavigationPanelProps) {
  const [isActionsOpen, setIsActionsOpen] = useState(false)
  const actionsRef = useRef<HTMLDivElement>(null)
  const { initialFocusRef: closeRef, panelRef } =
    useNavigationDialog<HTMLButtonElement>(onClose, focusOnOpen)
  const groups = useMemo(() => createRecentGroups(entries), [entries])

  useEffect(() => {
    if (!isActionsOpen) {
      return
    }

    function handlePointerDown(event: PointerEvent) {
      if (
        event.target instanceof Node &&
        !actionsRef.current?.contains(event.target)
      ) {
        setIsActionsOpen(false)
      }
    }

    document.addEventListener('pointerdown', handlePointerDown)

    return () => {
      document.removeEventListener('pointerdown', handlePointerDown)
    }
  }, [isActionsOpen])

  return (
    <div className="recent-navigation-layer">
      <button
        className="recent-navigation-backdrop"
        type="button"
        aria-label="关闭最近访问"
        onClick={onClose}
      />
      <section
        className="recent-navigation-panel"
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="recent-navigation-title"
        onMouseEnter={onHoverEnter}
        onMouseLeave={onHoverLeave}
      >
        <header className="recent-navigation-panel__header">
          <div>
            <p>访问记录</p>
            <h2 id="recent-navigation-title">最近访问页面</h2>
          </div>
          <div className="recent-navigation-panel__controls">
            <button
              className="recent-navigation-close"
              ref={closeRef}
              type="button"
              aria-label="关闭最近访问"
              onClick={onClose}
            >
              <span aria-hidden="true">×</span>
            </button>
            <div
              className="recent-navigation-actions"
              ref={actionsRef}
            >
              <button
                className="recent-navigation-actions__trigger"
                type="button"
                aria-label="最近访问设置"
                aria-haspopup="menu"
                aria-expanded={isActionsOpen}
                onClick={() => {
                  setIsActionsOpen((isOpen) => !isOpen)
                }}
              >
                <NavigationIcon name="more" />
              </button>
              {isActionsOpen && (
                <div
                  className="recent-navigation-actions__menu"
                  role="menu"
                  aria-label="最近访问设置"
                >
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      onToggleHidden()
                      setIsActionsOpen(false)
                    }}
                  >
                    <NavigationIcon
                      name={isHidden ? 'eye' : 'eye-off'}
                    />
                    <span>
                      {isHidden ? '显示访问记录' : '隐藏访问记录'}
                    </span>
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    disabled={entries.length === 0}
                    onClick={() => {
                      onClear()
                      setIsActionsOpen(false)
                    }}
                  >
                    <NavigationIcon name="trash" />
                    <span>清空全部记录</span>
                  </button>
                </div>
              )}
            </div>
          </div>
        </header>

        {isHidden ? (
          <div className="recent-navigation-privacy-state">
            <span aria-hidden="true">
              <NavigationIcon name="eye-off" />
            </span>
            <strong>最近访问已隐藏</strong>
            <p>记录仍保存在当前浏览器，不会在窗格中显示。</p>
            <button type="button" onClick={onToggleHidden}>
              显示访问记录
            </button>
          </div>
        ) : groups.length === 0 ? (
          <div className="recent-navigation-empty">
            <span aria-hidden="true">
              <NavigationIcon name="history" />
            </span>
            <strong>暂无访问记录</strong>
            <p>进入 Dashboard、数据源或导入任务后将在这里显示。</p>
          </div>
        ) : (
          <div className="recent-navigation-groups">
            {groups.map((group) => (
              <section key={group.dateKey}>
                <header>
                  <h3>{group.dateLabel}</h3>
                  {group.isToday && <span>今天</span>}
                </header>
                <ul>
                  {group.entries.map((entry) => {
                    const item = navigationItemBySection[entry.section]

                    return (
                      <li key={entry.section}>
                        <button
                          type="button"
                          aria-current={
                            entry.section === activeSection
                              ? 'page'
                              : undefined
                          }
                          onClick={() => {
                            onSelectSection(entry.section)
                          }}
                        >
                          <span className="recent-navigation-entry__icon">
                            <NavigationIcon name={item.icon} />
                          </span>
                          <span className="recent-navigation-entry__body">
                            <strong>
                              {workspaceSectionGroups[entry.section]} /{' '}
                              {item.label}
                            </strong>
                            <small>{item.description}</small>
                          </span>
                          <time dateTime={new Date(entry.visitedAt).toISOString()}>
                            {formatVisitTime(entry.visitedAt)}
                          </time>
                        </button>
                      </li>
                    )
                  })}
                </ul>
              </section>
            ))}
          </div>
        )}
      </section>
    </div>
  )
}
