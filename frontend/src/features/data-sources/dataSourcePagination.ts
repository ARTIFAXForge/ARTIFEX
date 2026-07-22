type DataSourcePaginationProgress = {
  hasNext: boolean
  pageItemCount: number
  loadedCount: number
  total: number
}

export function shouldLoadNextDataSourcePage({
  hasNext,
  pageItemCount,
  loadedCount,
  total,
}: DataSourcePaginationProgress): boolean {
  if (!hasNext) {
    return false
  }

  if (pageItemCount === 0) {
    throw new Error('数据源分页响应未推进')
  }

  return loadedCount < total
}
