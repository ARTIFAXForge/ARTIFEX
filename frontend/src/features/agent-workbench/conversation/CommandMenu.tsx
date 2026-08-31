import { useEffect, useRef } from 'react'
import { X } from 'lucide-react'
import { useAgentWorkbenchLanguage } from '../i18n'

import { getBuiltInAgentCommands, type AgentCommandTemplate } from './commandTemplates'

export type CommandMenuProps = {
  open: boolean
  onClose: () => void
  onSelect: (command: AgentCommandTemplate) => void
}

/**
 * Composer 的轻量快捷指令选择器。
 *
 * 这里只承担“选一条预设写进输入框”这一件事；自定义指令管理会把高频菜单
 * 变成维护表单，也没有服务端同步语义，因此不放进当前交付范围。
 */
export function CommandMenu({ open, onClose, onSelect }: CommandMenuProps) {
  const { language, text } = useAgentWorkbenchLanguage()
  const panel = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    if (!open) return
    const frame = window.requestAnimationFrame(() => panel.current?.focus())
    const closeOutside = (event: PointerEvent): void => {
      if (
        event.target instanceof Node &&
        panel.current?.parentElement?.contains(event.target) !== true
      ) {
        onClose()
      }
    }
    const closeOnEscape = (event: KeyboardEvent): void => {
      if (event.key !== 'Escape') return
      event.preventDefault()
      onClose()
    }
    document.addEventListener('pointerdown', closeOutside)
    document.addEventListener('keydown', closeOnEscape)
    return () => {
      window.cancelAnimationFrame(frame)
      document.removeEventListener('pointerdown', closeOutside)
      document.removeEventListener('keydown', closeOnEscape)
    }
  }, [onClose, open])

  if (!open) return null

  return (
    <div
      ref={panel}
      className="dsh-command-menu"
      role="dialog"
      aria-label={text('常用指令', 'Prompt shortcuts')}
      tabIndex={-1}
    >
      <header className="dsh-command-menu__header">
        <div>
          <strong>{text('常用指令', 'Prompt shortcuts')}</strong>
          <span>{text('选择后写入输入框', 'Choose one to insert it')}</span>
        </div>
        <button type="button" aria-label={text('关闭常用指令', 'Close prompt shortcuts')} onClick={onClose}>
          <X size={14} />
        </button>
      </header>

      <div
        className="dsh-command-menu__list"
        role="region"
        aria-label={text('岗位能力模板', 'Role intelligence templates')}
      >
        {getBuiltInAgentCommands(language).map((command) => (
          <button
            key={command.id}
            type="button"
            className="dsh-command-menu__command"
            onClick={() => onSelect(command)}
          >
            <strong>{command.label}</strong>
            <span>{command.prompt}</span>
          </button>
        ))}
      </div>
    </div>
  )
}
