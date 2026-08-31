export type DecisionChapter = {
  id: 'signal' | 'fit' | 'growth'
  sequence: string
  label: string
  motionWord: string
  title: string
  description: string
  outcome: string
  points: readonly string[]
}

export type TrustPromise = {
  id: 'evidence' | 'composition' | 'time' | 'control'
  shortLabel: string
  title: string
  description: string
  proof: string
}

export type DecisionJourneyStep = {
  label: string
  title: string
  description: string
}

export type ProductBoundary = {
  status: 'ready' | 'verifying' | 'never'
  label: string
  title: string
  description: string
}

export const decisionChapters: readonly DecisionChapter[] = [
  {
    id: 'signal',
    sequence: '01',
    label: '先看见变化',
    motionWord: '变化',
    title: '岗位先变，计划不必后知后觉。',
    description:
      'ARTIFEX 持续整理分散的岗位信息，识别职责、技能与需求强度的变化。团队不再等到招聘困难出现，才发现画像已经落后。',
    outcome: '更早调整岗位画像、招聘重点与培养方向',
    points: [
      '分清新出现的能力与短期热词',
      '保留变化发生的来源与时间',
      '把市场信号放进日常人才计划',
    ],
  },
  {
    id: 'fit',
    sequence: '02',
    label: '再说清合适',
    motionWord: '合适',
    title: '合适与否，要说得清。',
    description:
      'ARTIFEX 不把人才压缩成一个总分。经历、能力、岗位要求与原始依据逐项对照，优势、风险和信息不足都能被看见。',
    outcome: '让筛选、沟通与录用决定经得起追问',
    points: [
      '理解“任选其一”“至少两项”等组合要求',
      '区分已证实、可替代与仍待确认',
      '每一项判断都能回到具体经历',
    ],
  },
  {
    id: 'growth',
    sequence: '03',
    label: '最后走向行动',
    motionWord: '行动',
    title: '差距不是结论，是下一步。',
    description:
      '尚未具备的能力，会被整理成有先后顺序的成长重点。团队知道先补什么、为什么先补，也知道什么时候重新判断。',
    outcome: '把模糊建议变成能执行、能复盘的成长路径',
    points: [
      '只规划真正影响岗位胜任的差距',
      '按价值、依赖与时间排出优先级',
      '让招聘与人才发展使用同一套依据',
    ],
  },
] as const

export const trustPromises: readonly TrustPromise[] = [
  {
    id: 'evidence',
    shortLabel: '有据可查',
    title: '结论旁边，就有依据。',
    description:
      '岗位要求、人才能力与匹配判断都保留来源、原文和时间。需要复核时，不必重新猜一遍系统是怎么想的。',
    proof: '从结论一步回到原始信息',
  },
  {
    id: 'composition',
    shortLabel: '理解语境',
    title: '看懂组合要求，不拿关键词凑分。',
    description:
      '替代能力、最低满足数量和上下文关系被一起理解。“会其中一种”不会被误判成“三种都必须会”。',
    proof: '复杂要求按真实含义参与判断',
  },
  {
    id: 'time',
    shortLabel: '保留变化',
    title: '今天的岗位，不被昨天定义。',
    description:
      '岗位的每个版本都保留时间边界。团队可以看见哪些要求正在增强、减弱或退出，而不是只面对一份被覆盖的静态描述。',
    proof: '每次变化都能定位到发生时点',
  },
  {
    id: 'control',
    shortLabel: '人来决定',
    title: '自动推进，也不越过人的决定。',
    description:
      '系统可以持续整理信息、恢复长任务并留下过程记录；涉及关键写入与业务影响的动作，仍然遵守权限与明确决定。',
    proof: '效率提高，责任边界仍然清楚',
  },
] as const

export const decisionJourney: readonly DecisionJourneyStep[] = [
  {
    label: '汇集',
    title: '把分散的信息放进同一视野',
    description: '岗位描述、人才经历与市场信息保留各自来源，不在汇总时丢掉上下文。',
  },
  {
    label: '理解',
    title: '识别真正影响判断的能力',
    description: '系统理解职责、能力、替代关系与时间变化，而不是只做词语相似度比较。',
  },
  {
    label: '对照',
    title: '逐项说明为什么合适或不合适',
    description: '优势、差距、风险与未知分开呈现，每项判断都带着可以复核的依据。',
  },
  {
    label: '行动',
    title: '把结果带回招聘与人才发展',
    description: '判断最终落到画像更新、候选沟通、录用选择与成长计划，而不是停在报告里。',
  },
] as const

export const productBoundaries: readonly ProductBoundary[] = [
  {
    status: 'ready',
    label: '已经做到',
    title: '让岗位、证据、人才与行动连成一条判断链',
    description:
      '从信息整理、岗位理解到人岗对照与成长建议，关键结果都保留可追溯依据和过程记录。',
  },
  {
    status: 'verifying',
    label: '持续验证',
    title: '让“可用”与“足够准确”保持两套标准',
    description:
      '功能能够运行，不等于正式效果已经达标。评测数据、口径与结果会独立记录，避免用演示样本代替真实成绩。',
  },
  {
    status: 'never',
    label: '始终不做',
    title: '证据不足时，不补成一个漂亮答案',
    description:
      '未知会被明确保留；准备好的样本不会被包装成准确率，单次结果也不会被说成长期趋势。',
  },
] as const
