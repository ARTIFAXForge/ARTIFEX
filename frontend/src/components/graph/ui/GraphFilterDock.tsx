/**
 * 筛选坞：一次只开一个下拉，选项与计数由调用方算好后传入。
 *
 * 计数刻意不在这里算：旧实现每渲染一次就对每个选项跑一遍
 * `model.nodes.filter(...)`，节点数 × 选项数的重复扫描全落在渲染路径上。
 */

import type { ReactNode } from 'react'
import { useUiLanguage } from '../../../i18n/uiLanguage'

export type GraphFilterMenuKey = 'kinds' | 'relations' | 'skills' | 'levels'

export type GraphFilterOption = {
  value: string
  label: string
  count: number
  /** 节点类型才有色块；其余传 null。 */
  swatchClass: string | null
}

export type GraphFilterGroup = {
  key: GraphFilterMenuKey
  title: string
  summary: string
  help: string | null
  options: readonly GraphFilterOption[]
  selected: ReadonlySet<string>
  onToggle: (value: string) => void
}

export type GraphFilterDockProps = {
  groups: readonly GraphFilterGroup[]
  activeMenu: GraphFilterMenuKey | null
  onActiveMenuChange: (
    menu: GraphFilterMenuKey | null,
    trigger: HTMLButtonElement | null,
  ) => void
  /** 为 null 表示当前没有任何自定义筛选，不显示重置按钮。 */
  onReset: (() => void) | null
}

function FilterMenu({
  group,
  open,
  onToggle,
}: {
  group: GraphFilterGroup
  open: boolean
  onToggle: (trigger: HTMLButtonElement) => void
}): ReactNode {
  const id = `graph-filter-${group.key}`
  return (
    <div className={`graph-canvas__filter-menu${open ? ' is-open' : ''}`}>
      <button
        type="button"
        className="graph-canvas__filter-trigger"
        aria-expanded={open}
        aria-controls={id}
        aria-haspopup="true"
        onClick={(event) => onToggle(event.currentTarget)}
      >
        <span>{group.title}</span>
        <small>{group.summary}</small>
        <span className="graph-canvas__chevron" aria-hidden="true">⌄</span>
      </button>
      {open && (
        <fieldset id={id} className="graph-canvas__filter-panel">
          <legend>{group.title}</legend>
          {group.help !== null && (
            <p className="graph-canvas__filter-help">{group.help}</p>
          )}
          {group.options.map((option) => (
            <label key={option.value}>
              <input
                type="checkbox"
                checked={group.selected.has(option.value)}
                onChange={() => group.onToggle(option.value)}
              />
              <span className="graph-canvas__checkbox-mark" aria-hidden="true">✓</span>
              {option.swatchClass !== null && (
                <span className={option.swatchClass} aria-hidden="true" />
              )}
              <span>{option.label}</span>
              <span className="graph-canvas__count">{option.count}</span>
            </label>
          ))}
        </fieldset>
      )}
    </div>
  )
}

export function GraphFilterDock({
  groups,
  activeMenu,
  onActiveMenuChange,
  onReset,
}: GraphFilterDockProps): ReactNode {
  const { text } = useUiLanguage()
  return (
    <details className="graph-canvas__filter-dock">
      <summary role="button">
        {text('筛选', 'Filters')}
        {onReset !== null && <small>{text('已应用', 'Active')}</small>}
      </summary>
      <div className="graph-canvas__filter-options" role="group" aria-label={text('图谱筛选', 'Graph filters')}>
        {groups.map((group) => (
          <FilterMenu
            key={group.key}
            group={group}
            open={activeMenu === group.key}
            onToggle={(trigger) => {
              onActiveMenuChange(activeMenu === group.key ? null : group.key, trigger)
            }}
          />
        ))}
        {onReset !== null && (
          <button
            type="button"
            className="graph-canvas__filter-reset"
            onClick={onReset}
          >
            <span aria-hidden="true">↺</span> {text('重置', 'Reset')}
          </button>
        )}
      </div>
    </details>
  )
}
