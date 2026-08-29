/**
 * WCAG 对比度计算。
 *
 * 焦点环是删掉那层 SVG 之后**唯一**的键盘位置指示：它不再是浏览器画的
 * `:focus-visible` 轮廓，而是我们自己在 canvas 上画的图形。图形化的焦点指示
 * 归 WCAG 2.2 的「非文本对比度」管，阈值 3:1，所以这里给它一把可断言的尺子。
 *
 * 纯函数，无 DOM：单测直接喂令牌值。
 */

export type Rgb = { r: number; g: number; b: number }

/** 支持 `#rgb` / `#rrggbb` 两种写法；其余（含 rgb()/var()）返回 null。 */
export function parseHexColor(value: string): Rgb | null {
  const text = value.trim()
  if (!text.startsWith('#')) return null
  const digits = text.slice(1)
  if (digits.length === 3) {
    const r = digits[0]
    const g = digits[1]
    const b = digits[2]
    if (r === undefined || g === undefined || b === undefined) return null
    return parseHexColor(`#${r}${r}${g}${g}${b}${b}`)
  }
  if (digits.length !== 6 || !/^[0-9a-fA-F]{6}$/.test(digits)) return null
  return {
    r: Number.parseInt(digits.slice(0, 2), 16),
    g: Number.parseInt(digits.slice(2, 4), 16),
    b: Number.parseInt(digits.slice(4, 6), 16),
  }
}

function channelLuminance(channel: number): number {
  const value = channel / 255
  return value <= 0.03928
    ? value / 12.92
    : Math.pow((value + 0.055) / 1.055, 2.4)
}

export function relativeLuminance(color: Rgb): number {
  return 0.2126 * channelLuminance(color.r)
    + 0.7152 * channelLuminance(color.g)
    + 0.0722 * channelLuminance(color.b)
}

/** 返回 1..21；任一颜色无法解析时返回 null，由调用方决定是失败还是跳过。 */
export function contrastRatio(
  foreground: string,
  background: string,
): number | null {
  const first = parseHexColor(foreground)
  const second = parseHexColor(background)
  if (first === null || second === null) return null
  const lighter = Math.max(relativeLuminance(first), relativeLuminance(second))
  const darker = Math.min(relativeLuminance(first), relativeLuminance(second))
  return (lighter + 0.05) / (darker + 0.05)
}

/** 图形与界面组件的最低对比度（WCAG 2.2 · 1.4.11）。 */
export const nonTextContrastFloor = 3
