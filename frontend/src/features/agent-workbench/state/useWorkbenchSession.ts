import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ApiRequestError } from '../../../api/client'
import {
  createAgentRun,
  createAgentSession,
  listAgentSessionMessages,
} from '../../agent/api'
import {
  createIdempotencyKey,
  isAgentRunTerminal,
  mergeAgentMessages,
  validateAgentSubmission,
} from '../../agent/agentLogic'
import { useAgentRun } from '../../agent/useAgentRun'
import type {
  AgentMessage,
  AgentReasoningEffort,
  AgentSessionSummary,
} from '../../agent/types'

/** 恢复整段转录时的页数护栏，防服务端一直不清 `has_more`。 */
const maxTranscriptPages = 50
const pageLimit = 200

export type SendOptions = {
  /** 显式推理档位；`''`/缺省表示交给服务端的模型 profile。 */
  reasoningEffort?: AgentReasoningEffort | ''
}

export type UseWorkbenchSessionOptions = {
  workflowName: string
  workflowVersion: string
  workspaceId?: string | null
  initialRunId?: string | null
}

/**
 * 会话级控制器。
 *
 * `useAgentRun` 拥有**一个可见 Run**：WebSocket、事件恢复、审批竞态守卫、
 * 追问回执都在它那里，这一层一行都不重写——那些守卫是上一轮审计逐条修出来的。
 *
 * 这一层补的是它按设计不做的两件事：
 *
 *   1. **同 Session 续聊**。后端的创建接口本来就是 session 作用域的
 *      （`POST /agent/sessions/{id}/runs`），消息列表也是跨 Run 的整段记录；
 *      缺的只是前端把「上一次运行结束后再发一句」接到同一个 session 上。
 *      所以发送走这里：已有 session 就在它下面开新 Run，没有才建 session。
 *   2. **整段转录**。`useAgentRun.messages` 按可见 Run 过滤（它要回答的是
 *      「这次运行说了什么」）；对话页要的是整个会话，所以这里另取一份跨 Run 的
 *      记录，并把 Run 的实时消息并上去。
 *
 * 另外 `useAgentRun.submit` 不接受 `reasoning_effort`，而模型档位是这一页的
 * 一个真实控件，也是走这条路的原因之一。
 */
export function useWorkbenchSession({
  workflowName,
  workflowVersion,
  workspaceId,
  initialRunId = null,
}: UseWorkbenchSessionOptions) {
  const agent = useAgentRun({
    workflowName,
    workflowVersion,
    workspaceId,
    initialRunId,
  })

  // 「正在看哪个会话」：可见 Run 的会话永远优先——深链恢复、从侧栏选中、以及
  // 自己发起的运行最终都经过它。派生而不是同步一份 state，就不会出现「转录属于
  // A、运行属于 B」的中间帧。
  const [chosenSessionId, setChosenSessionId] = useState<string | null>(null)
  const sessionId = agent.run?.session_id ?? chosenSessionId

  const [fetched, setFetched] = useState<AgentMessage[]>([])
  const [isSending, setIsSending] = useState(false)
  const [sendError, setSendError] = useState<string | null>(null)
  const [isLoadingTranscript, setIsLoadingTranscript] = useState(false)

  const cursor = useRef(0)
  /** 游标属于哪一个会话。换会话必须把它清零，否则新会话会从旧游标开始读。 */
  const loadedSession = useRef<string | null>(null)
  const mounted = useRef(true)
  const sending = useRef(false)
  const requestKeys = useRef(new Map<string, string>())
  const loadController = useRef<AbortController | null>(null)

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      loadController.current?.abort()
    }
  }, [])

  const loadTranscript = useCallback(
    async (targetSessionId: string, fromCursor: number) => {
      loadController.current?.abort()
      const controller = new AbortController()
      loadController.current = controller
      if (fromCursor === 0) setIsLoadingTranscript(true)
      try {
        const collected: AgentMessage[] = []
        let next = fromCursor
        for (let page = 0; page < maxTranscriptPages; page += 1) {
          const result = await listAgentSessionMessages(targetSessionId, {
            afterSequence: next,
            limit: pageLimit,
            signal: controller.signal,
          })
          collected.push(...result.items)
          next = Math.max(next, result.next_after_sequence)
          if (!result.has_more) break
        }
        if (!mounted.current || controller.signal.aborted) return
        cursor.current = next
        setFetched((current) =>
          fromCursor === 0 ? collected : mergeAgentMessages(current, collected),
        )
      } catch (caught) {
        if (controller.signal.aborted || !mounted.current) return
        // 读失败不清空已经在屏幕上的内容：实时通道还在送新消息。
        // 只有「会话不存在」才是真的该清空。
        if (caught instanceof ApiRequestError && caught.status === 404) {
          setFetched([])
        }
      } finally {
        if (mounted.current && !controller.signal.aborted) {
          setIsLoadingTranscript(false)
        }
      }
    },
    [],
  )

  // 换会话：整段重读。运行状态每到一个边界也补一次尾巴——这是**游标增量**读，
  // 不是轮询：实时消息仍然从 WebSocket 来，这里只负责补上属于本会话、却不属于
  // 可见 Run 的那些（例如上一次运行的收尾消息）。
  //
  // 会话身份的变化不止来自侧栏点击：深链恢复、以及切到另一个会话的 Run，都会
  // 在这里被看到。所以「是不是换会话了」由这条 effect 自己判定并清游标，
  // 而不是指望每个调用点都记得清——漏掉一处的症状是新会话前 N 条消息不见了。
  const runStatus = agent.run?.status ?? null
  useEffect(() => {
    if (sessionId === null) {
      loadedSession.current = null
      cursor.current = 0
      return
    }
    if (loadedSession.current !== sessionId) {
      loadedSession.current = sessionId
      cursor.current = 0
    }
    void loadTranscript(sessionId, cursor.current)
  }, [loadTranscript, runStatus, sessionId])

  // 换会话时先把上一段转录的残留挡在渲染之外，等新的读回来再显示。
  // 用派生而不是在 effect 里清空 state：后者是同步 setState，会引出级联渲染。
  const fetchedForSession = useMemo(
    () =>
      sessionId === null
        ? []
        : fetched.filter((message) => message.session_id === sessionId),
    [fetched, sessionId],
  )

  // 整段转录 = HTTP 读回来的 + 可见 Run 的实时消息。merge 按 message_id 去重
  // 并按 sequence 排序，所以两边重叠是无害的。
  const transcript = useMemo(
    () => mergeAgentMessages(fetchedForSession, agent.messages),
    [agent.messages, fetchedForSession],
  )

  const live = agent.run !== null && !isAgentRunTerminal(agent.run.status)

  /**
   * 发一句话。
   *
   * 已有会话就在它下面开新 Run（同 Session 续聊），没有才建会话。
   * 幂等键按「会话 + 工作流 + 档位 + 正文」记住：重试同一次提交会命中同一个
   * Run，而不是开出第二个。
   */
  const send = useCallback(
    async (text: string, options: SendOptions = {}) => {
      if (sending.current) return null
      if (live) {
        setSendError('当前任务还在运行。等它结束或先停止，再发下一条。')
        return null
      }
      const validated = validateAgentSubmission(text)
      if (!validated.ok) {
        setSendError(
          validated.errors.userMessage ?? validated.errors.purpose ?? null,
        )
        return null
      }

      sending.current = true
      setIsSending(true)
      setSendError(null)
      try {
        const targetSessionId =
          sessionId ??
          (
            await createAgentSession({
              title: validated.value.purpose.slice(0, 60),
            })
          ).session_id
        if (!mounted.current) return null
        if (targetSessionId !== sessionId) setChosenSessionId(targetSessionId)

        const effort =
          options.reasoningEffort !== undefined && options.reasoningEffort !== ''
            ? options.reasoningEffort
            : undefined
        const signature = [
          targetSessionId,
          workflowName,
          workflowVersion,
          effort ?? '',
          validated.value.userMessage,
        ].join('|')
        let key = requestKeys.current.get(signature)
        if (key === undefined) {
          key = createIdempotencyKey('run')
          requestKeys.current.set(signature, key)
        }

        const created = await createAgentRun(
          targetSessionId,
          {
            workflow_name: workflowName,
            workflow_version: workflowVersion,
            purpose: validated.value.purpose,
            user_message: validated.value.userMessage,
            ...(effort ? { reasoning_effort: effort } : {}),
          },
          key,
        )
        if (!mounted.current) return null
        // 交给 useAgentRun 接管这个 Run：事件恢复、审批、追问都在它那边。
        await agent.restoreRun(created.run_id)
        return created
      } catch (caught) {
        if (mounted.current) setSendError(describeSendError(caught))
        return null
      } finally {
        sending.current = false
        if (mounted.current) setIsSending(false)
      }
    },
    [agent, live, sessionId, workflowName, workflowVersion],
  )

  /** 打开侧栏里的一条会话。没有运行过的会话也能打开，转录会是空的。 */
  const openSession = useCallback(
    async (session: AgentSessionSummary) => {
      if (live) {
        setSendError('当前任务还在运行。等它结束或先停止，再切换对话。')
        return false
      }
      setSendError(null)
      setChosenSessionId(session.session_id)
      const target = session.latest_run?.run_id
      if (target === undefined) {
        agent.startNewSession()
        return true
      }
      return agent.restoreRun(target)
    },
    [agent, live],
  )

  /** 开一段新对话。非终态的运行不允许被这样丢下——先取消或等它结束。 */
  const startNewSession = useCallback(() => {
    if (!agent.startNewSession()) return false
    setChosenSessionId(null)
    setSendError(null)
    return true
  }, [agent])

  return {
    agent,
    sessionId,
    transcript,
    isLoadingTranscript,
    isSending,
    sendError,
    dismissSendError: useCallback(() => setSendError(null), []),
    live,
    send,
    openSession,
    startNewSession,
  }
}

function describeSendError(error: unknown): string {
  if (error instanceof ApiRequestError) {
    if (error.status === 403) return '当前角色没有 Agent 运行权限。'
    if (error.status === 429) {
      const wait = error.retryAfterSeconds
      return wait ? `请求过于频繁，请 ${wait} 秒后重试。` : '请求过于频繁，请稍后重试。'
    }
    if (error.status === 503) return 'Agent 运行时暂不接受新任务，请稍后重试。'
    if (error.status >= 500) return `后端暂时不可用（${error.status}）。`
    return error.message
  }
  if (error instanceof TypeError) return '任务服务暂不可用，请稍后重试。'
  return error instanceof Error ? error.message : '发送失败'
}
