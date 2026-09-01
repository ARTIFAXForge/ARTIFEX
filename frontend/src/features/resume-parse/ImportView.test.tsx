import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { getTodayStats, uploadParseFiles } from './api.ts'
import { ImportView } from './ImportView.tsx'

vi.mock('./api.ts', () => ({
  getTodayStats: vi.fn(),
  uploadParseFiles: vi.fn(),
}))

describe('ImportView direct import', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    window.localStorage.clear()
    vi.mocked(getTodayStats).mockResolvedValue({
      parsed_count: 128,
      imported_count: 124,
      success_rate: 0.968,
      avg_seconds: 8.2,
      snapshot_limit: 100,
      snapshot_truncated: false,
    })
    vi.mocked(uploadParseFiles).mockResolvedValue({
      accepted: 1,
      items: [{ resume_id: 'resume_1', file_name: '简历.pdf', parse_status: 'pending' }],
      rejected: [],
    })
  })

  it('keeps two switches and removes job and threshold controls', async () => {
    render(<ImportView canManage onUploaded={vi.fn()} onOpenMobile={vi.fn()} />)
    expect(await screen.findByText('124')).toBeVisible()
    expect(screen.getByText('已入库')).toBeVisible()
    expect(screen.getByRole('switch', { name: '技能归一（对齐岗位图谱）' })).toBeChecked()
    expect(screen.getByRole('switch', { name: '幻觉防控 · 证据交叉验证' })).toBeChecked()
    expect(screen.queryByLabelText('预关联岗位')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('自动入库阈值')).not.toBeInTheDocument()
  })

  it('submits only the retained settings', async () => {
    const onUploaded = vi.fn()
    render(<ImportView canManage onUploaded={onUploaded} onOpenMobile={vi.fn()} />)
    const file = new File(['resume'], '简历.pdf', { type: 'application/pdf' })
    fireEvent.change(screen.getByLabelText('选择简历文件'), { target: { files: [file] } })
    fireEvent.click(screen.getByRole('button', { name: '开始解析（1）' }))
    await waitFor(() => expect(uploadParseFiles).toHaveBeenCalledWith(
      [file],
      { normalize_skills: true, hallucination_guard: true },
      expect.any(AbortSignal),
    ))
    await waitFor(() => expect(onUploaded).toHaveBeenCalled())
  })
})
