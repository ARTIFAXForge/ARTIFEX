import { StrictMode } from 'react'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { getTodayStats, searchGraphJobs, uploadParseFiles } from './api.ts'
import { ImportView, type ImportViewProps } from './ImportView.tsx'
import type { TodayStats, UploadReceipt } from './types.ts'

vi.mock('./api.ts', () => ({
  getTodayStats: vi.fn(),
  searchGraphJobs: vi.fn(),
  uploadParseFiles: vi.fn(),
}))

/** 真实后端资源组合后的今日统计视图样例。 */
const statsToday: TodayStats = {
  parsed_count: 128,
  success_rate: 0.968,
  avg_seconds: 8.2,
  pending_review: 5,
  snapshot_limit: 100,
  snapshot_truncated: false,
}

/** 真实 /resumes 上传受理后的队列项样例。 */
const uploadReceipt: UploadReceipt = {
  accepted: 1,
  items: [{ resume_id: 'resume_1', file_name: '简历.pdf', parse_status: 'pending' }],
  rejected: [],
}

/** 全角空格（U+3000）断言需要关闭默认的空白折叠。 */
const keepRaw = (text: string) => text

/*
 * Node 25 起 jsdom 窗口上的 localStorage 可能是「存在但方法缺失」的坏对象
 * （--localstorage-file 未配置时），src/test/setup.ts 的 !window.localStorage
 * 兜底覆盖不到这种形态；这里为本文件安装 Map 后备实现（同 setup.ts 的写法）。
 */
const storageValues = new Map<string, string>()
const localStorageShim: Storage = {
  get length() {
    return storageValues.size
  },
  clear() {
    storageValues.clear()
  },
  getItem(key) {
    return storageValues.get(key) ?? null
  },
  key(index) {
    return Array.from(storageValues.keys())[index] ?? null
  },
  removeItem(key) {
    storageValues.delete(key)
  },
  setItem(key, value) {
    storageValues.set(key, String(value))
  },
}
if (typeof window.localStorage?.clear !== 'function') {
  Object.defineProperty(window, 'localStorage', {
    configurable: true,
    value: localStorageShim,
  })
}

function renderView(
  overrides: Partial<ImportViewProps> = {},
  options: { strict?: boolean } = {},
) {
  const props: ImportViewProps = {
    canManage: true,
    onUploaded: vi.fn(),
    onReviewCountChange: vi.fn(),
    onOpenMobile: vi.fn(),
    ...overrides,
  }
  const view = <ImportView {...props} />
  return {
    ...render(options.strict ? <StrictMode>{view}</StrictMode> : view),
    props,
  }
}

function pickFiles(files: File[]): void {
  const input = screen.getByLabelText('选择简历文件')
  fireEvent.change(input, { target: { files } })
}

describe('ImportView（UI-W1 批量导入）', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    window.localStorage.clear()
    vi.mocked(getTodayStats).mockResolvedValue(statsToday)
    // /resume-workbench/jobs 是分页查询，回执带真实的 total / has_next。
    vi.mocked(searchGraphJobs).mockResolvedValue({
      items: [{
        id: 'job_1',
        name: '大模型算法工程师',
        graph_version: 'v1',
        required_count: 8,
        must_count: 5,
        bonus_count: 3,
        estimated_score: null,
      }],
      page: 1,
      page_size: 20,
      total: 1,
      has_next: false,
    })
    vi.mocked(uploadParseFiles).mockResolvedValue(uploadReceipt)
  })

  it('渲染今日概览数值并同步待校对角标', async () => {
    const { props } = renderView()

    expect(await screen.findByText('96.8%')).toBeVisible()
    expect(screen.getByText('128')).toBeVisible()
    expect(screen.getByText('8.2s')).toBeVisible()
    expect(screen.getByText('5')).toBeVisible()
    expect(screen.getByText('解析总量')).toBeVisible()
    expect(screen.getByText('提取成功率')).toBeVisible()
    expect(screen.getByText('平均耗时')).toBeVisible()
    expect(screen.getByText('待校对')).toBeVisible()
    expect(props.onReviewCountChange).toHaveBeenCalledWith(5)

    // 关键设计文案（含全角空格 U+3000）。
    expect(
      screen.getByText(
        'PDF · DOCX · TXT · MD · JPEG · PNG · TIF · TIFF · WebP　单文件 ≤ 10MB　单次 ≤ 50 份',
        { normalizer: keepRaw },
      ),
    ).toBeVisible()
    expect(
      screen.getByText(
        '真实接口：POST /api/v1/resumes/parse　·　文件与解析设置批量提交',
        { normalizer: keepRaw },
      ),
    ).toBeVisible()
    expect(screen.getByLabelText('选择简历文件')).toHaveAttribute(
      'accept',
      '.pdf,.docx,.txt,.md,.jpg,.jpeg,.png,.tif,.tiff,.webp',
    )
    expect(screen.getByRole('button', { name: '点击选择文件' })).toBeVisible()
    expect(screen.getByText('≥ 90%')).toBeVisible()
    expect(screen.getByLabelText('自动入库阈值')).toBeVisible()
    expect(screen.getByRole('switch', { name: '技能归一（对齐岗位图谱）' })).toBeChecked()
    expect(screen.getByRole('switch', { name: '幻觉防控 · 证据交叉验证' })).toBeChecked()
    expect(
      screen.getByText(
        '低于阈值的简历进入待校对。阈值在提交时固化到本次解析任务上，之后再改这里不影响已提交的任务。',
      ),
    ).toBeVisible()
    // 关联岗位是可选的：默认「暂不关联岗位」，绝不替用户选中第一条。
    expect(screen.getByLabelText('预关联目标岗位')).toHaveAttribute('data-value', '')
    fireEvent.click(screen.getByLabelText('预关联目标岗位'))
    expect(
      screen.getByRole('option', { name: '暂不关联岗位' }),
    ).toBeInTheDocument()
  })

  it('今日概览快照被截断时明确提示统计范围', async () => {
    vi.mocked(getTodayStats).mockResolvedValueOnce({
      ...statsToday,
      snapshot_truncated: true,
    })
    renderView()

    expect(
      await screen.findByText(
        '解析总量与成功率仅覆盖最近 100 条记录，不是全量统计。',
      ),
    ).toBeVisible()
  })

  it('添加合法与非法文件后更新计数并给出行内错误', async () => {
    renderView()
    await screen.findByText('96.8%')

    pickFiles([
      new File(['%PDF-1.7'], '张明_大模型算法工程师_简历.pdf', {
        type: 'application/pdf',
      }),
      new File(['xx'], 'scan_0827.jpg', { type: 'image/jpeg' }),
      new File(['x'], 'malware.exe', { type: 'application/octet-stream' }),
    ])

    expect(screen.getByText('已选 3 个文件')).toBeVisible()
    expect(screen.getByText('将走 OCR')).toBeVisible()
    expect(
      screen.getByText(
        '不支持的格式，仅支持 PDF · DOCX · TXT · MD · JPEG · PNG · TIF · TIFF · WebP',
      ),
    ).toBeVisible()
    // 非法文件不计入可解析数：3 个文件里只有 2 个可解析。
    expect(screen.getByRole('button', { name: '开始解析（2）' })).toBeEnabled()

    // 移除后计数联动。
    fireEvent.click(screen.getByRole('button', { name: '移除 scan_0827.jpg' }))
    expect(screen.getByText('已选 2 个文件')).toBeVisible()
    expect(screen.getByRole('button', { name: '开始解析（1）' })).toBeEnabled()
  })

  it('未选岗位时按「暂不关联岗位」提交，不替用户挑第一条', async () => {
    const events: string[] = []
    const onUploaded = vi.fn(() => events.push('uploaded'))
    const { props } = renderView({
      onUploadPendingChange: (pending) => events.push(`pending:${pending}`),
      onUploaded,
    })
    await screen.findByText('96.8%')

    const pdf = new File(
      ['%PDF-1.7'],
      '张明_大模型算法工程师_简历.pdf',
      { type: 'application/pdf' },
    )
    pickFiles([
      pdf,
      new File(['x'], 'malware.exe', { type: 'application/octet-stream' }),
    ])

    fireEvent.click(screen.getByRole('button', { name: '开始解析（1）' }))

    await waitFor(() => {
      expect(uploadParseFiles).toHaveBeenCalledTimes(1)
    })
    expect(uploadParseFiles).toHaveBeenCalledWith(
      [pdf],
      {
        target_job_id: null,
        target_job_name: null,
        normalize_skills: true,
        hallucination_guard: true,
        auto_confirm_threshold: 0.9,
      },
      expect.any(AbortSignal),
    )
    await waitFor(() => {
      expect(props.onUploaded).toHaveBeenCalledTimes(1)
    })
    const uploadedIndex = events.indexOf('uploaded')
    expect(uploadedIndex).toBeGreaterThan(0)
    expect(events[uploadedIndex - 1]).toBe('pending:false')
  })

  it('用户显式选岗后才带上 target_job_id，并把选择记在本机偏好里', async () => {
    const { unmount } = renderView()
    await screen.findByText('96.8%')

    fireEvent.click(screen.getByLabelText('预关联目标岗位'))
    fireEvent.click(screen.getByRole('option', { name: '大模型算法工程师' }))
    const pdf = new File(['%PDF-1.7'], '张明_简历.pdf', {
      type: 'application/pdf',
    })
    pickFiles([pdf])
    fireEvent.click(screen.getByRole('button', { name: '开始解析（1）' }))

    await waitFor(() => {
      expect(uploadParseFiles).toHaveBeenCalledWith(
        [pdf],
        expect.objectContaining({
          target_job_id: 'job_1',
          target_job_name: '大模型算法工程师',
        }),
        expect.any(AbortSignal),
      )
    })

    // 解析设置是本机偏好：重新进入页面时读回上次的选择。
    unmount()
    renderView()
    await waitFor(() => {
      expect(screen.getByLabelText('预关联目标岗位')).toHaveAttribute(
        'data-value',
        'job_1',
      )
    })
  })

  it('部分受理时移除成功文件，并保留失败文件及后端原因', async () => {
    vi.mocked(uploadParseFiles).mockResolvedValueOnce({
      accepted: 1,
      items: [{ resume_id: 'resume_ok', file_name: '正常简历.pdf', parse_status: 'pending' }],
      rejected: [
        {
          file_name: '损坏简历.docx',
          reason: '文档结构损坏，无法提取内容',
        },
      ],
    })
    const { props } = renderView({}, { strict: true })
    await screen.findByText('96.8%')

    const accepted = new File(['%PDF-1.7'], '正常简历.pdf', {
      type: 'application/pdf',
    })
    const rejected = new File(['broken'], '损坏简历.docx', {
      type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    })
    pickFiles([accepted, rejected])
    fireEvent.click(screen.getByRole('button', { name: '开始解析（2）' }))

    expect(
      await screen.findByText(
        '上传完成：已受理 1 份，失败 1 份。损坏简历.docx：文档结构损坏，无法提取内容',
      ),
    ).toBeVisible()
    expect(screen.queryByText('正常简历.pdf')).not.toBeInTheDocument()
    expect(screen.getByText('损坏简历.docx')).toBeVisible()
    expect(screen.getByText('文档结构损坏，无法提取内容')).toBeVisible()
    expect(screen.getByRole('button', { name: '开始解析（0）' })).toBeDisabled()
    expect(props.onUploaded).not.toHaveBeenCalled()
  })

  it('上传进行中离开页面会取消请求，且不会把用户导航回队列', async () => {
    // 上传是唯一跨越导航的长请求：组件卸载后旧请求必须作废，
    // 否则它回来时会把已经离开的用户拽回解析队列。
    let capturedSignal: AbortSignal | undefined
    let resolveUpload: ((value: typeof uploadReceipt) => void) | undefined
    vi.mocked(uploadParseFiles).mockImplementation((_files, _settings, signal) => {
      capturedSignal = signal
      return new Promise((resolve) => {
        resolveUpload = resolve
      })
    })

    const { props, unmount } = renderView()
    await screen.findByText('96.8%')
    pickFiles([new File(['%PDF-1.7'], '张明_简历.pdf', { type: 'application/pdf' })])
    fireEvent.click(screen.getByRole('button', { name: '开始解析（1）' }))

    await waitFor(() => expect(uploadParseFiles).toHaveBeenCalledTimes(1))
    expect(capturedSignal?.aborted).toBe(false)

    unmount()
    expect(capturedSignal?.aborted).toBe(true)

    // 迟到的成功回执不得再触发跳转。
    resolveUpload?.(uploadReceipt)
    await Promise.resolve()
    expect(props.onUploaded).not.toHaveBeenCalled()
  })

  it('上传进行中拦截关闭标签页', async () => {
    vi.mocked(uploadParseFiles).mockImplementation(() => new Promise(() => {}))
    renderView()
    await screen.findByText('96.8%')
    pickFiles([new File(['%PDF-1.7'], '张明_简历.pdf', { type: 'application/pdf' })])
    fireEvent.click(screen.getByRole('button', { name: '开始解析（1）' }))

    await waitFor(() =>
      expect(screen.getByRole('button', { name: '开始解析（1）' })).toBeDisabled(),
    )
    const event = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(event)
    expect(event.defaultPrevented).toBe(true)
  })

  it('提供移动端真实流程入口', async () => {
    const { props } = renderView()
    await screen.findByText('96.8%')
    fireEvent.click(screen.getByRole('button', { name: '移动端快速上传与确认 ›' }))
    expect(props.onOpenMobile).toHaveBeenCalledTimes(1)
  })
})
