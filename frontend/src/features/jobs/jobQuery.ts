export type JobQueryOptions = {
  page?: number
  pageSize?: number
  keyword?: string
  level?: string
  status?: string
}

export function buildJobsQuery(
  options: JobQueryOptions = {},
): string {
  const query = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 20),
  })
  const keyword = options.keyword?.trim()

  if (keyword) {
    query.set('keyword', keyword)
  }

  if (options.level) {
    query.set('level', options.level)
  }

  if (options.status) {
    query.set('status', options.status)
  }

  return query.toString()
}

export function getJobPath(jobId: string): string {
  return `/jobs/${encodeURIComponent(jobId)}`
}
