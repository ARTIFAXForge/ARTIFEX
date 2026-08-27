import { expect, test, type Page } from '@playwright/test'

async function loginAsPreviewOwner(page: Page) {
  await page.goto('/login')
  await page.getByLabel(/^邮箱/).fill('owner@example.com')
  await page.getByLabel(/^密码/).fill('preview-owner-password')
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page).toHaveURL(/\/app(?:[/?#]|$)/)
}

async function createManualMatch(page: Page) {
  await page.goto('/app/analysis/matches')
  await expect(page.getByRole('heading', { name: '人岗匹配' })).toBeVisible()
  await page.getByRole('button', { name: '新建匹配' }).click()
  await expect(page.getByRole('heading', { name: '创建人岗匹配' })).toBeVisible()

  await page.getByRole('button', { name: '手动技能' }).click()
  await page.getByLabel(/候选人姓名/).fill('本地验收候选人')
  await page.getByLabel('候选技能').fill('Python')
  await page.locator('.cw-job-picker').getByRole('button', { name: /AI 应用工程师/ }).click()
  await expect(page.getByText('面向业务场景设计、开发和集成大模型应用的工程岗位。')).toBeVisible()
  await page.getByRole('button', { name: '创建匹配' }).click()

  await expect(page).toHaveURL(/\/app\/analysis\/matches\/match_preview_/)
  await expect(page.getByRole('heading', { name: 'AI 应用工程师' })).toBeVisible()
  await expect(page.getByRole('tab', { name: '成长方案' })).toBeVisible()
}

async function generateGrowthPlan(page: Page) {
  await page.getByRole('tab', { name: '成长方案' }).click()
  await expect(page).toHaveURL(/\/development\?view=recommendations$/)
  await page.getByRole('button', { name: '生成成长方案' }).click()
  await expect(page).toHaveURL(/\/recommendations\/rec_preview_/)
  await expect(page.getByRole('heading', { name: '针对痛点的成长方案' })).toBeVisible()
}

test('人岗匹配生成痛点、学习内容、实践和验收一体化成长方案', async ({ page }) => {
  await loginAsPreviewOwner(page)
  await createManualMatch(page)
  await generateGrowthPlan(page)

  await expect(page.getByText('为什么这是痛点').first()).toBeVisible()
  await expect(page.getByRole('heading', { name: '应该学什么' }).first()).toBeVisible()
  await expect(page.getByRole('heading', { name: '实践任务' }).first()).toBeVisible()
  await expect(page.getByText('必须产出的交付物').first()).toBeVisible()
  await expect(page.getByRole('heading', { name: '验收标准' }).first()).toBeVisible()
  await expect(page.getByRole('heading', { name: '需要留存的证据' }).first()).toBeVisible()
  await expect(page.getByText('学习路径')).toHaveCount(0)
  await expect(page.getByText(/每周投入|学习周期|预计总投入|第\s*\d+.*周|\d+\s*小时/)).toHaveCount(0)
  await expect(page.getByRole('spinbutton')).toHaveCount(0)

  await page.reload()
  await expect(page.getByRole('heading', { name: '成长方案', exact: true })).toBeVisible()
  await expect(page.getByRole('heading', { name: '针对痛点的成长方案' })).toBeVisible()
})

test('成长方案在窄屏保持单列且没有横向溢出', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await loginAsPreviewOwner(page)
  await createManualMatch(page)
  await generateGrowthPlan(page)

  expect(await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth,
  )).toBe(false)
  const actionContent = page.locator('.growth-action-content').first()
  await expect(actionContent).toBeVisible()
  expect(await actionContent.evaluate(
    (element) => getComputedStyle(element).gridTemplateColumns.split(' ').length,
  )).toBe(1)
  const touchTargets = await page.locator('.growth-workspace .cw-button').evaluateAll(
    (elements) => elements.map((element) => element.getBoundingClientRect().height),
  )
  expect(touchTargets.every((height) => height >= 40)).toBe(true)
})
