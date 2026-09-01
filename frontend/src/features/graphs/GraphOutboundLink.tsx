/**
 * 出站链接。
 *
 * 图谱里现在所有 `<a>` 长得一模一样，但它们做的是两件完全不同的事：一部分是图谱
 * 内下钻（换个节点继续看图），一部分会把用户带出图谱。GraphCanvas 甚至把一个下钻
 * 链接标成「打开岗位详情」。这个组件只承担出站那一类，用 ExternalLink 图标做视觉
 * 区分，用 aria-label 后缀「（离开图谱）」做语义区分，读屏用户在听到链接名的同时
 * 就知道这一跳会离开当前上下文。
 *
 * 组件与纯函数分家（href 在 `graphLinks.ts`）是为了让路径构造能被 node:test 直接
 * 覆盖，不必拖进 jsdom。
 */

import { ExternalLink } from 'lucide-react'
import type { MouseEvent, ReactNode } from 'react'
import { useUiLanguage } from '../../i18n/uiLanguage'

export type GraphOutboundLinkProps = {
  href: string
  /** 可见文案，同时是 aria-label 的前半段。 */
  label: string
  children?: ReactNode
  className?: string
  onClick?: (event: MouseEvent<HTMLAnchorElement>) => void
}

export function GraphOutboundLink({
  href,
  label,
  children,
  className = 'graph-outbound-link',
  onClick,
}: GraphOutboundLinkProps) {
  const { text } = useUiLanguage()
  return (
    <a
      className={className}
      href={href}
      aria-label={text(`${label}（离开图谱）`, `${label} (leaves graph)`)}
      data-graph-link-direction="outbound"
      {...(onClick ? { onClick } : {})}
    >
      {children ?? label}
      <ExternalLink size={13} aria-hidden="true" />
    </a>
  )
}
