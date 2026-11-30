<template>
  <div class="page-view">
    <div class="page-header">
      <div class="header-left">
        <div class="page-title">
          <el-icon size="24"><List /></el-icon>
          <h1>BOM管理</h1>
        </div>
        <p class="page-desc">物料清单 · 产品结构 · BOM维护</p>
      </div>
      <div class="header-actions">
        <el-button type="primary" @click="handleCreate"><el-icon><Plus /></el-icon>新建BOM</el-button>
      </div>
    </div>

    <div class="filter-bar">
      <el-input v-model="searchForm.keyword" placeholder="搜索BOM编号或名称" clearable class="search-input" prefix-icon="Search" @keyup.enter="loadData" @clear="loadData" />
      <el-select v-model="searchForm.status" placeholder="状态" clearable style="width:120px" @change="loadData">
        <el-option label="全部" value="" />
        <el-option label="草稿" value="DRAFT" />
        <el-option label="已验证" value="VALIDATED" />
        <el-option label="已发布" value="RELEASED" />
      </el-select>
      <el-button type="primary" @click="loadData">查询</el-button>
    </div>

    <div class="table-wrapper">
      <div v-if="loading && !tableData.length" class="skeleton-wrap">
        <div v-for="i in 6" :key="i" class="skeleton-row">
          <el-skeleton animated>
            <template #template>
              <el-skeleton-item variant="rect" style="height: 44px; border-radius: 6px" />
            </template>
          </el-skeleton>
        </div>
      </div>
      <el-table v-else v-loading="loading" :data="tableData" border stripe style="width:100%" empty-text="暂无BOM数据">
        <el-table-column type="index" label="#" width="40" align="center" />
        <el-table-column prop="bomCode" label="BOM编号" min-width="126">
          <template #default="{ row }"><span class="cell-code">{{ row.bomCode }}</span></template>
        </el-table-column>
        <el-table-column prop="bomName" label="BOM名称" min-width="150" show-overflow-tooltip />
        <el-table-column label="产品" min-width="170">
          <template #default="{ row }">
            <template v-if="productOf(row.productId)">
              <span class="cell-code">{{ productOf(row.productId)?.materialCode }}</span>
              <span class="mat-name">{{ productOf(row.productId)?.materialName }}</span>
            </template>
            <span v-else>{{ row.productId ? `#${row.productId}` : '-' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="productQuantity" label="产出数量" width="100" align="right">
          <template #default="{ row }">{{ row.productQuantity ?? '-' }}</template>
        </el-table-column>
        <el-table-column prop="version" label="版本" width="82" align="center">
          <template #default="{ row }">{{ row.version || 'V1.0' }}</template>
        </el-table-column>
        <el-table-column prop="status" label="状态" width="116" align="center">
          <template #default="{ row }">
            <el-tag :type="statusTag(row.status)" size="small" effect="plain">{{ statusLabel(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="212" fixed="right" align="center">
          <template #default="{ row }">
            <el-button text type="primary" size="small" @click="handleEdit(row)">编辑</el-button>
            <el-button text type="primary" size="small" @click="handleItems(row)">物料</el-button>
            <el-button v-if="row.status === 'DRAFT'" text type="success" size="small" @click="handleValidate(row)">验证</el-button>
            <el-button text type="danger" size="small" @click="handleDelete(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div class="pagination-bar">
        <el-pagination v-model:current-page="pagination.page" v-model:page-size="pagination.size" small :total="pagination.total" :page-sizes="[10,20,50]" layout="total, sizes, prev, pager, next" background @size-change="loadData" @current-change="loadData" />
      </div>
    </div>

    <el-dialog v-model="dialogVisible" :title="form.id ? '编辑BOM' : '新建BOM'" width="560px" top="10vh">
      <el-form :model="form" label-width="100px">
        <el-row :gutter="16">
          <el-col :span="12">
            <el-form-item label="BOM编号" required>
              <el-input v-model="form.bomCode" placeholder="如 BOM-001" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="BOM名称" required>
              <el-input v-model="form.bomName" placeholder="请输入名称" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="16">
          <el-col :span="12">
            <el-form-item label="产品ID" required>
              <el-input-number v-model="form.productId" :min="1" style="width:100%" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="产出数量">
              <el-input-number v-model="form.productQuantity" :min="0" :precision="2" style="width:100%" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="状态">
          <el-select v-model="form.status" style="width:100%">
            <el-option label="草稿" value="DRAFT" />
            <el-option label="已发布" value="RELEASED" />
          </el-select>
        </el-form-item>
        <el-form-item label="描述">
          <el-input v-model="form.description" type="textarea" :rows="3" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="handleSubmit">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="itemVisible" class="item-dialog" :title="`BOM物料清单 - ${currentBom?.bomCode || ''}`" width="860px" top="8vh">
      <div class="item-toolbar">
        <el-button type="primary" size="small" @click="handleAddItem"><el-icon><Plus /></el-icon>添加物料</el-button>
      </div>
      <el-table :data="items" border stripe size="small" style="width:100%">
        <el-table-column type="index" label="#" width="40" align="center" />
        <el-table-column label="物料" min-width="160" show-overflow-tooltip>
          <template #default="{ row }">
            <span class="cell-code">{{ row.materialCode || row.materialId }}</span>
            <span v-if="row.materialName" class="mat-name">{{ row.materialName }}</span>
          </template>
        </el-table-column>
        <el-table-column label="数量" width="72" align="right">
          <template #default="{ row }">{{ row.quantity ?? '-' }}</template>
        </el-table-column>
        <el-table-column label="单位" width="72" align="center">
          <template #default="{ row }">{{ row.unit || '-' }}</template>
        </el-table-column>
        <el-table-column label="损耗率" width="84" align="right">
          <template #default="{ row }">{{ formatScrapRate(row.scrapRate) }}</template>
        </el-table-column>
        <el-table-column prop="sequence" label="工序序号" width="96" align="center" />
        <el-table-column prop="remark" label="备注" min-width="100" show-overflow-tooltip />
        <el-table-column label="操作" width="130" fixed="right" align="center">
          <template #default="{ row, $index }">
            <el-button text type="primary" size="small" @click="handleEditItem(row, $index)">编辑</el-button>
            <el-button text type="danger" size="small" @click="handleDeleteItem(row, $index)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <template #footer>
        <el-button @click="itemVisible = false">关闭</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="itemFormVisible" :title="editingItemIndex >= 0 ? '编辑物料行项' : '添加物料行项'" width="480px" top="12vh">
      <el-form :model="itemForm" label-width="90px">
        <el-form-item label="物料" required>
          <el-select v-model="itemForm.materialId" filterable placeholder="搜索选择物料" style="width:100%" @change="onMaterialChange">
            <el-option v-for="m in materials" :key="m.id" :label="`${m.materialCode} - ${m.materialName}`" :value="Number(m.id)" />
          </el-select>
        </el-form-item>
        <el-row :gutter="16">
          <el-col :span="12">
            <el-form-item label="数量" required>
              <el-input-number v-model="itemForm.quantity" :min="0" :precision="2" style="width:100%" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="单位">
              <el-input v-model="itemForm.unit" placeholder="个/kg/m" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="16">
          <el-col :span="12">
            <el-form-item label="损耗率(%)">
              <el-input-number v-model="itemForm.scrapRate" :min="0" :max="100" :step="0.5" :precision="2" style="width:100%" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="工序序号">
              <el-input-number v-model="itemForm.sequence" :min="0" :step="1" style="width:100%" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="备注">
          <el-input v-model="itemForm.remark" type="textarea" :rows="2" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="itemFormVisible = false">取消</el-button>
        <el-button type="primary" :loading="itemSaving" @click="handleItemSubmit">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, List } from '@element-plus/icons-vue'
import { getBomList, createBom, updateBom, deleteBom, validateBom, getBomItems, createBomItem, updateBomItem, deleteBomItem } from '@/api/services'
import request from '@/api'

const loading = ref(false)
const saving = ref(false)
const tableData = ref<any[]>([])
const dialogVisible = ref(false)
const searchForm = reactive({ keyword: '', status: '' })
const pagination = reactive({ page: 1, size: 20, total: 0 })
const form = reactive<any>({})

const itemVisible = ref(false)
const itemFormVisible = ref(false)
const itemSaving = ref(false)
const items = ref<any[]>([])
const materials = ref<any[]>([])
const currentBom = ref<any>(null)
const itemForm = reactive<any>({})
const editingItemIndex = ref(-1)

// 物料 id 由后端 ToStringSerializer 序列化为字符串，而 productId / materialId 是数字，
// 统一用 Number 作键，避免 #13 这类未解析的 ID 直接显示在表格里
const materialMap = computed(() => new Map(materials.value.map(m => [Number(m.id), m])))
const productOf = (id: any) => materialMap.value.get(Number(id))

function enrichItems(list: any[]) {
  return (list || []).map(it => {
    const m = productOf(it.materialId)
    return m ? { ...it, materialCode: m.materialCode, materialName: m.materialName, unit: it.unit || m.unit } : it
  })
}

async function loadMaterials() {
  try {
    const res = await request({ url: '/dashboard/material/list', method: 'get', params: { page: 1, size: 100 } })
    const d = res?.data || res || []
    materials.value = Array.isArray(d) ? d : d.records || []
  } catch {
    materials.value = []
  }
}

// 后端 bom_item.scrap_rate 为 decimal(5,2)，单位是百分数（4 即 4%），前端不再 ×100 换算。
// 0 显示为 "-"；非 0 最多保留 2 位小数并去掉末尾多余的 0（1.5 而不是 1.50）。
function formatScrapRate(v: any) {
  if (v == null || v === '') return '-'
  const n = Number(v)
  if (!Number.isFinite(n) || n === 0) return '-'
  return `${Number(n.toFixed(2))}%`
}

function statusTag(v: string) {
  const m: Record<string, string> = { DRAFT: 'info', VALIDATED: 'success', RELEASED: 'primary' }
  return m[v] || 'info'
}
function statusLabel(v: string) {
  const m: Record<string, string> = { DRAFT: '草稿', VALIDATED: '已验证', RELEASED: '已发布' }
  return m[v] || v || '未知'
}

async function loadData() {
  loading.value = true
  try {
    const res = await getBomList({ ...searchForm, page: pagination.page, size: pagination.size })
    const d = res?.data || res || []
    tableData.value = Array.isArray(d) ? d : d.records || []
    pagination.total = d.total || (Array.isArray(d) ? d.length : 0)
  } catch {
    ElMessage.error('加载BOM列表失败')
  } finally {
    loading.value = false
  }
}

function handleCreate() {
  Object.assign(form, { bomCode: '', bomName: '', productId: null, productQuantity: 1, status: 'DRAFT', description: '', version: 'V1.0' })
  dialogVisible.value = true
}

function handleEdit(row: any) {
  Object.assign(form, { ...row })
  dialogVisible.value = true
}

async function handleSubmit() {
  if (!form.bomCode || !form.bomName) {
    ElMessage.warning('请填写BOM编号和名称')
    return
  }
  saving.value = true
  try {
    if (form.id) {
      await updateBom(form)
      ElMessage.success('更新成功')
    } else {
      await createBom(form)
      ElMessage.success('创建成功')
    }
    dialogVisible.value = false
    loadData()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || e?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

async function handleValidate(row: any) {
  try {
    await validateBom(row.id)
    ElMessage.success('BOM验证成功')
    loadData()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || e?.message || '验证失败')
  }
}

function handleDelete(row: any) {
  ElMessageBox.confirm(`确认删除BOM「${row.bomName}」？`, '删除确认', { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' })
    .then(async () => {
      try {
        await deleteBom(row.id)
        ElMessage.success('已删除')
        loadData()
      } catch {
        ElMessage.error('删除失败')
      }
    }).catch(() => {})
}

async function handleItems(row: any) {
  currentBom.value = row
  items.value = []
  itemVisible.value = true
  if (!materials.value.length) await loadMaterials()
  try {
    const res = await getBomItems(row.id)
    items.value = enrichItems(res?.data)
  } catch {
    ElMessage.error('获取物料清单失败')
  }
}

function onMaterialChange(id: number) {
  const m = materials.value.find(x => Number(x.id) === Number(id))
  if (m && !itemForm.unit) itemForm.unit = m.unit || ''
}

function handleAddItem() {
  Object.assign(itemForm, { materialId: null, quantity: 1, unit: '', scrapRate: 0, sequence: 0, remark: '' })
  editingItemIndex.value = -1
  itemFormVisible.value = true
}

function handleEditItem(row: any, index: number) {
  // materialId 归一为数字，与 el-option 的 value 类型一致，否则下拉框只显示原始 ID
  Object.assign(itemForm, { ...row, materialId: row.materialId == null ? null : Number(row.materialId) })
  editingItemIndex.value = index
  itemFormVisible.value = true
}

async function handleItemSubmit() {
  if (!currentBom.value?.id) return
  if (!itemForm.materialId || !itemForm.quantity) {
    ElMessage.warning('请填写物料ID和数量')
    return
  }
  itemSaving.value = true
  try {
    if (editingItemIndex.value >= 0) {
      await updateBomItem(currentBom.value.id, itemForm)
      ElMessage.success('更新成功')
    } else {
      await createBomItem(currentBom.value.id, itemForm)
      ElMessage.success('添加成功')
    }
    itemFormVisible.value = false
    const res = await getBomItems(currentBom.value.id)
    items.value = enrichItems(res?.data)
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || e?.message || '操作失败')
  } finally {
    itemSaving.value = false
  }
}

async function handleDeleteItem(row: any, index: number) {
  if (!currentBom.value?.id || !row.id) return
  try {
    await deleteBomItem(currentBom.value.id, row.id)
    ElMessage.success('已删除')
    items.value.splice(index, 1)
  } catch {
    ElMessage.error('删除失败')
  }
}

onMounted(async () => {
  await loadMaterials()
  await loadData()
})
</script>

<style scoped>
.page-view { display: flex; flex-direction: column; gap: 16px; }

.search-input { width: 240px; }

.skeleton-wrap { display: flex; flex-direction: column; gap: 8px; padding: 16px; }

.mat-name { margin-left: 6px; color: var(--text-primary); font-size: 12px; }

.table-wrapper { border: 1px solid var(--border-color); border-radius: var(--radius-lg); overflow: hidden; }
/* 单元格不折行：列宽不足时省略号 + tooltip，避免「BOM-IP16-V1」被折成两行 */
.table-wrapper :deep(.el-table .cell) { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.table-wrapper :deep(.el-table__header .cell) { white-space: nowrap; }
.table-wrapper :deep(.el-table th) { font-weight: 600; color: var(--text-secondary); font-size: 13px; }
.cell-code { font-family: SF Mono, Consolas, monospace; color: var(--accent); font-weight: 500; }

.pagination-bar { display: flex; justify-content: flex-end; padding: 12px 16px; border-top: 1px solid var(--border-light); }

.item-toolbar { margin-bottom: 12px; }
/* 物料弹窗被 teleport 到 body，不带 scoped 属性，故用 :global 指定；
   表头/操作列不折行，避免「工序序号」表头与「编辑/删除」被挤成两行 */
:global(.item-dialog .el-table th .cell) { white-space: nowrap; }
:global(.item-dialog .el-table__fixed-right .cell),
:global(.item-dialog .el-table td .cell) { white-space: nowrap; }
:global(.item-dialog .el-table .el-button + .el-button) {
  margin-left: 0;
  padding-left: 6px;
  padding-right: 6px;
}
</style>
