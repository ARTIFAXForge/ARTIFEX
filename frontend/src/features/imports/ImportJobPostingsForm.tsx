import { ThemedSelect } from '../../components/forms/ThemedSelect'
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
import { useUiLanguage } from '../../i18n/uiLanguage'

type ImportJobPostingsFormProps = {
  source: {
    source_id: string
    name: string
  }
  /** 提交被受理后回调；抽屉随即关闭，摘要交给父页面展示，否则会随本组件同帧卸载。 */
  onAccepted: (summary: ImportAcceptedSummary) => void
}

type SubmitState = 'idle' | 'submitting' | 'error'
type ImportMode = 'single' | 'batch'

type AcceptedResult = {
  task: ImportTaskAccepted
  submittedCount: number
  mode: ImportMode
}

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
  const { english, text } = useUiLanguage()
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
        <span>{value ? formatDateTimeLabel(value) : text('年 / 月 / 日 --:--', 'YYYY / MM / DD --:--')}</span>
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
          aria-label={text('选择发布时间', 'Choose publication time')}
        >
          <div className="import-date-picker__header">
            <button
              type="button"
              aria-label={text('上一个月', 'Previous month')}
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
              {english ? new Intl.DateTimeFormat('en-US', { month: 'long', year: 'numeric' }).format(viewMonth) : `${viewMonth.getFullYear()}年${viewMonth.getMonth() + 1}月`}
            </strong>
            <button
              type="button"
              aria-label={text('下一个月', 'Next month')}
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
            {(english ? ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'] : ['一', '二', '三', '四', '五', '六', '日']).map((day) => (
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
                aria-label={english ? new Intl.DateTimeFormat('en-US', { dateStyle: 'long' }).format(date) : `${date.getFullYear()}年${date.getMonth() + 1}月${date.getDate()}日`}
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
            <span>{text('时间', 'Time')}</span>
            <ThemedSelect
              aria-label={text('小时', 'Hour')}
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
            </ThemedSelect>
            <span>:</span>
            <ThemedSelect
              aria-label={text('分钟', 'Minute')}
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
            </ThemedSelect>
          </div>

          <div className="import-date-picker__footer">
            <button
              type="button"
              onClick={() => {
                onChange('')
                setIsOpen(false)
              }}
            >
              {text('清除', 'Clear')}
            </button>
            <button type="button" onClick={setToday}>
              {text('今天', 'Today')}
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
    return error.message
  }

  if (error instanceof TypeError) {
    return '数据服务暂不可用，请稍后重试'
  }

  if (error instanceof Error) {
    return error.message
  }

  return fallbackMessage
}

export type ImportAcceptedSummary = {
  submittedCount: number
  acceptedCount: number
  rejectedCount: number
}

export function ImportJobPostingsForm({
  source,
  onAccepted,
}: ImportJobPostingsFormProps) {
  const { text } = useUiLanguage()
  const [mode, setMode] = useState<ImportMode>('single')
  const [externalId, setExternalId] = useState(createExternalId)
  const [rawJd, setRawJd] = useState('')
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
      setBatchFileError(text('请选择有效的批量数据文件', 'Choose a valid batch data file'))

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
      setBatchFileError(text('无法读取该文件，请重新选择', 'Unable to read this file. Choose it again.'))
    } finally {
      setIsReadingFile(false)
    }
  }

  function getSingleItem(): RawJobPostingInput | null {
    const normalizedExternalId = externalId.trim()
    const normalizedRawJd = rawJd.trim()
    const normalizedUrl = url.trim()

    if (!normalizedRawJd) {
      setSubmitState('error')
      setSubmitError(text('请填写岗位描述', 'Enter the job description'))
      return null
    }

    return {
      external_id: normalizedExternalId,
      raw_jd: normalizedRawJd,
      url: normalizedUrl || null,
      published_at: publishedAt
        ? new Date(publishedAt).toISOString()
        : null,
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
        setSubmitError(text('请选择批量数据文件', 'Choose a batch data file'))
        return
      }

      if (batchResult.issues.length > 0 || batchResult.items.length === 0) {
        setSubmitState('error')
        setSubmitError(text('批量数据校验未通过，请先修正下方问题', 'Batch validation failed. Fix the issues below.'))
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
        setRawJd('')
        setUrl('')
        setPublishedAt('')
      } else {
        setBatchText('')
        setBatchFileName('')

        if (batchFileInputRef.current) {
          batchFileInputRef.current.value = ''
        }
      }

      onAccepted({
        submittedCount: items.length,
        acceptedCount: task.accepted_count,
        rejectedCount: task.rejected_count,
      })
    } catch (error: unknown) {
      if (controller.signal.aborted) {
        return
      }

      setSubmitState('error')
      setSubmitError(
        getErrorMessage(error, text('创建导入任务时发生未知错误', 'An unknown error occurred while creating the import task')),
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
          <h3 id="import-job-form-heading">{text('导入岗位', 'Import jobs')}</h3>
        </div>
      </header>

      <div
        className="import-job-form__mode"
        role="tablist"
        aria-label={text('导入方式', 'Import method')}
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
          {text('单条录入', 'Single entry')}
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
          {text('批量导入', 'Batch import')}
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
          aria-label={text('当前导入数据源', 'Current import data source')}
        >
          <span>{text('当前数据源', 'Current data source')}</span>
          <strong>{source.name}</strong>
        </div>

        {mode === 'single' ? (
          <div
            id="single-import-panel"
            className="import-job-form__single-fields"
            role="tabpanel"
            aria-labelledby="single-import-tab"
          >
            <div className="import-job-form__field">
              <label htmlFor="import-job-url">
                {text('来源地址', 'Source URL')} <span>{text('选填', 'Optional')}</span>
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
                {text('发布时间', 'Publication time')} <span>{text('选填', 'Optional')}</span>
              </label>
              <ImportDateTimePicker
                id="import-job-published-at"
                value={publishedAt}
                onChange={setPublishedAt}
                disabled={isFormDisabled}
              />
            </div>

            <div className="import-job-form__field import-job-form__field--wide">
              <label htmlFor="import-job-raw-jd">{text('岗位描述', 'Job description')}</label>
              <textarea
                id="import-job-raw-jd"
                value={rawJd}
                onChange={(event) => {
                  setRawJd(event.target.value)
                }}
                disabled={isFormDisabled}
                rows={7}
                placeholder={text('粘贴岗位职责、任职要求、技能要求等完整内容', 'Paste the complete responsibilities, qualifications, and skill requirements')}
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
                <strong>{text('批量导入', 'Batch import')}</strong>
                <p>
                  {text('每条数据必须包含岗位描述；公司、来源地址和发布时间可选。', 'Every item must include a job description; company, source URL, and publication time are optional.')}
                </p>
              </div>
              <label
                className={`batch-import-file-picker${
                  isFormDisabled || isReadingFile ? ' is-disabled' : ''
                }`}
              >
                {isReadingFile ? text('正在读取……', 'Reading…') : text('选择数据文件', 'Choose data file')}
                <input
                  ref={batchFileInputRef}
                  type="file"
                  aria-label={text('选择批量数据文件', 'Choose batch data file')}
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
                {text('已读取文件：', 'File loaded: ')}{batchFileName}
              </p>
            )}

            {batchFileError && <p role="alert">{batchFileError}</p>}

            <div id="batch-import-help" className="batch-import-validation">
              {!batchText.trim() ? (
                <p>{text('请选择批量数据文件。', 'Choose a batch data file.')}</p>
              ) : batchResult.issues.length > 0 ? (
                <div role="alert">
                  <strong>
                    {text('发现', 'Found')} {batchResult.issues.length} {text('个校验问题', 'validation issues')}
                  </strong>
                  <ul>
                    {batchResult.issues.slice(0, 6).map((issue) => (
                      <li key={issue}>{issue}</li>
                    ))}
                  </ul>
                  {batchResult.issues.length > 6 && (
                    <p>
                      {batchResult.issues.length - 6} {text('个问题未显示，请继续检查源文件。', 'more issues are not shown; continue reviewing the source file.')}
                    </p>
                  )}
                </div>
              ) : (
                <p role="status">
                  {text('校验通过，共', 'Validation passed.')} {batchResult.items.length} {text('条岗位可提交。', 'jobs are ready to submit.')}
                </p>
              )}
            </div>

            {previewItems.length > 0 && batchResult.issues.length === 0 && (
              <div className="batch-import-preview">
                <div className="batch-import-preview__heading">
                  <strong>{text('提交预览', 'Submission preview')}</strong>
                  <span>
                    {text('展示前', 'Showing first')} {previewItems.length} / {batchResult.items.length}
                  </span>
                </div>
                <ul>
                  {previewItems.map((item) => (
                    <li key={`${item.external_id}:${item.raw_jd.slice(0, 40)}`}>
                      <div>
                        <strong>{text('岗位描述', 'Job description')}</strong>
                      </div>
                      <span title={item.raw_jd}>
                        {item.raw_jd.slice(0, 80)}
                        {item.raw_jd.length > 80 ? '…' : ''}
                      </span>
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
            ? text('正在创建任务……', 'Creating task…')
            : mode === 'batch'
              ? `${text('创建批量导入任务', 'Create batch import task')} (${batchResult.items.length})`
              : text('创建导入任务', 'Create import task')}
        </button>
      </form>

      {submitState === 'error' && submitError && (
        <p role="alert">{text('创建失败：', 'Creation failed: ')}{submitError}</p>
      )}

      {acceptedResult && (
        <div className="import-job-form__success" role="status">
          <h4>
            {acceptedResult.mode === 'batch'
              ? text('批量导入任务已创建', 'Batch import task created')
              : text('导入任务已创建', 'Import task created')}
          </h4>
          <p>
            {text('本次提交', 'Submitted')} {acceptedResult.submittedCount};{' '}
            {text('服务已接收', 'accepted')} {acceptedResult.task.accepted_count};{' '}
            {text('已拒绝', 'rejected')} {acceptedResult.task.rejected_count}.{' '}
            {text(
              '新任务已排在导入队列末尾，任务列表已自动刷新。',
              'The new task was added to the end of the import queue and the task list refreshed automatically.',
            )}
          </p>
        </div>
      )}
    </section>
  )
}
