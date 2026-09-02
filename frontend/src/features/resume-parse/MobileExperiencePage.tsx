import { useEffect, useState, type ChangeEvent } from 'react'
import { ApiRequestError } from '../../api/client.ts'
import { useUiLanguage } from '../../i18n/uiLanguage.ts'
import { getParseQueue, uploadParseFiles } from './api.ts'
import {
  formatDateMD,
  maxUploadFileMegabytes,
  uploadAcceptAttribute,
  validateUploadFile,
} from './format.ts'
import type { ParseQueueItem, ParseSettings } from './types.ts'
import './MobileExperiencePage.css'

export type MobileExperiencePageProps = {
  canManage: boolean
  onExit: () => void
  onOpenTalent: (talentId: string) => void
}

const statusLabels: Record<ParseQueueItem['status'], [string, string]> = {
  waiting: ['排队中', 'Queued'],
  parsing: ['解析中', 'Parsing'],
  confirmed: ['已入库', 'Imported'],
  failed: ['解析失败', 'Failed'],
}

function requestError(error: unknown, fallback: string): string {
  if (error instanceof ApiRequestError && error.message) return error.message
  if (error instanceof Error && error.message) return error.message
  return fallback
}

/** 移动端快速上传。解析成功即发布人才版本，所有后续修改都进入人才详情编辑器。 */
export function MobileExperiencePage({
  canManage,
  onExit,
  onOpenTalent,
}: MobileExperiencePageProps) {
  const { english, text } = useUiLanguage()
  const [settings, setSettings] = useState<ParseSettings>({
    normalize_skills: true,
    hallucination_guard: true,
  })
  const [recent, setRecent] = useState<ParseQueueItem[]>([])
  const [loading, setLoading] = useState(true)
  const [uploading, setUploading] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    let timer: number | null = null
    let inFlight = false
    let failures = 0
    let hasActiveItems = true

    // 有在途解析时 3 秒一轮，没有就放慢到 15 秒；连续失败按次数指数退避，封顶 30 秒；
    // 标签页在后台时不发请求，切回前台立即补一轮。
    const schedule = (): void => {
      if (controller.signal.aborted) return
      if (timer !== null) window.clearTimeout(timer)
      const base = hasActiveItems ? 3_000 : 15_000
      timer = window.setTimeout(() => {
        timer = null
        void refresh()
      }, Math.min(base * 2 ** failures, 30_000))
    }
    const refresh = async () => {
      if (controller.signal.aborted || inFlight) return
      if (document.visibilityState === 'hidden') {
        schedule()
        return
      }
      inFlight = true
      try {
        const page = await getParseQueue({
          page: 1,
          pageSize: 5,
          signal: controller.signal,
        })
        setRecent(page.items)
        setError('')
        failures = 0
        hasActiveItems = page.items.some(
          (item) => item.status === 'waiting' || item.status === 'parsing',
        )
      } catch (cause) {
        if (!controller.signal.aborted) {
          failures += 1
          setError(requestError(cause, text('最近解析记录加载失败。', 'Unable to load recent parses.')))
        }
      } finally {
        inFlight = false
        if (!controller.signal.aborted) {
          setLoading(false)
          schedule()
        }
      }
    }
    const refreshWhenVisible = (): void => {
      if (document.visibilityState !== 'visible') return
      if (timer !== null) {
        window.clearTimeout(timer)
        timer = null
      }
      void refresh()
    }
    void refresh()
    document.addEventListener('visibilitychange', refreshWhenVisible)
    return () => {
      controller.abort()
      if (timer !== null) window.clearTimeout(timer)
      document.removeEventListener('visibilitychange', refreshWhenVisible)
    }
  }, [text])

  const upload = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file || uploading || !canManage) return
    const validation = validateUploadFile(file)
    if (validation) {
      setError(validation)
      return
    }
    setUploading(true)
    setError('')
    setNotice(text('正在上传并提交解析…', 'Uploading and starting parsing…'))
    try {
      const receipt = await uploadParseFiles([file], settings)
      if (receipt.accepted !== 1) {
        throw new Error(receipt.rejected[0]?.reason || text('文件未被受理。', 'The file was not accepted.'))
      }
      const resumeId = receipt.items[0]?.resume_id
      setNotice(text(
        `已受理 ${file.name}，解析成功后会直接进入人才库${resumeId ? `（${resumeId}）` : ''}。`,
        `${file.name} was accepted and will enter the talent library after parsing.`,
      ))
      const page = await getParseQueue({ page: 1, pageSize: 5 })
      setRecent(page.items)
    } catch (cause) {
      setNotice('')
      setError(requestError(cause, text('上传受理失败，请稍后重试。', 'Upload failed. Try again later.')))
    } finally {
      setUploading(false)
    }
  }

  return (
    <div className="rpx rpx-mobile">
      <div className="rpx-mobile-topbar">
        <button type="button" className="rpx-profile__back" onClick={onExit}>‹ {text('桌面工作台', 'Desktop workbench')}</button>
        <span className="rpx-mobile-topbar__note">MOBILE · DIRECT IMPORT</span>
      </div>
      <div className="rpx-mobile-shell">
        <div className="rpx-mobile-status"><span>09:41</span><span className="rpx-mobile-status__signal">● ◒</span></div>
        <main className="rpx-mobile-screen rpx-mobile-screen--m1">
          <p className="rpx-mobile-step">UPLOAD → PARSE → TALENT LIBRARY</p>
          <h1 className="rpx-mobile-title">{text('快速解析简历', 'Quick resume parsing')}</h1>
          <p className="rpx-mobile-sub">{text('解析成功后直接入库；请到人才详情编辑内容并管理版本。', 'Successful parses are imported directly. Edit and manage versions from talent details.')}</p>

          <section className="rpx-mobile-settings" aria-label={text('解析设置', 'Parsing settings')}>
            <label>
              <input
                type="checkbox"
                checked={settings.normalize_skills}
                disabled={uploading}
                onChange={(event) => setSettings((current) => ({ ...current, normalize_skills: event.target.checked }))}
              />
              <span><strong>{text('技能归一', 'Skill normalization')}</strong><small>{text('统一别名与标准技能名称', 'Normalize aliases and canonical names')}</small></span>
            </label>
            <label>
              <input
                type="checkbox"
                checked={settings.hallucination_guard}
                disabled={uploading}
                onChange={(event) => setSettings((current) => ({ ...current, hallucination_guard: event.target.checked }))}
              />
              <span><strong>{text('幻觉防控', 'Hallucination guard')}</strong><small>{text('限制无原文依据的推断', 'Restrict unsupported inference')}</small></span>
            </label>
          </section>

          <label className="rpx-mobile-upload" aria-disabled={!canManage || uploading}>
            <span className="rpx-mobile-upload__icon" aria-hidden="true">↑</span>
            <span className="rpx-mobile-upload__title">{uploading ? text('提交中…', 'Submitting…') : text('选择一份简历', 'Choose a resume')}</span>
            <span className="rpx-mobile-upload__hint">PDF · DOCX · TXT · IMAGE · ≤ {maxUploadFileMegabytes}MB</span>
            <input className="rpx-mobile-upload__input" type="file" accept={uploadAcceptAttribute} aria-label={text('选择一份简历', 'Choose one resume')} disabled={!canManage || uploading} onChange={(event) => void upload(event)} />
          </label>

          {notice && <p className="rpx-mobile-direct-notice" role="status">{notice}</p>}
          {error && <p className="rpx-mobile-inline-error" role="alert">{error}</p>}

          <section className="rpx-mobile-recent">
            <p className="rpx-mobile-recent__label">{text('最近解析', 'RECENT PARSES')}</p>
            {loading ? <p className="rpx-mobile-sub">{text('加载中…', 'Loading…')}</p> : recent.map((item) => {
              const label = statusLabels[item.status][english ? 1 : 0]
              const canOpen = item.status === 'confirmed' && Boolean(item.talent_id)
              return (
                <button key={item.id} type="button" className="rpx-mobile-recent__row" disabled={!canOpen} onClick={() => item.talent_id && onOpenTalent(item.talent_id)}>
                  <span className="rpx-mobile-recent__name">{item.candidate_name || item.file_name}</span>
                  <span className={`rpx-badge rpx-mobile-recent__badge${item.status === 'confirmed' ? ' rpx-badge--green' : ''}`}>{label}</span>
                  <time className="rpx-mobile-recent__date" dateTime={item.submitted_at}>{formatDateMD(item.submitted_at)}</time>
                </button>
              )
            })}
          </section>
          <p className="rpx-mobile-privacy">{text('入库后可在人才详情继续编辑并查看版本历史。', 'Continue editing and view version history from talent details.')}</p>
        </main>
        <div className="rpx-mobile-home"><span className="rpx-mobile-home__bar" /></div>
      </div>
    </div>
  )
}
