import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

export type DependentStatus = {
  module: string
  entry_id: number
  entry: Record<string, unknown>
  upstream: { module: string; id: number; name: string; status: string }[]
  downstream: { module: string; id: number; name: string; status: string }[]
}

export async function fetchDependentStatus(
  moduleKey: string,
  entryId: number,
): Promise<DependentStatus> {
  const response = await request(`/api/cross-module/dependent-status/${moduleKey}/${entryId}`)
  if (!response.ok) throw new Error('跨模块状态查询失败')
  return await response.json()
}

export async function fetchDependencyGraph(): Promise<{ nodes: unknown[]; edges: unknown[] }> {
  const response = await request('/api/cross-module/dependency-graph')
  if (!response.ok) throw new Error('依赖图加载失败')
  return await response.json()
}

// ── 竣工备案补件证据 ──

export type EvidenceLog = EntryRow & {
  施工区域: string
  班次: string
  日志版本: string
  更正状态: string
  在报告范围内: boolean
  归档可用: boolean
  可否补提: boolean
  证据可用性: string
  可用性说明: string
  引用适用性: string
  引用适用性说明: string
  所属班次键: string
}

export type EvidenceSearchParams = {
  施工区域?: string
  对应工序?: string
  班次?: string
  施工日期?: string
  竣工总结ID?: number
}

export async function searchEvidence(
  params: EvidenceSearchParams,
): Promise<PageResult & { items: EvidenceLog[] }> {
  const query = new URLSearchParams()
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== '' && value !== null) query.set(key, String(value))
  })
  const response = await request(`/api/evidence/search?${query.toString()}`)
  if (!response.ok) throw new Error('日志证据检索失败')
  return await response.json()
}

export async function submitSupplement(values: {
  竣工总结ID: number
  施工日志ID: number
  编制人?: string
  补件说明?: string
}): Promise<ActionResult> {
  const response = await request('/api/evidence/supplements', {
    method: 'POST',
    body: JSON.stringify(values),
  })
  return await response.json()
}

export type CompletionReference = {
  补件ID: number
  施工日志ID: number
  施工区域: string
  班次: string
  对应工序: string
  引用版本: string
  日志当前版本: string
  版本是否一致: boolean
  引用状态: string
  现场更正状态: string
  核销状态: string
}

export type CompletionReferences = {
  exists: boolean
  竣工总结ID: number
  施工范围: string
  items: CompletionReference[]
  备案待办: Record<string, unknown>[]
}

export async function fetchCompletionReferences(
  summaryId: number,
): Promise<CompletionReferences> {
  const response = await request(`/api/evidence/completions/${summaryId}/references`)
  if (!response.ok) throw new Error('竣工备案引用核对失败')
  return await response.json()
}

export async function runLogCorrection(
  logId: number,
  action: '发起现场更正' | '发布现场更正',
): Promise<ActionResult> {
  const response = await request(`/api/restoration_log/${logId}/correction`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}
