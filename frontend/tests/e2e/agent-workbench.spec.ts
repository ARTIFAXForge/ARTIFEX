import { expect, test, type Page, type Request } from '@playwright/test'

type CapturedRunRequest = {
  idempotencyKey: string
  path: string
  body: Record<string, unknown>
}

async function loginAsPreviewOwner(page: Page) {
  await page.goto('/login')
  await page.getByLabel(/^邮箱/).fill('owner@example.com')
  await page.getByLabel(/^密码/).fill('preview-owner-password')
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page).toHaveURL(/\/app(?:[/?#]|$)/)
}

function isRunCreation(request: Request): boolean {
  return (
    request.method() === 'POST'
    && /\/agent\/sessions\/[^/]+\/runs$/.test(new URL(request.url()).pathname)
  )
}

function isSessionCreation(request: Request): boolean {
  return (
    request.method() === 'POST'
    && /\/agent\/sessions$/.test(new URL(request.url()).pathname)
  )
}

async function answerPreviewQuestions(page: Page) {
  const questionCard = page.getByRole('group', { name: 'Agent 追问' })
  await expect(questionCard).toBeVisible()

  await questionCard.getByRole('radio', {
    name: '仅当前岗位',
    exact: true,
  }).click()
  await questionCard.getByRole('button', { name: '下一题' }).click()
  await questionCard.getByLabel('写下你的回答').fill('0.80')
  await questionCard.getByRole('button', { name: '提交回答' }).click()
}

async function approvePreviewAction(page: Page) {
  const approval = page.getByRole('group', { name: '等待人工审批' })
  await expect(approval).toBeVisible()
  await approval.getByRole('button', { name: '批准执行' }).click()
  await expect(page.locator('.dsh-conv__runpill')).toContainText('已完成')
}

async function chooseSettingsOption(
  page: Page,
  label: string,
  optionName: string,
) {
  await page.getByLabel(label).click()
  await page.getByRole('menuitemradio', { name: optionName }).click()
}

test('Agent 工作台持久化模型配置、恢复人工介入并在同一会话续聊', async ({
  page,
}) => {
  const runRequests: CapturedRunRequest[] = []
  const sessionRequests: Record<string, unknown>[] = []
  page.on('request', (request) => {
    if (isRunCreation(request)) {
      runRequests.push({
        idempotencyKey: request.headers()['idempotency-key'] ?? '',
        path: new URL(request.url()).pathname,
        body: request.postDataJSON() as Record<string, unknown>,
      })
    } else if (isSessionCreation(request)) {
      sessionRequests.push(request.postDataJSON() as Record<string, unknown>)
    }
  })

  await loginAsPreviewOwner(page)
  await page.goto('/app/agent')
  await expect(page.getByLabel('指令输入')).toBeEnabled()

  const sidebar = page.locator('.dsh-sidebar')
  await sidebar.getByRole('button', { name: 'Agent 设置', exact: true }).click()
  let settings = page.getByRole('dialog', { name: 'Agent 设置' })
  await expect(settings).toBeVisible()
  await settings.getByRole('button', { name: '模型' }).click()
  await chooseSettingsOption(page, 'Agent 模型', 'Preview Agent Fast')
  await chooseSettingsOption(page, '默认推理档位', '低')
  await settings.getByRole('button', { name: '保存配置' }).click()
  await expect(settings.getByRole('status')).toHaveText(
    '本次新会话配置将在发送第一条消息时保存。',
  )
  await settings.getByRole('button', { name: '关闭 Agent 设置' }).click()

  const repeatedPrompt = 'E2E 同会话续聊验收：生成岗位能力预览摘要'
  await page.getByLabel('指令输入').fill(repeatedPrompt)
  await page.getByRole('button', { name: '发送' }).click()

  await expect.poll(() => sessionRequests.length).toBe(1)
  expect(sessionRequests[0]?.configuration).toMatchObject({
    model: 'preview-agent-fast',
    reasoning_effort: 'low',
    permission_mode: 'ask_me',
    approval_policy: 'always_ask',
  })
  await expect.poll(() => runRequests.length).toBe(1)
  expect(runRequests[0]?.body).toMatchObject({
    user_message: repeatedPrompt,
    model: 'preview-agent-fast',
    reasoning_effort: 'low',
  })

  await expect(page.getByRole('group', { name: 'Agent 追问' })).toBeVisible()
  const firstRunUrl = page.url()
  expect(new URL(firstRunUrl).pathname).toMatch(/^\/app\/agent\/runs\/[^/]+$/)

  // Run 深链刷新后，题面和 Session 配置都必须从服务端恢复。
  await page.reload()
  await expect(page).toHaveURL(firstRunUrl)
  await expect(page.getByRole('group', { name: 'Agent 追问' })).toBeVisible()
  await page.locator('.dsh-sidebar').getByRole('button', {
    name: 'Agent 设置',
    exact: true,
  }).click()
  settings = page.getByRole('dialog', { name: 'Agent 设置' })
  await settings.getByRole('button', { name: '模型' }).click()
  await expect(settings.getByLabel('Agent 模型')).toContainText('Preview Agent Fast')
  await expect(settings.getByLabel('默认推理档位')).toContainText('低')
  await expect(settings.getByLabel('Agent 模型')).toBeDisabled()
  await expect(settings.getByLabel('默认推理档位')).toBeDisabled()
  await settings.getByRole('button', { name: '关闭 Agent 设置' }).click()

  await answerPreviewQuestions(page)
  await expect(page.getByRole('group', { name: '等待人工审批' })).toBeVisible()

  // 审批同样必须能从刷新后的 Run 深链恢复，而不是依赖内存中的 Action。
  await page.reload()
  await expect(page).toHaveURL(firstRunUrl)
  await expect(page.getByRole('group', { name: '等待人工审批' })).toBeVisible()
  await approvePreviewAction(page)

  await page.getByLabel('指令输入').fill(repeatedPrompt)
  await page.getByRole('button', { name: '发送' }).click()
  await expect.poll(() => runRequests.length).toBe(2)

  expect(runRequests[0]?.path).toBe(runRequests[1]?.path)
  expect(runRequests[0]?.idempotencyKey).not.toBe('')
  expect(runRequests[1]?.idempotencyKey).not.toBe('')
  expect(runRequests[1]?.idempotencyKey).not.toBe(runRequests[0]?.idempotencyKey)
  expect(runRequests[1]?.body).toMatchObject({
    user_message: repeatedPrompt,
    model: 'preview-agent-fast',
    reasoning_effort: 'low',
  })
  await expect(page).not.toHaveURL(firstRunUrl)

  // 收尾第二轮，避免给同一个 Session 留下仍在运行的 Run。
  await answerPreviewQuestions(page)
  await approvePreviewAction(page)
})
