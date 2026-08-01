import { useEffect, useState } from 'react'
import {
  ApiRequestError,
  formatApiRequestError,
} from '../../api/client'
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
    return formatApiRequestError(error)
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
  onManageImports,
}: DataSourcesPageProps) {
  const [sourceTypeFilter, setSourceTypeFilter] =
    useState<SourceType | ''>('')

  const [page, setPage] = useState(1)
  const [requestVersion, setRequestVersion] = useState(0)

  const [state, setState] = useState<DataSourcesState>({
    status: 'loading',
  })

  function handleCreated() {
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
      className="workspace-page data-sources-page"
      aria-labelledby="data-sources-heading"
    >
      <header className="workspace-page__header">
        <p>数据接入</p>
        <h2 id="data-sources-heading">数据源</h2>
        <p>
          先建立数据源，再从列表进入对应数据源的岗位导入管理。
        </p>
      </header>

      <div className="workspace-panel workspace-toolbar data-source-filter">
        <div className="workspace-toolbar__lead data-source-filter__intro">
          <div>
            <strong>筛选条件</strong>
            <small>按来源类型快速定位</small>
          </div>
        </div>
        <div className="workspace-toolbar__control">
          <label htmlFor="data-source-type-filter">
            数据源类型
          </label>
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
        </div>
      </div>

      {state.status === 'loading' && (
        <p>正在加载数据源……</p>
      )}

      {state.status === 'error' && (
        <div className="data-source-error">
          <p role="alert">
            无法加载数据源：{state.message}
          </p>

          <button
            type="button"
            onClick={() => {
              setState({ status: 'loading' })
              setRequestVersion(
                (currentVersion) => currentVersion + 1,
              )
            }}
          >
            重新加载
          </button>
        </div>
      )}

      {state.status === 'success' && (
        <>
          <CreateDataSourceForm
            onCreated={handleCreated}
          />

          {state.data.items.length === 0 ? (
            <div className="workspace-panel workspace-empty-state">
              <h3>当前类型下暂无数据源</h3>
              <p>调整筛选条件，或使用上方表单新增数据源。</p>
            </div>
          ) : (
            <>
              <div className="workspace-panel resource-table-panel">
                <div className="resource-table-panel__header">
                  <div>
                    <h3>数据源列表</h3>
                    <p>统一查看来源身份、状态和导入入口</p>
                  </div>
                  <span className="resource-table-panel__count">
                    共 {state.data.total} 个数据源
                  </span>
                </div>

                <div className="resource-table-shell">
                  <table className="resource-table data-source-table">
                    <thead>
                      <tr>
                        <th scope="col">数据源</th>
                        <th scope="col">类型</th>
                        <th scope="col">可信度</th>
                        <th scope="col">状态</th>
                        <th scope="col">来源地址</th>
                        <th scope="col">授权信息</th>
                        <th scope="col">操作</th>
                      </tr>
                    </thead>
                    <tbody>
                      {state.data.items.map((source) => (
                        <tr key={source.source_id}>
                          <td data-label="数据源">
                            <div className="resource-table__primary">
                              <strong>{source.name}</strong>
                              <code>{source.source_id}</code>
                              <span>
                                {source.description ?? '暂无描述'}
                              </span>
                            </div>
                          </td>
                          <td data-label="类型">
                            {sourceTypeLabels[source.source_type]}
                          </td>
                          <td data-label="可信度">
                            <span
                              className={
                                'trust-level-tag ' +
                                `trust-level-tag--${source.trust_level}`
                              }
                            >
                              {trustLevelLabels[source.trust_level]}
                            </span>
                          </td>
                          <td data-label="状态">
                            <span
                              className={
                                'data-source-status ' +
                                `data-source-status--${source.status}`
                              }
                            >
                              {statusLabels[source.status]}
                            </span>
                          </td>
                          <td data-label="来源地址">
                            {source.base_url ? (
                              <a
                                className="resource-table__link"
                                href={source.base_url}
                                target="_blank"
                                rel="noreferrer"
                              >
                                {source.base_url}
                                <span aria-hidden="true">↗</span>
                              </a>
                            ) : (
                              '—'
                            )}
                          </td>
                          <td data-label="授权信息">
                            {source.license ?? '—'}
                          </td>
                          <td data-label="操作">
                            <button
                              className="resource-table__action"
                              type="button"
                              disabled={source.status !== 'active'}
                              title={
                                source.status === 'active'
                                  ? '进入该数据源的导入管理'
                                  : '数据源已停用，无法创建导入任务'
                              }
                              onClick={() => {
                                onManageImports(source)
                              }}
                            >
                              {source.status === 'active'
                                ? '管理导入'
                                : '已停用'}
                              <span aria-hidden="true">›</span>
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}
          {state.data.total > 0 && (
            <nav
              className="data-source-pagination"
              aria-label="数据源分页"
            >
              <button
                type="button"
                disabled={page === 1}
                onClick={() => {
                  setPage((currentPage) =>
                    Math.max(1, currentPage - 1),
                  )
                }}
              >
                上一页
              </button>

              <span>第 {state.data.page} 页</span>

              <button
                type="button"
                disabled={!state.data.has_next}
                onClick={() => {
                  setPage(
                    (currentPage) => currentPage + 1,
                  )
                }}
              >
                下一页
              </button>
            </nav>
          )}
        </>
      )}
    </section>
  )
}
