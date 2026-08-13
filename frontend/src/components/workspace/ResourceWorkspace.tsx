import {
  AlertCircle,
  ChevronLeft,
  ChevronRight,
  Inbox,
  LoaderCircle,
  X,
  type LucideIcon,
} from 'lucide-react'
import {
  useEffect,
  useRef,
  type ReactNode,
} from 'react'

type ResourcePageHeaderProps = {
  icon: LucideIcon
  headingId?: string
  eyebrow: string
  title: string
  description: string
  actions?: ReactNode
  context?: ReactNode
}

export function ResourcePageHeader({
  icon: Icon,
  headingId,
  eyebrow,
  title,
  description,
  actions,
  context,
}: ResourcePageHeaderProps) {
  return (
    <header className="rw-header">
      <div className="rw-header__identity">
        <span className="rw-header__icon" aria-hidden="true">
          <Icon size={20} strokeWidth={1.8} />
        </span>
        <div className="rw-header__copy">
          <span className="rw-eyebrow">{eyebrow}</span>
          <h1 id={headingId}>{title}</h1>
          <p>{description}</p>
        </div>
      </div>
      {(actions || context) && (
        <div className="rw-header__side">
          {context && <div className="rw-header__context">{context}</div>}
          {actions && <div className="rw-header__actions">{actions}</div>}
        </div>
      )}
    </header>
  )
}

type ResourceFeedbackProps = {
  tone?: 'loading' | 'error' | 'success' | 'notice'
  title?: string
  children: ReactNode
  action?: ReactNode
}

export function ResourceFeedback({
  tone = 'notice',
  title,
  children,
  action,
}: ResourceFeedbackProps) {
  const Icon = tone === 'loading' ? LoaderCircle : AlertCircle

  return (
    <div
      className={`rw-feedback rw-feedback--${tone}`}
      role={tone === 'error' ? 'alert' : 'status'}
    >
      <Icon
        className={tone === 'loading' ? 'rw-feedback__spinner' : undefined}
        size={18}
        strokeWidth={1.8}
        aria-hidden="true"
      />
      <div>
        {title && <strong>{title}</strong>}
        <div className="rw-feedback__body">{children}</div>
      </div>
      {action && <div className="rw-feedback__action">{action}</div>}
    </div>
  )
}

type ResourceEmptyProps = {
  title: string
  description: string
  action?: ReactNode
  headingLevel?: 2 | 3 | 4
}

export function ResourceEmpty({
  title,
  description,
  action,
  headingLevel = 2,
}: ResourceEmptyProps) {
  return (
    <div className="rw-empty">
      <span className="rw-empty__icon" aria-hidden="true">
        <Inbox size={22} strokeWidth={1.6} />
      </span>
      <div>
        {headingLevel === 4
          ? <h4>{title}</h4>
          : headingLevel === 3
            ? <h3>{title}</h3>
            : <h2>{title}</h2>}
        <p>{description}</p>
      </div>
      {action && <div className="rw-empty__action">{action}</div>}
    </div>
  )
}

type ResourcePaginationProps = {
  page: number
  total?: number
  rangeLabel?: string
  hasNext: boolean
  onPrevious: () => void
  onNext: () => void
  label: string
}

export function ResourcePagination({
  page,
  total,
  rangeLabel,
  hasNext,
  onPrevious,
  onNext,
  label,
}: ResourcePaginationProps) {
  return (
    <nav className="rw-pagination" aria-label={label}>
      <span>
        {rangeLabel ?? `第 ${page} 页`}
        {typeof total === 'number' ? ` · 共 ${total} 项` : ''}
      </span>
      <div>
        <button
          className="rw-icon-button"
          type="button"
          disabled={page <= 1}
          onClick={onPrevious}
          aria-label="上一页"
          title="上一页"
        >
          <ChevronLeft size={18} aria-hidden="true" />
        </button>
        <span className="rw-pagination__page">{page}</span>
        <button
          className="rw-icon-button"
          type="button"
          disabled={!hasNext}
          onClick={onNext}
          aria-label="下一页"
          title="下一页"
        >
          <ChevronRight size={18} aria-hidden="true" />
        </button>
      </div>
    </nav>
  )
}

type ResourceDrawerProps = {
  eyebrow: string
  title: string
  description?: string
  onClose: () => void
  children: ReactNode
  className?: string
}

export function ResourceDrawer({
  eyebrow,
  title,
  description,
  onClose,
  children,
  className = '',
}: ResourceDrawerProps) {
  const dialogRef = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    const dialog = dialogRef.current
    if (dialog && !dialog.open) dialog.showModal()

    return () => {
      if (dialog?.open) dialog.close()
    }
  }, [])

  return (
    <dialog
      ref={dialogRef}
      className={`rw-drawer ${className}`.trim()}
      aria-labelledby="rw-drawer-title"
      onCancel={(event) => {
        event.preventDefault()
        onClose()
      }}
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <article className="rw-drawer__panel">
        <header className="rw-drawer__header">
          <div>
            <span className="rw-eyebrow">{eyebrow}</span>
            <h2 id="rw-drawer-title">{title}</h2>
            {description && <p>{description}</p>}
          </div>
          <button
            className="rw-icon-button"
            type="button"
            onClick={onClose}
            aria-label="关闭"
            title="关闭"
          >
            <X size={19} aria-hidden="true" />
          </button>
        </header>
        <div className="rw-drawer__body">{children}</div>
      </article>
    </dialog>
  )
}
