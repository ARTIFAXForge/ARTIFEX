export type JobsQueryOptions = {
  page?: number | undefined
  pageSize?: number | undefined
  keyword?: string | undefined
  field?: string | undefined
  level?: string | undefined
  status?: string | undefined
}

export function buildJobsPath(options: JobsQueryOptions = {}): string {
  const query = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 20),
  })

  if (options.keyword) query.set('keyword', options.keyword)
  if (options.field) query.set('field', options.field)
  if (options.level) query.set('level', options.level)
  if (options.status) query.set('status', options.status)

  return `/jobs?${query.toString()}`
}
