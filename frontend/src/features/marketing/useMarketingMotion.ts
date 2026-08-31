import {
  useEffect,
  type PointerEvent as ReactPointerEvent,
  type RefObject,
} from 'react'

type MarketingSurface = HTMLElement

function clampUnit(value: number): number {
  return Math.min(Math.max(value, 0), 1)
}

function smoothStep(start: number, end: number, value: number): number {
  const progress = clampUnit((value - start) / Math.max(end - start, 0.0001))
  return progress * progress * (3 - 2 * progress)
}

export function useMarketingMotion(
  surfaceRef: RefObject<MarketingSurface | null>,
): void {
  useEffect(() => {
    const surface = surfaceRef.current
    if (!surface) return
    const hero = surface.querySelector<HTMLElement>('.marketing-hero')
    const sceneTargets = Array.from(
      surface.querySelectorAll<HTMLElement>('[data-marketing-scene]'),
    )
    const journey = surface.querySelector<HTMLElement>('[data-marketing-journey]')
    const differences = surface.querySelector<HTMLElement>('.technology-differences')
    const differenceItems = Array.from(
      surface.querySelectorAll<HTMLElement>('[data-difference-item]'),
    )

    let frame = 0
    let smoothedJourneyProgress: number | undefined
    const smoothedSceneProgress = new Map<HTMLElement, number>()
    const reducedMotion = window.matchMedia(
      '(prefers-reduced-motion: reduce)',
    ).matches

    const updateScrollState = () => {
      frame = 0
      let keepAnimating = false
      const heroExitRange = Math.max(
        (hero?.offsetHeight ?? window.innerHeight) * 0.6,
        1,
      )
      const heroExit = clampUnit(window.scrollY / heroExitRange)
      hero?.style.setProperty('--marketing-hero-exit', String(heroExit))
      surface.toggleAttribute('data-scrolled', window.scrollY > 56)

      const viewportHeight = Math.max(window.innerHeight, 1)
      const sceneStates = sceneTargets.map((scene) => {
        const rect = scene.getBoundingClientRect()
        const targetProgress = clampUnit(
          (viewportHeight - rect.top) / (viewportHeight + rect.height),
        )
        const previousProgress = smoothedSceneProgress.get(scene) ?? targetProgress
        const progress = reducedMotion
          ? targetProgress
          : previousProgress + (targetProgress - previousProgress) * 0.18
        const enter = smoothStep(0.02, 0.22, progress)
        const exit = 1 - smoothStep(0.48, 0.78, progress)

        smoothedSceneProgress.set(scene, progress)
        keepAnimating ||= Math.abs(targetProgress - progress) > 0.0005
        return {
          distanceFromStage: Math.abs(rect.top - viewportHeight * 0.08),
          focus: enter * exit,
          scene,
          progress,
          visible: rect.bottom > viewportHeight * 0.08
            && rect.top < viewportHeight * 0.92,
        }
      })
      const differenceStates = differenceItems.map((item, index) => {
        const rect = item.getBoundingClientRect()
        return {
          distanceFromFocus: Math.abs(
            rect.top + rect.height * 0.5 - viewportHeight * 0.52,
          ),
          index,
          item,
        }
      })

      sceneStates.forEach(({ scene, progress, focus, visible }) => {
        const drift = reducedMotion ? 0 : (0.5 - progress) * 190
        const opacity = reducedMotion ? 1 : 0.2 + focus * 0.8
        const scale = reducedMotion ? 1 : 0.94 + focus * 0.06
        const sheen = reducedMotion
          ? 0
          : clampUnit(1 - Math.abs(progress - 0.28) / 0.24) * 0.24

        scene.style.setProperty('--scene-progress', progress.toFixed(4))
        scene.style.setProperty('--scene-focus', focus.toFixed(4))
        scene.style.setProperty('--scene-opacity', opacity.toFixed(4))
        scene.style.setProperty('--scene-scale', scale.toFixed(4))
        scene.style.setProperty('--scene-copy-x', `${(-drift * 0.5).toFixed(2)}px`)
        scene.style.setProperty('--scene-visual-x', `${(drift * 0.68).toFixed(2)}px`)
        scene.style.setProperty('--scene-content-y', `${(drift * 0.22).toFixed(2)}px`)
        scene.style.setProperty('--scene-content-y-reverse', `${(-drift * 0.16).toFixed(2)}px`)
        scene.style.setProperty('--scene-tilt', `${(drift * 0.014).toFixed(3)}deg`)
        scene.style.setProperty('--scene-ghost-x', `${(drift * 0.92).toFixed(2)}px`)
        scene.style.setProperty('--scene-ghost-opacity', (0.025 + focus * 0.035).toFixed(4))
        scene.style.setProperty('--scene-wipe-x', `${(progress * 250 - 100).toFixed(2)}%`)
        scene.style.setProperty('--scene-sheen-opacity', sheen.toFixed(4))
        scene.toggleAttribute('data-scene-visible', visible)
      })

      if (journey) {
        const rect = journey.getBoundingClientRect()
        const scrollRange = Math.max(rect.height - viewportHeight, 1)
        const targetProgress = clampUnit(-rect.top / scrollRange)
        const previousProgress = smoothedJourneyProgress ?? targetProgress
        const progress = reducedMotion
          ? targetProgress
          : previousProgress + (targetProgress - previousProgress) * 0.18
        const activeScene = sceneStates
          .filter(({ scene, visible }) => visible && journey.contains(scene))
          .sort((left, right) => left.distanceFromStage - right.distanceFromStage)[0]

        smoothedJourneyProgress = progress
        keepAnimating ||= Math.abs(targetProgress - progress) > 0.0005
        journey.style.setProperty('--journey-progress', progress.toFixed(4))
        journey.toggleAttribute(
          'data-journey-active',
          !reducedMotion
            && rect.top < viewportHeight * 0.82
            && rect.bottom > viewportHeight * 0.18,
        )
        if (activeScene) {
          journey.dataset.activeScene = activeScene.scene.dataset.marketingScene ?? ''
        }
      }

      if (differences && differenceStates.length > 0) {
        const activeDifference = differenceStates.sort(
          (left, right) => left.distanceFromFocus - right.distanceFromFocus,
        )[0]
        differences.dataset.activeDifference = String(activeDifference.index)
        differenceStates.forEach(({ index, item }) => {
          item.toggleAttribute('data-difference-active', index === activeDifference.index)
        })
      }

      if (keepAnimating) {
        frame = window.requestAnimationFrame(updateScrollState)
      }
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
