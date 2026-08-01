import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from 'react'
import {
  motion,
  useAnimationFrame,
  useMotionValue,
  useReducedMotion,
  useTransform,
} from 'motion/react'
import './GradientText.css'

type GradientDirection = 'horizontal' | 'vertical' | 'diagonal'

type GradientTextProps = {
  children: ReactNode
  className?: string
  colors?: readonly string[]
  animationSpeed?: number
  showBorder?: boolean
  direction?: GradientDirection
  pauseOnHover?: boolean
  yoyo?: boolean
}

const defaultColors = ['#5227ff', '#ff9ffc', '#b497cf'] as const

export function GradientText({
  children,
  className = '',
  colors = defaultColors,
  animationSpeed = 8,
  showBorder = false,
  direction = 'horizontal',
  pauseOnHover = false,
  yoyo = true,
}: GradientTextProps) {
  const [isPaused, setIsPaused] = useState(false)
  const prefersReducedMotion = useReducedMotion()
  const progress = useMotionValue(0)
  const elapsedRef = useRef(0)
  const lastTimeRef = useRef<number | null>(null)
  const resolvedSpeed =
    Number.isFinite(animationSpeed) && animationSpeed > 0
      ? animationSpeed
      : 8
  const animationDuration = resolvedSpeed * 1000
  const usableColors = colors.filter(
    (color) => typeof color === 'string' && color.trim().length > 0,
  )
  const resolvedColors =
    usableColors.length > 0 ? usableColors : defaultColors

  useAnimationFrame((time) => {
    if (isPaused || prefersReducedMotion !== false) {
      lastTimeRef.current = null
      return
    }

    if (lastTimeRef.current === null) {
      lastTimeRef.current = time
      return
    }

    const deltaTime = time - lastTimeRef.current
    lastTimeRef.current = time
    elapsedRef.current += deltaTime

    if (yoyo) {
      const fullCycle = animationDuration * 2
      const cycleTime = elapsedRef.current % fullCycle

      progress.set(
        cycleTime < animationDuration
          ? (cycleTime / animationDuration) * 100
          : 100 -
              ((cycleTime - animationDuration) / animationDuration) *
                100,
      )
      return
    }

    progress.set(
      ((elapsedRef.current % animationDuration) / animationDuration) *
        100,
    )
  })

  useEffect(() => {
    elapsedRef.current = 0
    lastTimeRef.current = null
    progress.set(0)
  }, [animationDuration, progress, prefersReducedMotion, yoyo])

  const backgroundPosition = useTransform(progress, (position) => {
    if (direction === 'vertical') {
      return `50% ${position}%`
    }

    return `${position}% 50%`
  })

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

  const gradientAngle =
    direction === 'horizontal'
      ? 'to right'
      : direction === 'vertical'
        ? 'to bottom'
        : 'to bottom right'
  const gradientColors = [...resolvedColors, resolvedColors[0]].join(', ')
  const gradientStyle: CSSProperties = {
    backgroundImage: `linear-gradient(${gradientAngle}, ${gradientColors})`,
    backgroundSize:
      direction === 'horizontal'
        ? '300% 100%'
        : direction === 'vertical'
          ? '100% 300%'
          : '300% 300%',
    backgroundRepeat: 'repeat',
  }

  return (
    <motion.span
      className={[
        'animated-gradient-text',
        showBorder ? 'animated-gradient-text--bordered' : '',
        className,
      ]
        .filter(Boolean)
        .join(' ')}
      onMouseEnter={handleMouseEnter}
      onMouseLeave={handleMouseLeave}
    >
      {showBorder && (
        <motion.span
          aria-hidden="true"
          className="animated-gradient-text__overlay"
          style={{ ...gradientStyle, backgroundPosition }}
        />
      )}
      <motion.span
        className="animated-gradient-text__content"
        style={{ ...gradientStyle, backgroundPosition }}
      >
        {children}
      </motion.span>
    </motion.span>
  )
}
