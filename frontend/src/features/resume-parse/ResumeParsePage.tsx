import { useCallback, useState } from 'react'
import type { ResumeParseView } from '../../components/navigation/workspaceLocation.ts'
import { getParseQueue } from './api.ts'
import { ImportView } from './ImportView.tsx'
import { MobileExperiencePage } from './MobileExperiencePage.tsx'
import { QueueView } from './QueueView.tsx'
import { ReviewView } from './ReviewView.tsx'
import './resumeParseShared.css'
import './ResumeParsePage.css'
import { useUiLanguage } from '../../i18n/uiLanguage.ts'

export type ResumeParsePageProps = {
  view: ResumeParseView
  reviewResumeId?: string
  canManage: boolean
  onViewChange: (view: ResumeParseView) => void
  onOpenReview: (resumeId: string) => void
  onOpenTalent: (talentId: string) => void
  /** 上传进行中上报，供壳层拦截切换工作区/退出/离开。 */
  onUploadPendingChange?: (pending: boolean) => void
}

/**
 * 简历解析工作台壳层（UI-W1/W2/W3）。
 * Tab 结构与角标遵循设计交付的「通用 Web 壳」规格；三个视图组件各自
 * 负责数据加载，壳层只承载 Tab 切换与「待校对」计数角标。
 */
export function ResumeParsePage({
  view,
  reviewResumeId,
  canManage,
  onViewChange,
  onOpenReview,
  onOpenTalent,
  onUploadPendingChange,
}: ResumeParsePageProps) {
  const { text } = useUiLanguage()
  const [reviewCount, setReviewCount] = useState<number | null>(null)
  const [tabNotice, setTabNotice] = useState('')

  const handleReviewCountChange = useCallback((count: number) => {
    setReviewCount(count)
  }, [])

  // 「校对工作台」Tab 没有固定落点：打开队列中第一份待校对简历。
  const openFirstReview = useCallback(async () => {
    setTabNotice('')
    try {
      const queue = await getParseQueue({ status: 'review', pageSize: 1 })
      const first = queue.items[0]
      if (first) {
        onOpenReview(first.id)
      } else {
        setTabNotice(text('当前没有待校对的简历。', 'There are no resumes awaiting review.'))
      }
    } catch {
      setTabNotice(text('待校对列表加载失败，请稍后重试。', 'Unable to load resumes awaiting review. Try again later.'))
    }
  }, [onOpenReview, text])

  if (view === 'review' && reviewResumeId) {
    return (
      <ReviewView
        key={reviewResumeId}
        resumeId={reviewResumeId}
        canManage={canManage}
        onBackToQueue={() => onViewChange('queue')}
        onOpenReview={onOpenReview}
        onOpenTalent={onOpenTalent}
      />
    )
  }


  if (view === 'mobile') {
    return <MobileExperiencePage onExit={() => onViewChange('import')} />
  }

  const activeTab: 'import' | 'queue' = view === 'queue' ? 'queue' : 'import'

  return (
    <div className="rpx rpx-parse">
      <nav className="rpx-tabs rpx-parse__tabs" aria-label={text('简历解析模块导航', 'Resume parsing navigation')}>
        <button
          type="button"
          className={`rpx-tabs__tab${activeTab === 'import' ? ' is-active' : ''}`}
          aria-current={activeTab === 'import' ? 'page' : undefined}
          onClick={() => onViewChange('import')}
        >
          {text('上传导入', 'Upload')}
        </button>
        <button
          type="button"
          className={`rpx-tabs__tab${activeTab === 'queue' ? ' is-active' : ''}`}
          aria-current={activeTab === 'queue' ? 'page' : undefined}
          onClick={() => onViewChange('queue')}
        >
          {text('解析队列', 'Parsing queue')}
          {reviewCount !== null && reviewCount > 0 && (
            <span className="rpx-tabs__count">{reviewCount}</span>
          )}
        </button>
        <button
          type="button"
          className="rpx-tabs__tab"
          onClick={() => void openFirstReview()}
        >
          {text('校对工作台', 'Review workspace')}
        </button>
      </nav>
      {tabNotice && (
        <p className="rpx-parse__tab-notice" role="status">
          {tabNotice}
        </p>
      )}
      {activeTab === 'import' ? (
        <ImportView
          onUploadPendingChange={onUploadPendingChange}
          canManage={canManage}
          onUploaded={() => onViewChange('queue')}
          onReviewCountChange={handleReviewCountChange}
          onOpenMobile={() => onViewChange('mobile')}
        />
      ) : (
        <QueueView
          canManage={canManage}
          onOpenReview={onOpenReview}
          onOpenTalent={onOpenTalent}
          onReviewCountChange={handleReviewCountChange}
        />
      )}
    </div>
  )
}
