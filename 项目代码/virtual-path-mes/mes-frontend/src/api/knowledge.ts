/**
 * 知识库管理 API（mes-ai-service）
 *
 * 路径约定与 agent.ts / vision.ts 一致：KB_BASE_URL 是相对路径 /kb
 * 开发环境：axios baseURL 为空 → /kb/** 由 vite 代理转发到 AI 服务；
 * 生产环境：baseURL=/api → /api/kb/**，经网关 RewritePath 转发到 /api/v1/kb/**。
 * 网关会去掉 /kb 前缀，不允许在这里写 /api/v1。
 */
import request from './index'

const KB_BASE_URL = '/kb'

export interface KnowledgeDocument {
  id: string
  file_name: string
  title: string
  category: string
  file_ext: string
  file_size: number
  char_count: number
  chunk_count: number
  vector_state: 'ready' | 'pending' | 'failed' | string
  summary: string
  uploaded_by: string
  create_time: string
  upload_time: string
}

export interface KnowledgeListResult {
  total: number
  documents: KnowledgeDocument[]
  stats: {
    total?: number
    total_size?: number
    total_chunks?: number
    categories?: string[]
  }
}

export interface VectorStatus {
  available: boolean
  mode: 'server' | 'lite' | 'disabled' | string
  uri: string
  collection: string
  dimension: number
  rows: number
  error: string | null
  embedding_provider: string
}

export interface SearchHit {
  id: string
  title: string
  category: string
  content: string
  score: number
  source: string
}

/** 已上传文档列表 */
export async function listKnowledgeDocuments(keyword = ''): Promise<KnowledgeListResult> {
  const res = await request.get(`${KB_BASE_URL}/documents`, { params: { keyword } })
  return {
    total: res.total || 0,
    documents: res.documents || [],
    stats: res.stats || {},
  }
}

/** 上传文档（multipart），上传大文件放宽超时 */
export async function uploadKnowledgeDocument(
  file: File,
  options: { category?: string; title?: string; uploadedBy?: string } = {},
): Promise<{ message: string; document: KnowledgeDocument }> {
  const form = new FormData()
  form.append('file', file)
  form.append('category', options.category || '通用文档')
  form.append('title', options.title || '')
  form.append('uploaded_by', options.uploadedBy || 'default')
  const res = await request.post(`${KB_BASE_URL}/documents`, form, {
    timeout: 120000,
    headers: { 'Content-Type': 'multipart/form-data' },
  })
  return { message: res.message || '上传成功', document: res.document }
}

/** 删除文档（含向量清理） */
export async function deleteKnowledgeDocument(id: string) {
  await request.delete(`${KB_BASE_URL}/documents/${id}`)
}

/** 向量库运行状态 */
export async function getVectorStatus(): Promise<VectorStatus> {
  return request.get(`${KB_BASE_URL}/status`)
}

/** 知识库检索（Milvus + TF-IDF 融合） */
export async function searchKnowledge(query: string, topK = 3): Promise<{ results: SearchHit[]; retriever: string }> {
  const res = await request.post(`${KB_BASE_URL}/search`, null, { params: { query, top_k: topK } })
  return { results: res.results || [], retriever: res.retriever || 'tfidf' }
}
