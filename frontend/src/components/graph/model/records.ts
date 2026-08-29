/**
 * 读取图谱节点/边属性袋的**唯一**一组原语。
 *
 * 此前同一件事有三套实现：GraphExplorer.tsx 的 readRecordString、
 * graphExplorerLogic.ts 的 readString、GraphsPage.tsx 的 getRecordValue，
 * trim 与「数字算不算值」的语义各不相同。这里统一为：
 *   - readString  只认字符串，去空白后返回；空白串视为缺失。
 *   - readScalarText 额外接受 number/boolean（服务端把 job_id 发成数字是真实情况）。
 *   - readNumber  接受数字，也接受可解析为有限数的数字串。
 *   - readStringList 去重、去空白、丢弃非字符串项。
 *
 * resolveNodeIdentifier 是本文件存在的主要理由，见其自身注释。
 */

import type { GraphNodeKind, JsonObject, JsonValue } from './graphTypes.ts'

function readValue(
  record: JsonObject | null | undefined,
  key: string,
): JsonValue | undefined {
  return record?.[key]
}

/** 按 keys 顺序取第一个非空白字符串，返回去空白后的值。 */
export function readString(
  record: JsonObject | null | undefined,
  keys: readonly string[],
): string | null {
  for (const key of keys) {
    const value = readValue(record, key)
    if (typeof value === 'string' && value.trim()) return value.trim()
  }
  return null
}

/**
 * 与 readString 相同，但把 number/boolean 也当作有值的标量。
 * 标识类字段用它：Neo4j 的整型 id 经 JSON 传过来就是 number。
 */
export function readScalarText(
  record: JsonObject | null | undefined,
  keys: readonly string[],
): string | null {
  for (const key of keys) {
    const value = readValue(record, key)
    if (typeof value === 'string' && value.trim()) return value.trim()
    if (typeof value === 'number' && Number.isFinite(value)) return String(value)
    if (typeof value === 'boolean') return String(value)
  }
  return null
}

/** 数字串也接受：投影层偶尔把 confidence 发成字符串。 */
export function readNumber(
  record: JsonObject | null | undefined,
  keys: readonly string[],
): number | null {
  for (const key of keys) {
    const value = readValue(record, key)
    if (typeof value === 'number' && Number.isFinite(value)) return value
    if (typeof value === 'string' && value.trim()) {
      const parsed = Number(value)
      if (Number.isFinite(parsed)) return parsed
    }
  }
  return null
}

/** 非负整数计数；拿到负数或非数字时返回 null 而不是硬凑一个 0。 */
export function readCount(
  record: JsonObject | null | undefined,
  keys: readonly string[],
): number | null {
  const value = readNumber(record, keys)
  return value === null || value < 0 ? null : Math.floor(value)
}

/** 合并 keys 下的所有字符串数组项，去空白后去重；顺序按首次出现。 */
export function readStringList(
  record: JsonObject | null | undefined,
  keys: readonly string[],
): string[] {
  const values = new Set<string>()
  for (const key of keys) {
    const value = readValue(record, key)
    if (!Array.isArray(value)) continue
    for (const item of value) {
      if (typeof item === 'string' && item.trim()) values.add(item.trim())
    }
  }
  return [...values]
}

/**
 * 每类节点的业务标识键序。按类型分派而不是用一张全局键表，是这个模块的要点：
 * 全局键表以 'job_id' 打头、'code' 排第 5，于是一个带 job_id 属性的 Field 节点
 * 会被解析成岗位 ID；下钻回调随后按 node.kind === 'Field' 调用 onOpenField，
 * 把岗位 ID 当成领域代码路由出去。带 kind 的分派让这种串台不可能发生。
 */
export const nodeIdentifierKeysByKind: Record<GraphNodeKind, readonly string[]> = {
  Job: ['job_id', 'id'],
  Field: ['code', 'field_code'],
  Skill: ['skill_id', 'id'],
  Evidence: ['evidence_id', 'id'],
  Source: ['source_id', 'id'],
  Unknown: ['id'],
}

/** resolveNodeIdentifier 只需要类型与属性袋，因此视图节点和快照节点都能用。 */
export type IdentifiableGraphNode = {
  kind: GraphNodeKind
  properties: JsonObject
}

/**
 * 取节点的业务标识（岗位 ID、领域代码……），取不到时返回 null。
 *
 * 这是全仓唯一的节点标识提取入口：下钻路由、详情链接和快照拼装必须一致，
 * 否则同一个节点会按不同路径解析出不同 identifier 并路由到不同页面。
 */
export function resolveNodeIdentifier(
  node: IdentifiableGraphNode,
): string | null {
  return readScalarText(node.properties, nodeIdentifierKeysByKind[node.kind])
}
