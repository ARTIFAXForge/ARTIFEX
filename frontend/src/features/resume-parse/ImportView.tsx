import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type CSSProperties,
  type DragEvent,
} from 'react'
import { ApiRequestError, getApiRequestContext } from '../../api/client.ts'
import { getTodayStats, searchGraphJobs, uploadParseFiles } from './api.ts'
import {
  fileTypeBadge,
  formatFileSize,
  formatPercent,
  formatSeconds,
  formatSnapshotNotice,
  isOcrFile,
  maxUploadBatchCount,
  maxUploadFileMegabytes,
  unknownValueText,
  uploadAcceptAttribute,
  validateUploadFile,
} from './format.ts'
import { readParseSettings, writeParseSettings } from './parseSettings.ts'
import type { GraphJob, ParseSettings, TodayStats } from './types.ts'
import './ImportView.css'

export type ImportViewProps = {
  canManage: boolean
  /** 上传受理成功后跳转解析队列（UI-W1 行为）。 */
  onUploaded: () => void
  /** 今日概览返回待校对数后同步 Tab 角标。 */
  onReviewCountChange: (count: number) => void
  onOpenMobile: () => void
  /**
   * 上传是否进行中。壳层据此拦截切换工作区、退出登录与离开路由——上传现在只
   * 存在于本页，这个上报是那道保护唯一的输入。
   */
  onUploadPendingChange?: (pending: boolean) => void
}

/** 滑杆区间（设计稿：80–99，默认 90%）。 */
const thresholdMin = 80
const thresholdMax = 99

/**
 * 阈值文案。写成常量而不是折行的 JSX，避免换行缩进被渲染成多余空白。
 */
const thresholdNote =
  '低于阈值的简历进入待校对。阈值在提交时固化到本次解析任务上，之后再改这里不影响已提交的任务。'

/** 岗位下拉一次拉取的条数；超出部分要用搜索缩小范围，不能假装是全部。 */
const jobPageSize = 20

/** 「暂不关联岗位」的显式选项值。空串同时也是 select 的未选中值。 */
const noTargetJobValue = ''

function requestErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiRequestError) return error.message || fallback
  return fallback
}

type SelectedFile = {
  id: string
  /** 保留浏览器原始 File，真实 multipart 上传必须使用其中的二进制内容。 */
  file: File
  name: string
  size: number
  /** validateUploadFile 的失败原因；null = 可解析。 */
  error: string | null
}

let fileEntrySeq = 0

/** UI-W1 批量导入：左栏拖拽上传 + 右栏解析设置与今日概览。 */
export function ImportView({
  canManage,
  onUploadPendingChange,
  onUploaded,
  onReviewCountChange,
  onOpenMobile,
}: ImportViewProps) {
  const [files, setFiles] = useState<SelectedFile[]>([])
  // 解析设置是本机偏好：进入页面就读回上次这台机器上的选择（按工作区隔离），
  // 每次改动即时写回。真正生效的设置仍由后端固化在本次 parse run 上。
  const [settings, setSettings] = useState<ParseSettings>(() =>
    readParseSettings(),
  )
  const [jobs, setJobs] = useState<GraphJob[]>([])
  const [jobTotal, setJobTotal] = useState<number | null>(null)
  const [jobQuery, setJobQuery] = useState('')
  const [jobsError, setJobsError] = useState('')
  const [stats, setStats] = useState<TodayStats | null>(null)
  const [statsError, setStatsError] = useState('')
  const [submitting, setSubmitting] = useState(false)
  // 组件被卸载时必须清零，否则上传中途离开会把导航永久锁住。
  useEffect(() => {
    onUploadPendingChange?.(submitting)
    return () => onUploadPendingChange?.(false)
  }, [onUploadPendingChange, submitting])
  const [uploadError, setUploadError] = useState('')
  const [dragActive, setDragActive] = useState(false)
  const fileInputRef = useRef<HTMLInputElement>(null)
  // 上传是唯一会跨越导航的长请求：离开页面 / 切换工作区 / 卸载组件时必须取消，
  // 否则旧请求回来后会把用户导航回一个他已经离开的工作区的队列。
  const uploadControllerRef = useRef<AbortController | null>(null)
  const workspaceAtMountRef = useRef(getApiRequestContext().workspaceId ?? null)

  useEffect(() => {
    const controller = new AbortController()
    let disposed = false
    getTodayStats(controller.signal)
      .then((data) => {
        if (disposed) return
        setStats(data)
        onReviewCountChange(data.pending_review)
      })
      .catch((error: unknown) => {
        if (disposed) return
        setStatsError(requestErrorMessage(error, '今日概览加载失败，请稍后重试'))
      })
    return () => {
      disposed = true
      controller.abort()
    }
  }, [onReviewCountChange])

  useEffect(() => {
    const controller = new AbortController()
    searchGraphJobs(jobQuery, {
      page: 1,
      pageSize: jobPageSize,
      signal: controller.signal,
    })
      .then((page) => {
        setJobs(page.items)
        setJobTotal(page.total)
        setJobsError('')
        // 关联岗位是可选的，绝不替用户挑一个。上次记住的岗位如果不在当前
        // 结果里也保留：它可能只是没出现在这一页，用户没改过就不该被清空。
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setJobsError(requestErrorMessage(error, '岗位列表加载失败，请稍后重试'))
      })
    return () => controller.abort()
  }, [jobQuery])

  // 卸载时取消仍在进行的上传：请求本身作废，回调也就不会再改已卸载组件的状态。
  useEffect(
    () => () => {
      uploadControllerRef.current?.abort()
      uploadControllerRef.current = null
    },
    [],
  )

  // 上传进行中时拦截关闭 / 刷新标签页，让浏览器弹出原生确认。
  useEffect(() => {
    if (!submitting) return
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [submitting])

  const updateSettings = useCallback((patch: Partial<ParseSettings>) => {
    setSettings((prev) => {
      const next = { ...prev, ...patch }
      writeParseSettings(next)
      return next
    })
  }, [])

  const addFiles = useCallback((incoming: File[]) => {
    if (incoming.length === 0) return
    setFiles((prev) => {
      const next = [...prev]
      for (const file of incoming) {
        let error = validateUploadFile(file)
        if (!error && next.length >= maxUploadBatchCount) {
          error = `超过单次 ${maxUploadBatchCount} 份上限`
        }
        fileEntrySeq += 1
        next.push({
          id: `f_${fileEntrySeq}`,
          file,
          name: file.name,
          size: file.size,
          error,
        })
      }
      return next
    })
    setUploadError('')
  }, [])

  const handleInputChange = (event: ChangeEvent<HTMLInputElement>) => {
    addFiles(Array.from(event.target.files ?? []))
    event.target.value = ''
  }

  const handleDragOver = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    setDragActive(true)
  }

  const handleDragLeave = () => setDragActive(false)

  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    setDragActive(false)
    addFiles(Array.from(event.dataTransfer.files))
  }

  const removeFile = (id: string) => {
    setFiles((prev) => prev.filter((file) => file.id !== id))
  }

  const clearFiles = () => {
    setFiles([])
  }

  const validFiles = files.filter((file) => file.error === null)
  const totalBytes = files.reduce((sum, file) => sum + file.size, 0)
  const thresholdValue = Math.round(settings.auto_confirm_threshold * 100)
  const thresholdFill =
    ((thresholdValue - thresholdMin) / (thresholdMax - thresholdMin)) * 100

  const handleStartParse = async () => {
    if (validFiles.length === 0 || !canManage || submitting) return
    const controller = new AbortController()
    uploadControllerRef.current?.abort()
    uploadControllerRef.current = controller
    setSubmitting(true)
    setUploadError('')
    try {
      const receipt = await uploadParseFiles(
        validFiles.map((entry) => entry.file),
        settings,
        controller.signal,
      )
      if (controller.signal.aborted) return
      // 上传期间切过工作区：这份回执属于旧工作区，不能拿它把用户导航回去。
      if ((getApiRequestContext().workspaceId ?? null) !== workspaceAtMountRef.current) {
        setUploadError('工作区已切换，本次上传结果请在原工作区的解析队列中查看。')
        return
      }
      if (receipt.rejected.length === 0) {
        onUploaded()
        return
      }

      // 后端逐份受理，部分失败时移除已受理项，失败项保留并展示真实原因，
      // 避免用户下一次点击时重复上传已成功的文件。
      const rejectionReasons = new Map<string, string[]>()
      for (const rejection of receipt.rejected) {
        const reasons = rejectionReasons.get(rejection.file_name) ?? []
        reasons.push(rejection.reason)
        rejectionReasons.set(rejection.file_name, reasons)
      }
      setFiles((previous) =>
        previous.flatMap((entry) => {
          if (entry.error !== null) return [entry]
          const reasons = rejectionReasons.get(entry.name)
          const reason = reasons?.shift()
          return reason === undefined ? [] : [{ ...entry, error: reason }]
        }),
      )
      const details = receipt.rejected
        .map(({ file_name, reason }) => `${file_name}：${reason}`)
        .join('；')
      setUploadError(
        `上传完成：已受理 ${receipt.accepted} 份，失败 ${receipt.rejected.length} 份。${details}`,
      )
    } catch (error) {
      if (controller.signal.aborted) return
      setUploadError(requestErrorMessage(error, '上传受理失败，请稍后重试'))
    } finally {
      if (uploadControllerRef.current === controller) {
        uploadControllerRef.current = null
      }
      if (!controller.signal.aborted) setSubmitting(false)
    }
  }

  const handleJobChange = (event: ChangeEvent<HTMLSelectElement>) => {
    if (event.target.value === noTargetJobValue) {
      updateSettings({ target_job_id: null, target_job_name: null })
      return
    }
    const job = jobs.find((item) => item.id === event.target.value) ?? null
    updateSettings({
      target_job_id: job?.id ?? null,
      target_job_name: job?.name ?? null,
    })
  }

  const selectedJobMissing =
    settings.target_job_id !== null &&
    !jobs.some((job) => job.id === settings.target_job_id)
  const jobsTruncated = jobTotal !== null && jobTotal > jobs.length

  return (
    <div className="rpx-import">
      <section className="rpx-import-left" aria-label="批量导入">
        <div
          className={`rpx-import-dropzone${dragActive ? ' is-dragover' : ''}`}
          onDragOver={handleDragOver}
          onDragLeave={handleDragLeave}
          onDrop={handleDrop}
        >
          <div className="rpx-import-dropzone__icon rpx-mono" aria-hidden="true">
            ↑
          </div>
          <p className="rpx-import-dropzone__title">
            拖拽简历文件到此处，或{' '}
            <button
              type="button"
              className="rpx-link"
              onClick={() => fileInputRef.current?.click()}
            >
              点击选择文件
            </button>
          </p>
          <p className="rpx-import-dropzone__hint rpx-mono">
            {`PDF · DOCX · TXT · MD · JPEG · PNG · TIF · TIFF · WebP${'　'}单文件 ≤ ${maxUploadFileMegabytes}MB${'　'}单次 ≤ ${maxUploadBatchCount} 份`}
          </p>
          <input
            ref={fileInputRef}
            className="rpx-import-dropzone__input"
            type="file"
            multiple
            accept={uploadAcceptAttribute}
            aria-label="选择简历文件"
            onChange={handleInputChange}
          />
        </div>

        {files.length > 0 && (
          <section className="rpx-import-files rpx-card" aria-label="已选文件">
            <header className="rpx-import-files__head">
              <span className="rpx-import-files__title">
                已选 {files.length} 个文件
              </span>
              <span className="rpx-import-files__total rpx-mono">
                共 {formatFileSize(totalBytes)}
              </span>
              <button
                type="button"
                className="rpx-link rpx-import-files__clear"
                onClick={clearFiles}
              >
                清空
              </button>
            </header>
            <ul className="rpx-import-files__list">
              {files.map((file) => (
                <li key={file.id} className="rpx-import-file">
                  <span className="rpx-import-file__badge rpx-mono">
                    {fileTypeBadge(file.name)}
                  </span>
                  <span className="rpx-import-file__name">{file.name}</span>
                  {isOcrFile(file.name) && (
                    <span className="rpx-import-file__ocr rpx-mono">
                      将走 OCR
                    </span>
                  )}
                  {file.error && (
                    <span className="rpx-import-file__error">{file.error}</span>
                  )}
                  <span className="rpx-import-file__size rpx-mono">
                    {formatFileSize(file.size)}
                  </span>
                  <button
                    type="button"
                    className="rpx-import-file__remove"
                    aria-label={`移除 ${file.name}`}
                    onClick={() => removeFile(file.id)}
                  >
                    ✕
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}

        <div className="rpx-import-actions">
          <button
            type="button"
            className="rpx-btn rpx-btn--primary rpx-import-actions__start"
            disabled={validFiles.length === 0 || !canManage || submitting}
            onClick={() => void handleStartParse()}
          >
            开始解析（{validFiles.length}）
          </button>
          {uploadError && (
            <span className="rpx-import-actions__error" role="alert">
              {uploadError}
            </span>
          )}
        </div>

        <p className="rpx-import-api rpx-mono">
          {'真实接口：POST /api/v1/resumes/parse　·　文件与解析设置批量提交'}
        </p>
        <p className="rpx-import-mobile rpx-mono">
          <button type="button" className="rpx-link" onClick={onOpenMobile}>
            移动端快速上传与确认 ›
          </button>
        </p>
      </section>

      <aside className="rpx-import-side">
        <section className="rpx-import-card" aria-label="解析设置">
          <h2 className="rpx-import-card__title">解析设置</h2>
          <div className="rpx-import-setting">
            <label className="rpx-import-setting__label" htmlFor="rpx-import-job">
              预关联目标岗位
            </label>
            <input
              type="search"
              className="rpx-import-setting__search"
              placeholder="搜索岗位名称…"
              aria-label="搜索岗位"
              value={jobQuery}
              onChange={(event) => setJobQuery(event.target.value)}
            />
            <span className="rpx-import-select">
              <select
                id="rpx-import-job"
                className="rpx-import-select__control"
                value={settings.target_job_id ?? noTargetJobValue}
                onChange={handleJobChange}
              >
                {/* 关联岗位是可选项，且默认就是「不关联」——绝不替用户选中第一条。 */}
                <option value={noTargetJobValue}>暂不关联岗位</option>
                {selectedJobMissing && (
                  <option value={settings.target_job_id ?? noTargetJobValue}>
                    {settings.target_job_name ?? settings.target_job_id}（不在当前结果中）
                  </option>
                )}
                {jobs.map((job) => (
                  <option key={job.id} value={job.id}>{job.name}</option>
                ))}
              </select>
              <span className="rpx-import-select__arrow" aria-hidden="true">▾</span>
            </span>
          </div>
          {jobsTruncated && (
            <p className="rpx-import-setting__notice" role="status">
              {`共 ${jobTotal} 个已发布岗位，这里只列出前 ${jobs.length} 个；请用搜索缩小范围。`}
            </p>
          )}
          {jobs.length === 0 && !jobsError && (
            <p className="rpx-import-setting__notice" role="status">
              没有匹配的已发布岗位
            </p>
          )}
          {jobsError && <p className="rpx-import-setting__notice" role="alert">{jobsError}</p>}
          <div className="rpx-import-setting">
            <span className="rpx-import-setting__label" id="rpx-import-normalize-label">
              技能归一（对齐岗位图谱）
            </span>
            <button
              type="button"
              role="switch"
              aria-checked={settings.normalize_skills}
              aria-labelledby="rpx-import-normalize-label"
              className={`rpx-import-switch${settings.normalize_skills ? ' is-on' : ''}`}
              onClick={() => updateSettings({ normalize_skills: !settings.normalize_skills })}
            >
              <span className="rpx-import-switch__knob" />
            </button>
          </div>
          <div className="rpx-import-setting">
            <span className="rpx-import-setting__label" id="rpx-import-guard-label">
              幻觉防控 · 证据交叉验证
            </span>
            <button
              type="button"
              role="switch"
              aria-checked={settings.hallucination_guard}
              aria-labelledby="rpx-import-guard-label"
              className={`rpx-import-switch${settings.hallucination_guard ? ' is-on' : ''}`}
              onClick={() => updateSettings({ hallucination_guard: !settings.hallucination_guard })}
            >
              <span className="rpx-import-switch__knob" />
            </button>
          </div>
          <div className="rpx-import-threshold">
            <div className="rpx-import-threshold__head">
              <span className="rpx-import-setting__label">自动入库阈值</span>
              <span className="rpx-import-threshold__value rpx-mono">
                ≥ {formatPercent(settings.auto_confirm_threshold)}
              </span>
            </div>
            <input
              type="range"
              className="rpx-import-slider"
              min={thresholdMin}
              max={thresholdMax}
              step={1}
              value={thresholdValue}
              aria-label="自动入库阈值"
              style={{ '--rpx-import-fill': `${thresholdFill}%` } as CSSProperties}
              onChange={(event) =>
                updateSettings({
                  auto_confirm_threshold: Number(event.target.value) / 100,
                })
              }
            />
            <p className="rpx-import-threshold__note">{thresholdNote}</p>
          </div>
        </section>

        <section
          className="rpx-import-card rpx-import-card--stats"
          aria-label="今日概览"
        >
          <h2 className="rpx-import-card__title">今日概览</h2>
          {stats ? (
            <div className="rpx-import-stats">
              <div className="rpx-import-stat">
                <span className="rpx-import-stat__value rpx-mono">
                  {stats.parsed_count}
                </span>
                <span className="rpx-import-stat__label">解析总量</span>
              </div>
              <div className="rpx-import-stat">
                <span className="rpx-import-stat__value rpx-import-stat__value--green rpx-mono">
                  {stats.success_rate === null
                    ? unknownValueText
                    : formatPercent(stats.success_rate)}
                </span>
                <span className="rpx-import-stat__label">提取成功率</span>
              </div>
              <div className="rpx-import-stat">
                <span className="rpx-import-stat__value rpx-mono">
                  {formatSeconds(stats.avg_seconds)}
                </span>
                <span className="rpx-import-stat__label">平均耗时</span>
              </div>
              <div className="rpx-import-stat">
                <span className="rpx-import-stat__value rpx-import-stat__value--amber rpx-mono">
                  {stats.pending_review}
                </span>
                <span className="rpx-import-stat__label">待校对</span>
              </div>
              {stats.snapshot_truncated && (
                <p className="rpx-import-stats__scope" role="status">
                  {formatSnapshotNotice(stats.snapshot_limit, '解析总量与成功率')}
                </p>
              )}
            </div>
          ) : statsError ? (
            <p className="rpx-error" role="alert">
              {statsError}
            </p>
          ) : (
            <p className="rpx-loading">加载中…</p>
          )}
        </section>
      </aside>
    </div>
  )
}
