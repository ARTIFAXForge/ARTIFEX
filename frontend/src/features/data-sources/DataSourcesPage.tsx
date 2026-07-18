import { useEffect, useState } from 'react'
import { ApiRequestError } from '../../api/client'
import { CreateDataSourceForm } from './CreateDataSourceForm'
import {
  getDataSources,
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

export function DataSourcesPage() {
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
    <section aria-labelledby="data-sources-heading">
      <header>
        <p>数据接入</p>
        <h2 id="data-sources-heading">数据源</h2>
        <p>管理用于岗位发现与能力演化分析的多源数据。</p>
      </header>

      <div className="data-source-filter">
        <label htmlFor="data-source-type-filter">
          按数据源类型筛选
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
            <p>当前类型下暂无数据源。</p>
          ) : (
            <>
              <p>共 {state.data.total} 个数据源</p>

              <ul>
                {state.data.items.map((source) => (
                  <li key={source.source_id}>
                    <article>
                      <h3>{source.name}</h3>

                      <p>
                        {source.description ?? '暂无描述'}
                      </p>

                      <p>
                        类型：
                        {sourceTypeLabels[source.source_type]}
                        {' · '}
                        可信度：
                        {trustLevelLabels[source.trust_level]}
                        {' · '}
                        状态：
                        {statusLabels[source.status]}
                      </p>

                      {source.base_url && (
                        <p>
                          来源地址：
                          <a
                            href={source.base_url}
                            target="_blank"
                            rel="noreferrer"
                          >
                            {source.base_url}
                          </a>
                        </p>
                      )}

                      {source.license && (
                        <p>
                          授权信息：{source.license}
                        </p>
                      )}
                    </article>
                  </li>
                ))}
              </ul>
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
