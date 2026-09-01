import {
  Children,
  Fragment,
  isValidElement,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type ChangeEvent,
  type ChangeEventHandler,
  type CSSProperties,
  type KeyboardEvent,
  type ReactElement,
  type ReactNode,
} from 'react'
import { createPortal } from 'react-dom'
import { Check, ChevronDown } from 'lucide-react'

import './ThemedSelect.css'

type OptionElementProps = {
  children?: ReactNode
  disabled?: boolean
  hidden?: boolean
  label?: string
  value?: string | number | readonly string[]
}

type ParsedOption = {
  disabled: boolean
  key: string
  label: ReactNode
  searchLabel: string
  value: string
}

export type ThemedSelectProps = {
  'aria-describedby'?: string
  'aria-current'?: boolean | 'false' | 'true' | 'page' | 'step' | 'location' | 'date' | 'time' | undefined
  'aria-invalid'?: boolean | 'false' | 'true' | 'grammar' | 'spelling'
  'aria-label'?: string
  'aria-labelledby'?: string
  'data-testid'?: string
  autoFocus?: boolean
  children: ReactNode
  className?: string
  defaultValue?: string | number
  disabled?: boolean
  id?: string
  name?: string
  onBlur?: React.FocusEventHandler<HTMLButtonElement>
  onChange?: ChangeEventHandler<HTMLSelectElement>
  onFocus?: React.FocusEventHandler<HTMLButtonElement>
  onValueChange?: (value: string) => void
  required?: boolean
  style?: CSSProperties
  tabIndex?: number
  title?: string
  value?: string | number
}

function textFromNode(node: ReactNode): string {
  if (typeof node === 'string' || typeof node === 'number') return String(node)
  if (!node) return ''
  if (Array.isArray(node)) return node.map(textFromNode).join('')
  if (isValidElement<{ children?: ReactNode }>(node)) {
    return textFromNode(node.props.children)
  }
  return ''
}

function readOptions(children: ReactNode): ParsedOption[] {
  const options: ParsedOption[] = []

  function visit(node: ReactNode): void {
    Children.forEach(node, (child) => {
      if (!isValidElement(child)) return

      if (child.type === Fragment) {
        visit((child.props as { children?: ReactNode }).children)
        return
      }

      if (child.type !== 'option') {
        visit((child.props as { children?: ReactNode }).children)
        return
      }

      const option = child as ReactElement<OptionElementProps>
      if (option.props.hidden) return
      const rawValue = option.props.value
      const value = Array.isArray(rawValue)
        ? rawValue.map(String).join(',')
        : String(rawValue ?? textFromNode(option.props.children))
      const label = option.props.label ?? option.props.children
      options.push({
        disabled: Boolean(option.props.disabled),
        key: `${String(option.key ?? value)}-${options.length}`,
        label,
        searchLabel: textFromNode(label).trim().toLocaleLowerCase(),
        value,
      })
    })
  }

  visit(children)
  return options
}

function firstEnabledIndex(options: ParsedOption[]): number {
  return options.findIndex((option) => !option.disabled)
}

function nextEnabledIndex(
  options: ParsedOption[],
  from: number,
  direction: 1 | -1,
): number {
  if (!options.length) return -1
  for (let step = 1; step <= options.length; step += 1) {
    const index = (from + direction * step + options.length) % options.length
    if (!options[index]?.disabled) return index
  }
  return -1
}

/**
 * 全站统一的自绘下拉选择器。
 *
 * 浏览器原生 select 的展开层由操作系统绘制，Windows 浅色模式尤其容易出现
 * 蓝底白字的系统菜单，无法跟随产品主题。这个组件保留 combobox/listbox 语义、
 * 标签关联、键盘操作和受控表单接口，只把可见触发器与展开层改为主题化实现。
 */
export function ThemedSelect({
  'aria-describedby': ariaDescribedBy,
  'aria-current': ariaCurrent,
  'aria-invalid': ariaInvalid,
  'aria-label': ariaLabel,
  'aria-labelledby': ariaLabelledBy,
  'data-testid': dataTestId,
  autoFocus,
  children,
  className,
  defaultValue,
  disabled = false,
  id,
  name,
  onBlur,
  onChange,
  onFocus,
  onValueChange,
  required = false,
  style,
  tabIndex,
  title,
  value,
}: ThemedSelectProps) {
  const generatedId = useId()
  const listboxId = `${generatedId}-listbox`
  const options = useMemo(() => readOptions(children), [children])
  const controlled = value !== undefined
  const [internalValue, setInternalValue] = useState(() => String(defaultValue ?? ''))
  const selectedValue = controlled ? String(value) : internalValue
  const selectedIndex = options.findIndex((option) => option.value === selectedValue)
  const fallbackIndex = selectedIndex >= 0 ? selectedIndex : firstEnabledIndex(options)
  const selectedOption = options[fallbackIndex]
  const [open, setOpen] = useState(false)
  const [portalHost, setPortalHost] = useState<Element | null>(null)
  const [activeIndex, setActiveIndex] = useState(fallbackIndex)
  const [placement, setPlacement] = useState<{
    bottom?: number
    left: number
    maxHeight: number
    top?: number
    width: number
  } | null>(null)
  const triggerRef = useRef<HTMLButtonElement | null>(null)
  const menuRef = useRef<HTMLDivElement | null>(null)
  const typeaheadRef = useRef('')
  const typeaheadTimerRef = useRef<number | null>(null)

  useEffect(() => {
    if (!open) return

    function updatePlacement(): void {
      const trigger = triggerRef.current
      if (!trigger) return
      const rect = trigger.getBoundingClientRect()
      const visualViewport = window.visualViewport
      const margin = 8
      const gap = 6
      const viewportLeft = visualViewport?.offsetLeft ?? 0
      const viewportTop = visualViewport?.offsetTop ?? 0
      const viewportWidth = visualViewport?.width ?? window.innerWidth
      const viewportHeight = visualViewport?.height ?? window.innerHeight
      const viewportRight = viewportLeft + viewportWidth
      const viewportBottom = viewportTop + viewportHeight
      const availableBelow = viewportBottom - rect.bottom - margin - gap
      const availableAbove = rect.top - viewportTop - margin - gap
      const useAbove = availableBelow < 180 && availableAbove > availableBelow
      const availableHeight = Math.max(72, useAbove ? availableAbove : availableBelow)
      const maxHeight = Math.min(320, availableHeight)
      const availableWidth = Math.max(0, viewportWidth - margin * 2)
      const width = Math.min(Math.max(rect.width, 180), availableWidth)
      const left = Math.min(
        Math.max(viewportLeft + margin, rect.left),
        Math.max(viewportLeft + margin, viewportRight - margin - width),
      )
      setPlacement(useAbove
        ? { bottom: window.innerHeight - rect.top + gap, left, maxHeight, width }
        : { left, maxHeight, top: rect.bottom + gap, width })
    }

    function handleOutsidePointer(event: PointerEvent): void {
      const target = event.target as Node
      if (triggerRef.current?.contains(target) || menuRef.current?.contains(target)) return
      setOpen(false)
    }

    updatePlacement()
    window.addEventListener('resize', updatePlacement)
    window.addEventListener('scroll', updatePlacement, true)
    window.visualViewport?.addEventListener('resize', updatePlacement)
    window.visualViewport?.addEventListener('scroll', updatePlacement)
    document.addEventListener('pointerdown', handleOutsidePointer)
    return () => {
      window.removeEventListener('resize', updatePlacement)
      window.removeEventListener('scroll', updatePlacement, true)
      window.visualViewport?.removeEventListener('resize', updatePlacement)
      window.visualViewport?.removeEventListener('scroll', updatePlacement)
      document.removeEventListener('pointerdown', handleOutsidePointer)
    }
  }, [open])

  useEffect(() => {
    if (!open || activeIndex < 0) return
    const frame = window.requestAnimationFrame(() => {
      const activeOption = menuRef.current
        ?.querySelector<HTMLElement>(`[data-option-index="${activeIndex}"]`)
      activeOption?.scrollIntoView?.({ block: 'nearest' })
    })
    return () => window.cancelAnimationFrame(frame)
  }, [activeIndex, open])

  useEffect(() => () => {
    if (typeaheadTimerRef.current !== null) {
      window.clearTimeout(typeaheadTimerRef.current)
    }
  }, [])

  function choose(option: ParsedOption): void {
    if (option.disabled) return
    if (!controlled) setInternalValue(option.value)
    onValueChange?.(option.value)
    if (onChange) {
      const target = { name: name ?? '', value: option.value }
      onChange({ target, currentTarget: target } as unknown as ChangeEvent<HTMLSelectElement>)
    }
    setOpen(false)
    triggerRef.current?.focus()
  }

  function openMenu(): void {
    // Modal dialogs live in the browser top layer. A body-level portal would sit behind
    // their backdrop regardless of z-index, so menus opened inside a dialog stay in it.
    setPortalHost(triggerRef.current?.closest('dialog') ?? document.body)
    setActiveIndex(fallbackIndex)
    setOpen(true)
  }

  function moveActive(direction: 1 | -1): void {
    const start = activeIndex >= 0 ? activeIndex : fallbackIndex
    setActiveIndex(nextEnabledIndex(options, start, direction))
  }

  function handleKeyDown(event: KeyboardEvent<HTMLButtonElement>): void {
    if (disabled) return
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      if (!open) {
        openMenu()
      } else {
        moveActive(event.key === 'ArrowDown' ? 1 : -1)
      }
      return
    }
    if (event.key === 'Home' || event.key === 'End') {
      if (!open) return
      event.preventDefault()
      const direction = event.key === 'Home' ? 1 : -1
      const edge = event.key === 'Home' ? -1 : 0
      setActiveIndex(nextEnabledIndex(options, edge, direction))
      return
    }
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      if (!open) {
        openMenu()
      } else if (activeIndex >= 0 && options[activeIndex]) {
        choose(options[activeIndex])
      }
      return
    }
    if (event.key === 'Escape' && open) {
      event.preventDefault()
      setOpen(false)
      return
    }
    if (event.key === 'Tab') {
      setOpen(false)
      return
    }
    if (event.key.length !== 1 || event.ctrlKey || event.metaKey || event.altKey) return

    typeaheadRef.current += event.key.toLocaleLowerCase()
    if (typeaheadTimerRef.current !== null) window.clearTimeout(typeaheadTimerRef.current)
    typeaheadTimerRef.current = window.setTimeout(() => {
      typeaheadRef.current = ''
    }, 500)
    const match = options.findIndex((option) => (
      !option.disabled && option.searchLabel.startsWith(typeaheadRef.current)
    ))
    const matchedOption = options[match]
    if (match >= 0 && matchedOption) {
      event.preventDefault()
      setActiveIndex(match)
      if (!open) choose(matchedOption)
    }
  }

  const triggerClassName = ['ui-select__trigger', className].filter(Boolean).join(' ')
  const activeOptionId = activeIndex >= 0 ? `${listboxId}-option-${activeIndex}` : undefined

  return (
    <span className="ui-select" style={style}>
      {name ? <input type="hidden" name={name} value={selectedValue} /> : null}
      <button
        ref={triggerRef}
        id={id}
        type="button"
        role="combobox"
        className={triggerClassName}
        aria-activedescendant={open ? activeOptionId : undefined}
        aria-controls={listboxId}
        aria-current={ariaCurrent}
        aria-describedby={ariaDescribedBy}
        aria-expanded={open}
        aria-haspopup="listbox"
        aria-invalid={ariaInvalid}
        aria-label={ariaLabel}
        aria-labelledby={ariaLabelledBy}
        aria-required={required || undefined}
        autoFocus={autoFocus}
        data-testid={dataTestId}
        data-value={selectedValue}
        disabled={disabled}
        onBlur={onBlur}
        onClick={() => {
          if (open) setOpen(false)
          else openMenu()
        }}
        onFocus={onFocus}
        onKeyDown={handleKeyDown}
        tabIndex={tabIndex}
        title={title ?? (selectedOption?.searchLabel || undefined)}
      >
        <span className={`ui-select__value${selectedValue === '' ? ' is-placeholder' : ''}`}>
          {selectedOption?.label ?? ''}
        </span>
        <ChevronDown className="ui-select__chevron" size={15} strokeWidth={1.8} aria-hidden="true" />
      </button>
      {open && placement && portalHost ? createPortal(
        <div
          ref={menuRef}
          id={listboxId}
          role="listbox"
          className="ui-select__menu"
          aria-label={ariaLabel}
          aria-labelledby={ariaLabel ? undefined : ariaLabelledBy}
          style={{
            bottom: placement.bottom,
            left: placement.left,
            maxHeight: placement.maxHeight,
            top: placement.top,
            width: placement.width,
          }}
        >
          {options.map((option, index) => {
            const selected = option.value === selectedValue
            return (
              <div
                id={`${listboxId}-option-${index}`}
                key={option.key}
                role="option"
                className={`ui-select__option${index === activeIndex ? ' is-active' : ''}${selected ? ' is-selected' : ''}`}
                aria-disabled={option.disabled || undefined}
                aria-selected={selected}
                data-option-index={index}
                onClick={() => choose(option)}
                onMouseEnter={() => {
                  if (!option.disabled) setActiveIndex(index)
                }}
                onPointerDown={(event) => event.preventDefault()}
                title={option.searchLabel || undefined}
              >
                <span>{option.label}</span>
                {selected ? <Check size={15} strokeWidth={2} aria-hidden="true" /> : null}
              </div>
            )
          })}
        </div>,
        portalHost,
      ) : null}
    </span>
  )
}
