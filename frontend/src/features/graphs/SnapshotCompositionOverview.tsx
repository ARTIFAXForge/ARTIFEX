import { useMemo, useState } from 'react'

import {
  buildSnapshotComposition,
  snapshotTechnologyLimit,
  type SnapshotDistribution,
  type SnapshotDistributionItem,
} from './graphAxis'
import type { GraphSnapshotExport, JsonValue } from './types'

function getScalarText(value: JsonValue | undefined): string | null {
  if (
    typeof value === 'string'
    || typeof value === 'number'
    || typeof value === 'boolean'
  ) return String(value)
  return null
}

type DistributionPanelProps = {
  id: string
  title: string
  distribution: SnapshotDistribution
  unit: string
  colorMode?: 'axis' | 'node'
  onItemClick?: ((item: SnapshotDistributionItem) => void) | undefined
  isItemInteractive?: ((item: SnapshotDistributionItem) => boolean) | undefined
}

function distributionColorClass(
  item: SnapshotDistributionItem,
  colorMode: DistributionPanelProps['colorMode'],
): string {
  return colorMode === 'node'
    ? `is-kind-${item.key.toLowerCase()}`
    : `is-axis-${item.tokenIndex}`
}

function DistributionLegend({
  colorMode,
  distribution,
  isItemInteractive,
  onItemClick,
}: Pick<
  DistributionPanelProps,
  'colorMode' | 'distribution' | 'isItemInteractive' | 'onItemClick'
>) {
  if (distribution.items.length === 0) {
    return <p className="graph-section-empty">当前快照暂无可统计数据。</p>
  }
  return (
    <ul className="graphs-snapshot-distribution__legend">
      {distribution.items.map((item) => (
        <li key={item.key}>
          <span
            className={`graphs-snapshot-distribution__swatch ${distributionColorClass(item, colorMode)}`}
            aria-hidden="true"
          />
          {onItemClick && isItemInteractive?.(item) ? (
            <button type="button" title={item.label} onClick={() => onItemClick(item)}>
              {item.label}
            </button>
          ) : (
            <span title={item.label}>{item.label}</span>
          )}
          <strong>{item.count.toLocaleString('zh-CN')}</strong>
        </li>
      ))}
    </ul>
  )
}

function SnapshotDistributionPanel({
  id,
  title,
  distribution,
  unit,
  colorMode = 'axis',
  onItemClick,
  isItemInteractive,
}: DistributionPanelProps) {
  const accessibleDistribution = distribution.items.length > 0
    ? distribution.items.map((item) => `${item.label} ${item.count}`).join('，')
    : `当前快照没有${title}数据`

  return (
    <section className="graphs-snapshot-distribution" aria-labelledby={id}>
      <header>
        <h4 id={id}>{title}</h4>
        <span>
          共 <strong>{distribution.total.toLocaleString('zh-CN')}</strong> {unit}，
          {distribution.distinctCount} 类
        </span>
      </header>
      <div
        className="graphs-snapshot-distribution__band"
        role="img"
        aria-label={accessibleDistribution}
      >
        {distribution.items.map((item) => (
          <span
            key={item.key}
            className={`graphs-snapshot-distribution__segment ${distributionColorClass(item, colorMode)}`}
            style={{ flexGrow: item.share }}
            aria-hidden="true"
          />
        ))}
      </div>
      <DistributionLegend
        colorMode={colorMode}
        distribution={distribution}
        isItemInteractive={isItemInteractive}
        onItemClick={onItemClick}
      />
    </section>
  )
}

function getSnapshotFields(snapshot: GraphSnapshotExport) {
  return snapshot.nodes
    .filter((node) => node.labels.includes('Field'))
    .flatMap((node) => {
      const code = getScalarText(node.properties.code)
      if (!code) return []
      return [{
        code,
        label: getScalarText(node.properties.display_name)
          ?? getScalarText(node.properties.name)
          ?? code,
      }]
    })
    .sort((left, right) => left.label.localeCompare(right.label, 'zh-CN'))
}

export function SnapshotCompositionOverview({
  snapshot,
  onOpenField,
}: {
  snapshot: GraphSnapshotExport
  onOpenField?: ((field: string) => void) | undefined
}) {
  const [isFieldDirectoryOpen, setIsFieldDirectoryOpen] = useState(false)
  const composition = useMemo(() => buildSnapshotComposition(snapshot), [snapshot])
  const fields = useMemo(() => getSnapshotFields(snapshot), [snapshot])

  return (
    <section className="graphs-snapshot-composition" aria-labelledby="graphs-snapshot-composition-title">
      <header className="graphs-snapshot-composition__heading">
        <div>
          <h3 id="graphs-snapshot-composition-title">构成概览</h3>
          <p>统计来自完整快照，打开后默认进入星云全景，也可切换逐层展开。</p>
        </div>
        <p className="graphs-snapshot-composition__total">
          <strong>{composition.nodeTypes.total.toLocaleString('zh-CN')}</strong> 个节点
          <span aria-hidden="true"> / </span>
          <strong>{composition.relationTypes.total.toLocaleString('zh-CN')}</strong> 条关系
        </p>
      </header>
      <div className="graphs-snapshot-composition__grid">
        <SnapshotDistributionPanel
          id="graphs-snapshot-node-types"
          title="节点类型"
          distribution={composition.nodeTypes}
          unit="个节点"
          colorMode="node"
          isItemInteractive={(item) => item.key === 'Field'}
          onItemClick={(item) => {
            if (item.key === 'Field') setIsFieldDirectoryOpen(true)
          }}
        />
        <SnapshotDistributionPanel
          id="graphs-snapshot-technologies"
          title={`技术栈 Top ${snapshotTechnologyLimit}`}
          distribution={composition.technologies}
          unit="个技能"
        />
        <SnapshotDistributionPanel
          id="graphs-snapshot-job-levels"
          title="岗位层级"
          distribution={composition.jobLevels}
          unit="个岗位"
        />
        <SnapshotDistributionPanel
          id="graphs-snapshot-relation-types"
          title="关系类型"
          distribution={composition.relationTypes}
          unit="条关系"
        />
      </div>
      {fields.length > 0 && (
        <details
          className="graphs-field-directory"
          open={isFieldDirectoryOpen}
          onToggle={(event) => setIsFieldDirectoryOpen(event.currentTarget.open)}
        >
          <summary>领域下钻 <span>{fields.length} 个领域</span></summary>
          <ul>
            {fields.map((field) => (
              <li key={field.code}>
                <button type="button" onClick={() => onOpenField?.(field.code)}>
                  <strong>{field.label}</strong>
                  <code>{field.code}</code>
                </button>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  )
}
