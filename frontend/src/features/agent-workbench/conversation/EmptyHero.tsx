import type { ReactNode } from 'react'
import { ChevronDown, FolderOpen } from 'lucide-react'
import { useAgentWorkbenchLanguage } from '../i18n'
import './conversation.css'

export type EmptyHeroProps = {
  workspaceName: string
  modelControl?: ReactNode
  onOpenWorkspacePicker?: () => void
}

/** ARTIFEX 的空会话首屏：产品主张与当前工作区。 */
export function EmptyHero({
  workspaceName,
  modelControl,
  onOpenWorkspacePicker,
}: EmptyHeroProps) {
  const { text } = useAgentWorkbenchLanguage()
  return (
    <div className="dsh-hero">
      <div className="dsh-hero__headline">
        <span className="dsh-hero__brand" aria-hidden="true">
          <img src="/artifex-agent-mark.png" alt="" />
        </span>
        <span className="dsh-hero__title">{text('洞察岗位未来', 'See the future of work')}</span>
      </div>
      <div className="dsh-hero__workspace-row">
        {onOpenWorkspacePicker !== undefined ? (
          <button
            type="button"
            className="dsh-hero__workspace"
            title={workspaceName}
            aria-label={text(`切换工作区，当前：${workspaceName}`, `Switch workspace. Current: ${workspaceName}`)}
            onClick={onOpenWorkspacePicker}
          >
            <FolderOpen size={15} strokeWidth={1.7} aria-hidden="true" />
            <span>{workspaceName}</span>
            <ChevronDown size={13} strokeWidth={1.7} aria-hidden="true" />
          </button>
        ) : (
          <span className="dsh-hero__workspace" title={workspaceName}>
            <FolderOpen size={15} strokeWidth={1.7} aria-hidden="true" />
            <span>{workspaceName}</span>
          </span>
        )}
        {modelControl}
      </div>
    </div>
  )
}
