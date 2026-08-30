import { type CSSProperties } from 'react'
import { innovationStories } from './marketingContent.ts'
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

export function InnovationMap({ activeIndex }: { activeIndex: number }) {
  const activeStory = innovationStories[activeIndex] ?? innovationStories[0]

  return (
    <div className="innovation-map" data-active={activeIndex} aria-hidden="true">
      <div className="innovation-map__chrome">
        <span>ARTIFEX / DECISION FIELD</span>
        <i />
        <strong>LIVE</strong>
      </div>

      <div className="innovation-map__scenes">
        <div className={`innovation-map__scene innovation-map__scene--evidence${activeIndex === 0 ? ' is-active' : ''}`}>
          <div className="innovation-scene__eyebrow">EVIDENCE BOUNDARY</div>
          <div className="innovation-scene__sources">
            <span><i />招聘官网 <b>原始片段 07</b></span>
            <span><i />公开页面 <b>原始片段 18</b></span>
            <span><i />附件文档 <b>原始片段 24</b></span>
          </div>
          <div className="innovation-scene__result">
            <small>VERIFIABLE FACT</small>
            <strong>每条判断回到原文</strong>
            <span>来源 · 位置 · 时间 · 版本</span>
          </div>
        </div>

        <div className={`innovation-map__scene innovation-map__scene--skills${activeIndex === 1 ? ' is-active' : ''}`}>
          <div className="innovation-scene__eyebrow">COMPOSITE SKILL RULE</div>
          <div className="innovation-scene__skill-cloud">
            <span>PyTorch</span>
            <span>TensorFlow</span>
            <span>JAX</span>
          </div>
          <div className="innovation-scene__rule">
            <small>MINIMUM REQUIRED</small>
            <strong>至少 2 / 3 项</strong>
            <div><i /><i /><i /></div>
          </div>
        </div>

        <div className={`innovation-map__scene innovation-map__scene--temporal${activeIndex === 2 ? ' is-active' : ''}`}>
          <div className="innovation-scene__eyebrow">TEMPORAL VERSIONING</div>
          <div className="innovation-scene__versions">
            <span><small>V12</small><i style={{ '--version-width': '42%' } as CSSProperties} /></span>
            <span><small>V13</small><i style={{ '--version-width': '68%' } as CSSProperties} /></span>
            <span className="is-current"><small>NOW</small><i style={{ '--version-width': '91%' } as CSSProperties} /></span>
          </div>
          <div className="innovation-scene__timestamp">
            <span>VALID FROM</span>
            <strong>2026.08.30 / 14:32:08</strong>
          </div>
        </div>

        <div className={`innovation-map__scene innovation-map__scene--agent${activeIndex === 3 ? ' is-active' : ''}`}>
          <div className="innovation-scene__eyebrow">SCOPED AGENT RUNTIME</div>
          <div className="innovation-scene__events">
            <span><small>01</small><i />加载只读事实快照</span>
            <span><small>02</small><i />执行类型化工具调用</span>
            <span><small>03</small><i />写入可恢复事件</span>
            <span><small>04</small><i />权限边界内提交</span>
          </div>
        </div>
      </div>

      <div className="innovation-map__status">
        <span>{activeStory.signal}</span>
        <strong>{String(activeIndex + 1).padStart(2, '0')} / 04</strong>
      </div>
    </div>
  )
}

export function TechnicalSystemField() {
  return (
    <div className="technical-system-field" aria-hidden="true">
      <svg viewBox="0 0 760 520" focusable="false">
        <defs>
          <linearGradient id="technical-system-route" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0" stopColor="#52d5c0" />
            <stop offset="0.54" stopColor="#78a7ff" />
            <stop offset="1" stopColor="#9d7df1" />
          </linearGradient>
          <pattern id="technical-system-grid" width="38" height="38" patternUnits="userSpaceOnUse">
            <path d="M38 0H0V38" fill="none" stroke="#d5e1f4" strokeOpacity="0.06" />
          </pattern>
        </defs>
        <rect width="760" height="520" fill="url(#technical-system-grid)" />
        <g className="technical-system-field__lanes">
          <path d="M72 133H250C288 133 293 192 330 192H435C476 192 477 125 521 125H685" />
          <path d="M72 260H685" />
          <path d="M72 387H250C288 387 293 328 330 328H435C476 328 477 395 521 395H685" />
        </g>
        <g className="technical-system-field__nodes">
          <g transform="translate(105 133)"><circle r="17" /><text y="39">来源</text></g>
          <g transform="translate(281 171)"><circle r="17" /><text y="39">证据</text></g>
          <g transform="translate(380 260)"><circle r="28" /><path d="M-11 0H11M0-11V11" /><text y="51">事实</text></g>
          <g transform="translate(480 151)"><circle r="17" /><text y="39">图谱</text></g>
          <g transform="translate(654 125)"><circle r="17" /><text y="39">演化</text></g>
          <g transform="translate(480 369)"><circle r="17" /><text y="39">运行</text></g>
          <g transform="translate(654 395)"><circle r="17" /><text y="39">决策</text></g>
          <g transform="translate(105 387)"><circle r="17" /><text y="39">评测</text></g>
          <g transform="translate(281 349)"><circle r="17" /><text y="39">门禁</text></g>
        </g>
        <circle className="technical-system-field__packet technical-system-field__packet--one" r="4" />
        <circle className="technical-system-field__packet technical-system-field__packet--two" r="4" />
      </svg>
      <div className="technical-system-field__legend">
        <span><i className="is-fact" />权威事实</span>
        <span><i className="is-projection" />可重建投影</span>
        <span><i className="is-decision" />业务决策</span>
      </div>
    </div>
  )
}
