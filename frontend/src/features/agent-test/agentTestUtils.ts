export type AgentQuestionOption = {
  label: string
  description?: string
}

export type AgentInputQuestion = {
  questionId: string
  prompt: string
  options: AgentQuestionOption[]
}

export function buildAgentWebSocketUrl(
  apiBaseUrl: string,
  origin: string,
  workspaceId: string,
  afterSequence: number,
): string {
  const base = new URL(apiBaseUrl || '/api/v1', origin)
  const protocol = base.protocol === 'https:' ? 'wss:' : 'ws:'
  const pathname = `${base.pathname.replace(/\/+$/, '')}/agent/events`
  const url = new URL(pathname, base.origin)
  url.protocol = protocol
  url.searchParams.set('workspace_id', workspaceId)
  url.searchParams.set('after_sequence', String(Math.max(0, afterSequence)))
  return url.toString()
}

export function readInputQuestions(
  content: Record<string, unknown> | null | undefined,
): AgentInputQuestion[] {
  const rawQuestions = content?.questions
  if (!Array.isArray(rawQuestions)) return []

  return rawQuestions.flatMap((rawQuestion, index) => {
    if (!rawQuestion || typeof rawQuestion !== 'object') return []
    const question = rawQuestion as Record<string, unknown>
    const questionId = String(
      question.question_id ?? question.id ?? `question_${index + 1}`,
    ).trim()
    const prompt = String(
      question.prompt ?? question.question ?? question.label ?? questionId,
    ).trim()
    if (!questionId || !prompt) return []

    const rawOptions = Array.isArray(question.options) ? question.options : []
    const options = rawOptions.flatMap((rawOption) => {
      if (typeof rawOption === 'string') {
        return [{ label: rawOption }]
      }
      if (!rawOption || typeof rawOption !== 'object') return []
      const option = rawOption as Record<string, unknown>
      const label = String(option.label ?? option.value ?? '').trim()
      if (!label) return []
      return [
        {
          label,
          description:
            typeof option.description === 'string'
              ? option.description
              : undefined,
        },
      ]
    })

    return [{ questionId, prompt, options }]
  })
}

export function formatJson(value: unknown): string {
  try {
    return JSON.stringify(value, null, 2) ?? String(value)
  } catch {
    return String(value)
  }
}

export function createAgentId(prefix: string): string {
  const uuid =
    typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(36).slice(2)}`
  return `${prefix}_${uuid.replaceAll('-', '').slice(0, 20)}`
}
