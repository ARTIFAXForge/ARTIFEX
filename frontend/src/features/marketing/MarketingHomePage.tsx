import {
  ArrowUpRight,
  BookOpenText,
  Radar,
  Route,
  ScanSearch,
} from 'lucide-react'
import {
  useEffect,
  useRef,
  useState,
} from 'react'
import {
  innovationStories,
  marketingOutcomes,
} from './marketingContent.ts'
import {
  HeroEvidenceField,
  InnovationMap,
  MarketingHeader,
} from './MarketingVisuals.tsx'
import {
  useDocumentMetadata,
  useMarketingMotion,
} from './useMarketingMotion.ts'
import './MarketingPage.css'

const outcomeIcons = [Radar, ScanSearch, Route] as const

export default function MarketingHomePage() {
  const surfaceRef = useRef<HTMLElement>(null)
  const storyRefs = useRef<Array<HTMLElement | null>>([])
  const [activeStory, setActiveStory] = useState(0)

  useMarketingMotion(surfaceRef)
  useDocumentMetadata(
    'ARTIFEX · 证据驱动的岗位能力智能',
    'ARTIFEX 将多源岗位数据、证据、能力图谱、人岗匹配与安全 Agent 组织为可追溯、可复算的智能决策链路。',
  )

  useEffect(() => {
    if (typeof IntersectionObserver === 'undefined') return

    const observer = new IntersectionObserver(
      (entries) => {
        const candidate = entries
          .filter((entry) => entry.isIntersecting)
          .sort((left, right) => right.intersectionRatio - left.intersectionRatio)[0]
        if (!candidate) return

        const nextIndex = Number(
          (candidate.target as HTMLElement).dataset.innovationIndex,
        )
        if (Number.isInteger(nextIndex)) setActiveStory(nextIndex)
      },
      {
        rootMargin: '-34% 0px -34% 0px',
        threshold: [0.08, 0.35, 0.62],
      },
    )

    storyRefs.current.forEach((story) => {
      if (story) observer.observe(story)
    })
    return () => observer.disconnect()
  }, [])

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

      <section className="marketing-outcomes" aria-labelledby="marketing-outcomes-title">
        <div className="marketing-outcomes__heading" data-marketing-reveal>
          <p>SIGNAL + EVIDENCE + ACTION</p>
          <h2 id="marketing-outcomes-title">
            <span>ARTIFEX</span> 让每一次人才决定，都更清楚。
          </h2>
          <p>市场在变，岗位在变，人才也在成长。ARTIFEX 把这些变化放进同一个视野，让下一步来得更及时，也更笃定。</p>
        </div>

        <div className="marketing-outcomes__grid">
          {marketingOutcomes.map((outcome, index) => {
            const OutcomeIcon = outcomeIcons[index] ?? Radar
            return (
              <article key={outcome.signal} data-marketing-reveal>
                <div className="marketing-outcomes__icon" aria-hidden="true">
                  <OutcomeIcon size={30} strokeWidth={1.25} />
                </div>
                <h3>{outcome.title}</h3>
                <span className="marketing-outcomes__signal">{outcome.signal}</span>
                <p>{outcome.description}</p>
              </article>
            )
          })}
        </div>
      </section>

      <section className="marketing-innovation" aria-labelledby="marketing-innovation-title">
        <div className="marketing-innovation__intro" data-marketing-reveal>
          <p>设计原则</p>
          <h2 id="marketing-innovation-title">
            清楚，贯穿每一步。
            <span>从看见，到行动。</span>
          </h2>
        </div>

        <div className="marketing-innovation__layout">
          <div className="marketing-innovation__visual">
            <InnovationMap activeIndex={activeStory} />
          </div>

          <div className="marketing-innovation__stories">
            {innovationStories.map((story, index) => (
              <article
                ref={(node) => {
                  storyRefs.current[index] = node
                }}
                className={activeStory === index ? 'is-active' : undefined}
                data-innovation-index={index}
                key={story.signal}
                onPointerEnter={() => setActiveStory(index)}
              >
                <div className="marketing-innovation__story-heading">
                  <span>{story.signal}</span>
                  <small>{String(index + 1).padStart(2, '0')} / 04</small>
                </div>
                <h3>{story.title}</h3>
                <p>{story.description}</p>
              </article>
            ))}
          </div>
        </div>
      </section>

      <section className="marketing-closing" data-marketing-reveal>
        <div className="marketing-closing__horizon" aria-hidden="true" />
        <p>CLARITY, BUILT IN</p>
        <h2>更清楚地看见。更从容地决定。</h2>
        <p className="marketing-closing__copy">
          ARTIFEX 把岗位、人才与变化带到同一个视野里。重要的决定，从此有据可依。
        </p>
      </section>

      <footer className="marketing-footer">
        <span>ARTIFEX</span>
        <p>Evidence-driven job capability intelligence.</p>
        <small>© 2026 ARTIFEX</small>
      </footer>
    </main>
  )
}
