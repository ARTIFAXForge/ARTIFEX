import { useId } from 'react'

export function DashboardOrbitalBackdrop() {
  const idPrefix = useId().replaceAll(':', '')
  const id = (name: string) => `${idPrefix}-${name}`

  return (
    <div className="dashboard-orbital-backdrop" aria-hidden="true">
      <svg
        className="dashboard-orbital-backdrop__art"
        viewBox="0 0 520 220"
        preserveAspectRatio="xMaxYMid meet"
        aria-hidden="true"
        focusable="false"
      >
        <defs>
          <linearGradient
            id={id('layer-bottom')}
            x1="138"
            y1="72"
            x2="420"
            y2="132"
            gradientUnits="userSpaceOnUse"
          >
            <stop offset="0" stopColor="#e9f8f7" />
            <stop offset="1" stopColor="#dce8f7" />
          </linearGradient>
          <linearGradient
            id={id('layer-middle')}
            x1="138"
            y1="72"
            x2="420"
            y2="132"
            gradientUnits="userSpaceOnUse"
          >
            <stop offset="0" stopColor="#edf2fd" />
            <stop offset="1" stopColor="#dddaf4" />
          </linearGradient>
          <linearGradient
            id={id('layer-top')}
            x1="138"
            y1="72"
            x2="420"
            y2="132"
            gradientUnits="userSpaceOnUse"
          >
            <stop offset="0" stopColor="#fbfcff" />
            <stop offset="1" stopColor="#ece9fa" />
          </linearGradient>
          <linearGradient
            id={id('core-top')}
            x1="276"
            y1="38"
            x2="344"
            y2="62"
            gradientUnits="userSpaceOnUse"
          >
            <stop offset="0" stopColor="#a69be7" />
            <stop offset="1" stopColor="#7562d0" />
          </linearGradient>
          <filter
            id={id('stack-shadow')}
            x="-20%"
            y="-25%"
            width="140%"
            height="165%"
            colorInterpolationFilters="sRGB"
          >
            <feDropShadow
              dx="0"
              dy="8"
              stdDeviation="9"
              floodColor="#262b4a"
              floodOpacity="0.12"
            />
          </filter>
        </defs>

        <ellipse
          className="capability-stack__shadow"
          cx="304"
          cy="202"
          rx="142"
          ry="12"
        />

        <g
          className="capability-stack__layers"
          filter={`url(#${id('stack-shadow')})`}
        >
          <g
            className="capability-stack__layer capability-stack__layer--bottom"
            transform="translate(0 56)"
          >
            <path
              className="capability-stack__layer-left"
              d="M128 82 256 130 256 143 128 95Z"
            />
            <path
              className="capability-stack__layer-right"
              d="M256 130 432 78 432 91 256 143Z"
            />
            <path
              className="capability-stack__layer-top"
              d="M128 82 304 30 432 78 256 130Z"
              fill={`url(#${id('layer-bottom')})`}
            />
          </g>

          <g
            className="capability-stack__layer capability-stack__layer--middle"
            transform="translate(0 28)"
          >
            <path
              className="capability-stack__layer-left"
              d="M128 82 256 130 256 143 128 95Z"
            />
            <path
              className="capability-stack__layer-right"
              d="M256 130 432 78 432 91 256 143Z"
            />
            <path
              className="capability-stack__layer-top"
              d="M128 82 304 30 432 78 256 130Z"
              fill={`url(#${id('layer-middle')})`}
            />
          </g>

          <g className="capability-stack__layer capability-stack__layer--top">
            <path
              className="capability-stack__layer-left"
              d="M128 82 256 130 256 143 128 95Z"
            />
            <path
              className="capability-stack__layer-right"
              d="M256 130 432 78 432 91 256 143Z"
            />
            <path
              className="capability-stack__layer-top"
              d="M128 82 304 30 432 78 256 130Z"
              fill={`url(#${id('layer-top')})`}
            />
          </g>
        </g>

        <g className="capability-stack__connections">
          <path d="M176 87 238 69 300 87 369 67" />
          <path d="M238 69 294 53" />
          <path d="M300 87 318 61" />
          <rect x="169" y="80" width="14" height="14" rx="4" />
          <rect x="231" y="62" width="14" height="14" rx="4" />
          <rect x="293" y="80" width="14" height="14" rx="4" />
          <rect x="362" y="60" width="14" height="14" rx="4" />
        </g>

        <g
          className="capability-stack__core"
          filter={`url(#${id('stack-shadow')})`}
        >
          <path
            className="capability-stack__core-top"
            d="M270 48 316 35 346 48 300 62Z"
            fill={`url(#${id('core-top')})`}
          />
          <path
            className="capability-stack__core-left"
            d="M270 48 300 62 300 96 270 82Z"
          />
          <path
            className="capability-stack__core-right"
            d="M300 62 346 48 346 82 300 96Z"
          />
          <path
            className="capability-stack__core-highlight"
            d="M279 49 316 39 337 48"
          />
        </g>
      </svg>
    </div>
  )
}
