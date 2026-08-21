import {
  useMemo,
  useState,
  type ReactNode,
  type RefObject,
} from 'react'
import type { WorkspaceRole } from '../../features/auth/api'
import { NavigationIcon } from './NavigationIcon'
import {
  getNavigationGroupsForRole,
  type NavigationItem,
  type WorkspaceSection,
} from './navigationConfig'
import { useNavigationDialog } from './useNavigationDialog'

type GlobalNavigationPanelProps = {
  activeSection: WorkspaceSection
  onClose: () => void
  onOpenRecent: () => void
  onSelectSection: (section: WorkspaceSection) => void
  railFooter: ReactNode
  recentCountLabel: string
  returnFocusRef: RefObject<HTMLButtonElement | null>
  role: WorkspaceRole | null
}

export function GlobalNavigationPanel({
  activeSection,
  onClose,
  onOpenRecent,
  onSelectSection,
  railFooter,
  recentCountLabel,
  returnFocusRef,
  role,
}: GlobalNavigationPanelProps) {
  const [query, setQuery] = useState('')
  const { initialFocusRef: searchRef, panelRef } =
    useNavigationDialog<HTMLInputElement, HTMLButtonElement>(
      onClose,
      true,
      true,
      returnFocusRef,
    )

  const filteredGroups = useMemo(() => {
    const visibleGroups = getNavigationGroupsForRole(role)
    const normalizedQuery = query.trim().toLocaleLowerCase('zh-CN')

    if (!normalizedQuery) {
      return visibleGroups
    }

    return visibleGroups.flatMap((group) => {
      const items = group.items.filter((item) =>
        [group.label, item.label, item.description]
          .join(' ')
          .toLocaleLowerCase('zh-CN')
          .includes(normalizedQuery),
      )

      return items.length > 0 ? [{ ...group, items }] : []
    })
  }, [query, role])

  function selectItem(item: NavigationItem) {
    if (item.status !== 'available' || !item.section) {
      return
    }

    onSelectSection(item.section)
  }

  return (
    <div className="global-navigation-layer">
      <div
        className="global-navigation-backdrop"
        aria-hidden="true"
        onClick={onClose}
      />
      <section
        id="global-navigation-panel"
        className="global-navigation-panel"
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="global-navigation-title"
      >
        <aside className="global-navigation-panel__rail">
          <div className="global-navigation-panel__rail-heading">
            <span className="global-navigation-panel__rail-icon">
              <NavigationIcon name="all" />
            </span>
            <div>
              <strong>全部功能</strong>
              <span>ARTIFEX Console</span>
            </div>
          </div>

          <nav
            className="global-navigation-panel__rail-menu"
            aria-label="功能导航入口"
          >
            <button
              className="is-active"
              type="button"
              aria-current="page"
            >
              <NavigationIcon name="all" />
              <span>全部功能</span>
            </button>
            <button type="button" onClick={onOpenRecent}>
              <NavigationIcon name="history" />
              <span>最近访问</span>
              <span className="global-navigation-panel__rail-trail">
                <small>{recentCountLabel}</small>
              </span>
            </button>
          </nav>

          <p>
            后续模块通过统一导航配置接入，不需要修改窗格结构。
          </p>
          {railFooter}
        </aside>

        <div className="global-navigation-panel__content">
          <header className="global-navigation-panel__header">
            <div>
              <p>功能导航</p>
              <h2 id="global-navigation-title">全部功能</h2>
            </div>
            <label className="global-navigation-search">
              <span className="global-navigation-search__icon" aria-hidden="true">
                <svg viewBox="0 0 24 24">
                  <circle cx="10.5" cy="10.5" r="6.5" />
                  <path d="m15.5 15.5 5 5" />
                </svg>
              </span>
              <span className="sr-only">搜索功能</span>
              <input
                ref={searchRef}
                type="search"
                value={query}
                placeholder="输入功能名称或业务关键词"
                onChange={(event) => {
                  setQuery(event.target.value)
                }}
              />
            </label>
            <button
              className="global-navigation-close"
              type="button"
              aria-label="关闭全部功能导航"
              onClick={onClose}
            >
              <span aria-hidden="true">×</span>
            </button>
          </header>

          {filteredGroups.length === 0 ? (
            <div className="global-navigation-empty">
              <strong>未找到相关功能</strong>
              <span>请尝试搜索“数据”“导入”或“图谱”。</span>
            </div>
          ) : (
            <div className="global-navigation-groups">
              {filteredGroups.map((group) => (
                <section key={group.id}>
                  {/* 无标题的组是置顶常驻区，抽屉里同样不给分组头 */}
                  {group.label && <h3>{group.label}</h3>}
                  <ul>
                    {group.items.map((item) => (
                      <li key={item.id}>
                        {item.status === 'available' ? (
                          <button
                            className="global-navigation-item"
                            type="button"
                            aria-current={
                              item.section === activeSection
                                ? 'page'
                                : undefined
                            }
                            onClick={() => {
                              selectItem(item)
                            }}
                          >
                            <span className="global-navigation-item__icon">
                              <NavigationIcon name={item.icon} />
                            </span>
                            <span className="global-navigation-item__body">
                              <span className="global-navigation-item__title">
                                <strong>{item.label}</strong>
                                {item.badge && <em>{item.badge}</em>}
                              </span>
                              <small>{item.description}</small>
                            </span>
                            <i className="global-navigation-item__arrow" aria-hidden="true">
                              →
                            </i>
                          </button>
                        ) : (
                          <div
                            className="global-navigation-item global-navigation-item--planned"
                            aria-disabled="true"
                          >
                            <span className="global-navigation-item__icon">
                              <NavigationIcon name={item.icon} />
                            </span>
                            <span className="global-navigation-item__body">
                              <strong>{item.label}</strong>
                              <small>{item.description}</small>
                            </span>
                            <span className="global-navigation-item__badge">
                              规划中
                            </span>
                          </div>
                        )}
                      </li>
                    ))}
                  </ul>
                </section>
              ))}
            </div>
          )}
        </div>
      </section>
    </div>
  )
}
