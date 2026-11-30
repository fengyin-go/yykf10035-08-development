<template>
  <section class="page" :data-module="'route_publication'">
    <header class="page-head">
      <div>
        <h2>航线通知发布与撤销</h2>
        <p class="page-desc">
          {{ alert?.航线编号 || '—' }} · {{ alert?.预警类型 || '—' }} ·
          当前等级 {{ alert?.预警等级 || '—' }} · 第 {{ alert?.发布轮次 ?? '—' }} 轮（{{ alert?.当前发布状态 || '未发起' }}）
        </p>
      </div>
      <div class="page-actions">
        <RouterLink class="btn" :to="'/route_alert'">返回航线预警</RouterLink>
        <button class="btn primary" data-testid="new-round" type="button" :disabled="!readiness?.can_switch || busy" @click="startNewRound">
          发起新一轮发布
        </button>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text" data-testid="page-error">{{ errorMessage }}</p>

    <article class="readiness" :class="readiness?.can_switch ? 'ok' : 'blocked'" data-testid="readiness">
      <strong>{{ readiness?.can_switch ? '发布状态可切换' : '发布状态暂不能切换' }}</strong>
      <span>{{ readiness?.reason }}</span>
    </article>

    <section class="panel" data-testid="confirmations">
      <h3>签派确认校验</h3>
      <table class="data-table">
        <thead>
          <tr><th>确认号</th><th>轮次</th><th>渠道</th><th>确认状态</th><th>可否继续办理</th><th>关联凭证</th><th>说明</th></tr>
        </thead>
        <tbody>
          <tr v-for="item in readiness?.confirmations || []" :key="item.确认ID" :data-testid="`confirm-${item.确认ID}`">
            <td>#{{ item.确认ID }}</td>
            <td>第{{ item.轮次 }}轮</td>
            <td>{{ item.发布渠道 }}</td>
            <td>{{ item.确认状态 }}</td>
            <td>{{ item.可否继续办理 ? '可以继续办结' : '不可继续' }}</td>
            <td>{{ item.凭证ID ? `凭证#${item.凭证ID}（${item.凭证状态}）` : '—' }}</td>
            <td>{{ item.冻结原因 || '—' }}</td>
          </tr>
          <tr v-if="!(readiness?.confirmations || []).length">
            <td colspan="7" class="empty-state">暂无签派确认</td>
          </tr>
        </tbody>
      </table>
    </section>

    <section class="panel" data-testid="rounds">
      <h3>发布轮次与渠道</h3>
      <div v-for="roundRow in workspace?.rounds || []" :key="roundRow.id" class="round-card" :data-testid="`round-${roundRow.轮次}`">
        <header class="round-head">
          <strong>第{{ roundRow.轮次 }}轮</strong>
          <span class="tag">{{ roundRow.发布状态 }}</span>
          <span v-if="roundRow.是否当前轮次" class="tag current">当前轮次</span>
          <span class="muted">{{ roundRow.发起人 }} · {{ roundRow.发起时间 }}</span>
        </header>
        <p class="round-content">{{ roundRow.发布文案 }}</p>
        <table class="data-table">
          <thead>
            <tr><th>渠道</th><th>渠道状态</th><th>签派回告</th><th>确认</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="channel in roundRow.channels" :key="channel.id" :data-testid="`channel-${roundRow.轮次}-${channel.发布渠道}`">
              <td>{{ channel.发布渠道 }}</td>
              <td>{{ channel.渠道状态 }}</td>
              <td>{{ channel.签派回告 }}</td>
              <td>{{ channel.confirmation ? `#${channel.confirmation.id} ${channel.confirmation.确认状态}` : '—' }}</td>
              <td class="row-actions">
                <button class="link" type="button" :disabled="busy" :data-testid="`deliver-${roundRow.轮次}-${channel.发布渠道}`" @click="deliver(roundRow, channel)">送达</button>
                <button class="link" type="button" :disabled="busy" :data-testid="`accept-${roundRow.轮次}-${channel.发布渠道}`" @click="confirmChannel(roundRow, channel, '受理')">签派受理</button>
                <button class="link" type="button" :disabled="busy" :data-testid="`finish-${roundRow.轮次}-${channel.发布渠道}`" @click="confirmChannel(roundRow, channel, '办结')">签派办结</button>
                <button class="link danger" type="button" :disabled="busy" :data-testid="`recall-${roundRow.轮次}-${channel.发布渠道}`" @click="submitRecall(roundRow, channel)">撤销本轮本渠道</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-if="!(workspace?.rounds || []).length" class="empty-state">尚未发起发布轮次，可先发起第 1 轮发布。</p>
    </section>

    <section class="panel" data-testid="vouchers">
      <h3>撤销处理凭证</h3>
      <table class="data-table">
        <thead>
          <tr>
            <th>凭证</th><th>轮次</th><th>渠道</th><th>处理状态</th><th>冲突说明</th>
            <th>原轮回执</th><th>文案快照</th><th>裁定意见</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="voucher in workspace?.vouchers || []" :key="voucher.id" :data-testid="`voucher-${voucher.id}`" :data-status="voucher.处理状态">
            <td>#{{ voucher.id }}</td>
            <td>第{{ voucher.轮次 }}轮</td>
            <td>{{ voucher.发布渠道 }}</td>
            <td>{{ voucher.处理状态 }}</td>
            <td>{{ voucher.冲突说明 || '—' }}</td>
            <td>
              <template v-if="voucher.原轮回执 && voucher.原轮回执.确认ID">
                确认#{{ voucher.原轮回执.确认ID }} · {{ voucher.原轮回执.确认状态 }} · {{ voucher.原轮回执.回执结果 || '—' }}
              </template>
              <template v-else>—</template>
            </td>
            <td class="snapshot">{{ voucher.文案快照 || '—' }}</td>
            <td>{{ voucher.裁定意见 || '—' }}</td>
            <td class="row-actions">
              <button class="link" type="button" :disabled="busy" :data-testid="`verify-${voucher.id}`" @click="verifyVoucher(voucher)">核对渠道</button>
              <button class="link" type="button" :disabled="busy" :data-testid="`confirm-${voucher.id}`" @click="confirmVoucher(voucher)">确认撤销</button>
              <button class="link" type="button" :disabled="busy" :data-testid="`resolve-${voucher.id}-revoke`" @click="resolveVoucher(voucher, '确认撤销')">裁定撤销</button>
              <button class="link" type="button" :disabled="busy" :data-testid="`resolve-${voucher.id}-keep`" @click="resolveVoucher(voucher, '保留原通知')">保留原通知</button>
            </td>
          </tr>
          <tr v-if="!(workspace?.vouchers || []).length">
            <td colspan="9" class="empty-state">暂无撤销处理凭证</td>
          </tr>
        </tbody>
      </table>
    </section>

    <section class="panel" data-testid="escalation">
      <h3>升级申请</h3>
      <div class="escalation-form">
        <label>
          <span>目标等级</span>
          <select v-model="escalationLevel" data-testid="escalation-level">
            <option v-for="level in levels" :key="level" :value="level">{{ level }}</option>
          </select>
        </label>
        <button class="btn" type="button" :disabled="busy" data-testid="escalation-submit" @click="requestEscalation">提交升级申请</button>
        <span class="muted">撤销未办结时只登记申请，不切换发布状态</span>
      </div>
      <ul class="escalation-list">
        <li v-for="item in workspace?.escalations || []" :key="item.id">
          申请#{{ item.id }} · {{ item.申请等级 }} · {{ item.申请状态 }}
          <span v-if="item.阻塞凭证" class="muted">（阻塞：{{ item.阻塞凭证 }}）</span>
        </li>
        <li v-if="!(workspace?.escalations || []).length" class="muted">暂无升级申请</li>
      </ul>
    </section>

    <footer class="page-foot">
      <span>撤销只作用于本轮发布和指定渠道，其它轮次通知不受影响</span>
      <span v-if="noticeMessage" class="notice-text" data-testid="page-notice">{{ noticeMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'

import {
  actOnRoute,
  loadRouteWorkspace,
  type PublicationRound,
  type RecallVoucher,
  type RouteChannel,
  type RouteWorkspace,
} from '@/api/backend-service'

const props = defineProps<{ alertId: string }>()
const alertId = Number(props.alertId)
const workspace = ref<RouteWorkspace | null>(null)
const readiness = ref<RouteWorkspace['readiness'] | null>(null)
const alert = ref<RouteWorkspace['alert'] | null>(null)
const errorMessage = ref('')
const noticeMessage = ref('')
const busy = ref(false)
const escalationLevel = ref('红色')
const levels = ['黄色', '橙色', '红色']

async function reload() {
  try {
    const payload = await loadRouteWorkspace(alertId)
    workspace.value = payload
    readiness.value = payload.readiness
    alert.value = payload.alert
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '航线通知状态读取失败'
  }
}

async function run(path: string, body: Record<string, unknown> = {}) {
  busy.value = true
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const result = await actOnRoute<{ message?: string }>(path, body)
    noticeMessage.value = result?.message ?? ''
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作未受理'
  } finally {
    busy.value = false
  }
}

function deliver(roundRow: PublicationRound, channel: RouteChannel) {
  void run('/delivery', { alert_id: alertId, round_id: roundRow.id, channel: channel.发布渠道 })
}

function confirmChannel(roundRow: PublicationRound, channel: RouteChannel, action: string) {
  void run('/confirmations', { alert_id: alertId, round_id: roundRow.id, channel: channel.发布渠道, action })
}

function submitRecall(roundRow: PublicationRound, channel: RouteChannel) {
  void run('/recalls', { alert_id: alertId, round_id: roundRow.id, channel: channel.发布渠道 })
}

function verifyVoucher(voucher: RecallVoucher) {
  void run(`/recalls/${voucher.id}/verify`)
}

function confirmVoucher(voucher: RecallVoucher) {
  void run(`/recalls/${voucher.id}/confirm`)
}

function resolveVoucher(voucher: RecallVoucher, decision: string) {
  void run(`/recalls/${voucher.id}/resolve`, { decision, opinion: decision === '确认撤销' ? '撤销成立' : '保留原轮通知' })
}

function requestEscalation() {
  void run(`/${alertId}/escalations`, { new_level: escalationLevel.value })
}

function startNewRound() {
  if (!readiness.value?.can_switch) {
    errorMessage.value = readiness.value?.reason || '发布状态暂不能切换'
    return
  }
  // 有已受理的升级申请就按升级发布，否则原等级开启新一轮
  const hasGrantedEscalation = (workspace.value?.escalations || []).some(
    (item) => item.申请状态 !== '待裁定撤销',
  )
  void run(`/${alertId}/status`, {
    target: '已发布',
    action: hasGrantedEscalation ? '升级预警' : '发起新一轮',
  })
}

onMounted(reload)
</script>

<style scoped>
.readiness { display: flex; gap: 12px; align-items: baseline; padding: 10px 12px; border-radius: 8px; margin-bottom: 12px; border: 1px solid var(--border); background: #fff; }
.readiness.ok { border-color: #22c55e; background: #f0fdf4; }
.readiness.blocked { border-color: #f59e0b; background: #fffbeb; }
.panel { background: #fff; border: 1px solid var(--border); border-radius: 8px; padding: 12px; margin-bottom: 12px; }
.panel h3 { margin: 0 0 10px; font-size: 14px; }
.round-card { border: 1px dashed var(--border); border-radius: 8px; padding: 10px; margin-bottom: 10px; }
.round-head { display: flex; gap: 8px; align-items: center; margin-bottom: 6px; }
.round-content { margin: 0 0 8px; font-size: 13px; color: #334155; }
.tag { font-size: 12px; padding: 1px 8px; border-radius: 999px; background: #eef2f7; }
.tag.current { background: #dbeafe; color: #1d4ed8; }
.muted { color: var(--muted); font-size: 12px; }
.snapshot { max-width: 260px; color: var(--muted); }
.link.danger { color: #b42318; }
.escalation-form { display: flex; gap: 10px; align-items: flex-end; margin-bottom: 8px; }
.escalation-form label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.escalation-form select { padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; }
.escalation-list { margin: 0; padding-left: 18px; font-size: 13px; }
.notice-text { color: #047857; }
</style>
