<script setup lang="ts">
import { computed, ref } from 'vue'
import { useDevelopmentStore } from '../store'
import type { LinkRow, PendingItem } from '../types'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import { useIcons } from '../../../shared/composables/useIcons'

/** 交付物核对: what the automatic reading found but could not attribute (待确认), the linked
 * merge requests / commits, and manual binding. Rejecting a merged-but-unnamed request or
 * binding one to this task is an explicit user action and persists (``links``). */
const store = useDevelopmentStore()
const icons = useIcons()
const kind = ref<'mr' | 'commit'>('mr')
const value = ref('')
const repo = computed(() => store.record?.repo || '')
const linked = computed(() => [
  ...(store.record?.links.mrs || []).map((r: LinkRow) => ({ ...r, kind: 'mr' })),
  ...(store.record?.links.commits || []).map((r: LinkRow) => ({ ...r, kind: 'commit' }))
])

function bind() {
  if (!value.value.trim()) return
  void store.link(kind.value, value.value.trim())
  value.value = ''
}
function unlink(row: LinkRow) { void store.link(row.kind === 'mr' ? 'mr' : 'commit', row.value, true) }
function acceptPending(item: PendingItem) { void store.link(item.kind, item.id) }
function dismissPending(item: PendingItem) { void store.link(item.kind, item.id, true) }
function label(row: LinkRow) { return row.kind === 'mr' ? `合并请求 !${row.value}` : `提交 ${row.value.slice(0, 10)}` }
</script>
<template>
  <section class="card dev-delivery" id="dev-delivery">
    <header class="between">
      <div>
        <div class="byline">交付物</div>
        <h3>{{ store.record?.delivered ? '已有已合并的交付' : store.record?.pending_delivery ? '合并请求待审阅' : '尚未交付' }}</h3>
      </div>
      <button type="button" class="text" @click="store.toggleFolded('pending')">{{ store.folded.pending ? '展开' : '收起' }}</button>
    </header>
    <div v-if="!store.folded.pending" class="stack small-gap">
      <div v-if="store.pending.length" class="dev-pending">
        <div class="byline">待确认（{{ store.pending.length }}）</div>
        <div v-for="item in store.pending" :key="item.kind + item.id" class="dev-pending-row">
          <div>
            <a v-if="item.url" :href="item.url" target="_blank" rel="noopener">{{ item.kind === 'mr' ? '合并请求' : '提交' }} {{ item.kind === 'mr' ? '!' + item.id : item.id.slice(0, 10) }}</a>
            <span> {{ item.title }}</span>
            <span class="hint">{{ item.reason }}</span>
          </div>
          <div class="actions">
            <button type="button" class="mini" @click="acceptPending(item)">属于本任务</button>
            <button type="button" class="mini quiet" @click="dismissPending(item)">不属于</button>
          </div>
        </div>
      </div>
      <div class="dev-linked">
        <div class="byline">已关联</div>
        <p v-if="!linked.length" class="hint">还没有关联的提交或合并请求。</p>
        <div v-for="row in linked" :key="row.kind + row.value" class="dev-linked-row">
          <span>{{ label(row) }}</span>
          <span class="chip">{{ row.source === 'manual' ? '人工' : '自动' }}</span>
          <button type="button" class="mini quiet" @click="unlink(row)">解除</button>
        </div>
      </div>
      <form class="dev-bind" @submit.prevent="bind">
        <select v-model="kind" aria-label="关联类型"><option value="mr">合并请求</option><option value="commit">提交</option></select>
        <input v-model="value" :placeholder="kind === 'mr' ? '合并请求编号，如 128' : '提交 SHA'" maxlength="40" />
        <button type="submit" class="mini">关联到本任务</button>
      </form>
    </div>
  </section>
</template>
