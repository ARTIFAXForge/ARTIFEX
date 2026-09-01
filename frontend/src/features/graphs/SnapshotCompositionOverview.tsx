import { useMemo, useState } from 'react'

import {
  buildSnapshotComposition,
  snapshotTechnologyLimit,
  type SnapshotDistribution,
  type SnapshotDistributionItem,
} from './graphAxis'
import type { GraphSnapshotExport, JsonValue } from './types'
import { useUiLanguage } from '../../i18n/uiLanguage'
import {
  graphJobLevelLabel,
  graphNodeKindLabel,
  graphRelationLabel,
  graphSkillCategoryLabel,
} from './graphI18n'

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
  labelKind: 'node' | 'skill' | 'level' | 'relation'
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

function distributionItemLabel(
  item: SnapshotDistributionItem,
  labelKind: DistributionPanelProps['labelKind'],
  english: boolean,
): string {
  if (labelKind === 'node') {
    return graphNodeKindLabel(
      item.key as Parameters<typeof graphNodeKindLabel>[0],
      english,
    )
  }
  if (labelKind === 'skill') {
    return graphSkillCategoryLabel(item.key, item.label, english)
  }
  if (labelKind === 'level') {
    return graphJobLevelLabel(item.key, item.label, english)
  }
  return graphRelationLabel(item.key, english)
}

function DistributionLegend({
  colorMode,
  distribution,
  isItemInteractive,
  labelKind,
  onItemClick,
}: Pick<
  DistributionPanelProps,
  'colorMode' | 'distribution' | 'isItemInteractive' | 'labelKind' | 'onItemClick'
>) {
  const { english, locale, text } = useUiLanguage()
  const labelFor = (item: SnapshotDistributionItem) => (
    distributionItemLabel(item, labelKind, english)
  )
  if (distribution.items.length === 0) {
    return <p className="graph-section-empty">{text('当前快照暂无可统计数据。', 'This snapshot has no data to summarize.')}</p>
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
            <button type="button" title={labelFor(item)} onClick={() => onItemClick(item)}>
              {labelFor(item)}
            </button>
          ) : (
            <span title={labelFor(item)}>{labelFor(item)}</span>
          )}
          <strong>{item.count.toLocaleString(locale)}</strong>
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
  labelKind,
  onItemClick,
  isItemInteractive,
}: DistributionPanelProps) {
  const { english, locale, text } = useUiLanguage()
  const accessibleDistribution = distribution.items.length > 0
    ? distribution.items
      .map((item) => `${distributionItemLabel(item, labelKind, english)} ${item.count}`)
      .join(text('，', ', '))
    : text(`当前快照没有${title}数据`, `This snapshot has no ${title.toLowerCase()} data`)

  return (
    <section className="graphs-snapshot-distribution" aria-labelledby={id}>
      <header>
        <h4 id={id}>{title}</h4>
        <span>
          {text('共', 'Total')} <strong>{distribution.total.toLocaleString(locale)}</strong> {unit}{text('，', ', ')}
          {distribution.distinctCount} {text('类', 'types')}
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
        labelKind={labelKind}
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
  const { locale, text } = useUiLanguage()
  const [isFieldDirectoryOpen, setIsFieldDirectoryOpen] = useState(false)
  const composition = useMemo(() => buildSnapshotComposition(snapshot), [snapshot])
  const fields = useMemo(() => getSnapshotFields(snapshot), [snapshot])

  return (
    <section className="graphs-snapshot-composition" aria-labelledby="graphs-snapshot-composition-title">
      <header className="graphs-snapshot-composition__heading">
        <div>
          <h3 id="graphs-snapshot-composition-title">{text('构成概览', 'Composition overview')}</h3>
          <p>{text('统计来自完整快照，打开后默认进入星云全景，也可切换逐层展开。', 'Statistics cover the complete snapshot. Open it in the panorama or switch to progressive disclosure.')}</p>
        </div>
        <p className="graphs-snapshot-composition__total">
          <strong>{composition.nodeTypes.total.toLocaleString(locale)}</strong> {text('个节点', 'nodes')}
          <span aria-hidden="true"> / </span>
          <strong>{composition.relationTypes.total.toLocaleString(locale)}</strong> {text('条关系', 'relations')}
        </p>
      </header>
      <div className="graphs-snapshot-composition__grid">
        <SnapshotDistributionPanel
          id="graphs-snapshot-node-types"
          title={text('节点类型', 'Node types')}
          distribution={composition.nodeTypes}
          unit={text('个节点', 'nodes')}
          colorMode="node"
          labelKind="node"
          isItemInteractive={(item) => item.key === 'Field'}
          onItemClick={(item) => {
            if (item.key === 'Field') setIsFieldDirectoryOpen(true)
          }}
        />
        <SnapshotDistributionPanel
          id="graphs-snapshot-technologies"
          title={text(`技术栈 Top ${snapshotTechnologyLimit}`, `Top ${snapshotTechnologyLimit} technologies`)}
          distribution={composition.technologies}
          unit={text('个技能', 'skills')}
          labelKind="skill"
        />
        <SnapshotDistributionPanel
          id="graphs-snapshot-job-levels"
          title={text('岗位层级', 'Job levels')}
          distribution={composition.jobLevels}
          unit={text('个岗位', 'jobs')}
          labelKind="level"
        />
        <SnapshotDistributionPanel
          id="graphs-snapshot-relation-types"
          title={text('关系类型', 'Relation types')}
          distribution={composition.relationTypes}
          unit={text('条关系', 'relations')}
          labelKind="relation"
        />
      </div>
      {fields.length > 0 && (
        <details
          className="graphs-field-directory"
          open={isFieldDirectoryOpen}
          onToggle={(event) => setIsFieldDirectoryOpen(event.currentTarget.open)}
        >
          <summary>{text('领域下钻', 'Explore fields')} <span>{fields.length} {text('个领域', 'fields')}</span></summary>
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
