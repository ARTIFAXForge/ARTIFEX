import { LoginBrandArt } from './LoginBrandArt'

const BRAND_STATEMENT =
  '把简历、岗位与技能沉淀成同一张可追溯的能力图谱。每一条证据都能回到原始记录，每一次匹配都讲得清理由。'

function QuoteMark({ className }: { className?: string }) {
  return (
    <svg
      className={className}
      viewBox="0 0 34 26"
      aria-hidden="true"
      focusable="false"
    >
      <path
        d="M13 0H2a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h4.5l-3.4 10.6c-.2.7.3 1.4 1 1.4h1.7c.5 0 .9-.3 1-.7L14.9 13c.1-.3.1-.5.1-.8V1a1 1 0 0 0-1-1z"
        fill="var(--login-quote-mark)"
      />
      <path
        d="M32 0H21a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h4.5l-3.4 10.6c-.2.7.3 1.4 1 1.4h1.7c.5 0 .9-.3 1-.7L33.9 13c.1-.3.1-.5.1-.8V1a1 1 0 0 0-1-1z"
        fill="var(--login-quote-mark)"
      />
    </svg>
  )
}

export function AuthMedia() {
  return (
    <aside className="login-media" aria-label="ARTIFEX 品牌信息">
      <div className="login-media__inner">
        <figure className="login-quote">
          <QuoteMark className="login-quote__mark" />
          <blockquote className="login-quote__text">{BRAND_STATEMENT}</blockquote>
          <QuoteMark className="login-quote__mark login-quote__mark--close" />
          <figcaption className="login-quote__by">
            <span className="login-quote__avatar" aria-hidden="true">
              <img src="/artifex-hammer-mark-transparent.png" alt="" />
            </span>
            <span className="login-quote__meta">
              <strong>ARTIFEX 产品团队</strong>
              <small>岗位能力图谱工作台</small>
            </span>
          </figcaption>
        </figure>
        <LoginBrandArt className="login-media__art" />
      </div>
    </aside>
  )
}
