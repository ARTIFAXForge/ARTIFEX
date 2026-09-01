import { useEffect, useState } from 'react'
import { Database } from 'lucide-react'
import { ApiRequestError } from '../../api/client'
import {
  ResourceEmpty,
  ResourceFeedback,
  ResourcePageHeader,
} from '../../components/workspace/ResourceWorkspace'
import { useUiLanguage } from '../../i18n/uiLanguage'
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
  const { text } = useUiLanguage()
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
              ? error.message
              : text('无法连接数据源服务', 'Could not connect to the data source service'),
        })
      })

    return () => controller.abort()
  }, [knownSource, onSourceResolved, sourceId, text])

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
          eyebrow={text('数据源 / 导入', 'Data sources / Imports')}
          title={text('正在恢复数据源', 'Restoring data source')}
        />
        <ResourceFeedback tone="loading">{text('正在读取数据源信息……', 'Loading data source information…')}</ResourceFeedback>
      </section>
    )
  }

  if (renderedState.status === 'not-found') {
    return (
      <section className="rw-page" aria-labelledby="source-import-route-title">
        <ResourcePageHeader
          icon={Database}
          headingId="source-import-route-title"
          eyebrow={text('数据源 / 导入', 'Data sources / Imports')}
          title={text('数据源不可用', 'Data source unavailable')}
        />
        <ResourceEmpty
          title={text('未找到该数据源', 'Data source not found')}
          description={text('该数据源可能已被移除，或访问地址已经失效。', 'This data source may have been removed or the address is no longer valid.')}
          action={<button className="rw-button rw-button--primary" type="button" onClick={onBack}>{text('返回数据源目录', 'Back to data sources')}</button>}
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
          eyebrow={text('数据源 / 导入', 'Data sources / Imports')}
          title={text('无法恢复数据源', 'Could not restore data source')}
        />
        <ResourceFeedback
          tone="error"
          title={text('数据源服务返回异常', 'Data source service error')}
          action={<button className="rw-button rw-button--secondary" type="button" onClick={onBack}>{text('返回数据源目录', 'Back to data sources')}</button>}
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
