<script setup lang="ts">
import { computed, onMounted, ref, shallowRef, watch } from 'vue'
import { useBugsStore } from '../store'
import { developmentApi } from '../../development/api'
import type { DevRecord, RecordEvent } from '../../development/types'
import { DELIVERY_NAMES, EVENT_NAMES } from '../../development/selectors'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import { useIcons } from '../../../shared/composables/useIcons'

/** Bug detail → 7.0 处理流程. Folded by default; opening it reads the development record of the
 *  task the Bug is bound to (``dev-record`` with ``bug``), so the user sees existing commits, merge
 *  requests, AI sessions and verification before asking the AI to analyse again. The analysis /
 *  fix text generated from the record is a draft the user can edit; 「写入处理记录」 only copies it
 *  into the resolve form (never writes ZenTao itself), 「开始 AI 分析」 opens the chat with the
 *  context prefilled. */
const props = defineProps<{ bugId: string; boundKey?: string; boundName?: string }>()
const emit = defineEmits<{ (e: 'develop', payload: { key: string; text: string; full: boolean }): void; (e: 'openTask', key: string): void; (e: 'fillResolve', text: string): void }>()
const bugs = useBugsStore()
const icons = useIcons()
const record = shallowRef<DevRecord | null>(null)
const loading = ref(false)
const error = ref('')
const opened = ref(false)
const planText = ref('')
const planOpen = ref(false)
const showAll = ref(6)

const key = computed(() => props.boundKey || record.value?.key || '')
const events = computed<RecordEvent[]>(() => record.value?.events || [])
const mrs = computed(() => events.value.filter(e => e.kind === 'merge_request'))
const commits = computed(() => events.value.filter(e => e.kind === 'commit'))
const sessions = computed(() => events.value.filter(e => e.kind === 'session'))
const verifications = computed(() => events.value.filter(e => e.kind === 'verification'))
const merged = computed(() => mrs.value.filter(e => e.delivery === 'delivered'))

async function load() {
  if (!bugs.transport || !props.bugId || record.value) return
  loading.value = true
  error.value = ''
  try {
    record.value = await developmentApi.recordForBug(bugs.transport, props.bugId)
    // An existing merged request that names the Bug is already the fix: prefill the plan with it
    // so the user does not submit the same change twice (需求八：识别已有修复).
    if (!planText.value && merged.value.length) planText.value = `已有已合并的修复：${merged.value.map(m => `!${m.id} ${m.title}`).join('；')}。\n`
  } catch (e) {
    error.value = (e as Error).message || '读取研发记录失败。'
  } finally {
    loading.value = false
  }
}
onMounted(() => { if (opened.value) void load() })
watch(opened, v => { if (v) void load() })
watch(() => props.bugId, () => { record.value = null; planText.value = ''; if (opened.value) void load() })

async function prepareContext() {
  if (!bugs.transport) return
  loading.value = true
  error.value = ''
  try {
    const ctx = await developmentApi.context(bugs.transport, key.value, true)
    emit('develop', { key: key.value, text: ctx.text, full: true })
  } catch (e) {
    error.value = (e as Error).message || '组装上下文失败。'
  } finally {
    loading.value = false
  }
}
/** Rule-based draft from the record: root cause candidates come from triage / fix notes, the plan from commits. */
function draft() {
  const lines: string[] = []
  const analysis = verifications.value.filter(v => v.result === 'analysis')
  if (analysis.length) lines.push(`分析：${analysis.map(a => a.title.replace(/^triage：|^fix：/, '')).join('；')}`)
  const done = commits.value.slice(0, 6).map(c => `${c.id.slice(0, 10)} ${c.title}`)
  if (done.length) lines.push(`改动：${done.join('；')}`)
  if (merged.value.length) lines.push(`修复已合并：${merged.value.map(m => `!${m.id}`).join('、')}（${merged.value.map(m => m.title).join('；')}）`)
  const pendingMr = mrs.value.filter(m => m.delivery !== 'delivered')
  if (pendingMr.length) lines.push(`待合并：${pendingMr.map(m => `!${m.id}（${DELIVERY_NAMES[m.delivery || ''] || '待审阅'}）`).join('、')}`)
  if (!lines.length) lines.push('暂无分析与改动记录，请补充。')
  planText.value = lines.join('\n')
  planOpen.value = true
}
function fillResolve() {
  if (!planText.value.trim()) return
  emit('fillResolve', planText.value.trim())
}
</script>
<template>
  <details class="bug-dev" @toggle="opened = ($event.target as HTMLDetailsElement).open">
    <summary>
      <span class="bug-dev-title"><BaseIcon :path="icons.sparkle || icons.code || ''" />AI 分析修复</span>
      <span class="hint">{{ merged.length ? `已有已合并的修复 !${merged.map(m => m.id).join(' !')}` : commits.length ? `${commits.length} 条提交 · 尚未合并` : boundKey ? '读取研发记录' : '未关联任务' }}</span>
    </summary>
    <div class="stack small-gap">
      <p v-if="error" class="warning">{{ error }}</p>
      <p v-else-if="loading" class="hint">正在读取研发记录…</p>
      <p v-else-if="!boundKey && !record" class="hint">这个 Bug 还没有关联任务。关联后可以在这里查看提交、合并请求与 AI 会话。</p>
      <template v-else>
        <div class="bug-dev-bound between">
          <p class="hint" style="margin:0">关联任务：<button v-if="boundKey" type="button" class="link" @click="emit('openTask', boundKey)">{{ boundName || boundKey }}</button><span v-else>未关联</span></p>
          <span class="actions">
            <button type="button" class="quiet" data-action="bug-bind-open" :data-id="bugId">更换关联</button>
            <button type="button" class="primary" :disabled="loading || !boundKey" @click="prepareContext">开始 AI 分析</button>
          </span>
        </div>
        <div v-if="record" class="dev-rollup">
          <span class="chip">{{ commits.length }} 条提交</span>
          <span class="chip">{{ mrs.length }} 个合并请求</span>
          <span class="chip" :class="{ ok: merged.length }">{{ merged.length ? `${merged.length} 个已合并` : '未合并' }}</span>
          <span class="chip">{{ sessions.length }} 次会话</span>
          <span v-if="record.pending.length" class="chip warn">{{ record.pending.length }} 项待核对</span>
        </div>
        <details v-if="mrs.length || record?.pending.length" class="bug-dev-sub">
          <summary>代码与合并请求</summary>
          <ul class="bug-dev-list">
            <li v-for="m in mrs" :key="'mr' + m.id">
              <a v-if="m.url" :href="m.url" target="_blank" rel="noopener">!{{ m.id }}</a><span v-else>!{{ m.id }}</span>
              <span> {{ m.title }}</span>
              <span class="dev-state" :class="m.delivery">{{ DELIVERY_NAMES[m.delivery || ''] || m.state }}</span>
              <span class="hint">{{ m.source_branch || '' }} → {{ m.target_branch || '' }}</span>
            </li>
            <li v-for="p in record?.pending || []" :key="p.kind + p.id" class="hint"> {{ p.kind === 'mr' ? '!' + p.id : p.id.slice(0, 10) }} {{ p.title }} — {{ p.reason }}</li>
          </ul>
        </details>
        <details v-if="commits.length" class="bug-dev-sub">
          <summary>提交（{{ commits.length }}）</summary>
          <ul class="bug-dev-list">
            <li v-for="c in commits.slice(0, 20)" :key="c.id"><code>{{ c.id.slice(0, 10) }}</code> {{ c.title }}<span v-if="c.files?.length" class="hint"> {{ c.files.slice(0, 3).join('、') }}{{ c.files.length > 3 ? ' 等' : '' }}</span></li>
          </ul>
        </details>
        <details class="bug-dev-sub">
          <summary>验证与步骤记录（{{ verifications.length }}）</summary>
          <p v-if="!verifications.length" class="hint">还没有验证记录。只有实际执行过的检查才会记为已验证。</p>
          <ul v-else class="bug-dev-list">
            <li v-for="v in verifications" :key="v.id">{{ v.at.slice(0, 16) }} <span class="chip">{{ v.result === 'done' ? '已提交' : v.result === 'analysis' ? '分析' : EVENT_NAMES.verification }}</span> {{ v.title }}</li>
          </ul>
        </details>
        <div class="bug-dev-plan">
          <div class="between">
            <strong>方案草稿</strong>
            <button type="button" class="text" @click="draft">从记录生成</button>
          </div>
          <textarea v-model="planText" rows="4" placeholder="根因、改动文件、验证步骤。可点「从记录生成」后修改；写入处理记录后仍需在解决表单确认。" />
          <div class="actions">
            <button type="button" class="text" :disabled="!planText.trim()" @click="fillResolve">写入处理记录</button>
            <button type="button" class="primary" data-action="bug-resolve-open" :data-id="bugId">解决 Bug</button>
          </div>
        </div>
      </template>
    </div>
  </details>
</template>
