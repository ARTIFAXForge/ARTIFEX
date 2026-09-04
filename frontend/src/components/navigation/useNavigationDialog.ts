import type { RefObject } from 'react'

import { useModalDialog } from '../overlays/useModalDialog'

export function useNavigationDialog<
  T extends HTMLElement,
  R extends HTMLElement = HTMLElement,
>(
  onClose: () => void,
  focusOnOpen = true,
  enabled = true,
  returnFocusRef?: RefObject<R | null>,
) {
  return useModalDialog<T, HTMLElement, R>({
    enabled,
    focusOnOpen,
    onClose,
    returnFocusRef,
  })
}
