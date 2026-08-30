import {
  useEffect,
  type PointerEvent as ReactPointerEvent,
  type RefObject,
} from 'react'

type MarketingSurface = HTMLElement

export function useMarketingMotion(
  surfaceRef: RefObject<MarketingSurface | null>,
): void {
  useEffect(() => {
    const surface = surfaceRef.current
    if (!surface) return
    const hero = surface.querySelector<HTMLElement>('.marketing-hero')

    let frame = 0
    const reducedMotion = window.matchMedia(
      '(prefers-reduced-motion: reduce)',
    ).matches

    const updateScrollState = () => {
      frame = 0
      const heroExitRange = Math.max(
        (hero?.offsetHeight ?? window.innerHeight) * 0.6,
        1,
      )
      const heroExit = Math.min(
        Math.max(window.scrollY / heroExitRange, 0),
        1,
      )
      hero?.style.setProperty('--marketing-hero-exit', String(heroExit))
      surface.toggleAttribute('data-scrolled', window.scrollY > 56)
    }

    const scheduleScrollState = () => {
      if (frame !== 0) return
      frame = window.requestAnimationFrame(updateScrollState)
    }

    window.addEventListener('scroll', scheduleScrollState, { passive: true })
    window.addEventListener('resize', scheduleScrollState)
    updateScrollState()

    const revealTargets = Array.from(
      surface.querySelectorAll<HTMLElement>('[data-marketing-reveal]'),
    )

    if (reducedMotion || typeof IntersectionObserver === 'undefined') {
      revealTargets.forEach((target) => target.classList.add('is-revealed'))
    } else {
      revealTargets.forEach((target) => target.classList.add('is-motion-ready'))
      const revealObserver = new IntersectionObserver(
        (entries) => {
          entries.forEach((entry) => {
            if (!entry.isIntersecting) return
            entry.target.classList.add('is-revealed')
            revealObserver.unobserve(entry.target)
          })
        },
        { rootMargin: '0px 0px -12% 0px', threshold: 0.16 },
      )
      revealTargets.forEach((target) => revealObserver.observe(target))

      return () => {
        if (frame !== 0) window.cancelAnimationFrame(frame)
        window.removeEventListener('scroll', scheduleScrollState)
        window.removeEventListener('resize', scheduleScrollState)
        revealObserver.disconnect()
      }
    }

    return () => {
      if (frame !== 0) window.cancelAnimationFrame(frame)
      window.removeEventListener('scroll', scheduleScrollState)
      window.removeEventListener('resize', scheduleScrollState)
    }
  }, [surfaceRef])
}

export function updateMarketingPointer(
  event: ReactPointerEvent<MarketingSurface>,
): void {
  if (event.pointerType === 'touch') return
  const surface = event.currentTarget
  const rect = surface.getBoundingClientRect()
  const x = ((event.clientX - rect.left) / Math.max(rect.width, 1)) * 100
  const y = ((event.clientY - rect.top) / Math.max(rect.height, 1)) * 100
  surface.style.setProperty('--marketing-pointer-x', `${x.toFixed(2)}%`)
  surface.style.setProperty('--marketing-pointer-y', `${y.toFixed(2)}%`)
}

export function resetMarketingPointer(
  event: ReactPointerEvent<MarketingSurface>,
): void {
  event.currentTarget.style.setProperty('--marketing-pointer-x', '72%')
  event.currentTarget.style.setProperty('--marketing-pointer-y', '9%')
}

export function useDocumentMetadata(title: string, description: string): void {
  useEffect(() => {
    const previousTitle = document.title
    const meta = document.querySelector<HTMLMetaElement>(
      'meta[name="description"]',
    )
    const previousDescription = meta?.content ?? ''

    document.title = title
    meta?.setAttribute('content', description)

    return () => {
      document.title = previousTitle
      meta?.setAttribute('content', previousDescription)
    }
  }, [description, title])
}
