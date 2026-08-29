import {
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type FormEvent,
} from 'react'
import { ApiRequestError } from '../../api/client.ts'
import * as resumeApi from './api.ts'
import {
  formatDateMD,
  formatPercent,
  maxUploadFileMegabytes,
  uploadAcceptAttribute,
  validateUploadFile,
} from './format.ts'
import type {
  GraphJob,
  MatchReport,
  ParseQueueItem,
  ReviewPatchInput,
  ReviewPatchResult,
  ReviewResume,
} from './types.ts'
import './MobileExperiencePage.css'

export type MobileExperiencePageProps = {
  /** 返回 B 端上传导入视图。 */
  onExit: () => void
}

type MobileStep = 1 | 2 | 3
type ReportTabKey = 'missing' | 'improve' | 'owned'
type SkillLevel = '了解' | '熟练' | '精通'

type MobilePatchInput = Omit<ReviewPatchInput, 'level'> & {
  level?: SkillLevel
}

const { addReviewSkill, patchReviewItem } = resumeApi

type FieldView = ReviewResume['basic_fields'][number] & {
  confirmed?: boolean
  derived?: boolean
  block_id?: string
}

type SkillView = ReviewResume['skill_groups'][number]['skills'][number] & {
  level?: SkillLevel | string | null
}

type QueueRuntime = ParseQueueItem & {
  progress?: number | null
  stage_label?: string | null
}

const skillLevels: ReadonlyArray<{ value: SkillLevel; label: string }> = [
  { value: '了解', label: '了解' },
  { value: '熟练', label: '熟练' },
  { value: '精通', label: '精通' },
]

/**
 * 移动端快速通道的固定解析设置：不预关联岗位，阈值略低于桌面端以减少中断。
 * 提交后由后端固化到这次 parse run 上，之后改不了；页面不再拿它去二次判断
 * 字段是否「低置信」——后端根本不产出字段级置信度。
 */
const mobileParseSettings = {
  target_job_id: null,
  target_job_name: null,
  normalize_skills: true,
  hallucination_guard: true,
  auto_confirm_threshold: 0.85,
}

const longPressMs = 500
const queuePollMs = 2_000
const maxQueuePolls = 60

const queueStatusLabel: Record<ParseQueueItem['status'], string> = {
  waiting: '排队中',
  parsing: '解析中',
  review: '待确认',
  confirmed: '已入库',
  failed: '解析失败',
}

function requestErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiRequestError) return error.message || fallback
  if (error instanceof Error && error.message) return error.message
  return fallback
}

/**
 * 校对写操作的乐观并发冲突：服务端 expected_revision 与当前版本不一致时返回
 * REVIEW_CONFLICT，说明这份简历在我们编辑期间被别人改过——必须重新拉取，
 * 绝不能覆盖。
 *
 * 只认这一个错误码。/resumes 的 409 还用于 REVIEW_PENDING、
 * MANUAL_ENTRY_INCOMPLETE、RESUME_NOT_REVIEWABLE 等完全不同的情况，
 * 把它们一律说成「已被其他操作更新」就是在编造原因。
 */
const reviewConflictCode = 'REVIEW_CONFLICT'

function isReviewConflict(error: unknown): boolean {
  return error instanceof ApiRequestError && error.code === reviewConflictCode
}

const conflictMessage =
  '这份简历已被其他操作更新，刚才的修改没有保存。已重新载入最新内容，请确认后重试。'

function isAbortError(error: unknown): boolean {
  return (
    error instanceof DOMException
      ? error.name === 'AbortError'
      : typeof error === 'object' &&
        error !== null &&
        'name' in error &&
        error.name === 'AbortError'
  )
}

function waitForNextPoll(signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(new DOMException('Aborted', 'AbortError'))
      return
    }
    const timer = window.setTimeout(resolve, queuePollMs)
    signal.addEventListener(
      'abort',
      () => {
        window.clearTimeout(timer)
        reject(new DOMException('Aborted', 'AbortError'))
      },
      { once: true },
    )
  })
}

/**
 * 待确认字段 = 后端说它还没被人确认过，且它不是「工作经历 3 段」这类摘要行。
 * 之前拿本地阈值去比字段置信度，而字段置信度恒为 null，这个分支从不成立。
 */
function fieldIsPending(field: FieldView): boolean {
  return field.confirmed !== true && field.derived !== true
}

function skillLevelLabel(level: SkillView['level']): string | null {
  return typeof level === 'string' ? level : null
}

/**
 * UI-M1/M2/M3 移动端三步流程。页面只呈现服务端返回的队列、校对、
 * 人才、匹配与学习计划状态；本地 state 仅负责请求中的瞬时 UI 状态。
 */
export function MobileExperiencePage({ onExit }: MobileExperiencePageProps) {
  const [step, setStep] = useState<MobileStep>(1)
  const [recent, setRecent] = useState<ParseQueueItem[]>([])
  const [recentLoading, setRecentLoading] = useState(true)
  const [m1Error, setM1Error] = useState('')
  const [uploading, setUploading] = useState(false)
  const [uploadStatus, setUploadStatus] = useState('')
  const [uploadProgress, setUploadProgress] = useState<number | null>(null)

  const [resumeId, setResumeId] = useState<string | null>(null)
  const [review, setReview] = useState<ReviewResume | null>(null)
  const [reviewLoading, setReviewLoading] = useState(false)
  const [reviewBusy, setReviewBusy] = useState('')
  const [reviewError, setReviewError] = useState('')

  const [talentId, setTalentId] = useState<string | null>(null)
  const [jobs, setJobs] = useState<GraphJob[]>([])
  const [jobTotal, setJobTotal] = useState<number | null>(null)
  const [jobsLoading, setJobsLoading] = useState(false)
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null)
  const [report, setReport] = useState<MatchReport | null>(null)
  const [matching, setMatching] = useState(false)
  const [matchError, setMatchError] = useState('')
  const [learningBusy, setLearningBusy] = useState(false)
  const [learningError, setLearningError] = useState('')

  const activeOperation = useRef<AbortController | null>(null)
  /** 校对乐观并发版本号；每次写操作都带上，服务端不匹配返回 409。 */
  const revisionRef = useRef<number | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    resumeApi
      .getParseQueue({ page: 1, pageSize: 5, signal: controller.signal })
      .then((page) => setRecent(page.items))
      .catch((error: unknown) => {
        if (!isAbortError(error)) {
          setM1Error(requestErrorMessage(error, '最近解析记录加载失败'))
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setRecentLoading(false)
      })
    return () => controller.abort()
  }, [])

  useEffect(
    () => () => {
      activeOperation.current?.abort()
    },
    [],
  )

  const openReview = async (id: string, signal?: AbortSignal) => {
    setReviewLoading(true)
    setReviewError('')
    try {
      const data = await resumeApi.getReviewResume(id, signal)
      setResumeId(id)
      setReview(data)
      revisionRef.current = data.review_revision
      setStep(2)
    } catch (error) {
      if (!isAbortError(error)) {
        setReviewError(requestErrorMessage(error, '解析详情加载失败'))
        throw error
      }
    } finally {
      if (!signal?.aborted) setReviewLoading(false)
    }
  }

  const refreshRecent = async (signal?: AbortSignal) => {
    const page = await resumeApi.getParseQueue({
      page: 1,
      pageSize: 5,
      signal,
    })
    setRecent(page.items)
    return page.items
  }

  const followUploadedResume = async (
    uploadedResumeId: string,
    signal: AbortSignal,
  ) => {
    for (let attempt = 0; attempt < maxQueuePolls; attempt += 1) {
      const page = await resumeApi.getParseQueue({
        page: 1,
        pageSize: 100,
        signal,
      })
      setRecent(page.items.slice(0, 5))
      const item = page.items.find(
        (candidate) => candidate.id === uploadedResumeId,
      )

      if (item) {
        const runtime = item as QueueRuntime
        setUploadStatus(runtime.stage_label || queueStatusLabel[item.status])
        setUploadProgress(runtime.progress ?? null)
        if (item.status === 'review' || item.status === 'confirmed') {
          await openReview(item.id, signal)
          return
        }
        if (item.status === 'failed') {
          throw new Error(item.error?.message || '简历解析失败')
        }
      } else {
        setUploadStatus('等待进入解析队列…')
        setUploadProgress(null)
      }
      await waitForNextPoll(signal)
    }
    throw new Error('解析仍在进行，可稍后从最近记录继续')
  }

  const handleUpload = async (file: File) => {
    // 与 Web 端同一套校验：格式和大小不合规时就地提示，不浪费一次上传往返。
    const rejection = validateUploadFile(file)
    if (rejection) {
      setM1Error(rejection)
      return
    }
    activeOperation.current?.abort()
    const controller = new AbortController()
    activeOperation.current = controller
    setUploading(true)
    setM1Error('')
    setUploadStatus('正在上传…')
    setUploadProgress(null)
    try {
      const receipt = await resumeApi.uploadParseFiles(
        [file],
        mobileParseSettings,
        controller.signal,
      )
      if (receipt.accepted < 1) {
        throw new Error(receipt.rejected[0]?.reason || '文件未被解析服务接受')
      }
      const uploaded = receipt.items[0]
      if (!uploaded?.resume_id) {
        throw new Error('解析服务未返回简历标识，请稍后从最近记录继续')
      }
      await followUploadedResume(
        uploaded.resume_id,
        controller.signal,
      )
      await refreshRecent(controller.signal)
    } catch (error) {
      if (!isAbortError(error)) {
        setM1Error(requestErrorMessage(error, '上传或解析失败，请稍后重试'))
      }
    } finally {
      if (!controller.signal.aborted) {
        setUploading(false)
        setUploadStatus('')
        setUploadProgress(null)
      }
    }
  }

  const handleOpenRecent = async (item: ParseQueueItem) => {
    if (item.status !== 'review' && item.status !== 'confirmed') {
      setM1Error(
        item.status === 'failed'
          ? item.error?.message || '这份简历解析失败，请在工作台重试'
          : '这份简历仍在解析，请稍后再打开',
      )
      return
    }
    setM1Error('')
    try {
      await openReview(item.id)
    } catch {
      // openReview has already exposed the server error.
    }
  }

  const reloadReview = async () => {
    if (!resumeId) return
    const data = await resumeApi.getReviewResume(resumeId)
    setReview(data)
    revisionRef.current = data.review_revision
  }

  const applyMutationResult = (result: ReviewPatchResult) => {
    if (typeof result.review_revision === 'number') {
      revisionRef.current = result.review_revision
    }
    setReview((current) =>
      current ? { ...current, pending_count: result.pending_count } : current,
    )
  }

  const mutateReview = async (key: string, input: MobilePatchInput) => {
    if (!resumeId || reviewBusy) return
    setReviewBusy(key)
    setReviewError('')
    try {
      const result = await patchReviewItem(resumeId, {
        ...input,
        expected_revision: revisionRef.current,
      })
      applyMutationResult(result)
      await reloadReview()
    } catch (error) {
      if (isReviewConflict(error)) {
        await reloadReview()
        setReviewError(conflictMessage)
        return
      }
      setReviewError(requestErrorMessage(error, '校对结果保存失败'))
      throw error
    } finally {
      setReviewBusy('')
    }
  }

  const handleAddSkill = async (name: string) => {
    if (!resumeId || reviewBusy) return
    const trimmed = name.trim()
    if (!trimmed) return
    setReviewBusy('add-skill')
    setReviewError('')
    try {
      const result = await addReviewSkill(resumeId, {
        name: trimmed,
        level: '了解',
        expected_revision: revisionRef.current,
      })
      applyMutationResult(result)
      await reloadReview()
    } catch (error) {
      if (isReviewConflict(error)) {
        await reloadReview()
        setReviewError(conflictMessage)
        return
      }
      setReviewError(requestErrorMessage(error, '技能补充失败'))
      throw error
    } finally {
      setReviewBusy('')
    }
  }

  const runMatch = async (nextTalentId: string, job: GraphJob) => {
    setMatching(true)
    setMatchError('')
    setSelectedJobId(job.id)
    setReport(null)
    setLearningError('')
    try {
      const created = await resumeApi.createMatchReport(nextTalentId, job.id)
      const nextReport = await resumeApi.getMatchReport(created.report_id)
      setReport(nextReport)
    } catch (error) {
      setMatchError(requestErrorMessage(error, '匹配报告生成失败'))
    } finally {
      setMatching(false)
    }
  }

  /**
   * 只查岗位，绝不顺手发起匹配。
   *
   * 之前确认入库后会拿搜索结果的第一条自动创建 Match：用户从没选过岗位，
   * 系统却替他生成了一份真实的、有成本的诊断记录。岗位必须由用户明确点选。
   */
  const searchJobs = async (query: string) => {
    setJobsLoading(true)
    setMatchError('')
    try {
      const result = await resumeApi.searchGraphJobs(query, { pageSize: 20 })
      setJobs(result.items)
      setJobTotal(result.total)
      if (result.items.length === 0) {
        setMatchError('没有找到可匹配的已发布岗位')
      }
    } catch (error) {
      setMatchError(requestErrorMessage(error, '岗位加载失败'))
    } finally {
      setJobsLoading(false)
    }
  }

  const handleConfirmResume = async () => {
    if (!resumeId || !review || reviewBusy) return
    if (review.completed && talentId) {
      setStep(3)
      return
    }
    setReviewBusy('confirm-resume')
    setReviewError('')
    try {
      const result = await resumeApi.confirmResume(resumeId, revisionRef.current)
      revisionRef.current = result.review_revision ?? revisionRef.current
      setTalentId(result.talent_id)
      setReview((current) =>
        current ? { ...current, completed: true, pending_count: 0 } : current,
      )
      setStep(3)
      // 只把候选岗位列出来，等用户自己选。简历里写的求职意向只是搜索词的
      // 初值，不构成「他选了这个岗位」。
      const targetQuery =
        review.basic_fields.find((field) =>
          /求职|目标岗位|意向/.test(field.label),
        )?.value ?? ''
      await searchJobs(targetQuery)
    } catch (error) {
      if (isReviewConflict(error)) {
        await reloadReview()
        setReviewError(conflictMessage)
        return
      }
      setReviewError(requestErrorMessage(error, '确认入库失败'))
    } finally {
      setReviewBusy('')
    }
  }

  const handleSearchJobs = async (query: string) => {
    await searchJobs(query.trim())
  }

  const handleSelectJob = async (job: GraphJob) => {
    if (!talentId || matching) return
    // 明确选中岗位是创建真实匹配记录的唯一入口。
    await runMatch(talentId, job)
  }

  const handleGenerateLearningPlan = async () => {
    if (!report || learningBusy || report.path) return
    setLearningBusy(true)
    setLearningError('')
    try {
      const result = await resumeApi.generateLearningPlan(report.id)
      setReport((current) =>
        current
          ? {
              ...current,
              path: { strategy: result.strategy, stages: result.stages },
            }
          : current,
      )
    } catch (error) {
      setLearningError(requestErrorMessage(error, '学习计划生成失败'))
    } finally {
      setLearningBusy(false)
    }
  }

  const stepNote =
    step === 1 ? 'UI-M1 上传' : step === 2 ? 'UI-M2 解析确认' : 'UI-M3 匹配报告'

  return (
    <div className="rpx rpx-mobile">
      <div className="rpx-mobile-topbar">
        <button type="button" className="rpx-link" onClick={onExit}>
          ‹ 返回工作台
        </button>
        <span className="rpx-mobile-topbar__note">{stepNote}</span>
      </div>

      <div className="rpx-mobile-shell">
        <div className="rpx-mobile-status" aria-hidden="true">
          <span>9:41</span>
          <span className="rpx-mobile-status__signal">▮▮▮</span>
        </div>

        {step === 1 ? (
          <UploadStep
            recent={recent}
            recentLoading={recentLoading}
            uploading={uploading || reviewLoading}
            uploadStatus={reviewLoading ? '正在读取解析结果…' : uploadStatus}
            uploadProgress={uploadProgress}
            error={m1Error || (step === 1 ? reviewError : '')}
            onFilePicked={handleUpload}
            onOpenRecent={handleOpenRecent}
          />
        ) : step === 2 && review ? (
          <ConfirmStep
            review={review}
            busy={reviewBusy}
            error={reviewError}
            onBack={() => setStep(1)}
            onConfirmField={(field, value) =>
              mutateReview(`field:${field.key}`, {
                target_type: 'field',
                target_id: field.key,
                action: 'update',
                value,
              })
            }
            onConfirmLowSkill={(skill) =>
              mutateReview(`skill:${skill.id}`, {
                target_type: 'skill',
                target_id: skill.id,
                action: 'confirm',
              })
            }
            onRemoveSkill={(skill) =>
              mutateReview(`skill:${skill.id}`, {
                target_type: 'skill',
                target_id: skill.id,
                action: 'remove',
              })
            }
            onAddSkill={handleAddSkill}
            onSetSkillLevel={(skill, level) =>
              mutateReview(`skill:${skill.id}`, {
                target_type: 'skill',
                target_id: skill.id,
                action: 'update',
                value: skill.name,
                level,
              })
            }
            onConfirmResume={handleConfirmResume}
          />
        ) : step === 3 ? (
          <ReportStep
            report={report}
            jobs={jobs}
            jobTotal={jobTotal}
            jobsLoading={jobsLoading}
            selectedJobId={selectedJobId}
            loading={matching}
            error={matchError}
            learningBusy={learningBusy}
            learningError={learningError}
            onBack={() => setStep(2)}
            onSearchJobs={handleSearchJobs}
            onSelectJob={handleSelectJob}
            onGenerateLearningPlan={handleGenerateLearningPlan}
          />
        ) : (
          <p className="rpx-loading">加载中…</p>
        )}

        <div className="rpx-mobile-home">
          <span className="rpx-mobile-home__bar" aria-hidden="true" />
        </div>
      </div>
    </div>
  )
}

// ———— M1 上传与真实队列 ————

type UploadStepProps = {
  recent: ParseQueueItem[]
  recentLoading: boolean
  uploading: boolean
  uploadStatus: string
  uploadProgress: number | null
  error: string
  onFilePicked: (file: File) => Promise<void>
  onOpenRecent: (item: ParseQueueItem) => Promise<void>
}

function UploadStep({
  recent,
  recentLoading,
  uploading,
  uploadStatus,
  uploadProgress,
  error,
  onFilePicked,
  onOpenRecent,
}: UploadStepProps) {
  const fileInputRef = useRef<HTMLInputElement>(null)

  const handleInputChange = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (file) void onFilePicked(file)
  }

  return (
    <section className="rpx-mobile-screen rpx-mobile-screen--m1" aria-label="上传">
      <p className="rpx-mobile-step">01 / 03 · 上传</p>
      <h1 className="rpx-mobile-title">
        上传简历，
        <br />
        30 秒生成你的技能画像
      </h1>
      <p className="rpx-mobile-sub">对照真实岗位能力图谱，看清差距与提升路径。</p>

      <button
        type="button"
        className="rpx-mobile-upload"
        disabled={uploading}
        onClick={() => fileInputRef.current?.click()}
      >
        {uploading ? (
          <>
            <span className="rpx-mobile-upload__parsing" role="status">
              {uploadStatus || '处理中…'}
            </span>
            <span
              className={`rpx-progress rpx-mobile-upload__progress${
                uploadProgress === null ? ' is-indeterminate' : ''
              }`}
              aria-label={
                uploadProgress === null
                  ? '处理进度未知'
                  : `处理进度 ${Math.round(uploadProgress * 100)}%`
              }
            >
              <span
                className="rpx-progress__fill"
                style={
                  uploadProgress === null
                    ? undefined
                    : { width: `${uploadProgress * 100}%` }
                }
              />
            </span>
          </>
        ) : (
          <>
            <span className="rpx-mobile-upload__icon" aria-hidden="true">
              ↑
            </span>
            <span className="rpx-mobile-upload__title">点击上传简历</span>
            <span className="rpx-mobile-upload__hint">
              {`PDF / DOCX / 图片 · ≤ ${maxUploadFileMegabytes}MB`}
            </span>
          </>
        )}
      </button>
      <input
        ref={fileInputRef}
        className="rpx-mobile-upload__input"
        type="file"
        accept={uploadAcceptAttribute}
        aria-label="选择简历文件"
        onChange={handleInputChange}
      />

      {error && (
        <p className="rpx-mobile-inline-error" role="alert">
          {error}
        </p>
      )}

      <section className="rpx-mobile-recent" aria-label="最近记录">
        <h2 className="rpx-mobile-recent__label">最近记录</h2>
        {recentLoading ? (
          <p className="rpx-mobile-empty">正在读取…</p>
        ) : recent.length === 0 ? (
          <p className="rpx-mobile-empty">还没有解析记录</p>
        ) : (
          recent.map((item) => (
            <button
              key={item.id}
              type="button"
              className="rpx-mobile-recent__row"
              disabled={uploading}
              onClick={() => void onOpenRecent(item)}
            >
              <span className="rpx-mobile-recent__name">{item.file_name}</span>
              <span
                className={`rpx-badge rpx-mobile-recent__badge rpx-badge--${
                  item.status === 'failed'
                    ? 'red'
                    : item.status === 'review' ||
                        item.status === 'waiting' ||
                        item.status === 'parsing'
                      ? 'amber'
                      : 'green'
                }`}
              >
                {queueStatusLabel[item.status]}
              </span>
              <span className="rpx-mobile-recent__date">
                {formatDateMD(item.submitted_at)} ›
              </span>
            </button>
          ))
        )}
      </section>

      <p className="rpx-mobile-privacy">
        简历仅用于生成画像与匹配分析，可随时删除。
      </p>
    </section>
  )
}

// ———— M2 服务端校对 ————

type ConfirmStepProps = {
  review: ReviewResume
  busy: string
  error: string
  onBack: () => void
  onConfirmField: (field: FieldView, value: string) => Promise<void>
  onConfirmLowSkill: (skill: SkillView) => Promise<void>
  onRemoveSkill: (skill: SkillView) => Promise<void>
  onAddSkill: (name: string) => Promise<void>
  onSetSkillLevel: (skill: SkillView, level: SkillLevel) => Promise<void>
  onConfirmResume: () => Promise<void>
}

function ConfirmStep({
  review,
  busy,
  error,
  onBack,
  onConfirmField,
  onConfirmLowSkill,
  onRemoveSkill,
  onAddSkill,
  onSetSkillLevel,
  onConfirmResume,
}: ConfirmStepProps) {
  const [editingKey, setEditingKey] = useState<string | null>(null)
  const [fieldDraft, setFieldDraft] = useState('')
  const [addingSkill, setAddingSkill] = useState(false)
  const [skillDraft, setSkillDraft] = useState('')
  const [levelMenuId, setLevelMenuId] = useState<string | null>(null)
  const [expanded, setExpanded] = useState(false)
  const runtime = review as ReviewResume & { parse_seconds?: number }
  const fields = review.basic_fields as FieldView[]
  const skills = review.skill_groups.flatMap((group) => group.skills) as SkillView[]
  const detailLines = [
    ...review.educations.map((education) =>
      education.period
        ? `${education.title} · ${education.period}`
        : education.title,
    ),
    ...review.experiences.map((experience) =>
      experience.period
        ? `${experience.title} · ${experience.period}`
        : experience.title,
    ),
  ]

  const handleAddSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!skillDraft.trim()) return
    try {
      await onAddSkill(skillDraft)
      setSkillDraft('')
      setAddingSkill(false)
    } catch {
      // Parent exposes the server error and keeps the draft available to retry.
    }
  }

  return (
    <section
      className="rpx-mobile-screen rpx-mobile-screen--m2"
      aria-label="解析确认"
    >
      <div className="rpx-mobile-nav">
        <button
          type="button"
          className="rpx-mobile-nav__back"
          aria-label="返回上一步"
          onClick={onBack}
        >
          ‹
        </button>
        <span className="rpx-mobile-nav__step">02 / 03 · 解析确认</span>
        <span
          className="rpx-badge rpx-badge--amber rpx-mobile-nav__badge"
          role="status"
        >
          待确认 {review.pending_count} 项
        </span>
      </div>

      <div className="rpx-mobile-banner">
        <span className="rpx-mobile-banner__check" aria-hidden="true">
          ✓
        </span>
        <p className="rpx-mobile-banner__text">
          <span className="rpx-mobile-banner__title">
            解析完成 · 置信度 {formatPercent(review.overall_confidence)}
          </span>
          <span className="rpx-mobile-banner__sub">
            提取 {review.skills_extracted} 项技能
            {typeof runtime.parse_seconds === 'number'
              ? ` · 用时 ${runtime.parse_seconds}s`
              : ''}{' '}
            · 黄色字段请确认
          </span>
        </p>
      </div>

      {error && (
        <p className="rpx-mobile-inline-error" role="alert">
          {error}
        </p>
      )}

      <section className="rpx-mobile-card" aria-label="基本信息">
        <header className="rpx-mobile-card__head">
          <h2 className="rpx-mobile-card__title">基本信息</h2>
        </header>
        {fields.map((field) => {
          const lowPending = fieldIsPending(field)
          const saving = busy === `field:${field.key}`
          return (
            <div
              key={field.key}
              className={`rpx-mobile-field${lowPending ? ' is-low' : ''}`}
            >
              <span className="rpx-mobile-field__label">{field.label}</span>
              {editingKey === field.key ? (
                <form
                  className="rpx-mobile-field__edit"
                  onSubmit={(event) => {
                    event.preventDefault()
                    const value = fieldDraft.trim() || field.value
                    void onConfirmField(field, value)
                      .then(() => setEditingKey(null))
                      .catch(() => undefined)
                  }}
                >
                  <input
                    className="rpx-mobile-field__input"
                    aria-label={`修改${field.label}`}
                    value={fieldDraft}
                    autoFocus
                    disabled={saving}
                    onChange={(event) => setFieldDraft(event.target.value)}
                  />
                  <button
                    type="submit"
                    className="rpx-mobile-field__save"
                    disabled={saving}
                  >
                    {saving ? '保存中' : '确认'}
                  </button>
                </form>
              ) : (
                <>
                  <span
                    className={`rpx-mobile-field__value${
                      lowPending ? ' is-low' : ''
                    }`}
                  >
                    {field.value || '—'}
                  </span>
                  <span
                    className={`rpx-mobile-field__conf${
                      lowPending ? ' is-low' : ''
                    }`}
                  >
                    {field.confirmed
                      ? '人工确认'
                      : field.confidence === null
                        ? '待核对'
                        : `${formatPercent(field.confidence)}${
                            lowPending ? ' 请确认' : ''
                          }`}
                  </span>
                  <button
                    type="button"
                    className="rpx-mobile-field__fix"
                    disabled={Boolean(busy)}
                    aria-label={`修改${field.label}`}
                    onClick={() => {
                      setEditingKey(field.key)
                      setFieldDraft(field.value)
                    }}
                  >
                    改
                  </button>
                </>
              )}
            </div>
          )
        })}
      </section>

      <section className="rpx-mobile-card" aria-label="技能">
        <header className="rpx-mobile-card__head">
          <h2 className="rpx-mobile-card__title">
            技能（{review.skills_extracted}）
          </h2>
          <span className="rpx-mobile-card__hint">
            点击 ✕ 删除 · 长按改等级
          </span>
        </header>
        <div className="rpx-mobile-chips">
          {skills.map((skill) => (
            <SkillChip
              key={skill.id}
              skill={skill}
              disabled={Boolean(busy)}
              menuOpen={levelMenuId === skill.id}
              onOpenMenu={() => setLevelMenuId(skill.id)}
              onCloseMenu={() => setLevelMenuId(null)}
              onConfirm={() => void onConfirmLowSkill(skill)}
              onRemove={() => {
                if (levelMenuId === skill.id) setLevelMenuId(null)
                void onRemoveSkill(skill)
              }}
              onSelectLevel={(level) => void onSetSkillLevel(skill, level)}
            />
          ))}
          {addingSkill ? (
            <form
              className="rpx-mobile-chip rpx-mobile-chip--add-form"
              onSubmit={(event) => void handleAddSubmit(event)}
            >
              <input
                className="rpx-mobile-chip__input"
                aria-label="补充技能"
                value={skillDraft}
                autoFocus
                disabled={busy === 'add-skill'}
                onChange={(event) => setSkillDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Escape') {
                    setSkillDraft('')
                    setAddingSkill(false)
                  }
                }}
              />
            </form>
          ) : (
            <button
              type="button"
              className="rpx-mobile-chip rpx-mobile-chip--add"
              disabled={Boolean(busy)}
              onClick={() => setAddingSkill(true)}
            >
              ＋ 补充
            </button>
          )}
        </div>
      </section>

      <div className="rpx-mobile-fold">
        <button
          type="button"
          className="rpx-mobile-fold__head"
          aria-expanded={expanded}
          onClick={() => setExpanded((previous) => !previous)}
        >
          <span className="rpx-mobile-fold__title">教育 / 经历 / 项目</span>
          <span className="rpx-badge rpx-badge--green rpx-mobile-fold__badge">
            {detailLines.length} 项
          </span>
          <span className="rpx-mobile-fold__arrow" aria-hidden="true">
            {expanded ? '▴' : '▾'}
          </span>
        </button>
        {expanded && (
          <ul className="rpx-mobile-fold__list">
            {detailLines.length > 0 ? (
              detailLines.map((line, index) => <li key={`${line}:${index}`}>{line}</li>)
            ) : (
              <li>解析结果中暂无教育或经历信息</li>
            )}
          </ul>
        )}
      </div>

      <button
        type="button"
        className="rpx-mobile-primary"
        disabled={Boolean(busy) || review.pending_count > 0}
        onClick={() => void onConfirmResume()}
      >
        {busy === 'confirm-resume'
          ? '正在确认入库…'
          : review.completed
            ? '查看匹配报告'
          : review.pending_count > 0
            ? `请先确认剩余 ${review.pending_count} 项`
            : '确认无误，生成画像'}
      </button>
    </section>
  )
}

type SkillChipProps = {
  skill: SkillView
  disabled: boolean
  menuOpen: boolean
  onOpenMenu: () => void
  onCloseMenu: () => void
  onConfirm: () => void
  onRemove: () => void
  onSelectLevel: (level: SkillLevel) => void
}

function SkillChip({
  skill,
  disabled,
  menuOpen,
  onOpenMenu,
  onCloseMenu,
  onConfirm,
  onRemove,
  onSelectLevel,
}: SkillChipProps) {
  const pressTimer = useRef<number | null>(null)
  const longPressed = useRef(false)

  const cancelPress = () => {
    if (pressTimer.current !== null) {
      window.clearTimeout(pressTimer.current)
      pressTimer.current = null
    }
  }

  useEffect(() => cancelPress, [])

  const startPress = () => {
    if (disabled) return
    longPressed.current = false
    cancelPress()
    pressTimer.current = window.setTimeout(() => {
      longPressed.current = true
      onOpenMenu()
    }, longPressMs)
  }

  const handleClick = () => {
    if (longPressed.current) {
      longPressed.current = false
      return
    }
    if (skill.state === 'low' && skill.status === 'pending') onConfirm()
  }

  const label =
    skill.state === 'normalized' && skill.normalized_to
      ? `${skill.name}→${skill.normalized_to}`
      : skill.state === 'low' && skill.confidence !== null
        ? `${skill.name} ${Math.round(skill.confidence * 100)}`
        : skill.name
  const level = skillLevelLabel(skill.level)

  return (
    <span className={`rpx-mobile-chip rpx-mobile-chip--${skill.state}`}>
      <button
        type="button"
        className="rpx-mobile-chip__label"
        disabled={disabled}
        onPointerDown={startPress}
        onPointerUp={cancelPress}
        onPointerLeave={cancelPress}
        onPointerCancel={cancelPress}
        onClick={handleClick}
      >
        {label}
        {level && <span className="rpx-mobile-chip__level">{level}</span>}
      </button>
      <button
        type="button"
        className="rpx-mobile-chip__x"
        aria-label={`删除 ${skill.name}`}
        disabled={disabled}
        onClick={onRemove}
      >
        ✕
      </button>
      {menuOpen && (
        <span
          className="rpx-mobile-chip__menu"
          role="menu"
          aria-label={`${skill.name} 等级`}
        >
          {skillLevels.map((option) => (
            <button
              key={option.value}
              type="button"
              role="menuitem"
              className="rpx-mobile-chip__menu-item"
              onClick={() => {
                onSelectLevel(option.value)
                onCloseMenu()
              }}
            >
              {option.label}
            </button>
          ))}
        </span>
      )}
    </span>
  )
}

// ———— M3 真实岗位、匹配报告与学习计划 ————

type ReportStepProps = {
  report: MatchReport | null
  jobs: GraphJob[]
  /** 已发布岗位总数；结果被截断时要说清楚这只是一页。 */
  jobTotal: number | null
  jobsLoading: boolean
  selectedJobId: string | null
  loading: boolean
  error: string
  learningBusy: boolean
  learningError: string
  onBack: () => void
  onSearchJobs: (query: string) => Promise<void>
  onSelectJob: (job: GraphJob) => Promise<void>
  onGenerateLearningPlan: () => Promise<void>
}

function ReportStep({
  report,
  jobs,
  jobTotal,
  jobsLoading,
  selectedJobId,
  loading,
  error,
  learningBusy,
  learningError,
  onBack,
  onSearchJobs,
  onSelectJob,
  onGenerateLearningPlan,
}: ReportStepProps) {
  const [activeTab, setActiveTab] = useState<ReportTabKey>('missing')
  const [jobMenuOpen, setJobMenuOpen] = useState(false)
  const [jobQuery, setJobQuery] = useState('')

  const tabs: { key: ReportTabKey; label: string; count: number }[] = [
    {
      key: 'missing',
      label: '缺失',
      count: report?.gaps.missing.length ?? 0,
    },
    {
      key: 'improve',
      label: '待提升',
      count: report?.gaps.improve.length ?? 0,
    },
    {
      key: 'owned',
      label: '已具备',
      count: report?.gaps.owned.length ?? 0,
    },
  ]

  const selectedItems = report
    ? activeTab === 'missing'
      ? report.gaps.missing
      : activeTab === 'improve'
        ? report.gaps.improve
        : report.gaps.owned
    : []

  return (
    <section
      className="rpx-mobile-screen rpx-mobile-screen--m3"
      aria-label="匹配报告"
    >
      <div className="rpx-mobile-nav">
        <button
          type="button"
          className="rpx-mobile-nav__back"
          aria-label="返回上一步"
          onClick={onBack}
        >
          ‹
        </button>
        <span className="rpx-mobile-nav__step">03 / 03 · 匹配报告</span>
        <span className="rpx-mobile-nav__job">
          <button
            type="button"
            className="rpx-mobile-jobswitch"
            aria-haspopup="menu"
            aria-expanded={jobMenuOpen}
            disabled={loading}
            onClick={() => setJobMenuOpen((previous) => !previous)}
          >
            换岗位 ▾
          </button>
          {jobMenuOpen && (
            <span className="rpx-mobile-jobmenu" role="menu" aria-label="换岗位">
              <form
                className="rpx-mobile-jobsearch"
                onSubmit={(event) => {
                  event.preventDefault()
                  setJobMenuOpen(false)
                  void onSearchJobs(jobQuery)
                }}
              >
                <input
                  aria-label="搜索岗位"
                  placeholder="搜索岗位"
                  value={jobQuery}
                  onChange={(event) => setJobQuery(event.target.value)}
                />
                <button type="submit">搜索</button>
              </form>
              {jobs.map((job) => (
                <button
                  key={job.id}
                  type="button"
                  role="menuitem"
                  className="rpx-mobile-jobmenu__item"
                  onClick={() => {
                    setJobMenuOpen(false)
                    void onSelectJob(job)
                  }}
                >
                  {job.name}
                  {job.id === selectedJobId ? '（当前）' : ''}
                </button>
              ))}
            </span>
          )}
        </span>
      </div>

      {loading ? (
        <p className="rpx-mobile-report-state" role="status">
          正在生成真实匹配报告…
        </p>
      ) : error && !report ? (
        <p className="rpx-mobile-inline-error" role="alert">
          {error}
        </p>
      ) : !report ? (
        /* 没有报告不是加载中：匹配必须由用户明确选岗后才会发起。 */
        <div className="rpx-mobile-jobpicker">
          <p className="rpx-mobile-report-state" role="status">
            {jobsLoading
              ? '正在查询岗位…'
              : '选择一个目标岗位后生成匹配报告。'}
          </p>
          {jobTotal !== null && jobTotal > jobs.length && (
            <p className="rpx-mobile-tabnote">
              {`共 ${jobTotal} 个已发布岗位，这里只列出前 ${jobs.length} 个；用上方「换岗位」搜索缩小范围。`}
            </p>
          )}
          {jobs.map((job) => (
            <button
              key={job.id}
              type="button"
              className="rpx-mobile-jobmenu__item"
              disabled={loading}
              onClick={() => void onSelectJob(job)}
            >
              {job.name}
            </button>
          ))}
        </div>
      ) : report ? (
        <>
          <div className="rpx-mobile-score">
            <p className="rpx-mobile-score__target">
              目标：{report.job_name}
              <span className="rpx-mobile-score__graph">
                图谱 {report.graph_version}
              </span>
            </p>
            <p className="rpx-mobile-score__value">
              <span className="rpx-mobile-score__num">{report.total_score}</span>
              <span className="rpx-mobile-score__den">/100</span>
            </p>
            <span className="rpx-badge rpx-badge--amber rpx-mobile-score__verdict">
              {report.verdict}
            </span>
          </div>

          <div className="rpx-mobile-dims">
            {report.dims.map((dimension) => (
              <div key={dimension.key} className="rpx-mobile-dim">
                <span className="rpx-mobile-dim__head">
                  <span>
                    {dimension.label}
                    {dimension.weight !== null
                      ? ` · ${Math.round(dimension.weight * 100)}%`
                      : ''}
                  </span>
                  <span className="rpx-mobile-dim__score">
                    {dimension.score}
                  </span>
                </span>
                <span className="rpx-progress rpx-mobile-dim__bar">
                  <span
                    className="rpx-progress__fill"
                    style={{ width: `${dimension.score}%` }}
                  />
                </span>
              </div>
            ))}
          </div>

          <div className="rpx-mobile-tabs" role="tablist" aria-label="差距分类">
            {tabs.map((tab) => (
              <button
                key={tab.key}
                type="button"
                role="tab"
                aria-selected={activeTab === tab.key}
                className={`rpx-mobile-tab rpx-mobile-tab--${tab.key}${
                  activeTab === tab.key ? ' is-active' : ''
                }`}
                onClick={() => setActiveTab(tab.key)}
              >
                {tab.label} {tab.count}
              </button>
            ))}
          </div>

          <div
            role="tabpanel"
            aria-label={tabs.find((tab) => tab.key === activeTab)?.label}
          >
            {selectedItems.length > 0 ? (
              <ul className="rpx-mobile-missing">
                {selectedItems.map((item, index) => {
                  const required =
                    'required' in item &&
                    (item.required === 'must' || item.required === 'bonus')
                      ? item.required
                      : null
                  return (
                    <li
                      key={`${item.skill}:${index}`}
                      className="rpx-mobile-missing__row"
                    >
                      <span className="rpx-mobile-missing__x" aria-hidden="true">
                        {activeTab === 'missing'
                          ? '✕'
                          : activeTab === 'improve'
                            ? '△'
                            : '✓'}
                      </span>
                      <span className="rpx-mobile-missing__body">
                        <span className="rpx-mobile-missing__name">
                          {item.skill}
                        </span>
                        {item.note && (
                          <span className="rpx-mobile-missing__note">
                            {item.note}
                          </span>
                        )}
                      </span>
                      {required && (
                        <span
                          className={`rpx-mobile-missing__tag${
                            required === 'must' ? ' is-must' : ''
                          }`}
                        >
                          {required === 'must' ? '必备' : '加分'}
                        </span>
                      )}
                    </li>
                  )
                })}
              </ul>
            ) : (
              <p className="rpx-mobile-tabnote">该分类暂无项目</p>
            )}
          </div>

          {learningError && (
            <p className="rpx-mobile-inline-error" role="alert">
              {learningError}
            </p>
          )}
          {report.path ? (
            <section className="rpx-mobile-path" aria-label="学习计划">
              <h2>学习计划</h2>
              <p>{report.path.strategy}</p>
              <ol>
                {report.path.stages.map((stage) => (
                  <li key={`${stage.label}:${stage.title}`}>
                    <strong>{stage.label} · {stage.title}</strong>
                    <span>{stage.content}</span>
                  </li>
                ))}
              </ol>
            </section>
          ) : (
            <button
              type="button"
              className="rpx-mobile-primary"
              disabled={learningBusy}
              onClick={() => void onGenerateLearningPlan()}
            >
              {learningBusy ? '正在生成学习计划…' : '生成学习路径 →'}
            </button>
          )}
        </>
      ) : (
        <p className="rpx-mobile-report-state">请选择一个岗位开始匹配</p>
      )}
    </section>
  )
}
