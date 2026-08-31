import {
  ArrowUpRight,
  BookOpenText,
} from 'lucide-react'
import {
  useRef,
  useState,
} from 'react'
import {
  decisionChapters,
  trustPromises,
} from './marketingContent.ts'
import {
  DecisionChapterVisual,
  HeroEvidenceField,
  MarketingFooter,
  MarketingHeader,
} from './MarketingVisuals.tsx'
import {
  useDocumentMetadata,
  useMarketingMotion,
} from './useMarketingMotion.ts'
import './MarketingPage.css'

export default function MarketingHomePage() {
  const surfaceRef = useRef<HTMLElement>(null)
  const [activePromise, setActivePromise] = useState(0)

  useMarketingMotion(surfaceRef)
  useDocumentMetadata(
    'ARTIFEX · 证据驱动的岗位能力智能',
    'ARTIFEX 将岗位变化、人才证据、人岗匹配与成长行动组织成清楚、可信、可追溯的人才决策链路。',
  )

  const selectedPromise = trustPromises[activePromise] ?? trustPromises[0]

  return (
    <main
      ref={surfaceRef}
      className="marketing-page"
    >
      <MarketingHeader context="JOB INTELLIGENCE" />

      <section className="marketing-hero" aria-labelledby="marketing-hero-title">
        <div className="marketing-hero__mesh" aria-hidden="true" />
        <div className="marketing-hero__visual">
          <HeroEvidenceField />
        </div>
        <div className="marketing-hero__copy">
          <p className="marketing-hero__signal">
            ARTIFEX 岗位与人才智能
          </p>
          <h1 id="marketing-hero-title">
            <span>看清岗位变化，</span>
            <span>做对人才决策。</span>
          </h1>
          <div className="marketing-hero__lead">
            <p>持续看见岗位如何变化，也看见人才真正能够做到什么。</p>
            <p>从招聘到发展，让每一次决定都清楚、可信，并且可以行动。</p>
          </div>
          <nav className="marketing-hero__actions" aria-label="首页操作">
            <a className="marketing-action marketing-action--primary" href="/login">
              进入系统
              <ArrowUpRight size={18} strokeWidth={1.8} aria-hidden="true" />
            </a>
            <a className="marketing-action marketing-action--secondary" href="/technology">
              <BookOpenText size={17} strokeWidth={1.7} aria-hidden="true" />
              技术详解
            </a>
          </nav>
        </div>
      </section>

      <section className="marketing-story-intro" aria-labelledby="marketing-story-title">
        <div className="marketing-story-intro__glow" aria-hidden="true" />
        <div className="marketing-story-intro__inner">
          <p data-marketing-reveal>一次判断，三个关键时刻</p>
          <h2 id="marketing-story-title" data-marketing-reveal>
            看见变化。理解人才。
            <span>然后走向行动。</span>
          </h2>
          <div className="marketing-story-intro__copy" data-marketing-reveal>
            <p>
              人才决策真正困难的，从来不是信息太少，而是信息彼此分散、含义不断变化，最后只剩一个无法解释的结论。
            </p>
            <p>
              ARTIFEX 把市场、岗位与人才放回同一条判断链，让每一步都接得上下一步。
            </p>
          </div>
          <div className="marketing-story-intro__route" aria-hidden="true">
            <span>变化</span><i /><span>合适</span><i /><span>成长</span>
          </div>
        </div>
      </section>

      <div
        className="marketing-decision-pages"
        data-marketing-journey
        aria-label="ARTIFEX 人才决策路径"
      >
        <div className="marketing-journey-meter" aria-hidden="true">
          <div className="marketing-journey-meter__labels">
            {decisionChapters.map((chapter) => (
              <span data-meter-scene={chapter.id} key={chapter.id}>
                <b>{chapter.sequence}</b>
                {chapter.label}
              </span>
            ))}
          </div>
          <span className="marketing-journey-meter__track"><i /></span>
          <small>继续滑动</small>
        </div>

        {decisionChapters.map((chapter) => (
          <section
            className={`marketing-decision-page marketing-decision-page--${chapter.id}`}
            data-marketing-scene={chapter.id}
            key={chapter.id}
            aria-labelledby={`marketing-${chapter.id}-title`}
          >
            <span className="marketing-decision-page__ghost" aria-hidden="true">
              {chapter.motionWord}
            </span>
            <div className="marketing-decision-page__inner">
              <div className="marketing-decision-page__copy">
                <div className="marketing-decision-page__step">
                  <strong>{chapter.sequence}</strong>
                  <span>{chapter.label}</span>
                </div>
                <h2 id={`marketing-${chapter.id}-title`}>{chapter.title}</h2>
                <p className="marketing-decision-page__lead">{chapter.description}</p>
                <ul>
                  {chapter.points.map((point) => <li key={point}>{point}</li>)}
                </ul>
                <p className="marketing-decision-page__outcome">
                  <span>带来的改变</span>
                  <strong>{chapter.outcome}</strong>
                </p>
              </div>
              <div className="marketing-decision-page__visual">
                <DecisionChapterVisual id={chapter.id} />
              </div>
            </div>
          </section>
        ))}
      </div>

      <div className="marketing-home-tail">
        <section className="marketing-trust" aria-labelledby="marketing-trust-title">
          <div className="marketing-trust__heading" data-marketing-reveal>
            <p>真正的创新，不是多一个答案</p>
            <h2 id="marketing-trust-title">
              四个不同，让智能真正值得使用。
            </h2>
            <span>
              ARTIFEX 不只追求更快得出结论，也把依据、语境、时间与人的决定权一起留在系统里。
            </span>
          </div>

          <div className="marketing-trust__layout" data-active={activePromise}>
            <div className="marketing-trust__promises" data-marketing-reveal>
              {trustPromises.map((promise, index) => (
                <button
                  type="button"
                  className={activePromise === index ? 'is-active' : undefined}
                  aria-pressed={activePromise === index}
                  key={promise.id}
                  onClick={() => setActivePromise(index)}
                  onFocus={() => setActivePromise(index)}
                  onPointerEnter={() => setActivePromise(index)}
                >
                  <span>{promise.shortLabel}</span>
                  <strong>{promise.title}</strong>
                  <small>{promise.description}</small>
                </button>
              ))}
            </div>

            <div className="marketing-trust__receipt" aria-live="polite">
              <span>
                <small>当前保证</small>
                <strong>{selectedPromise.shortLabel}</strong>
              </span>
              <p>{selectedPromise.proof}</p>
              <i aria-hidden="true"><b /></i>
            </div>
          </div>
        </section>

        <section className="marketing-next" aria-labelledby="marketing-next-title">
          <div className="marketing-next__copy" data-marketing-reveal>
            <p>让下一次决定，从清楚开始</p>
            <h2 id="marketing-next-title">把“为什么”，放回每一个答案里。</h2>
            <span>
              看见岗位正在发生什么，也看见每个人真正能够做到什么。重要的决定，应该有据可依，也应该能走向行动。
            </span>
            <nav aria-label="继续了解 ARTIFEX">
              <a className="marketing-next__primary" href="/login">
                进入系统
                <ArrowUpRight size={18} strokeWidth={1.8} aria-hidden="true" />
              </a>
            </nav>
          </div>
        </section>

        <MarketingFooter />
      </div>
    </main>
  )
}
