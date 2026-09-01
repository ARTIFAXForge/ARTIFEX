import {
  useCallback,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { formatDayLabel, formatInteger } from './formatting.ts'
import './dataDisplay.css'
import { useUiLanguage } from '../../i18n/uiLanguage'

/**
 * 一条轨道 = 一个量纲。
 *
 * **不同量纲绝不共用纵轴**：岗位到达量（每天几千条）和采集运行次数（每天个位数）
 * 画在同一根刻度上，后者会被压成一条贴着轴线的直线，读者会得出「基本没跑过采集」
 * 的错误结论。双轴图更糟——两条刻度怎么对齐是任意的，等于凭空造出一个相关性。
 * 所以这里用 small multiples：每条轨道自带刻度，共享一条时间轴。
 */
export type TimeSeriesTrack = {
  key: string
  label: string
  /** 复用现有的图表语义色，不新造令牌。 */
  tone: 'primary' | 'muted' | 'job' | 'skill'
  values: number[]
  /** 轨道下方的一行口径说明，例如「按采集时间，不是站点发布时间」。 */
  caption?: string
  height?: number
}

export type TimeSeriesBucket = {
  start: string
  end: string
  /** 末桶通常尚未走完，必须弱化样式并在图例里标出来。 */
  complete: boolean
}

const FALLBACK_WIDTH = 720
const PAD_X = 8
const PAD_TOP = 10
const PAD_BOTTOM = 4
const DEFAULT_TRACK_HEIGHT = 96
/** 点多了画成一片圆点糊，超过这个数就只在悬停处画点。 */
const MARKER_LIMIT = 31

/**
 * 纵轴顶端取整到 1/2/5 × 10^n。
 *
 * 直接拿峰值当顶端的话刻度标签会是「峰值 4413」这种读不出量级的数；取整之后
 * 顶端那根网格线本身就是刻度说明，不必再给每个点标数字。
 */
function niceCeil(value: number): number {
  if (!Number.isFinite(value) || value <= 0) return 1
  const exponent = Math.floor(Math.log10(value))
  const base = 10 ** exponent
  const normalized = value / base
  const step = normalized <= 1 ? 1 : normalized <= 2 ? 2 : normalized <= 5 ? 5 : 10
  return step * base
}

/** 容器宽度。SVG 用真实像素坐标画，圆点才不会被非等比缩放拉成椭圆。 */
function useMeasuredWidth(): [
  (node: HTMLDivElement | null) => void,
  number,
] {
  const [width, setWidth] = useState(FALLBACK_WIDTH)
  const nodeRef = useRef<HTMLDivElement | null>(null)

  const ref = useCallback((node: HTMLDivElement | null) => {
    nodeRef.current = node
    if (node) setWidth(node.clientWidth || FALLBACK_WIDTH)
  }, [])

  useLayoutEffect(() => {
    const node = nodeRef.current
    if (!node || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver((entries) => {
      const next = entries[0]?.contentRect.width
      if (next && next > 0) setWidth(next)
    })
    observer.observe(node)
    return () => observer.disconnect()
  }, [])

  return [ref, width]
}

/** 所有轨道共用同一套 x 坐标，纵向对齐才成立，十字准星也才只需要算一次。 */
function useSharedXs(count: number, width: number): number[] {
  return useMemo(() => {
    const span = Math.max(1, width - PAD_X * 2)
    if (count <= 1) return [PAD_X + span / 2]
    return Array.from(
      { length: count },
      (_, index) => PAD_X + (index * span) / (count - 1),
    )
  }, [count, width])
}

export function TimeSeriesChart({
  buckets,
  tracks,
  titleId,
}: {
  buckets: TimeSeriesBucket[]
  tracks: TimeSeriesTrack[]
  titleId: string
}) {
  const { locale, text } = useUiLanguage()
  const reactId = useId()
  const [wrapperRef, width] = useMeasuredWidth()
  const [hoveredIndex, setHoveredIndex] = useState<number | null>(null)
  const count = buckets.length
  const xs = useSharedXs(count, width)

  /*
   * 窗口一换桶数就变，旧的悬停下标会指向不存在的点。这里在渲染时夹一下而不是用
   * effect 回写 state——后者会多跑一轮渲染，而且在那一轮里下标已经越界了。
   */
  const activeIndex =
    hoveredIndex !== null && hoveredIndex < count ? hoveredIndex : null

  const indexFromClientX = useCallback(
    (clientX: number, element: HTMLElement) => {
      if (count === 0) return null
      const rect = element.getBoundingClientRect()
      const x = clientX - rect.left
      let best = 0
      let bestDistance = Infinity
      for (let i = 0; i < xs.length; i += 1) {
        const distance = Math.abs(xs[i] - x)
        if (distance < bestDistance) {
          bestDistance = distance
          best = i
        }
      }
      return best
    },
    [count, xs],
  )

  if (count === 0 || tracks.length === 0) {
    return (
      <p className="insight-board__empty">{text('该时间范围内没有可绘制的时间桶。', 'No time buckets are available in this range.')}</p>
    )
  }

  const incompleteCount = buckets.filter((bucket) => !bucket.complete).length
  const showMarkers = count <= MARKER_LIMIT
  const active = activeIndex !== null ? buckets[activeIndex] : null

  /*
   * 横轴刻度只取首、末和中间一两个：每个桶都标日期在 90 天窗口下会糊成一条黑边，
   * 而读者真正需要的是「这段区间是从哪天到哪天」。
   */
  const tickIndexes =
    count <= 2
      ? [0, count - 1]
      : count <= 10
        ? [0, Math.floor((count - 1) / 2), count - 1]
        : [
            0,
            Math.floor((count - 1) / 3),
            Math.floor(((count - 1) * 2) / 3),
            count - 1,
          ]

  return (
    <div className="viz">
      <div
        className="viz__plots"
        ref={wrapperRef}
        role="group"
        aria-labelledby={titleId}
        tabIndex={0}
        onPointerMove={(event) =>
          setHoveredIndex(
            indexFromClientX(event.clientX, event.currentTarget),
          )
        }
        onPointerLeave={() => setHoveredIndex(null)}
        onKeyDown={(event) => {
          if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
            event.preventDefault()
            setHoveredIndex((current) => {
              const base = current ?? (event.key === 'ArrowRight' ? -1 : count)
              const next = base + (event.key === 'ArrowRight' ? 1 : -1)
              return Math.min(count - 1, Math.max(0, next))
            })
          }
          if (event.key === 'Escape') setHoveredIndex(null)
        }}
      >
        {tracks.map((track) => {
          const height = track.height ?? DEFAULT_TRACK_HEIGHT
          const baseY = height - PAD_BOTTOM
          const peak = Math.max(0, ...track.values)
          const total = track.values.reduce((sum, value) => sum + value, 0)
          const niceMax = niceCeil(peak)
          const toY = (value: number) =>
            baseY - (Math.max(0, value) / niceMax) * (baseY - PAD_TOP)

          const points = track.values.map((value, index) => ({
            x: xs[index] ?? 0,
            y: toY(value),
            value,
            complete: buckets[index]?.complete ?? true,
          }))

          /*
           * 未走完的桶单独画一段虚线。这是「数据还在变」的常规约定，和「虚线网格线」
           * 不是一回事——网格线保持实线发丝。
           */
          const firstIncomplete = points.findIndex((point) => !point.complete)
          const solidPoints =
            firstIncomplete === -1 ? points : points.slice(0, firstIncomplete)
          const dashedPoints =
            firstIncomplete === -1
              ? []
              : points.slice(Math.max(0, firstIncomplete - 1))

          const toPath = (list: typeof points) =>
            list
              .map(
                (point, index) =>
                  `${index === 0 ? 'M' : 'L'}${point.x.toFixed(2)} ${point.y.toFixed(2)}`,
              )
              .join(' ')

          const areaPath =
            solidPoints.length > 0
              ? `${toPath(solidPoints)} L${solidPoints[solidPoints.length - 1].x.toFixed(2)} ${baseY} L${solidPoints[0].x.toFixed(2)} ${baseY} Z`
              : ''

          const trackTitleId = `${reactId}-${track.key}`

          return (
            <section
              key={track.key}
              className="viz__track"
              aria-labelledby={`${trackTitleId}-label`}
            >
              <p className="viz__track-head" id={`${trackTitleId}-label`}>
                <span className="viz__track-name">
                  {/* 身份靠这个色点，不靠给文字上色——浅色系的文字读不出来。 */}
                  <span
                    className={`viz__dot viz__dot--${track.tone}`}
                    aria-hidden="true"
                  />
                  {track.label}
                </span>
                <small>
                  {text('合计', 'Total')} {formatInteger(total, locale)} · {text('峰值', 'Peak')} {formatInteger(peak, locale)}
                  {text('（本轨道独立刻度）', ' (independent scale)')}
                </small>
              </p>

              <svg
                className="viz__svg"
                width={width}
                height={height}
                viewBox={`0 0 ${width} ${height}`}
                role="img"
                aria-labelledby={trackTitleId}
              >
                <title id={trackTitleId}>
                  {text(`${track.label}：${count} 个时间桶，合计 ${total}，峰值 ${peak}，本轨道使用独立刻度`, `${track.label}: ${count} time buckets, total ${total}, peak ${peak}, independent scale`)}
                </title>

                {/* 网格线是实线发丝，一档灰，压在数据下面。 */}
                {[0, niceMax].map((tick) => (
                  <g key={tick}>
                    <line
                      className="viz__grid"
                      x1={PAD_X}
                      y1={toY(tick)}
                      x2={width - PAD_X}
                      y2={toY(tick)}
                    />
                    <text
                      className="viz__tick"
                      x={PAD_X}
                      y={toY(tick) - 3}
                    >
                      {formatInteger(tick, locale)}
                    </text>
                  </g>
                ))}

                {areaPath && (
                  <path
                    className={`viz__area viz__area--${track.tone}`}
                    d={areaPath}
                  />
                )}
                {solidPoints.length > 1 && (
                  <path
                    className={`viz__line viz__line--${track.tone}`}
                    d={toPath(solidPoints)}
                  />
                )}
                {dashedPoints.length > 1 && (
                  <path
                    className={`viz__line viz__line--${track.tone} viz__line--provisional`}
                    d={toPath(dashedPoints)}
                  />
                )}

                {showMarkers &&
                  points.map((point, index) => (
                    <circle
                      key={buckets[index].start}
                      className={`viz__marker viz__marker--${track.tone}${
                        point.complete ? '' : ' viz__marker--provisional'
                      }`}
                      cx={point.x}
                      cy={point.y}
                      r={4}
                    />
                  ))}

                {activeIndex !== null && points[activeIndex] && (
                  <>
                    <line
                      className="viz__crosshair"
                      x1={points[activeIndex].x}
                      y1={PAD_TOP - 6}
                      x2={points[activeIndex].x}
                      y2={baseY}
                    />
                    <circle
                      className={`viz__marker viz__marker--${track.tone} viz__marker--active`}
                      cx={points[activeIndex].x}
                      cy={points[activeIndex].y}
                      r={5}
                    />
                  </>
                )}
              </svg>

              {track.caption && (
                <p className="insight-board__source">{track.caption}</p>
              )}
            </section>
          )
        })}

        {/* 共享横轴：所有轨道用同一套 x 坐标，所以刻度只画一次。 */}
        <div className="viz__axis" aria-hidden="true">
          {tickIndexes.map((index) => (
            <span
              key={buckets[index].start}
              style={{
                insetInlineStart: `${((xs[index] ?? 0) / Math.max(1, width)) * 100}%`,
              }}
            >
              {formatDayLabel(buckets[index].start, locale)}
            </span>
          ))}
        </div>

        {active && activeIndex !== null && (
          /*
           * 卡片让开十字准星，而不是骑在上面——否则你正在读的那一列恰好被卡片盖住。
           * 靠右半区时翻到左边，免得顶出容器。
           */
          <div
            className={`viz__tooltip viz__tooltip--${
              activeIndex > count / 2 ? 'left' : 'right'
            }`}
            role="status"
            style={{
              insetInlineStart: `${((xs[activeIndex] ?? 0) / Math.max(1, width)) * 100}%`,
            }}
          >
            <strong>
              {formatDayLabel(active.start, locale)}
              {!active.complete && <span> · {text('进行中', 'In progress')}</span>}
            </strong>
            <dl>
              {tracks.map((track) => (
                <div key={track.key}>
                  <dt>
                    <span
                      className={`viz__dot viz__dot--${track.tone}`}
                      aria-hidden="true"
                    />
                    {track.label}
                  </dt>
                  <dd>{formatInteger(track.values[activeIndex] ?? 0, locale)}</dd>
                </div>
              ))}
            </dl>
          </div>
        )}
      </div>

      {incompleteCount > 0 && (
        <p className="insight-board__source">
          {text(`末尾 ${incompleteCount} 个时间桶尚未走完（服务端`, `The last ${incompleteCount} time buckets are incomplete (server`)} <code>complete: false</code>{text('），画成虚线与空心点。进行中的桶不能和已走完的桶直接比大小。', '), shown with dashed lines and hollow points. Do not compare incomplete buckets directly with completed ones.')}
        </p>
      )}

      {/*
        表格视图。图只是快一点的读法，值本身必须有一条不依赖颜色和悬停的通路：
        悬停读数在触屏和键盘上都不好用，屏幕阅读器更是完全读不到 SVG 里的路径。
      */}
      <details className="insight-board__table-alt">
        <summary>{text('按时间桶查看数值', 'View values by time bucket')}</summary>
        <div className="insight-board__scroller">
          <table>
            <caption className="insight-board__visually-hidden">
              {text('各轨道按时间桶的数值', 'Values for each track by time bucket')}
            </caption>
            <thead>
              <tr>
                <th scope="col">{text('时间桶', 'Time bucket')}</th>
                {tracks.map((track) => (
                  <th key={track.key} scope="col">
                    {track.label}
                  </th>
                ))}
                <th scope="col">{text('完整', 'Complete')}</th>
              </tr>
            </thead>
            <tbody>
              {buckets.map((bucket, index) => (
                <tr key={bucket.start}>
                  <th scope="row">{formatDayLabel(bucket.start, locale)}</th>
                  {tracks.map((track) => (
                    <td key={track.key} className="insight-board__numeric">
                      {formatInteger(track.values[index] ?? 0, locale)}
                    </td>
                  ))}
                  <td>{bucket.complete ? text('是', 'Yes') : text('进行中', 'In progress')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  )
}
