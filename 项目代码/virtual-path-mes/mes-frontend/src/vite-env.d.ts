/// <reference types="vite/client" />

declare module '*.vue' {
  import type { DefineComponent } from 'vue'
  const component: DefineComponent<Record<string, never>, Record<string, never>, any>
  export default component
}

interface ImportMetaEnv {
  readonly VITE_API_BASE_URL: string
  readonly VITE_AI_SERVICE_URL: string
  readonly VITE_WS_URL: string
  /** 'true' 时 AI 助手走 SSE 流式接口，否则走 /agent/run */
  readonly VITE_AGENT_STREAM?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}