/**
 * 图谱页共用的模态壳。
 *
 * 用原生 `<dialog>` 而不是自绘浮层：焦点陷阱、Esc、惰性背景全部由平台给，
 * 我们只补三件平台没管的事——打开时把焦点送进指定控件、关闭时把焦点还给触发者、
 * 按住背景拖到框内松手不算「点了背景」（否则选中文本时会误关）。
 *
 * 从 GraphsPage 里搬出来是因为创建快照对话框现在有两个宿主：快照层的
 * GraphsPage，和目录层的 GraphWorkbench。留在原处会绕成循环依赖。
 */

import { useEffect, useRef, type ReactNode } from 'react'

export type GraphsDialogProps = {
  open: boolean
  className: string
  labelledBy: string
  describedBy?: string
  onRequestClose: () => void
  onAfterClose?: () => void
  initialFocusRef?: { current: HTMLElement | null }
  children: ReactNode
}

export function GraphsDialog({
  open,
  className,
  labelledBy,
  describedBy,
  onRequestClose,
  onAfterClose,
  initialFocusRef,
  children,
}: GraphsDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const backdropPressRef = useRef(false)
  const returnFocusRef = useRef<HTMLElement | null>(null)

  useEffect(() => {
    const dialog = dialogRef.current
    if (!dialog) return

    if (open && !dialog.open) {
      returnFocusRef.current = document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null
      dialog.showModal()
      initialFocusRef?.current?.focus()
    } else if (!open && dialog.open) {
      dialog.close()
    }
  }, [initialFocusRef, open])

  useEffect(() => () => {
    const dialog = dialogRef.current
    if (dialog?.open) dialog.close()
  }, [])

  function restoreFocus() {
    const target = returnFocusRef.current
    returnFocusRef.current = null
    if (target?.isConnected) target.focus()
  }

  return (
    <dialog
      className={className}
      ref={dialogRef}
      aria-labelledby={labelledBy}
      aria-describedby={describedBy}
      onCancel={(event) => {
        event.preventDefault()
        onRequestClose()
      }}
      onClose={() => {
        onRequestClose()
        restoreFocus()
        onAfterClose?.()
      }}
      onPointerDown={(event) => {
        backdropPressRef.current = event.target === dialogRef.current
      }}
      onClick={(event) => {
        if (
          backdropPressRef.current
          && event.target === dialogRef.current
        ) {
          onRequestClose()
        }
        backdropPressRef.current = false
      }}
    >
      {children}
    </dialog>
  )
}
