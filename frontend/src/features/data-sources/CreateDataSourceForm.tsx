import {
  useState,
  type FormEvent,
} from 'react'
import {
  ApiRequestError,
  formatApiRequestError,
} from '../../api/client'
import {
  createDataSource,
  type DataSource,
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

function getErrorMessage(error: unknown): string {
  if (error instanceof ApiRequestError) {
    return formatApiRequestError(error)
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
    const normalizedLicense = license.trim()
    const normalizedDescription = description.trim()

    if (!normalizedName) {
      setSubmitState('error')
      setMessage('请输入数据源名称')
      return
    }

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
      })

      onCreated(dataSource)
      setName('')
      setBaseUrl('')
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
