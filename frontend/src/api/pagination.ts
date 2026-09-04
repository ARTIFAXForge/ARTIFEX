export type NumberedPage<T> = {
  items: readonly T[]
  page: number
  has_next: boolean
}

export type CollectPaginatedItemsOptions<T> = {
  loadPage: (page: number, signal: AbortSignal) => Promise<NumberedPage<T>>
  signal: AbortSignal
  pageSize?: number
  maxPages?: number
}

/**
 * Load a conventional numbered API collection without silently accepting a
 * truncated or non-advancing response.
 */
export async function collectPaginatedItems<T>({
  loadPage,
  signal,
  maxPages = 1_000,
}: CollectPaginatedItemsOptions<T>): Promise<T[]> {
  const items: T[] = []
  let requestedPage = 1

  while (requestedPage <= maxPages) {
    signal.throwIfAborted()
    const page = await loadPage(requestedPage, signal)
    signal.throwIfAborted()

    if (page.page !== requestedPage) {
      throw new Error(`分页响应未推进：请求第 ${requestedPage} 页，返回第 ${page.page} 页`)
    }

    items.push(...page.items)
    if (!page.has_next) return items
    if (page.items.length === 0) {
      throw new Error(`分页响应未推进：第 ${requestedPage} 页为空但仍声明有下一页`)
    }

    requestedPage += 1
  }

  throw new Error(`分页超过安全上限 ${maxPages} 页`)
}
