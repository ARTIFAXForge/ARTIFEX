import { useEffect, useRef, useState } from 'react'

type LogoParticle = {
  targetX: number
  targetY: number
  originX: number
  originY: number
  size: number
  opacity: number
  phase: number
}

const logoSrc = '/artifex-agent-mark.png'
const maxParticles = 900

function pseudoRandom(index: number, salt: number): number {
  const value = Math.sin(index * 91.17 + salt * 37.31) * 43758.5453
  return value - Math.floor(value)
}

function sampleLogoParticles(
  width: number,
  height: number,
  image: HTMLImageElement,
): LogoParticle[] {
  const sampleCanvas = document.createElement('canvas')
  sampleCanvas.width = width
  sampleCanvas.height = height
  const sampleContext = sampleCanvas.getContext('2d')
  if (sampleContext === null) return []

  const markSize = Math.max(1, Math.min(width, height) - 4)
  const markX = (width - markSize) / 2
  const markY = (height - markSize) / 2
  sampleContext.clearRect(0, 0, width, height)
  sampleContext.drawImage(image, markX, markY, markSize, markSize)

  const pixels = sampleContext.getImageData(0, 0, width, height).data
  const targets: Array<{ x: number; y: number }> = []
  for (let y = 0; y < height; y += 2) {
    for (let x = 0; x < width; x += 2) {
      if (pixels[(y * width + x) * 4 + 3] > 90) targets.push({ x, y })
    }
  }

  const stride = Math.max(1, Math.ceil(targets.length / maxParticles))
  return targets
    .filter((_, index) => index % stride === 0)
    .slice(0, maxParticles)
    .map((target, index) => {
      const angle = pseudoRandom(index, 1) * Math.PI * 2
      const distance = 12 + pseudoRandom(index, 2) * 36
      return {
        targetX: target.x,
        targetY: target.y,
        originX: target.x + Math.cos(angle) * distance,
        originY: target.y + Math.sin(angle) * distance,
        size: 1.05 + pseudoRandom(index, 3) * 1.05,
        opacity: 0.56 + pseudoRandom(index, 4) * 0.4,
        phase: pseudoRandom(index, 5) * Math.PI * 2,
      }
    })
}

function readParticleColor(element: HTMLElement): string {
  return getComputedStyle(element)
    .getPropertyValue('--dsh-particle-logo-rgb')
    .trim() || '188, 190, 192'
}

/** 静止时显示产品标识；鼠标进入后，粒子从周围聚合回同一标识。 */
export function ParticleLogo() {
  const rootRef = useRef<HTMLSpanElement | null>(null)
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const activateRef = useRef<(active: boolean) => void>(() => {})
  const readyRef = useRef(false)
  const [particleActive, setParticleActive] = useState(false)

  useEffect(() => {
    const root = rootRef.current
    const canvas = canvasRef.current
    if (root === null || canvas === null) return
    if (typeof CanvasRenderingContext2D === 'undefined') return
    const context = canvas.getContext('2d')
    if (context === null) return

    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)')
    const logoImage = new Image()
    logoImage.decoding = 'async'
    let particles: LogoParticle[] = []
    let width = 0
    let height = 0
    let frame = 0
    let active = false
    let startedAt = 0
    let lastPaint = 0
    let progress = 0
    let rgb = readParticleColor(root)

    const paint = (time: number): void => {
      context.clearRect(0, 0, width, height)
      if (!active || particles.length === 0) return
      const eased = 1 - Math.pow(1 - progress, 3)
      context.fillStyle = `rgb(${rgb})`
      for (const particle of particles) {
        const settle = Math.sin(time * 0.0022 + particle.phase) * eased * 0.42
        const x = particle.originX
          + (particle.targetX - particle.originX) * eased
          + settle
        const y = particle.originY
          + (particle.targetY - particle.originY) * eased
          + Math.cos(time * 0.0018 + particle.phase) * eased * 0.34
        context.globalAlpha = particle.opacity * (0.3 + eased * 0.7)
        context.fillRect(x, y, particle.size, particle.size)
      }
      context.globalAlpha = 1
    }

    const animate = (time: number): void => {
      frame = 0
      if (!active) return
      progress = reducedMotion.matches
        ? 1
        : Math.min(1, (time - startedAt) / 620)
      if (time - lastPaint >= 30 || progress === 1) {
        lastPaint = time
        paint(time)
      }
      if (!reducedMotion.matches) frame = window.requestAnimationFrame(animate)
    }

    const start = (): void => {
      if (frame !== 0) window.cancelAnimationFrame(frame)
      frame = 0
      if (!active) {
        context.clearRect(0, 0, width, height)
        return
      }
      progress = reducedMotion.matches ? 1 : 0
      startedAt = performance.now()
      paint(startedAt)
      if (!reducedMotion.matches) frame = window.requestAnimationFrame(animate)
    }

    const rebuild = (): void => {
      if (!logoImage.complete || logoImage.naturalWidth === 0) return
      const bounds = root.getBoundingClientRect()
      width = Math.round(bounds.width)
      height = Math.round(bounds.height)
      if (width <= 0 || height <= 0) return
      const pixelRatio = Math.min(window.devicePixelRatio || 1, 2)
      canvas.width = Math.round(width * pixelRatio)
      canvas.height = Math.round(height * pixelRatio)
      context.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0)
      particles = sampleLogoParticles(width, height, logoImage)
      rgb = readParticleColor(root)
      readyRef.current = particles.length > 0
      if (active) start()
    }

    activateRef.current = (nextActive: boolean): void => {
      if (!readyRef.current) return
      active = nextActive
      start()
    }

    const resizeObserver = typeof ResizeObserver === 'undefined'
      ? null
      : new ResizeObserver(rebuild)
    resizeObserver?.observe(root)
    if (resizeObserver === null) window.addEventListener('resize', rebuild)
    reducedMotion.addEventListener('change', start)

    logoImage.addEventListener('load', rebuild)
    logoImage.src = logoSrc
    if (logoImage.complete) rebuild()

    return () => {
      readyRef.current = false
      activateRef.current = () => {}
      if (frame !== 0) window.cancelAnimationFrame(frame)
      resizeObserver?.disconnect()
      if (resizeObserver === null) window.removeEventListener('resize', rebuild)
      reducedMotion.removeEventListener('change', start)
      logoImage.removeEventListener('load', rebuild)
      context.clearRect(0, 0, width, height)
    }
  }, [])

  const setActive = (active: boolean): void => {
    if (!readyRef.current) return
    setParticleActive(active)
    activateRef.current(active)
  }

  return (
    <span
      ref={rootRef}
      className="dsh-particle-logo"
      role="img"
      aria-label="ARTIFEX"
      data-particle-active={particleActive || undefined}
      onMouseEnter={() => setActive(true)}
      onMouseLeave={() => setActive(false)}
    >
      <span className="dsh-particle-logo__mark" aria-hidden="true" />
      <canvas
        ref={canvasRef}
        className="dsh-particle-logo__canvas"
        aria-hidden="true"
      />
    </span>
  )
}
