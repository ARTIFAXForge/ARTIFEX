import { useEffect, useState } from 'react'
import { Database } from 'lucide-react'
import { ApiRequestError } from '../../api/client'
import {
  ResourceEmpty,
  ResourceFeedback,
  ResourcePageHeader,
} from '../../components/workspace/ResourceWorkspace'
import { ImportsPage } from '../imports/ImportsPage'
import { getAllDataSources, type DataSource } from './api'

type SourceImportsRouteProps = {
  sourceId: string
  knownSource?: DataSource | null
  initialTaskId?: string
  /** Forwarded to ImportsPage; mirrors the server's data.manage guard. */
  canManage?: boolean
  onSourceResolved?: (source: DataSource) => void
  onBack: () => void
  onTaskSelected: (taskId: string) => void
  onTaskClosed: () => void
}

type SourceState =
  | { status: 'loading' }
  | { status: 'success'; source: DataSource }
  | { status: 'not-found' }
  | { status: 'error'; message: string }

export function SourceImportsRoute({
  sourceId,
  knownSource,
  initialTaskId,
  canManage = true,
  onSourceResolved,
  onBack,
  onTaskSelected,
  onTaskClosed,
}: SourceImportsRouteProps) {
  const [state, setState] = useState<SourceState>(() =>
    knownSource?.source_id === sourceId
      ? { status: 'success', source: knownSource }
      : { status: 'loading' },
  )

  useEffect(() => {
    if (knownSource?.source_id === sourceId) {
      return
    }

    const controller = new AbortController()
    void getAllDataSources(controller.signal)
      .then((sources) => {
        if (controller.signal.aborted) return
        const source = sources.find((item) => item.source_id === sourceId)
        if (source) onSourceResolved?.(source)
        setState(source ? { status: 'success', source } : { status: 'not-found' })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setState({
          status: 'error',
          message:
            error instanceof ApiRequestError
              ? `${error.message}（${error.code}）`
              : '无法连接数据源服务',
        })
      })

    return () => controller.abort()
  }, [knownSource, onSourceResolved, sourceId])

  const renderedState: SourceState =
    knownSource?.source_id === sourceId
      ? { status: 'success', source: knownSource }
      : state.status === 'success' && state.source.source_id !== sourceId
        ? { status: 'loading' }
        : state

  if (renderedState.status === 'loading') {
    return (
      <section className="rw-page" aria-labelledby="source-import-route-title">
        <ResourcePageHeader
          icon={Database}
          headingId="source-import-route-title"
          eyebrow="数据源 / 导入"
          title="正在恢复数据源"
          description="正在核对数据源目录并恢复对应的导入上下文。"
        />
        <ResourceFeedback tone="loading">正在读取数据源信息……</ResourceFeedback>
      </section>
    )
  }

  if (renderedState.status === 'not-found') {
    return (
      <section className="rw-page" aria-labelledby="source-import-route-title">
        <ResourcePageHeader
          icon={Database}
          headingId="source-import-route-title"
          eyebrow="数据源 / 导入"
          title="数据源不可用"
          description="当前地址没有对应到可管理的数据源。"
        />
        <ResourceEmpty
          title="未找到该数据源"
          description={`${sourceId} 不在当前数据源目录中，可能已被移除或地址已经失效。`}
          action={<button className="rw-button rw-button--primary" type="button" onClick={onBack}>返回数据源目录</button>}
        />
      </section>
    )
  }

  if (renderedState.status === 'error') {
    return (
      <section className="rw-page" aria-labelledby="source-import-route-title">
        <ResourcePageHeader
          icon={Database}
          headingId="source-import-route-title"
          eyebrow="数据源 / 导入"
          title="无法恢复数据源"
          description="数据源上下文加载失败，当前不会展示未经确认的导入数据。"
        />
        <ResourceFeedback
          tone="error"
          title="数据源服务返回异常"
          action={<button className="rw-button rw-button--secondary" type="button" onClick={onBack}>返回数据源目录</button>}
        >
          {renderedState.message}
        </ResourceFeedback>
      </section>
    )
  }

  return (
    <ImportsPage
      source={renderedState.source}
      initialTaskId={initialTaskId}
      canManage={canManage}
      onBackToDataSources={onBack}
      onTaskSelected={onTaskSelected}
      onTaskClosed={onTaskClosed}
    />
  )
}
