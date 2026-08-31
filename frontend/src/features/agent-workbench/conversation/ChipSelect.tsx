import { useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { ChevronDown } from 'lucide-react'
import { Menu } from '../ui/Menu'
import type { MenuSection } from '../ui/Menu'
import { Tooltip } from '../ui/Tooltip'
import { cx } from '../ui/cx'
import './composer.css'

export type ChipSelectProps = {
  /** 触发器上的常驻名字（模型名 / 控件名）。 */
  label: string
  /** 名字后面那截当前取值，用 caption 色退一层。 */
  value?: string
  icon?: ReactNode
  sections: MenuSection[]
  selectedId: string
  onSelect: (id: string) => void
  disabled?: boolean
  /** 禁用时解释原因；启用时作为普通提示。 */
  tooltip?: string
  menuWidth?: number
}

/**
 * 输入卡控件行上的胶囊选择器（模型档位、监管模式共用一个形态）。
 *
 * 菜单向上开：触发器坐在卡片底边，向下开会顶出视口。
 * 触发器按下时不抢焦点——输入卡的草稿光标要留在原处（见 InputBar 的 keepFocus）。
 */
export function ChipSelect({
  label,
  value,
  icon,
  sections,
  selectedId,
  onSelect,
  disabled = false,
  tooltip,
  menuWidth,
}: ChipSelectProps) {
  const [open, setOpen] = useState(false)
  const trigger = useRef<HTMLButtonElement | null>(null)

  const button = (
    <button
      ref={trigger}
      type="button"
      className="dsh-select__trigger"
      aria-haspopup="menu"
      aria-expanded={open}
      disabled={disabled}
      onClick={() => setOpen((current) => !current)}
    >
      {icon != null && <span aria-hidden="true">{icon}</span>}
      <span className="dsh-select__label">{label}</span>
      {value !== undefined && (
        <span className="dsh-select__value">{value}</span>
      )}
      <span
        className={cx('dsh-select__chevron', open && 'is-open')}
        aria-hidden="true"
      >
        <ChevronDown size={12} strokeWidth={2} />
      </span>
    </button>
  )

  return (
    <Menu
      className="dsh-select"
      open={open}
      onOpenChange={(next) => {
        setOpen(next)
        // 关闭时把焦点还给触发器，键盘用户不会掉回文档开头。
        if (!next) trigger.current?.focus()
      }}
      sections={sections}
      selectedId={selectedId}
      onSelect={(id) => {
        setOpen(false)
        onSelect(id)
        trigger.current?.focus()
      }}
      align="end"
      side="top"
      width={menuWidth}
      anchor={
        tooltip === undefined ? (
          button
        ) : (
          // 菜单打开时压掉气泡：这时该说话的是菜单本身。
          <Tooltip label={tooltip} side="top" delayMs={500} disabled={open}>
            {button}
          </Tooltip>
        )
      }
    />
  )
}
