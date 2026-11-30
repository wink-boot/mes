import request from '@/api'

/**
 * 物料下拉选项（物料主数据）。
 *
 * <p>库存页 / 齐套校验等场景需要把 materialId 还原成名称与编码，
 * 物料接口为分页结构，这里做一次全量拉取并缓存到模块级，
 * 多个页面共享同一份结果，避免重复请求。</p>
 */
export interface MaterialOption {
  id: number | string
  materialCode: string
  materialName: string
  materialType?: string
  unit?: string
  minStock?: number
  maxStock?: number
}

const PAGE_SIZE = 200
const MAX_PAGES = 20

let cache: Promise<MaterialOption[]> | null = null

async function fetchAll(): Promise<MaterialOption[]> {
  const all: MaterialOption[] = []
  for (let page = 1; page <= MAX_PAGES; page++) {
    const res = await request({
      url: '/dashboard/material/list',
      method: 'get',
      params: { page, size: PAGE_SIZE }
    })
    const data = res?.data || res
    const records = data?.records || (Array.isArray(data) ? data : [])
    all.push(...records)
    const total = Number(data?.total ?? all.length)
    if (!records.length || all.length >= total) break
  }
  return all
}

/**
 * 获取物料选项列表（带缓存）。
 */
export function getMaterialOptions(): Promise<MaterialOption[]> {
  if (!cache) {
    cache = fetchAll().catch(err => {
      cache = null
      throw err
    })
  }
  return cache
}

/** 清空缓存（物料新增/编辑后调用） */
export function invalidateMaterialOptions() {
  cache = null
}
