<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import Pagination from '../../shared/components/Pagination.vue'
import { ROLE_META } from '../roles'
import InboxAdvice from './InboxAdvice.vue'
import { markRead, planFilters, planRows, readInbox, type Inbox, type InboxItem, type InboxKind, type InboxRuntime, type PlanFilter } from './api'

const props = defineProps<{ runtime: InboxRuntime }>()
const categories: { kind: InboxKind; label: string; empty: string }[] = [
  { kind:'todo', label:'今日待办', empty:'今天暂无待处理事项。' },
  { kind:'confirm', label:'待我确认', empty:'暂无需要你确认的交接。' },
  { kind:'message', label:'协作消息', empty:'暂无交接或变更消息。' },
  { kind:'risk', label:'风险提醒', empty:'暂无需要关注的风险。' },
  { kind:'resume', label:'继续工作', empty:'暂无可继续的工作记录。' }
]
const snapshot = shallowRef<Inbox>()
const category = ref<InboxKind>('todo')
const filter = ref<PlanFilter>('all')
const plan = computed(() => snapshot.value?.plan)
const planning = computed(() => category.value === 'todo' && !!plan.value)
const selected = computed(() => new Map((planning.value && plan.value ? planRows(plan.value, filter.value) : [])
  .map(p => [p.item.id, p])))
const onlyUnread = ref(false), limit = ref(4)
const loading = ref(false), action = ref(''), error = ref('')
const busy = computed(() => loading.value || !!action.value)
const groups = computed(() => {
  const out: Record<InboxKind, InboxItem[]> = { todo:[], confirm:[], message:[], risk:[], resume:[] }
  for (const item of snapshot.value?.items ?? []) out[item.kind].push(item)
  if (plan.value) out.todo = plan.value.rows.map(r => r.item)
  return out
})
const messages = computed(() => category.value === 'message')
const unread = computed(() => groups.value.message.filter(i => i.unread))
const rows = computed(() => planning.value ? Array.from(selected.value.values(), p => p.item)
  : messages.value && onlyUnread.value ? unread.value : groups.value[category.value])
const empty = computed(() => {
  if (planning.value && filter.value !== 'all') return '当前分类没有待办。'
  if (messages.value && onlyUnread.value) return '没有未读消息。'
  return categories.find(c => c.kind === category.value)?.empty
})
const details = ref(false)
const sourceWarning = computed(() => snapshot.value?.health.some(s => s.status !== 'ok'))
const offline = computed(() => snapshot.value?.team_enabled && !snapshot.value.online)
let stopped = false, generation = 0, queued = false, manual = false

function select(kind: InboxKind) {
  manual = true
  category.value = kind
  onlyUnread.value = false
  filter.value = 'all'
  limit.value = 4
}
function setFilter(key: PlanFilter) {
  manual = true
  filter.value = key
  limit.value = 4
}
function showMessages() { select('message') }
function apply(data: Inbox) {
  if (snapshot.value && (data.token !== snapshot.value.token || data.plan?.role !== plan.value?.role)) {
    onlyUnread.value = manual = details.value = false
    filter.value = 'all'
    limit.value = 4
  }
  snapshot.value = data
  if (!manual) category.value = categories.find(c => groups.value[c.kind].length)?.kind ?? 'todo'
  props.runtime.unread(unread.value.length)
}
function dateTime(raw: string) {
  return raw.replace('T', ' ').slice(0, 16)
}
function dateLabel(item: InboxItem) {
  if (item.target === 'hours' && item.time) return '工时日 ' + dateTime(item.time)
  if (item.kind === 'message' || item.kind === 'resume') return dateTime(item.time)
  const entry = selected.value.get(item.id)
  if (entry) return entry.due
  if (!item.due) return ''
  if (item.due === snapshot.value?.today) return '今天到期'
  return item.due < (snapshot.value?.today ?? '') ? item.due + ' 已逾期' : item.due + ' 到期'
}

async function refresh() {
  if (stopped) return
  // Shell updates may arrive during a write or its own sync callback.
  if (action.value) { queued = true; return }
  const ticket = ++generation
  loading.value = true
  error.value = ''
  try {
    const next = await readInbox(props.runtime.transport)
    if (ticket === generation) apply(next)
  } catch {
    if (ticket === generation) error.value = snapshot.value ? '读取失败，仍显示上次动态。' : '暂时无法读取工作台动态。'
  } finally {
    if (ticket === generation) loading.value = false
  }
}
async function perform(name: 'read' | 'open' | 'sync', item?: InboxItem) {
  if (busy.value || stopped) return
  // An optional recommendation may outlive the local snapshot that produced it.
  if (item && !snapshot.value?.items.some(i => i.id === item.id && i.target === item.target && i.key === item.key)) {
    error.value = '事项已变化，请重新读取后再打开。'
    return
  }
  action.value = name
  error.value = ''
  try {
    if (name === 'sync') {
      await props.runtime.sync()
      queued = true
      return
    }
    const data = snapshot.value
    if (!data) return
    const read = item ? unread.value.filter(m => m.id === item.id) : unread.value
    if (read.length) {
      const next = await markRead(props.runtime.transport, data, read.map(m => m.id))
      if (stopped) return
      apply(next)
      if (next.token !== data.token || (item && !next.items.some(i => i.id === item.id))) return
    }
    if (name === 'open' && item) await props.runtime.open(item)
  } catch {
    if (!stopped) error.value = name === 'sync' ? '同步失败。请检查禅道连接和共享目录，稍后重新同步。'
      : name === 'read' ? '未能标记已读，请刷新后重试。' : '未能打开该事项，请刷新后重试。'
  } finally {
    action.value = ''
    if (queued) { queued = false; await refresh() }
  }
}
onMounted(refresh)
onBeforeUnmount(() => { stopped = true; ++generation })
defineExpose({ refresh, showMessages })
</script>

<template>
  <section class="work-inbox" data-vue="1" aria-label="工作台动态">
    <div class="wi-panel">
      <div class="wi-tools">
        <div class="wi-tabs" role="group" aria-label="工作分类">
          <button v-for="c in categories" :key="c.kind" type="button" :aria-pressed="c.kind === category"
            @click="select(c.kind)">
            {{ c.kind === 'todo' && plan ? '今日安排' : c.label }}
            <b v-if="c.kind === 'message' && unread.length" class="wi-badge" :aria-label="unread.length + ' 条未读消息'">{{ unread.length }}</b>
            <span v-else-if="c.kind !== 'message' && groups[c.kind].length">{{ groups[c.kind].length }}</span>
          </button>
        </div>
        <div class="wi-controls">
          <small v-if="snapshot?.synced_at" :title="dateTime(snapshot.synced_at)">同步于 {{ dateTime(snapshot.synced_at) }}</small>
          <button v-if="snapshot?.health.length" type="button" class="link" :class="{'wi-issue': sourceWarning}" :aria-expanded="details"
            @click="details = !details">{{ details ? '收起详情' : '同步详情' }}</button>
          <button type="button" class="link" :disabled="busy" @click="perform('sync')">{{ action === 'sync' ? '正在同步…' : '同步工作' }}</button>
        </div>
      </div>
      <div v-if="details && snapshot?.health.length" class="wi-sources">
        <div v-for="item in snapshot.health" :key="item.source">
          <strong>{{ item.source }}</strong>
          <span :class="{ 'wi-issue':item.status !== 'ok' }">{{ item.label }} · 本次 {{ item.count }} 条</span>
          <span v-if="item.at">读取于 {{ dateTime(item.at) }}</span>
          <span>最近成功　{{ dateTime(item.lastSuccess) || '暂无记录' }}</span>
        </div>
      </div>
      <div v-if="error" class="wi-alert" role="alert">
        {{ error }}
        <button type="button" class="link" :disabled="busy" @click="refresh">重新读取</button>
      </div>
      <div v-if="offline || snapshot?.warnings.length" class="wi-alert" role="status">
        <span v-if="offline">团队目录离线，显示本机记录。</span>
        <details v-if="snapshot?.warnings.length">
          <summary>同步提示（{{ snapshot.warnings.length }}）</summary>
          <p v-for="(warning, i) in snapshot.warnings" :key="i">{{ warning }}</p>
        </details>
      </div>
      <template v-if="snapshot">
        <div v-if="planning && plan" class="wi-plan-filters" role="group" aria-label="今日安排筛选">
          <strong>{{ ROLE_META[plan.role].name }} · {{ snapshot.today.slice(5) }}</strong>
          <button v-for="[key, label] in planFilters" :key="key" type="button"
            :aria-pressed="filter === key" @click="setFilter(key)">
            {{ label }} <span>{{ planRows(plan, key).length }}</span>
          </button>
        </div>
        <InboxAdvice v-if="!error && (!plan || planning)" :snapshot="snapshot" :transport="runtime.transport"
          :filter="filter" :disabled="busy" @open="perform('open', $event)" />
        <div v-if="messages && groups.message.length" class="wi-controls wi-messages">
          <button type="button" aria-label="仅看未读" :aria-pressed="onlyUnread" @click="onlyUnread = !onlyUnread; limit = 4">仅看未读</button>
          <span>{{ unread.length }} 条未读</span>
          <button type="button" class="link" :disabled="busy || !unread.length" @click="perform('read')">全部标为已读</button>
        </div>
        <div v-for="(item,index) in rows.slice(0,limit)" :key="item.id" class="wi-row"
          :class="{ 'wi-first': planning && !index }">
          <button type="button" class="wi-open" :disabled="busy" @click="perform(item.target === 'sync' ? 'sync' : 'open', item)">
            <span class="wi-title">
              <b v-if="messages && item.unread" class="wi-dot" aria-label="未读"></b>
              <span v-if="item.reason" class="wi-reason"
                :class="{urgent: planning ? selected.get(item.id)?.flags.includes('urgent') : !messages && item.priority === 0}">{{ item.reason }}</span>
              <strong :title="item.title">{{ item.title }}</strong>
            </span>
            <span v-if="item.detail" class="wi-detail">{{ item.detail }}</span>
            <small v-if="planning || dateLabel(item)" class="wi-date">
              <b v-if="planning">{{ selected.get(item.id)?.why }}</b>
              {{ dateLabel(item) }}
            </small>
            <span class="wi-action">{{ item.action }} <span aria-hidden="true">›</span></span>
          </button>
          <button v-if="messages && item.unread" type="button" class="link wi-read" :disabled="busy"
            :aria-label="'标为已读 ' + item.title" @click="perform('read',item)">标为已读</button>
        </div>
        <p v-if="!rows.length" class="wi-empty" role="status">{{ empty }}</p>
        <Pagination :total="rows.length" :shown="limit" @more="limit += 10" />
      </template>
      <p v-else-if="loading" class="wi-empty" role="status">正在读取本机动态…</p>
    </div>
  </section>
</template>
