import { useEffect, useRef, useState, type FormEvent } from 'react'

import { getJobs, type JobSummary } from '../jobs/api'

export type JobDirectState =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'success'; items: JobSummary[] }
  | { status: 'invalid'; message: string }
  | { status: 'error'; error: unknown }

export function useJobDirect(onOpenJob?: (jobId: string) => void) {
  const [isOpen, setIsOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [state, setState] = useState<JobDirectState>({ status: 'idle' })
  const inputRef = useRef<HTMLInputElement>(null)
  const controllerRef = useRef<AbortController | null>(null)

  useEffect(() => () => controllerRef.current?.abort(), [])

  function close() {
    controllerRef.current?.abort()
    setIsOpen(false)
  }
  function open() {
    setState({ status: 'idle' })
    setIsOpen(true)
  }
  function navigateToJob(jobId: string) {
    const normalizedJobId = jobId.trim()
    if (!normalizedJobId) {
      setState({ status: 'invalid', message: '请选择岗位' })
      return
    }
    close()
    onOpenJob?.(normalizedJobId)
  }
  function changeQuery(value: string) {
    setQuery(value)
    if (state.status === 'error' || state.status === 'invalid') {
      setState({ status: 'idle' })
    }
  }
  async function runSearch() {
    const keyword = query.trim()
    if (!keyword) {
      setState({ status: 'invalid', message: '请输入岗位名称' })
      return
    }
    controllerRef.current?.abort()
    const controller = new AbortController()
    controllerRef.current = controller
    setState({ status: 'loading' })
    try {
      const page = await getJobs({
        page: 1,
        pageSize: 20,
        keyword,
        signal: controller.signal,
      })
      if (!controller.signal.aborted) setState({ status: 'success', items: page.items })
    } catch (error: unknown) {
      if (!controller.signal.aborted) setState({ status: 'error', error })
    }
  }
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    await runSearch()
  }

  return {
    changeQuery,
    close,
    inputRef,
    isOpen,
    navigateToJob,
    open,
    query,
    runSearch,
    state,
    submit,
  }
}

export type JobDirectController = ReturnType<typeof useJobDirect>
