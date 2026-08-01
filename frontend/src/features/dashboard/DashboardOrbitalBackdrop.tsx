import { useEffect, useId, useState, type CSSProperties } from 'react'

const skillNodes = [
  { x: 351, y: 56, level: 1, tone: 'violet', depth: 'far' },
  { x: 394, y: 38, level: 2, tone: 'blue', depth: 'far' },
  { x: 432, y: 68, level: 2, tone: 'cyan', depth: 'mid' },
  { x: 480, y: 51, level: 3, tone: 'violet', depth: 'far', optional: true },
  { x: 357, y: 107, level: 1, tone: 'cyan', depth: 'near' },
  { x: 407, y: 101, level: 2, tone: 'violet', depth: 'mid' },
  { x: 458, y: 112, level: 3, tone: 'blue', depth: 'mid' },
  { x: 376, y: 154, level: 1, tone: 'blue', depth: 'near' },
  { x: 427, y: 146, level: 2, tone: 'cyan', depth: 'mid' },
  { x: 479, y: 157, level: 3, tone: 'violet', depth: 'near', optional: true },
] as const

const networkConnections = [
  { d: 'M325 82C336 72 340 62 351 56', level: 1, length: 46 },
  { d: 'M337 106C344 106 349 107 357 107', level: 1, length: 26 },
  { d: 'M322 135C340 143 356 150 376 154', level: 1, length: 62 },
  { d: 'M351 56C365 48 378 42 394 38', level: 2, length: 48 },
  { d: 'M351 56C371 70 388 85 407 101', level: 2, length: 76 },
  { d: 'M357 107C374 105 390 103 407 101', level: 2, length: 54 },
  { d: 'M357 107C361 126 367 140 376 154', level: 2, length: 54 },
  { d: 'M376 154C394 153 409 150 427 146', level: 2, length: 56 },
  { d: 'M394 38C408 47 419 57 432 68', level: 3, length: 52 },
  { d: 'M407 101C415 88 422 77 432 68', level: 3, length: 42 },
  { d: 'M407 101C415 117 421 131 427 146', level: 3, length: 52 },
  { d: 'M432 68C443 83 451 97 458 112', level: 3, length: 58 },
  { d: 'M427 146C441 137 450 124 458 112', level: 3, length: 48 },
  { d: 'M432 68C447 62 463 56 480 51', level: 3, length: 54, optional: true },
  { d: 'M458 112C468 127 474 142 479 157', level: 3, length: 54, optional: true },
] as const

const processStages = [
  { x: 71, label: '岗位 JD' },
  { x: 154, label: '技能提取' },
  { x: 243, label: '证据关联' },
  { x: 337, label: '审核发布' },
  { x: 431, label: '能力图谱' },
] as const

function useDocumentVisibility() {
  const [isVisible, setIsVisible] = useState(
    () => typeof document === 'undefined' || document.visibilityState === 'visible',
  )

  useEffect(() => {
    const handleVisibilityChange = () => {
      setIsVisible(document.visibilityState === 'visible')
    }

    document.addEventListener('visibilitychange', handleVisibilityChange)
    return () => {
      document.removeEventListener('visibilitychange', handleVisibilityChange)
    }
  }, [])

  return isVisible
}

export function DashboardOrbitalBackdrop() {
  const idPrefix = useId().replaceAll(':', '')
  const id = (name: string) => `${idPrefix}-${name}`
  const isDocumentVisible = useDocumentVisibility()

  return (
    <div
      className="dashboard-orbital-backdrop"
      data-motion-state={isDocumentVisible ? 'running' : 'paused'}
      aria-hidden="true"
    >
      <svg
        className="dashboard-orbital-backdrop__art capability-loom"
        viewBox="0 0 640 230"
        preserveAspectRatio="xMaxYMid meet"
        aria-hidden="true"
        focusable="false"
      >
        <defs>
          <linearGradient id={id('scene-wash')} x1="80" y1="28" x2="504" y2="185" gradientUnits="userSpaceOnUse">
            <stop offset="0" stopColor="#effcff" stopOpacity="0.12" />
            <stop offset="0.32" stopColor="#cbdcff" stopOpacity="0.48" />
            <stop offset="0.63" stopColor="#c7b8ff" stopOpacity="0.42" />
            <stop offset="1" stopColor="#ffd8f3" stopOpacity="0.18" />
          </linearGradient>
          <radialGradient id={id('blue-bloom')} cx="0" cy="0" r="1" gradientTransform="translate(367 104) rotate(90) scale(96 142)" gradientUnits="userSpaceOnUse">
            <stop stopColor="#4d8dff" stopOpacity="0.4" />
            <stop offset="0.48" stopColor="#779cff" stopOpacity="0.16" />
            <stop offset="1" stopColor="#779cff" stopOpacity="0" />
          </radialGradient>
          <radialGradient id={id('pink-bloom')} cx="0" cy="0" r="1" gradientTransform="translate(276 70) rotate(90) scale(74 108)" gradientUnits="userSpaceOnUse">
            <stop stopColor="#f2a6ee" stopOpacity="0.36" />
            <stop offset="1" stopColor="#f2a6ee" stopOpacity="0" />
          </radialGradient>
          <linearGradient id={id('glass-input')} x1="72" y1="58" x2="267" y2="140" gradientUnits="userSpaceOnUse">
            <stop stopColor="#ffffff" stopOpacity="0.58" />
            <stop offset="0.48" stopColor="#e8f5ff" stopOpacity="0.24" />
            <stop offset="1" stopColor="#a9a2ff" stopOpacity="0.1" />
          </linearGradient>
          <linearGradient id={id('glass-output')} x1="322" y1="68" x2="503" y2="155" gradientUnits="userSpaceOnUse">
            <stop stopColor="#b9c9ff" stopOpacity="0.1" />
            <stop offset="0.46" stopColor="#ffffff" stopOpacity="0.42" />
            <stop offset="1" stopColor="#cffcff" stopOpacity="0.2" />
          </linearGradient>
          <linearGradient id={id('ribbon-one')} x1="28" y1="52" x2="260" y2="98" gradientUnits="userSpaceOnUse">
            <stop stopColor="#79dce8" stopOpacity="0.08" />
            <stop offset="0.52" stopColor="#6b9fff" stopOpacity="0.56" />
            <stop offset="1" stopColor="#7967dc" stopOpacity="0.7" />
          </linearGradient>
          <linearGradient id={id('ribbon-two')} x1="18" y1="112" x2="252" y2="110" gradientUnits="userSpaceOnUse">
            <stop stopColor="#9be8df" stopOpacity="0.08" />
            <stop offset="0.5" stopColor="#77bff5" stopOpacity="0.5" />
            <stop offset="1" stopColor="#8d70de" stopOpacity="0.72" />
          </linearGradient>
          <linearGradient id={id('ribbon-three')} x1="36" y1="164" x2="260" y2="128" gradientUnits="userSpaceOnUse">
            <stop stopColor="#d3c2ff" stopOpacity="0.06" />
            <stop offset="0.48" stopColor="#aa91ed" stopOpacity="0.46" />
            <stop offset="1" stopColor="#667fe0" stopOpacity="0.68" />
          </linearGradient>
          <linearGradient id={id('tile-violet')} x1="0" y1="0" x2="1" y2="1">
            <stop stopColor="#ffffff" />
            <stop offset="0.52" stopColor="#f8f5ff" />
            <stop offset="1" stopColor="#ded9ff" />
          </linearGradient>
          <linearGradient id={id('tile-blue')} x1="0" y1="0" x2="1" y2="1">
            <stop stopColor="#ffffff" />
            <stop offset="0.54" stopColor="#f4f8ff" />
            <stop offset="1" stopColor="#d8e7ff" />
          </linearGradient>
          <linearGradient id={id('tile-cyan')} x1="0" y1="0" x2="1" y2="1">
            <stop stopColor="#ffffff" />
            <stop offset="0.55" stopColor="#f2ffff" />
            <stop offset="1" stopColor="#d6f2f3" />
          </linearGradient>
          <linearGradient id={id('tile-side')} x1="0" y1="0" x2="0" y2="1">
            <stop stopColor="#cdd6f1" stopOpacity="0.64" />
            <stop offset="1" stopColor="#9fabd1" stopOpacity="0.26" />
          </linearGradient>
          <linearGradient id={id('core-top')} x1="245" y1="57" x2="324" y2="105" gradientUnits="userSpaceOnUse">
            <stop stopColor="#ffffff" stopOpacity="0.94" />
            <stop offset="0.3" stopColor="#e6e9ff" stopOpacity="0.84" />
            <stop offset="0.72" stopColor="#a8a6f0" stopOpacity="0.8" />
            <stop offset="1" stopColor="#6b78d6" stopOpacity="0.9" />
          </linearGradient>
          <linearGradient id={id('core-left')} x1="237" y1="78" x2="290" y2="157" gradientUnits="userSpaceOnUse">
            <stop stopColor="#d4f8ff" stopOpacity="0.72" />
            <stop offset="0.44" stopColor="#849fe6" stopOpacity="0.78" />
            <stop offset="1" stopColor="#5a54bd" stopOpacity="0.94" />
          </linearGradient>
          <linearGradient id={id('core-right')} x1="291" y1="82" x2="339" y2="144" gradientUnits="userSpaceOnUse">
            <stop stopColor="#d7d4ff" stopOpacity="0.86" />
            <stop offset="0.45" stopColor="#7b75dd" stopOpacity="0.82" />
            <stop offset="1" stopColor="#3f6fc2" stopOpacity="0.94" />
          </linearGradient>
          <radialGradient id={id('core-light')} cx="0" cy="0" r="1" gradientTransform="translate(284 100) rotate(90) scale(45)" gradientUnits="userSpaceOnUse">
            <stop stopColor="#ffffff" stopOpacity="0.96" />
            <stop offset="0.26" stopColor="#c8f6ff" stopOpacity="0.72" />
            <stop offset="0.58" stopColor="#908aff" stopOpacity="0.42" />
            <stop offset="1" stopColor="#5969d4" stopOpacity="0" />
          </radialGradient>
          <filter id={id('atmosphere-blur')} x="-30%" y="-50%" width="160%" height="200%">
            <feGaussianBlur stdDeviation="14" />
          </filter>
          <filter id={id('depth-blur')} x="-35%" y="-60%" width="170%" height="220%">
            <feGaussianBlur stdDeviation="4.5" />
          </filter>
          <filter id={id('ribbon-blur')} x="-25%" y="-60%" width="150%" height="220%">
            <feGaussianBlur stdDeviation="3.2" />
          </filter>
          <filter id={id('tile-shadow')} x="-55%" y="-80%" width="210%" height="260%" colorInterpolationFilters="sRGB">
            <feDropShadow dx="0" dy="5" stdDeviation="5" floodColor="#5264a5" floodOpacity="0.2" />
          </filter>
          <filter id={id('core-shadow')} x="-55%" y="-45%" width="210%" height="220%" colorInterpolationFilters="sRGB">
            <feDropShadow dx="0" dy="10" stdDeviation="9" floodColor="#3f497a" floodOpacity="0.22" />
          </filter>
          <filter id={id('signal-glow')} x="-250%" y="-250%" width="600%" height="600%">
            <feGaussianBlur stdDeviation="2.2" result="blur" />
            <feMerge>
              <feMergeNode in="blur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
          <clipPath id={id('core-clip')}>
            <path d="M287 49 330 74 340 120 302 157 254 145 231 104 248 68Z" />
          </clipPath>
        </defs>

        <g className="capability-loom__atmosphere">
          <path className="capability-loom__scene-wash" d="M66 35C151 5 373 3 503 43 536 68 532 151 493 177 362 210 164 203 75 163 47 134 43 71 66 35Z" fill={`url(#${id('scene-wash')})`} filter={`url(#${id('atmosphere-blur')})`} />
          <ellipse className="capability-loom__bloom capability-loom__bloom--blue" cx="367" cy="104" rx="142" ry="96" fill={`url(#${id('blue-bloom')})`} />
          <ellipse className="capability-loom__bloom capability-loom__bloom--pink" cx="276" cy="70" rx="108" ry="74" fill={`url(#${id('pink-bloom')})`} />

          <g className="capability-loom__depth-tiles capability-loom__depth-tiles--back" filter={`url(#${id('depth-blur')})`}>
            <rect x="126" y="30" width="54" height="30" rx="12" />
            <rect x="205" y="17" width="67" height="34" rx="13" />
            <rect x="372" y="17" width="63" height="32" rx="13" />
            <rect x="451" y="28" width="53" height="28" rx="11" />
          </g>
        </g>

        <g className="capability-loom__glass-plane capability-loom__glass-plane--input">
          <path d="M72 60C127 40 209 49 264 77L260 136C198 153 120 143 67 114Z" fill={`url(#${id('glass-input')})`} />
          <path d="M87 79C139 63 204 68 251 88M80 101C136 88 201 92 252 108" />
        </g>
        <g className="capability-loom__glass-plane capability-loom__glass-plane--output">
          <path d="M319 73C375 47 449 35 503 49L514 141C457 165 385 175 326 151Z" fill={`url(#${id('glass-output')})`} />
          <path d="M339 89C390 67 450 57 493 65M343 119C395 101 456 91 503 96" />
        </g>

        <g className="capability-loom__input-streams">
          <path className="capability-loom__stream-ribbon capability-loom__stream-ribbon--one" d="M28 61C98 47 177 54 247 86" stroke={`url(#${id('ribbon-one')})`} filter={`url(#${id('ribbon-blur')})`} />
          <path className="capability-loom__stream-ribbon capability-loom__stream-ribbon--two" d="M18 111C95 103 168 104 238 107" stroke={`url(#${id('ribbon-two')})`} filter={`url(#${id('ribbon-blur')})`} />
          <path className="capability-loom__stream-ribbon capability-loom__stream-ribbon--three" d="M37 163C107 167 181 151 250 129" stroke={`url(#${id('ribbon-three')})`} filter={`url(#${id('ribbon-blur')})`} />

          <path className="capability-loom__stream-guide" d="M28 61C98 47 177 54 247 86" />
          <path className="capability-loom__stream-guide" d="M18 111C95 103 168 104 238 107" />
          <path className="capability-loom__stream-guide" d="M37 163C107 167 181 151 250 129" />
          <path className="capability-loom__stream-active capability-loom__stream-active--one" pathLength="1" d="M28 61C98 47 177 54 247 86" />
          <path className="capability-loom__stream-active capability-loom__stream-active--two" pathLength="1" d="M18 111C95 103 168 104 238 107" />
          <path className="capability-loom__stream-active capability-loom__stream-active--three" pathLength="1" d="M37 163C107 167 181 151 250 129" />

          <g className="capability-loom__data-chip capability-loom__data-chip--one" transform="translate(75 52)" filter={`url(#${id('tile-shadow')})`}>
            <rect className="capability-loom__data-chip-side" x="-10" y="-5" width="20" height="14" rx="5" />
            <rect className="capability-loom__data-chip-top" x="-10" y="-8" width="20" height="13" rx="5" />
            <path d="M-4-2H4" />
          </g>
          <g className="capability-loom__data-chip capability-loom__data-chip--two" transform="translate(125 105)" filter={`url(#${id('tile-shadow')})`}>
            <rect className="capability-loom__data-chip-side" x="-9" y="-5" width="18" height="13" rx="5" />
            <rect className="capability-loom__data-chip-top" x="-9" y="-8" width="18" height="12" rx="5" />
            <circle r="2" />
          </g>
          <g className="capability-loom__data-chip capability-loom__data-chip--three" transform="translate(166 148)" filter={`url(#${id('tile-shadow')})`}>
            <rect className="capability-loom__data-chip-side" x="-10" y="-5" width="20" height="14" rx="5" />
            <rect className="capability-loom__data-chip-top" x="-10" y="-8" width="20" height="13" rx="5" />
            <path d="M0-3 4 0 0 3-4 0Z" />
          </g>

          <g className="capability-loom__input-signal capability-loom__input-signal--one" filter={`url(#${id('signal-glow')})`}>
            <circle cx="43" cy="58" r="3" />
            <circle cx="34" cy="59" r="1.2" />
          </g>
          <g className="capability-loom__input-signal capability-loom__input-signal--two" filter={`url(#${id('signal-glow')})`}>
            <circle cx="24" cy="111" r="3" />
            <circle cx="15" cy="112" r="1.2" />
          </g>
          <g className="capability-loom__input-signal capability-loom__input-signal--three" filter={`url(#${id('signal-glow')})`}>
            <circle cx="45" cy="162" r="3" />
            <circle cx="36" cy="162" r="1.2" />
          </g>
        </g>

        <g className="capability-loom__network">
          <g className="capability-loom__connection-base">
            {networkConnections.map((connection) => (
              <path
                key={`base-${connection.d}`}
                className={`capability-loom__connection capability-loom__connection--base capability-loom__connection--base-${connection.level}${
                  'optional' in connection && connection.optional
                    ? ' capability-loom__connection--optional'
                    : ''
                }`}
                d={connection.d}
              />
            ))}
          </g>

          <g className="capability-loom__connection-active">
          {networkConnections.map((connection) => (
            <path
              key={connection.d}
              className={`capability-loom__connection capability-loom__connection--level-${connection.level}${
                'optional' in connection && connection.optional
                  ? ' capability-loom__connection--optional'
                  : ''
              }`}
              style={{ '--loom-path-length': connection.length } as CSSProperties}
              d={connection.d}
            />
          ))}
          </g>

          {skillNodes.map((node) => (
            <g key={`${node.x}-${node.y}`} transform={`translate(${node.x} ${node.y})`}>
              <g
                className={`capability-loom__node capability-loom__node--level-${node.level} capability-loom__node--${node.tone} capability-loom__node--${node.depth}${
                  'optional' in node && node.optional
                    ? ' capability-loom__node--optional'
                    : ''
                }`}
                filter={`url(#${id('tile-shadow')})`}
              >
                <rect className="capability-loom__node-side" x="-15" y="-5" width="30" height="19" rx="7" fill={`url(#${id('tile-side')})`} />
                <rect className="capability-loom__node-top" x="-15" y="-10" width="30" height="19" rx="7" fill={`url(#${id(`tile-${node.tone}`)})`} />
                <path className="capability-loom__node-specular" d="M-9-6C-3-9 5-9 10-5" />
                <circle className="capability-loom__node-core" cy="0" r="2.4" />
                <path className="capability-loom__node-glyph" d="M-8 4H-3M3 4H8" />
              </g>
            </g>
          ))}

          <g className="capability-loom__network-signal capability-loom__network-signal--one" filter={`url(#${id('signal-glow')})`}>
            <circle cx="351" cy="56" r="2.2" />
          </g>
          <g className="capability-loom__network-signal capability-loom__network-signal--two" filter={`url(#${id('signal-glow')})`}>
            <circle cx="357" cy="107" r="2.2" />
          </g>
          <g className="capability-loom__network-signal capability-loom__network-signal--three" filter={`url(#${id('signal-glow')})`}>
            <circle cx="394" cy="38" r="2.2" />
          </g>
        </g>

        <ellipse className="capability-loom__core-shadow" cx="288" cy="166" rx="58" ry="10" filter={`url(#${id('depth-blur')})`} />
        <g className="capability-loom__core" filter={`url(#${id('core-shadow')})`}>
          <path className="capability-loom__core-outline" d="M287 49 330 74 340 120 302 157 254 145 231 104 248 68Z" />
          <path className="capability-loom__core-face capability-loom__core-face--top" d="M248 68 287 49 330 74 288 104Z" fill={`url(#${id('core-top')})`} />
          <path className="capability-loom__core-face capability-loom__core-face--left-upper" d="M248 68 288 104 231 104Z" fill={`url(#${id('core-left')})`} />
          <path className="capability-loom__core-face capability-loom__core-face--left-lower" d="M231 104 288 104 302 157 254 145Z" fill={`url(#${id('core-left')})`} />
          <path className="capability-loom__core-face capability-loom__core-face--right-upper" d="M288 104 330 74 340 120Z" fill={`url(#${id('core-right')})`} />
          <path className="capability-loom__core-face capability-loom__core-face--right-lower" d="M288 104 340 120 302 157Z" fill={`url(#${id('core-right')})`} />
          <g clipPath={`url(#${id('core-clip')})`}>
            <ellipse className="capability-loom__core-light" cx="284" cy="100" rx="45" ry="45" fill={`url(#${id('core-light')})`} />
            <g className="capability-loom__core-structure">
              <path d="M247 67 302 157M330 74 254 145M231 104H340M287 49 288 104 302 157" />
              <circle cx="288" cy="104" r="3" />
              <circle cx="264" cy="84" r="2" />
              <circle cx="314" cy="91" r="2" />
              <circle cx="276" cy="133" r="2" />
            </g>
          </g>
          <path className="capability-loom__core-refraction" d="M254 73C267 60 282 56 296 61L270 95C261 91 255 83 254 73Z" />
          <path className="capability-loom__core-highlight" d="M251 69 286 53 319 72M237 99 249 75" />
        </g>

        <g className="capability-loom__depth-tiles capability-loom__depth-tiles--front" filter={`url(#${id('depth-blur')})`}>
          <rect x="66" y="172" width="78" height="36" rx="14" />
          <rect x="178" y="184" width="85" height="39" rx="15" />
          <rect x="344" y="184" width="82" height="38" rx="15" />
        </g>

        <g className="capability-loom__stage-rail">
          <path d="M71 199H431" />
          {processStages.map((stage) => (
            <g key={stage.label} transform={`translate(${stage.x} 199)`}>
              <circle r="2.5" />
              <text x="0" y="16">{stage.label}</text>
            </g>
          ))}
        </g>
      </svg>
    </div>
  )
}
