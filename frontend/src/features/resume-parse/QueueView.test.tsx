import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiRequestError } from '../../api/client.ts'
import {
  cancelParseItem,
  createManualEntry,
  deleteParseItem,
  getParseQueue,
  ignoreParseItem,
  retryParseItem,
} from './api.ts'
import { QueueView, type QueueViewProps } from './QueueView.tsx'
import type {
  ParseQueueCounts,
  ParseQueueItem,
  ParseQueuePage,
} from './types.ts'

vi.mock('./api.ts', () => ({
  getParseQueue: vi.fn(),
  cancelParseItem: vi.fn(),
  retryParseItem: vi.fn(),
  ignoreParseItem: vi.fn(),
  createManualEntry: vi.fn(),
  deleteParseItem: vi.fn(),
}))

/** 真实解析状态适配后的筛选计数。 */
const counts: ParseQueueCounts = {
  all: 46,
  parsing: 3,
  review: 5,
  confirmed: 36,
  failed: 2,
}

/** 真实 /resumes 列表及详情适配后的五态队列样例。 */
const seedItems: ParseQueueItem[] = [
  {
    id: 'q_lixiaoyu',
    file_name: '李晓雨_简历.pdf',
    file_type: 'pdf',
    candidate_name: '李晓雨',
    status: 'confirmed',
    queue_position: null,
    progress: 1,
    stage: 'completed',
    stage_label: '解析完成',
    confidence: 0.964,
    low_confidence_count: null,
    skill_count: 23,
    submitted_at: '2026-08-27T10:24:00+08:00',
    talent_id: '2048',
    error: null,
  },
  {
    id: '1024',
    file_name: '王浩_算法实习_2026.docx',
    file_type: 'docx',
    candidate_name: '王浩',
    status: 'review',
    queue_position: null,
    progress: 1,
    stage: 'completed',
    stage_label: '解析完成',
    confidence: 0.881,
    low_confidence_count: 4,
    skill_count: 19,
    submitted_at: '2026-08-27T10:22:00+08:00',
    talent_id: null,
    error: null,
  },
  {
    id: 'q_chenzhiyuan',
    file_name: '陈志远_ML工程师.pdf',
    file_type: 'pdf',
    candidate_name: null,
    status: 'parsing',
    queue_position: null,
    progress: 0.45,
    stage: 'skill_recall',
    stage_label: '召回技能候选',
    confidence: null,
    low_confidence_count: null,
    skill_count: null,
    submitted_at: '2026-08-27T10:21:00+08:00',
    talent_id: null,
    error: null,
  },
  {
    id: 'q_scan0812',
    file_name: 'scan_0812.jpg',
    file_type: 'jpg',
    candidate_name: null,
    status: 'parsing',
    queue_position: null,
    progress: 0.15,
    stage: 'text_extraction',
    stage_label: '提取文本',
    confidence: null,
    low_confidence_count: null,
    skill_count: null,
    submitted_at: '2026-08-27T10:21:00+08:00',
    talent_id: null,
    error: null,
  },
  {
    id: 'q_zhaoqian',
    file_name: '赵倩_产品经理.pdf',
    file_type: 'pdf',
    candidate_name: null,
    status: 'waiting',
    // queue_position 是 1 起的排队名次，不是「前方还有几份」。
    queue_position: 2,
    progress: 0,
    stage: 'queued',
    stage_label: '等待解析',
    confidence: null,
    low_confidence_count: null,
    skill_count: null,
    submitted_at: '2026-08-27T10:20:00+08:00',
    talent_id: null,
    error: null,
  },
  {
    id: 'q_encrypted',
    file_name: 'encrypted_cv.pdf',
    file_type: 'pdf',
    candidate_name: null,
    status: 'failed',
    queue_position: null,
    progress: 0.35,
    stage: 'failed',
    stage_label: '解析失败',
    confidence: null,
    low_confidence_count: null,
    skill_count: null,
    submitted_at: '2026-08-27T10:18:00+08:00',
    talent_id: null,
    error: {
      code: 'E-4102',
      message: '加密文档无法读取',
      detail:
        '该 PDF 已加密，解析引擎无法读取文本层。请上传未加密版本后重新解析。',
      retry_count: 1,
      max_retries: 3,
      retryable: true,
    },
  },
]

const reviewItem = seedItems[1]
const failedItem = seedItems[5]

function makeQueuePage(
  items: ParseQueueItem[],
  overrides: Partial<ParseQueuePage> = {},
): ParseQueuePage {
  return {
    items,
    counts,
    page: 1,
    page_size: 20,
    total: 46,
    has_next: true,
    snapshot_limit: 100,
    snapshot_truncated: false,
    ...overrides,
  }
}

function renderView(overrides: Partial<QueueViewProps> = {}) {
  const props: QueueViewProps = {
    canManage: true,
    onOpenReview: vi.fn(),
    onOpenTalent: vi.fn(),
    onReviewCountChange: vi.fn(),
    ...overrides,
  }
  return { ...render(<QueueView {...props} />), props }
}

describe('QueueView（UI-W2 解析队列）', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(getParseQueue).mockResolvedValue(makeQueuePage(seedItems))
    vi.mocked(cancelParseItem).mockResolvedValue(undefined)
    vi.mocked(retryParseItem).mockResolvedValue(undefined)
    vi.mocked(ignoreParseItem).mockResolvedValue(undefined)
    vi.mocked(createManualEntry).mockResolvedValue({
      talent_id: 'manual_1',
      resume_id: 'q_encrypted',
      status: 'manual_entry',
    })
    vi.mocked(deleteParseItem).mockResolvedValue(undefined)
  })

  it('渲染五种状态行的关键文案、筛选排与分页', async () => {
    const { props } = renderView()

    // 行 1：画像可用 = 绿徽标 + 置信度 + 查看画像。
    expect(await screen.findByText('李晓雨_简历.pdf')).toBeVisible()
    expect(screen.getByText('画像可用')).toBeVisible()
    expect(screen.getByText('96.4%')).toBeVisible()
    expect(screen.getByRole('button', { name: '查看画像' })).toBeVisible()

    // 行 2：待校对 = 琥珀徽标 + 低置信计数 + 加粗「去校对 →」。
    expect(screen.getByText('待校对')).toBeVisible()
    expect(screen.getByText('88.1% · 低置信 4 项')).toBeVisible()
    expect(screen.getByRole('button', { name: '去校对 →' })).toBeVisible()

    // 行 3/4：后端回传真实阶段与进度，进度条是确定态。
    expect(screen.getAllByText('解析中')).toHaveLength(2)
    expect(screen.getByText('召回技能候选 · 45%')).toBeVisible()
    expect(screen.getByText('提取文本 · 15%')).toBeVisible()
    const bars = screen.getAllByRole('progressbar', { name: '解析进度' })
    expect(bars).toHaveLength(2)
    expect(bars[0]).toHaveAttribute('value', '45')
    expect(bars[1]).toHaveAttribute('value', '15')

    // 行 5：等待中显示后端阶段文案与 1 起的排队名次。
    expect(screen.getByText('等待中')).toBeVisible()
    expect(screen.getByText('等待解析 · 排队第 2 位')).toBeVisible()

    // 行 6：失败 = 红徽标 + 错误 message + 「展开 ▾」。
    expect(screen.getByText('失败')).toBeVisible()
    expect(screen.getByText('加密文档无法读取')).toBeVisible()
    expect(screen.getByRole('button', { name: '展开 ▾' })).toBeVisible()

    // 筛选排：状态 chip（计数）+ 搜索框 + 禁用的批量按钮。
    expect(screen.getByRole('button', { name: '全部 46' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    expect(screen.getByRole('button', { name: '解析中 3' })).toBeVisible()
    expect(screen.getByRole('button', { name: '待校对 5' })).toBeVisible()
    expect(screen.getByRole('button', { name: '画像可用 36' })).toBeVisible()
    expect(screen.getByRole('button', { name: '失败 2' })).toBeVisible()
    expect(screen.getByPlaceholderText('搜索文件 / 候选人…')).toBeVisible()
    expect(screen.getByRole('button', { name: '批量重试' })).toBeDisabled()
    expect(screen.getByRole('button', { name: '批量删除' })).toBeDisabled()

    // 分页行与 Tab 角标同步。
    expect(screen.getByText('共 46 条 · 每页 20')).toBeVisible()
    expect(screen.getByText('1 / 3')).toBeVisible()
    expect(props.onReviewCountChange).toHaveBeenCalledWith(5)
  })

  it('点击失败行展开失败详情，操作列可收起', async () => {
    vi.mocked(getParseQueue).mockResolvedValue(makeQueuePage([failedItem]))
    renderView()

    fireEvent.click(await screen.findByText('encrypted_cv.pdf'))

    expect(
      screen.getByText('失败详情 · 错误码 E-4102'),
    ).toBeVisible()
    expect(
      screen.getByText(
        '该 PDF 已加密，解析引擎无法读取文本层。请上传未加密版本后重新解析。',
      ),
    ).toBeVisible()
    expect(screen.getByRole('button', { name: '重试解析' })).toBeVisible()
    expect(screen.getByRole('button', { name: '手动录入' })).toBeVisible()
    expect(screen.getByRole('button', { name: '忽略' })).toBeVisible()
    expect(screen.getByRole('button', { name: '删除' })).toBeVisible()

    // 操作列切换为「收起 ▴」，点击后关闭展开区。
    fireEvent.click(screen.getByRole('button', { name: '收起 ▴' }))
    expect(
      screen.queryByText('失败详情 · 错误码 E-4102'),
    ).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '展开 ▾' })).toBeVisible()
  })

  it('展示服务端解析阶段、确定进度与真实排队位次', async () => {
    vi.mocked(getParseQueue).mockResolvedValue(
      makeQueuePage([
        {
          ...seedItems[2],
          progress: 0.62,
          stage: 'llm_extraction',
          stage_label: '结构化抽取',
        },
        {
          ...seedItems[4],
          progress: 0,
          stage: 'queued',
          stage_label: '等待资源',
          queue_position: 4,
        },
      ]),
    )
    renderView()

    const progress = await screen.findByRole('progressbar', { name: '解析进度' })
    expect(progress).toHaveAttribute('value', '62')
    expect(progress).toHaveAttribute('max', '100')
    expect(screen.getByText('结构化抽取 · 62%')).toBeVisible()
    // queue_position 是 1 起的排队名次：第 4 位，不是「前方还有 4 份」。
    expect(screen.getByText('等待资源 · 排队第 4 位')).toBeVisible()
  })

  it('「去校对 →」触发 onOpenReview，「查看画像」触发 onOpenTalent', async () => {
    vi.mocked(getParseQueue).mockResolvedValue(
      makeQueuePage([seedItems[0], reviewItem]),
    )
    const { props } = renderView()

    fireEvent.click(await screen.findByRole('button', { name: '去校对 →' }))
    expect(props.onOpenReview).toHaveBeenCalledWith('1024')

    fireEvent.click(screen.getByRole('button', { name: '查看画像' }))
    expect(props.onOpenTalent).toHaveBeenCalledWith('2048')
  })

  it('取消解析与失败详情的重试、忽略、删除走真实接口', async () => {
    vi.mocked(getParseQueue).mockResolvedValue(
      makeQueuePage([seedItems[2], failedItem]),
    )
    renderView()

    fireEvent.click(await screen.findByRole('button', { name: '取消解析' }))
    await waitFor(() => {
      expect(cancelParseItem).toHaveBeenCalledWith('q_chenzhiyuan')
    })

    fireEvent.click(screen.getByText('encrypted_cv.pdf'))
    fireEvent.click(screen.getByRole('button', { name: '重试解析' }))
    await waitFor(() => {
      expect(retryParseItem).toHaveBeenCalledWith('q_encrypted')
    })

    const ignoreButton = screen.getByRole('button', { name: '忽略' })
    await waitFor(() => expect(ignoreButton).toBeEnabled())
    fireEvent.click(ignoreButton)
    await waitFor(() => expect(ignoreParseItem).toHaveBeenCalledWith('q_encrypted'))

    const deleteButton = screen.getByRole('button', { name: '删除' })
    await waitFor(() => expect(deleteButton).toBeEnabled())
    fireEvent.click(deleteButton)
    await waitFor(() => {
      expect(deleteParseItem).toHaveBeenCalledWith('q_encrypted')
    })
  })

  it('快照被截断时明确提示计数范围', async () => {
    vi.mocked(getParseQueue).mockResolvedValue(
      makeQueuePage([failedItem], {
        snapshot_limit: 100,
        snapshot_truncated: true,
      }),
    )
    renderView()

    expect(
      await screen.findByText(
        '状态计数与总数仅覆盖最近 100 条记录，不是全量统计。',
      ),
    ).toBeVisible()
  })

  it('勾选后批量删除全部已选项，完成后清空选择并刷新', async () => {
    vi.mocked(getParseQueue).mockResolvedValue(
      makeQueuePage([reviewItem, failedItem]),
    )
    renderView()

    const failedCheck = await screen.findByRole('button', {
      name: '选择 encrypted_cv.pdf',
    })
    fireEvent.click(failedCheck)
    fireEvent.click(
      screen.getByRole('button', { name: '选择 王浩_算法实习_2026.docx' }),
    )
    expect(failedCheck).toHaveTextContent('☑')

    const batchDelete = screen.getByRole('button', { name: '批量删除' })
    expect(batchDelete).toBeEnabled()
    fireEvent.click(batchDelete)

    await waitFor(() => {
      expect(deleteParseItem).toHaveBeenCalledTimes(2)
    })
    expect(deleteParseItem).toHaveBeenNthCalledWith(1, '1024')
    expect(deleteParseItem).toHaveBeenNthCalledWith(2, 'q_encrypted')
    await waitFor(() => {
      expect(getParseQueue).toHaveBeenCalledTimes(2)
    })
    await waitFor(() => {
      expect(screen.getByRole('button', { name: '批量删除' })).toBeDisabled()
    })
  })

  it('批量重试只提交已选且允许重试的失败记录', async () => {
    const exhausted: ParseQueueItem = {
      ...failedItem,
      id: 'q_exhausted',
      file_name: '已耗尽重试.pdf',
      error: {
        ...failedItem.error!,
        retry_count: 3,
        max_retries: 3,
        retryable: false,
      },
    }
    vi.mocked(getParseQueue).mockResolvedValue(
      makeQueuePage([failedItem, exhausted]),
    )
    renderView()

    fireEvent.click(
      await screen.findByRole('button', { name: '选择 encrypted_cv.pdf' }),
    )
    fireEvent.click(
      screen.getByRole('button', { name: '选择 已耗尽重试.pdf' }),
    )
    fireEvent.click(screen.getByRole('button', { name: '批量重试' }))

    await waitFor(() => expect(retryParseItem).toHaveBeenCalledTimes(1))
    expect(retryParseItem).toHaveBeenCalledWith('q_encrypted')
  })

  it('存在解析中条目时每 2s 轮询当前筛选页，搜索 220ms 防抖后生效', async () => {
    vi.useFakeTimers()
    try {
      renderView()

      await act(async () => {
        await vi.advanceTimersByTimeAsync(0)
      })
      expect(getParseQueue).toHaveBeenCalledTimes(1)

      await act(async () => {
        await vi.advanceTimersByTimeAsync(2000)
      })
      expect(getParseQueue).toHaveBeenCalledTimes(2)
      expect(vi.mocked(getParseQueue).mock.calls[1][0]).toMatchObject({
        status: 'all',
        keyword: '',
        page: 1,
        pageSize: 20,
      })

      fireEvent.change(screen.getByPlaceholderText('搜索文件 / 候选人…'), {
        target: { value: 'scan' },
      })
      await act(async () => {
        await vi.advanceTimersByTimeAsync(220)
      })
      await act(async () => {
        await vi.advanceTimersByTimeAsync(0)
      })
      expect(
        vi
          .mocked(getParseQueue)
          .mock.calls.some((call) => call[0]?.keyword === 'scan'),
      ).toBe(true)

      cleanup()
    } finally {
      vi.useRealTimers()
    }
  })

  it('没有进行中的任务时不轮询', async () => {
    vi.useFakeTimers()
    try {
      // counts.parsing 已经把 waiting 并进 parsing 桶：它为 0 就意味着没有在途任务。
      vi.mocked(getParseQueue).mockResolvedValue(
        makeQueuePage([seedItems[0]], {
          counts: { all: 1, parsing: 0, review: 0, confirmed: 1, failed: 0 },
        }),
      )
      renderView()

      await act(async () => {
        await vi.advanceTimersByTimeAsync(0)
      })
      expect(getParseQueue).toHaveBeenCalledTimes(1)

      await act(async () => {
        await vi.advanceTimersByTimeAsync(30_000)
      })
      expect(getParseQueue).toHaveBeenCalledTimes(1)

      cleanup()
    } finally {
      vi.useRealTimers()
    }
  })

  it('轮询失败按指数退避降速到 30s 上限，不形成请求风暴', async () => {
    vi.useFakeTimers()
    try {
      // 首载成功（有解析中任务），随后后端全部失败：这正是后端在轮询期间挂掉的情形。
      vi.mocked(getParseQueue)
        .mockResolvedValueOnce(makeQueuePage(seedItems))
        .mockRejectedValue(new Error('backend unavailable'))
      renderView()

      await act(async () => {
        await vi.advanceTimersByTimeAsync(0)
      })
      expect(getParseQueue).toHaveBeenCalledTimes(1)

      // 2s → 4s → 8s → 16s → 30s（封顶），累计 60s 只发 5 次，
      // 固定 2s 间隔同样时间会发 30 次。
      for (const [delay, expected] of [
        [2000, 2],
        [4000, 3],
        [8000, 4],
        [16_000, 5],
        [30_000, 6],
      ] as const) {
        await act(async () => {
          await vi.advanceTimersByTimeAsync(delay)
        })
        expect(getParseQueue).toHaveBeenCalledTimes(expected)
      }

      cleanup()
    } finally {
      vi.useRealTimers()
    }
  })

  it('页面切到后台时暂停轮询，回到前台后恢复', async () => {
    vi.useFakeTimers()
    const hidden = vi.spyOn(document, 'hidden', 'get')
    try {
      hidden.mockReturnValue(false)
      renderView()

      await act(async () => {
        await vi.advanceTimersByTimeAsync(0)
      })
      expect(getParseQueue).toHaveBeenCalledTimes(1)

      hidden.mockReturnValue(true)
      await act(async () => {
        document.dispatchEvent(new Event('visibilitychange'))
      })
      await act(async () => {
        await vi.advanceTimersByTimeAsync(30_000)
      })
      // 后台标签页里一次都不发。
      expect(getParseQueue).toHaveBeenCalledTimes(1)

      hidden.mockReturnValue(false)
      await act(async () => {
        document.dispatchEvent(new Event('visibilitychange'))
      })
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2000)
      })
      expect(getParseQueue).toHaveBeenCalledTimes(2)

      cleanup()
    } finally {
      hidden.mockRestore()
      vi.useRealTimers()
    }
  })

  it('首次加载失败时给出错误与显式重试入口', async () => {
    vi.mocked(getParseQueue).mockRejectedValueOnce(
      new ApiRequestError(503, 'SERVICE_UNAVAILABLE', '身份服务暂时不可用'),
    )
    renderView()

    expect(await screen.findByRole('alert')).toHaveTextContent(
      '身份服务暂时不可用',
    )

    vi.mocked(getParseQueue).mockResolvedValue(makeQueuePage(seedItems))
    fireEvent.click(screen.getByRole('button', { name: '重试' }))

    expect(await screen.findByText('李晓雨_简历.pdf')).toBeVisible()
  })
})
