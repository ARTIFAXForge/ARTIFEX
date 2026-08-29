/**
 * 检查器展示模型的类型面。
 *
 * 计数刻意基于完整模型而不是筛选后的视图，这样临时的可视化筛选不会改变
 * 一个节点的语义摘要。
 */

import type { GraphNodeKind, JsonValue } from './graphTypes.ts'

export type GraphNodeDetailEntry = {
  /** 稳定的展示键；中文标签有意与它分开存放在 strings.zh.ts。 */
  key: string
  label: string
  value: string
  /** 展示串背后的原始值，链接与测试用它。 */
  rawValue: JsonValue | null
}

type GraphNodeDetailBase = {
  kind: GraphNodeKind
  title: string
  entries: GraphNodeDetailEntry[]
}

export type JobGraphNodeDetail = GraphNodeDetailBase & {
  kind: 'Job'
  name: string
  jobId: string | null
  jobNumber: string | null
  fieldName: string | null
  fieldCode: string | null
  level: string | null
  confidence: number | null
  requiredSkillCount: number
  preferredSkillCount: number
  jobHref: string | null
}

export type SkillGraphNodeDetail = GraphNodeDetailBase & {
  kind: 'Skill'
  name: string
  skillId: string | null
  category: string | null
  jobCount: number
  evidenceCount: number
}

export type FieldGraphNodeDetail = GraphNodeDetailBase & {
  kind: 'Field'
  name: string
  fieldCode: string | null
  jobCount: number
  fieldHref: string | null
}

export type EvidenceGraphNodeDetail = GraphNodeDetailBase & {
  kind: 'Evidence'
  evidenceId: string | null
  /** 原始 `text_span`，不带画布标签的截断。 */
  text: string
  sourceName: string | null
  sourceId: string | null
}

export type OtherGraphNodeDetail = GraphNodeDetailBase & {
  kind: 'Source' | 'Unknown'
}

/** 内联图谱检查器使用的、按类型区分的展示就绪表示。 */
export type GraphNodeDetail =
  | JobGraphNodeDetail
  | SkillGraphNodeDetail
  | FieldGraphNodeDetail
  | EvidenceGraphNodeDetail
  | OtherGraphNodeDetail
