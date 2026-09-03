import { expect, test, type Page } from '@playwright/test'

async function loginAsPreviewOwner(page: Page) {
  await page.goto('/login')
  await page.getByLabel(/^邮箱/).fill('owner@example.com')
  await page.getByLabel(/^密码/).fill('preview-owner-password')
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page).toHaveURL(/\/app(?:[/?#]|$)/)
}

async function openResumeImport(page: Page) {
  await page.getByRole('button', { name: '简历解析', exact: true }).click()
  await expect(page).toHaveURL('/app/parse/import')
  await expect(
    page.getByRole('navigation', { name: '简历解析模块导航' }),
  ).toBeVisible()
}

async function expectNoHorizontalOverflow(page: Page) {
  const widths = await page.evaluate(() => ({
    viewport: window.innerWidth,
    document: document.documentElement.scrollWidth,
  }))
  expect(widths.document).toBeLessThanOrEqual(widths.viewport)
}

type ResumeFilePayload = {
  name: string
  mimeType: string
  buffer: Buffer
}

async function selectResumeFiles(page: Page, files: ResumeFilePayload[]) {
  await page.getByLabel('选择简历文件').setInputFiles(files)
  const selected = page.getByRole('region', { name: '已选文件' })
  for (const file of files) await expect(selected).toContainText(file.name)
}

async function selectResumeFile(page: Page, fileName: string) {
  await selectResumeFiles(page, [{
    name: fileName,
    mimeType: 'text/plain',
    buffer: Buffer.from('熟悉 Python 后端开发，参与 FastAPI 与 Neo4j 项目。'),
  }])
}

async function uploadResumeAndOpenQueue(page: Page, fileName: string) {
  await selectResumeFile(page, fileName)
  // 受理成功后导入页直接切到解析队列，不再停留在导入页等人点「解析队列」。
  await page.getByRole('button', { name: '开始解析（1）' }).click()
  await expect(page).toHaveURL('/app/parse/queue')
  await expect(page.getByRole('grid', { name: '解析队列' })).toContainText(
    fileName,
  )
}

test('简历解析通过真实工作台入口批量上传并轮询到待校对', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await loginAsPreviewOwner(page)
  await openResumeImport(page)

  await expect(page.getByRole('region', { name: '批量导入' })).toBeVisible()
  await expect(page.getByRole('region', { name: '解析设置' })).toBeVisible()
  await expect(page.getByRole('region', { name: '今日概览' })).toBeVisible()
  await expect(page.getByRole('alert')).toHaveCount(0)
  await expectNoHorizontalOverflow(page)

  const fileNames = ['浏览器验收候选人甲.txt', '浏览器验收候选人乙.txt']
  await selectResumeFiles(page, fileNames.map((fileName) => ({
    name: fileName,
    mimeType: 'text/plain',
    buffer: Buffer.from(`熟悉 Python 后端开发：${fileName}`),
  })))
  await page.getByRole('button', { name: '开始解析（2）' }).click()
  await expect(page).toHaveURL('/app/parse/queue')
  const queue = page.getByRole('grid', { name: '解析队列' })
  for (const fileName of fileNames) await expect(queue).toContainText(fileName)
  // 解析成功即直接入库：两份简历都应轮询到「已入库」，并各有一个「查看人才」入口。
  await expect(queue.getByText('已入库', { exact: true })).toHaveCount(
    fileNames.length,
    { timeout: 10_000 },
  )
  await expect(queue.getByRole('button', { name: '查看人才' })).toHaveCount(
    fileNames.length,
  )

  await page.setViewportSize({ width: 1024, height: 768 })
  await expectNoHorizontalOverflow(page)
})

test('简历批量上传逐份受理并在部分拒绝时保留失败文件', async ({ page }) => {
  await loginAsPreviewOwner(page)
  await openResumeImport(page)

  const acceptedFile = '批量受理候选人.txt'
  const rejectedFile = '伪装候选人.pdf'
  await selectResumeFiles(page, [
    {
      name: acceptedFile,
      mimeType: 'text/plain',
      buffer: Buffer.from('熟悉 FastAPI 与 Neo4j。'),
    },
    {
      name: rejectedFile,
      mimeType: 'application/pdf',
      buffer: Buffer.from('这不是 PDF 文件'),
    },
  ])
  await page.getByRole('button', { name: '开始解析（2）' }).click()

  await expect(page).toHaveURL('/app/parse/import')
  await expect(page.getByRole('alert')).toHaveText(
    `上传完成：已受理 1 份，失败 1 份。${rejectedFile}：仅支持 PDF、DOCX、TXT、Markdown 和图片简历`,
  )
  const selected = page.getByRole('region', { name: '已选文件' })
  await expect(selected).not.toContainText(acceptedFile)
  await expect(selected).toContainText(rejectedFile)
  await expect(selected).toContainText('仅支持 PDF、DOCX、TXT、Markdown 和图片简历')
  await expect(page.getByRole('button', { name: '开始解析（0）' })).toBeDisabled()
})

test('解析队列批量删除会调用 Mock API 并刷新列表', async ({ page }) => {
  await loginAsPreviewOwner(page)
  await openResumeImport(page)

  const fileName = '待删除队列简历.txt'
  await uploadResumeAndOpenQueue(page, fileName)
  await page.getByRole('button', { name: `选择 ${fileName}` }).click()
  const batchDelete = page.getByRole('button', { name: '批量删除' })
  await expect(batchDelete).toBeEnabled()
  const deleteResponsePromise = page.waitForResponse((response) => {
    const url = new URL(response.url())
    return response.request().method() === 'DELETE'
      && /^\/api\/v1\/resumes\/resume_/.test(url.pathname)
  })
  await batchDelete.click()
  const deleteResponse = await deleteResponsePromise
  expect(deleteResponse.request().method()).toBe('DELETE')
  expect(new URL(deleteResponse.url()).pathname).toMatch(
    /^\/api\/v1\/resumes\/resume_[^/]+$/,
  )
  expect(deleteResponse.status()).toBe(204)
  await expect(
    page.getByRole('grid', { name: '解析队列' }).getByText(fileName),
  ).toHaveCount(0)
})

// 移动端是「解析成功即入库」的单步流程（MobileExperiencePage），不是三步确认向导：
// 上传受理后直接排队解析，后续修改都走人才详情编辑器。本用例按源码这套流程断言。
test('移动端快速上传直接入库且没有横向溢出', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await loginAsPreviewOwner(page)
  await page.getByRole('button', { name: '打开功能导航' }).click()
  await page.getByRole('button', { name: /^简历解析/ }).click()
  await expect(page).toHaveURL('/app/parse/import')
  await expectNoHorizontalOverflow(page)

  await page.getByRole('button', { name: '移动端快速上传 ›' }).click()
  await expect(page).toHaveURL('/app/parse/mobile')
  await expect(page.getByRole('heading', { name: '快速解析简历' })).toBeVisible()
  await expect(page.getByText('解析成功后直接入库；请到人才详情编辑内容并管理版本。')).toBeVisible()
  await expect(page.getByRole('region', { name: '解析设置' })).toBeVisible()
  await expectNoHorizontalOverflow(page)

  const fileName = '移动端候选人.txt'
  await page.getByLabel('选择一份简历').setInputFiles({
    name: fileName,
    mimeType: 'text/plain',
    buffer: Buffer.from('熟悉 Python 后端开发，参与 FastAPI 与 Neo4j 项目。'),
  })

  // 受理回执必须点名文件并说清它会直接进人才库——单步流程里这是用户唯一的确认信号。
  // 页面上同时存在路由加载态的 status 区域，按文本收窄到受理回执这一条。
  const notice = page.getByRole('status').filter({ hasText: '已受理' })
  await expect(notice).toContainText(`已受理 ${fileName}`, { timeout: 10_000 })
  await expect(notice).toContainText('解析成功后会直接进入人才库')
  await expect(page.getByText(fileName)).toBeVisible()
  await expectNoHorizontalOverflow(page)
})
