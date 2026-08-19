import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
} from 'react'
import { ApiRequestError } from '../../api/client'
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

type CalendarCell = {
  date: Date
  isCurrentMonth: boolean
}

function padDatePart(value: number): string {
  return String(value).padStart(2, '0')
}

function parseLocalDateTime(value: string): Date | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(value)

  if (!match) {
    return null
  }

  const [, year, month, day, hour, minute] = match
  const date = new Date(
    Number(year),
    Number(month) - 1,
    Number(day),
    Number(hour),
    Number(minute),
  )

  if (
    date.getFullYear() !== Number(year) ||
    date.getMonth() !== Number(month) - 1 ||
    date.getDate() !== Number(day) ||
    date.getHours() !== Number(hour) ||
    date.getMinutes() !== Number(minute)
  ) {
    return null
  }

  return date
}

function formatLocalDateTime(date: Date): string {
  return `${date.getFullYear()}-${padDatePart(date.getMonth() + 1)}-${padDatePart(
    date.getDate(),
  )}T${padDatePart(date.getHours())}:${padDatePart(date.getMinutes())}`
}

function formatDateTimeLabel(value: string): string {
  const date = parseLocalDateTime(value)

  if (!date) {
    return '年 / 月 / 日 --:--'
  }

  return `${date.getFullYear()}/${padDatePart(date.getMonth() + 1)}/${padDatePart(
    date.getDate(),
  )} ${padDatePart(date.getHours())}:${padDatePart(date.getMinutes())}`
}

function startOfMonth(date: Date): Date {
  return new Date(date.getFullYear(), date.getMonth(), 1)
}

function isSameDay(left: Date | null, right: Date): boolean {
  return Boolean(
    left &&
      left.getFullYear() === right.getFullYear() &&
      left.getMonth() === right.getMonth() &&
      left.getDate() === right.getDate(),
  )
}

function getCalendarCells(viewMonth: Date): CalendarCell[] {
  const year = viewMonth.getFullYear()
  const month = viewMonth.getMonth()
  const firstDay = new Date(year, month, 1)
  const firstDayOffset = (firstDay.getDay() + 6) % 7
  const daysInMonth = new Date(year, month + 1, 0).getDate()
  const cellCount = Math.ceil((firstDayOffset + daysInMonth) / 7) * 7

  return Array.from({ length: cellCount }, (_, index) => {
    const date = new Date(year, month, index - firstDayOffset + 1)

    return {
      date,
      isCurrentMonth: date.getMonth() === month,
    }
  })
}

type ImportDateTimePickerProps = {
  id: string
  value: string
  onChange: (value: string) => void
  disabled?: boolean
}

function ImportDateTimePicker({
  id,
  value,
  onChange,
  disabled = false,
}: ImportDateTimePickerProps) {
  const pickerRef = useRef<HTMLDivElement | null>(null)
  const selectedDate = parseLocalDateTime(value)
  const [isOpen, setIsOpen] = useState(false)
  const [viewMonth, setViewMonth] = useState(() =>
    startOfMonth(selectedDate ?? new Date()),
  )
  const calendarCells = useMemo(
    () => getCalendarCells(viewMonth),
    [viewMonth],
  )
  const activeDate = selectedDate ?? new Date()

  useEffect(() => {
    if (!isOpen) {
      return
    }

    const handlePointerDown = (event: PointerEvent) => {
      if (!pickerRef.current?.contains(event.target as Node)) {
        setIsOpen(false)
      }
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setIsOpen(false)
      }
    }

    document.addEventListener('pointerdown', handlePointerDown)
    document.addEventListener('keydown', handleKeyDown)

    return () => {
      document.removeEventListener('pointerdown', handlePointerDown)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [isOpen])

  function updateDate(date: Date) {
    const nextDate = new Date(date)
    nextDate.setHours(activeDate.getHours(), activeDate.getMinutes(), 0, 0)
    onChange(formatLocalDateTime(nextDate))
    setViewMonth(startOfMonth(nextDate))
  }

  function updateTime(hour: number, minute: number) {
    const nextDate = new Date(activeDate)
    nextDate.setHours(hour, minute, 0, 0)
    onChange(formatLocalDateTime(nextDate))
  }

  function setToday() {
    const today = new Date()
    today.setSeconds(0, 0)
    onChange(formatLocalDateTime(today))
    setViewMonth(startOfMonth(today))
  }

  return (
    <div className="import-date-picker" ref={pickerRef}>
      <button
        id={id}
        className={`import-date-picker__trigger${value ? '' : ' is-empty'}`}
        type="button"
        aria-haspopup="dialog"
        aria-expanded={isOpen}
        disabled={disabled}
        onClick={() => {
          if (!isOpen) {
            setViewMonth(startOfMonth(parseLocalDateTime(value) ?? new Date()))
          }
          setIsOpen((open) => !open)
        }}
      >
        <span>{formatDateTimeLabel(value)}</span>
        <svg
          aria-hidden="true"
          className="import-date-picker__icon"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.8"
        >
          <rect x="3.5" y="5" width="17" height="15" rx="2" />
          <path d="M7 3.5v3M17 3.5v3M3.5 9h17" />
        </svg>
      </button>

      {isOpen && (
        <div
          className="import-date-picker__popover"
          role="dialog"
          aria-label="选择发布时间"
        >
          <div className="import-date-picker__header">
            <button
              type="button"
              aria-label="上一个月"
              onClick={() => {
                setViewMonth(
                  (month) =>
                    new Date(month.getFullYear(), month.getMonth() - 1, 1),
                )
              }}
            >
              ‹
            </button>
            <strong>
              {viewMonth.getFullYear()}年{viewMonth.getMonth() + 1}月
            </strong>
            <button
              type="button"
              aria-label="下一个月"
              onClick={() => {
                setViewMonth(
                  (month) =>
                    new Date(month.getFullYear(), month.getMonth() + 1, 1),
                )
              }}
            >
              ›
            </button>
          </div>

          <div className="import-date-picker__weekdays" aria-hidden="true">
            {['一', '二', '三', '四', '五', '六', '日'].map((day) => (
              <span key={day}>{day}</span>
            ))}
          </div>

          <div className="import-date-picker__days" role="grid">
            {calendarCells.map(({ date, isCurrentMonth }) => (
              <button
                key={date.toISOString()}
                className={`import-date-picker__day${
                  isCurrentMonth ? '' : ' is-adjacent'
                }${isSameDay(selectedDate, date) ? ' is-selected' : ''}${
                  isSameDay(new Date(), date) ? ' is-today' : ''
                }`}
                type="button"
                role="gridcell"
                aria-label={`${date.getFullYear()}年${date.getMonth() + 1}月${date.getDate()}日`}
                aria-pressed={isSameDay(selectedDate, date)}
                onClick={() => {
                  updateDate(date)
                }}
              >
                {date.getDate()}
              </button>
            ))}
          </div>

          <div className="import-date-picker__time">
            <span>时间</span>
            <select
              aria-label="小时"
              value={padDatePart(activeDate.getHours())}
              onChange={(event) => {
                updateTime(Number(event.target.value), activeDate.getMinutes())
              }}
            >
              {Array.from({ length: 24 }, (_, hour) => (
                <option key={hour} value={padDatePart(hour)}>
                  {padDatePart(hour)}
                </option>
              ))}
            </select>
            <span>:</span>
            <select
              aria-label="分钟"
              value={padDatePart(activeDate.getMinutes())}
              onChange={(event) => {
                updateTime(activeDate.getHours(), Number(event.target.value))
              }}
            >
              {Array.from({ length: 60 }, (_, minute) => (
                <option key={minute} value={padDatePart(minute)}>
                  {padDatePart(minute)}
                </option>
              ))}
            </select>
          </div>

          <div className="import-date-picker__footer">
            <button
              type="button"
              onClick={() => {
                onChange('')
                setIsOpen(false)
              }}
            >
              清除
            </button>
            <button type="button" onClick={setToday}>
              今天
            </button>
          </div>
        </div>
      )}
    </div>
  )
}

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
              <ImportDateTimePicker
                id="import-job-published-at"
                value={publishedAt}
                onChange={setPublishedAt}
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
