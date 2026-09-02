import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ParticleLogo } from './ParticleLogo'

function setup({ reduced = false, transparent = false, loaded = true, size = 16, observer = false } = {}) {
  const frames = new Map<number, FrameRequestCallback>()
  let nextFrame = 0
  const request = vi.fn((callback: FrameRequestCallback) => { frames.set(++nextFrame, callback); return nextFrame })
  const cancel = vi.fn((id: number) => { frames.delete(id) })
  vi.stubGlobal('requestAnimationFrame', request)
  vi.stubGlobal('cancelAnimationFrame', cancel)
  vi.stubGlobal('CanvasRenderingContext2D', class {})
  vi.stubGlobal('devicePixelRatio', 3)
  vi.spyOn(performance, 'now').mockReturnValue(100)
  const context = {
    clearRect: vi.fn(), drawImage: vi.fn(), setTransform: vi.fn(), fillRect: vi.fn(),
    getImageData: vi.fn((_x: number, _y: number, width: number, height: number) => ({ data: new Uint8ClampedArray(width * height * 4).fill(transparent ? 0 : 255) })),
    globalAlpha: 1, fillStyle: '',
  }
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(context as unknown as CanvasRenderingContext2D)
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({ x: 0, y: 0, left: 0, top: 0, right: size, bottom: size, width: size, height: size, toJSON: () => ({}) })
  const motion = { matches: reduced, media: '', onchange: null, addListener: vi.fn(), removeListener: vi.fn(), addEventListener: vi.fn(), removeEventListener: vi.fn(), dispatchEvent: vi.fn(() => true) }
  vi.spyOn(window, 'matchMedia').mockReturnValue(motion)
  const images: EventTarget[] = []
  class LogoImage extends EventTarget {
    complete = loaded
    naturalWidth = loaded ? 100 : 0
    decoding = ''
    src = ''
    constructor() { super(); images.push(this) }
  }
  vi.stubGlobal('Image', LogoImage)
  const disconnect = vi.fn()
  vi.stubGlobal('ResizeObserver', observer ? class { observe = vi.fn(); disconnect = disconnect } : undefined)
  const view = render(<ParticleLogo />)
  const root = screen.getByRole('img')
  const flush = (time: number) => act(() => {
    const pending = [...frames.values()]
    frames.clear()
    for (const callback of pending) callback(time)
  })
  return { ...view, root, context, request, cancel, frames, flush, motion, disconnect, images }
}
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('particle logo animation lifecycle', () => {
  it('paints only while hovered, throttles animation, and cancels work on leave/unmount', () => {
    const { root, context, flush, frames, cancel, unmount } = setup()
    expect(context.setTransform).toHaveBeenCalledWith(2, 0, 0, 2, 0, 0)
    expect(context.fillRect).not.toHaveBeenCalled()
    fireEvent.mouseEnter(root)
    expect(root).toHaveAttribute('data-particle-active', 'true')
    expect(frames.size).toBe(1)
    flush(110)
    context.fillRect.mockClear()
    flush(120)
    expect(context.fillRect).not.toHaveBeenCalled()
    flush(800)
    expect(context.fillRect).toHaveBeenCalled()
    fireEvent.mouseLeave(root)
    expect(root).not.toHaveAttribute('data-particle-active')
    expect(frames.size).toBe(0)
    fireEvent.mouseEnter(root)
    unmount()
    expect(cancel).toHaveBeenCalled()
    expect(frames.size).toBe(0)
  })

  it('respects reduced motion, caps particle count and disconnects its observer', () => {
    const { root, context, frames, disconnect, unmount } = setup({ reduced: true, size: 100, observer: true })
    root.style.setProperty('--dsh-particle-logo-rgb', '1, 2, 3')
    fireEvent.mouseEnter(root)
    expect(context.fillRect.mock.calls.length).toBeGreaterThan(0)
    expect(context.fillRect.mock.calls.length).toBeLessThanOrEqual(900)
    expect(frames.size).toBe(0)
    fireEvent.mouseLeave(root)
    unmount()
    expect(disconnect).toHaveBeenCalledOnce()
  })

  it('rebuilds after image load and resize, including while animation is active', () => {
    const { root, images, context, frames, unmount } = setup({ loaded: false })
    fireEvent.mouseEnter(root)
    expect(root).not.toHaveAttribute('data-particle-active')
    fireEvent.resize(window)
    expect(context.drawImage).not.toHaveBeenCalled()
    Object.assign(images[0]!, { complete: true, naturalWidth: 100 })
    root.style.setProperty('--dsh-particle-logo-rgb', '1, 2, 3')
    act(() => images[0]!.dispatchEvent(new Event('load')))
    fireEvent.mouseEnter(root)
    expect(context.fillStyle).toBe('rgb(1, 2, 3)')
    fireEvent.resize(window)
    expect(frames.size).toBe(1)
    unmount()
    context.drawImage.mockClear()
    fireEvent.resize(window)
    act(() => images[0]!.dispatchEvent(new Event('load')))
    expect(context.drawImage).not.toHaveBeenCalled()
  })

  it.each([{ transparent: true }, { size: 0 }])('keeps the static accessible mark when sampling is unavailable: %j', (options) => {
    const { root, frames } = setup(options)
    fireEvent.mouseEnter(root)
    fireEvent.mouseLeave(root)
    expect(root).not.toHaveAttribute('data-particle-active')
    expect(frames.size).toBe(0)
  })

  it('falls back to the static mark when no canvas context is available', () => {
    vi.stubGlobal('CanvasRenderingContext2D', class {})
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
    render(<ParticleLogo />)
    fireEvent.mouseEnter(screen.getByRole('img'))
    expect(screen.getByRole('img')).not.toHaveAttribute('data-particle-active')
  })
})
