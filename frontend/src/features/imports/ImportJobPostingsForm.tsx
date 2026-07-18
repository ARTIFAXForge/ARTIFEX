import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from 'react'
import { ApiRequestError } from '../../api/client'
import {
  getDataSources,
  type DataSourcePage,
} from '../data-sources/api'
import {
  importJobPostings,
  type ImportTaskAccepted,
} from './api'

type ImportJobPostingsFormProps = {
  onAccepted: (sourceId: string) => void
}

type DataSourcesState =
  | { status: 'loading' }
  | { status: 'success'; data: DataSourcePage }
  | { status: 'error'; message: string }

type SubmitState = 'idle' | 'submitting' | 'error'

function getErrorMessage(
  error: unknown,
  fallbackMessage: string,
): string {
  if (error instanceof ApiRequestError) {
    return `${error.message}（${error.code}）`
  }

  if (error instanceof TypeError) {
    return '无法连接数据服务，请确认共享 Mock 或后端服务已启动'
  }

  if (error instanceof Error) {
    return error.message
  }

  return fallbackMessage
}

export function ImportJobPostingsForm({
  onAccepted,
}: ImportJobPostingsFormProps) {
  const [dataSourcesVersion, setDataSourcesVersion] =
    useState(0)
  const [dataSourcesState, setDataSourcesState] =
    useState<DataSourcesState>({ status: 'loading' })
  const [sourceId, setSourceId] = useState('')
  const [externalId, setExternalId] = useState('')
  const [title, setTitle] = useState('')
  const [company, setCompany] = useState('')
  const [location, setLocation] = useState('')
  const [rawText, setRawText] = useState('')
  const [url, setUrl] = useState('')
  const [publishedAt, setPublishedAt] = useState('')
  const [submitState, setSubmitState] =
    useState<SubmitState>('idle')
  const [submitError, setSubmitError] = useState('')
  const [acceptedTask, setAcceptedTask] =
    useState<ImportTaskAccepted | null>(null)
  const submitControllerRef =
    useRef<AbortController | null>(null)

  useEffect(() => {
    const controller = new AbortController()

    void getDataSources({
      pageSize: 100,
      signal: controller.signal,
    })
      .then((data) => {
        setDataSourcesState({ status: 'success', data })
        setSourceId((currentSourceId) => {
          if (
            currentSourceId &&
            data.items.some(
              (source) => source.source_id === currentSourceId,
            )
          ) {
            return currentSourceId
          }

          return (
            data.items.find(
              (source) => source.status === 'active',
            )?.source_id ??
            data.items[0]?.source_id ??
            ''
          )
        })
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) {
          return
        }

        setDataSourcesState({
          status: 'error',
          message: getErrorMessage(
            error,
            '加载数据源时发生未知错误',
          ),
        })
      })

    return () => {
      controller.abort()
    }
  }, [dataSourcesVersion])

  useEffect(() => {
    return () => {
      submitControllerRef.current?.abort()
    }
  }, [])

  async function handleSubmit(
    event: FormEvent<HTMLFormElement>,
  ) {
    event.preventDefault()

    const normalizedExternalId = externalId.trim()
    const normalizedTitle = title.trim()
    const normalizedCompany = company.trim()
    const normalizedLocation = location.trim()
    const normalizedRawText = rawText.trim()
    const normalizedUrl = url.trim()

    if (
      !sourceId ||
      !normalizedExternalId ||
      !normalizedTitle ||
      !normalizedRawText
    ) {
      setSubmitState('error')
      setSubmitError('请填写数据源、外部编号、岗位名称和 JD 原文')
      return
    }

    const controller = new AbortController()
    submitControllerRef.current = controller
    setSubmitState('submitting')
    setSubmitError('')
    setAcceptedTask(null)

    try {
      const task = await importJobPostings(
        {
          source_id: sourceId,
          items: [
            {
              external_id: normalizedExternalId,
              title: normalizedTitle,
              raw_text: normalizedRawText,
              ...(normalizedCompany
                ? { company: normalizedCompany }
                : {}),
              ...(normalizedLocation
                ? { location: normalizedLocation }
                : {}),
              ...(normalizedUrl
                ? { url: normalizedUrl }
                : {}),
              ...(publishedAt
                ? {
                    published_at: new Date(
                      publishedAt,
                    ).toISOString(),
                  }
                : {}),
            },
          ],
        },
        controller.signal,
      )

      if (controller.signal.aborted) {
        return
      }

      setSubmitState('idle')
      setAcceptedTask(task)
      setExternalId('')
      setTitle('')
      setCompany('')
      setLocation('')
      setRawText('')
      setUrl('')
      setPublishedAt('')
      onAccepted(sourceId)
    } catch (error: unknown) {
      if (controller.signal.aborted) {
        return
      }

      setSubmitState('error')
      setSubmitError(
        getErrorMessage(error, '创建导入任务时发生未知错误'),
      )
    } finally {
      if (submitControllerRef.current === controller) {
        submitControllerRef.current = null
      }
    }
  }

  const isSubmitting = submitState === 'submitting'
  const dataSources =
    dataSourcesState.status === 'success'
      ? dataSourcesState.data.items
      : []
  const isFormDisabled =
    isSubmitting || dataSourcesState.status !== 'success'

  return (
    <section
      className="import-job-form-section"
      aria-labelledby="import-job-form-heading"
    >
      <h3 id="import-job-form-heading">导入一条岗位 JD</h3>
      <p>
        将原始岗位描述提交为异步任务，用于后续清洗、去重与能力抽取。
      </p>

      {dataSourcesState.status === 'loading' && (
        <p role="status">正在加载可用数据源……</p>
      )}

      {dataSourcesState.status === 'error' && (
        <div className="import-job-form__source-error">
          <p role="alert">
            无法加载数据源：{dataSourcesState.message}
          </p>
          <button
            type="button"
            onClick={() => {
              setDataSourcesState({ status: 'loading' })
              setDataSourcesVersion(
                (currentVersion) => currentVersion + 1,
              )
            }}
          >
            重新加载数据源
          </button>
        </div>
      )}

      {dataSourcesState.status === 'success' &&
        dataSources.length === 0 && (
          <p role="alert">
            当前没有可用数据源，请先在“数据源管理”中创建数据源。
          </p>
        )}

      <form
        className="import-job-form"
        onSubmit={(event) => {
          void handleSubmit(event)
        }}
      >
        <div className="import-job-form__field import-job-form__field--wide">
          <label htmlFor="import-job-source">数据源</label>
          <select
            id="import-job-source"
            value={sourceId}
            onChange={(event) => {
              setSourceId(event.target.value)
            }}
            disabled={isFormDisabled || dataSources.length === 0}
            required
          >
            {dataSources.length === 0 && (
              <option value="">暂无可用数据源</option>
            )}
            {dataSources.map((source) => (
              <option
                key={source.source_id}
                value={source.source_id}
              >
                {source.name}（{source.source_id}）
              </option>
            ))}
          </select>
        </div>

        <div className="import-job-form__field">
          <label htmlFor="import-job-external-id">
            外部编号
          </label>
          <input
            id="import-job-external-id"
            value={externalId}
            onChange={(event) => {
              setExternalId(event.target.value)
            }}
            disabled={isFormDisabled}
            placeholder="例如 jd_20260719_001"
            required
          />
        </div>

        <div className="import-job-form__field">
          <label htmlFor="import-job-title">岗位名称</label>
          <input
            id="import-job-title"
            value={title}
            onChange={(event) => {
              setTitle(event.target.value)
            }}
            disabled={isFormDisabled}
            maxLength={300}
            placeholder="例如 AI 应用工程师"
            required
          />
        </div>

        <div className="import-job-form__field">
          <label htmlFor="import-job-company">
            公司名称 <span>选填</span>
          </label>
          <input
            id="import-job-company"
            value={company}
            onChange={(event) => {
              setCompany(event.target.value)
            }}
            disabled={isFormDisabled}
            maxLength={300}
          />
        </div>

        <div className="import-job-form__field">
          <label htmlFor="import-job-location">
            工作地点 <span>选填</span>
          </label>
          <input
            id="import-job-location"
            value={location}
            onChange={(event) => {
              setLocation(event.target.value)
            }}
            disabled={isFormDisabled}
            maxLength={200}
          />
        </div>

        <div className="import-job-form__field">
          <label htmlFor="import-job-url">
            来源 URL <span>选填</span>
          </label>
          <input
            id="import-job-url"
            type="url"
            value={url}
            onChange={(event) => {
              setUrl(event.target.value)
            }}
            disabled={isFormDisabled}
            placeholder="https://example.com/jobs/1"
          />
        </div>

        <div className="import-job-form__field">
          <label htmlFor="import-job-published-at">
            发布时间 <span>选填</span>
          </label>
          <input
            id="import-job-published-at"
            type="datetime-local"
            value={publishedAt}
            onChange={(event) => {
              setPublishedAt(event.target.value)
            }}
            disabled={isFormDisabled}
          />
        </div>

        <div className="import-job-form__field import-job-form__field--wide">
          <label htmlFor="import-job-raw-text">JD 原文</label>
          <textarea
            id="import-job-raw-text"
            value={rawText}
            onChange={(event) => {
              setRawText(event.target.value)
            }}
            disabled={isFormDisabled}
            rows={7}
            placeholder="粘贴岗位职责、任职要求、技能要求等完整内容"
            required
          />
        </div>

        <button
          type="submit"
          disabled={isFormDisabled || dataSources.length === 0}
        >
          {isSubmitting ? '正在创建任务……' : '创建导入任务'}
        </button>
      </form>

      {submitState === 'error' && submitError && (
        <p role="alert">创建失败：{submitError}</p>
      )}

      {acceptedTask && (
        <div className="import-job-form__success" role="status">
          <h4>导入任务已创建</h4>
          <p>
            任务编号：<code>{acceptedTask.task_id}</code>
          </p>
          <p>
            已接收 {acceptedTask.accepted_count} 条，已拒绝{' '}
            {acceptedTask.rejected_count} 条；任务列表已自动刷新。
          </p>
        </div>
      )}
    </section>
  )
}
