import { type DecisionChapter } from './marketingContent.ts'
import { EvidenceFlowCanvas } from './EvidenceFlowCanvas.tsx'

export function MarketingHeader({
  context,
  homeLink = false,
}: {
  context: string
  homeLink?: boolean
}) {
  const brand = (
    <>
      <span className="marketing-brand__mark" aria-hidden="true">
        <img src="/artifex-hammer-mark-transparent.png" alt="" />
      </span>
      <strong>ARTIFEX</strong>
      <span className="marketing-brand__context">{context}</span>
    </>
  )

  return (
    <header className="marketing-header">
      <div className="marketing-header__inner">
        {homeLink ? (
          <a className="marketing-brand" href="/" aria-label="返回 ARTIFEX 首页">
            {brand}
          </a>
        ) : (
          <div className="marketing-brand" aria-label="ARTIFEX">
            {brand}
          </div>
        )}
        <div className="marketing-header__signal" aria-label="系统设计原则">
          <span aria-hidden="true" />
          EVIDENCE NATIVE
        </div>
      </div>
    </header>
  )
}

export function HeroEvidenceField() {
  return (
    <div className="marketing-field" aria-hidden="true">
      <EvidenceFlowCanvas className="marketing-field__canvas" />
      <div className="marketing-field__trace">
        <div className="marketing-field__trace-tabs">
          <span className="is-active">实时洞察</span>
          <span>决策视图</span>
        </div>
        <div className="marketing-field__trace-panel">
          <div className="marketing-field__trace-header">
            <span className="marketing-field__window-dots"><i /><i /><i /></span>
            <strong>INSIGHT READY</strong>
          </div>
          <div className="marketing-field__trace-result">
            <span aria-hidden="true">↗</span>
            <div>
              <strong>把岗位变化转化为人才行动</strong>
              <small>招聘匹配 · 能力发展 · 组织规划</small>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}

function MarketSignalVisual() {
  return (
    <div className="decision-viz decision-viz--signal" aria-hidden="true">
      <div className="decision-viz__bar">
        <span>岗位需求变化</span>
        <small>趋势示意 · 持续更新</small>
      </div>
      <div className="signal-viz__plot">
        <svg viewBox="0 0 720 360" focusable="false">
          <g className="signal-viz__grid">
            <path d="M40 54H680M40 142H680M40 230H680M40 318H680" />
            <path d="M40 34V324M200 34V324M360 34V324M520 34V324M680 34V324" />
          </g>
          <path
            className="signal-viz__line signal-viz__line--primary"
            d="M40 286C112 278 132 244 198 250C266 256 286 196 352 203C423 211 451 128 512 142C574 156 609 80 680 64"
          />
          <path
            className="signal-viz__line signal-viz__line--secondary"
            d="M40 252C112 242 145 271 200 238C264 200 301 226 360 188C431 143 484 199 528 168C583 130 626 142 680 119"
          />
          <g className="signal-viz__points">
            <circle cx="198" cy="250" r="7" />
            <circle cx="352" cy="203" r="7" />
            <circle cx="512" cy="142" r="7" />
            <circle cx="680" cy="64" r="9" />
          </g>
        </svg>
        <div className="signal-viz__callout">
          <span>持续增强</span>
          <strong>AI 应用与业务协同</strong>
          <small>多个来源出现一致变化</small>
        </div>
      </div>
      <div className="signal-viz__legend">
        <span><i />新增能力</span>
        <span><i />需求强度</span>
        <strong>变化有来源，也有时间</strong>
      </div>
    </div>
  )
}

function TalentFitVisual() {
  return (
    <div className="decision-viz decision-viz--fit" aria-hidden="true">
      <div className="decision-viz__bar">
        <span>匹配判断示意</span>
        <small>逐项解释 · 不只给分</small>
      </div>
      <div className="fit-viz__stage">
        <div className="fit-viz__requirements">
          <small>岗位真正需要</small>
          <strong>框架能力，满足其中 2 项</strong>
          <div>
            <span className="is-supported">PyTorch</span>
            <span>TensorFlow</span>
            <span className="is-supported">JAX</span>
          </div>
        </div>
        <div className="fit-viz__bridge">
          <span />
          <small>依据对照</small>
        </div>
        <div className="fit-viz__evidence">
          <small>经历里已经证实</small>
          <p><i />训练与部署 PyTorch 模型</p>
          <p><i />使用 JAX 完成并行实验</p>
          <p className="is-unknown"><i />线上规模仍待确认</p>
        </div>
      </div>
      <div className="fit-viz__result">
        <span><small>组合要求</small><strong>已满足</strong></span>
        <span><small>优势依据</small><strong>2 项</strong></span>
        <span><small>仍待确认</small><strong>1 项</strong></span>
      </div>
    </div>
  )
}

function GrowthPathVisual() {
  return (
    <div className="decision-viz decision-viz--growth" aria-hidden="true">
      <div className="decision-viz__bar">
        <span>成长路径示意</span>
        <small>按影响排序 · 可持续复盘</small>
      </div>
      <div className="growth-viz__summary">
        <span>最值得先补齐</span>
        <strong>把模型能力带进稳定的业务交付</strong>
        <p>因为它同时影响岗位胜任、团队协作与后续能力扩展。</p>
      </div>
      <div className="growth-viz__path">
        <span className="growth-viz__rail"><i /></span>
        <div>
          <small>现在</small>
          <strong>确认差距</strong>
          <p>梳理真实项目中的部署证据</p>
        </div>
        <div>
          <small>第 1 阶段</small>
          <strong>补齐关键能力</strong>
          <p>完成一条可观察、可回滚的交付链路</p>
        </div>
        <div>
          <small>第 2 阶段</small>
          <strong>回到岗位复核</strong>
          <p>用新增证据重新判断岗位准备度</p>
        </div>
      </div>
    </div>
  )
}

export function DecisionChapterVisual({ id }: { id: DecisionChapter['id'] }) {
  if (id === 'fit') return <TalentFitVisual />
  if (id === 'growth') return <GrowthPathVisual />
  return <MarketSignalVisual />
}

export function DecisionMethodField() {
  const stages = [
    ['原始信息', '出处仍在'],
    ['理解要求', '语境不丢'],
    ['形成判断', '依据相随'],
    ['连接行动', '人来决定'],
  ]

  return (
    <div className="method-trace" aria-hidden="true">
      <div className="method-trace__heading">
        <span>一条可回看的判断路径</span>
        <small>从输入，到行动</small>
      </div>

      <div className="method-trace__body">
        <span className="method-trace__rail" />
        <span className="method-trace__signal" />
        <ol>
          {stages.map(([label, promise], index) => (
            <li key={label}>
              <b>{String(index + 1).padStart(2, '0')}</b>
              <span>{label}</span>
              <strong>{promise}</strong>
            </li>
          ))}
        </ol>
      </div>

      <div className="method-trace__receipt">
        <span>每一步都有来处</span>
        <strong>每个决定都能复核</strong>
      </div>
    </div>
  )
}

export function MarketingFooter() {
  return (
    <footer className="marketing-footer marketing-footer--v2">
      <span>ARTIFEX</span>
      <p>让岗位、人才与变化，成为同一条清楚的判断链。</p>
      <small>© 2026 ARTIFEX</small>
    </footer>
  )
}
