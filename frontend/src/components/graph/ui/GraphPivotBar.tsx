/**
 * 支点条：显示当前支点（或已展开的分支）并提供跳数选择与退出。
 */

import type { ReactNode } from 'react'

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
  return (
    <div className="graph-canvas__pivot-bar">
      <span className="graph-canvas__pivot-chip">
        <span aria-hidden="true">◎</span>
        {isProgressive ? '已展开：' : '支点：'}<strong>{label}</strong>
        <button
          type="button"
          aria-label={isProgressive ? '折叠全部，返回初始分层图' : '取消支点，返回总览'}
          onClick={onClear}
        >
          <span aria-hidden="true">×</span>
        </button>
      </span>
      {!isProgressive && (
        <span className="graph-canvas__hops" role="group" aria-label="展开跳数">
          展开
          {hopOptions.map((hop) => (
            <button
              key={hop}
              type="button"
              aria-pressed={maxHops === hop}
              className={maxHops === hop ? 'is-active' : undefined}
              onClick={() => onChangeHops(hop)}
            >{hop} 跳</button>
          ))}
        </span>
      )}
    </div>
  )
}
