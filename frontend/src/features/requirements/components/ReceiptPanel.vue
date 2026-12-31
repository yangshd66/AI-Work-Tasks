<script setup lang="ts">
import { computed } from 'vue'
import { ROLE_META } from '../../roles'
import { RECEIPT_LABEL, REQ_STAGES, type HandoffReceipt } from '../domain'
import type { useRequirementStore } from '../store'

const props = defineProps<{
  store: ReturnType<typeof useRequirementStore>
  receipt: HandoffReceipt
  archived?: boolean
  hasDraft: boolean
}>()
const origin = computed(() => REQ_STAGES.find(s => s.key === props.receipt.origin)?.label || props.receipt.origin)
const canRespond = computed(() => !props.archived && props.receipt.role === props.store.role && !!props.receipt.mine)
const busy = computed(() => props.store.busy || props.store.loading)
const online = computed(() => props.store.sync.enabled && props.store.sync.online)
const when = (time: string) => time.replace('T', ' ').slice(0, 19)

async function refresh() {
  const store = props.store
  if (busy.value || !store.sync.enabled) return
  if (props.hasDraft && !window.confirm('刷新会同步团队目录。若交接轮次或阶段已变，未提交的内容可能无法继续使用。请先复制需要保留的草稿。继续刷新？')) return
  const current = store.requirement
  try {
    // Refresh the shared state in place. Do not remount the detail, query ZenTao or retry a write.
    await store.syncAction('team-refresh')
  } catch (e) {
    if (store.requirement === current) store.notice = { error: true, text: (e as Error).message || '刷新失败，已保留原有内容。' }
  }
}
</script>
<template>
  <section class="notice between" aria-label="本轮交接回执">
    <div class="handoff-overview">
      <p aria-live="polite">
        <strong>本轮交接 · {{ RECEIPT_LABEL[receipt.status] }}</strong>
        <span v-if="receipt.total">　{{ receipt.accepted }} / {{ receipt.total }} 人已接手</span>
        <span v-if="receipt.mine === 'accepted'">　我已接手 {{ when(receipt.acceptedAt) }}</span>
        <span v-else-if="canRespond">　待我接手</span>
      </p>
      <p>{{ receipt.sender || '交接人未知' }}<span v-if="origin">（{{ origin }}）</span> → {{ ROLE_META[receipt.role].name }}　{{ when(receipt.sentAt) }}</p>
      <small class="muted">接手和撤销仅更新团队目录中的回执，不推进需求，也不写入禅道。</small>
    </div>
    <button v-if="store.sync.enabled" type="button" class="link" :disabled="busy" @click="refresh">刷新回执</button>
    <button v-if="canRespond" type="button" :class="receipt.mine === 'pending' ? 'primary' : 'quiet'" :disabled="busy || !online"
      @click="store.setReceipt(receipt.mine === 'pending')">{{ receipt.mine === 'pending' ? '确认接手' : '撤销接手' }}</button>
  </section>
</template>
