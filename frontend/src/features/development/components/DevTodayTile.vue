<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { developmentApi } from '../api'
import type { WorkspaceTransport } from '../../../api/workspaceClient'

/** 工作台「今日研发记录 + 待核对交付物」tile. Reads ``dev-pending`` once per mount (one GitLab
 * request per repo with a code source); today's records come from the task list the dashboard
 * already has, so no extra Git reading is needed here. Clicking a row opens the task detail with
 * the matching section expanded (``data-action`` → legacy dispatcher). */
type TileTask = { key: string; name?: string; updated?: string; [key: string]: unknown }
const props = defineProps<{ transport: WorkspaceTransport | null; tasks: TileTask[]; today: string }>()
const pending = ref<{ kind: string; id: string; title: string; url: string; task: string; delivery: string; reason: string }[]>([])
const loading = ref(false)
const error = ref('')
const expanded = ref(false)

async function load() {
  if (!props.transport) return
  loading.value = true
  error.value = ''
  try { pending.value = (await developmentApi.pending(props.transport)).pending || [] }
  catch (e) { error.value = (e as Error).message || '读取待核对交付物失败。' }
  finally { loading.value = false }
}
onMounted(() => { if (expanded.value) void load() })
function toggle() { expanded.value = !expanded.value; if (expanded.value && !pending.value.length) void load() }

/** Tasks touched today (by ``updated``) — a cheap hint; the detail's timeline holds the facts. */
const touchedToday = computed(() => props.tasks.filter(t => String(t.updated || '').slice(0, 10) === props.today).slice(0, 6))
const nameOf = (t: TileTask) => String(t.name ?? '')
const rejected = computed(() => pending.value.filter(p => p.delivery === 'rejected').length)
</script>
<template>
  <section class="tile dev-today">
    <div class="between">
      <h3>今日研发记录</h3>
      <button type="button" class="text" data-action="nav" data-id="reports">日报周报</button>
    </div>
    <p v-if="touchedToday.length" class="dev-today-list">
      <button v-for="t in touchedToday" :key="t.key" type="button" class="text dev-today-row" data-action="open-task-dev" :data-id="t.key">{{ nameOf(t) }}</button>
    </p>
    <p v-else class="hint">今天还没有更新过的任务。打开任务后可查看提交、合并请求、会话与工时。</p>
    <div class="between dev-pending-head">
      <strong>待核对交付物 <span v-if="pending.length" class="chip warn">{{ pending.length }}</span></strong>
      <button type="button" class="text" @click="toggle">{{ expanded ? '收起' : '展开' }}</button>
    </div>
    <p v-if="error" class="warning">{{ error }}</p>
    <p v-else-if="loading" class="hint">正在读取…</p>
    <ul v-else-if="expanded && pending.length" class="dev-pending-list">
      <li v-for="p in pending" :key="p.kind + p.id + p.task">
        <a v-if="p.url" :href="p.url" target="_blank" rel="noopener">{{ p.kind === 'mr' ? '!' + p.id : p.id.slice(0, 10) }}</a>
        <span> {{ p.title }}</span>
        <span class="hint">{{ p.reason }}</span>
      </li>
    </ul>
    <p v-else-if="expanded" class="hint">没有待核对的交付物。</p>
    <p v-else-if="rejected" class="hint">{{ rejected }} 个已关闭未合并的请求不会作为交付依据。</p>
  </section>
</template>
