<script setup lang="ts">
import { computed, ref } from 'vue'
import { useDevelopmentStore } from '../store'
import { DELIVERY_NAMES, EVENT_NAMES } from '../selectors'
import type { EventKind, RecordEvent } from '../types'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import { useIcons } from '../../../shared/composables/useIcons'

/** Task / Bug detail → 研发记录. Timeline grouped by day with per-event source; filter by kind or text;
 * pending deliveries and manual links are secondary and therefore folded. */
const store = useDevelopmentStore()
const icons = useIcons()
const KINDS: EventKind[] = ['commit', 'merge_request', 'session', 'verification', 'hours', 'zentao', 'note']
const showAll = ref(6)

const shown = computed(() => store.timeline.slice(0, showAll.value))
const more = computed(() => Math.max(0, store.timeline.length - showAll.value))

function toggle(kind: EventKind) {
  const next = store.filters.kinds.includes(kind) ? store.filters.kinds.filter(k => k !== kind) : [...store.filters.kinds, kind]
  store.filters.kinds = next
}
function name(event: RecordEvent) {
  if (event.kind === 'merge_request') return `!${event.id} ${event.title}`
  if (event.kind === 'commit') return `${event.id.slice(0, 10)} ${event.title}`
  if (event.kind === 'hours') return `${event.title || '工时'} · ${event.hours ?? ''} 小时${event.status === 'draft' ? '（草稿）' : ''}`
  return event.title || event.id
}
function sourceName(event: RecordEvent) {
  return { git: 'Git', gitlab: 'GitLab', chat: 'AI 会话', zentao: '禅道', hours: '工时', user: '人工' }[event.source] || event.source
}
</script>
<template>
  <section class="card dev-record" id="dev-record">
    <header class="between">
      <div>
        <div class="byline">研发记录</div>
        <h3>{{ store.record?.name || '研发记录' }}</h3>
      </div>
      <div class="actions">
        <button type="button" class="mini" :class="{ active: store.filters.kinds.length === 0 }" @click="store.filters.kinds = []">全部</button>
        <button v-for="kind in KINDS" :key="kind" type="button" class="mini" :class="{ active: store.filters.kinds.includes(kind) }" @click="toggle(kind)">{{ EVENT_NAMES[kind] }}</button>
      </div>
    </header>
    <p v-if="store.error" class="warning">{{ store.error }}</p>
    <p v-if="store.loading" class="hint">正在读取研发记录…</p>
    <div v-else-if="!store.record?.events.length" class="empty">
      <p>还没有研发记录。关联代码目录并提交代码后，这里会自动出现提交、合并请求、AI 会话和工时。</p>
    </div>
    <template v-else>
      <div class="dev-rollup">
        <span class="chip">{{ store.record.counts.commit || 0 }} 条提交</span>
        <span class="chip">{{ store.record.counts.merge_request || 0 }} 个合并请求</span>
        <span class="chip">{{ store.record.counts.session || 0 }} 次会话</span>
        <span class="chip" :class="{ ok: store.record.delivered }">{{ store.record.delivered ? '已交付' : store.record.pending_delivery ? '待审阅' : '未交付' }}</span>
      </div>
      <div class="dev-timeline">
        <div v-for="group in shown" :key="group.day" class="dev-day">
          <div class="dev-day-head">{{ group.day }}</div>
          <div v-for="event in group.events" :key="event.kind + event.id + event.at" class="dev-event" :class="event.kind + ' ' + event.origin">
            <span class="dev-event-kind">{{ EVENT_NAMES[event.kind as EventKind] || event.kind }}</span>
            <div class="dev-event-main">
              <a v-if="event.url" :href="event.url" target="_blank" rel="noopener">{{ name(event) }}</a>
              <span v-else>{{ name(event) }}</span>
              <span v-if="event.kind === 'merge_request'" class="dev-state" :class="event.delivery">{{ DELIVERY_NAMES[event.delivery || ''] || event.state }}</span>
              <span v-if="event.kind === 'commit' && event.files?.length" class="hint">{{ event.files.slice(0, 4).join('、') }}{{ event.files.length > 4 ? ` 等 ${event.files.length} 个文件` : '' }}</span>
              <span v-else-if="event.kind === 'session' && event.agent" class="hint">{{ event.agent }}{{ event.model ? ' · ' + event.model : '' }}</span>
            </div>
            <span class="dev-source" :title="event.origin === 'manual' ? '人工记录' : '自动读取'">{{ sourceName(event) }}{{ event.origin === 'manual' ? ' · 人工' : '' }}</span>
          </div>
        </div>
      </div>
      <button v-if="more" type="button" class="text" @click="showAll += 30">显示更多（还有 {{ more }} 天）</button>
    </template>
  </section>
</template>
