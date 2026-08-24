import {
  useState,
  type FormEvent,
} from 'react'
import { ApiRequestError } from '../../api/client'
import {
  createDataSource,
  type DataSource,
  type EndpointType,
  type FetchMode,
  type SourceType,
  type TrustLevel,
} from './api'

type CreateDataSourceFormProps = {
  onCreated: (dataSource: DataSource) => void
}

type SubmitState =
  | 'idle'
  | 'submitting'
  | 'success'
  | 'error'

const sourceTypeOptions = [
  { value: 'job_board', label: '招聘网站' },
  { value: 'company_site', label: '企业官网' },
  { value: 'public_dataset', label: '公开数据集' },
  { value: 'industry_report', label: '行业报告' },
  { value: 'technical_community', label: '技术社区' },
  { value: 'manual', label: '人工录入' },
  { value: 'resume_sample', label: '简历样本' },
] satisfies Array<{
  value: SourceType
  label: string
}>

const trustLevelOptions = [
  { value: 'low', label: '低' },
  { value: 'medium', label: '中' },
  { value: 'high', label: '高' },
] satisfies Array<{
  value: TrustLevel
  label: string
}>

const endpointTypeOptions = [
  { value: 'auto', label: '自动识别' },
  { value: 'listing', label: '岗位列表' },
  { value: 'search', label: '岗位搜索' },
  { value: 'sitemap', label: '站点地图' },
  { value: 'api', label: '公开 API' },
  { value: 'rss', label: 'RSS' },
  { value: 'detail_seed', label: '岗位详情入口' },
] satisfies Array<{
  value: EndpointType
  label: string
}>

const fetchModeOptions = [
  { value: 'auto', label: '自动选择' },
  { value: 'http', label: 'HTTP 优先' },
  { value: 'browser', label: '浏览器优先' },
] satisfies Array<{
  value: FetchMode
  label: string
}>

const crawlIntervalOptions = [
  { value: 3600, label: '每小时' },
  { value: 21600, label: '每 6 小时' },
  { value: 86400, label: '每天' },
] as const

function getErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    return `${error.message}（${error.code}）`
  }

  if (error instanceof Error) {
    return error.message
  }

  return '创建数据源失败'
}

export function CreateDataSourceForm({
  onCreated,
}: CreateDataSourceFormProps) {
  const [name, setName] = useState('')
  const [sourceType, setSourceType] =
    useState<SourceType>('job_board')
  const [trustLevel, setTrustLevel] =
    useState<TrustLevel>('medium')
  const [baseUrl, setBaseUrl] = useState('')
  const [crawlEnabled, setCrawlEnabled] = useState(true)
  const [endpointName, setEndpointName] = useState('岗位发现入口')
  const [endpointUrl, setEndpointUrl] = useState('')
  const [endpointType, setEndpointType] =
    useState<EndpointType>('auto')
  const [fetchMode, setFetchMode] =
    useState<FetchMode>('auto')
  const [allowedDomains, setAllowedDomains] = useState('')
  const [crawlIntervalSeconds, setCrawlIntervalSeconds] =
    useState(3600)
  const [license, setLicense] = useState('')
  const [description, setDescription] = useState('')
  const [submitState, setSubmitState] =
    useState<SubmitState>('idle')
  const [message, setMessage] = useState('')

  async function handleSubmit(
    event: FormEvent<HTMLFormElement>,
  ) {
    event.preventDefault()

    const normalizedName = name.trim()
    const normalizedBaseUrl = baseUrl.trim()
    const normalizedEndpointUrl = endpointUrl.trim() || normalizedBaseUrl
    const normalizedEndpointName = endpointName.trim() || '岗位发现入口'
    const normalizedAllowedDomains = allowedDomains
      .split(/[\s,，]+/)
      .map((domain) =>
        domain
          .trim()
          .toLowerCase()
          .replace(/^https?:\/\//, '')
          .split('/')[0]
          .split(':')[0]
          .replace(/\.$/, ''),
      )
      .filter(Boolean)
    const normalizedLicense = license.trim()
    const normalizedDescription = description.trim()

    if (!normalizedName) {
      setSubmitState('error')
      setMessage('请输入数据源名称')
      return
    }

    if (crawlEnabled && !normalizedEndpointUrl) {
      setSubmitState('error')
      setMessage('启用自动岗位发现时，请填写岗位入口地址或来源地址')
      return
    }

    if (normalizedBaseUrl) {
      try {
        const base = new URL(normalizedBaseUrl)
        if (!['http:', 'https:'].includes(base.protocol)) {
          throw new Error('unsupported protocol')
        }
      } catch {
        setSubmitState('error')
        setMessage('来源地址必须是有效的 HTTP(S) 地址')
        return
      }
    }

    if (normalizedEndpointUrl) {
      try {
        const endpoint = new URL(normalizedEndpointUrl)
        if (!['http:', 'https:'].includes(endpoint.protocol)) {
          throw new Error('unsupported protocol')
        }
      } catch {
        setSubmitState('error')
        setMessage('岗位入口地址必须是有效的 HTTP(S) 地址')
        return
      }
    }

    const endpointHost = crawlEnabled && normalizedEndpointUrl
      ? new URL(normalizedEndpointUrl).hostname.toLowerCase()
      : null
    const domainList = Array.from(
      new Set(
        normalizedAllowedDomains.length > 0
          ? normalizedAllowedDomains
          : endpointHost
            ? [endpointHost]
            : [],
      ),
    )

    setSubmitState('submitting')
    setMessage('')

    try {
      const dataSource = await createDataSource({
        name: normalizedName,
        source_type: sourceType,
        trust_level: trustLevel,
        ...(normalizedBaseUrl
          ? { base_url: normalizedBaseUrl }
          : {}),
        ...(normalizedLicense
          ? { license: normalizedLicense }
          : {}),
        ...(normalizedDescription
          ? { description: normalizedDescription }
          : {}),
        allowed_domains: crawlEnabled ? domainList : [],
        crawl_enabled: crawlEnabled,
        crawl_interval_seconds: crawlIntervalSeconds,
        ...(crawlEnabled && normalizedEndpointUrl
          ? {
              endpoints: [
                {
                  name: normalizedEndpointName,
                  url: normalizedEndpointUrl,
                  endpoint_type: endpointType,
                  fetch_mode: fetchMode,
                  scope: {},
                  priority: 100,
                  enabled: true,
                },
              ],
            }
          : {}),
      })

      onCreated(dataSource)
      setName('')
      setBaseUrl('')
      setCrawlEnabled(true)
      setEndpointName('岗位发现入口')
      setEndpointUrl('')
      setEndpointType('auto')
      setFetchMode('auto')
      setAllowedDomains('')
      setCrawlIntervalSeconds(3600)
      setLicense('')
      setDescription('')
      setSubmitState('success')
      setMessage('数据源创建成功')
    } catch (error: unknown) {
      setSubmitState('error')
      setMessage(getErrorMessage(error))
    }
  }

  const isSubmitting = submitState === 'submitting'

  return (
    <section
      className="workspace-panel create-data-source-section"
      aria-labelledby="create-data-source-heading"
    >
      <header className="console-section-heading console-section-heading--plain">
        <div>
          <h3 id="create-data-source-heading">新增数据源</h3>
          <p>登记来源身份、可信度与授权信息，作为岗位导入的父级资源。</p>
        </div>
      </header>

      <form
        className="data-source-form"
        onSubmit={(event) => {
          void handleSubmit(event)
        }}
      >
        <div className="data-source-form__field">
          <label htmlFor="data-source-name">
            数据源名称
          </label>
          <input
            id="data-source-name"
            name="name"
            value={name}
            onChange={(event) => {
              setName(event.target.value)
            }}
            disabled={isSubmitting}
            maxLength={200}
            required
          />
        </div>

        <fieldset className="data-source-form__crawl-config data-source-form__field--wide">
          <legend>自动岗位发现</legend>
          <label className="data-source-form__checkbox">
            <input
              type="checkbox"
              checked={crawlEnabled}
              onChange={(event) => {
                setCrawlEnabled(event.target.checked)
              }}
              disabled={isSubmitting}
            />
            <span>
              创建后自动探测岗位入口
              <small>探测完成后可在数据源列表手动启动岗位发现。</small>
            </span>
          </label>
          <div className="data-source-form__crawl-grid">
            <div className="data-source-form__field">
              <label htmlFor="data-source-endpoint-name">入口名称</label>
              <input
                id="data-source-endpoint-name"
                name="endpoint_name"
                value={endpointName}
                onChange={(event) => {
                  setEndpointName(event.target.value)
                }}
                disabled={isSubmitting}
                maxLength={200}
              />
            </div>
            <div className="data-source-form__field">
              <label htmlFor="data-source-endpoint-url">
                岗位入口地址 <span>（不填则使用来源地址）</span>
              </label>
              <input
                id="data-source-endpoint-url"
                name="endpoint_url"
                type="url"
                value={endpointUrl}
                onChange={(event) => {
                  setEndpointUrl(event.target.value)
                }}
                disabled={isSubmitting}
                placeholder="https://example.com/jobs"
              />
            </div>
            <div className="data-source-form__field">
              <label htmlFor="data-source-endpoint-type">入口类型</label>
              <select
                id="data-source-endpoint-type"
                name="endpoint_type"
                value={endpointType}
                onChange={(event) => {
                  setEndpointType(event.target.value as EndpointType)
                }}
                disabled={isSubmitting}
              >
                {endpointTypeOptions.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </div>
            <div className="data-source-form__field">
              <label htmlFor="data-source-fetch-mode">抓取模式</label>
              <select
                id="data-source-fetch-mode"
                name="fetch_mode"
                value={fetchMode}
                onChange={(event) => {
                  setFetchMode(event.target.value as FetchMode)
                }}
                disabled={isSubmitting}
              >
                {fetchModeOptions.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </div>
            <div className="data-source-form__field">
              <label htmlFor="data-source-crawl-interval">发现频率</label>
              <select
                id="data-source-crawl-interval"
                name="crawl_interval_seconds"
                value={crawlIntervalSeconds}
                onChange={(event) => {
                  setCrawlIntervalSeconds(Number(event.target.value))
                }}
                disabled={isSubmitting}
              >
                {crawlIntervalOptions.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </div>
            <div className="data-source-form__field">
              <label htmlFor="data-source-allowed-domains">
                允许域名 <span>（逗号分隔，默认取入口域名）</span>
              </label>
              <input
                id="data-source-allowed-domains"
                name="allowed_domains"
                value={allowedDomains}
                onChange={(event) => {
                  setAllowedDomains(event.target.value)
                }}
                disabled={isSubmitting}
                placeholder="careers.example.com"
              />
            </div>
          </div>
        </fieldset>

        <div className="data-source-form__field">
          <label htmlFor="data-source-type">
            数据源类型
          </label>
          <select
            id="data-source-type"
            name="source_type"
            value={sourceType}
            onChange={(event) => {
              setSourceType(
                event.target.value as SourceType,
              )
            }}
            disabled={isSubmitting}
          >
            {sourceTypeOptions.map((option) => (
              <option
                key={option.value}
                value={option.value}
              >
                {option.label}
              </option>
            ))}
          </select>
        </div>

        <div className="data-source-form__field">
          <label htmlFor="data-source-trust-level">
            可信度
          </label>
          <select
            id="data-source-trust-level"
            name="trust_level"
            value={trustLevel}
            onChange={(event) => {
              setTrustLevel(
                event.target.value as TrustLevel,
              )
            }}
            disabled={isSubmitting}
          >
            {trustLevelOptions.map((option) => (
              <option
                key={option.value}
                value={option.value}
              >
                {option.label}
              </option>
            ))}
          </select>
        </div>

        <div className="data-source-form__field">
          <label htmlFor="data-source-base-url">
            来源地址
          </label>
          <input
            id="data-source-base-url"
            name="base_url"
            type="url"
            value={baseUrl}
            onChange={(event) => {
              setBaseUrl(event.target.value)
            }}
            disabled={isSubmitting}
            placeholder="https://example.com"
          />
        </div>

        <div className="data-source-form__field">
          <label htmlFor="data-source-license">
            授权信息
          </label>
          <input
            id="data-source-license"
            name="license"
            value={license}
            onChange={(event) => {
              setLicense(event.target.value)
            }}
            disabled={isSubmitting}
            maxLength={100}
            placeholder="例如：公开数据、CC BY 4.0"
          />
        </div>

        <div
          className={
            'data-source-form__field ' +
            'data-source-form__field--wide'
          }
        >
          <label htmlFor="data-source-description">
            来源描述
          </label>
          <textarea
            id="data-source-description"
            name="description"
            value={description}
            onChange={(event) => {
              setDescription(event.target.value)
            }}
            disabled={isSubmitting}
            rows={3}
            placeholder="说明该数据源的用途和验证价值"
          />
        </div>

        <button
          type="submit"
          disabled={isSubmitting}
        >
          {isSubmitting ? '正在创建……' : '创建数据源'}
        </button>
      </form>

      {message && (
        <p
          role={
            submitState === 'error'
              ? 'alert'
              : 'status'
          }
        >
          {message}
        </p>
      )}
    </section>
  )
}
