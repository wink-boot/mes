<template>
  <div class="page-view">
    <div class="page-header">
      <div class="header-left">
        <div class="page-title">
          <el-icon size="24"><Coin /></el-icon>
          <h1>库存管理</h1>
        </div>
        <p class="page-desc">实时库存 · 出入库流水 · 库存调整</p>
      </div>
      <div class="header-actions">
        <el-button @click="loadTransactions()"><el-icon><Tickets /></el-icon>全部流水</el-button>
        <el-button type="primary" :loading="loading" @click="loadData"><el-icon><Refresh /></el-icon>刷新</el-button>
      </div>
    </div>

    <div class="filter-bar">
      <el-input v-model="searchForm.keyword" placeholder="搜索物料名称或编码" clearable class="search-input"
                prefix-icon="Search" @keyup.enter="loadData" @clear="loadData" />
      <el-select v-model="searchForm.warehouse" placeholder="仓库" clearable style="width:150px" @change="loadData">
        <el-option label="全部仓库" value="" />
        <el-option v-for="w in warehouses" :key="w" :label="w" :value="w" />
      </el-select>
      <el-checkbox v-model="onlyShortage" @change="loadData">仅看低于安全库存</el-checkbox>
      <el-button type="primary" @click="loadData">查询</el-button>
    </div>

    <div class="table-wrapper">
      <el-table v-loading="loading" :data="pagedRows" border stripe style="width:100%" empty-text="暂无库存数据">
        <el-table-column type="index" label="#" width="54" align="center" />
        <el-table-column prop="materialCode" label="物料编码" width="108">
          <template #default="{ row }"><span class="cell-code">{{ row.materialCode || '-' }}</span></template>
        </el-table-column>
        <el-table-column prop="materialName" label="物料名称" min-width="118" />
        <el-table-column label="类型" width="104" align="center">
          <template #default="{ row }">
            <el-tag :type="typeMap[row.materialType] || 'info'" size="small" effect="plain">
              {{ typeLabel(row.materialType) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="warehouse" label="仓库" width="96" align="center">
          <template #default="{ row }">{{ row.warehouse || '-' }}</template>
        </el-table-column>
        <el-table-column prop="batchNo" label="批次" width="136" class-name="col-nowrap">
          <template #default="{ row }">{{ row.batchNo || '-' }}</template>
        </el-table-column>
        <el-table-column label="当前数量" width="100" align="right">
          <template #default="{ row }">
            <span class="num">{{ formatQty(row.quantity) }}</span>
            <span class="unit">{{ row.unit || '' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="锁定" width="72" align="right">
          <template #default="{ row }">{{ formatQty(row.lockedQuantity) }}</template>
        </el-table-column>
        <el-table-column label="可用" width="86" align="right">
          <template #default="{ row }">
            <span :class="{ 'text-danger': isBelowMin(row) }">{{ formatQty(availableOf(row)) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="安全库存" width="100" align="right">
          <template #default="{ row }">{{ formatQty(row.minStock) }}</template>
        </el-table-column>
        <el-table-column label="最后变动" width="140" align="center" class-name="col-nowrap">
          <template #default="{ row }">{{ formatTime(row.lastTransactionTime) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="146" fixed="right" align="center">
          <template #default="{ row }">
            <el-button text type="primary" size="small" @click="openAdjust(row)">调整</el-button>
            <el-button text type="primary" size="small" @click="loadTransactions(row)">流水</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div class="pagination-bar">
        <el-pagination v-model:current-page="pagination.page" v-model:page-size="pagination.size" small
                       :total="filteredRows.length" :page-sizes="[10,20,50]"
                       layout="total, sizes, prev, pager, next" background />
      <div class="table-note">共 {{ filteredRows.length }} 条库存记录</div>
      </div>
    </div>

    <!-- 调整库存 -->
    <el-dialog v-model="adjustVisible" title="调整库存" width="480px">
      <el-descriptions :column="2" border size="small" class="adjust-desc">
        <el-descriptions-item label="物料">{{ currentRow?.materialName || '-' }}</el-descriptions-item>
        <el-descriptions-item label="仓库">{{ currentRow?.warehouse || '-' }}</el-descriptions-item>
        <el-descriptions-item label="当前数量">{{ formatQty(currentRow?.quantity) }}</el-descriptions-item>
        <el-descriptions-item label="批次">{{ currentRow?.batchNo || '-' }}</el-descriptions-item>
      </el-descriptions>
      <el-form label-width="90px" class="mt-16">
        <el-form-item label="调整数量" required>
          <el-input-number v-model="adjustForm.quantity" :step="1" :precision="2" :min="-999999999" style="width:100%" />
          <div class="form-hint">正数为入库，负数为出库；调整后数量不能为负</div>
        </el-form-item>
        <el-form-item label="调整后">
          <span class="preview-qty" :class="{ 'text-danger': previewQuantity < 0 }">
            {{ formatQty(previewQuantity) }}
          </span>
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="adjustForm.remark" type="textarea" :rows="2" placeholder="如：盘点差异、退料入库" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="adjustVisible = false">取消</el-button>
        <el-button type="primary" :loading="adjusting" :disabled="previewQuantity < 0" @click="submitAdjust">
          确认调整
        </el-button>
      </template>
    </el-dialog>

    <!-- 流水 -->
    <el-drawer v-model="transactionsVisible" :title="drawerTitle" size="620px">
      <div v-loading="txLoading" class="tx-body">
        <el-empty v-if="!txLoading && !transactions.length" description="暂无出入库流水" />
        <el-table v-else :data="transactions" border size="small" style="width:100%">
          <el-table-column prop="transactionNo" label="流水号" width="150">
            <template #default="{ row }"><span class="cell-code">{{ row.transactionNo }}</span></template>
          </el-table-column>
          <el-table-column label="类型" width="80" align="center">
            <template #default="{ row }">
              <el-tag :type="typeTag(row.transactionType)" size="small" effect="plain">
                {{ txTypeLabel(row.transactionType) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="数量" width="90" align="right">
            <template #default="{ row }">
              <span :class="Number(row.quantity) >= 0 ? 'text-success' : 'text-danger'">
                {{ Number(row.quantity) >= 0 ? '+' : '' }}{{ formatQty(row.quantity) }}
              </span>
            </template>
          </el-table-column>
          <el-table-column label="结存" width="90" align="right">
            <template #default="{ row }">{{ formatQty(row.balanceAfter) }}</template>
          </el-table-column>
          <el-table-column prop="remark" label="备注" min-width="140">
            <template #default="{ row }">{{ row.remark || '-' }}</template>
          </el-table-column>
          <el-table-column label="时间" width="150" align="center">
            <template #default="{ row }">{{ formatTime(row.createTime) }}</template>
          </el-table-column>
        </el-table>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, watch, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { Coin, Refresh, Tickets } from '@element-plus/icons-vue'
import { getInventoryList, getInventoryTransactions, adjustInventory } from '@/api/services'
import { getMaterialOptions, type MaterialOption } from '@/composables/materialOptions'

interface InventoryRow {
  id: number
  materialId: number
  materialCode?: string
  materialName?: string
  materialType?: string
  unit?: string
  minStock?: number | string
  warehouse?: string
  batchNo?: string
  quantity?: number | string
  lockedQuantity?: number | string
  availableQuantity?: number | string
  lastTransactionTime?: string
}

const loading = ref(false)
const rows = ref<InventoryRow[]>([])
const materialMap = ref<Map<number, MaterialOption>>(new Map())
const onlyShortage = ref(false)
const searchForm = reactive({ keyword: '', warehouse: '' })
const pagination = reactive({ page: 1, size: 20 })

const typeMap: Record<string, string> = { RAW: 'warning', SEMI: 'primary', FINISHED: 'success', SUPPLY: 'info' }
const typeLabel = (v?: string) => ({ RAW: '原材料', SEMI: '半成品', FINISHED: '成品', SUPPLY: '辅助材料' } as Record<string, string>)[v || ''] || v || '-'

const adjustVisible = ref(false)
const adjusting = ref(false)
const currentRow = ref<InventoryRow | null>(null)
const adjustForm = reactive({ quantity: 0, remark: '' })

const transactionsVisible = ref(false)
const txLoading = ref(false)
const transactions = ref<any[]>([])
const drawerTitle = ref('库存流水')

const warehouses = computed(() => [...new Set(rows.value.map(r => r.warehouse).filter(Boolean))] as string[])

const filteredRows = computed(() => {
  const kw = searchForm.keyword.trim().toLowerCase()
  return rows.value.filter(r => {
    if (searchForm.warehouse && r.warehouse !== searchForm.warehouse) return false
    if (onlyShortage.value && !isBelowMin(r)) return false
    if (!kw) return true
    return (r.materialName || '').toLowerCase().includes(kw) || (r.materialCode || '').toLowerCase().includes(kw)
  })
})

const pagedRows = computed(() => {
  const start = (pagination.page - 1) * pagination.size
  return filteredRows.value.slice(start, start + pagination.size)
})

// 筛选条件变化后回到第一页，避免停留在越界页码显示空列表
watch(() => [filteredRows.value.length, searchForm.keyword, searchForm.warehouse, onlyShortage.value],
  () => { pagination.page = 1 })

const previewQuantity = computed(() => Number(currentRow.value?.quantity || 0) + Number(adjustForm.quantity || 0))

function formatQty(v: number | string | null | undefined) {
  if (v === null || v === undefined || v === '') return '0'
  const n = Number(v)
  return Number.isNaN(n) ? String(v) : n.toFixed(2).replace(/\.00$/, '')
}

function formatTime(v?: string) {
  return v ? v.replace('T', ' ').substring(0, 16) : '-'
}

function availableOf(row: InventoryRow) {
  const v = row.availableQuantity
  return v === null || v === undefined ? Number(row.quantity || 0) - Number(row.lockedQuantity || 0) : v
}

function isBelowMin(row: InventoryRow) {
  const min = Number(row.minStock || 0)
  return min > 0 && Number(availableOf(row)) < min
}

function typeTag(t: string) {
  if (t === 'IN' || t === 'RECEIVE' || t === 'RETURN') return 'success'
  if (t === 'OUT' || t === 'ISSUE') return 'danger'
  return 'info'
}

function txTypeLabel(t: string) {
  return ({ IN: '入库', OUT: '出库', RECEIVE: '入库', ISSUE: '出库', TRANSFER: '调拨', ADJUST: '调整', RETURN: '退料' } as Record<string, string>)[t] || t
}

async function loadMaterials() {
  try {
    const list = await getMaterialOptions()
    materialMap.value = new Map(list.map(m => [Number(m.id), m]))
  } catch { /* 物料信息缺失不影响库存展示 */ }
}

async function loadData() {
  loading.value = true
  try {
    const res = await getInventoryList()
    const list: InventoryRow[] = res?.data || res || []
    rows.value = list.map(r => {
      const m = materialMap.value.get(Number(r.materialId))
      return {
        ...r,
        materialCode: m?.materialCode,
        materialName: m?.materialName,
        materialType: m?.materialType,
        unit: r.unit || m?.unit,
        minStock: m?.minStock
      }
    })
  } catch (e: any) {
    ElMessage.error(e?.message || '库存加载失败')
  } finally {
    loading.value = false
  }
}

function openAdjust(row: InventoryRow) {
  currentRow.value = row
  adjustForm.quantity = 0
  adjustForm.remark = ''
  adjustVisible.value = true
}

async function submitAdjust() {
  if (!currentRow.value) return
  const qty = Number(adjustForm.quantity)
  if (!qty) {
    ElMessage.warning('请输入非零的调整数量')
    return
  }
  adjusting.value = true
  try {
    await adjustInventory({ inventoryId: currentRow.value.id, quantity: qty, remark: adjustForm.remark })
    ElMessage.success('库存已调整')
    adjustVisible.value = false
    await loadData()
    if (transactionsVisible.value) await loadTransactions(currentRow.value)
  } catch (e: any) {
    ElMessage.error(e?.message || '调整失败')
  } finally {
    adjusting.value = false
  }
}

async function loadTransactions(row?: InventoryRow) {
  transactionsVisible.value = true
  txLoading.value = true
  drawerTitle.value = row ? `库存流水 · ${row.materialName || row.materialId}` : '全部库存流水'
  try {
    const res = await getInventoryTransactions(row ? { materialId: row.materialId } : undefined)
    transactions.value = res?.data || res || []
  } catch (e: any) {
    ElMessage.error(e?.message || '流水加载失败')
    transactions.value = []
  } finally {
    txLoading.value = false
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

/* 容器只裁圆角，不裁内容：列宽按内容给足，宽度不够时由 el-table 内部横向滚动 */
.table-wrapper { border: 1px solid var(--border-color); border-radius: var(--radius-lg); overflow: hidden; }
.table-wrapper :deep(.el-table) { width: 100%; }
/* 全局样式的 td 自带 12px 左右内边距，与 .cell 的内边距叠加会吃掉一半列宽；
   统一收到 .cell 上，同样的列宽能多容纳内容，避免批次/时间被折成两行 */
.table-wrapper :deep(.el-table td.el-table__cell),
.table-wrapper :deep(.el-table th.el-table__cell) { padding: 0 !important; }
.table-wrapper :deep(.el-table .cell) { padding: 12px 10px; }
/* 表头与编码/批次/时间这类不可断词的内容保持单行；物料名称允许折行，不用省略号把表头挤没 */
.table-wrapper :deep(.el-table th .cell) { white-space: nowrap; }
.table-wrapper :deep(.el-table .cell-code),
.table-wrapper :deep(.el-table .num),
.table-wrapper :deep(.el-table .unit) { white-space: nowrap; }
/* 批次号与时间戳被折断会很难读，这两列强制单行（列宽已按内容留足） */
.table-wrapper :deep(.el-table .col-nowrap .cell) { white-space: nowrap; }
/* 操作列的按钮必须同一行放下，否则「流水」会被裁掉 */
.table-wrapper :deep(.el-table td .cell .el-button + .el-button) { margin-left: 8px; }
.table-wrapper :deep(.el-table th) { font-weight: 600; color: var(--text-secondary); font-size: 13px; }
.cell-code { font-family: SF Mono, Consolas, monospace; color: var(--accent); font-weight: 500; font-size: 12px; }
.num { font-weight: 600; color: var(--text-primary); }
.unit { margin-left: 3px; font-size: 11px; color: var(--text-muted); }
.text-danger { color: var(--danger); font-weight: 600; }
.text-success { color: var(--success); }
.pagination-bar { display: flex; justify-content: flex-end; padding: 12px 16px; border-top: 1px solid var(--border-light); }

.mt-16 { margin-top: 16px; }
.adjust-desc { margin-bottom: 4px; }
.form-hint { font-size: 11px; color: var(--text-muted); line-height: 1.5; margin-top: 4px; }
.preview-qty { font-size: 18px; font-weight: 700; color: var(--accent); font-family: SF Mono, Consolas, monospace; }
.tx-body { min-height: 200px; }
</style>
