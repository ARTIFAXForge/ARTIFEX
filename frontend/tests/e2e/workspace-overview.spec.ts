import { expect, test, type Page } from '@playwright/test'

async function loginAsPreviewOwner(page: Page) {
  await page.goto('/login')
  await page.getByLabel(/^邮箱/).fill('owner@example.com')
  await page.getByLabel(/^密码/).fill('preview-owner-password')
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page).toHaveURL(/\/app(?:[/?#]|$)/)
}

test('工作区概览以对象工作流为默认入口并单独标记 Agent 预览', async ({ page }) => {
  await loginAsPreviewOwner(page)

  await expect(
    page.getByRole('heading', { name: '先选择对象，再决定 Agent 如何介入' }),
  ).toBeVisible()
  await expect(page.getByText('服务在线')).toBeVisible()
  const workflows = page.getByRole('region', { name: '核心工作流' })
  await expect(workflows.getByRole('heading', { name: '岗位工作流' })).toBeVisible()
  await expect(workflows.getByRole('heading', { name: '候选人工作流' })).toBeVisible()
  await expect(workflows.getByRole('heading', { name: '标准与治理' })).toBeVisible()

  const rail = page.getByRole('complementary', { name: '工作区主导航' })
  await expect(rail.getByRole('button', { name: /Agent 工作台 预览/ })).toBeVisible()

  await page.getByRole('button', { name: '打开 Agent 预览' }).click()
  await expect(page).toHaveURL('/app/agent')
  await expect(
    page.getByRole('heading', { name: '在明确边界内发起 Agent 任务' }),
  ).toBeVisible()
  await expect(
    page.getByText(/选择工作流、绑定真实资源上下文或恢复稳定会话历史/),
  ).toBeVisible()

  await rail.getByRole('button', { name: '岗位库', exact: true }).click()
  await expect(page).toHaveURL('/app/resources/jobs')
  await expect(page.getByRole('heading', { name: '岗位库', exact: true })).toBeVisible()
})

test('工作区概览在手机宽度保持单列、无横向溢出并可打开全局导航', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await loginAsPreviewOwner(page)

  await expect(
    page.getByRole('heading', { name: '先选择对象，再决定 Agent 如何介入' }),
  ).toBeVisible()
  expect(await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth,
  )).toBe(false)

  const primaryAction = page.getByRole('button', { name: '开始岗位研究' })
  const actionBox = await primaryAction.boundingBox()
  expect(actionBox?.height ?? 0).toBeGreaterThanOrEqual(44)

  const workflowColumns = await page.locator('.workspace-overview__workflow').first().evaluate(
    (element) => getComputedStyle(element).gridTemplateColumns,
  )
  expect(workflowColumns.trim().split(/\s+/)).toHaveLength(1)

  await page.getByRole('button', { name: '打开功能导航' }).click()
  const navigationDialog = page.getByRole('dialog', { name: '全部功能' })
  await expect(navigationDialog).toBeVisible()
  await expect(
    navigationDialog.getByRole('button', { name: /Agent 工作台/ }),
  ).toContainText('预览')
})
