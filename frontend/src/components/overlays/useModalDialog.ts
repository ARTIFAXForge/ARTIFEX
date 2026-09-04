import {
  useEffect,
  useRef,
  type RefObject,
} from 'react'

const focusableSelector = [
  'button:not([disabled])',
  'input:not([disabled])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  '[href]',
  '[tabindex]:not([tabindex="-1"])',
].join(',')

type ModalEntry = {
  token: symbol
  panel: HTMLElement
  initialFocusRef: RefObject<HTMLElement | null>
  returnTargets: HTMLElement[]
}

const modalStack: ModalEntry[] = []
let bodyLockCount = 0
let originalBodyOverflow = ''
let originalBodyPaddingRight = ''

function isUnavailable(element: HTMLElement): boolean {
  if (element.closest('[hidden], [inert], [aria-hidden="true"]')) return true
  const style = window.getComputedStyle(element)
  return style.display === 'none' || style.visibility === 'hidden'
}

function focusableElements(panel: HTMLElement): HTMLElement[] {
  return Array.from(
    panel.querySelectorAll<HTMLElement>(focusableSelector),
  ).filter((element) => !isUnavailable(element))
}

function appendReturnTargets(
  target: HTMLElement[],
  candidates: readonly HTMLElement[],
): void {
  for (const candidate of candidates) {
    if (!target.includes(candidate)) target.push(candidate)
  }
}

function focusModal(entry: ModalEntry): void {
  const target = entry.initialFocusRef.current
    ?? focusableElements(entry.panel)[0]
    ?? entry.panel
  target.focus()
}

function lockBodyScroll(): void {
  if (bodyLockCount === 0) {
    originalBodyOverflow = document.body.style.overflow
    originalBodyPaddingRight = document.body.style.paddingRight
    const scrollbarWidth = window.innerWidth - document.documentElement.clientWidth

    document.body.style.overflow = 'hidden'
    if (scrollbarWidth > 0) {
      const currentPaddingRight =
        Number.parseFloat(window.getComputedStyle(document.body).paddingRight) || 0
      document.body.style.paddingRight = `${currentPaddingRight + scrollbarWidth}px`
    }
  }
  bodyLockCount += 1
}

function unlockBodyScroll(): void {
  bodyLockCount = Math.max(0, bodyLockCount - 1)
  if (bodyLockCount !== 0) return
  document.body.style.overflow = originalBodyOverflow
  document.body.style.paddingRight = originalBodyPaddingRight
}

export type ModalDialogOptions<R extends HTMLElement> = {
  enabled?: boolean
  focusOnOpen?: boolean
  lockScroll?: boolean
  onClose: () => void
  returnFocusRef?: RefObject<R | null>
}

/**
 * Shared keyboard and focus lifecycle for custom modal surfaces.
 *
 * Native `<dialog>.showModal()` remains preferable for new generic modals. This
 * hook keeps bespoke full-screen and navigation surfaces accessible without
 * duplicating Escape, focus wrapping, scroll locking, or focus restoration.
 */
export function useModalDialog<
  T extends HTMLElement,
  P extends HTMLElement = HTMLElement,
  R extends HTMLElement = HTMLElement,
>({
  enabled = true,
  focusOnOpen = true,
  lockScroll = true,
  onClose,
  returnFocusRef,
}: ModalDialogOptions<R>) {
  const panelRef = useRef<P>(null)
  const initialFocusRef = useRef<T>(null)
  const onCloseRef = useRef(onClose)

  useEffect(() => {
    onCloseRef.current = onClose
  }, [onClose])

  useEffect(() => {
    if (!enabled) return

    const token = Symbol('modal-dialog')
    const panel = panelRef.current
    if (!panel) return
    const previouslyFocused =
      returnFocusRef?.current
      ?? (document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null)

    const containedEntries = modalStack.filter((entry) =>
      panel.contains(entry.panel),
    )
    const returnTargets: HTMLElement[] = []
    if (previouslyFocused !== null && !panel.contains(previouslyFocused)) {
      returnTargets.push(previouslyFocused)
    }
    for (const contained of containedEntries) {
      appendReturnTargets(returnTargets, contained.returnTargets)
    }
    const entry: ModalEntry = {
      token,
      panel,
      initialFocusRef: initialFocusRef as RefObject<HTMLElement | null>,
      returnTargets,
    }
    const firstContainedIndex = modalStack.findIndex((candidate) =>
      panel.contains(candidate.panel),
    )
    if (firstContainedIndex < 0) {
      modalStack.push(entry)
    } else {
      // React mounts descendant effects before ancestor effects. Insert an
      // ancestor below its already-registered descendants instead of treating
      // it as the newest/topmost modal.
      modalStack.splice(firstContainedIndex, 0, entry)
      for (const contained of containedEntries) {
        appendReturnTargets(contained.returnTargets, returnTargets)
      }
    }
    if (lockScroll) lockBodyScroll()

    function isTopmost(): boolean {
      return modalStack[modalStack.length - 1]?.token === token
    }

    if (focusOnOpen && isTopmost()) focusModal(entry)

    function handleKeyDown(event: KeyboardEvent): void {
      if (!isTopmost()) return

      if (event.key === 'Escape') {
        event.preventDefault()
        event.stopPropagation()
        onCloseRef.current()
        return
      }

      const currentPanel = panelRef.current
      if (event.key !== 'Tab' || !currentPanel) return

      const elements = focusableElements(currentPanel)
      if (elements.length === 0) {
        event.preventDefault()
        currentPanel.focus()
        return
      }

      const first = elements[0]
      const last = elements[elements.length - 1]
      const active = document.activeElement

      if (!currentPanel.contains(active)) {
        event.preventDefault()
        ;(event.shiftKey ? last : first).focus()
      } else if (event.shiftKey && (active === first || active === currentPanel)) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && (active === last || active === currentPanel)) {
        event.preventDefault()
        first.focus()
      }
    }

    document.addEventListener('keydown', handleKeyDown)

    return () => {
      document.removeEventListener('keydown', handleKeyDown)
      const stackIndex = modalStack.findIndex((candidate) =>
        candidate.token === token,
      )
      const wasTopmost = stackIndex >= 0 && stackIndex === modalStack.length - 1
      if (stackIndex >= 0) {
        for (const candidate of modalStack.slice(stackIndex + 1)) {
          if (
            panel.contains(candidate.panel)
            || candidate.returnTargets.some((target) => panel.contains(target))
          ) {
            appendReturnTargets(candidate.returnTargets, returnTargets)
          }
        }
        modalStack.splice(stackIndex, 1)
      }
      if (lockScroll) unlockBodyScroll()

      if (!wasTopmost) return
      const nextModal = modalStack[modalStack.length - 1]
      if (nextModal !== undefined) {
        const targetInNextModal = returnTargets.find((target) =>
          target.isConnected && nextModal.panel.contains(target),
        )
        if (targetInNextModal !== undefined) targetInNextModal.focus()
        else focusModal(nextModal)
        return
      }
      returnTargets.find((target) => target.isConnected)?.focus()
    }
  }, [enabled, focusOnOpen, lockScroll, returnFocusRef])

  return { initialFocusRef, panelRef }
}
