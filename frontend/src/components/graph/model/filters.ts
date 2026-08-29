/**
 * 视图筛选：纯函数，输入输出都是 GraphModel，不持有任何界面状态。
 */

import type { GraphFilters, GraphModel } from './graphTypes.ts'

export function emptyGraphFilters(model: GraphModel): GraphFilters {
  return {
    kinds: new Set(model.nodes.map((node) => node.kind)),
    relTypes: new Set(model.edges.map((edge) => edge.relType)),
    skillCategories: new Set(),
    jobLevels: new Set(),
    search: '',
  }
}

/**
 * 过滤按「先筛节点、再保留两端都在的边」执行。技术栈与级别是各自类型内的
 * 附加约束：勾选技术栈只影响 Skill，勾选级别只影响 Job，不会连带隐藏其他类型。
 */
export function applyGraphFilters(
  model: GraphModel,
  filters: GraphFilters,
): GraphModel {
  const search = filters.search.trim().toLowerCase()
  const nodes = model.nodes.filter((node) => {
    if (!filters.kinds.has(node.kind)) return false
    if (
      node.kind === 'Skill'
      && filters.skillCategories.size > 0
      && !(node.skillCategory && filters.skillCategories.has(node.skillCategory))
    ) return false
    if (
      node.kind === 'Job'
      && filters.jobLevels.size > 0
      && !(node.jobLevel && filters.jobLevels.has(node.jobLevel))
    ) return false
    if (search && !node.searchText.includes(search)) return false
    return true
  })

  const visible = new Set(nodes.map((node) => node.id))
  const edges = model.edges.filter((edge) => (
    filters.relTypes.has(edge.relType)
    && visible.has(edge.source)
    && visible.has(edge.target)
  ))

  return { nodes, edges, danglingEdgeCount: model.danglingEdgeCount }
}
