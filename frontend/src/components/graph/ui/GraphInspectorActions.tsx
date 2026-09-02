import { ChevronDown, LocateFixed, Network, Target } from 'lucide-react'
import { useRef } from 'react'
import type { ReactNode } from 'react'

import { useUiLanguage } from '../../../i18n/uiLanguage'
import type { GraphNodeInspectorProps } from './GraphNodeInspector'

type Props = Pick<GraphNodeInspectorProps, 'detail' | 'neighborsActionLabel' | 'pivotAction'
  | 'onLocate' | 'onShowOnlyNeighbors' | 'onTogglePivot' | 'onDrillDown'>

export function GraphInspectorActions({ detail, neighborsActionLabel, pivotAction,
  onLocate, onShowOnlyNeighbors, onTogglePivot, onDrillDown }: Props): ReactNode {
  const { text } = useUiLanguage()
  const menuRef = useRef<HTMLDetailsElement>(null)
  const href = detail.kind === 'Job' ? detail.jobHref
    : detail.kind === 'Field' ? detail.fieldHref : null
  const closeMenu = () => { if (menuRef.current) menuRef.current.open = false }
  return (
    <div className="graph-node-inspector__actions">
      <button type="button" className="graph-node-inspector__primary" onClick={onShowOnlyNeighbors}>
        <Network size={15} aria-hidden="true" />{neighborsActionLabel}
      </button>
      <button type="button" onClick={onLocate}>
        <LocateFixed size={15} aria-hidden="true" />{text('定位节点', 'Locate node')}
      </button>
      {(pivotAction !== null || href !== null) && (
        <details className="graph-node-inspector__more" ref={menuRef}
          onBlur={(event) => {
            if (!event.currentTarget.contains(event.relatedTarget)) closeMenu()
          }}
          onKeyDown={(event) => {
            if (event.key !== 'Escape' || !menuRef.current?.open) return
            event.stopPropagation()
            closeMenu()
            menuRef.current.querySelector('summary')?.focus()
          }}>
          <summary>{text('更多', 'More')}<ChevronDown size={14} aria-hidden="true" /></summary>
          <div className="graph-node-inspector__menu">
            {pivotAction !== null && (
              <button type="button" aria-expanded={pivotAction.isExpanded}
                onClick={() => { closeMenu(); onTogglePivot() }}>
                <Target size={15} aria-hidden="true" />{pivotAction.label}
              </button>
            )}
            {href !== null && (
              <a href={href} onClick={(event) => {
                closeMenu()
                if (onDrillDown?.()) event.preventDefault()
              }}>
                <Network size={15} aria-hidden="true" />
                {detail.kind === 'Field'
                  ? text('下钻到该领域', 'Explore this field')
                  : text('在图谱中下钻', 'Explore in graph')}
              </a>
            )}
          </div>
        </details>
      )}
    </div>
  )
}
