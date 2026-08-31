import { ArrowLeft, ArrowUpRight } from 'lucide-react'
import { type CSSProperties, useRef } from 'react'
import {
  decisionJourney,
  productBoundaries,
  trustPromises,
} from './marketingContent.ts'
import {
  DecisionMethodField,
  MarketingFooter,
  MarketingHeader,
} from './MarketingVisuals.tsx'
import {
  resetMarketingPointer,
  updateMarketingPointer,
  useDocumentMetadata,
  useMarketingMotion,
} from './useMarketingMotion.ts'
import './MarketingPage.css'

export default function TechnicalDetailsPage() {
  const surfaceRef = useRef<HTMLElement>(null)

  useMarketingMotion(surfaceRef)
  useDocumentMetadata(
    '为什么值得信任 · ARTIFEX',
    '了解 ARTIFEX 如何让岗位变化、人才能力与行动建议保持有据可查、尊重语境并保留人的决定权。',
  )

  return (
    <main
      ref={surfaceRef}
      className="technology-page technology-page--guide"
      onPointerMove={updateMarketingPointer}
      onPointerLeave={resetMarketingPointer}
    >
      <MarketingHeader context="WHY IT WORKS" homeLink />

      <section className="technology-guide-hero" aria-labelledby="technology-guide-title">
        <div className="technology-guide-hero__copy">
          <p>从信息到行动，每一步都能被检查</p>
          <h1 id="technology-guide-title">
            <span className="technology-guide-hero__line">好的判断，</span>
            <span className="technology-guide-hero__line">不只要聪明。</span>
            <span className="technology-guide-hero__line technology-guide-hero__line--accent">
              还要能被相信。
            </span>
          </h1>
          <p className="technology-guide-hero__lead">
            ARTIFEX 不把人才决策藏进黑箱。来源是否可靠、要求怎样理解、结论依据什么、下一步为什么这样安排，都留在同一条判断链里。
          </p>
          <nav aria-label="说明页操作">
            <a className="marketing-action marketing-action--primary" href="/login">
              进入系统
              <ArrowUpRight size={18} strokeWidth={1.8} aria-hidden="true" />
            </a>
            <a className="marketing-action marketing-action--secondary" href="/">
              <ArrowLeft size={17} strokeWidth={1.8} aria-hidden="true" />
              返回首页
            </a>
          </nav>
        </div>
        <div className="technology-guide-hero__visual">
          <DecisionMethodField />
        </div>
      </section>

      <section
        className="technology-journey"
        data-marketing-scene="guide-journey"
        aria-labelledby="technology-journey-title"
      >
        <div className="technology-guide-heading" data-marketing-reveal>
          <p>一条完整的判断链</p>
          <h2 id="technology-journey-title">
            复杂留在系统里，清楚交到用户手上。
          </h2>
          <span>
            从输入到行动，ARTIFEX 不是把更多技术名词摆在你面前，而是把每一步的意义和依据整理清楚。
          </span>
        </div>
        <ol className="technology-journey__steps">
          {decisionJourney.map((step, index) => (
            <li
              data-marketing-reveal
              key={step.label}
              style={{ '--journey-index': index } as CSSProperties}
            >
              <span>{String(index + 1).padStart(2, '0')}</span>
              <small>{step.label}</small>
              <h3>{step.title}</h3>
              <p>{step.description}</p>
            </li>
          ))}
        </ol>
      </section>

      <div className="technology-guide-tail">
        <section
          className="technology-differences"
          data-marketing-scene="guide-differences"
          aria-labelledby="technology-differences-title"
        >
          <div className="technology-differences__stage">
            <div className="technology-differences__manifesto" data-marketing-reveal>
              <div>
                <p>四个真正的不同</p>
                <h2 id="technology-differences-title">
                  不是更会说。
                  <span>是每句话都经得起追问。</span>
                </h2>
              </div>
              <div className="technology-differences__counter" aria-hidden="true">
                <span>当前差异</span>
                <div className="technology-differences__counter-window">
                  <div className="technology-differences__counter-reel">
                    {trustPromises.map((_, index) => (
                      <b key={index}>{String(index + 1).padStart(2, '0')}</b>
                    ))}
                  </div>
                </div>
                <small>/ 04</small>
              </div>
            </div>

            <div className="technology-differences__chapters">
              {trustPromises.map((promise, index) => (
                <article data-difference-item={index} key={promise.id}>
                  <span>{String(index + 1).padStart(2, '0')}</span>
                  <div className="technology-differences__chapter-copy">
                    <small>{promise.shortLabel}</small>
                    <h3>{promise.title}</h3>
                    <p>{promise.description}</p>
                    <strong>
                      <small>用户能得到</small>
                      {promise.proof}
                    </strong>
                  </div>
                </article>
              ))}
            </div>
          </div>
        </section>

        <section
          className="technology-boundaries"
          data-marketing-scene="guide-boundaries"
          aria-labelledby="technology-boundaries-title"
        >
          <div className="technology-guide-heading" data-marketing-reveal>
            <p>可信，也包括诚实的边界</p>
            <h2 id="technology-boundaries-title">不把准备说成结果。</h2>
            <span>
              真正可靠的产品，既要说明已经做到什么，也要说明什么仍在验证，以及哪些捷径永远不会走。
            </span>
          </div>
          <div className="technology-boundaries__list">
            {productBoundaries.map((boundary) => (
              <article
                className={`is-${boundary.status}`}
                data-marketing-reveal
                key={boundary.status}
              >
                <span>{boundary.label}</span>
                <h3>{boundary.title}</h3>
                <p>{boundary.description}</p>
              </article>
            ))}
          </div>
        </section>

        <section
          className="technology-guide-closing"
          data-marketing-scene="guide-closing"
          aria-labelledby="technology-closing-title"
        >
          <div data-marketing-reveal>
            <p>最后的决定，始终属于人</p>
            <h2 id="technology-closing-title">把复杂留给系统，把决定留给人。</h2>
            <span>
              ARTIFEX 负责看见变化、整理依据和连接行动；真正影响人才与组织的决定，始终应该清楚、负责并且可以复核。
            </span>
            <a href="/login">
              进入系统
              <ArrowUpRight size={18} strokeWidth={1.8} aria-hidden="true" />
            </a>
          </div>
        </section>
      </div>

      <MarketingFooter />
    </main>
  )
}
