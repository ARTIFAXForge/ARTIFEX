import { useEffect, useState } from 'react'
import {
  ArrowUpRight,
  Database,
  Plus,
  RefreshCw,
} from 'lucide-react'
import { ApiRequestError } from '../../api/client'
import {
  ResourceDrawer,
  ResourceEmpty,
  ResourceFeedback,
  ResourcePageHeader,
  ResourcePagination,
} from '../../components/workspace/ResourceWorkspace'
import { CreateDataSourceForm } from './CreateDataSourceForm'
import {
  getDataSources,
  type DataSource,
  type DataSourcePage,
  type SourceType,
  type TrustLevel,
} from './api'

const sourceTypeLabels: Record<SourceType, string> = {
  job_board: '招聘网站',
  company_site: '企业官网',
  public_dataset: '公开数据集',
  industry_report: '行业报告',
  technical_community: '技术社区',
  manual: '人工录入',
  resume_sample: '简历样本',
}

const sourceTypeOrder: SourceType[] = [
  'job_board',
  'company_site',
  'public_dataset',
  'industry_report',
  'technical_community',
  'manual',
  'resume_sample',
]

const trustLevelLabels: Record<TrustLevel, string> = {
  low: '低',
  medium: '中',
  high: '高',
}

const statusLabels: Record<'active' | 'inactive', string> = {
  active: '启用',
  inactive: '停用',
}

type DataSourcesState =
  | { status: 'loading' }
  | { status: 'success'; data: DataSourcePage }
  | { status: 'error'; message: string }

type DataSourcesPageProps = {
  /** Mirrors the server's data.manage guard on POST /data-sources. */
  canManage?: boolean
  onManageImports: (source: DataSource) => void
}

function getErrorMessage(error: unknown): string {
  if (
    error instanceof ApiRequestError &&
    error.code === 'INVALID_RESPONSE'
  ) {
    return '数据服务暂不可用，请确认后端服务已启动'
  }

  if (error instanceof ApiRequestError) {
    return `${error.message}（${error.code}）`
  }

  if (error instanceof TypeError) {
    return '无法连接数据服务，请确认后端服务已启动'
  }

  if (error instanceof Error) {
    return error.message
  }

  return '发生未知错误'
}

export function DataSourcesPage({
  canManage = true,
  onManageImports,
}: DataSourcesPageProps) {
  const [sourceTypeFilter, setSourceTypeFilter] =
    useState<SourceType | ''>('')

  const [page, setPage] = useState(1)
  const [requestVersion, setRequestVersion] = useState(0)
  const [isCreateOpen, setIsCreateOpen] = useState(false)
  const [feedback, setFeedback] = useState<string | null>(null)

  const [state, setState] = useState<DataSourcesState>({
    status: 'loading',
  })

  function handleCreated(dataSource: DataSource) {
    setIsCreateOpen(false)
    setFeedback(`数据源“${dataSource.name}”已登记，可继续进入导入管理。`)
    setPage(1)
    setRequestVersion(
      (currentVersion) => currentVersion + 1,
    )
  }

  useEffect(() => {
    const controller = new AbortController()

    void getDataSources({
      page,
      sourceType: sourceTypeFilter || undefined,
      signal: controller.signal,
    })
      .then((data) => {
        setState({
          status: 'success',
          data,
        })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) {
          return
        }

        setState({
          status: 'error',
          message: getErrorMessage(error),
        })
      })

    return () => {
      controller.abort()
    }
  }, [page, requestVersion, sourceTypeFilter])

  return (
    <section
      className="resource-page data-sources-page"
      aria-labelledby="data-sources-heading"
    >
      <ResourcePageHeader
        icon={Database}
        headingId="data-sources-heading"
        eyebrow="Data registry"
        title="数据源"
        description="把来源身份、可信度与授权信息收进同一目录，再从具体来源启动岗位导入。"
        actions={
          canManage ? (
            <button
              className="rw-button rw-button--primary"
              type="button"
              onClick={() => {
                setFeedback(null)
                setIsCreateOpen(true)
              }}
            >
              <Plus size={16} aria-hidden="true" />
              登记数据源
            </button>
          ) : undefined
        }
      />

      {feedback && (
        <ResourceFeedback
          tone="success"
          title="登记完成"
          action={
            <button
              className="rw-button rw-button--quiet"
              type="button"
              onClick={() => setFeedback(null)}
            >
              关闭
            </button>
          }
        >
          {feedback}
        </ResourceFeedback>
      )}

      {state.status === 'loading' && (
        <ResourceFeedback tone="loading">正在读取数据源目录……</ResourceFeedback>
      )}

      {state.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title="数据源目录不可用"
          action={
            <button
              className="rw-button"
              type="button"
              onClick={() => {
                setState({ status: 'loading' })
                setRequestVersion((currentVersion) => currentVersion + 1)
              }}
            >
              <RefreshCw size={15} aria-hidden="true" />
              重新加载
            </button>
          }
        >
          {state.message}
        </ResourceFeedback>
      )}

      {state.status === 'success' && (
        <>
          {state.data.items.length === 0 ? (
            <ResourceEmpty
              title="当前视图没有数据源"
              description={canManage ? '调整来源类型，或登记一个新的真实来源。' : '调整来源类型后重试。'}
              action={
                canManage ? (
                  <button
                    className="rw-button rw-button--primary"
                    type="button"
                    onClick={() => setIsCreateOpen(true)}
                  >
                    <Plus size={16} aria-hidden="true" />
                    登记数据源
                  </button>
                ) : undefined
              }
            />
          ) : (
            <div className="rw-collection rw-directory">
              <div className="rw-collection__titlebar">
                <div>
                  <h2>已登记来源</h2>
                  <p>每一行都是可追踪的导入边界</p>
                </div>
                <div className="rw-directory__tools">
                  <label className="rw-control rw-control--inline" htmlFor="data-source-type-filter">
                    <span>来源类型</span>
                    <select
                      id="data-source-type-filter"
                      value={sourceTypeFilter}
                      onChange={(event) => {
                        setPage(1)
                        setSourceTypeFilter(
                          event.target.value as SourceType | '',
                        )
                      }}
                    >
                      <option value="">全部类型</option>

                      {sourceTypeOrder.map((sourceType) => (
                        <option key={sourceType} value={sourceType}>
                          {sourceTypeLabels[sourceType]}
                        </option>
                      ))}
                    </select>
                  </label>
                  <span className="rw-count">{state.data.total} 个来源</span>
                </div>
              </div>
              <div className="rw-directory__head" aria-hidden="true">
                <span>来源</span><span>类型</span><span>可信度</span>
                <span>状态</span><span>地址 / 授权</span><span>下一步</span>
              </div>
              {state.data.items.map((source) => (
                <article className="rw-source-row" key={source.source_id}>
                  <div className="rw-source-row__identity">
                    <strong>{source.name}</strong>
                    <code>{source.source_id}</code>
                    <p>{source.description ?? '尚未补充来源说明'}</p>
                  </div>
                  <span>{sourceTypeLabels[source.source_type]}</span>
                  <span className={`rw-pill rw-pill--${source.trust_level}`}>
                    {trustLevelLabels[source.trust_level]}可信
                  </span>
                  <span className={`rw-pill rw-pill--${source.status}`}>
                    {statusLabels[source.status]}
                  </span>
                  <div>
                    {source.base_url ? (
                      <a
                        className="rw-source-row__link"
                        href={source.base_url}
                        target="_blank"
                        rel="noreferrer"
                        title={source.base_url}
                      >
                        {source.base_url} <ArrowUpRight size={12} aria-hidden="true" />
                      </a>
                    ) : (
                      <span>无外部地址</span>
                    )}
                    <small>{source.license ?? '授权信息未填写'}</small>
                  </div>
                  <button
                    className="rw-button"
                    type="button"
                    disabled={source.status !== 'active'}
                    title={
                      source.status === 'active'
                        ? '进入该数据源的导入管理'
                        : '数据源已停用，无法创建导入任务'
                    }
                    onClick={() => onManageImports(source)}
                  >
                    {source.status === 'active' ? '进入导入' : '已停用'}
                  </button>
                </article>
              ))}
            </div>
          )}
          {state.data.total > 0 && (
            <ResourcePagination
              page={state.data.page}
              total={state.data.total}
              hasNext={state.data.has_next}
              label="数据源分页"
              onPrevious={() => setPage((currentPage) => Math.max(1, currentPage - 1))}
              onNext={() => setPage((currentPage) => currentPage + 1)}
            />
          )}
        </>
      )}

      {isCreateOpen && (
        <ResourceDrawer
          eyebrow="New source"
          title="登记数据源"
          description="只保存真实来源信息；创建后即可作为岗位导入的父级资源。"
          onClose={() => setIsCreateOpen(false)}
        >
          <CreateDataSourceForm onCreated={handleCreated} />
        </ResourceDrawer>
      )}
    </section>
  )
}
