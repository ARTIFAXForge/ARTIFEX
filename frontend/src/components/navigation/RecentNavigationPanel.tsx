import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type RefObject,
} from 'react'
import { NavigationIcon } from './NavigationIcon'
import {
  navigationItemBySection,
  workspaceSectionDescriptionsEn,
  workspaceSectionGroups,
  workspaceSectionGroupsEn,
  workspaceSectionLabelsEn,
  type WorkspaceSection,
} from './navigationConfig'
import type { RecentNavigationEntry } from './recentNavigation'
import { useNavigationDialog } from './useNavigationDialog'
import { useUiLanguage } from '../../i18n/uiLanguage'
import type { LanguagePreference } from '../../features/settings/settingsPreferences'

type RecentNavigationPanelProps = {
  activeSection: WorkspaceSection
  entries: RecentNavigationEntry[]
  isHidden: boolean
  onClear: () => void
  onClose: () => void
  onSelectSection: (section: WorkspaceSection) => void
  onToggleHidden: () => void
  returnFocusRef: RefObject<HTMLButtonElement | null>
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

function createDateLabel(timestamp: number, locale: LanguagePreference): string {
  const date = new Date(timestamp)
  const weekday = new Intl.DateTimeFormat(locale, {
    weekday: 'long',
    timeZone: applicationTimeZone,
  }).format(date)

  return `${toLocalDateKey(timestamp)} ${weekday}`
}

function createRecentGroups(
  entries: RecentNavigationEntry[],
  locale: LanguagePreference,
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
      dateLabel: createDateLabel(entry.visitedAt, locale),
      isToday: dateKey === todayKey,
      entries: [entry],
    })
  })

  return Array.from(groups.values())
}

function formatVisitTime(timestamp: number, locale: LanguagePreference): string {
  return new Intl.DateTimeFormat(locale, {
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
    timeZone: applicationTimeZone,
  }).format(new Date(timestamp))
}

export function RecentNavigationPanel({
  activeSection,
  entries,
  isHidden,
  onClear,
  onClose,
  onSelectSection,
  onToggleHidden,
  returnFocusRef,
}: RecentNavigationPanelProps) {
  const { english, locale, text } = useUiLanguage()
  const [isActionsOpen, setIsActionsOpen] = useState(false)
  const actionsRef = useRef<HTMLDivElement>(null)
  const { initialFocusRef: closeRef, panelRef } =
    useNavigationDialog<HTMLButtonElement, HTMLButtonElement>(
      onClose,
      true,
      true,
      returnFocusRef,
    )
  const groups = useMemo(() => createRecentGroups(entries, locale), [entries, locale])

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
      <div
        className="recent-navigation-backdrop"
        aria-hidden="true"
        onClick={onClose}
      />
      <section
        id="recent-navigation-panel"
        className="recent-navigation-panel"
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="recent-navigation-title"
      >
        <header className="recent-navigation-panel__header">
          <div>
            <p>{text('访问记录', 'Visit history')}</p>
            <h2 id="recent-navigation-title">{text('最近访问页面', 'Recently visited')}</h2>
          </div>
          <div className="recent-navigation-panel__controls">
            <button
              className="recent-navigation-close"
              ref={closeRef}
              type="button"
              aria-label={text('关闭最近访问', 'Close recent visits')}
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
                aria-label={text('最近访问设置', 'Recent visit settings')}
                aria-expanded={isActionsOpen}
                aria-controls="recent-navigation-actions"
                onClick={() => {
                  setIsActionsOpen((isOpen) => !isOpen)
                }}
              >
                <NavigationIcon name="more" />
              </button>
              {isActionsOpen && (
                <div
                  id="recent-navigation-actions"
                  className="recent-navigation-actions__menu"
                  role="group"
                  aria-label={text('最近访问设置', 'Recent visit settings')}
                >
                  <button
                    type="button"
                    onClick={() => {
                      onToggleHidden()
                      setIsActionsOpen(false)
                    }}
                  >
                    <NavigationIcon
                      name={isHidden ? 'eye' : 'eye-off'}
                    />
                    <span>
                      {isHidden ? text('显示访问记录', 'Show history') : text('隐藏访问记录', 'Hide history')}
                    </span>
                  </button>
                  <button
                    type="button"
                    disabled={entries.length === 0}
                    onClick={() => {
                      onClear()
                      setIsActionsOpen(false)
                    }}
                  >
                    <NavigationIcon name="trash" />
                    <span>{text('清空全部记录', 'Clear all history')}</span>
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
            <strong>{text('最近访问已隐藏', 'Recent visits hidden')}</strong>
            <p>{text('记录仍保存在当前浏览器，不会在窗格中显示。', 'History remains in this browser but is hidden from the panel.')}</p>
            <button type="button" onClick={onToggleHidden}>
              {text('显示访问记录', 'Show history')}
            </button>
          </div>
        ) : groups.length === 0 ? (
          <div className="recent-navigation-empty">
            <span aria-hidden="true">
              <NavigationIcon name="history" />
            </span>
            <strong>{text('暂无访问记录', 'No visit history')}</strong>
            <p>{text('进入工作区概览、数据源或导入任务后将在这里显示。', 'Pages you visit in the workspace will appear here.')}</p>
          </div>
        ) : (
          <div className="recent-navigation-groups">
            {groups.map((group) => (
              <section key={group.dateKey}>
                <header>
                  <h3>{group.dateLabel}</h3>
                  {group.isToday && <span>{text('今天', 'Today')}</span>}
                </header>
                <ul>
                  {group.entries.map((entry) => {
                    /*
                     * navigationItemBySection 只收 status === 'available' 的条目，
                     * 却用 `as Record<WorkspaceSection, …>` 对类型系统宣称全覆盖。
                     * 于是任何还是 'planned' 的 section 在这里类型上存在、运行时为
                     * undefined。这个面板渲染在 AppErrorBoundary 之外，读 item.icon
                     * 抛出会连整个 Shell 一起白屏，所以必须判空。
                     */
                    const item = navigationItemBySection[entry.section] as
                      | (typeof navigationItemBySection)[WorkspaceSection]
                      | undefined
                    if (!item) return null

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
                              {(english ? workspaceSectionGroupsEn : workspaceSectionGroups)[entry.section]} /{' '}
                              {english ? workspaceSectionLabelsEn[entry.section] : item.label}
                            </strong>
                            <small>{english ? workspaceSectionDescriptionsEn[entry.section] : item.description}</small>
                          </span>
                          <time dateTime={new Date(entry.visitedAt).toISOString()}>
                            {formatVisitTime(entry.visitedAt, locale)}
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
