/**
 * Agent 流式接口 — 原生 fetch + SSE 解析
 *
 * 为什么不用 axios：全局实例的响应拦截器会把响应体当 {code,message,data} 解包，
 * 而 text/event-stream 是连续字节流，必须逐块读。
 */
import { getToken } from '@/utils/auth'
import type { AgentResponse } from './agent'

const AI_BASE_URL = import.meta.env.VITE_AI_SERVICE_URL || '/ai'

export type AgentStreamEvent =
  | 'agent_start'
  | 'supervisor'
  | 'dispatch'
  | 'agent_step'
  | 'tool_call'
  | 'tool_result'
  | 'agent_result'
  | 'need_confirm'
  | 'report'
  | 'done'
  | 'error'

export interface AgentStreamPayload {
  ts?: number
  agent?: string
  index?: number
  tool?: string
  args?: Record<string, any>
  result?: Record<string, any>
  success?: boolean
  content?: string
  message?: string
  code?: string
  [key: string]: any
}

export interface StreamHandlers {
  /** 任意事件都会回调（用于调试 / 过程展示） */
  onEvent?: (event: AgentStreamEvent, payload: AgentStreamPayload) => void
  /** 最终结果（与 /run 同构），流结束时只触发一次 */
  onDone?: (result: AgentResponse) => void
  /** 服务端错误帧 */
  onError?: (message: string, code?: string) => void
}

export const AGENT_STREAM_ENABLED = import.meta.env.VITE_AGENT_STREAM === 'true'

export async function streamAgent(
  message: string,
  history: { role: string; content: string }[],
  context: any,
  sessionId: string | null,
  handlers: StreamHandlers = {},
  signal?: AbortSignal,
): Promise<AgentResponse | null> {
  const token = getToken()
  const response = await fetch(`${AI_BASE_URL}/api/v1/agent/stream`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({
      message,
      history: history || [],
      context: context || null,
      session_id: sessionId || null,
    }),
    signal,
  })

  if (!response.ok) {
    const text = await response.text().catch(() => '')
    throw new Error(`流式接口不可用 (HTTP ${response.status})${text ? `: ${text.slice(0, 200)}` : ''}`)
  }
  if (!response.body) throw new Error('当前浏览器不支持流式响应')

  const reader = response.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''
  let done: AgentResponse | null = null

  const dispatch = (block: string) => {
    let event = ''
    const dataLines: string[] = []
    for (const rawLine of block.split(/\r?\n/)) {
      const line = rawLine.trim()
      if (!line || line.startsWith(':')) continue
      if (line.startsWith('event:')) event = line.slice(6).trim()
      else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim())
    }
    if (!event || dataLines.length === 0) return

    let payload: AgentStreamPayload = {}
    try {
      payload = JSON.parse(dataLines.join('\n'))
    } catch {
      return
    }
    handlers.onEvent?.(event as AgentStreamEvent, payload)

    if (event === 'done') {
      done = payload as unknown as AgentResponse
      handlers.onDone?.(done)
    } else if (event === 'error') {
      handlers.onError?.(payload.message || '执行失败', payload.code)
    }
  }

  try {
    for (;;) {
      const { value, done: finished } = await reader.read()
      if (finished) break
      buffer += decoder.decode(value, { stream: true })
      let idx = buffer.indexOf('\n\n')
      while (idx !== -1) {
        dispatch(buffer.slice(0, idx))
        buffer = buffer.slice(idx + 2)
        idx = buffer.indexOf('\n\n')
      }
    }
    if (buffer.trim()) dispatch(buffer)
  } finally {
    reader.releaseLock?.()
  }

  return done
}
