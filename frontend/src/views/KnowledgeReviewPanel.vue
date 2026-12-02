<template>
  <article class="review-panel">
    <header class="review-head">
      <div>
        <h3>案例复核回执</h3>
        <p class="page-desc">
          同一批量请求里核对多条案例原文：同一裁判的多份转录只算一个独立依据，
          来源缺失的案例标为待补证，相反结论分别说明适用情形。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="load-demo" type="button" @click="loadDemo">载入示例批次</button>
        <button
          class="btn primary"
          data-testid="submit-batch"
          type="button"
          :disabled="submitting || !batchText.trim()"
          @click="submitBatch"
        >
          {{ submitting ? '复核中…' : '提交批量复核' }}
        </button>
      </div>
    </header>

    <label class="review-editor">
      <span>待复核批次（JSON，含 batch_id 与 cases）</span>
      <textarea
        v-model="batchText"
        data-testid="batch-input"
        rows="12"
        spellcheck="false"
        placeholder="载入示例批次后可直接提交，也可粘贴法务整理的批次 JSON"
      />
    </label>

    <p v-if="errorMessage" class="error-text" role="alert">{{ errorMessage }}</p>
    <p v-if="notice" class="review-notice" data-testid="review-notice">{{ notice }}</p>

    <section v-if="receipt" class="review-receipt">
      <div class="review-meta">
        <span data-testid="receipt-id">回执 {{ receipt.receipt_id }}</span>
        <span data-testid="receipt-batch">批次 {{ receipt.batch_id }}</span>
        <span>第 {{ attemptNo }} 次复核</span>
        <span :data-status="receipt.status">状态：{{ receipt.status }}</span>
        <span v-if="suggestion">建议：{{ suggestion.登记编号 }}</span>
      </div>
      <div class="page-actions">
        <button
          v-if="pendingAttachmentCases.length"
          class="btn"
          data-testid="retry-with-attachment"
          type="button"
          :disabled="submitting"
          @click="retryWithAttachment"
        >
          补齐 {{ pendingAttachmentCases.join('、') }} 附件后用原回执重试
        </button>
        <button
          v-if="suggestion"
          class="btn primary"
          data-testid="submit-suggestion"
          type="button"
          :disabled="submitting || suggestion.status === '已确认'"
          @click="submitSuggestion"
        >
          {{ suggestion.status === '已确认' ? '建议已送审' : '送审该条修正建议' }}
        </button>
      </div>

      <table class="data-table review-table">
        <thead>
          <tr>
            <th>案例</th>
            <th>裁判编号</th>
            <th>转录编号</th>
            <th>转录关系</th>
            <th>核验状态</th>
            <th>引用资格</th>
            <th>收录状态</th>
            <th>实际原文版本</th>
            <th>来源摘要</th>
            <th>可引用段</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="item in currentCases"
            :key="item.case_id"
            :data-testid="`review-case-${item.case_id}`"
            :data-verification="item.核验状态"
          >
            <td>{{ item.case_id }} {{ item.案例名称 }}</td>
            <td>{{ item.裁判编号 }}</td>
            <td>{{ item.转录编号 }}</td>
            <td>{{ item.转录关系 }}</td>
            <td>{{ item.核验状态 }}<span v-if="item.待补证原因">（{{ item.待补证原因 }}）</span></td>
            <td>{{ item.引用资格 }}</td>
            <td>{{ item.收录状态 }}</td>
            <td>{{ item.alignment?.实际原文版本 ?? '—' }}</td>
            <td>
              <code v-if="item.alignment?.来源摘要">{{ item.alignment.来源摘要.slice(0, 12) }}…</code>
              <span v-else>—</span>
            </td>
            <td class="review-segments">
              <span v-for="point in item.points" :key="point.point_id" class="review-segment">
                {{ point.point_id }}·{{ pointVerify(point) }}：
                {{ point.segment || '（未提交）' }}
              </span>
            </td>
          </tr>
        </tbody>
      </table>

      <section v-if="suggestion" class="review-suggestion" data-testid="suggestion-detail">
        <h4>修正建议（按回执取证）</h4>
        <p>
          独立依据 {{ suggestion._basis_judgment_ids.length }} 个：
          {{ suggestion._basis_judgment_ids.join('、') || '无' }}；
          采用案例 {{ suggestion._basis_case_ids.join('、') || '无' }}；
          待补证未采用 {{ suggestion._excluded_case_ids.join('、') || '无' }}；
          重复转录并入 {{ suggestion._duplicate_case_ids.join('、') || '无' }}。
        </p>
        <p v-if="suggestion._conflict" class="review-conflict" data-testid="conflict-notice">
          相反结论并存，不能以接收先后取舍，须按适用情形分别引用：
          <span v-for="line in suggestion._applicability" :key="line" class="review-applicability">{{ line }}</span>
        </p>
        <pre class="review-pre">{{ suggestion.修正方案 }}</pre>
        <p class="review-note">{{ suggestion.风险说明 }}</p>
      </section>
    </section>

    <section v-if="attempts.length" class="review-attempts">
      <h4>按复核次数对比建议所采用的案例</h4>
      <table class="data-table">
        <thead>
          <tr>
            <th>次数</th>
            <th>触发方式</th>
            <th>建议</th>
            <th>采用案例</th>
            <th>独立依据</th>
            <th>未采用（待补证）</th>
            <th>逐条结果</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="attempt in attempts" :key="attempt.attempt_no" :data-testid="`attempt-${attempt.attempt_no}`">
            <td>第 {{ attempt.attempt_no }} 次</td>
            <td>{{ attempt.触发方式 }}</td>
            <td>{{ attempt.suggestion?.登记编号 ?? '—' }}</td>
            <td>{{ attempt.suggestion?.basis_case_ids.join('、') || '—' }}</td>
            <td>{{ attempt.suggestion?.basis_judgment_ids.join('、') || '—' }}</td>
            <td>{{ attempt.suggestion?.excluded_case_ids.join('、') || '无' }}</td>
            <td>
              <span v-for="row in attempt.case_results" :key="row.case_id">
                {{ row.case_id }}：{{ row.核验状态 }} / {{ row.收录状态 }}
              </span>
            </td>
          </tr>
        </tbody>
      </table>
    </section>
  </article>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'

import { request } from '@/api/client'

type ReviewPoint = {
  point_id: string
  title: string
  segment: string
  核验: string
  原文起止: number[]
}

type ReviewCase = {
  case_id: string
  案例名称: string
  裁判编号: string
  转录编号: string
  来源版本: string
  转录关系: string
  重复于: string
  独立依据: boolean
  核验状态: string
  引用资格: string
  可引用: boolean
  待补证原因: string
  alignment: { 实际原文版本?: string; 来源摘要?: string; 案号?: string; 法院?: string }
  points: ReviewPoint[]
  收录状态?: string
}

type ReviewSuggestion = {
  id: number
  登记编号: string
  修正方案: string
  风险说明: string
  status: string
  _basis_judgment_ids: string[]
  _basis_case_ids: string[]
  _excluded_case_ids: string[]
  _duplicate_case_ids: string[]
  _conflict: boolean
  _applicability: string[]
}

type ReviewReceipt = {
  receipt_id: string
  batch_id: string
  status: string
  latest_attempt: number
  attempts: { attempt_no: number; cases: ReviewCase[]; summary: Record<string, unknown> }[]
}

type ReviewSubmission = {
  ok: boolean
  message: string
  receipt: ReviewReceipt | null
  suggestion: ReviewSuggestion | null
  attempt_no: number | null
}

type AttemptRow = {
  attempt_no: number
  触发方式: string
  case_results: { case_id: string; 核验状态: string; 收录状态: string }[]
  suggestion: {
    id: number
    登记编号: string
    basis_case_ids: string[]
    basis_judgment_ids: string[]
    excluded_case_ids: string[]
  } | null
}

const batchText = ref('')
const submitting = ref(false)
const errorMessage = ref('')
const notice = ref('')
const receipt = ref<ReviewReceipt | null>(null)
const suggestion = ref<ReviewSuggestion | null>(null)
const attemptNo = ref<number | null>(null)
const attempts = ref<AttemptRow[]>([])

const currentCases = computed(() => {
  if (!receipt.value) return []
  return receipt.value.attempts.find(
    (item) => item.attempt_no === (attemptNo.value ?? receipt.value?.latest_attempt),
  )?.cases ?? []
})

const pendingAttachmentCases = computed(() =>
  currentCases.value
    .filter((item) => item.核验状态 === '待补证' && /附件/.test(item.待补证原因 ?? ''))
    .map((item) => item.case_id),
)

function pointVerify(point: ReviewPoint): string {
  return point.核验 === '通过' ? '已定位原文' : '未通过'
}

async function loadDemo() {
  errorMessage.value = ''
  try {
    const demo = await call<Record<string, unknown>>('/api/knowledge/review/demo')
    batchText.value = JSON.stringify(demo, null, 2)
    notice.value = '示例批次已载入：A01/A02 为同一裁判的两份转录，A03 结论相反，A02 附件暂时读不到'
  } catch (error) {
    errorMessage.value = errorText(error)
  }
}

function parseBatch(): { batch_id?: string; submitted_by?: string; cases: unknown[] } {
  const data = JSON.parse(batchText.value)
  if (!Array.isArray(data.cases)) throw new Error('批次 JSON 缺少 cases 数组')
  return data
}

function applySubmission(payload: ReviewSubmission) {
  if (!payload.ok) throw new Error(payload.message)
  receipt.value = payload.receipt
  suggestion.value = payload.suggestion
  attemptNo.value = payload.attempt_no
  notice.value = payload.message
}

async function submitBatch() {
  submitting.value = true
  errorMessage.value = ''
  try {
    applySubmission(await call<ReviewSubmission>('/api/knowledge/review/batches', parseBatch()))
    await loadAttempts()
  } catch (error) {
    errorMessage.value = errorText(error)
  } finally {
    submitting.value = false
  }
}

async function retryWithAttachment() {
  if (!receipt.value) return
  submitting.value = true
  errorMessage.value = ''
  try {
    applySubmission(await call<ReviewSubmission>(
      `/api/knowledge/review/${receipt.value.receipt_id}/retry`,
      { cases: pendingAttachmentCases.value.map((caseId) => ({
        case_id: caseId, attachment_readable: true })) },
    ))
    await loadAttempts()
  } catch (error) {
    errorMessage.value = errorText(error)
  } finally {
    submitting.value = false
  }
}

async function submitSuggestion() {
  if (!receipt.value || !suggestion.value) return
  submitting.value = true
  errorMessage.value = ''
  try {
    const result = await call<{ ok: boolean; message: string; entry: ReviewSuggestion | null }>(
      `/api/knowledge/review/${receipt.value.receipt_id}/suggestions/${suggestion.value.id}/submit`,
      {},
    )
    notice.value = result.message
    if (result.entry) suggestion.value = { ...suggestion.value, status: result.entry.status }
  } catch (error) {
    errorMessage.value = errorText(error)
  } finally {
    submitting.value = false
  }
}

async function loadAttempts() {
  if (!receipt.value) return
  try {
    const payload = await call<{ attempts: AttemptRow[] }>(
      `/api/knowledge/review/${receipt.value.receipt_id}/attempts`,
    )
    attempts.value = payload.attempts
  } catch (error) {
    errorMessage.value = errorText(error)
  }
}

async function call<T>(path: string, body?: unknown): Promise<T> {
  const response = await request(path, body === undefined
    ? {}
    : { method: 'POST', body: JSON.stringify(body) })
  if (!response.ok) throw new Error(`接口返回 ${response.status}`)
  return (await response.json()) as T
}

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : '复核请求失败'
}
</script>
