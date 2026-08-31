import type { ReactNode } from 'react'

/**
 * 一个够用就好的 Markdown 渲染器。
 *
 * 上游用的是 remark + shiki + katex 那一整套；本仓库装不了新依赖，所以这里只
 * 覆盖 Agent 回答里真实出现的那几种结构：标题、有序/无序列表、围栏代码块、
 * 段落，行内的粗体、斜体、行内代码与链接。其余记号原样输出——猜错语法不如
 * 把原文还给读者。
 *
 * **全程构造 React 节点，不碰 dangerouslySetInnerHTML**：模型输出属于不可信
 * 文本，走 HTML 注入这条路会把一个渲染问题变成一个安全问题。
 */
export function renderMarkdown(source: string): ReactNode {
  const lines = source.replace(/\r\n/g, '\n').split('\n')
  const blocks: ReactNode[] = []
  let paragraph: string[] = []
  let list: { ordered: boolean; items: string[] } | null = null
  let key = 0

  function flushParagraph(): void {
    if (paragraph.length === 0) return
    blocks.push(<p key={`p-${key++}`}>{renderInline(paragraph.join('\n'))}</p>)
    paragraph = []
  }

  function flushList(): void {
    if (list === null) return
    const items = list.items.map((item, index) => (
      <li key={`li-${index}`}>{renderInline(item)}</li>
    ))
    blocks.push(
      list.ordered ? (
        <ol key={`l-${key++}`}>{items}</ol>
      ) : (
        <ul key={`l-${key++}`}>{items}</ul>
      ),
    )
    list = null
  }

  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index] ?? ''

    // 围栏代码块：吃到下一个围栏或文本末尾。未闭合的围栏按「到末尾」处理，
    // 流式输出中途渲染时这是常态，不该当成语法错误。
    const fence = /^\s*```(\w*)\s*$/.exec(line)
    if (fence) {
      flushParagraph()
      flushList()
      const body: string[] = []
      index += 1
      while (index < lines.length && !/^\s*```\s*$/.test(lines[index] ?? '')) {
        body.push(lines[index] ?? '')
        index += 1
      }
      blocks.push(
        <pre key={`code-${key++}`}>
          <code>{body.join('\n')}</code>
        </pre>,
      )
      continue
    }

    const heading = /^(#{1,3})\s+(.*)$/.exec(line)
    if (heading) {
      flushParagraph()
      flushList()
      const level = heading[1]?.length ?? 1
      const text = renderInline(heading[2] ?? '')
      blocks.push(
        level === 1 ? (
          <h1 key={`h-${key++}`}>{text}</h1>
        ) : level === 2 ? (
          <h2 key={`h-${key++}`}>{text}</h2>
        ) : (
          <h3 key={`h-${key++}`}>{text}</h3>
        ),
      )
      continue
    }

    const bullet = /^\s*[-*+]\s+(.*)$/.exec(line)
    const ordered = /^\s*\d+[.)]\s+(.*)$/.exec(line)
    if (bullet || ordered) {
      flushParagraph()
      const isOrdered = ordered !== null
      const text = (ordered?.[1] ?? bullet?.[1] ?? '').trim()
      if (list === null || list.ordered !== isOrdered) {
        flushList()
        list = { ordered: isOrdered, items: [] }
      }
      list.items.push(text)
      continue
    }

    if (line.trim() === '') {
      flushParagraph()
      flushList()
      continue
    }

    flushList()
    paragraph.push(line)
  }

  flushParagraph()
  flushList()
  return blocks
}

/** 行内记号：`code`、**粗**、*斜*、[文字](链接)。 */
function renderInline(source: string): ReactNode[] {
  const nodes: ReactNode[] = []
  const pattern =
    /(`[^`\n]+`)|(\*\*[^*\n]+\*\*)|(\*[^*\n]+\*)|(\[[^\]\n]+\]\([^)\s]+\))/g
  let cursor = 0
  let key = 0
  let match = pattern.exec(source)

  while (match !== null) {
    if (match.index > cursor) nodes.push(source.slice(cursor, match.index))
    const token = match[0]
    if (token.startsWith('`')) {
      nodes.push(<code key={`c-${key++}`}>{token.slice(1, -1)}</code>)
    } else if (token.startsWith('**')) {
      nodes.push(<strong key={`b-${key++}`}>{token.slice(2, -2)}</strong>)
    } else if (token.startsWith('*')) {
      nodes.push(<em key={`i-${key++}`}>{token.slice(1, -1)}</em>)
    } else {
      const link = /^\[([^\]]+)\]\(([^)\s]+)\)$/.exec(token)
      const href = link?.[2] ?? ''
      // 只放行 http(s)：javascript: 这类伪协议在 href 里是可执行的。
      if (link && /^https?:\/\//i.test(href)) {
        nodes.push(
          <a
            key={`a-${key++}`}
            href={href}
            target="_blank"
            rel="noreferrer noopener"
          >
            {link[1]}
          </a>,
        )
      } else {
        nodes.push(token)
      }
    }
    cursor = match.index + token.length
    match = pattern.exec(source)
  }

  if (cursor < source.length) nodes.push(source.slice(cursor))
  return nodes
}
