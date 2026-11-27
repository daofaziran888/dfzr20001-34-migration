<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <label v-if="isSampleModule" class="filter-item">
        <span>旧标签</span>
        <input v-model="filters['旧标签']" data-testid="filter-旧标签" placeholder="按旧版取样节点标签检索" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <!-- 留样工作台：待核记录 -->
    <div v-if="isSampleModule" class="review-panel" data-testid="sample-pending-panel">
      <h4>待核记录（旧标签未匹配工序）</h4>
      <p v-if="pendingLoading" class="muted-text">加载中...</p>
      <p v-else-if="!pendingSamples.length" class="muted-text" data-testid="pending-empty">
        暂无待核留样，旧标签均已匹配到有效工序
      </p>
      <ul v-else class="pending-list">
        <li
          v-for="item in pendingSamples"
          :key="item.sample_id"
          class="pending-item"
          :data-testid="`pending-${item.sample_id}`"
        >
          <strong>{{ item.留样编号 }}</strong>
          <span class="pending-label">旧标签：{{ item.原始标签 }}</span>
          <span class="pending-reason">{{ item.原因 }}</span>
          <span class="pending-status">{{ item.取样节点状态 }}</span>
        </li>
      </ul>
    </div>

    <!-- 留样工作台：修正取样节点 -->
    <div v-if="isSampleModule && correctionTarget" class="correct-panel" data-testid="correct-panel">
      <h4>修正取样节点 · {{ correctionTarget.留样编号 }}</h4>
      <div class="correct-form">
        <label class="filter-item">
          <span>工序</span>
          <select v-model="correctionModule" data-testid="correct-module">
            <option v-for="mod in PROCESS_ORDER" :key="mod" :value="mod">
              {{ PROCESS_NAMES[mod] }}
            </option>
          </select>
        </label>
        <label class="filter-item">
          <span>记录编号</span>
          <input v-model.number="correctionEntryId" type="number" data-testid="correct-entry-id" placeholder="工序记录ID" />
        </label>
        <button class="btn primary" data-testid="correct-submit" type="button" @click="submitCorrection">
          提交更正
        </button>
        <button class="btn ghost" type="button" @click="correctionTarget = null">取消</button>
      </div>
      <p class="muted-text">更正生效后再点“登记留样”，取样节点固定为本次修正结果，不会回到旧标签。</p>
    </div>

    <!-- 留样工作台：更正与复检受理结果查询 -->
    <div v-if="isSampleModule && sampleTrace" class="trace-result-panel" data-testid="sample-trace-panel">
      <h4>留样 {{ sampleTrace.留样编号 }} 复核结果</h4>
      <p>
        当前取样节点：<strong data-testid="trace-current-node">{{ sampleTrace.当前取样节点 }}</strong>
        （{{ sampleTrace.节点状态 }}）
      </p>
      <p>
        本次更正：
        <span
          data-testid="trace-correction-effective"
          :class="sampleTrace.更正是否生效 ? 'pass-text' : 'fail-text'"
        >
          {{ sampleTrace.更正是否生效 ? '已生效' : '未生效' }}
        </span>
        <span v-if="sampleTrace.更正">
          ，{{ sampleTrace.更正.原取样节点 }} → {{ sampleTrace.更正.新取样节点 }}
        </span>
      </p>
      <p>
        原复检任务受理结果：
        <strong data-testid="trace-original-result">{{ sampleTrace.原复检任务受理结果 }}</strong>
      </p>
      <p>
        有效复检记录：<strong data-testid="trace-valid-count">{{ sampleTrace.有效复检记录数 }}</strong> 条
      </p>
      <ul class="recheck-result-list">
        <li v-for="item in sampleTrace.复检结果" :key="item.id">
          任务 {{ item.task_id }} · {{ item.取样节点 }} · {{ item.结果 }} ·
          {{ item.有效 ? '有效' : item.受理结果 }}
        </li>
      </ul>
    </div>

    <!-- 工序工作台：按有效留样关联发起复检 -->
    <div v-if="isProcessModule && processNode" class="process-panel" data-testid="process-recheck-panel">
      <h4>
        工序工作台 · {{ PROCESS_NAMES[processNode.module] }}记录 {{ processNode.entryId }}
      </h4>
      <div class="process-form">
        <label class="filter-item">
          <span>工序</span>
          <select v-model="processNode.module" data-testid="process-module">
            <option v-for="mod in PROCESS_ORDER" :key="mod" :value="mod">
              {{ PROCESS_NAMES[mod] }}
            </option>
          </select>
        </label>
        <label class="filter-item">
          <span>记录编号</span>
          <input v-model.number="processNode.entryId" type="number" data-testid="process-entry-id" />
        </label>
        <button class="btn" type="button" data-testid="process-load" @click="loadProcessSamples">
          查找留样
        </button>
      </div>
      <p v-if="processLoading" class="muted-text">加载中...</p>
      <p v-else-if="!processSamples.length" class="muted-text" data-testid="process-empty">
        该工序记录没有当前有效的留样关联
      </p>
      <table v-else class="data-table small-table">
        <thead>
          <tr>
            <th>留样编号</th>
            <th>取样节点</th>
            <th>可领取</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in processSamples" :key="item.sample_id">
            <td>{{ item.留样编号 }}</td>
            <td>{{ item.取样节点 }}</td>
            <td>{{ item.可领取 ? '可领取' : item.不可领取原因 }}</td>
            <td>
              <button
                class="link"
                type="button"
                :data-testid="`claim-${item.sample_id}`"
                :disabled="!item.可领取"
                @click="claimSample(item)"
              >领取复检</button>
            </td>
          </tr>
        </tbody>
      </table>
      <div v-if="claimedTask" class="claimed-box" data-testid="claimed-task">
        <span>
          复检任务 {{ claimedTask.id }} · {{ claimedTask.取样节点 }} · {{ claimedTask.status }}
        </span>
        <input v-model="recheckResult" data-testid="recheck-result-input" placeholder="填写复检结果" />
        <button class="btn primary" type="button" data-testid="submit-recheck-result" @click="submitResult">
          提交复检结果
        </button>
      </div>
    </div>

    <!-- 批次追溯链面板 -->
    <div v-if="showTrace && traceBatchNo" class="trace-panel">
      <h4>批次 {{ traceBatchNo }} 追溯链</h4>
      <div v-if="traceLoading">加载中...</div>
      <div v-else-if="traceError" class="error-text">{{ traceError }}</div>
      <div v-else class="trace-chain-inline">
        <div v-for="(node, idx) in traceChain" :key="idx" class="trace-node-inline"
          :class="{ frozen: node.frozen }">
          <div class="node-index">{{ idx + 1 }}</div>
          <div class="node-info">
            <strong>{{ getProcessName(node.module) }}</strong>
            <span>ID:{{ node.entry_id }}</span>
            <span class="node-status-tag" :class="node.status">{{ node.status }}</span>
          </div>
          <div v-if="node.data" class="node-meta">
            <span v-if="node.data['鲜叶重量'] || node.data['投入重量']">
              重量: {{ node.data['鲜叶重量'] || node.data['投入重量'] }}kg
            </span>
            <span v-if="node.data['产出重量']">→ 产出: {{ node.data['产出重量'] }}kg</span>
          </div>
          <div v-if="idx < traceChain.length - 1" class="trace-arrow">→</div>
        </div>
      </div>
    </div>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
            <button
              v-if="row['批次号']"
              class="link trace-link"
              type="button"
              @click="viewBatchTrace(String(row['批次号']))"
              title="查看批次追溯">
              批次追溯
            </button>
            <button
              v-if="isProcessModule && row['上游记录ID']"
              class="link upstream-link"
              type="button"
              @click="viewUpstream(row)" title="查看上游工序">
              查看上游
            </button>
            <button
              v-if="isProcessModule"
              class="link recheck-link"
              type="button"
              :data-testid="`open-recheck-${row.id}`"
              @click="openProcessPanel(row)"
              title="按有效留样关联发起复检">
              发起复检
            </button>
            <button
              v-if="isSampleModule"
              class="link correct-link"
              type="button"
              :data-testid="`correct-node-${row.id}`"
              @click="openCorrection(row)"
            >
              修正取样节点
            </button>
            <button
              v-if="isSampleModule"
              class="link trace-link"
              type="button"
              :data-testid="`sample-trace-${row.id}`"
              @click="viewSampleTrace(row)"
            >
              复核结果
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import {
  createEntry,
  downloadEntries,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import { fetchTraceChain } from '@/api/pipeline-client'
import {
  claimRecheck,
  correctSampleNode,
  fetchSampleTrace,
  listPendingSamples,
  listProcessSamples,
  submitRecheckResult,
} from '@/api/recheck-client'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const router = useRouter()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})

// 工序模块判断
const PROCESS_ORDER = ['picking', 'withering', 'fixing', 'rolling', 'fermentation', 'drying',
  'grading', 'blending', 'packing', 'trace_code', 'shipment']
const PROCESS_NAMES: Record<string, string> = {
  picking: '鲜叶采摘', withering: '萎凋', fixing: '杀青',
  rolling: '揉捻', fermentation: '发酵', drying: '干燥',
  grading: '精制分级', blending: '拼配', packing: '包装',
  trace_code: '溯源码段', shipment: '发运交接',
}
const isProcessModule = computed(() => PROCESS_ORDER.includes(meta.key))
const isSampleModule = computed(() => meta.key === 'sample')
// 批次追溯
const showTrace = ref(false)
const traceBatchNo = ref('')
const traceChain = ref<any[]>([])
const traceLoading = ref(false)
const traceError = ref('')

// 留样工作台：待核、更正与复核结果
const pendingSamples = ref<any[]>([])
const pendingLoading = ref(false)
const correctionTarget = ref<EntryRow | null>(null)
const correctionModule = ref('withering')
const correctionEntryId = ref<number | null>(null)
const sampleTrace = ref<any>(null)

// 工序工作台：有效留样与复检任务
const processNode = ref<{ module: string; entryId: number } | null>(null)
const processSamples = ref<any[]>([])
const processLoading = ref(false)
const claimedTask = ref<any>(null)
const recheckResult = ref('')

const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === meta.statuses[meta.statuses.length - 1]).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function getProcessName(module: string): string {
  return PROCESS_NAMES[module] || module
}

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

async function viewBatchTrace(batchNo: string) {
  traceBatchNo.value = batchNo
  showTrace.value = true
  traceLoading.value = true
  traceError.value = ''
  try {
    const result = await fetchTraceChain(batchNo)
    traceChain.value = (result.chain || []).map((node: any) => ({
      ...node,
      frozen: false,
      status: node.data?.status || '',
    }))
  } catch (err: any) {
    traceError.value = err.message || '追溯链查询失败'
    traceChain.value = []
  } finally {
    traceLoading.value = false
  }
}

function viewUpstream(row: EntryRow) {
  const upstreamModule = row['上游工序']
  const upstreamId = row['上游记录ID']
  if (upstreamModule && upstreamId) {
    void router.push({ name: 'module', params: { moduleKey: String(upstreamModule) } })
  }
}

// ── 留样工作台 ──

async function reloadPending() {
  if (!isSampleModule.value) return
  pendingLoading.value = true
  try {
    const result = await listPendingSamples()
    pendingSamples.value = result.items || []
  } catch {
    pendingSamples.value = []
  } finally {
    pendingLoading.value = false
  }
}

function openCorrection(row: EntryRow) {
  correctionTarget.value = row
  correctionModule.value = String(row['process_module'] || 'withering')
  correctionEntryId.value = row['process_entry_id'] != null ? Number(row['process_entry_id']) : null
  sampleTrace.value = null
  errorMessage.value = ''
}

async function submitCorrection() {
  if (!correctionTarget.value) return
  if (correctionEntryId.value == null) {
    errorMessage.value = '请填写工序记录编号'
    return
  }
  errorMessage.value = ''
  try {
    await correctSampleNode(
      Number(correctionTarget.value.id),
      correctionModule.value,
      Number(correctionEntryId.value),
    )
    await reload()
    await reloadPending()
    await viewSampleTrace({ id: Number(correctionTarget.value.id) } as EntryRow)
    correctionTarget.value = null
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '取样节点更正失败'
  }
}

async function viewSampleTrace(row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await fetchSampleTrace(Number(row.id))
    sampleTrace.value = result.detail
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '复核结果查询失败'
    sampleTrace.value = null
  }
}

// ── 工序工作台 ──

function openProcessPanel(row: EntryRow) {
  processNode.value = { module: meta.key, entryId: Number(row.id) }
  claimedTask.value = null
  recheckResult.value = ''
  void loadProcessSamples()
}

async function loadProcessSamples() {
  if (!processNode.value) return
  processLoading.value = true
  errorMessage.value = ''
  try {
    const result = await listProcessSamples(processNode.value.module, processNode.value.entryId)
    processSamples.value = result.items || []
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '留样查找失败'
    processSamples.value = []
  } finally {
    processLoading.value = false
  }
}

async function claimSample(item: any) {
  if (!processNode.value) return
  errorMessage.value = ''
  try {
    const result = await claimRecheck(
      processNode.value.module, processNode.value.entryId, Number(item.sample_id),
    )
    claimedTask.value = result.task
    await loadProcessSamples()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '领取复检任务失败'
  }
}

async function submitResult() {
  if (!claimedTask.value) return
  errorMessage.value = ''
  try {
    const result = await submitRecheckResult(
      Number(claimedTask.value.id), recheckResult.value,
    )
    await loadProcessSamples()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '复检结果提交失败'
  }
}

onMounted(() => {
  void reload()
  void reloadPending()
})
</script>

<style scoped>
.trace-panel {
  margin-bottom: 12px;
  padding: 12px 16px;
  background: #f3f8ff;
  border-radius: 6px;
  border-left: 3px solid #3498db;
}
.trace-panel h4 {
  margin: 0 0 8px;
  font-size: 14px;
  color: #2c3e50;
}
.trace-chain-inline {
  display: flex;
  align-items: flex-start;
  overflow-x: auto;
  gap: 4px;
  padding: 8px 0;
}
.trace-node-inline {
  flex: 0 0 auto;
  min-width: 130px;
  padding: 8px;
  background: white;
  border-radius: 4px;
  border: 1px solid #ddd;
  font-size: 11px;
}
.trace-node-inline.frozen {
  border-color: #e74c3c;
  background: #fce4ec;
}
.node-index {
  width: 18px;
  height: 18px;
  background: #3498db;
  color: white;
  border-radius: 50%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 10px;
  margin-right: 4px;
}
.node-info strong {
  display: block;
  font-size: 11px;
}
.node-info span {
  display: block;
  color: #7f8c8d;
  font-size: 10px;
}
.node-status-tag {
  padding: 1px 4px;
  border-radius: 2px;
  font-size: 9px;
  display: inline-block;
}
.node-status-tag.已确认 { background: #d4edda; color: #155724; }
.node-status-tag.草稿 { background: #fff3cd; color: #856404; }
.node-status-tag.待确认 { background: #cce5ff; color: #004085; }
.node-status-tag.已撤回 { background: #f8d7da; color: #721c24; }
.node-meta {
  margin-top: 2px;
  font-size: 9px;
  color: #7f8c8d;
}
.trace-arrow {
  color: #3498db;
  font-size: 14px;
  margin: 0 2px;
  padding-top: 8px;
}
.trace-link, .upstream-link {
  color: #27ae60 !important;
  margin-left: 6px;
  padding: 2px 6px;
  font-size: 11px;
  border: 1px solid #27ae60;
  border-radius: 3px;
  text-decoration: none;
  cursor: pointer;
}
.trace-link:hover, .upstream-link:hover {
  background: #27ae60;
  color: white !important;
}
</style>
<style scoped>
.review-panel,
.correct-panel,
.trace-result-panel,
.process-panel {
  margin-bottom: 12px;
  padding: 12px 16px;
  background: #fffdf5;
  border-radius: 6px;
  border-left: 3px solid #f39c12;
}
.correct-panel { background: #f3f8ff; border-left-color: #3498db; }
.trace-result-panel { background: #f3fff6; border-left-color: #27ae60; }
.process-panel { background: #f8f6ff; border-left-color: #8e44ad; }
.review-panel h4, .correct-panel h4, .trace-result-panel h4, .process-panel h4 {
  margin: 0 0 8px;
  font-size: 14px;
  color: #2c3e50;
}
.pending-list { margin: 0; padding-left: 18px; font-size: 12px; }
.pending-item { margin-bottom: 4px; }
.pending-label, .pending-reason { margin-left: 8px; color: #7f8c8d; }
.pending-status { margin-left: 8px; color: #b9770e; }
.correct-form { display: flex; gap: 8px; align-items: flex-end; flex-wrap: wrap; }
.muted-text { margin: 4px 0; font-size: 12px; color: #7f8c8d; }
.pass-text { color: #27ae60; }
.fail-text { color: #e74c3c; }
.small-table { margin-top: 8px; font-size: 12px; }
.claimed-box {
  margin-top: 8px;
  padding: 8px;
  background: #fff;
  border: 1px solid #8e44ad;
  border-radius: 4px;
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
  font-size: 12px;
}
.recheck-result-list { margin: 4px 0; padding-left: 18px; font-size: 12px; }
.correct-link { color: #8e44ad !important; }
.recheck-link { color: #8e44ad !important; }
</style>
