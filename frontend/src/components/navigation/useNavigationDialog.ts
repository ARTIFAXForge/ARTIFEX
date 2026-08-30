import {
  useEffect,
  useRef,
  type RefObject,
} from 'react'

/*
 * `select` 和 `textarea` 必须在列——原生表单控件不带 `tabindex`，
 * `[tabindex]:not([tabindex="-1"])` 捞不到它们。漏掉的后果是：当弹层里
 * 最后一个可聚焦元素恰好是下拉或多行输入时，Tab 会直接跑出焦点陷阱。
 */
const focusableSelector = [
  'button:not([disabled])',
  'input:not([disabled])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  '[href]',
  '[tabindex]:not([tabindex="-1"])',
].join(',')

export function useNavigationDialog<
  T extends HTMLElement,
  R extends HTMLElement = HTMLElement,
>(
  onClose: () => void,
  focusOnOpen = true,
  enabled = true,
  returnFocusRef?: RefObject<R | null>,
) {
  const panelRef = useRef<HTMLElement>(null)
  const initialFocusRef = useRef<T>(null)

  useEffect(() => {
    if (!enabled) {
      return
    }

    const previouslyFocused =
      returnFocusRef?.current ??
      (document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null)
    const originalOverflow = document.body.style.overflow
    const originalPaddingRight = document.body.style.paddingRight
    const scrollbarWidth =
      window.innerWidth - document.documentElement.clientWidth

    document.body.style.overflow = 'hidden'

    if (scrollbarWidth > 0) {
      const currentPaddingRight =
        Number.parseFloat(
          window.getComputedStyle(document.body).paddingRight,
        ) || 0

      document.body.style.paddingRight = `${currentPaddingRight + scrollbarWidth}px`
    }

    if (focusOnOpen) {
      initialFocusRef.current?.focus()
    }

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        event.preventDefault()
        onClose()
        return
      }

      if (event.key !== 'Tab' || !panelRef.current) {
        return
      }

      const focusableElements = Array.from(
        panelRef.current.querySelectorAll<HTMLElement>(focusableSelector),
      )

      if (focusableElements.length === 0) {
        return
      }

      const firstElement = focusableElements[0]
      const lastElement = focusableElements[focusableElements.length - 1]

      if (!panelRef.current.contains(document.activeElement)) {
        event.preventDefault()
        ;(event.shiftKey ? lastElement : firstElement).focus()
        return
      }

      if (event.shiftKey && document.activeElement === firstElement) {
        event.preventDefault()
        lastElement.focus()
      } else if (
        !event.shiftKey &&
        document.activeElement === lastElement
      ) {
        event.preventDefault()
        firstElement.focus()
      }
    }

    document.addEventListener('keydown', handleKeyDown)

    return () => {
      document.removeEventListener('keydown', handleKeyDown)
      document.body.style.overflow = originalOverflow
      document.body.style.paddingRight = originalPaddingRight
      previouslyFocused?.focus()
    }
  }, [enabled, focusOnOpen, onClose, returnFocusRef])

  return { initialFocusRef, panelRef }
}
