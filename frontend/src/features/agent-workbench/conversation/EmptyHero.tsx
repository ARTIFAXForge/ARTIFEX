import type { ReactNode } from 'react'
import { ChevronDown, FolderOpen, Sparkles } from 'lucide-react'
import './conversation.css'

export type EmptyHeroProps = {
  workspaceName: string
  modelControl?: ReactNode
}

/** Harness 的空会话首屏：品牌标题、预览标识与当前工作区。 */
export function EmptyHero({ workspaceName, modelControl }: EmptyHeroProps) {
  return (
    <div className="dsh-hero">
      <div className="dsh-hero__headline">
        <span className="dsh-hero__brand" aria-hidden="true">
          <Sparkles size={20} strokeWidth={1.8} />
        </span>
        <span className="dsh-hero__title">探索未至之境</span>
        <span className="dsh-hero__preview">预览版</span>
      </div>
      <div className="dsh-hero__workspace-row">
        <span className="dsh-hero__workspace" title={workspaceName}>
          <FolderOpen size={15} strokeWidth={1.7} aria-hidden="true" />
          <span>{workspaceName}</span>
          <ChevronDown size={13} strokeWidth={1.7} aria-hidden="true" />
        </span>
        {modelControl}
      </div>
    </div>
  )
}
