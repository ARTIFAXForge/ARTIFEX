import type { ReactNode } from 'react'
import { ChevronDown, FolderOpen, Sparkles } from 'lucide-react'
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
  return (
    <div className="dsh-hero">
      <div className="dsh-hero__headline">
        <span className="dsh-hero__brand" aria-hidden="true">
          <Sparkles size={20} strokeWidth={1.8} />
        </span>
        <span className="dsh-hero__title">洞察岗位未来</span>
      </div>
      <div className="dsh-hero__workspace-row">
        {onOpenWorkspacePicker !== undefined ? (
          <button
            type="button"
            className="dsh-hero__workspace"
            title={workspaceName}
            aria-label={`切换工作区，当前：${workspaceName}`}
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
