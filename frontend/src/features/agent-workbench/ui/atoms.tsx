import { useEffect } from 'react'
import type { ButtonHTMLAttributes, ReactNode } from 'react'
import { cx } from './cx'
import './primitives.css'

/** 视觉族，各自对应一组 --dsw-alias-button-* 令牌。 */
export type ButtonVariant = 'primary' | 'ghost' | 'outline' | 'danger'

/**
 * 胶囊按钮。`md` 是 36px 的标准形态，`sm` 用于密集行。
 * 行为全部走原生按钮属性，组件本身不持有任何状态。
 */
export function Button({
  variant = 'ghost',
  size = 'md',
  icon,
  className,
  children,
  ...rest
}: {
  variant?: ButtonVariant
  size?: 'md' | 'sm'
  icon?: ReactNode
  className?: string
  children?: ReactNode
} & ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      className={cx(
        'dsh-btn',
        `dsh-btn--${variant}`,
        `dsh-btn--${size}`,
        variant === 'danger' && 'dsh-btn--outline',
        className,
      )}
      {...rest}
    >
      {icon != null && <span className="dsh-btn__icon">{icon}</span>}
      {children}
    </button>
  )
}

/** 四态状态点：绿色完成 / 琥珀待人工 / 蓝色进行中 / 红色失败。 */
export type StateDotState = 'done' | 'warning' | 'ongoing' | 'error'

/** 外圈 3×3 点阵的 8 个格子（10px 网格上的 2px 像素），从左上顺时针。 */
const matrixCells: readonly (readonly [number, number])[] = [
  [0, 0],
  [4, 0],
  [8, 0],
  [8, 4],
  [8, 8],
  [4, 8],
  [0, 8],
  [0, 4],
]

/**
 * 状态点。进行中用像素点阵的「追逐」动画（每格 125ms 相位差、离散亮度档，
 * 不做补间——这正是它读起来像仪表而不像 spinner 的原因）。
 *
 * 本身 aria-hidden：状态语义要由相邻文本承担。
 */
export function StateDot({
  state,
  size = 10,
  className,
}: {
  state: StateDotState
  size?: number
  className?: string
}) {
  if (state === 'ongoing') {
    return (
      <svg
        className={cx('dsh-dot-matrix', className)}
        data-state="ongoing"
        width={size}
        height={size}
        viewBox="0 0 10 10"
        shapeRendering="crispEdges"
        aria-hidden="true"
      >
        {matrixCells.map(([x, y], index) => (
          <rect
            key={`${x}-${y}`}
            className="dsh-dot-matrix__cell"
            x={x}
            y={y}
            width="2"
            height="2"
            /* 负延迟让每一格从挂载起就处在正确的相位上。 */
            style={{
              animationDelay: `${(index - matrixCells.length) * 125}ms`,
            }}
          />
        ))}
      </svg>
    )
  }
  return (
    <span
      className={cx('dsh-dot', className)}
      data-state={state}
      style={{ width: size, height: size }}
      aria-hidden="true"
    />
  )
}

/** 小圆角标签。`active` 是选中态（浅填充 + 内描边）。 */
export function Pill({
  active = false,
  className,
  children,
  ...rest
}: {
  active?: boolean
  className?: string
  children?: ReactNode
} & ButtonHTMLAttributes<HTMLSpanElement>) {
  return (
    <span
      className={cx('dsh-pill', active && 'dsh-pill--active', className)}
      {...rest}
    >
      {children}
    </span>
  )
}

const toastFadeMs = 1000

/**
 * 一次性播报条。停留 `holdMs` 后淡出，淡出结束再卸载。
 *
 * 调用方用 `key` 区分两次播报：同一条文案重复出现时换 key 才会重新走
 * 「停留 → 淡出」的周期，而不是复用一个已经淡完的节点。
 */
export function Toast({
  text,
  icon,
  holdMs = 3000,
  onDone,
}: {
  text: string
  icon?: ReactNode
  holdMs?: number
  onDone: () => void
}) {
  useEffect(() => {
    const timer = window.setTimeout(onDone, holdMs + toastFadeMs)
    return () => window.clearTimeout(timer)
  }, [holdMs, onDone])

  return (
    <div
      className="dsh-toast"
      role="status"
      style={{ '--dsh-toast-hold': `${holdMs}ms` } as React.CSSProperties}
    >
      {icon != null && <span className="dsh-toast__icon">{icon}</span>}
      <span>{text}</span>
    </div>
  )
}
