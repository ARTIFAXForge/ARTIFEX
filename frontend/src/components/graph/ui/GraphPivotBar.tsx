/**
 * 支点条：显示当前支点（或已展开的分支）并提供跳数选择与退出。
 */

import type { ReactNode } from 'react'
import { useUiLanguage } from '../../../i18n/uiLanguage'

export type GraphPivotBarProps = {
  label: string
  isProgressive: boolean
  maxHops: number
  hopOptions: readonly number[]
  onClear: () => void
  onChangeHops: (hops: number) => void
}

export function GraphPivotBar({
  label,
  isProgressive,
  maxHops,
  hopOptions,
  onClear,
  onChangeHops,
}: GraphPivotBarProps): ReactNode {
  const { text } = useUiLanguage()
  return (
    <div className="graph-canvas__pivot-bar">
      <span className="graph-canvas__pivot-chip">
        <span aria-hidden="true">◎</span>
        {isProgressive ? text('已展开：', 'Expanded: ') : text('支点：', 'Pivot: ')}<strong>{label}</strong>
        <button
          type="button"
          aria-label={isProgressive ? text('折叠全部，返回初始分层图', 'Collapse all and return to the initial graph') : text('取消支点，返回总览', 'Clear pivot and return to overview')}
          onClick={onClear}
        >
          <span aria-hidden="true">×</span>
        </button>
      </span>
      {!isProgressive && (
        <span className="graph-canvas__hops" role="group" aria-label={text('展开跳数', 'Expansion hops')}>
          {text('展开', 'Expand')}
          {hopOptions.map((hop) => (
            <button
              key={hop}
              type="button"
              aria-pressed={maxHops === hop}
              className={maxHops === hop ? 'is-active' : undefined}
              onClick={() => onChangeHops(hop)}
            >{hop} {text('跳', 'hops')}</button>
          ))}
        </span>
      )}
    </div>
  )
}
