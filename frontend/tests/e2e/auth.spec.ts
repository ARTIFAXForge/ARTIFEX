import { expect, test, type Page } from '@playwright/test'

async function loginWithPassword(
  page: Page,
  email: string,
  password: string,
) {
  await page.goto('/login')
  await page.getByLabel(/^邮箱/).fill(email)
  await page.getByLabel(/^密码/).fill(password)
  await page.getByRole('button', { name: '登录', exact: true }).click()
}

test('登录页展示组织声明的方式并在提交前完成字段校验', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/login')

  await expect(page.getByRole('heading', { name: '登录', exact: true })).toBeVisible()
  await expect(page.locator('.login-media')).toHaveCount(0)
  const horizontalOffset = await page.locator('.login-panel').evaluate((panel) => {
    const panelRect = panel.getBoundingClientRect()
    return Math.abs(panelRect.left + panelRect.width / 2 - window.innerWidth / 2)
  })
  expect(horizontalOffset).toBeLessThan(1)
  await expect(page.getByRole('button', { name: '飞书', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: '钉钉', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: '微信', exact: true })).toBeVisible()

  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page.getByText('请输入邮箱。')).toBeVisible()
  await expect(page.getByText('请输入密码。')).toBeVisible()
  await expect(page.getByLabel(/^邮箱/)).toBeFocused()
})

test('密码登录后可以查看工作区与第三方账号绑定状态', async ({ page }) => {
  await loginWithPassword(page, 'owner@example.com', 'preview-owner-password')

  await expect(page).toHaveURL(/\/app(?:[/?#]|$)/)
  // 账号菜单只保留「设置」入口；第三方绑定在设置页的「账号与登录方式」面板里。
  await page.getByRole('button', { name: /账号菜单：预览管理员/ }).click()
  await page
    .getByRole('dialog', { name: '预览管理员' })
    .getByRole('button', { name: /^设置/ })
    .click()
  await expect(page).toHaveURL('/app/settings/account')
  await page
    .getByRole('navigation', { name: '设置分区' })
    .getByRole('link', { name: '账号安全' })
    .click()
  await page.getByRole('button', { name: /账号与登录方式/ }).click()

  const dialog = page.getByRole('dialog', { name: '账号与登录方式' })
  await expect(dialog).toBeVisible()
  await expect(dialog.getByText('飞书', { exact: true })).toBeVisible()
  await expect(dialog.getByText('已绑定', { exact: true })).toBeVisible()
  await expect(dialog.getByText('钉钉', { exact: true })).toBeVisible()
  await expect(dialog.getByText('微信', { exact: true })).toBeVisible()

  await dialog.getByRole('button', { name: '关闭账号与登录方式' }).click()
  await page.goto(
    '/login?sso_result=success&operation=bind&provider=dingtalk',
  )
  await expect(page).toHaveURL('/app')
  await expect(
    page.getByRole('dialog', { name: '账号与登录方式' }),
  ).toHaveCount(0)

  await page.evaluate(() => {
    window.sessionStorage.setItem(
      'artifex.auth.sso-binding-pending',
      JSON.stringify({ provider: 'dingtalk', created_at: Date.now() }),
    )
  })
  await page.goto(
    '/login?sso_result=success&operation=bind&provider=dingtalk',
  )
  const verificationDialog = page.getByRole('dialog', {
    name: '账号与登录方式',
  })
  await expect(verificationDialog).toContainText(
    '钉钉账号尚未绑定，请刷新后重试。',
  )
  await expect(
    verificationDialog.getByText('钉钉账号已绑定。', { exact: true }),
  ).toHaveCount(0)
})

test('零工作区账号可以创建首个组织和工作区并直接进入工作台', async ({ page }) => {
  await loginWithPassword(
    page,
    'unassigned@example.com',
    'preview-unassigned-password',
  )

  // 组织与工作区已拆分：先建 Organization（不自动建工作区），再建首个工作区并进入。
  await expect(
    page.getByRole('heading', { name: '当前没有可访问的工作区' }),
  ).toBeVisible()
  await page.getByRole('button', { name: '新建 Organization' }).click()
  await page.getByLabel(/^组织名称/).fill('浏览器验收组织')
  await page.getByRole('button', { name: '创建组织' }).click()
  await expect(page.getByText('组织「浏览器验收组织」已创建')).toBeVisible()
  await page.getByRole('button', { name: '创建首个工作区' }).click()
  await page.getByLabel('工作区名称').fill('闭环验证工作区')
  await page.getByRole('button', { name: '创建工作区' }).click()
  await page.getByRole('button', { name: '进入新工作区' }).click()

  await expect(page).toHaveURL(/\/app(?:[/?#]|$)/)
  await expect(
    page
      .getByRole('button', { name: /当前工作区：闭环验证工作区/ })
      .filter({ visible: true })
      .first(),
  ).toBeVisible()
})

test('邀请 token 从地址栏移除后仍可一次性接受并进入工作台', async ({ page }) => {
  const token = 'preview-invitation-token-0000000001'
  const leakedReferers: string[] = []
  page.on('request', (request) => {
    const referer = request.headers().referer
    if (referer?.includes(token)) {
      leakedReferers.push(
        `${request.resourceType()} ${request.url()} <- ${referer}`,
      )
    }
  })
  await page.goto(`/accept-invitation?token=${token}`)

  await expect(
    page.getByRole('heading', { name: '接受工作区邀请' }),
  ).toBeVisible()
  await expect(page.locator('.login-surface--default')).toBeVisible()
  await expect(
    page.getByLabel('ARTIFEX 品牌短片预留区域'),
  ).toHaveCount(0)
  await expect(page).toHaveURL('/accept-invitation')
  expect(leakedReferers).toEqual([])

  await page.getByLabel(/^显示名称/).fill('受邀验收成员')
  await page.getByLabel(/^密码/).fill('invited-preview-password')
  await page.getByLabel(/^确认密码/).fill('invited-preview-password')
  await page.getByRole('button', { name: '接受邀请并进入工作台' }).click()

  await expect(page).toHaveURL(/\/app(?:[/?#]|$)/)
  await expect(
    page.getByRole('button', { name: /账号菜单：受邀验收成员/ }),
  ).toBeVisible()
})

test('已登录账号仍可验证现有密码并接受新工作区邀请', async ({ page }) => {
  await loginWithPassword(page, 'owner@example.com', 'preview-owner-password')
  await expect(page).toHaveURL(/\/app(?:[/?#]|$)/)

  await page.goto(
    '/accept-invitation?token=preview-existing-owner-invitation-token-0001',
  )
  await expect(
    page.getByRole('heading', { name: '接受工作区邀请' }),
  ).toBeVisible()
  await page.getByLabel(/^显示名称/).fill('预览管理员')
  await page.getByLabel(/^密码/).fill('preview-owner-password')
  await page.getByLabel(/^确认密码/).fill('preview-owner-password')
  await page.getByRole('button', { name: '接受邀请并进入工作台' }).click()

  await expect(page).toHaveURL(/\/app(?:[/?#]|$)/)
  // 工作区列表已移入组织/工作区切换器：新接受的邀请要出现在对应组织分组下，并带角色。
  await page
    .getByRole('button', { name: /切换组织或工作区，当前工作区：/ })
    .filter({ visible: true })
    .first()
    .click()
  const switcher = page.getByRole('dialog', { name: '切换组织或工作区' })
  await expect(switcher).toBeVisible()
  await expect(switcher).toContainText('邀请验收组织')
  const invitedWorkspace = switcher.getByRole('button', { name: /邀请验证区/ })
  await expect(invitedWorkspace).toBeVisible()
  await expect(invitedWorkspace).toContainText('分析员')
})

test('窄屏登录保留完整的居中表单且不渲染媒体区', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/login')

  await expect(page.getByRole('heading', { name: '登录', exact: true })).toBeVisible()
  await expect(page.getByLabel(/^邮箱/)).toBeVisible()
  await expect(page.locator('.login-media')).toHaveCount(0)
})
