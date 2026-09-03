import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { generateLearningPlan, getMatchReport } from './api.ts'
import {
  MatchReportPage,
  type MatchReportPageProps,
} from './MatchReportPage.tsx'
import type { MatchReport } from './types.ts'

vi.mock('./api.ts', () => ({
  getTodayStats: vi.fn(),
  getParseQueue: vi.fn(),
  uploadParseFiles: vi.fn(),
  getReviewResume: vi.fn(),
  patchReviewItem: vi.fn(),
  confirmResume: vi.fn(),
  deleteParseItem: vi.fn(),
  getTalents: vi.fn(),
  getTalentProfile: vi.fn(),
  searchGraphJobs: vi.fn(),
  createMatchReport: vi.fn(),
  getMatchReport: vi.fn(),
  generateLearningPlan: vi.fn(),
}))

/** 真实匹配详情、岗位与学习路径资源组合后的视图样例。 */
const matchReport: MatchReport = {
  id: '2088',
  talent_id: '1024',
  talent_name: '张明',
  job_id: 'job_llm',
  job_name: '大模型算法工程师',
  graph_version: 'v2026.08',
  created_at: '2026-08-27T10:41:00+08:00',
  total_score: 78,
  verdict: '基本匹配 · 待提升',
  dims: [
    { key: 'skill', label: '技能匹配', weight: 0.5, score: 72 },
    { key: 'project', label: '项目经验', weight: 0.2, score: 66 },
    { key: 'years', label: '工作年限', weight: 0.15, score: 85 },
    { key: 'degree', label: '学历背景', weight: 0.15, score: 90 },
  ],
  gaps: {
    owned: [
      { skill: 'Python', note: '精通 ≥ 要求·熟练' },
      { skill: 'PyTorch', note: '熟练 = 要求' },
      { skill: '大模型微调', note: '熟练 = 要求' },
      { skill: 'Docker', note: '熟练 ≥ 要求·了解' },
      { skill: 'SQL', note: '熟练 = 要求' },
      { skill: 'Git', note: '熟练 ≥ 要求·了解' },
      { skill: 'Linux', note: '熟练 = 要求' },
      { skill: '数据结构与算法', note: '熟练 = 要求' },
      { skill: 'Transformers', note: '熟练 = 要求' },
      { skill: '模型评估', note: '熟练 = 要求' },
      { skill: 'Prompt 工程', note: '熟练 ≥ 要求·了解' },
      { skill: 'HuggingFace 生态', note: '熟练 = 要求' },
    ],
    improve: [
      {
        skill: '分布式训练（DeepSpeed）',
        required: 'must',
        note: '当前 了解 → 要求 熟练',
      },
      { skill: 'RAG 工程化', required: 'must', note: '当前 了解 → 要求 熟练' },
      {
        skill: 'C++ 高性能推理',
        required: 'bonus',
        note: '当前 熟练 → 要求 精通',
      },
      { skill: '向量检索调优', required: 'bonus', note: '当前 了解 → 要求 熟练' },
      { skill: 'MLOps 流程', required: 'bonus', note: '当前 了解 → 要求 熟练' },
    ],
    missing: [
      {
        skill: 'Kubernetes',
        required: 'must',
        note: '要求 熟练',
        jd_evidence_count: 37,
      },
      {
        skill: '向量数据库（Milvus）',
        required: 'must',
        note: '要求 了解',
        jd_evidence_count: 29,
      },
      {
        skill: '模型量化与部署',
        required: 'bonus',
        note: '要求 了解',
        jd_evidence_count: null,
      },
      {
        skill: 'Agent 框架',
        required: 'bonus',
        note: '要求 了解',
        jd_evidence_count: null,
      },
    ],
    // 岗位没要求、候选人却具备的技能单列，不混进「已具备」。
    advantage: [{ skill: 'Kafka', note: '超出岗位要求' }],
  },
  path: {
    strategy: '策略：先补必备缺失 → 再提升核心 → 项目实战复测',
    generator: 'structured_llm',
    generation_warning: null,
    stages: [
      {
        label: '阶段一 · 第 1–4 周',
        title: '补齐必备缺失',
        content: 'Kubernetes 基础与实操 · Milvus 向量检索入门',
        resources: '2 门课程 · 1 个容器化部署实战',
        topics: ['Kubernetes 工作负载模型', 'Milvus 索引与召回'],
        tasks: ['把一个推理服务容器化并部署到 K8s'],
        acceptance_criteria: ['滚动更新期间服务不中断'],
        deliverables: ['一份可复现的部署清单'],
        evidence_to_collect: ['部署清单与压测报告'],
        retest_from: null,
        retest_to: null,
      },
      {
        label: '阶段二 · 第 5–10 周',
        title: '核心能力进阶',
        content: 'DeepSpeed 分布式训练 · RAG 工程化（检索 + 重排 + 评估）',
        resources: '2 门课程 · 2 个开源项目复现',
        topics: [],
        tasks: [],
        acceptance_criteria: [],
        deliverables: [],
        evidence_to_collect: [],
        retest_from: null,
        retest_to: null,
      },
      {
        label: '阶段三 · 第 11–16 周',
        title: '综合项目实战',
        content: '端到端大模型应用（微调 + RAG + 部署）· 复测匹配度',
        resources: '',
        topics: [],
        tasks: [],
        acceptance_criteria: [],
        deliverables: [],
        evidence_to_collect: [],
        retest_from: 78,
        retest_to: 90,
      },
    ],
  },
}

function renderPage(overrides: Partial<MatchReportPageProps> = {}) {
  const props: MatchReportPageProps = {
    reportId: '2088',
    onOpenTalent: vi.fn(),
    ...overrides,
  }
  return { ...render(<MatchReportPage {...props} />), props }
}

describe('MatchReportPage（UI-W5 匹配诊断报告）', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(getMatchReport).mockResolvedValue(matchReport)
    vi.mocked(generateLearningPlan).mockResolvedValue({
      learning_path_id: 'path_2101',
      strategy: '生成策略：先强化检索，再完成项目复测',
      generator: 'structured_llm',
      generation_warning: null,
      stages: [
        {
          label: '生成阶段 · 第 1–2 周',
          title: '检索工程强化',
          content: '完成向量检索与重排实战',
          resources: '1 个真实项目',
          topics: [],
          tasks: [],
          acceptance_criteria: [],
          deliverables: [],
          evidence_to_collect: [],
          retest_from: null,
          retest_to: null,
        },
      ],
    })
  })

  it('渲染头部、总分卡、四维与三列差距的关键设计文案', async () => {
    renderPage()

    // 总分卡：大分数 78 / 100 + 结论徽标。
    expect(await screen.findByText('78')).toBeVisible()
    expect(screen.getByText('/100')).toBeVisible()
    expect(screen.getByText('综合匹配度')).toBeVisible()
    expect(screen.getByText('基本匹配 · 待提升')).toBeVisible()
    expect(getMatchReport).toHaveBeenCalledWith('2088', expect.any(AbortSignal))

    // 头部：候选人 ↔ 岗位 + 图谱版本 + 诊断时间。
    expect(screen.getByText('张明')).toBeVisible()
    expect(screen.getByText('大模型算法工程师')).toBeVisible()
    expect(screen.getByText('图谱 v2026.08')).toBeVisible()
    expect(screen.getByText('诊断时间 2026-08-27 10:41')).toBeVisible()

    // 四维：维度名 + 权重 + 进度条分值。
    expect(screen.getByText('权重 50%')).toBeVisible()
    expect(screen.getByText('权重 20%')).toBeVisible()
    expect(screen.getAllByText('权重 15%')).toHaveLength(2)
    expect(
      screen.getByRole('progressbar', { name: '技能匹配' }),
    ).toHaveAttribute('aria-valuenow', '72')
    expect(
      screen.getByRole('progressbar', { name: '项目经验' }),
    ).toHaveAttribute('aria-valuenow', '66')
    expect(
      screen.getByRole('progressbar', { name: '工作年限' }),
    ).toHaveAttribute('aria-valuenow', '85')
    expect(
      screen.getByRole('progressbar', { name: '学历背景' }),
    ).toHaveAttribute('aria-valuenow', '90')

    // 三列计数与首条条目。
    expect(screen.getByText('12 项')).toBeVisible()
    expect(screen.getByText('5 项')).toBeVisible()
    expect(screen.getByText('4 项')).toBeVisible()
    expect(screen.getByText('Python')).toBeVisible()
    expect(screen.getByText('精通 ≥ 要求·熟练')).toBeVisible()
    expect(screen.getByText('分布式训练（DeepSpeed）')).toBeVisible()
    expect(screen.getByText('Kubernetes')).toBeVisible()

    // 折叠行：已具备折到 4 条、待提升折到 3 条（与设计稿文案逐字对应）。
    expect(screen.getByText('… 其余 8 项')).toBeVisible()
    expect(screen.getByText('… 其余 2 项')).toBeVisible()
    expect(screen.getAllByRole('button', { name: '展开' })).toHaveLength(2)
    expect(screen.queryByText('HuggingFace 生态')).not.toBeInTheDocument()

    // 学习路径卡三阶段。
    expect(screen.getByText('学习路径规划')).toBeVisible()
    expect(
      screen.getByText('策略：先补必备缺失 → 再提升核心 → 项目实战复测'),
    ).toBeVisible()
    expect(screen.getByText('阶段一 · 第 1–4 周')).toBeVisible()
    expect(screen.getByText('补齐必备缺失')).toBeVisible()
    expect(screen.getByText('2 门课程 · 1 个容器化部署实战')).toBeVisible()
    // 「90」是绿色强调的独立元素，按完整行文本断言。
    const retestLine = screen.getByText('预估复测：78 →')
    expect(retestLine).toBeVisible()
    expect(retestLine).toHaveTextContent('预估复测：78 → 90')
  })

  it('点击「展开」显示其余差距条目并可收起', async () => {
    renderPage()
    await screen.findByText('78')

    const ownedColumn = screen.getByRole('region', { name: '已具备' })
    fireEvent.click(within(ownedColumn).getByRole('button', { name: '展开' }))

    expect(screen.getByText('HuggingFace 生态')).toBeVisible()
    const collapseButton = within(ownedColumn).getByRole('button', {
      name: '收起',
    })
    expect(collapseButton).toBeVisible()
    expect(within(ownedColumn).getByText('… 其余 8 项')).toBeVisible()

    fireEvent.click(collapseButton)
    expect(screen.queryByText('HuggingFace 生态')).not.toBeInTheDocument()
    expect(
      within(ownedColumn).getByRole('button', { name: '展开' }),
    ).toBeVisible()
  })

  it('缺失列「图谱依据」链接展开图谱证据小卡', async () => {
    renderPage()
    await screen.findByText('78')

    fireEvent.click(
      screen.getByRole('button', { name: '图谱依据：37 条 JD ›' }),
    )

    expect(
      screen.getByText(
        '「Kubernetes」在 37 条 JD 中被标注为必备要求 · 图谱 v2026.08',
      ),
    ).toBeVisible()
    expect(screen.queryByText(/演示/)).toBeNull()

    // 再点一次收起。
    fireEvent.click(
      screen.getByRole('button', { name: '图谱依据：37 条 JD ›' }),
    )
    expect(
      screen.queryByText(
        '「Kubernetes」在 37 条 JD 中被标注为必备要求 · 图谱 v2026.08',
      ),
    ).not.toBeInTheDocument()
  })

  it('生成详细学习计划并在按钮下方给出行内提示', async () => {
    renderPage()
    await screen.findByText('78')

    fireEvent.click(
      screen.getByRole('button', { name: '生成详细学习计划' }),
    )

    await waitFor(() => {
      expect(generateLearningPlan).toHaveBeenCalledWith('2088')
    })
    expect(
      await screen.findByText('已生成详细学习计划（path_2101）'),
    ).toBeVisible()
  })

  it('权重与学习路径为空时不伪造展示，并立即渲染生成结果', async () => {
    vi.mocked(getMatchReport).mockResolvedValueOnce({
      ...matchReport,
      dims: matchReport.dims.map((dim) => ({ ...dim, weight: null })),
      path: null,
    })
    renderPage()

    expect(await screen.findByText('尚未生成学习路径')).toBeVisible()
    expect(screen.queryByText(/^权重 /)).toBeNull()
    expect(
      screen.queryByText('策略：先补必备缺失 → 再提升核心 → 项目实战复测'),
    ).toBeNull()

    fireEvent.click(
      screen.getByRole('button', { name: '生成详细学习计划' }),
    )

    expect(
      await screen.findByText('生成策略：先强化检索，再完成项目复测'),
    ).toBeVisible()
    expect(screen.getByText('生成阶段 · 第 1–2 周')).toBeVisible()
    expect(screen.getByText('检索工程强化')).toBeVisible()
    expect(screen.queryByText('尚未生成学习路径')).toBeNull()
  })

  it('逐阶段渲染学习主题 / 实练任务 / 验收标准 / 交付物', async () => {
    renderPage()
    await screen.findByText('78')

    // 规划引擎产出的四类明细各自成清单，标题与条目都可见。
    expect(screen.getByText('学习主题')).toBeVisible()
    expect(screen.getByText('Kubernetes 工作负载模型')).toBeVisible()
    expect(screen.getByText('Milvus 索引与召回')).toBeVisible()
    expect(screen.getByText('实练任务')).toBeVisible()
    expect(screen.getByText('把一个推理服务容器化并部署到 K8s')).toBeVisible()
    expect(screen.getByText('验收标准')).toBeVisible()
    expect(screen.getByText('滚动更新期间服务不中断')).toBeVisible()
    expect(screen.getByText('交付物')).toBeVisible()
    expect(screen.getByText('一份可复现的部署清单')).toBeVisible()

    // 引擎没给这一项时不渲染空标题：只有阶段一带明细，四个标题各出现一次。
    expect(screen.getAllByText('学习主题')).toHaveLength(1)
    expect(screen.getAllByText('交付物')).toHaveLength(1)
  })

  it('模型生成的路径不标兜底；evidence_fallback 显式标注并给出说明', async () => {
    renderPage()
    await screen.findByText('78')
    expect(screen.queryByText('保守兜底方案')).toBeNull()

    vi.mocked(getMatchReport).mockResolvedValueOnce({
      ...matchReport,
      path: {
        ...matchReport.path!,
        generator: 'evidence_fallback',
        generation_warning: '未配置规划模型，按既有证据生成保守方案',
      },
    })
    renderPage()

    const badge = (await screen.findAllByText('保守兜底方案'))[0]
    expect(badge).toBeVisible()
    expect(badge).toHaveAttribute(
      'title',
      '未配置规划模型，按既有证据生成保守方案',
    )
    expect(
      screen.getByText('未配置规划模型，按既有证据生成保守方案'),
    ).toBeVisible()
  })

  it('新生成的兜底方案立即接管来源标记，不沿用报告里的旧标记', async () => {
    renderPage()
    await screen.findByText('78')
    expect(screen.queryByText('保守兜底方案')).toBeNull()

    vi.mocked(generateLearningPlan).mockResolvedValueOnce({
      learning_path_id: 'path_2102',
      strategy: '生成策略：按既有证据拼出的保守方案',
      generator: 'evidence_fallback',
      generation_warning: '规划模型不可用，已降级',
      stages: [
        {
          label: '生成阶段 · 第 1–2 周',
          title: '检索工程强化',
          content: '完成向量检索与重排实战',
          resources: '',
          topics: ['向量索引选型'],
          tasks: [],
          acceptance_criteria: [],
          deliverables: [],
          evidence_to_collect: [],
          retest_from: null,
          retest_to: null,
        },
      ],
    })
    fireEvent.click(screen.getByRole('button', { name: '生成详细学习计划' }))

    expect(await screen.findByText('保守兜底方案')).toBeVisible()
    expect(screen.getByText('规划模型不可用，已降级')).toBeVisible()
    expect(screen.getByText('向量索引选型')).toBeVisible()
  })

  it('额外优势单列展示，不混进差距三列', async () => {
    renderPage()
    await screen.findByText('78')

    const advantage = screen.getByRole('region', { name: '额外优势' })
    expect(within(advantage).getByText('Kafka')).toBeVisible()
    expect(within(advantage).getByText('超出岗位要求')).toBeVisible()

    // 岗位没有要求的技能不能出现在三列里，否则三列不再是岗位要求集合的划分。
    for (const column of ['已具备', '待提升', '缺失']) {
      expect(
        within(screen.getByRole('region', { name: column })).queryByText('Kafka'),
      ).toBeNull()
    }
  })

  it('没有额外优势时整块不渲染', async () => {
    vi.mocked(getMatchReport).mockResolvedValue({
      ...matchReport,
      gaps: { ...matchReport.gaps, advantage: [] },
    })
    renderPage()
    await screen.findByText('78')

    expect(screen.queryByRole('region', { name: '额外优势' })).toBeNull()
  })

  it('「返回人才画像」回到上一级，也是重新选岗的入口', async () => {
    const { props } = renderPage()
    await screen.findByText('78')

    fireEvent.click(screen.getByRole('button', { name: '返回人才画像' }))
    expect(props.onOpenTalent).toHaveBeenCalledWith('1024')
  })
})
