/**
 * JSX 文本节点里的换行会被折叠成一个空格。
 *
 * 英文正好需要那个空格，中文不需要——所以把一段中文按可读宽度折行写，页面上就会出现
 * 「新兴岗位 候选。」「样例。 指标全部由后端」这种多余空格。它不报错、不影响布局，
 * 只是所有中文正文都被撒进了看不见的沙子；上一轮是靠截图才发现的。
 *
 * 判定刻意保守（宁可漏报也不误报）：只认「上一行以中文收尾、下一行以中文开头」，
 * 且两行都不在注释里、不是标签或表达式容器的边界。
 */
import assert from 'node:assert/strict'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { describe, it } from 'node:test'

const srcRoot = join(import.meta.dirname)

/** 中日韩统一表意文字 + 常用中文标点。 */
const CJK = /[\u4e00-\u9fff\u3001\u3002\uff0c\uff1b\uff1a\uff08\uff09\u300c\u300d\u2014\u2026]/

function collectTsxFiles(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) {
      collectTsxFiles(full, out)
    } else if (/\.tsx$/.test(entry) && !/\.test\.tsx$/.test(entry)) {
      out.push(full)
    }
  }
  return out
}

/**
 * 注释体内的中文换行无所谓——它不渲染。
 *
 * 但 JSX 块注释的正文行既不以双斜杠也不以星号开头，单看一行分不出它是注释还是文本，
 * 所以按块状态标记：从出现块注释起始记号的那一行起，到出现结束记号的那一行为止，
 * 全部算作注释。
 */
function markCommentLines(lines: string[]): boolean[] {
  const inside = new Array<boolean>(lines.length).fill(false)
  let depth = 0

  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index] ?? ''
    const opens = (line.match(/\/\*/g) ?? []).length
    const closes = (line.match(/\*\//g) ?? []).length
    inside[index] = depth > 0 || opens > 0
    depth = Math.max(0, depth + opens - closes)
  }

  return inside
}

function isJoinedByJsx(current: string, next: string): boolean {
  const currentTrimmed = current.trimEnd()
  const nextTrimmed = next.trim()

  if (!CJK.test(currentTrimmed.slice(-1))) return false
  if (!CJK.test(nextTrimmed.slice(0, 1))) return false
  // 行注释与块注释起始行
  if (/^\s*(\/\/|\/\*|\*)/.test(current) || /^\s*(\/\/|\/\*|\*)/.test(next)) return false
  // 字符串、参数列表、对象字面量的收尾——那些换行不是 JSX 文本
  if (/['"`,;{}()[\]]$/.test(currentTrimmed)) return false
  // 下一行是标签或表达式容器，两者之间的空白会被 JSX 丢掉，不产生空格
  if (/^[<{]/.test(nextTrimmed)) return false
  return true
}

describe('JSX 中文文本不被换行折出空格', () => {
  it('src 下没有被换行拆开的中文段落', () => {
    const offenders: string[] = []

    for (const file of collectTsxFiles(srcRoot)) {
      const lines = readFileSync(file, 'utf8').split(/\r?\n/)
      const inComment = markCommentLines(lines)

      for (let index = 0; index < lines.length - 1; index += 1) {
        if (inComment[index] || inComment[index + 1]) continue
        const current = lines[index] ?? ''
        const next = lines[index + 1] ?? ''
        if (!isJoinedByJsx(current, next)) continue

        const where = `${relative(srcRoot, file).split('\\').join('/')}:${index + 1}`
        offenders.push(`  ${where}  …${current.trimEnd().slice(-12)} ⏎ ${next.trim().slice(0, 12)}…`)
      }
    }

    assert.deepEqual(
      offenders,
      [],
      '以下位置的中文会因 JSX 折行多出一个空格，请把该段中文写在同一行：\n'
        + offenders.join('\n'),
    )
  })

  it('判定器认得出被拆开的中文，也放过正常写法', () => {
    // 没有这条，上面那句断言在判定器失效时会一直假绿。
    assert.equal(isJoinedByJsx('        产出待人工复核的新兴岗位', '        候选。'), true)
    assert.equal(isJoinedByJsx('        英文 text ends here', '        中文开头'), false)
    assert.equal(isJoinedByJsx('        中文结尾', '        <span>标签</span>'), false)
    assert.equal(isJoinedByJsx("        const label = '中文'", '        中文开头'), false)
  })
})
