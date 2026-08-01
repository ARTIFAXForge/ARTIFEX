import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
} from 'react'
import {
  ApiRequestError,
  formatApiRequestError,
} from '../../api/client'
import {
  importJobPostings,
  type ImportTaskAccepted,
  type RawJobPostingInput,
} from './api'
import { parseJobPostingsBatch } from './batchImport'
import { createExternalId } from './externalId'

type ImportJobPostingsFormProps = {
  source: {
    source_id: string
    name: string
  }
  onAccepted: () => void
}

type SubmitState = 'idle' | 'submitting' | 'error'
type ImportMode = 'single' | 'batch'

type AcceptedResult = {
  task: ImportTaskAccepted
  submittedCount: number
  mode: ImportMode
}

const BATCH_TEMPLATE = `[
  {
    "title": "AI 应用工程师",
    "raw_text": "岗位职责和任职要求",
    "company": "示例公司",
    "location": "深圳",
    "url": "https://example.com/jobs/1",
    "published_at": "2026-07-20T09:00:00+08:00"
  }
]`

function getErrorMessage(
  error: unknown,
  fallbackMessage: string,
): string {
  if (error instanceof ApiRequestError) {
    return formatApiRequestError(error)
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
  source,
  onAccepted,
}: ImportJobPostingsFormProps) {
  const [mode, setMode] = useState<ImportMode>('single')
  const [externalId, setExternalId] = useState(createExternalId)
  const [title, setTitle] = useState('')
  const [company, setCompany] = useState('')
  const [location, setLocation] = useState('')
  const [rawText, setRawText] = useState('')
  const [url, setUrl] = useState('')
  const [publishedAt, setPublishedAt] = useState('')
  const [batchText, setBatchText] = useState('')
  const [batchFileName, setBatchFileName] = useState('')
  const [batchFileError, setBatchFileError] = useState('')
  const [isReadingFile, setIsReadingFile] = useState(false)
  const [submitState, setSubmitState] = useState<SubmitState>('idle')
  const [submitError, setSubmitError] = useState('')
  const [acceptedResult, setAcceptedResult] =
    useState<AcceptedResult | null>(null)
  const submitControllerRef = useRef<AbortController | null>(null)
  const batchFileInputRef = useRef<HTMLInputElement | null>(null)

  useEffect(() => {
    return () => {
      submitControllerRef.current?.abort()
    }
  }, [])

  const batchResult = useMemo(
    () =>
      batchText.trim()
        ? parseJobPostingsBatch(batchText)
        : { items: [], issues: [] },
    [batchText],
  )

  function selectMode(nextMode: ImportMode) {
    if (submitState === 'submitting') {
      return
    }

    setMode(nextMode)
    setSubmitState('idle')
    setSubmitError('')
    setAcceptedResult(null)
  }

  async function handleBatchFile(file: File | undefined) {
    setBatchFileError('')

    if (!file) {
      setBatchFileName('')
      return
    }

    if (!file.name.toLowerCase().endsWith('.json')) {
      setBatchFileName('')
      setBatchFileError('请选择扩展名为 .json 的文件')

      if (batchFileInputRef.current) {
        batchFileInputRef.current.value = ''
      }

      return
    }

    setIsReadingFile(true)

    try {
      const fileContent = await file.text()
      setBatchText(fileContent)
      setBatchFileName(file.name)
      setAcceptedResult(null)
      setSubmitState('idle')
      setSubmitError('')
    } catch {
      setBatchFileName('')
      setBatchFileError('无法读取该文件，请重新选择或直接粘贴 JSON')
    } finally {
      setIsReadingFile(false)
    }
  }

  function getSingleItem(): RawJobPostingInput | null {
    const normalizedExternalId = externalId.trim()
    const normalizedTitle = title.trim()
    const normalizedCompany = company.trim()
    const normalizedLocation = location.trim()
    const normalizedRawText = rawText.trim()
    const normalizedUrl = url.trim()

    if (!normalizedTitle || !normalizedRawText) {
      setSubmitState('error')
      setSubmitError('请填写岗位名称和 JD 原文')
      return null
    }

    return {
      external_id: normalizedExternalId,
      title: normalizedTitle,
      raw_text: normalizedRawText,
      ...(normalizedCompany ? { company: normalizedCompany } : {}),
      ...(normalizedLocation ? { location: normalizedLocation } : {}),
      ...(normalizedUrl ? { url: normalizedUrl } : {}),
      ...(publishedAt
        ? { published_at: new Date(publishedAt).toISOString() }
        : {}),
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()

    let items: RawJobPostingInput[]

    if (mode === 'single') {
      const item = getSingleItem()

      if (!item) {
        return
      }

      items = [item]
    } else {
      if (!batchText.trim()) {
        setSubmitState('error')
        setSubmitError('请粘贴 JSON 数组或选择 JSON 文件')
        return
      }

      if (batchResult.issues.length > 0 || batchResult.items.length === 0) {
        setSubmitState('error')
        setSubmitError('批量数据校验未通过，请先修正下方问题')
        return
      }

      items = batchResult.items
    }

    const controller = new AbortController()
    submitControllerRef.current = controller
    setSubmitState('submitting')
    setSubmitError('')
    setAcceptedResult(null)

    try {
      const task = await importJobPostings(
        {
          source_id: source.source_id,
          items,
        },
        controller.signal,
      )

      if (controller.signal.aborted) {
        return
      }

      setSubmitState('idle')
      setAcceptedResult({
        task,
        submittedCount: items.length,
        mode,
      })

      if (mode === 'single') {
        setExternalId(createExternalId())
        setTitle('')
        setCompany('')
        setLocation('')
        setRawText('')
        setUrl('')
        setPublishedAt('')
      } else {
        setBatchText('')
        setBatchFileName('')

        if (batchFileInputRef.current) {
          batchFileInputRef.current.value = ''
        }
      }

      onAccepted()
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
  const isFormDisabled = isSubmitting
  const isBatchInvalid =
    !batchText.trim() ||
    batchResult.issues.length > 0 ||
    batchResult.items.length === 0
  const previewItems = batchResult.items.slice(0, 6)

  return (
    <section
      className="import-job-form-section"
      aria-labelledby="import-job-form-heading"
    >
      <header className="console-section-heading console-section-heading--plain">
        <div>
          <h3 id="import-job-form-heading">导入岗位 JD</h3>
          <p>
            支持单条录入或批量提交 JSON，统一创建异步清洗、去重与能力抽取任务。
          </p>
        </div>
      </header>

      <div
        className="import-job-form__mode"
        role="tablist"
        aria-label="导入方式"
      >
        <button
          id="single-import-tab"
          type="button"
          role="tab"
          aria-selected={mode === 'single'}
          aria-controls="single-import-panel"
          disabled={isSubmitting}
          onClick={() => {
            selectMode('single')
          }}
        >
          单条录入
        </button>
        <button
          id="batch-import-tab"
          type="button"
          role="tab"
          aria-selected={mode === 'batch'}
          aria-controls="batch-import-panel"
          disabled={isSubmitting}
          onClick={() => {
            selectMode('batch')
          }}
        >
          批量导入
        </button>
      </div>

      <form
        className="import-job-form"
        onSubmit={(event) => {
          void handleSubmit(event)
        }}
      >
        <div
          className="import-job-form__target"
          aria-label="当前导入数据源"
        >
          <span>当前数据源</span>
          <strong>{source.name}</strong>
          <code>{source.source_id}</code>
          <small>提交任务后自动关联</small>
        </div>

        {mode === 'single' ? (
          <div
            id="single-import-panel"
            className="import-job-form__single-fields"
            role="tabpanel"
            aria-labelledby="single-import-tab"
          >
            <div className="import-job-form__field">
              <div className="import-job-form__label-row">
                <label htmlFor="import-job-external-id">
                  外部编号 <span>自动生成</span>
                </label>
                <button
                  className="import-job-form__regenerate-id"
                  type="button"
                  disabled={isFormDisabled}
                  onClick={() => {
                    setExternalId(createExternalId())
                  }}
                >
                  重新生成
                </button>
              </div>
              <input
                id="import-job-external-id"
                value={externalId}
                disabled={isFormDisabled}
                readOnly
                aria-describedby="import-job-external-id-help"
              />
              <small
                id="import-job-external-id-help"
                className="import-job-form__field-help"
              >
                使用 jd_ 前缀自动生成，创建成功后自动换成下一编号。
              </small>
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
          </div>
        ) : (
          <div
            id="batch-import-panel"
            className="batch-import-panel"
            role="tabpanel"
            aria-labelledby="batch-import-tab"
          >
            <div className="batch-import-panel__heading">
              <div>
                <strong>批量 JSON</strong>
                <p>
                  每条数据必须包含 title 和 raw_text；未提供 external_id 时前端会自动生成，也可保留来源系统原编号。
                </p>
              </div>
              <label
                className={`batch-import-file-picker${
                  isFormDisabled || isReadingFile ? ' is-disabled' : ''
                }`}
              >
                {isReadingFile ? '正在读取……' : '选择 JSON 文件'}
                <input
                  ref={batchFileInputRef}
                  type="file"
                  aria-label="选择 JSON 文件"
                  accept=".json,application/json"
                  disabled={isFormDisabled || isReadingFile}
                  onChange={(event) => {
                    void handleBatchFile(event.target.files?.[0])
                  }}
                />
              </label>
            </div>

            {batchFileName && (
              <p className="batch-import-panel__file" role="status">
                已读取文件：{batchFileName}
              </p>
            )}

            {batchFileError && <p role="alert">{batchFileError}</p>}

            <label htmlFor="import-job-batch-json">岗位 JSON</label>
            <textarea
              id="import-job-batch-json"
              value={batchText}
              onChange={(event) => {
                setBatchText(event.target.value)
                setBatchFileName('')
                setBatchFileError('')
                setAcceptedResult(null)
                setSubmitState('idle')
                setSubmitError('')

                if (batchFileInputRef.current) {
                  batchFileInputRef.current.value = ''
                }
              }}
              disabled={isFormDisabled || isReadingFile}
              rows={12}
              spellCheck={false}
              aria-describedby="batch-import-help"
              placeholder={BATCH_TEMPLATE}
              required
            />

            <details className="batch-import-template">
              <summary>查看 JSON 格式示例</summary>
              <pre>{BATCH_TEMPLATE}</pre>
            </details>

            <div id="batch-import-help" className="batch-import-validation">
              {!batchText.trim() ? (
                <p>等待输入批量岗位数据。</p>
              ) : batchResult.issues.length > 0 ? (
                <div role="alert">
                  <strong>
                    发现 {batchResult.issues.length} 个校验问题
                  </strong>
                  <ul>
                    {batchResult.issues.slice(0, 6).map((issue) => (
                      <li key={issue}>{issue}</li>
                    ))}
                  </ul>
                  {batchResult.issues.length > 6 && (
                    <p>
                      另有 {batchResult.issues.length - 6} 个问题，请继续检查源文件。
                    </p>
                  )}
                </div>
              ) : (
                <p role="status">
                  校验通过，共 {batchResult.items.length} 条岗位可提交。
                </p>
              )}
            </div>

            {previewItems.length > 0 && batchResult.issues.length === 0 && (
              <div className="batch-import-preview">
                <div className="batch-import-preview__heading">
                  <strong>提交预览</strong>
                  <span>
                    展示前 {previewItems.length} 条 / 共 {batchResult.items.length} 条
                  </span>
                </div>
                <ul>
                  {previewItems.map((item) => (
                    <li key={item.external_id}>
                      <div>
                        <strong>{item.title}</strong>
                        <code>{item.external_id}</code>
                      </div>
                      <span>{item.company ?? '未填写公司'}</span>
                      <span>{item.location ?? '未填写地点'}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        <button
          type="submit"
          disabled={
            isFormDisabled ||
            isReadingFile ||
            (mode === 'batch' && isBatchInvalid)
          }
        >
          {isSubmitting
            ? '正在创建任务……'
            : mode === 'batch'
              ? `创建批量导入任务（${batchResult.items.length} 条）`
              : '创建导入任务'}
        </button>
      </form>

      {submitState === 'error' && submitError && (
        <p role="alert">创建失败：{submitError}</p>
      )}

      {acceptedResult && (
        <div className="import-job-form__success" role="status">
          <h4>
            {acceptedResult.mode === 'batch'
              ? '批量导入任务已创建'
              : '导入任务已创建'}
          </h4>
          <p>
            任务编号：<code>{acceptedResult.task.task_id}</code>
          </p>
          <p>
            本次提交 {acceptedResult.submittedCount} 条，服务已接收{' '}
            {acceptedResult.task.accepted_count} 条，已拒绝{' '}
            {acceptedResult.task.rejected_count} 条；任务列表已自动刷新。
          </p>
        </div>
      )}
    </section>
  )
}
