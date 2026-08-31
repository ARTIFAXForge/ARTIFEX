import { expect, test, type Page } from '@playwright/test'

async function loginAsPreviewOwner(page: Page) {
  await page.goto('/login')
  await page.getByLabel(/^邮箱/).fill('owner@example.com')
  await page.getByLabel(/^密码/).fill('preview-owner-password')
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page).toHaveURL(/\/app(?:[/?#]|$)/)
}

test('工作区概览展示可交互运行状态、领域增长和用户可读信息', async ({ page }) => {
  await loginAsPreviewOwner(page)

  await expect(page.getByRole('heading', { name: '工作区概览' })).toBeVisible()
  await expect(page.getByRole('heading', { name: '运行概况' })).toBeVisible()
  await expect(page.getByRole('heading', { name: '数据流动' })).toBeVisible()
  await expect(page.getByRole('heading', { name: '数据质量' })).toBeVisible()
  await expect(page.getByRole('heading', { name: '岗位洞察' })).toBeVisible()

  const availability = page.getByRole('region', { name: '采集服务可用度' })
  await expect(availability.getByText('每格 4 小时')).toBeVisible()
  await expect(
    availability.getByRole('button', { name: '查看更早时段' }),
  ).toHaveCount(0)
  await expect(
    availability.locator('.insight-board__availability-strip > li'),
  ).toHaveCount(42)
  const availabilityStrip = availability.locator(
    '.insight-board__availability-strip',
  )
  await expect.poll(
    () => availabilityStrip.evaluate((element) => element.scrollLeft),
  ).toBeGreaterThan(0)
  const latestScrollPosition = await availabilityStrip.evaluate(
    (element) => element.scrollLeft,
  )
  const stripBounds = await availabilityStrip.boundingBox()
  expect(stripBounds).not.toBeNull()
  await page.mouse.move(
    (stripBounds?.x ?? 0) + (stripBounds?.width ?? 0) * 0.1,
    (stripBounds?.y ?? 0) + (stripBounds?.height ?? 0) / 2,
  )
  await expect(availabilityStrip).toHaveClass(/is-edge-scrolling-left/)
  await expect.poll(
    () => availabilityStrip.evaluate((element) => element.scrollLeft),
  ).toBeLessThan(latestScrollPosition)

  await page.setViewportSize({ width: 2048, height: 1000 })
  await expect.poll(
    () => availabilityStrip.evaluate(
      (element) => element.scrollWidth <= element.clientWidth + 1,
    ),
  ).toBe(true)
  await expect.poll(
    () => availabilityStrip.evaluate((element) => {
      const lastBucket = element.lastElementChild as HTMLElement | null
      return lastBucket
        ? Math.abs(
            element.getBoundingClientRect().right -
              lastBucket.getBoundingClientRect().right,
          )
        : Number.POSITIVE_INFINITY
    }),
  ).toBeLessThanOrEqual(2)

  const sourceStatus = page.getByRole('region', { name: '数据源状态' })
  await expect(sourceStatus.getByText('抓取页数')).toBeVisible()
  await expect(sourceStatus.getByText('发现条目')).toBeVisible()
  await expect(sourceStatus.getByText('新增岗位')).toBeVisible()

  const growth = page.getByRole('region', { name: '领域增长' })
  await expect(growth.getByRole('button', { name: /软件工程/ })).toBeVisible()

  const board = page.locator('.insight-board')
  await expect(board.getByText('核心评测')).toHaveCount(0)
  await expect(board.getByText('待关注事项')).toHaveCount(0)
  await expect(board.getByText(/已评估|越高越好|越低越好/)).toHaveCount(0)
  const qualitySummary = board.locator('.insight-board__summary-item').filter({
    hasText: '岗位质量',
  })
  await expect(qualitySummary.getByText('平均', { exact: true })).toBeVisible()

  const rail = page.getByRole('complementary', { name: '工作区主导航' })
  await expect(rail.getByRole('button', { name: 'Agent 工作台' })).toBeVisible()

  await page.getByRole('button', { name: /开始新任务/ }).click()
  await expect(page).toHaveURL('/app/agent')

  await page.getByRole('button', { name: '返回 ARTIFEX 工作区' }).click()
  await expect(page).toHaveURL('/app')
  await page.getByRole('complementary', { name: '工作区主导航' })
    .getByRole('button', { name: '岗位库', exact: true })
    .click()
  await expect(page).toHaveURL('/app/resources/jobs')
  await expect(page.getByRole('heading', { name: '岗位库', exact: true })).toBeVisible()
})

test('工作区概览在手机宽度保持单列、无横向溢出并可打开全局导航', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await loginAsPreviewOwner(page)

  await expect(page.getByRole('heading', { name: '工作区概览' })).toBeVisible()
  expect(await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth,
  )).toBe(false)

  const operationColumns = await page.locator('.insight-board__grid--operations').evaluate(
    (element) => getComputedStyle(element).gridTemplateColumns,
  )
  expect(operationColumns.trim().split(/\s+/)).toHaveLength(1)

  const availabilityStrip = page.locator('.insight-board__availability-strip')
  expect(await availabilityStrip.evaluate(
    (element) => element.scrollWidth > element.clientWidth,
  )).toBe(true)
  await expect(
    page.getByRole('button', { name: '查看更早时段' }),
  ).toHaveCount(0)

  await page.getByRole('button', { name: '打开功能导航' }).click()
  const navigationDialog = page.getByRole('dialog', { name: '全部功能' })
  await expect(navigationDialog).toBeVisible()
  await expect(
    navigationDialog.getByRole('button', { name: /Agent 工作台/ }),
  ).toContainText('在固定岗位研究工作流内发起并监督 Agent 运行')
})
