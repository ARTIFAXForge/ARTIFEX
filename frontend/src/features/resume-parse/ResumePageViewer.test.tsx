import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { fetchResumePageImage } from './api.ts'
import { ResumePageViewer } from './ResumePageViewer.tsx'
import type { ReviewEvidenceRegion, ReviewPage } from './types.ts'

vi.mock('./api.ts', () => ({ fetchResumePageImage: vi.fn() }))

const mockedFetch = vi.mocked(fetchResumePageImage)

const pages: ReviewPage[] = [
  { page_no: 1, width: 595, height: 842, image_available: true },
  { page_no: 2, width: 595, height: 842, image_available: false },
]

const regions: ReviewEvidenceRegion[] = [
  {
    segment_id: 'seg_a',
    page_no: 1,
    rect: { left: 0.1, top: 0.2, width: 0.5, height: 0.04 },
    skill_ids: ['skill_cpp'],
    item_ids: ['skill_cpp'],
    state: 'review',
  },
  {
    segment_id: 'seg_b',
    page_no: 1,
    rect: { left: 0.1, top: 0.3, width: 0.4, height: 0.03 },
    skill_ids: [],
    item_ids: [],
    state: 'high',
  },
  {
    segment_id: 'seg_c',
    page_no: 2,
    rect: { left: 0.2, top: 0.5, width: 0.3, height: 0.03 },
    skill_ids: ['skill_qt'],
    item_ids: ['skill_qt', 'exp_0'],
    state: 'high',
  },
]

function renderViewer(overrides: Partial<Parameters<typeof ResumePageViewer>[0]> = {}) {
  const onSelectItem = vi.fn()
  render(
    <ResumePageViewer
      resumeId="resume_1"
      pages={pages}
      regions={regions}
      layoutSource="ocr"
      activeItemId={null}
      onSelectItem={onSelectItem}
      {...overrides}
    />,
  )
  return { onSelectItem }
}

beforeEach(() => {
  vi.clearAllMocks()
  mockedFetch.mockResolvedValue(new Blob([new Uint8Array([1, 2])], { type: 'image/webp' }))
  // jsdom 没有实现 object URL；标注定位不依赖它，桩掉即可。
  globalThis.URL.createObjectURL = vi.fn(() => 'blob:page-1')
  globalThis.URL.revokeObjectURL = vi.fn()
})

describe('ResumePageViewer', () => {
  it('positions each box with the normalised coordinates the backend gave', () => {
    renderViewer()

    const box = screen.getByRole('button', {
      name: /第 1 页的证据区域，关联 1 项/,
    })
    expect(box.style.left).toBe('10%')
    expect(box.style.top).toBe('20%')
    expect(box.style.width).toBe('50%')
    expect(box.style.height).toBe('4%')
  })

  it('only shows the current page and reports how many boxes it carries', () => {
    renderViewer()

    // seg_c 在第 2 页，不应出现在第 1 页的叠加层里。
    expect(screen.getByText('2 处标注')).toBeTruthy()
    expect(screen.getByText('第 1 / 2 页')).toBeTruthy()
  })

  it('selects the item a box belongs to when the box is clicked', () => {
    const { onSelectItem } = renderViewer()

    fireEvent.click(
      screen.getByRole('button', { name: /第 1 页的证据区域/ }),
    )

    expect(onSelectItem).toHaveBeenCalledWith('skill_cpp')
  })

  it('highlights experience evidence when that item is focused', async () => {
    renderViewer({ activeItemId: 'exp_0' })

    await waitFor(() => {
      expect(screen.getByText('第 2 / 2 页')).toBeTruthy()
    })
    expect(screen.getByRole('button', { name: /第 2 页的证据区域/ })).toHaveClass(
      'is-active',
    )
  })

  it('does not offer a region no skill actually cites', () => {
    renderViewer()

    // seg_b 没有技能引用：它只是位置提示，不该成为可点的按钮。
    const boxes = screen.getAllByRole('button', { hidden: true })
    const inert = boxes.filter((node) => node.className.includes('is-inert'))
    expect(inert).toHaveLength(1)
    expect((inert[0] as HTMLButtonElement).disabled).toBe(true)
  })

  it('follows the selected skill onto the page its evidence sits on', async () => {
    renderViewer({ activeItemId: 'skill_qt' })

    // skill_qt 的证据在第 2 页，视图要自己跳过去。
    await waitFor(() => {
      expect(screen.getByText('第 2 / 2 页')).toBeTruthy()
    })
  })

  it('fetches the page image through the API so the workspace header is sent', async () => {
    renderViewer()

    await waitFor(() => {
      expect(mockedFetch).toHaveBeenCalledWith('resume_1', 1, expect.anything())
    })
    await waitFor(() => {
      expect(screen.getByAltText('简历第 1 页').getAttribute('src')).toBe(
        'blob:page-1',
      )
    })
  })

  it('still shows the boxes when a page has no rendered image', async () => {
    renderViewer({ activeItemId: 'skill_qt' })

    await waitFor(() => {
      expect(screen.getByText('第 2 / 2 页')).toBeTruthy()
    })
    expect(
      screen.getByText('该页没有渲染出预览图，仅显示标注位置。'),
    ).toBeTruthy()
    expect(screen.queryByAltText('简历第 2 页')).toBeNull()
    // 底图缺失不影响标注：坐标本身仍然是真实的。
    expect(screen.getByText('1 处标注')).toBeTruthy()
  })

  it('says plainly that OCR coordinates are inferred', () => {
    renderViewer()

    expect(
      screen.getByText(/坐标由 OCR 识别推断，位置可能有偏差/),
    ).toBeTruthy()
  })

  it('marks PDF text-layer coordinates as exact instead', () => {
    renderViewer({ layoutSource: 'digital_pdf' })

    expect(screen.getByText(/坐标取自 PDF 内嵌文本层，位置精确/)).toBeTruthy()
  })
})
