<template>
  <section class="page" data-module="supplement_request">
    <header class="page-head">
      <div>
        <h2>竣工备案补件</h2>
        <p class="page-desc">
          编制人按施工区域、工序和班次检索可复核的修缮日志证据；仅本报告施工范围内已归档日志可直接使用，
          未完成日志显示能否补提，不同施工区的同名班次不会合并。
        </p>
      </div>
    </header>

    <form class="filter-bar" @submit.prevent="reloadEvidence">
      <label class="filter-item">
        <span>施工区域</span>
        <input v-model="filters.施工区域" data-testid="filter-area" placeholder="如：北屋面" />
      </label>
      <label class="filter-item">
        <span>对应工序</span>
        <input v-model="filters.对应工序" data-testid="filter-process" placeholder="如：排水验收" />
      </label>
      <label class="filter-item">
        <span>班次</span>
        <input v-model="filters.班次" data-testid="filter-shift" placeholder="如：上午班" />
      </label>
      <label class="filter-item">
        <span>施工日期</span>
        <input v-model="filters.施工日期" data-testid="filter-date" type="date" />
      </label>
      <label class="filter-item">
        <span>竣工报告ID</span>
        <input v-model.number="summaryId" data-testid="filter-summary" type="number" min="1" placeholder="限定报告施工范围" />
      </label>
      <button class="btn" data-testid="evidence-query" type="submit">检索证据</button>
      <button class="btn ghost" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">检索日志</span>
        <strong class="stat-value">{{ total }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">可直接使用</span>
        <strong class="stat-value">{{ evidenceRows.filter((r) => r.归档可用).length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">可补提（未归档）</span>
        <strong class="stat-value">{{ evidenceRows.filter((r) => r.可否补提).length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">引用待确认</span>
        <strong class="stat-value">{{ evidenceRows.filter((r) => r.引用适用性 === '适用性待确认').length }}</strong>
      </article>
    </div>

    <table class="data-table" data-testid="evidence-table">
      <thead>
        <tr>
          <th>施工区域</th>
          <th>施工日期</th>
          <th>班次</th>
          <th>对应工序</th>
          <th>当前版本</th>
          <th>日志状态</th>
          <th>更正状态</th>
          <th>证据可用性</th>
          <th>引用适用性</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in evidenceRows" :key="String(row.id)" :data-testid="`evidence-row-${row.id}`">
          <td>{{ row.施工区域 }}</td>
          <td>{{ row.施工日期 }}</td>
          <td>{{ row.班次 }}</td>
          <td>{{ row.对应工序 }}</td>
          <td>{{ row.日志版本 }}</td>
          <td>{{ row.status }}</td>
          <td>
            <span :class="row.更正状态 === '更正中' ? 'tag tag-warn' : 'tag'">{{ row.更正状态 }}</span>
          </td>
          <td>
            <span :class="availabilityClass(row.证据可用性)">{{ row.证据可用性 }}</span>
            <p class="cell-hint">{{ row.可用性说明 }}</p>
          </td>
          <td>
            <span :class="row.引用适用性 === '适用' ? 'tag tag-ok' : 'tag tag-warn'">
              {{ row.引用适用性 }}
            </span>
            <p class="cell-hint">{{ row.引用适用性说明 }}</p>
          </td>
          <td class="row-actions">
            <button
              class="link"
              type="button"
              :disabled="!row.归档可用"
              :data-testid="`submit-evidence-${row.id}`"
              @click="openSupplement(row)"
            >
              提交补件
            </button>
          </td>
        </tr>
        <tr v-if="!evidenceRows.length">
          <td colspan="10" class="empty-state">未检索到符合条件的修缮日志</td>
        </tr>
      </tbody>
    </table>

    <section class="ref-panel">
      <header class="ref-head">
        <h3>竣工备案待办与引用版本核对</h3>
        <div class="ref-controls">
          <input v-model.number="refSummaryId" type="number" min="1" data-testid="ref-summary-id" placeholder="竣工报告ID" />
          <button class="btn" type="button" data-testid="load-references" @click="loadReferences">
            检查上次补件版本
          </button>
        </div>
      </header>
      <p v-if="references" class="ref-scope">
        报告 #{{ references.竣工总结ID }} 施工范围：{{ references.施工范围 || '未设置' }}，
        待办 {{ references.备案待办.length }} 条
      </p>
      <table v-if="references && references.items.length" class="data-table">
        <thead>
          <tr>
            <th>补件ID</th>
            <th>施工区域</th>
            <th>班次</th>
            <th>对应工序</th>
            <th>引用版本</th>
            <th>日志当前版本</th>
            <th>版本核对</th>
            <th>引用状态</th>
            <th>现场更正</th>
            <th>核销状态</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in references.items" :key="String(item.补件ID)" :data-testid="`ref-row-${item.补件ID}`">
            <td>{{ item.补件ID }}</td>
            <td>{{ item.施工区域 }}</td>
            <td>{{ item.班次 }}</td>
            <td>{{ item.对应工序 }}</td>
            <td>{{ item.引用版本 }}</td>
            <td>{{ item.日志当前版本 }}</td>
            <td>
              <span :class="item.版本是否一致 ? 'tag tag-ok' : 'tag tag-warn'">
                {{ item.版本是否一致 ? '一致' : '已更新' }}
              </span>
            </td>
            <td>
              <span :class="item.引用状态 === '适用' ? 'tag tag-ok' : 'tag tag-warn'">
                {{ item.引用状态 }}
              </span>
            </td>
            <td>{{ item.现场更正状态 }}</td>
            <td>{{ item.核销状态 }}</td>
          </tr>
        </tbody>
      </table>
      <p v-else-if="references" class="empty-state">该竣工报告暂无补件记录</p>
    </section>

    <div v-if="showSupplement" class="modal-backdrop" data-testid="supplement-modal">
      <form class="modal" @submit.prevent="confirmSupplement">
        <h3>提交备案补件证据</h3>
        <p class="modal-meta">
          {{ selectedLog?.施工区域 }} · {{ selectedLog?.施工日期 }} · {{ selectedLog?.班次 }} ·
          {{ selectedLog?.对应工序 }} · 版本 {{ selectedLog?.日志版本 }}
        </p>
        <label class="create-field">
          <span>竣工报告ID</span>
          <input v-model.number="supplementForm.竣工总结ID" type="number" min="1" required data-testid="supplement-summary" />
        </label>
        <label class="create-field">
          <span>编制人</span>
          <input v-model="supplementForm.编制人" data-testid="supplement-author" placeholder="编制人姓名" />
        </label>
        <label class="create-field">
          <span>补件说明</span>
          <input v-model="supplementForm.补件说明" data-testid="supplement-remark" placeholder="证据用途说明" />
        </label>
        <p v-if="selectedLog && selectedLog.引用适用性 !== '适用'" class="error-text">
          {{ selectedLog.引用适用性说明 }}
        </p>
        <div class="page-actions">
          <button class="btn" type="button" @click="showSupplement = false">取消</button>
          <button class="btn primary" type="submit" :disabled="submitting" data-testid="confirm-supplement">
            {{ submitting ? '提交中…' : '确认提交' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条候选日志，班次按「施工区域｜班次｜日期」独立呈现</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
      <span v-else-if="infoMessage" class="info-text">{{ infoMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import {
  fetchCompletionReferences,
  searchEvidence,
  submitSupplement,
  type CompletionReferences,
  type EvidenceLog,
  type EvidenceSearchParams,
} from '@/api/backend-service'

const filters = ref<EvidenceSearchParams>({
  施工区域: '北屋面',
  对应工序: '排水验收',
  班次: '上午班',
  施工日期: '2026-03-15',
})
const summaryId = ref<number | null>(4)
const refSummaryId = ref<number | null>(4)
const evidenceRows = ref<EvidenceLog[]>([])
const total = ref(0)
const errorMessage = ref('')
const infoMessage = ref('')

const showSupplement = ref(false)
const submitting = ref(false)
const selectedLog = ref<EvidenceLog | null>(null)
const supplementForm = ref({ 竣工总结ID: 4, 编制人: '', 补件说明: '' })

const references = ref<CompletionReferences | null>(null)

function resetFilters() {
  filters.value = { 施工区域: '', 对应工序: '', 班次: '', 施工日期: '' }
  summaryId.value = null
  void reloadEvidence()
}

function availabilityClass(kind: string): string {
  if (kind === '可直接使用') return 'tag tag-ok'
  if (kind === '可补提') return 'tag tag-warn'
  return 'tag tag-muted'
}

async function reloadEvidence() {
  errorMessage.value = ''
  try {
    const params: EvidenceSearchParams = { ...filters.value }
    if (summaryId.value) params.竣工总结ID = summaryId.value
    const payload = await searchEvidence(params)
    evidenceRows.value = payload.items
    total.value = payload.total
  } catch (e) {
    errorMessage.value = e instanceof Error ? e.message : '证据检索失败'
  }
}

function openSupplement(row: EvidenceLog) {
  selectedLog.value = row
  supplementForm.value = {
    竣工总结ID: summaryId.value ?? 0,
    编制人: '',
    补件说明: '',
  }
  errorMessage.value = ''
  infoMessage.value = ''
  showSupplement.value = true
}

async function confirmSupplement() {
  if (!selectedLog.value) return
  submitting.value = true
  errorMessage.value = ''
  infoMessage.value = ''
  try {
    const result = await submitSupplement({
      竣工总结ID: supplementForm.value.竣工总结ID,
      施工日志ID: Number(selectedLog.value.id),
      编制人: supplementForm.value.编制人,
      补件说明: supplementForm.value.补件说明,
    })
    if (!result.ok) throw new Error(result.message)
    infoMessage.value = result.message
    showSupplement.value = false
    await reloadEvidence()
    if (supplementForm.value.竣工总结ID) {
      refSummaryId.value = supplementForm.value.竣工总结ID
      await loadReferences()
    }
  } catch (e) {
    errorMessage.value = e instanceof Error ? e.message : '补件提交失败'
  } finally {
    submitting.value = false
  }
}

async function loadReferences() {
  errorMessage.value = ''
  if (!refSummaryId.value) {
    errorMessage.value = '请输入竣工报告ID'
    return
  }
  try {
    references.value = await fetchCompletionReferences(refSummaryId.value)
  } catch (e) {
    errorMessage.value = e instanceof Error ? e.message : '引用核对失败'
  }
}

onMounted(() => {
  void reloadEvidence()
  void loadReferences()
})
</script>

<style scoped>
.tag { display: inline-block; padding: 2px 8px; border-radius: 10px; font-size: 12px; background: #e2e8f0; color: #334155; }
.tag-ok { background: #dcfce7; color: #166534; }
.tag-warn { background: #fef3c7; color: #92400e; }
.tag-muted { background: #f1f5f9; color: #64748b; }
.cell-hint { margin: 2px 0 0; font-size: 11px; color: var(--muted); max-width: 220px; }
.ref-panel { margin-top: 20px; background: #fff; border: 1px solid var(--border); border-radius: 8px; padding: 14px; }
.ref-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }
.ref-head h3 { margin: 0; font-size: 15px; }
.ref-controls { display: flex; gap: 8px; }
.ref-controls input { width: 120px; padding: 6px 8px; border: 1px solid var(--border); border-radius: 6px; }
.ref-scope { font-size: 13px; color: var(--muted); }
.modal-meta { font-size: 13px; color: var(--muted); background: #f8fafc; padding: 8px; border-radius: 6px; }
.info-text { color: #166534; }
.link:disabled { color: #94a3b8; cursor: not-allowed; }
</style>
