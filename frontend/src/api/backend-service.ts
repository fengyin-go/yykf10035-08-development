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

// ------------------------------------------------------------------ 航线通知撤销
export type RouteChannel = {
  id: number
  轮次ID: number
  轮次: number
  航线预警ID: number
  通知记录ID: number
  发布渠道: string
  渠道状态: string
  签派回告: string
  文案快照: string
  确认人?: string
  受理时间?: string
  办结时间?: string
  confirmation?: RouteConfirmation | null
}

export type RouteConfirmation = {
  id: number
  确认状态: string
  确认人?: string
  受理时间?: string
  办结时间?: string
  回执结果?: string
  冻结原因?: string
}

export type PublicationRound = {
  id: number
  轮次: number
  预警等级: string
  发布文案: string
  发布状态: string
  是否当前轮次: boolean
  发起人?: string
  发起时间?: string
  channels: RouteChannel[]
}

export type RecallVoucher = {
  id: number
  航线预警ID: number
  轮次: number
  发布渠道: string
  处理状态: string
  冲突说明?: string
  原轮回执?: Partial<RouteConfirmation> & { 确认ID?: number }
  文案快照?: string
  申请人?: string
  申请时间?: string
  裁定人?: string
  裁定意见?: string
}

export type AlertReadiness = {
  alert_id: number
  can_switch: boolean
  reason: string
  current_round: number | null
  round_status: string
  open_vouchers: number[]
  frozen_confirmations: number[]
  confirmations: {
    确认ID: number
    轮次: number
    发布渠道: string
    确认状态: string
    可否继续办理: boolean
    凭证ID: number | null
    凭证状态: string | null
    冻结原因?: string
  }[]
}

export type RouteWorkspace = {
  alert: EntryRow & { 发布轮次?: number | null; 当前发布状态?: string }
  rounds: PublicationRound[]
  vouchers: RecallVoucher[]
  escalations: { id: number; 申请等级: string; 申请状态: string; 阻塞凭证?: string }[]
  readiness: AlertReadiness
}

export async function loadRouteWorkspace(alertId: number): Promise<RouteWorkspace> {
  const response = await request(`/api/route-publication/${alertId}/workspace`)
  if (!response.ok) throw new Error(await readDetail(response, '航线通知状态读取失败'))
  return await response.json()
}

async function readDetail(response: Response, fallback: string): Promise<string> {
  try {
    const payload = await response.json()
    if (payload && typeof payload.detail === 'string') return payload.detail
  } catch {
    /* 响应不是 JSON 时退回默认文案 */
  }
  return fallback
}

export async function actOnRoute<T = unknown>(
  path: string,
  body: Record<string, unknown> = {},
): Promise<T> {
  const response = await request(`/api/route-publication${path}`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  if (!response.ok) throw new Error(await readDetail(response, '操作未受理'))
  return (await response.json()) as T
}
