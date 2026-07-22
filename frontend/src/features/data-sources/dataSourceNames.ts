import type { DataSource } from './api'

export type NamedDataSource = Pick<DataSource, 'source_id' | 'name'>

export function buildDataSourceNameMap(
  sources: readonly NamedDataSource[],
): ReadonlyMap<string, string> {
  return new Map(
    sources.map((source) => [source.source_id, source.name]),
  )
}

export function resolveDataSourceName(
  sourceNames: ReadonlyMap<string, string>,
  sourceId: string,
): string | null {
  return sourceNames.get(sourceId) ?? null
}
