/** 留样与复检工作台 API：取样节点、旧标签检索、更正与复检领取结果。 */
import { fetchJson, request } from './client'

const SAMPLE = '/api/sample'
const PROCESS = '/api/process'

export interface SampleNode {
  sample_id: number
  留样编号: string
  当前取样节点: string
  原始标签: string
  节点状态: string
  待核原因: string
  节点来源: string
  更正记录: CorrectionRecord[]
  复检任务: RecheckTask[]
}

export interface CorrectionRecord {
  id: number
  sample_id: number
  留样编号: string
  原取样节点: string
  新取样节点: string
  status: string
  effective: boolean
  operator: string
  原复检任务受理结果: string
  created_at: string
}

export interface PendingSample {
  sample_id: number
  留样编号: string
  原始标签: string
  原因: string
  status: string
  取样节点状态: string
}

export interface RecheckTask {
  id: number
  sample_id: number
  留样编号: string
  工序模块: string
  工序名称: string
  记录ID: number
  取样节点: string
  status: string
  有效: boolean
  受理结果?: string
  领取人?: string
  领取时间?: string
  完成节点?: string
}

export interface RecheckResult {
  id: number
  task_id: number
  sample_id: number
  留样编号: string
  工序模块: string
  记录ID: number
  取样节点: string
  结果: string
  有效: boolean
  受理结果: string
  提交人: string
  提交时间: string
}

export interface ProcessSample {
  sample_id: number
  留样编号: string
  取样节点: string
  取样节点状态: string
  可领取: boolean
  进行中任务: number | null
  不可领取原因: string
}

export interface SampleTrace {
  sample_id: number
  留样编号: string
  当前取样节点: string
  节点状态: string
  当前有效关联: { 工序模块: string; 记录ID: number } | null
  更正: CorrectionRecord | null
  更正是否生效: boolean
  原复检任务受理结果: string
  复检任务: RecheckTask[]
  复检结果: RecheckResult[]
  有效复检记录数: number
}

async function postJson<T>(path: string, body: Record<string, unknown>): Promise<T> {
  const response = await request(path, { method: 'POST', body: JSON.stringify(body) })
  const payload = await response.json()
  if (!response.ok) {
    throw new Error(payload?.detail || payload?.message || '操作失败')
  }
  return payload as T
}

export async function listPendingSamples(): Promise<{ items: PendingSample[]; reviews: any[] }> {
  return fetchJson(`${SAMPLE}/pending`)
}

export async function fetchSampleNode(sampleId: number): Promise<{ detail: SampleNode }> {
  return fetchJson(`${SAMPLE}/${sampleId}/node`)
}

export async function correctSampleNode(
  sampleId: number,
  processModule: string,
  processEntryId: number,
  operator = '',
  requestId = '',
): Promise<{ ok: boolean; message: string; correction: CorrectionRecord }> {
  return postJson(`${SAMPLE}/${sampleId}/correct-node`, {
    process_module: processModule,
    process_entry_id: processEntryId,
    operator,
    request_id: requestId,
  })
}

export async function fetchSampleTrace(sampleId: number): Promise<{ detail: SampleTrace }> {
  return fetchJson(`${SAMPLE}/${sampleId}/trace`)
}

export async function listProcessSamples(
  processModule: string,
  processEntryId: number,
): Promise<{ items: ProcessSample[] }> {
  return fetchJson(`${PROCESS}/${processModule}/${processEntryId}/samples`)
}

export async function claimRecheck(
  processModule: string,
  processEntryId: number,
  sampleId: number,
  operator = '',
): Promise<{ ok: boolean; message: string; task: RecheckTask }> {
  return postJson(`${PROCESS}/rechecks/claim`, {
    process_module: processModule,
    process_entry_id: processEntryId,
    sample_id: sampleId,
    operator,
  })
}

export async function submitRecheckResult(
  taskId: number,
  result: string,
  operator = '',
  requestId = '',
): Promise<{ ok: boolean; accepted: boolean; message: string; record: RecheckResult }> {
  return postJson(`${PROCESS}/rechecks/${taskId}/result`, {
    result,
    operator,
    request_id: requestId,
  })
}

export async function listRechecks(sampleId?: number): Promise<{
  tasks: RecheckTask[]
  results: RecheckResult[]
  valid_result_count: number
}> {
  const query = sampleId != null ? `?sample_id=${sampleId}` : ''
  return fetchJson(`${PROCESS}/rechecks${query}`)
}
