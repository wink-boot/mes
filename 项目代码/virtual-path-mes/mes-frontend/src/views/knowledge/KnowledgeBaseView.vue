<template>
  <div class="page-wrapper kb-page">
    <div class="page-header">
      <div class="header-left">
        <div class="page-title">
          <el-icon><Collection /></el-icon>
          <h1>知识库管理</h1>
        </div>
        <p class="page-desc">上传设备手册 / 质检标准 / 工艺文档，自动分块写入 Milvus 向量库，供 AI 生产助理检索</p>
      </div>
      <div class="header-right">
        <el-button :loading="statusLoading" @click="loadAll">
          <el-icon><Refresh /></el-icon>
          刷新
        </el-button>
        <el-button type="primary" class="create-btn" @click="openUpload">
          <el-icon><Upload /></el-icon>
          上传文档
        </el-button>
      </div>
    </div>

    <!-- ===== 统计卡片 ===== -->
    <div class="stats-grid">
      <div class="stat-card">
        <div class="stat-icon-wrap info"><el-icon size="22"><Document /></el-icon></div>
        <div class="stat-content">
          <div class="stat-value">{{ stats.total ?? documents.length }}</div>
          <div class="stat-label">文档总数</div>
        </div>
      </div>
      <div class="stat-card">
        <div class="stat-icon-wrap success"><el-icon size="22"><Files /></el-icon></div>
        <div class="stat-content">
          <div class="stat-value">{{ formatSize(stats.total_size || 0) }}</div>
          <div class="stat-label">文档总大小</div>
        </div>
      </div>
      <div class="stat-card">
        <div class="stat-icon-wrap warning"><el-icon size="22"><Grid /></el-icon></div>
        <div class="stat-content">
          <div class="stat-value">{{ stats.total_chunks ?? 0 }}</div>
          <div class="stat-label">向量分块数</div>
        </div>
      </div>
      <div class="stat-card vector-card" :class="{ offline: vectorStatus && !vectorStatus.available }">
        <div class="stat-icon-wrap" :class="vectorStatus?.available ? 'success' : 'danger'">
          <el-icon size="22"><Connection /></el-icon>
        </div>
        <div class="stat-content">
          <div class="stat-value vector-mode">{{ vectorLabel }}</div>
          <div class="stat-label">向量库状态 · {{ vectorStatus?.rows ?? 0 }} 行</div>
        </div>
        <el-tooltip v-if="vectorStatus?.error" :content="vectorStatus.error" placement="top">
          <el-icon class="vector-warn"><WarningFilled /></el-icon>
        </el-tooltip>
      </div>
    </div>

    <!-- ===== 上传区 ===== -->
    <div v-if="uploadVisible" class="upload-panel">
      <div class="upload-panel-head">
        <span class="panel-title">上传知识库文档</span>
        <button class="panel-close" title="收起" @click="uploadVisible = false">
          <el-icon><Close /></el-icon>
        </button>
      </div>

      <el-upload
        ref="uploadRef"
        class="kb-uploader"
        drag
        multiple
        :auto-upload="false"
        :show-file-list="false"
        :accept="acceptExt"
        :on-change="onFileChange"
        :on-exceed="() => ElMessage.warning('一次最多选择 20 个文件')"
        :limit="20"
      >
        <div class="uploader-inner">
          <el-icon class="uploader-icon"><UploadFilled /></el-icon>
          <div class="uploader-title">将文件拖到此处，或<em>点击选择</em></div>
          <div class="uploader-hint">
            支持 {{ extList.join(' / ') }}，单个文件不超过 {{ MAX_MB }}MB
          </div>
        </div>
      </el-upload>

      <div class="upload-form">
        <div class="form-item">
          <label>知识分类</label>
          <el-select v-model="uploadCategory" style="width: 160px" allow-create filterable>
            <el-option v-for="c in categoryOptions" :key="c" :label="c" :value="c" />
          </el-select>
        </div>
        <div class="form-item">
          <label>上传人</label>
          <span class="uploader-name">{{ uploadedBy }}</span>
        </div>
      </div>

      <div v-if="pendingFiles.length" class="pending-list">
        <div class="pending-head">
          <span>待上传 {{ pendingFiles.length }} 个文件</span>
          <el-button link type="danger" size="small" @click="clearPending">清空</el-button>
        </div>
        <div v-for="(f, i) in pendingFiles" :key="f.name + i" class="pending-item">
          <el-icon class="file-icon" :size="16"><Document /></el-icon>
          <span class="pending-name" :title="f.name">{{ f.name }}</span>
          <span class="pending-size">{{ formatSize(f.size) }}</span>
          <button class="pending-del" @click="removePending(i)"><el-icon><Close /></el-icon></button>
        </div>
        <div class="pending-actions">
          <el-button :disabled="uploading" @click="clearPending">取消</el-button>
          <el-button type="primary" :loading="uploading" @click="submitUpload">
            <el-icon><Upload /></el-icon>
            开始上传{{ uploading ? `（${uploadProgress}）` : '' }}
          </el-button>
        </div>
      </div>
    </div>

    <!-- ===== 列表 ===== -->
    <div class="list-panel">
      <div class="list-toolbar">
        <div class="toolbar-left">
          <span class="panel-title">已上传文档</span>
          <span class="doc-count">{{ filteredDocuments.length }} 篇</span>
        </div>
        <div class="toolbar-right">
          <el-select
            v-model="categoryFilter"
            placeholder="全部分类"
            clearable
            style="width: 140px"
          >
            <el-option v-for="c in categoryOptions" :key="c" :label="c" :value="c" />
          </el-select>
          <el-input
            v-model="keyword"
            placeholder="搜索文件名..."
            clearable
            style="width: 200px"
            @keyup.enter="loadDocuments"
            @clear="loadDocuments"
          >
            <template #prefix><el-icon><Search /></el-icon></template>
          </el-input>
        </div>
      </div>

      <el-table
        v-loading="loading"
        :data="filteredDocuments"
        class="modern-table"
        style="width: 100%"
        empty-text="暂无文档，点击右上角「上传文档」开始导入知识库"
      >
        <el-table-column label="文件名" min-width="260">
          <template #default="{ row }">
            <div class="file-cell">
              <span class="file-badge" :class="extClass(row.file_ext)">
                {{ (row.file_ext || '').replace('.', '').toUpperCase() || 'FILE' }}
              </span>
              <div class="file-info">
                <span class="file-name" :title="row.file_name">{{ row.file_name }}</span>
                <span class="file-title">{{ row.title }}</span>
              </div>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="category" label="分类" width="120">
          <template #default="{ row }">
            <span class="cat-tag">{{ row.category || '通用文档' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="大小" width="100">
          <template #default="{ row }">{{ formatSize(row.file_size) }}</template>
        </el-table-column>
        <el-table-column label="分块" width="90" align="center">
          <template #default="{ row }">{{ row.chunk_count }}</template>
        </el-table-column>
        <el-table-column label="向量状态" width="110" align="center">
          <template #default="{ row }">
            <span :class="['vec-tag', row.vector_state]">
              {{ vectorStateLabel(row.vector_state) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="上传时间" width="170">
          <template #default="{ row }">
            <span class="time-cell">{{ row.upload_time || row.create_time }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="140" align="right" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="showDetail(row)">
              <el-icon><View /></el-icon>详情
            </el-button>
            <el-button
              link
              type="danger"
              size="small"
              :disabled="!canDelete"
              @click="handleDelete(row)"
            >
              <el-icon><Delete /></el-icon>删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- ===== 详情抽屉 ===== -->
    <el-drawer v-model="detailVisible" title="文档详情" size="520px">
      <template v-if="currentDoc">
        <el-descriptions :column="1" border size="small">
          <el-descriptions-item label="文件名">{{ currentDoc.file_name }}</el-descriptions-item>
          <el-descriptions-item label="标题">{{ currentDoc.title }}</el-descriptions-item>
          <el-descriptions-item label="分类">{{ currentDoc.category }}</el-descriptions-item>
          <el-descriptions-item label="大小">{{ formatSize(currentDoc.file_size) }}</el-descriptions-item>
          <el-descriptions-item label="字符数">{{ currentDoc.char_count }}</el-descriptions-item>
          <el-descriptions-item label="向量分块">{{ currentDoc.chunk_count }}</el-descriptions-item>
          <el-descriptions-item label="向量状态">
            {{ vectorStateLabel(currentDoc.vector_state) }}
          </el-descriptions-item>
          <el-descriptions-item label="上传人">{{ currentDoc.uploaded_by }}</el-descriptions-item>
          <el-descriptions-item label="上传时间">
            {{ currentDoc.upload_time || currentDoc.create_time }}
          </el-descriptions-item>
        </el-descriptions>
        <div class="summary-block">
          <div class="summary-title">正文摘要</div>
          <p class="summary-text">{{ currentDoc.summary || '（无摘要）' }}</p>
        </div>
      </template>
    </el-drawer>

    <!-- ===== 检索测试 ===== -->
    <div class="search-panel">
      <div class="search-head">
        <span class="panel-title">检索测试</span>
        <span class="search-hint">验证 AI 生产助理能检索到刚上传的内容</span>
      </div>
      <div class="search-input-row">
        <el-input
          v-model="query"
          placeholder="输入问题，如：极片烘烤温度要求是多少？"
          clearable
          @keyup.enter="doSearch"
        >
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>
        <el-button type="primary" :loading="searching" @click="doSearch">检索</el-button>
      </div>
      <div v-if="searchDone" class="search-results">
        <div class="search-meta">检索方式：{{ searchRetriever }}，命中 {{ searchResults.length }} 条</div>
        <div v-for="hit in searchResults" :key="hit.id + hit.content.slice(0, 10)" class="hit-card">
          <div class="hit-head">
            <span class="hit-title">{{ hit.title }}</span>
            <span class="hit-cat">{{ hit.category }}</span>
            <span class="hit-score">{{ hit.score }}</span>
          </div>
          <p class="hit-content">{{ hit.content }}</p>
        </div>
        <el-empty v-if="!searchResults.length" description="没有命中的文档片段" :image-size="60" />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { UploadFile, UploadInstance } from 'element-plus'
import {
  Collection, Refresh, Upload, Document, Files, Grid, Connection, WarningFilled,
  Close, UploadFilled, Search, View, Delete,
} from '@element-plus/icons-vue'
import {
  listKnowledgeDocuments, uploadKnowledgeDocument, deleteKnowledgeDocument,
  getVectorStatus, searchKnowledge,
  type KnowledgeDocument, type VectorStatus, type SearchHit,
} from '@/api/knowledge'
import { useUserStore } from '@/stores/user'
import { usePermissionStore } from '@/stores/permission'

const MAX_MB = 20
const acceptExt = '.txt,.md,.markdown,.json,.csv,.pdf,.docx'
const extList = ['TXT', 'MD', 'JSON', 'CSV', 'PDF', 'DOCX']

const userStore = useUserStore()
const permissionStore = usePermissionStore()

const documents = ref<KnowledgeDocument[]>([])
const stats = ref<Record<string, any>>({})
const vectorStatus = ref<VectorStatus | null>(null)
const loading = ref(false)
const statusLoading = ref(false)
const keyword = ref('')
const categoryFilter = ref('')

const uploadVisible = ref(false)
const uploadRef = ref<UploadInstance>()
const pendingFiles = ref<File[]>([])
const uploadCategory = ref('通用文档')
const uploading = ref(false)
const uploadProgress = ref('')

const detailVisible = ref(false)
const currentDoc = ref<KnowledgeDocument | null>(null)

const query = ref('')
const searching = ref(false)
const searchDone = ref(false)
const searchResults = ref<SearchHit[]>([])
const searchRetriever = ref('')

const uploadedBy = computed(() => userStore.userInfo?.username || 'admin')
const canDelete = computed(() => permissionStore.hasPermission('knowledge:delete'))

const categoryOptions = computed(() => {
  const set = new Set<string>(['通用文档', '设备手册', '质检标准', '工艺流程', '作业指导书'])
  for (const c of stats.value.categories || []) {
    if (c) set.add(c)
  }
  for (const d of documents.value) {
    if (d.category) set.add(d.category)
  }
  // 保证当前选中项始终在选项里
  if (uploadCategory.value) set.add(uploadCategory.value)
  return Array.from(set)
})

const filteredDocuments = computed(() => {
  let rows = documents.value
  if (categoryFilter.value) {
    rows = rows.filter(d => (d.category || '通用文档') === categoryFilter.value)
  }
  if (keyword.value.trim()) {
    const kw = keyword.value.trim().toLowerCase()
    rows = rows.filter(d =>
      d.file_name.toLowerCase().includes(kw) || (d.title || '').toLowerCase().includes(kw),
    )
  }
  return rows
})

const vectorLabel = computed(() => {
  if (!vectorStatus.value) return '检测中'
  if (!vectorStatus.value.available) return '未启用'
  return vectorStatus.value.mode === 'server' ? 'Milvus 服务端' : 'Milvus Lite'
})

function formatSize(bytes: number): string {
  if (!bytes) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB']
  let value = bytes
  let i = 0
  while (value >= 1024 && i < units.length - 1) {
    value /= 1024
    i++
  }
  return `${value.toFixed(i === 0 ? 0 : 1)} ${units[i]}`
}

function vectorStateLabel(state: string): string {
  return ({ ready: '已入库', pending: '处理中', failed: '未入库' } as Record<string, string>)[state] || state
}

function extClass(ext: string): string {
  const key = (ext || '').replace('.', '').toLowerCase()
  if (['pdf'].includes(key)) return 'pdf'
  if (['docx', 'doc'].includes(key)) return 'doc'
  if (['md', 'markdown', 'txt'].includes(key)) return 'txt'
  if (['json', 'csv'].includes(key)) return 'data'
  return ''
}

async function loadDocuments() {
  loading.value = true
  try {
    const res = await listKnowledgeDocuments(keyword.value.trim())
    documents.value = res.documents
    stats.value = res.stats || {}
  } catch (e: any) {
    ElMessage.error(e?.message || '加载知识库文档失败')
  } finally {
    loading.value = false
  }
}

async function loadStatus() {
  statusLoading.value = true
  try {
    vectorStatus.value = await getVectorStatus()
  } catch {
    vectorStatus.value = {
      available: false, mode: 'disabled', uri: '', collection: '', dimension: 0,
      rows: 0, error: '无法获取向量库状态', embedding_provider: 'hash',
    }
  } finally {
    statusLoading.value = false
  }
}

async function loadAll() {
  await Promise.all([loadDocuments(), loadStatus()])
}

function openUpload() {
  uploadVisible.value = true
  pendingFiles.value = []
  uploadRef.value?.clearFiles()
}

function onFileChange(file: UploadFile) {
  const raw = file.raw
  if (!raw) return
  if (raw.size > MAX_MB * 1024 * 1024) {
    ElMessage.warning(`「${raw.name}」超过 ${MAX_MB}MB，已跳过`)
    return
  }
  const ext = `.${raw.name.split('.').pop()?.toLowerCase()}`
  if (!acceptExt.split(',').includes(ext)) {
    ElMessage.warning(`「${raw.name}」类型不支持，已跳过`)
    return
  }
  if (pendingFiles.value.some(f => f.name === raw.name && f.size === raw.size)) return
  pendingFiles.value.push(raw)
  uploadRef.value?.clearFiles()
}

function removePending(index: number) {
  pendingFiles.value.splice(index, 1)
}

function clearPending() {
  pendingFiles.value = []
  uploadRef.value?.clearFiles()
}

async function submitUpload() {
  if (!pendingFiles.value.length) {
    ElMessage.warning('请先选择要上传的文件')
    return
  }
  uploading.value = true
  let ok = 0
  const failures: string[] = []
  for (let i = 0; i < pendingFiles.value.length; i++) {
    const file = pendingFiles.value[i]
    uploadProgress.value = `${i + 1}/${pendingFiles.value.length}`
    try {
      const res = await uploadKnowledgeDocument(file, {
        category: uploadCategory.value || '通用文档',
        uploadedBy: uploadedBy.value,
      })
      ok++
      if (res.document?.vector_state === 'failed') {
        failures.push(`${file.name}（已保存原文，向量未入库）`)
      }
    } catch (e: any) {
      failures.push(`${file.name}（${e?.message || '上传失败'}）`)
    }
  }
  uploading.value = false
  uploadProgress.value = ''

  if (ok) {
    ElMessage.success(`成功上传 ${ok} 个文件`)
    clearPending()
    await loadAll()
  }
  if (failures.length) {
    ElMessage.warning(`部分文件未成功：${failures.join('；')}`)
  }
}

function showDetail(row: KnowledgeDocument) {
  currentDoc.value = row
  detailVisible.value = true
}

async function handleDelete(row: KnowledgeDocument) {
  try {
    await ElMessageBox.confirm(
      `确定删除「${row.file_name}」吗？文档原文与向量数据将一并清理。`,
      '删除确认',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await deleteKnowledgeDocument(row.id)
    ElMessage.success('已删除')
    await loadAll()
  } catch (e: any) {
    ElMessage.error(e?.message || '删除失败')
  }
}

async function doSearch() {
  const q = query.value.trim()
  if (!q) {
    ElMessage.warning('请输入检索内容')
    return
  }
  searching.value = true
  try {
    const res = await searchKnowledge(q, 3)
    searchResults.value = res.results
    searchRetriever.value = res.retriever
    searchDone.value = true
  } catch (e: any) {
    ElMessage.error(e?.message || '检索失败')
  } finally {
    searching.value = false
  }
}

onMounted(loadAll)
</script>

<style scoped>
.kb-page { display: flex; flex-direction: column; gap: 16px; }

.create-btn {
  background: var(--gradient-primary);
  border: none;
}

/* ===== 统计 ===== */
.stats-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 14px;
}
.stat-card {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 16px 18px;
  background: var(--bg-card);
  border: 1px solid var(--border-color);
  border-radius: var(--radius-lg);
  transition: all var(--transition-fast);
}
.stat-card:hover { border-color: var(--accent); }
.stat-icon-wrap {
  width: 42px; height: 42px;
  display: flex; align-items: center; justify-content: center;
  border-radius: var(--radius-md);
  background: var(--accent-light);
  color: var(--accent);
  flex-shrink: 0;
}
.stat-icon-wrap.success { background: var(--success-light); color: var(--success); }
.stat-icon-wrap.warning { background: rgba(245, 158, 11, 0.14); color: #f59e0b; }
.stat-icon-wrap.danger { background: var(--danger-light); color: var(--danger); }
.stat-content { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.stat-value {
  font-size: 19px; font-weight: 700; color: var(--text-primary);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.stat-value.vector-mode { font-size: 15px; }
.stat-label { font-size: 12px; color: var(--text-muted); }
.vector-card { position: relative; }
.vector-card.offline { border-color: rgba(239, 68, 68, 0.35); }
.vector-warn {
  position: absolute; top: 10px; right: 12px;
  color: var(--danger); cursor: help;
}

/* ===== 上传面板 ===== */
.upload-panel, .list-panel, .search-panel {
  background: var(--bg-card);
  border: 1px solid var(--border-color);
  border-radius: var(--radius-lg);
  padding: 16px 18px;
}
.upload-panel-head, .list-toolbar, .search-head {
  display: flex; align-items: center; justify-content: space-between;
  margin-bottom: 12px;
}
.panel-title { font-size: 14px; font-weight: 600; color: var(--text-primary); }
.panel-close {
  background: transparent; border: none; color: var(--text-muted);
  cursor: pointer; display: flex; align-items: center; padding: 4px; border-radius: 4px;
}
.panel-close:hover { background: var(--bg-hover); color: var(--text-primary); }

.kb-uploader :deep(.el-upload) { width: 100%; }
.kb-uploader :deep(.el-upload-dragger) {
  width: 100%;
  background: var(--bg-input);
  border: 1px dashed var(--border-color);
  border-radius: var(--radius-md);
  padding: 26px 16px;
  transition: all var(--transition-fast);
}
.kb-uploader :deep(.el-upload-dragger:hover) {
  border-color: var(--accent);
  background: var(--accent-light);
}
.uploader-inner { display: flex; flex-direction: column; align-items: center; gap: 6px; }
.uploader-icon { font-size: 38px; color: var(--accent); }
.uploader-title { font-size: 14px; color: var(--text-secondary); }
.uploader-title em { color: var(--accent); font-style: normal; font-weight: 600; }
.uploader-hint { font-size: 12px; color: var(--text-muted); }

.upload-form {
  display: flex; align-items: center; gap: 26px;
  margin-top: 14px; flex-wrap: wrap;
}
.form-item { display: flex; align-items: center; gap: 8px; }
.form-item label { font-size: 13px; color: var(--text-secondary); }
.uploader-name { font-size: 13px; color: var(--text-primary); }

.pending-list { margin-top: 14px; border-top: 1px solid var(--border-light); padding-top: 10px; }
.pending-head {
  display: flex; justify-content: space-between; align-items: center;
  font-size: 12px; color: var(--text-muted); margin-bottom: 6px;
}
.pending-item {
  display: flex; align-items: center; gap: 8px;
  padding: 6px 10px; border-radius: var(--radius-sm);
  background: var(--bg-hover);
  margin-bottom: 6px;
}
.file-icon { color: var(--accent); flex-shrink: 0; }
.pending-name {
  flex: 1; font-size: 13px; color: var(--text-primary);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.pending-size { font-size: 12px; color: var(--text-muted); }
.pending-del {
  background: transparent; border: none; cursor: pointer;
  color: var(--text-muted); display: flex; align-items: center;
}
.pending-del:hover { color: var(--danger); }
.pending-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 10px; }

/* ===== 列表 ===== */
.toolbar-left { display: flex; align-items: center; gap: 8px; }
.doc-count {
  font-size: 12px; color: var(--accent);
  background: var(--accent-light);
  border-radius: 10px; padding: 1px 8px;
}
.toolbar-right { display: flex; align-items: center; gap: 10px; }

.file-cell { display: flex; align-items: center; gap: 10px; min-width: 0; }
.file-badge {
  width: 40px; height: 28px; flex-shrink: 0;
  display: flex; align-items: center; justify-content: center;
  font-size: 10px; font-weight: 700; letter-spacing: .3px;
  border-radius: 6px;
  background: var(--accent-light); color: var(--accent);
}
.file-badge.pdf { background: rgba(239, 68, 68, 0.14); color: #ef4444; }
.file-badge.doc { background: rgba(59, 130, 246, 0.14); color: #3b82f6; }
.file-badge.txt { background: rgba(16, 185, 129, 0.14); color: #10b981; }
.file-badge.data { background: rgba(245, 158, 11, 0.16); color: #f59e0b; }
.file-info { display: flex; flex-direction: column; min-width: 0; }
.file-name {
  font-size: 13px; font-weight: 500; color: var(--text-primary);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.file-title { font-size: 11px; color: var(--text-muted); }

.cat-tag {
  font-size: 12px; color: var(--text-secondary);
  background: var(--bg-hover);
  padding: 2px 8px; border-radius: 10px;
  white-space: nowrap;
}
.vec-tag {
  font-size: 11px; padding: 2px 8px; border-radius: 10px; white-space: nowrap;
  background: var(--bg-hover); color: var(--text-muted);
}
.vec-tag.ready { background: var(--success-light); color: var(--success); }
.vec-tag.pending { background: rgba(245, 158, 11, 0.14); color: #f59e0b; }
.vec-tag.failed { background: var(--danger-light); color: var(--danger); }
.time-cell { font-size: 13px; color: var(--text-secondary); }

/* ===== 详情 ===== */
.summary-block { margin-top: 18px; }
.summary-title { font-size: 13px; font-weight: 600; color: var(--text-primary); margin-bottom: 6px; }
.summary-text {
  font-size: 13px; line-height: 1.7; color: var(--text-secondary);
  background: var(--bg-input); border-radius: var(--radius-md);
  padding: 12px; white-space: pre-wrap; word-break: break-word;
}

/* ===== 检索 ===== */
.search-hint { font-size: 12px; color: var(--text-muted); }
.search-input-row { display: flex; gap: 10px; }
.search-results { margin-top: 14px; display: flex; flex-direction: column; gap: 10px; }
.search-meta { font-size: 12px; color: var(--text-muted); }
.hit-card {
  background: var(--bg-input);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
  padding: 12px 14px;
}
.hit-head { display: flex; align-items: center; gap: 10px; margin-bottom: 6px; }
.hit-title { font-size: 13px; font-weight: 600; color: var(--text-primary); }
.hit-cat { font-size: 11px; color: var(--text-muted); }
.hit-score {
  margin-left: auto; font-size: 11px; color: var(--accent);
  background: var(--accent-light); padding: 1px 8px; border-radius: 10px;
}
.hit-content { font-size: 13px; line-height: 1.7; color: var(--text-secondary); margin: 0; }
</style>
