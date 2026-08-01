import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
} from 'react'
import {
  motion,
  useAnimationFrame,
  useMotionValue,
  useReducedMotion,
  useTransform,
} from 'motion/react'
import './ShinyText.css'

type ShinyTextDirection = 'left' | 'right'

export type ShinyTextProps = {
  text: string
  disabled?: boolean
  speed?: number
  delay?: number
  className?: string
  color?: string
  shineColor?: string
  spread?: number
  yoyo?: boolean
  pauseOnHover?: boolean
  direction?: ShinyTextDirection
}

function getFiniteNumber(
  value: number,
  fallback: number,
  minimum: number,
) {
  return Number.isFinite(value) && value >= minimum ? value : fallback
}

export function ShinyText({
  text,
  disabled = false,
  speed = 2,
  delay = 0,
  className = '',
  color = '#b5b5b5',
  shineColor = '#ffffff',
  spread = 120,
  yoyo = false,
  pauseOnHover = false,
  direction = 'left',
}: ShinyTextProps) {
  const [isPaused, setIsPaused] = useState(false)
  const prefersReducedMotion = useReducedMotion()
  const progress = useMotionValue(direction === 'left' ? 0 : 100)
  const elapsedRef = useRef(0)
  const lastTimeRef = useRef<number | null>(null)
  const resolvedSpeed = getFiniteNumber(speed, 2, 0.1)
  const resolvedDelay = getFiniteNumber(delay, 0, 0)
  const spreadValue = Number.isFinite(spread) ? spread : 120
  const resolvedSpread = ((spreadValue % 360) + 360) % 360
  const animationDuration = resolvedSpeed * 1000
  const delayDuration = resolvedDelay * 1000
  const animationDisabled = disabled || prefersReducedMotion !== false
  const hoverPaused = pauseOnHover && isPaused

  useAnimationFrame((time) => {
    if (animationDisabled || hoverPaused) {
      lastTimeRef.current = null
      return
    }

    if (lastTimeRef.current === null) {
      lastTimeRef.current = time
      return
    }

    elapsedRef.current += time - lastTimeRef.current
    lastTimeRef.current = time

    const directionMultiplier = direction === 'left' ? 1 : -1
    const cycleDuration = animationDuration + delayDuration

    if (yoyo) {
      const fullCycle = cycleDuration * 2
      const cycleTime = elapsedRef.current % fullCycle
      let position = 0

      if (cycleTime < animationDuration) {
        position = (cycleTime / animationDuration) * 100
      } else if (cycleTime < cycleDuration) {
        position = 100
      } else if (cycleTime < cycleDuration + animationDuration) {
        position =
          100 -
          ((cycleTime - cycleDuration) / animationDuration) * 100
      }

      progress.set(
        directionMultiplier === 1 ? position : 100 - position,
      )
      return
    }

    const cycleTime = elapsedRef.current % cycleDuration
    const position =
      cycleTime < animationDuration
        ? (cycleTime / animationDuration) * 100
        : 100

    progress.set(
      directionMultiplier === 1 ? position : 100 - position,
    )
  })

  useEffect(() => {
    elapsedRef.current = 0
    lastTimeRef.current = null
    progress.set(direction === 'left' ? 0 : 100)
  }, [
    animationDisabled,
    animationDuration,
    delayDuration,
    direction,
    progress,
    yoyo,
  ])

  const backgroundPosition = useTransform(
    progress,
    (position) => `${150 - position * 2}% center`,
  )

  const handleMouseEnter = useCallback(() => {
    if (pauseOnHover) {
      setIsPaused(true)
    }
  }, [pauseOnHover])

  const handleMouseLeave = useCallback(() => {
    if (pauseOnHover) {
      setIsPaused(false)
    }
  }, [pauseOnHover])

  const gradientStyle: CSSProperties = {
    color,
    backgroundImage: `linear-gradient(${resolvedSpread}deg, ${color} 0%, ${color} 35%, ${shineColor} 50%, ${color} 65%, ${color} 100%)`,
    backgroundSize: '200% auto',
    backgroundClip: 'text',
    WebkitBackgroundClip: 'text',
    WebkitTextFillColor: 'transparent',
  }
  const staticStyle: CSSProperties = {
    color,
    backgroundImage: 'none',
    WebkitTextFillColor: color,
  }

  return (
    <motion.span
      className={['artifex-shiny-text', className]
        .filter(Boolean)
        .join(' ')}
      style={
        animationDisabled
          ? staticStyle
          : { ...gradientStyle, backgroundPosition }
      }
      onPointerEnter={handleMouseEnter}
      onPointerLeave={handleMouseLeave}
    >
      {text}
    </motion.span>
  )
}
