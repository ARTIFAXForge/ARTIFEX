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
  navigationGroupLabelsEn,
  workspaceSectionDescriptionsEn,
  workspaceSectionLabelsEn,
  type NavigationItem,
  type WorkspaceSection,
} from './navigationConfig'
import { useNavigationDialog } from './useNavigationDialog'
import { useUiLanguage } from '../../i18n/uiLanguage'

type GlobalNavigationPanelProps = {
  activeSection: WorkspaceSection
  onClose: () => void
  onOpenRecent: () => void
  onSelectSection: (section: WorkspaceSection) => void
  railFooter: ReactNode
  recentCountLabel: string
  returnFocusRef: RefObject<HTMLButtonElement | null>
  role: WorkspaceRole | null
  reviewerCanRunAgent: boolean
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
  reviewerCanRunAgent,
}: GlobalNavigationPanelProps) {
  const { english, text } = useUiLanguage()
  const [query, setQuery] = useState('')
  const { initialFocusRef: searchRef, panelRef } =
    useNavigationDialog<HTMLInputElement, HTMLButtonElement>(
      onClose,
      true,
      true,
      returnFocusRef,
    )

  const filteredGroups = useMemo(() => {
    const visibleGroups = getNavigationGroupsForRole(role, undefined, {
      reviewerCanRunAgent,
    }).map((group) => ({
      ...group,
      label: english ? navigationGroupLabelsEn[group.id] ?? group.label : group.label,
      items: group.items.map((item) => item.section && english
        ? {
            ...item,
            label: workspaceSectionLabelsEn[item.section],
            description: workspaceSectionDescriptionsEn[item.section],
          }
        : item),
    }))
    const normalizedQuery = query.trim().toLocaleLowerCase(english ? 'en-US' : 'zh-CN')

    if (!normalizedQuery) {
      return visibleGroups
    }

    return visibleGroups.flatMap((group) => {
      const items = group.items.filter((item) =>
        [group.label, item.label, item.description]
          .join(' ')
          .toLocaleLowerCase(english ? 'en-US' : 'zh-CN')
          .includes(normalizedQuery),
      )

      return items.length > 0 ? [{ ...group, items }] : []
    })
  }, [english, query, reviewerCanRunAgent, role])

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
              <strong>{text('全部功能', 'All features')}</strong>
              <span>ARTIFEX Console</span>
            </div>
          </div>

          <nav
            className="global-navigation-panel__rail-menu"
            aria-label={text('功能导航入口', 'Feature navigation')}
          >
            <button
              className="is-active"
              type="button"
              aria-current="page"
            >
              <NavigationIcon name="all" />
              <span>{text('全部功能', 'All features')}</span>
            </button>
            <button type="button" onClick={onOpenRecent}>
              <NavigationIcon name="history" />
              <span>{text('最近访问', 'Recent')}</span>
              <span className="global-navigation-panel__rail-trail">
                <small>{recentCountLabel}</small>
              </span>
            </button>
          </nav>

          <p>
            {text('后续模块通过统一导航配置接入，不需要修改窗格结构。', 'Features are organized from one navigation configuration.')}
          </p>
          {railFooter}
        </aside>

        <div className="global-navigation-panel__content">
          <header className="global-navigation-panel__header">
            <div>
              <p>{text('功能导航', 'Feature navigation')}</p>
              <h2 id="global-navigation-title">{text('全部功能', 'All features')}</h2>
            </div>
            <label className="global-navigation-search">
              <span className="global-navigation-search__icon" aria-hidden="true">
                <svg viewBox="0 0 24 24">
                  <circle cx="10.5" cy="10.5" r="6.5" />
                  <path d="m15.5 15.5 5 5" />
                </svg>
              </span>
              <span className="sr-only">{text('搜索功能', 'Search features')}</span>
              <input
                ref={searchRef}
                type="search"
                value={query}
                placeholder={text('输入功能名称或业务关键词', 'Search by feature or business keyword')}
                onChange={(event) => {
                  setQuery(event.target.value)
                }}
              />
            </label>
            <button
              className="global-navigation-close"
              type="button"
              aria-label={text('关闭全部功能导航', 'Close feature navigation')}
              onClick={onClose}
            >
              <span aria-hidden="true">×</span>
            </button>
          </header>

          {filteredGroups.length === 0 ? (
            <div className="global-navigation-empty">
              <strong>{text('未找到相关功能', 'No matching features')}</strong>
              <span>{text('请尝试搜索“数据”“导入”或“图谱”。', 'Try searching for data, imports, or graphs.')}</span>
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
                              {text('规划中', 'Planned')}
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
