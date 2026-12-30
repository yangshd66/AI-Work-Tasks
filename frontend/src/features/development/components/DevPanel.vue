<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useDevelopmentStore } from '../store'
import { developmentApi } from '../api'
import DevTimeline from './DevTimeline.vue'
import DevDelivery from './DevDelivery.vue'
import DevSummary from './DevSummary.vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import { useIcons } from '../../../shared/composables/useIcons'

/** The development block inside the task / Bug detail: a compact action row (开始 AI 开发 / 关联会话 /
 * 添加说明) above three secondary cards (研发记录 · 交付物 · AI 整理). Everything below the action row is
 * folded by default so the detail stays readable; ``open`` is set by the shell for deep links. */
const props = defineProps<{ taskKey: string; open?: string }>()
const emit = defineEmits<{ (e: 'develop', payload: { text: string; full: boolean }): void }>()
const store = useDevelopmentStore()
const icons = useIcons()
const contextOpen = ref(false)
const contextText = ref('')
const contextMissing = ref<string[]>([])
const contextFull = ref(true)
const contextLoading = ref(false)
const noteOpen = ref(false)
const noteText = ref('')

const key = computed(() => props.taskKey)
const expanded = computed(() => (name: string) => props.open === name)

async function load() {
  if (!key.value) return
  await Promise.all([store.loadRecord(key.value), store.loadPending()])
}
onMounted(() => { void nextTick().then(load) })
watch(key, load)

async function prepareContext() {
  if (!store.transport) return
  contextLoading.value = true
  store.error = ''
  try {
    const result = await developmentApi.context(store.transport, key.value, contextFull.value)
    contextText.value = result.text
    contextMissing.value = result.missing
    contextOpen.value = true
  } catch (e) {
    store.error = (e as Error).message || '组装上下文失败。'
  } finally {
    contextLoading.value = false
  }
}
function startDevelop() {
  contextOpen.value = false
  emit('develop', { text: contextText.value, full: contextFull.value })
}
async function addNote() {
  await store.addNote(noteText.value)
  noteText.value = ''
  noteOpen.value = false
}
</script>
<template>
  <div class="dev-panel">
    <div class="dev-actions">
      <button type="button" class="primary" :disabled="contextLoading" @click="prepareContext"><BaseIcon :path="icons.sparkle || icons.code || ''" />开始 AI 开发</button>
      <button type="button" data-action="task-chat" :data-id="key"><BaseIcon :path="icons.terminal || ''" />关联会话</button>
      <button type="button" @click="noteOpen = !noteOpen"><BaseIcon :path="icons.note || icons.edit || ''" />添加说明</button>
      <span v-if="store.record?.delivered" class="chip ok">已交付</span>
      <span v-else-if="store.pending.length" class="chip warn">{{ store.pending.length }} 项待核对</span>
    </div>
    <form v-if="noteOpen" class="dev-note" @submit.prevent="addNote">
      <textarea v-model="noteText" rows="2" placeholder="记录没有体现在代码里的工作：联调、沟通、排查结论等（会进入研发记录和工时建议）" maxlength="2000" />
      <div class="actions"><button type="button" class="text" @click="noteOpen = false">取消</button><button type="submit" class="mini">保存说明</button></div>
    </form>
    <p v-if="store.error" class="warning">{{ store.error }}</p>
    <p v-if="store.notice" class="hint dev-notice">{{ store.notice }}</p>
    <details class="dev-fold" :open="expanded('record')">
      <summary>研发记录 <span class="hint">{{ store.record?.counts.commit || 0 }} 条提交 · {{ store.record?.counts.merge_request || 0 }} 个合并请求 · {{ store.record?.counts.session || 0 }} 次会话</span></summary>
      <DevTimeline />
    </details>
    <details class="dev-fold" :open="expanded('delivery')">
      <summary>交付物 <span class="hint">{{ store.record?.delivered ? '已合并' : store.pending.length ? store.pending.length + ' 项待核对' : '尚无合并请求' }}</span></summary>
      <DevDelivery />
    </details>
    <details class="dev-fold" :open="expanded('summary')">
      <summary>AI 整理工作成果</summary>
      <DevSummary />
    </details>
    <dialog v-if="contextOpen" class="confirm dev-context" open @cancel="contextOpen = false">
      <form method="dialog" @submit.prevent="startDevelop">
        <h3>开始 AI 开发</h3>
        <p class="hint">已从任务、需求、验收、分支和研发记录组装上下文。发送前可以修改；进入会话后不会自动发送。</p>
        <ul v-if="contextMissing.length" class="warning-list">
          <li v-for="m in contextMissing" :key="m">{{ m }}</li>
        </ul>
        <label class="check"><input v-model="contextFull" type="checkbox" @change="prepareContext" /> 完整上下文（含需求正文、设计、规范与近期记录）</label>
        <textarea v-model="contextText" rows="12" />
        <menu class="actions">
          <button type="button" class="text" @click="contextOpen = false">取消</button>
          <button type="submit" class="primary">进入会话</button>
        </menu>
      </form>
    </dialog>
  </div>
</template>
