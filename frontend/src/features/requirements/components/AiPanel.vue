<script setup lang="ts">
import { computed, ref, watchEffect } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import { usePreviewStore } from '../../preview/store'
import type { Requirement } from '../domain'

/* AI product-manager assistant (simulated in preview). Eight capabilities, each producing a draft
 * the user may edit before adopting. Adoption is granular: a section chip inserts only that section
 * into the document; 全部采纳 writes every section; 放弃 discards the draft. Nothing here calls an
 * agent or writes to ZenTao. */
export type AiKind = 'organize' | 'scenarios' | 'missing' | 'acceptance' | 'prompt' | 'split' | 'cases' | 'progress'
const props = defineProps<{ icons: Record<string, string>; req: Requirement; kinds: AiKind[]; compact?: boolean }>()
const emit = defineEmits<{
  adopt: [section: string, text: string]
  adoptAll: [text: string]
  adoptSplit: []
}>()
const store = usePreviewStore()
const KIND_LABEL: Record<AiKind, string> = {
  organize: '整理需求', scenarios: '补充场景', missing: '查找遗漏', acceptance: '生成验收条件',
  prompt: '生成设计提示词', split: 'AI 建议拆分', cases: '生成测试用例', progress: '汇总进度'
}
const open = ref(!props.compact)
const draft = ref('')
watchEffect(() => { draft.value = store.ai.text })

/* Split the AI draft into its markdown sections so each can be adopted on its own. */
const sections = computed(() => {
  const out: { title: string; body: string; key: string }[] = []
  const re = /^##+\s+(.+)$/gm
  let m: RegExpExecArray | null, start = 0
  const text = draft.value
  while ((m = re.exec(text))) {
    const last = out[out.length - 1]
    if (last) last.body = text.slice(start, m.index).trim()
    const title = (m[1] || '').trim()
    out.push({ title, body: '', key: title })
    start = m.index + m[0].length
  }
  const tail = out[out.length - 1]
  if (tail) tail.body = text.slice(start).trim()
  else if (text.trim()) out.push({ title: 'AI 建议', body: text.trim(), key: 'ai' })
  return out
})
/* Which document section a draft section maps to (by its Chinese heading). */
const SECTION_KEY: Record<string, string> = {
  需求背景: 'background', 业务目标: 'goal', 用户场景: 'scenarios', 功能说明: 'features', 页面及交互说明: 'pages',
  业务规则: 'rules', 异常场景: 'exceptions', 验收条件: 'acceptance', 附件及关联文档: 'attachments'
}
function sectionFor(title: string) { return SECTION_KEY[title] || '' }
const editing = ref(false)
const edited = ref('')
const shown = computed(() => editing.value ? edited.value : draft.value)
function startEdit() { edited.value = draft.value; editing.value = true }
function applyEdit() { draft.value = edited.value; editing.value = false }
</script>
<template>
  <aside class="ai-panel" :class="{ compact, open }">
    <header class="between">
      <h3><BaseIcon :path="icons.ai || ''" /> AI 产品经理助手</h3>
      <button type="button" class="mini" title="收起" @click="open = !open"><BaseIcon :path="icons.switch || ''" /></button>
    </header>
    <div v-if="!open" class="ai-collapsed">
      <button v-for="k in kinds" :key="k" type="button" class="chip" @click="store.runAi(k, req)">{{ KIND_LABEL[k] }}</button>
    </div>
    <div v-else class="ai-body">
      <div class="ai-kinds">
        <button v-for="k in kinds" :key="k" type="button" class="chip" :class="{ active: store.ai.kind === k }" :disabled="store.ai.running" @click="store.runAi(k, req)">
          {{ KIND_LABEL[k] }}<span v-if="store.ai.running && store.ai.kind === k" class="spinner"></span>
        </button>
      </div>
      <p v-if="store.ai.running" class="muted ai-hint">正在生成{{ KIND_LABEL[store.ai.kind as AiKind] || '' }}…</p>
      <div v-else-if="draft" class="ai-result">
        <div class="between">
          <strong>{{ KIND_LABEL[store.ai.kind as AiKind] || '结果' }}</strong>
          <span class="row-actions">
            <button type="button" class="quiet" @click="store.runAi(store.ai.kind, req)">重新生成</button>
            <button type="button" class="quiet" @click="startEdit">编辑</button>
            <button type="button" class="quiet" @click="store.discardAi()">放弃</button>
          </span>
        </div>
        <div v-if="editing" class="ai-edit">
          <textarea data-vue="1" rows="14" v-model="edited"></textarea>
          <div class="between"><span class="muted">可直接修改生成结果</span>
            <span><button type="button" class="quiet" @click="editing = false">取消</button>
              <button type="button" class="primary" @click="applyEdit">使用修改后的内容</button></span></div>
        </div>
        <template v-else>
          <pre class="ai-text">{{ shown }}</pre>
          <div v-if="store.ai.kind === 'split'" class="between">
            <span class="muted">可在「拆分任务」中逐条编辑后提交</span>
            <button type="button" class="primary" @click="emit('adoptSplit')">按建议填入拆分</button>
          </div>
          <div v-else-if="store.ai.kind !== 'progress'" class="ai-sections">
            <button v-for="s in sections" :key="s.key" type="button" class="chip adopt" :disabled="!sectionFor(s.title)" :title="sectionFor(s.title) ? `采纳到「${s.title}」` : '该段落没有对应的文档栏目'" @click="sectionFor(s.title) && emit('adopt', sectionFor(s.title), s.body)">
              采纳：{{ s.title }}
            </button>
            <button type="button" class="chip adopt all" @click="emit('adoptAll', draft)">全部采纳</button>
          </div>
        </template>
      </div>
      <p v-else class="muted ai-hint">选择一种能力生成草稿；结果可编辑、局部采纳或放弃，不会覆盖原文，也不会写入禅道。</p>
    </div>
  </aside>
</template>
