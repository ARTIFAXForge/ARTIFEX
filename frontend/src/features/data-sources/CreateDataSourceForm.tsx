import { useState, type FormEvent } from 'react'
import { Plus, Trash2 } from 'lucide-react'
import { ApiRequestError } from '../../api/client'
import {
  createDataSource,
  updateDataSource,
  type DataSource,
  type EndpointType,
  type FetchMode,
  type SourceType,
  type TrustLevel,
  type UpdateDataSourceEndpointInput,
} from './api'

type CreateDataSourceFormProps = {
  onCreated: (dataSource: DataSource) => void
}

type EditDataSourceFormProps = {
  source: DataSource
  onUpdated: (dataSource: DataSource) => void
}

type DataSourceFormProps = {
  source?: DataSource
  onSaved: (dataSource: DataSource) => void
}

type SubmitState = 'idle' | 'submitting' | 'success' | 'error'

type EndpointDraft = {
  key: string
  endpointId: string | null
  name: string
  url: string
  endpointType: EndpointType
  fetchMode: FetchMode
  scope: string
  priority: number
  enabled: boolean
}

const sourceTypeOptions = [
  { value: 'job_board', label: '招聘网站' },
  { value: 'company_site', label: '企业官网' },
  { value: 'public_dataset', label: '公开数据集' },
  { value: 'industry_report', label: '行业报告' },
  { value: 'technical_community', label: '技术社区' },
  { value: 'manual', label: '人工录入' },
  { value: 'resume_sample', label: '简历样本' },
] satisfies Array<{ value: SourceType; label: string }>

const trustLevelOptions = [
  { value: 'low', label: '低' },
  { value: 'medium', label: '中' },
  { value: 'high', label: '高' },
] satisfies Array<{ value: TrustLevel; label: string }>

const endpointTypeOptions = [
  { value: 'auto', label: '自动识别' },
  { value: 'listing', label: '岗位列表' },
  { value: 'search', label: '岗位搜索' },
  { value: 'sitemap', label: '站点地图' },
  { value: 'api', label: '公开 API' },
  { value: 'rss', label: 'RSS' },
  { value: 'detail_seed', label: '岗位详情入口' },
] satisfies Array<{ value: EndpointType; label: string }>

const fetchModeOptions = [
  { value: 'auto', label: '自动选择' },
  { value: 'http', label: 'HTTP 优先' },
  { value: 'browser', label: '浏览器优先' },
] satisfies Array<{ value: FetchMode; label: string }>

const crawlIntervalOptions = [
  { value: 3600, label: '每小时' },
  { value: 21600, label: '每 6 小时' },
  { value: 86400, label: '每天' },
] as const

let endpointSequence = 0

function newEndpointDraft(
  values: Partial<EndpointDraft> = {},
): EndpointDraft {
  endpointSequence += 1
  return {
    key: `endpoint-draft-${endpointSequence}`,
    endpointId: null,
    name: '岗位发现入口',
    url: '',
    endpointType: 'auto',
    fetchMode: 'auto',
    scope: '{}',
    priority: 100,
    enabled: true,
    ...values,
  }
}

function initialEndpointDrafts(source?: DataSource): EndpointDraft[] {
  if (!source?.endpoints?.length) {
    return [newEndpointDraft()]
  }
  return source.endpoints.map((endpoint) =>
    newEndpointDraft({
      endpointId: endpoint.endpoint_id,
      name: endpoint.name,
      url: endpoint.url,
      endpointType: endpoint.endpoint_type,
      fetchMode: endpoint.fetch_mode,
      scope: JSON.stringify(endpoint.scope_json ?? {}, null, 2),
      priority: endpoint.priority,
      enabled: endpoint.enabled,
    }),
  )
}

function getErrorMessage(error: unknown, editing: boolean): string {
  if (error instanceof ApiRequestError) {
    return `${error.message}（${error.code}）`
  }
  if (error instanceof Error) {
    return error.message
  }
  return editing ? '更新数据源失败' : '创建数据源失败'
}

function normalizeDomains(value: string): string[] {
  return value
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
}

function validateHttpUrl(value: string, label: string): void {
  try {
    const parsed = new URL(value)
    if (!['http:', 'https:'].includes(parsed.protocol)) {
      throw new Error('unsupported protocol')
    }
  } catch {
    throw new Error(`${label}必须是有效的 HTTP(S) 地址`)
  }
}

function parseEndpointDrafts(
  drafts: EndpointDraft[],
): UpdateDataSourceEndpointInput[] {
  return drafts
    .filter((draft) => draft.endpointId !== null || draft.url.trim())
    .map((draft, index) => {
      const url = draft.url.trim()
      const name = draft.name.trim()
      if (!name) throw new Error(`请填写第 ${index + 1} 个入口名称`)
      if (!url) throw new Error(`请填写第 ${index + 1} 个入口地址`)
      validateHttpUrl(url, `第 ${index + 1} 个入口地址`)

      let scope: unknown
      try {
        scope = JSON.parse(draft.scope || '{}')
      } catch {
        throw new Error(`第 ${index + 1} 个入口的 Scope 不是有效 JSON`)
      }
      if (!scope || Array.isArray(scope) || typeof scope !== 'object') {
        throw new Error(`第 ${index + 1} 个入口的 Scope 必须是 JSON 对象`)
      }
      return {
        endpoint_id: draft.endpointId,
        name,
        url,
        endpoint_type: draft.endpointType,
        fetch_mode: draft.fetchMode,
        scope: scope as Record<string, unknown>,
        priority: draft.priority,
        enabled: draft.enabled,
      }
    })
}

function DataSourceForm({ source, onSaved }: DataSourceFormProps) {
  const editing = Boolean(source)
  const [name, setName] = useState(source?.name ?? '')
  const [sourceType, setSourceType] = useState<SourceType>(
    source?.source_type ?? 'job_board',
  )
  const [trustLevel, setTrustLevel] = useState<TrustLevel>(
    source?.trust_level ?? 'medium',
  )
  const [baseUrl, setBaseUrl] = useState(source?.base_url ?? '')
  const [crawlEnabled, setCrawlEnabled] = useState(
    source?.crawl_enabled ?? true,
  )
  const [endpoints, setEndpoints] = useState<EndpointDraft[]>(() =>
    initialEndpointDrafts(source),
  )
  const [allowedDomains, setAllowedDomains] = useState(
    (source?.allowed_domains ?? []).join(', '),
  )
  const [crawlIntervalSeconds, setCrawlIntervalSeconds] = useState(
    source?.crawl_interval_seconds ?? 3600,
  )
  const [license, setLicense] = useState(source?.license ?? '')
  const [description, setDescription] = useState(source?.description ?? '')
  const [submitState, setSubmitState] = useState<SubmitState>('idle')
  const [message, setMessage] = useState('')

  function updateEndpoint(key: string, patch: Partial<EndpointDraft>) {
    setEndpoints((current) =>
      current.map((endpoint) =>
        endpoint.key === key ? { ...endpoint, ...patch } : endpoint,
      ),
    )
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const normalizedName = name.trim()
    const normalizedBaseUrl = baseUrl.trim()
    const normalizedLicense = license.trim()
    const normalizedDescription = description.trim()

    try {
      if (!normalizedName) throw new Error('请输入数据源名称')
      if (normalizedBaseUrl) validateHttpUrl(normalizedBaseUrl, '来源地址')
      const endpointInputs = parseEndpointDrafts(endpoints)
      if (
        crawlEnabled &&
        !endpointInputs.some((endpoint) => endpoint.enabled)
      ) {
        throw new Error('启用自动岗位发现时，至少需要一个已启用的岗位入口')
      }

      const explicitDomains = normalizeDomains(allowedDomains)
      const inferredHost = endpointInputs[0]?.url || normalizedBaseUrl
      const domainList = Array.from(
        new Set(
          explicitDomains.length > 0
            ? explicitDomains
            : inferredHost
              ? [new URL(inferredHost).hostname.toLowerCase()]
              : [],
        ),
      )
      if (endpointInputs.length > 0 && domainList.length === 0) {
        throw new Error('配置岗位入口时至少需要一个允许域名')
      }

      setSubmitState('submitting')
      setMessage('')
      const saved = source
        ? await updateDataSource(source.source_id, {
            name: normalizedName,
            source_type: sourceType,
            base_url: normalizedBaseUrl || null,
            license: normalizedLicense || null,
            trust_level: trustLevel,
            description: normalizedDescription || null,
            allowed_domains: domainList,
            crawl_enabled: crawlEnabled,
            crawl_interval_seconds: crawlIntervalSeconds,
            endpoints: endpointInputs,
          })
        : await createDataSource({
            name: normalizedName,
            source_type: sourceType,
            ...(normalizedBaseUrl ? { base_url: normalizedBaseUrl } : {}),
            ...(normalizedLicense ? { license: normalizedLicense } : {}),
            trust_level: trustLevel,
            ...(normalizedDescription
              ? { description: normalizedDescription }
              : {}),
            allowed_domains: domainList,
            crawl_enabled: crawlEnabled,
            crawl_interval_seconds: crawlIntervalSeconds,
            endpoints: endpointInputs.map((endpoint) => ({
              name: endpoint.name,
              url: endpoint.url,
              endpoint_type: endpoint.endpoint_type,
              fetch_mode: endpoint.fetch_mode,
              scope: endpoint.scope,
              priority: endpoint.priority,
              enabled: endpoint.enabled,
            })),
          })
      setSubmitState('success')
      onSaved(saved)
    } catch (error: unknown) {
      setSubmitState('error')
      setMessage(getErrorMessage(error, editing))
    }
  }

  const isSubmitting = submitState === 'submitting'

  return (
    <section
      className="workspace-panel create-data-source-section"
      aria-labelledby="data-source-form-heading"
    >
      <header className="console-section-heading console-section-heading--plain">
        <div>
          <h3 id="data-source-form-heading">
            {editing ? '编辑数据源' : '新增数据源'}
          </h3>
          <p>人工导入始终可用；这里的采集开关只控制自动岗位发现。</p>
        </div>
      </header>

      <form
        className="data-source-form"
        onSubmit={(event) => void handleSubmit(event)}
      >
        <div className="data-source-form__field">
          <label htmlFor="data-source-name">数据源名称</label>
          <input
            id="data-source-name"
            name="name"
            value={name}
            onChange={(event) => setName(event.target.value)}
            disabled={isSubmitting}
            maxLength={200}
            required
          />
        </div>

        <div className="data-source-form__field">
          <label htmlFor="data-source-type">数据源类型</label>
          <select
            id="data-source-type"
            value={sourceType}
            onChange={(event) => setSourceType(event.target.value as SourceType)}
            disabled={isSubmitting}
          >
            {sourceTypeOptions.map((option) => (
              <option key={option.value} value={option.value}>{option.label}</option>
            ))}
          </select>
        </div>

        <div className="data-source-form__field">
          <label htmlFor="data-source-trust-level">可信度</label>
          <select
            id="data-source-trust-level"
            value={trustLevel}
            onChange={(event) => setTrustLevel(event.target.value as TrustLevel)}
            disabled={isSubmitting}
          >
            {trustLevelOptions.map((option) => (
              <option key={option.value} value={option.value}>{option.label}</option>
            ))}
          </select>
        </div>

        <div className="data-source-form__field">
          <label htmlFor="data-source-base-url">来源地址</label>
          <input
            id="data-source-base-url"
            type="url"
            value={baseUrl}
            onChange={(event) => setBaseUrl(event.target.value)}
            disabled={isSubmitting}
            placeholder="https://example.com"
          />
        </div>

        <div className="data-source-form__field">
          <label htmlFor="data-source-license">授权信息</label>
          <input
            id="data-source-license"
            value={license}
            onChange={(event) => setLicense(event.target.value)}
            disabled={isSubmitting}
            maxLength={100}
            placeholder="例如：公开页面、CC BY 4.0"
          />
        </div>

        <div className="data-source-form__field data-source-form__field--wide">
          <label htmlFor="data-source-description">来源描述</label>
          <textarea
            id="data-source-description"
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            disabled={isSubmitting}
            rows={3}
            placeholder="说明该数据源的用途和验证价值"
          />
        </div>

        <fieldset className="data-source-form__crawl-config data-source-form__field--wide">
          <legend>自动岗位发现</legend>
          <label className="data-source-form__checkbox">
            <input
              type="checkbox"
              checked={crawlEnabled}
              onChange={(event) => setCrawlEnabled(event.target.checked)}
              disabled={isSubmitting}
            />
            <span>
              启用自动岗位发现
              <small>关闭后仍可进入人工导入，不会删除已有入口。</small>
            </span>
          </label>

          <div className="data-source-form__crawl-grid">
            <div className="data-source-form__field">
              <label htmlFor="data-source-crawl-interval">发现频率</label>
              <select
                id="data-source-crawl-interval"
                value={crawlIntervalSeconds}
                onChange={(event) => setCrawlIntervalSeconds(Number(event.target.value))}
                disabled={isSubmitting}
              >
                {crawlIntervalOptions.map((option) => (
                  <option key={option.value} value={option.value}>{option.label}</option>
                ))}
              </select>
            </div>
            <div className="data-source-form__field">
              <label htmlFor="data-source-allowed-domains">允许域名</label>
              <input
                id="data-source-allowed-domains"
                value={allowedDomains}
                onChange={(event) => setAllowedDomains(event.target.value)}
                disabled={isSubmitting}
                placeholder="careers.example.com"
              />
            </div>
          </div>

          <div className="data-source-form__endpoint-list">
            {endpoints.map((endpoint, index) => {
              const prefix = `data-source-endpoint-${endpoint.key}`
              return (
                <section className="data-source-form__endpoint" key={endpoint.key}>
                  <header>
                    <strong>岗位入口 {index + 1}</strong>
                    <button
                      className="rw-button rw-button--quiet"
                      type="button"
                      disabled={isSubmitting}
                      onClick={() => setEndpoints((current) =>
                        current.filter((item) => item.key !== endpoint.key),
                      )}
                    >
                      <Trash2 size={14} aria-hidden="true" />
                      移除
                    </button>
                  </header>
                  <label className="data-source-form__checkbox">
                    <input
                      type="checkbox"
                      checked={endpoint.enabled}
                      onChange={(event) => updateEndpoint(endpoint.key, {
                        enabled: event.target.checked,
                      })}
                      disabled={isSubmitting}
                    />
                    <span>启用该入口</span>
                  </label>
                  <div className="data-source-form__crawl-grid">
                    <div className="data-source-form__field">
                      <label htmlFor={`${prefix}-name`}>入口名称</label>
                      <input
                        id={`${prefix}-name`}
                        value={endpoint.name}
                        onChange={(event) => updateEndpoint(endpoint.key, {
                          name: event.target.value,
                        })}
                        disabled={isSubmitting}
                        maxLength={200}
                      />
                    </div>
                    <div className="data-source-form__field">
                      <label htmlFor={`${prefix}-url`}>入口地址</label>
                      <input
                        id={`${prefix}-url`}
                        type="url"
                        value={endpoint.url}
                        onChange={(event) => updateEndpoint(endpoint.key, {
                          url: event.target.value,
                        })}
                        disabled={isSubmitting}
                        placeholder="https://example.com/jobs"
                      />
                    </div>
                    <div className="data-source-form__field">
                      <label htmlFor={`${prefix}-type`}>入口类型</label>
                      <select
                        id={`${prefix}-type`}
                        value={endpoint.endpointType}
                        onChange={(event) => updateEndpoint(endpoint.key, {
                          endpointType: event.target.value as EndpointType,
                        })}
                        disabled={isSubmitting}
                      >
                        {endpointTypeOptions.map((option) => (
                          <option key={option.value} value={option.value}>{option.label}</option>
                        ))}
                      </select>
                    </div>
                    <div className="data-source-form__field">
                      <label htmlFor={`${prefix}-fetch`}>抓取模式</label>
                      <select
                        id={`${prefix}-fetch`}
                        value={endpoint.fetchMode}
                        onChange={(event) => updateEndpoint(endpoint.key, {
                          fetchMode: event.target.value as FetchMode,
                        })}
                        disabled={isSubmitting}
                      >
                        {fetchModeOptions.map((option) => (
                          <option key={option.value} value={option.value}>{option.label}</option>
                        ))}
                      </select>
                    </div>
                    <div className="data-source-form__field">
                      <label htmlFor={`${prefix}-priority`}>优先级</label>
                      <input
                        id={`${prefix}-priority`}
                        type="number"
                        min={0}
                        max={10000}
                        value={endpoint.priority}
                        onChange={(event) => updateEndpoint(endpoint.key, {
                          priority: Number(event.target.value),
                        })}
                        disabled={isSubmitting}
                      />
                    </div>
                    <div className="data-source-form__field">
                      <label htmlFor={`${prefix}-scope`}>Scope JSON</label>
                      <textarea
                        id={`${prefix}-scope`}
                        rows={3}
                        value={endpoint.scope}
                        onChange={(event) => updateEndpoint(endpoint.key, {
                          scope: event.target.value,
                        })}
                        disabled={isSubmitting}
                      />
                    </div>
                  </div>
                </section>
              )
            })}
          </div>
          <button
            className="rw-button"
            type="button"
            disabled={isSubmitting || endpoints.length >= 50}
            onClick={() => setEndpoints((current) => [
              ...current,
              newEndpointDraft({ url: normalizedBaseUrl(baseUrl) }),
            ])}
          >
            <Plus size={14} aria-hidden="true" />
            添加岗位入口
          </button>
        </fieldset>

        <button type="submit" disabled={isSubmitting}>
          {isSubmitting
            ? editing ? '正在保存……' : '正在创建……'
            : editing ? '保存数据源' : '创建数据源'}
        </button>
      </form>

      {message && (
        <p role={submitState === 'error' ? 'alert' : 'status'}>{message}</p>
      )}
    </section>
  )
}

function normalizedBaseUrl(value: string): string {
  return value.trim()
}

export function CreateDataSourceForm({
  onCreated,
}: CreateDataSourceFormProps) {
  return <DataSourceForm onSaved={onCreated} />
}

export function EditDataSourceForm({
  source,
  onUpdated,
}: EditDataSourceFormProps) {
  return <DataSourceForm source={source} onSaved={onUpdated} />
}
