import type { ResumeParseView } from '../../components/navigation/workspaceLocation.ts'
import { ImportView } from './ImportView.tsx'
import { MobileExperiencePage } from './MobileExperiencePage.tsx'
import { QueueView } from './QueueView.tsx'
import './resumeParseShared.css'
import './ResumeParsePage.css'
import { useUiLanguage } from '../../i18n/uiLanguage.ts'

export type ResumeParsePageProps = {
  view: ResumeParseView
  canManage: boolean
  onViewChange: (view: ResumeParseView) => void
  onOpenTalent: (talentId: string) => void
  /** 上传进行中上报，供壳层拦截切换工作区/退出/离开。 */
  onUploadPendingChange?: (pending: boolean) => void
}

/**
 * 简历解析工作台壳层。解析成功后直接进入人才库，这里只保留上传和运行队列。
 */
export function ResumeParsePage({
  view,
  canManage,
  onViewChange,
  onOpenTalent,
  onUploadPendingChange,
}: ResumeParsePageProps) {
  const { text } = useUiLanguage()
  if (view === 'mobile') {
    return (
      <MobileExperiencePage
        canManage={canManage}
        onExit={() => onViewChange('import')}
        onOpenTalent={onOpenTalent}
      />
    )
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
        </button>
      </nav>
      {activeTab === 'import' ? (
        <ImportView
          onUploadPendingChange={onUploadPendingChange}
          canManage={canManage}
          onUploaded={() => onViewChange('queue')}
          onOpenMobile={() => onViewChange('mobile')}
        />
      ) : (
        <QueueView
          canManage={canManage}
          onOpenTalent={onOpenTalent}
        />
      )}
    </div>
  )
}
