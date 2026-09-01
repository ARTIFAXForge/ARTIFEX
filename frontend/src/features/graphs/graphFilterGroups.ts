/**
 * 筛选坞的展示模型。
 *
 * 可选项、计数与摘要都在这里一次算完：旧实现把
 * `model.nodes.filter(...).length` 直接写在每个 checkbox 的 JSX 里，
 * 于是每渲染一次就重扫全部节点 × 全部选项。
 */

import {
  getGraphRelationLabel,
  graphNodeKindLabels,
  type GraphFilters,
  type GraphModel,
  type GraphNodeKind,
} from './graphModel'
import { jobLevelLabels, skillCategoryLabels } from './graphAxis'
import type { GraphFilterGroup } from '../../components/graph/ui'
import {
  graphJobLevelLabel,
  graphNodeKindLabel,
  graphRelationLabel,
  graphSkillCategoryLabel,
} from './graphI18n'

export type FilterDockModel = {
  groups: GraphFilterGroup[]
  available: {
    kinds: GraphNodeKind[]
    relTypes: string[]
    skillCategories: string[]
    jobLevels: string[]
  }
  hasCustomFilters: boolean
}

function toggleInSet<T>(values: ReadonlySet<T>, value: T): Set<T> {
  const next = new Set(values)
  if (next.has(value)) next.delete(value)
  else next.add(value)
  return next
}

function increment(counts: Map<string, number>, key: string | null): void {
  if (key === null) return
  counts.set(key, (counts.get(key) ?? 0) + 1)
}

function hasCustomFilters(
  filters: GraphFilters,
  kinds: GraphNodeKind[],
  relTypes: string[],
): boolean {
  return [
    filters.search.length > 0,
    filters.kinds.size !== kinds.length,
    filters.relTypes.size !== relTypes.length,
    filters.skillCategories.size > 0,
    filters.jobLevels.size > 0,
  ].some(Boolean)
}

export function buildFilterDockModel(
  model: GraphModel,
  filters: GraphFilters,
  onChange: (next: GraphFilters) => void,
  english = false,
): FilterDockModel {
  const kindCounts = new Map<string, number>()
  const skillCounts = new Map<string, number>()
  const levelCounts = new Map<string, number>()
  const relationCounts = new Map<string, number>()
  for (const node of model.nodes) {
    increment(kindCounts, node.kind)
    increment(skillCounts, node.skillCategory)
    increment(levelCounts, node.jobLevel)
  }
  for (const edge of model.edges) increment(relationCounts, edge.relType)

  const kinds = [...kindCounts.keys()] as GraphNodeKind[]
  const relTypes = [...relationCounts.keys()]
  const skillCategories = [...skillCounts.keys()].sort()
  const levelOrder = Object.keys(jobLevelLabels)
  const jobLevels = [...levelCounts.keys()].sort(
    (left, right) => levelOrder.indexOf(left) - levelOrder.indexOf(right),
  )

  const ratio = (selected: number, total: number): string => (
    selected === total ? (english ? 'All' : '全部') : `${selected}/${total}`
  )
  const optional = (selected: number): string => (
    selected === 0 ? (english ? 'All' : '全部') : `${selected} ${english ? 'selected' : '项'}`
  )

  const groups: GraphFilterGroup[] = [
    {
      key: 'kinds',
      title: english ? 'Node types' : '节点类型',
      summary: ratio(filters.kinds.size, kinds.length),
      help: null,
      selected: filters.kinds,
      onToggle: (value) => onChange({
        ...filters,
        kinds: toggleInSet(filters.kinds, value as GraphNodeKind),
      }),
      options: kinds.map((kind) => ({
        value: kind,
        label: english ? graphNodeKindLabel(kind, true) : graphNodeKindLabels[kind],
        count: kindCounts.get(kind) ?? 0,
        swatchClass:
          `graph-canvas__swatch graph-canvas__swatch--${kind.toLowerCase()}`,
      })),
    },
    {
      key: 'relations',
      title: english ? 'Relation types' : '关系类型',
      summary: ratio(filters.relTypes.size, relTypes.length),
      help: null,
      selected: filters.relTypes,
      onToggle: (value) => onChange({
        ...filters,
        relTypes: toggleInSet(filters.relTypes, value),
      }),
      options: relTypes.map((relType) => ({
        value: relType,
        label: english ? graphRelationLabel(relType, true) : getGraphRelationLabel(relType),
        count: relationCounts.get(relType) ?? 0,
        swatchClass: null,
      })),
    },
  ]

  if (skillCategories.length > 0) {
    groups.push({
      key: 'skills',
      title: english ? 'Technology' : '技术栈',
      summary: optional(filters.skillCategories.size),
      help: english ? 'No selection includes all technologies.' : '未勾选表示全部技术栈。',
      selected: filters.skillCategories,
      onToggle: (value) => onChange({
        ...filters,
        skillCategories: toggleInSet(filters.skillCategories, value),
      }),
      options: skillCategories.map((category) => ({
        value: category,
        label: graphSkillCategoryLabel(category, skillCategoryLabels[category] ?? category, english),
        count: skillCounts.get(category) ?? 0,
        swatchClass: null,
      })),
    })
  }

  if (jobLevels.length > 0) {
    groups.push({
      key: 'levels',
      title: english ? 'Job levels' : '岗位级别',
      summary: optional(filters.jobLevels.size),
      help: english ? 'No selection includes all job levels.' : '未勾选表示全部岗位级别。',
      selected: filters.jobLevels,
      onToggle: (value) => onChange({
        ...filters,
        jobLevels: toggleInSet(filters.jobLevels, value),
      }),
      options: jobLevels.map((level) => ({
        value: level,
        label: graphJobLevelLabel(level, jobLevelLabels[level] ?? level, english),
        count: levelCounts.get(level) ?? 0,
        swatchClass: null,
      })),
    })
  }

  return {
    groups,
    available: { kinds, relTypes, skillCategories, jobLevels },
    hasCustomFilters: hasCustomFilters(filters, kinds, relTypes),
  }
}
