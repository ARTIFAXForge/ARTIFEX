export type MarketingMetric = {
  value: string
  label: string
  detail: string
}

export type InnovationStory = {
  signal: string
  title: string
  description: string
  proof: readonly string[]
}

export type MarketingOutcome = {
  signal: string
  title: string
  description: string
  result: string
}

export type ArchitectureStage = {
  signal: string
  name: string
  description: string
}

export type TechnicalLayer = {
  name: string
  purpose: string
  details: readonly string[]
}

export type DeliveryTruth = {
  status: 'implemented' | 'prepared' | 'pending'
  label: string
  title: string
  description: string
}

export const marketingMetrics: readonly MarketingMetric[] = [
  {
    value: '120',
    label: '岗位语义样本',
    detail: '覆盖不同岗位族与招聘类型，让岗位画像、需求变化与技能信号识别建立在真实语境之上',
  },
  {
    value: '100',
    label: '人才能力样本',
    detail: '来自 183 页公开履历，支撑经验理解、能力核验与成长方向判断',
  },
  {
    value: '100',
    label: '人岗决策场景',
    detail: '覆盖四档技能匹配强度，验证从能力对齐到差距解释的完整决策路径',
  },
  {
    value: '2',
    label: '岗位演化实景',
    detail: '同时呈现新岗位出现与既有岗位变化，捕捉能力结构随市场演进的真实信号',
  },
] as const

export const innovationStories: readonly InnovationStory[] = [
  {
    signal: 'EVIDENCE FIRST',
    title: '答案之外，还有为什么。',
    description:
      '每一项岗位要求、能力判断与人才结论，都能回到它的依据。你看到的不只是答案，更是一个值得信任的答案。',
    proof: [
      '结论与原始依据始终相连',
      '模糊要求不再变成筛选偏差',
      '信息不足时，诚实地保留未知',
    ],
  },
  {
    signal: 'COMPOSABLE SKILLS',
    title: '复杂的要求，也能被正确理解。',
    description:
      '“任选其一”“至少两项”不再被拆成僵硬的关键词。ARTIFEX 理解能力之间的关系，让匹配更接近真正的招聘判断。',
    proof: [
      '看懂替代能力与组合要求',
      '清楚说明哪些要求已经满足',
      '把能力差距自然转化为成长方向',
    ],
  },
  {
    signal: 'TEMPORAL GRAPH',
    title: '每一次变化，都有时间。',
    description:
      '岗位不会停在一份静态描述里。职责与技能的每次变化都会被连续保留，让团队看见趋势，也看清变化从何时开始。',
    proof: [
      '分清短期噪声与持续趋势',
      '看见技能的新增、增强、减弱与退出',
      '为招聘与培养争取更多提前量',
    ],
  },
  {
    signal: 'SAFE AGENT',
    title: '持续推进。始终由你决定。',
    description:
      '繁复的信息整理可以交给系统持续完成。真正影响业务的关键动作，始终清楚可见，也始终由你确认。',
    proof: [
      '长任务可以从中断处继续',
      '关键动作确认后才会发生',
      '每一次变化都留下清晰记录',
    ],
  },
] as const

export const marketingOutcomes: readonly MarketingOutcome[] = [
  {
    signal: 'MARKET SIGNAL',
    title: '变化，早一点看见。',
    description: '岗位正在出现什么、职责怎样迁移、技能权重如何改变，一目了然。招聘画像从此跟着市场一起更新。',
    result: '让计划领先于变化',
  },
  {
    signal: 'TALENT FIT',
    title: '合适，不止一个分数。',
    description: '经历、能力与岗位要求逐项对应。优势、风险和未知被清楚呈现，让每个判断都经得起追问。',
    result: '让选择更有把握',
  },
  {
    signal: 'GROWTH DIRECTION',
    title: '差距，也能成为方向。',
    description: '把尚未具备的能力，转化为清晰的优先级与成长路径。人才发展从泛化建议，走向真正有用的下一步。',
    result: '让成长更有方向',
  },
] as const

export const architectureStages: readonly ArchitectureStage[] = [
  {
    signal: '01 / SOURCE',
    name: '多源输入',
    description: 'JD、简历、行业资料与生态趋势保留原始来源和采集时间。',
  },
  {
    signal: '02 / CLEAN',
    name: '清洗分段',
    description: '去噪、规范化、去重并切成可引用的证据片段。',
  },
  {
    signal: '03 / EXTRACT',
    name: '结构化抽取',
    description: '受约束的模型输出经过字段、证据与业务规则校验。',
  },
  {
    signal: '04 / RESOLVE',
    name: '技能解析',
    description: '同义技能归一，并识别替代技能与最低满足数量。',
  },
  {
    signal: '05 / FACT',
    name: '事实入库',
    description: '岗位、版本、证据、质量快照与审计写入权威事实库。',
  },
  {
    signal: '06 / PROJECT',
    name: '可重建投影',
    description: '事件驱动图谱与语义索引更新，失败可以重试和重建。',
  },
  {
    signal: '07 / DECIDE',
    name: '智能决策',
    description: '岗位演化、人岗匹配、学习路径与 Agent 都回到同一证据链。',
  },
] as const

export const technicalLayers: readonly TechnicalLayer[] = [
  {
    name: '事实与证据层',
    purpose: '让每个结论都有可复核的输入边界',
    details: [
      '原始来源、采集时间、正文哈希与证据片段分层保存',
      '模型、提示、规则与岗位版本共同进入结果指纹',
      '缺失证据不补成 0，也不被模型猜成事实',
    ],
  },
  {
    name: '图谱与检索层',
    purpose: '让查询速度与事实权威性彼此解耦',
    details: [
      'PostgreSQL 保存业务事实与版本',
      'Outbox 把变更投影到 Neo4j 与 Qdrant',
      '投影可以重试、回放和从事实库重建',
    ],
  },
  {
    name: '运行与安全层',
    purpose: '让长任务可恢复，让高影响动作可批准',
    details: [
      'Session、Run、Event 与 Checkpoint 各自拥有明确语义',
      '追问、暂停和恢复绑定同一检查点与版本',
      '高风险写操作通过预览、决定与回执形成审计链',
    ],
  },
  {
    name: '评测与口径层',
    purpose: '让“能运行”和“结果正确”保持清晰距离',
    details: [
      'JD、简历与匹配分别计分，不能用平均值掩盖短板',
      '机器 oracle 一致率不会被包装成人类语义准确率',
      '数据、规则、预测与报告都在运行前冻结版本',
    ],
  },
] as const

export const deliveryTruth: readonly DeliveryTruth[] = [
  {
    status: 'implemented',
    label: '已实现',
    title: '证据化岗位数据工程闭环',
    description:
      '多源导入、清洗分段、结构化抽取、技能解析、质量快照、版本化岗位、图谱投影、人岗匹配与 Agent 核心运行时均有真实代码和接口。',
  },
  {
    status: 'prepared',
    label: '已准备',
    title: '冻结的 120 / 100 / 100 验收工作台',
    description:
      '真实 JD、公开软件岗位简历、人岗配对与两个图谱场景已形成可执行输入、自动参考和版本清单。',
  },
  {
    status: 'pending',
    label: '待正式验证',
    title: '正式准确率、全仓覆盖率与真实部署终态',
    description:
      '正式推理尚未完成，因此页面不声称三项准确率已经达到 90%；真实部署中的完整 Worker / 回执终态也需独立验收。',
  },
] as const
