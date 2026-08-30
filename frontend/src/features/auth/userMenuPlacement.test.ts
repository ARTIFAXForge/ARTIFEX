/**
 * 侧栏里的账号卡片贴在窗口底部。默认的 `top: calc(100% + 8px)` 会把整块菜单
 * 推到视口下方——按钮上的箭头翻上去了，菜单却在屏幕外，看起来像「点了没反应」。
 * 二级的工作区面板同理：默认向左展开，而侧栏本身就贴着左边缘。
 *
 * 这两条覆盖没有别的地方能证明（jsdom 不做布局），所以在这里盯住选择器本身。
 */
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { describe, it } from 'node:test'

async function ruleFor(selector: string): Promise<string> {
  const css = await readFile(new URL('./UserMenu.css', import.meta.url), 'utf8')
  const pattern = new RegExp(
    selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\s*\\{([^}]*)\\}',
  )
  const match = css.match(pattern)
  assert.ok(match, `UserMenu.css 里没有 ${selector} 这条规则`)
  return match[1] ?? ''
}

describe('rail 账号菜单的弹出方向', () => {
  it('账号菜单向上弹', async () => {
    const rule = await ruleFor('.auth-user-menu--rail .auth-user-menu__popover')

    assert.match(rule, /top:\s*auto/)
    assert.match(rule, /bottom:\s*calc\(100% \+ 8px\)/)
  })

  it('工作区二级面板向右展开，不撞左边缘', async () => {
    const rule = await ruleFor(
      '.auth-user-menu--rail .auth-user-menu__workspace-popover',
    )

    assert.match(rule, /left:\s*calc\(100% \+ 8px\)/)
    assert.match(rule, /right:\s*auto/)
  })
})
