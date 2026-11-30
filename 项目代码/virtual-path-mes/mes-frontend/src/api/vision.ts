/**
 * 视觉缺陷检测服务 API（mes-vision-service，PatchCore）
 *
 * 路径拼接约定与 agent.ts 一致：VISION_BASE_URL 是相对路径 /vision，
 * 与 axios baseURL(/api) 拼成 /api/vision/**，经网关 StripPrefix=2 转发到服务
 * 的 /api/v1/vision/**。禁止写 /api/vision（会双重前缀）。
 */
import request from './index'

const VISION_BASE_URL = import.meta.env.VITE_VISION_SERVICE_URL || '/vision'

export type ModelStatus = 'draft' | 'training' | 'ready' | 'failed'

export interface VisionModel {
  model_id: string
  name: string
  backbone: string
  status: ModelStatus
  sample_count: number
  created_at: string
  trained_at: string | null
  model_version: string | null
  input_size: number[]
  image_threshold: number | null
  pixel_threshold: number | null
  image_min: number | null
  image_max: number | null
  description: string | null
  error: string | null
}

export interface CreateModelPayload {
  model_id: string
  name: string
  backbone?: string
  description?: string
}

export interface SampleInfo {
  name: string
  size_bytes: number
  uploaded_at: string | null
}

export interface UploadSamplesResult {
  model_id: string
  accepted: string[]
  rejected: { name: string; reason: string }[]
  sample_count: number
}

export interface TrainStatus {
  model_id: string
  status: ModelStatus
  sample_count: number
  trained_at: string | null
  error: string | null
  log_tail: string[]
}

export interface PredictResult {
  model_id: string
  model_version: string | null
  pred_score: number
  raw_score: number
  threshold: number
  sensitivity: number
  is_anomaly: boolean
  defect_area_ratio: number
  latency_ms: number
  image_width: number
  image_height: number
  overlay_png_base64?: string | null
  heatmap_png_base64?: string | null
  mask_png_base64?: string | null
}

/** 模型列表 */
export async function listModels(): Promise<VisionModel[]> {
  const res = await request.get(`${VISION_BASE_URL}/api/v1/vision/models`)
  return res.models || []
}

/** 模型详情 */
export async function getModel(modelId: string): Promise<VisionModel> {
  return request.get(`${VISION_BASE_URL}/api/v1/vision/models/${encodeURIComponent(modelId)}`)
}

/** 新建模型 */
export async function createModel(payload: CreateModelPayload): Promise<VisionModel> {
  return request.post(`${VISION_BASE_URL}/api/v1/vision/models`, payload)
}

/** 删除模型（训练中会被拒绝，409） */
export async function deleteModel(modelId: string): Promise<void> {
  await request.delete(`${VISION_BASE_URL}/api/v1/vision/models/${encodeURIComponent(modelId)}`)
}

/** 样本列表 */
export async function listSamples(modelId: string): Promise<SampleInfo[]> {
  const res = await request.get(`${VISION_BASE_URL}/api/v1/vision/models/${encodeURIComponent(modelId)}/samples`)
  return res.samples || []
}

/** 批量上传正常样本 */
export async function uploadSamples(modelId: string, files: File[]): Promise<UploadSamplesResult> {
  const form = new FormData()
  files.forEach(file => form.append('files', file))
  return request.post(
    `${VISION_BASE_URL}/api/v1/vision/models/${encodeURIComponent(modelId)}/samples`,
    form,
    { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 120000 },
  )
}

/** 删除单张样本 */
export async function deleteSample(modelId: string, name: string): Promise<void> {
  await request.delete(
    `${VISION_BASE_URL}/api/v1/vision/models/${encodeURIComponent(modelId)}/samples/${encodeURIComponent(name)}`,
  )
}

/** 启动训练（异步，返回 202） */
export async function trainModel(modelId: string): Promise<{ model_id: string; status: string; message: string }> {
  return request.post(`${VISION_BASE_URL}/api/v1/vision/models/${encodeURIComponent(modelId)}/train`)
}

/** 查询训练状态 + 日志尾部 */
export async function getTrainStatus(modelId: string): Promise<TrainStatus> {
  return request.get(`${VISION_BASE_URL}/api/v1/vision/models/${encodeURIComponent(modelId)}/train`)
}

/** 单图缺陷检测 */
export async function predict(
  modelId: string,
  file: File,
  sensitivity = 0.5,
  returnImages = true,
): Promise<PredictResult> {
  const form = new FormData()
  form.append('file', file)
  form.append('model_id', modelId)
  form.append('sensitivity', String(sensitivity))
  form.append('return_images', String(returnImages))
  return request.post(`${VISION_BASE_URL}/api/v1/vision/predict`, form, {
    headers: { 'Content-Type': 'multipart/form-data' },
    // 首次推理要加载 ckpt + 预热 torch，冷启动可达 10s+
    timeout: 60000,
  })
}

/** 样本缩略图（返回 blob object URL；接口需要 JWT，<img src> 无法自带鉴权头） */
export async function fetchSampleThumbnail(modelId: string, name: string, size = 160): Promise<string> {
  const blob = await request.get(
    `${VISION_BASE_URL}/api/v1/vision/models/${encodeURIComponent(modelId)}/samples/${encodeURIComponent(name)}/thumbnail`,
    { params: { size }, responseType: 'blob' },
  )
  return URL.createObjectURL(blob as unknown as Blob)
}
