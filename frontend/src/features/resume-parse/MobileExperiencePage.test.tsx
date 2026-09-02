import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { getParseQueue, uploadParseFiles } from './api.ts'
import { MobileExperiencePage } from './MobileExperiencePage.tsx'
import type { ParseQueuePage } from './types.ts'

vi.mock('./api.ts', () => ({
  getParseQueue: vi.fn(),
  uploadParseFiles: vi.fn(),
}))

const queue: ParseQueuePage = {
  items: [{
    id: 'resume_1',
    file_name: '张三.pdf',
    file_type: 'pdf',
    candidate_name: '张三',
    status: 'confirmed',
    queue_position: null,
    progress: 1,
    stage: 'completed',
    stage_label: '解析完成',
    confidence: 0.92,
    low_confidence_count: 0,
    skill_count: 12,
    submitted_at: '2026-09-01T09:00:00+08:00',
    talent_id: 'resume_1',
    error: null,
  }],
  counts: { all: 1, parsing: 0, confirmed: 1, failed: 0 },
  page: 1,
  page_size: 5,
  total: 1,
  has_next: false,
  snapshot_limit: 100,
  snapshot_truncated: false,
}

describe('MobileExperiencePage direct import', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(getParseQueue).mockResolvedValue(queue)
    vi.mocked(uploadParseFiles).mockResolvedValue({
      accepted: 1,
      items: [{ resume_id: 'resume_2', file_name: '李四.pdf', parse_status: 'pending' }],
      rejected: [],
    })
  })

  it('shows only the two parsing controls and opens an imported talent', async () => {
    const onOpenTalent = vi.fn()
    render(<MobileExperiencePage canManage onExit={vi.fn()} onOpenTalent={onOpenTalent} />)
    expect(screen.getByText('技能归一')).toBeVisible()
    expect(screen.getByText('幻觉防控')).toBeVisible()
    expect(screen.queryByText('预关联岗位')).not.toBeInTheDocument()
    expect(screen.queryByText('自动入库阈值')).not.toBeInTheDocument()
    fireEvent.click(await screen.findByRole('button', { name: /张三/ }))
    expect(onOpenTalent).toHaveBeenCalledWith('resume_1')
  })

  it('uploads with the two switches and explains direct import', async () => {
    render(<MobileExperiencePage canManage onExit={vi.fn()} onOpenTalent={vi.fn()} />)
    const file = new File(['resume'], '李四.pdf', { type: 'application/pdf' })
    fireEvent.change(screen.getByLabelText('选择一份简历'), { target: { files: [file] } })
    await waitFor(() => expect(uploadParseFiles).toHaveBeenCalledWith(
      [file],
      { normalize_skills: true, hallucination_guard: true },
    ))
    expect(await screen.findByText(/解析成功后会直接进入人才库/)).toBeVisible()
  })
})
