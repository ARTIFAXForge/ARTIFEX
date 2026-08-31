import { useEffect, useRef, useState } from 'react'
import type { KeyboardEvent, ReactNode } from 'react'
import { Check } from 'lucide-react'
import { cx } from './cx'
import './primitives.css'

export type MenuItem = {
  id: string
  label: string
  /** 第二行说明，用于「档位 + 一句话解释」这类选择器。 */
  description?: string
  icon?: ReactNode
  disabled?: boolean
  danger?: boolean
}

export type MenuSection = {
  /** 分组标题；省略则不渲染标题行。 */
  heading?: string
  items: MenuItem[]
}

export type MenuProps = {
  open: boolean
  onOpenChange: (open: boolean) => void
  sections: MenuSection[]
  selectedId?: string | null
  onSelect: (id: string) => void
  align?: 'start' | 'end'
  side?: 'top' | 'bottom'
  width?: number
  anchor: ReactNode
  className?: string
}

/**
 * 触发器 + 下拉卡。
 *
 * 三条键盘规则照抄上游：
 *   ↑/↓ 在可选项之间移动高亮（跳过 disabled，两端环绕）
 *   Enter / Space 选中当前高亮项
 *   Escape 关闭并把焦点还给触发器
 *
 * 关闭还有一条指针规则：卡片打开期间，落在根节点之外的 pointerdown 关闭它。
 * 用 pointerdown 而不是 click，是为了让「点开另一个触发器」这个动作只发生一次
 * 状态变化，不会出现关闭再打开的闪烁。
 */
export function Menu({
  open,
  onOpenChange,
  sections,
  selectedId,
  onSelect,
  align = 'start',
  side = 'bottom',
  width,
  anchor,
  className,
}: MenuProps) {
  const root = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    if (!open) return
    const closeOutside = (event: PointerEvent): void => {
      if (
        event.target instanceof Node &&
        root.current?.contains(event.target) !== true
      ) {
        onOpenChange(false)
      }
    }
    document.addEventListener('pointerdown', closeOutside)
    return () => document.removeEventListener('pointerdown', closeOutside)
  }, [onOpenChange, open])

  return (
    <div className={cx('dsh-menu', className)} ref={root}>
      {anchor}
      {/* 列表只在展开时挂载，高亮状态因此天然随开合复位——不需要一个
          「打开时把高亮设回选中项」的 effect。 */}
      {open && (
        <MenuList
          sections={sections}
          selectedId={selectedId ?? null}
          onSelect={onSelect}
          onClose={() => onOpenChange(false)}
          align={align}
          side={side}
          width={width}
        />
      )}
    </div>
  )
}

function MenuList({
  sections,
  selectedId,
  onSelect,
  onClose,
  align,
  side,
  width,
}: {
  sections: MenuSection[]
  selectedId: string | null
  onSelect: (id: string) => void
  onClose: () => void
  align: 'start' | 'end'
  side: 'top' | 'bottom'
  width: number | undefined
}) {
  const list = useRef<HTMLDivElement | null>(null)
  const selectable = sections
    .flatMap((section) => section.items)
    .filter((item) => item.disabled !== true)

  // 初值就是当前选中项：键盘用户的第一次 ↓ 从「现在是什么」出发，
  // 而不是从上一次浏览停在哪。
  const [activeId, setActiveId] = useState<string | null>(
    () => selectedId ?? selectable[0]?.id ?? null,
  )

  // 挂载后把焦点移进卡片，键盘导航才有落点；关闭时由触发器接回焦点。
  useEffect(() => {
    list.current?.focus({ preventScroll: true })
  }, [])

  function move(delta: number): void {
    if (selectable.length === 0) return
    const index = selectable.findIndex((item) => item.id === activeId)
    const next =
      index < 0
        ? delta > 0
          ? 0
          : selectable.length - 1
        : (index + delta + selectable.length) % selectable.length
    setActiveId(selectable[next]?.id ?? null)
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>): void {
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      move(1)
      return
    }
    if (event.key === 'ArrowUp') {
      event.preventDefault()
      move(-1)
      return
    }
    if (event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      onClose()
      return
    }
    if (event.key === 'Enter' || event.key === ' ') {
      if (activeId === null) return
      event.preventDefault()
      onSelect(activeId)
    }
  }

  return (
    <div
      ref={list}
      className={cx(
        'dsh-menu__list',
        side === 'top' && 'dsh-menu__list--top',
        align === 'end' && 'dsh-menu__list--end',
      )}
      style={width === undefined ? undefined : { minWidth: width }}
      role="menu"
      tabIndex={-1}
      onKeyDown={onKeyDown}
    >
      {sections.map((section, sectionIndex) => (
        <div key={section.heading ?? `section-${sectionIndex}`}>
          {sectionIndex > 0 && section.heading === undefined && (
            <div className="dsh-menu__sep" aria-hidden="true" />
          )}
          {section.heading !== undefined && (
            <div className="dsh-menu__heading">{section.heading}</div>
          )}
          {section.items.map((item) => (
            <button
              key={item.id}
              type="button"
              role="menuitemradio"
              aria-checked={item.id === selectedId}
              className={cx(
                'dsh-menu__item',
                item.danger === true && 'dsh-menu__item--danger',
              )}
              data-active={item.id === activeId ? 'true' : undefined}
              disabled={item.disabled}
              onMouseEnter={() => setActiveId(item.id)}
              onClick={() => onSelect(item.id)}
            >
              {item.icon != null && (
                <span className="dsh-menu__check" aria-hidden="true">
                  {item.icon}
                </span>
              )}
              <span className="dsh-menu__copy">
                <span className="dsh-menu__label">{item.label}</span>
                {item.description !== undefined && (
                  <span className="dsh-menu__desc">{item.description}</span>
                )}
              </span>
              <span className="dsh-menu__check" aria-hidden="true">
                {item.id === selectedId && <Check size={16} />}
              </span>
            </button>
          ))}
        </div>
      ))}
    </div>
  )
}
