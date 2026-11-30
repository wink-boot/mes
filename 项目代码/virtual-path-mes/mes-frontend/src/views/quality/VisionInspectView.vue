<template>
  <div class="page-wrapper">
    <div class="page-header">
      <div class="header-left">
        <div class="page-title">
          <el-icon><Camera /></el-icon>
          <h1>视觉质检</h1>
        </div>
        <p class="page-desc">
          PatchCore 正常样本建档 · 上传图片自动判定 NG/OK · 输出缺陷热力图
        </p>
      </div>
      <div class="header-right">
        <el-button :loading="modelsLoading" @click="loadModels">
          <el-icon><Refresh /></el-icon>
          刷新
        </el-button>
        <el-button type="primary" class="create-btn" @click="openCreate">
          <el-icon><Plus /></el-icon>
          新建模型
        </el-button>
      </div>
    </div>

    <div class="vision-layout">
      <!-- ========== 左侧：模型与样本 ========== -->
      <div class="panel panel-left">
        <div class="panel-head">
          <span class="panel-title">检测模型</span>
          <el-tag v-if="currentModel" :type="statusTagType(currentModel.status)" size="small">
            {{ statusLabel(currentModel.status) }}
          </el-tag>
        </div>

        <el-select
          v-model="selectedModelId"
          placeholder="选择已建档的模型"
          class="model-select"
          :loading="modelsLoading"
          @change="onModelChange"
        >
          <el-option
            v-for="m in models"
            :key="m.model_id"
            :label="`${m.name}（${m.sample_count} 张 / ${statusLabel(m.status)}）`"
            :value="m.model_id"
          />
        </el-select>

        <template v-if="currentModel">
          <el-descriptions :column="1" size="small" border class="model-desc">
            <el-descriptions-item label="ID">{{ currentModel.model_id }}</el-descriptions-item>
            <el-descriptions-item label="Backbone">{{ currentModel.backbone }}</el-descriptions-item>
            <el-descriptions-item label="样本数">{{ currentModel.sample_count }}</el-descriptions-item>
            <el-descriptions-item label="训练时间">{{ formatTime(currentModel.trained_at) }}</el-descriptions-item>
            <el-descriptions-item v-if="currentModel.image_threshold !== null" label="图像阈值">
              {{ currentModel.image_threshold?.toFixed(3) }}
            </el-descriptions-item>
          </el-descriptions>

          <el-alert
            v-if="currentModel.status === 'failed'"
            type="error"
            :closable="false"
            show-icon
            class="model-alert"
          >
            <template #title>训练失败</template>
            <div class="alert-detail">{{ currentModel.error || '未知错误' }}</div>
          </el-alert>
          <el-alert
            v-else-if="currentModel.status === 'draft'"
            type="info"
            :closable="false"
            show-icon
            class="model-alert"
          >
            上传正常样本后即可训练建档；训练完成后才能做检测。
          </el-alert>

          <div class="panel-actions">
            <el-button
              size="small"
              :disabled="currentModel.status === 'training'"
              @click="samplesVisible = true"
            >
              管理样本（{{ currentModel.sample_count }}）
            </el-button>
            <el-button
              size="small"
              type="primary"
              :loading="training"
              :disabled="currentModel.status === 'training' || currentModel.sample_count < 5"
              @click="handleTrain"
            >
              {{ currentModel.status === 'ready' ? '重新训练' : '训练模型' }}
            </el-button>
          </div>

          <el-collapse v-if="trainLog.length" class="train-log">
            <el-collapse-item :title="`训练日志（${trainLog.length} 行）`" name="log">
              <pre class="log-pre">{{ trainLog.join('\n') }}</pre>
            </el-collapse-item>
          </el-collapse>
        </template>

        <el-empty v-else description="还没有模型，先新建一个" :image-size="80" />
      </div>

      <!-- ========== 右侧：检测 ========== -->
      <div class="panel panel-right">
        <div class="panel-head">
          <span class="panel-title">缺陷检测</span>
          <span v-if="predictResult" class="latency">耗时 {{ predictResult.latency_ms.toFixed(0) }} ms</span>
        </div>

        <div class="sensitivity-row">
          <span class="sensitivity-label">灵敏度</span>
          <el-slider v-model="sensitivity" :min="0.1" :max="0.95" :step="0.05" :disabled="predicting" />
          <span class="sensitivity-value">{{ sensitivity.toFixed(2) }}</span>
        </div>
        <p class="hint">灵敏度越高越容易判 NG（阈值 = {{ (1 - sensitivity).toFixed(2) }}）</p>

        <el-upload
          drag
          :auto-upload="false"
          :show-file-list="false"
          accept="image/*"
          :on-change="onFileChange"
          class="uploader"
        >
          <el-icon class="upload-icon"><UploadFilled /></el-icon>
          <div class="upload-text">拖拽图片到此处，或<em>点击选择</em></div>
          <div class="upload-tip">支持 JPG / PNG / BMP / TIFF / WebP</div>
        </el-upload>

        <div v-if="previewUrl" class="preview-row">
          <img :src="previewUrl" class="preview-img" alt="待检图片" />
          <div class="preview-actions">
            <el-button
              type="primary"
              :loading="predicting"
              :disabled="!selectedModelId || currentModel?.status !== 'ready'"
              @click="handlePredict"
            >
              开始检测
            </el-button>
            <el-button @click="clearResult">清空</el-button>
            <span v-if="currentModel && currentModel.status !== 'ready'" class="warn-text">
              模型未就绪，请先训练
            </span>
          </div>
        </div>

        <template v-if="predictResult">
          <div class="verdict" :class="predictResult.is_anomaly ? 'verdict-ng' : 'verdict-ok'">
            <div class="verdict-label">{{ predictResult.is_anomaly ? 'NG · 存在缺陷' : 'OK · 正常' }}</div>
            <div class="verdict-sub">
              异常分数 {{ predictResult.pred_score.toFixed(3) }} / 阈值 {{ predictResult.threshold.toFixed(2) }}
              · 缺陷面积 {{ (predictResult.defect_area_ratio * 100).toFixed(2) }}%
            </div>
          </div>

          <el-progress
            :percentage="Math.round(predictResult.pred_score * 100)"
            :status="predictResult.is_anomaly ? 'exception' : 'success'"
            :stroke-width="14"
            class="score-bar"
          />

          <div class="image-grid">
            <figure v-if="predictResult.overlay_png_base64">
              <img :src="`data:image/png;base64,${predictResult.overlay_png_base64}`" alt="热力图叠加" />
              <figcaption>热力图叠加</figcaption>
            </figure>
            <figure v-if="predictResult.heatmap_png_base64">
              <img :src="`data:image/png;base64,${predictResult.heatmap_png_base64}`" alt="热力图" />
              <figcaption>异常热力图</figcaption>
            </figure>
            <figure v-if="predictResult.mask_png_base64">
              <img :src="`data:image/png;base64,${predictResult.mask_png_base64}`" alt="缺陷掩膜" />
              <figcaption>缺陷掩膜</figcaption>
            </figure>
          </div>
        </template>

        <el-empty v-else description="选择一张图片开始检测" :image-size="80" />
      </div>
    </div>

    <!-- ========== 新建模型对话框 ========== -->
    <el-dialog v-model="createVisible" title="新建视觉模型" width="460px">
      <el-form :model="createForm" label-width="90px">
        <el-form-item label="模型 ID" required>
          <el-input
            v-model="createForm.model_id"
            placeholder="如 coating-electrode-01"
            @input="createForm.model_id = String(createForm.model_id).toLowerCase()"
          />
          <div class="form-tip">小写字母/数字/下划线/连字符，2-64 位，创建后不可修改</div>
        </el-form-item>
        <el-form-item label="名称" required>
          <el-input v-model="createForm.name" placeholder="如 涂布极片正面" />
        </el-form-item>
        <el-form-item label="Backbone">
          <el-select v-model="createForm.backbone" class="w-full">
            <el-option label="wide_resnet50_2（精度高，较慢）" value="wide_resnet50_2" />
            <el-option label="resnet18（更快，适合试用）" value="resnet18" />
          </el-select>
        </el-form-item>
        <el-form-item label="说明">
          <el-input v-model="createForm.description" type="textarea" :rows="2" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="handleCreate">创建</el-button>
      </template>
    </el-dialog>

    <!-- ========== 样本管理抽屉 ========== -->
    <el-drawer v-model="samplesVisible" title="训练样本（正常图片）" size="620px">
      <template v-if="currentModel">
        <el-upload
          drag
          multiple
          :auto-upload="false"
          :show-file-list="false"
          accept="image/*"
          :on-change="onSamplesChange"
          :disabled="currentModel.status === 'training'"
        >
          <el-icon class="upload-icon"><UploadFilled /></el-icon>
          <div class="upload-text">拖拽多张正常样本到此处，或<em>点击批量选择</em></div>
          <div class="upload-tip">
            至少 5 张；建议 20 张以上覆盖正常波动。加/删样本会让已训练模型回到「待训练」。
          </div>
        </el-upload>

        <div v-if="uploading" class="uploading-tip">
          <el-icon class="is-loading"><Loading /></el-icon> 正在上传...
        </div>

        <div class="samples-grid">
          <div v-for="s in samples" :key="s.name" class="sample-item">
            <img v-if="thumbMap[s.name]" :src="thumbMap[s.name]" :alt="s.name" />
            <div v-else class="sample-placeholder">
              <el-icon><Picture /></el-icon>
            </div>
            <el-button
              class="sample-del"
              size="small"
              circle
              type="danger"
              :disabled="currentModel.status === 'training'"
              @click="handleDeleteSample(s.name)"
            >
              ×
            </el-button>
          </div>
          <el-empty v-if="!samples.length" description="还没有样本" :image-size="60" />
        </div>
      </template>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  Camera, Plus, Refresh, UploadFilled, Loading, Picture,
} from '@element-plus/icons-vue'
import type { UploadFile } from 'element-plus'
import {
  createModel,
  deleteSample,
  fetchSampleThumbnail,
  getTrainStatus,
  listModels,
  listSamples,
  predict,
  trainModel,
  uploadSamples,
} from '@/api/vision'
import type { PredictResult, SampleInfo, VisionModel } from '@/api/vision'

const models = ref<VisionModel[]>([])
const modelsLoading = ref(false)
const selectedModelId = ref('')

const currentModel = computed(() => models.value.find(m => m.model_id === selectedModelId.value) || null)

/* ---------- 模型列表 ---------- */
const statusLabel = (s: string) =>
  ({ draft: '待训练', training: '训练中', ready: '已就绪', failed: '训练失败' } as Record<string, string>)[s] || s
const statusTagType = (s: string) =>
  ({ draft: 'info', training: 'warning', ready: 'success', failed: 'danger' } as Record<string, string>)[s] || 'info'
const formatTime = (t: string | null) => (t ? t.replace('T', ' ').replace('+00:00', ' UTC') : '—')

async function loadModels(keepSelection = true) {
  modelsLoading.value = true
  try {
    models.value = await listModels()
    if (!keepSelection || !models.value.some(m => m.model_id === selectedModelId.value)) {
      selectedModelId.value = models.value[0]?.model_id || ''
    }
  } catch (e: any) {
    ElMessage.error(e?.message || '加载模型列表失败')
  } finally {
    modelsLoading.value = false
  }
}

const onModelChange = () => {
  clearResult()
  trainLog.value = []
  if (currentModel.value?.status === 'training') startPolling()
}

/* ---------- 新建模型 ---------- */
const createVisible = ref(false)
const creating = ref(false)
const createForm = reactive({
  model_id: '',
  name: '',
  backbone: 'wide_resnet50_2',
  description: '',
})

const openCreate = () => {
  Object.assign(createForm, { model_id: '', name: '', backbone: 'wide_resnet50_2', description: '' })
  createVisible.value = true
}

async function handleCreate() {
  if (!createForm.model_id || !createForm.name) {
    ElMessage.warning('请填写模型 ID 和名称')
    return
  }
  creating.value = true
  try {
    const meta = await createModel({ ...createForm })
    ElMessage.success('创建成功，请上传正常样本')
    createVisible.value = false
    await loadModels(false)
    selectedModelId.value = meta.model_id
    samplesVisible.value = true
  } catch (e: any) {
    ElMessage.error(e?.message || '创建失败')
  } finally {
    creating.value = false
  }
}

/* ---------- 样本管理 ---------- */
const samplesVisible = ref(false)
const samples = ref<SampleInfo[]>([])
const thumbMap = reactive<Record<string, string>>({})
const uploading = ref(false)

async function loadSamples() {
  if (!currentModel.value) return
  try {
    samples.value = await listSamples(currentModel.value.model_id)
    for (const s of samples.value) {
      if (thumbMap[s.name]) continue
      try {
        thumbMap[s.name] = await fetchSampleThumbnail(currentModel.value.model_id, s.name, 160)
      } catch { /* 缩略图失败不阻塞 */ }
    }
  } catch (e: any) {
    ElMessage.error(e?.message || '加载样本失败')
  }
}

// el-upload 多选时会逐张触发 on-change；攒到本轮批次再一次性提交，避免并发请求
let pendingUploads: File[] = []
let uploadTimer: ReturnType<typeof setTimeout> | null = null

function onSamplesChange(file: UploadFile) {
  if (!file.raw) return
  pendingUploads.push(file.raw as File)
  if (uploadTimer) clearTimeout(uploadTimer)
  uploadTimer = setTimeout(flushUploads, 0)
}

async function flushUploads() {
  const files = pendingUploads
  pendingUploads = []
  uploadTimer = null
  if (!files.length || !currentModel.value) return
  const modelId = currentModel.value.model_id
  uploading.value = true
  try {
    const res = await uploadSamples(modelId, files)
    const ok = res.accepted.length
    if (res.rejected.length) {
      ElMessage.warning(`${res.rejected.length} 张被拒绝：${res.rejected[0].name}（${res.rejected[0].reason}）`)
    }
    if (ok) ElMessage.success(`已上传 ${ok} 张正常样本`)
    samples.value = await listSamples(modelId)
    for (const name of res.accepted) {
      try { thumbMap[name] = await fetchSampleThumbnail(modelId, name, 160) } catch { /* 忽略 */ }
    }
    await loadModels()
  } catch (e: any) {
    ElMessage.error(e?.message || '上传失败')
  } finally {
    uploading.value = false
  }
}

async function handleDeleteSample(name: string) {
  if (!currentModel.value) return
  try {
    await ElMessageBox.confirm(`确定删除样本 ${name}？`, '删除样本', { type: 'warning' })
  } catch { return }
  try {
    await deleteSample(currentModel.value.model_id, name)
    samples.value = samples.value.filter(s => s.name !== name)
    if (thumbMap[name]) { URL.revokeObjectURL(thumbMap[name]); delete thumbMap[name] }
    await loadModels()
  } catch (e: any) {
    ElMessage.error(e?.message || '删除失败')
  }
}

/* ---------- 训练 ---------- */
const training = ref(false)
const trainLog = ref<string[]>([])
let pollTimer: ReturnType<typeof setInterval> | null = null

async function handleTrain() {
  if (!currentModel.value) return
  training.value = true
  try {
    await trainModel(currentModel.value.model_id)
    ElMessage.success('已开始训练，请稍候')
    await loadModels()
    startPolling()
  } catch (e: any) {
    ElMessage.error(e?.message || '启动训练失败')
  } finally {
    training.value = false
  }
}

function startPolling() {
  stopPolling()
  pollTimer = setInterval(async () => {
    if (!currentModel.value) return stopPolling()
    try {
      const status = await getTrainStatus(currentModel.value.model_id)
      trainLog.value = status.log_tail || []
      if (status.status !== 'training') {
        stopPolling()
        await loadModels()
        if (status.status === 'ready') ElMessage.success('训练完成，可以开始检测')
        else if (status.status === 'failed') ElMessage.error(status.error || '训练失败')
      }
    } catch {
      stopPolling()
    }
  }, 2000)
}

const stopPolling = () => {
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null }
}

/* ---------- 检测 ---------- */
const sensitivity = ref(0.5)
const predicting = ref(false)
const predictFile = ref<File | null>(null)
const previewUrl = ref('')
const predictResult = ref<PredictResult | null>(null)

function onFileChange(file: UploadFile) {
  if (!file.raw) return
  predictFile.value = file.raw as File
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
  previewUrl.value = URL.createObjectURL(file.raw as File)
  predictResult.value = null
}

async function handlePredict() {
  if (!currentModel.value || !predictFile.value) return
  predicting.value = true
  try {
    predictResult.value = await predict(
      currentModel.value.model_id,
      predictFile.value,
      sensitivity.value,
      true,
    )
    if (predictResult.value.is_anomaly) ElMessage.warning('检测结果：NG（存在缺陷）')
    else ElMessage.success('检测结果：OK（正常）')
  } catch (e: any) {
    ElMessage.error(e?.message || '检测失败')
  } finally {
    predicting.value = false
  }
}

function clearResult() {
  predictResult.value = null
  predictFile.value = null
  if (previewUrl.value) { URL.revokeObjectURL(previewUrl.value); previewUrl.value = '' }
}

onMounted(async () => {
  await loadModels()
  if (currentModel.value?.status === 'training') startPolling()
})

onBeforeUnmount(() => {
  stopPolling()
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
  Object.values(thumbMap).forEach(url => URL.revokeObjectURL(url))
})

// 抽屉打开时加载样本
watch(samplesVisible, visible => { if (visible) loadSamples() })
</script>

<style scoped>
.vision-layout {
  display: grid;
  grid-template-columns: 340px 1fr;
  gap: 16px;
  align-items: start;
}
@media (max-width: 1100px) {
  .vision-layout { grid-template-columns: 1fr; }
}

.panel {
  background: var(--bg-card);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-lg);
  padding: 18px;
}
.panel-head {
  display: flex; justify-content: space-between; align-items: center;
  margin-bottom: 14px; padding-bottom: 12px;
  border-bottom: 1px solid var(--border-light);
}
.panel-title { font-size: 15px; font-weight: 600; color: var(--text-primary); }
.latency { font-size: 12px; color: var(--text-muted); font-family: monospace; }

.model-select { width: 100%; }
.model-desc { margin-top: 14px; }
.model-alert { margin-top: 12px; }
.alert-detail { font-size: 12px; white-space: pre-wrap; word-break: break-word; max-height: 120px; overflow: auto; }
.panel-actions { display: flex; gap: 8px; margin-top: 14px; }
.panel-actions .el-button { flex: 1; }

.train-log { margin-top: 12px; }
.log-pre {
  max-height: 220px; overflow: auto; margin: 0;
  font-size: 11px; line-height: 1.5;
  background: var(--bg-app); padding: 10px; border-radius: 6px;
  white-space: pre-wrap; word-break: break-all;
}

.sensitivity-row { display: flex; align-items: center; gap: 14px; }
.sensitivity-label { font-size: 13px; color: var(--text-secondary); white-space: nowrap; }
.sensitivity-row .el-slider { flex: 1; }
.sensitivity-value { font-family: monospace; font-size: 13px; width: 34px; text-align: right; }
.hint { font-size: 12px; color: var(--text-muted); margin: 2px 0 14px; }

.uploader { margin-bottom: 14px; }
.upload-icon { font-size: 42px; color: var(--text-muted); margin-bottom: 8px; }
.upload-text { font-size: 14px; color: var(--text-secondary); }
.upload-text em { color: var(--accent); font-style: normal; }
.upload-tip { font-size: 12px; color: var(--text-muted); margin-top: 6px; }

.preview-row { display: flex; gap: 16px; align-items: flex-start; margin-top: 8px; }
.preview-img {
  width: 180px; height: 180px; object-fit: contain;
  border-radius: var(--radius-md); border: 1px solid var(--border-light);
  background: var(--bg-app);
}
.preview-actions { display: flex; flex-direction: column; gap: 8px; align-items: flex-start; }
.warn-text { font-size: 12px; color: var(--warning); }

.verdict {
  margin-top: 18px; padding: 16px 18px; border-radius: var(--radius-md);
  border: 1px solid;
}
.verdict-ok { background: rgba(34, 197, 94, 0.08); border-color: rgba(34, 197, 94, 0.4); }
.verdict-ng { background: rgba(239, 68, 68, 0.08); border-color: rgba(239, 68, 68, 0.4); }
.verdict-label { font-size: 20px; font-weight: 700; }
.verdict-ok .verdict-label { color: var(--success); }
.verdict-ng .verdict-label { color: var(--danger); }
.verdict-sub { font-size: 13px; color: var(--text-secondary); margin-top: 6px; }

.score-bar { margin-top: 14px; }

.image-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin-top: 16px; }
.image-grid figure { margin: 0; }
.image-grid img {
  width: 100%; aspect-ratio: 1; object-fit: contain;
  border-radius: var(--radius-md); border: 1px solid var(--border-light);
  background: var(--bg-app);
}
.image-grid figcaption { text-align: center; font-size: 12px; color: var(--text-muted); margin-top: 6px; }

.w-full { width: 100%; }
.form-tip { font-size: 12px; color: var(--text-muted); margin-top: 4px; }

.uploading-tip { display: flex; align-items: center; gap: 8px; font-size: 13px; color: var(--accent); margin: 10px 0; }
.samples-grid {
  display: grid; grid-template-columns: repeat(auto-fill, minmax(90px, 1fr));
  gap: 10px; margin-top: 16px;
}
.sample-item { position: relative; }
.sample-item img, .sample-placeholder {
  width: 100%; aspect-ratio: 1; object-fit: cover;
  border-radius: 8px; border: 1px solid var(--border-light);
}
.sample-placeholder {
  display: flex; align-items: center; justify-content: center;
  background: var(--bg-app); color: var(--text-muted); font-size: 24px;
}
.sample-del {
  position: absolute; top: -6px; right: -6px;
  width: 20px; height: 20px; min-height: 20px; padding: 0; font-size: 13px;
}
</style>
