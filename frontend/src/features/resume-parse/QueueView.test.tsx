import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { cancelParseItem, getParseQueue } from './api.ts'
import { QueueView } from './QueueView.tsx'
import type { ParseQueuePage } from './types.ts'

vi.mock('./api.ts', () => ({
  getParseQueue: vi.fn(),
  cancelParseItem: vi.fn(),
  createManualEntry: vi.fn(),
  deleteParseItem: vi.fn(),
  ignoreParseItem: vi.fn(),
  retryParseItem: vi.fn(),
}))

const page: ParseQueuePage = {
  items: [
    {
      id: 'resume_done', file_name: '张三.pdf', file_type: 'pdf', candidate_name: '张三',
      status: 'confirmed', queue_position: null, progress: 1, stage: 'completed',
      stage_label: '解析完成', confidence: 0.96, low_confidence_count: 2, skill_count: 12,
      submitted_at: '2026-09-01T09:00:00+08:00', talent_id: 'resume_done', error: null,
    },
    {
      id: 'resume_running', file_name: '李四.docx', file_type: 'docx', candidate_name: null,
      status: 'parsing', queue_position: null, progress: 0.45, stage: 'skill_recall',
      stage_label: '召回技能候选', confidence: null, low_confidence_count: null, skill_count: null,
      submitted_at: '2026-09-01T09:01:00+08:00', talent_id: null, error: null,
    },
  ],
  counts: { all: 2, parsing: 1, confirmed: 1, failed: 0 },
  page: 1,
  page_size: 20,
  total: 2,
  has_next: false,
  snapshot_limit: 100,
  snapshot_truncated: false,
}

describe('QueueView direct import', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(getParseQueue).mockResolvedValue(page)
    vi.mocked(cancelParseItem).mockResolvedValue(undefined)
  })

  it('uses four statuses and opens imported talents directly', async () => {
    const onOpenTalent = vi.fn()
    render(<QueueView canManage onOpenTalent={onOpenTalent} />)
    expect(await screen.findByRole('button', { name: '已入库 1' })).toBeVisible()
    expect(screen.queryByText('待校对')).not.toBeInTheDocument()
    expect(screen.getByText('召回技能候选 · 45%')).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: '查看人才' }))
    expect(onOpenTalent).toHaveBeenCalledWith('resume_done')
  })

  it('still permits cancelling an in-flight parse', async () => {
    render(<QueueView canManage onOpenTalent={vi.fn()} />)
    fireEvent.click(await screen.findByRole('button', { name: '取消解析' }))
    await waitFor(() => expect(cancelParseItem).toHaveBeenCalledWith('resume_running'))
  })
})
