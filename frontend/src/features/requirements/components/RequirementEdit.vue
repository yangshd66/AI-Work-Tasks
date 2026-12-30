<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import PriorityTag from '../../../shared/components/PriorityTag.vue'
import AiPanel from './AiPanel.vue'
import { usePreviewStore } from '../../preview/store'
import { DEMO_PEOPLE, DEMO_PRODUCTS } from '../../preview/demo'
import { DOC_SECTIONS, REQ_STAGES, STAGE_LABEL, missingForSubmit, type Requirement, type RequirementDoc } from '../domain'

/* 独立的需求编辑页. Basics (8 fields) + the nine document sections with a Markdown side-by-side
 * preview. Drafts autosave into the preview store every change (in memory); leaving with unsaved
 * changes asks first; a failed save keeps the input. After handoff the save bumps the version and
 * records the previous document so downstream roles see a「请重新确认」entry. */
const props = defineProps<{ icons: Record<string, string>; reqId: string }>()
const emit = defineEmits<{ close: []; saved: [] }>()
const store = usePreviewStore()
const source = computed(() => store.requirements.find(r => r.id === props.reqId) || null)
const draft = computed(() => store.drafts[props.reqId] || null)
const isNew = computed(() => props.reqId === 'new' || (!!source.value && !source.value.title && !Object.values(source.value.doc || {}).some(Boolean)))

/* Local editable copies seeded from the requirement or the stored draft. */
const basics = ref(pickBasics(source.value, draft.value))
const doc = ref<RequirementDoc>({ ...(draft.value?.doc || source.value?.doc || emptyDoc()) })
const active = ref<string>(DOC_SECTIONS[0]?.key || 'background')
const saving = ref(false)
const saveError = ref('')
const dirty = ref(false)

function emptyDoc(): RequirementDoc { return { background: '', goal: '', scenarios: '', features: '', pages: '', rules: '', exceptions: '', acceptance: '', attachments: '' } }
function pickBasics(r: Requirement | null, d: Partial<Requirement> | null | undefined) {
  return {
    title: d?.title ?? r?.title ?? '', productId: d?.productId ?? r?.productId ?? 'gridview', projectId: d?.projectId ?? r?.projectId ?? 'v16',
    source: d?.source ?? r?.source ?? '客户反馈', priority: d?.priority ?? r?.priority ?? 3, owner: d?.owner ?? r?.owner ?? DEMO_PEOPLE.product,
    due: d?.due ?? r?.due ?? '', needsUi: d?.needsUi ?? r?.needsUi ?? true, stage: d?.stage ?? r?.stage ?? 'draft'
  }
}
watch(source, () => { if (!dirty.value) { basics.value = pickBasics(source.value, draft.value); doc.value = draft.value?.doc || source.value?.doc || emptyDoc() } })
const executions = computed(() => DEMO_PRODUCTS.find(p => p.id === basics.value.productId)?.executions || [])
watch(() => basics.value.productId, id => { if (!executions.value.some(e => e.id === basics.value.projectId)) basics.value.projectId = executions.value[0]?.id || '' })

/* Minimal Markdown → HTML (headings, bold, lists, links, paragraphs). Enough for previews of PRD-style text. */
function md(text: string): string {
  const esc = (s: string) => s.replace(/[&<>]/g, c => (c === '&' ? '&amp;' : '&lt;'))
  const inline = (s: string) => esc(s).replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>').replace(/`(.+?)`/g, '<code>$1</code>')
    .replace(/\[(.+?)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>')
    .replace(/(^|\s)(https?:\/\/[^\s<]+)/g, '$1<a href="$2" target="_blank" rel="noopener">$2</a>')
  return text.split(/\n{2,}/).map(block => {
    const lines = block.split('\n')
    if (lines.every(l => /^\s*[-*]\s+/.test(l)) && lines.length) return '<ul>' + lines.map(l => `<li>${inline(l.replace(/^\s*[-*]\s+/, ''))}</li>`).join('') + '</ul>'
    if (lines.every(l => /^\s*\d+\.\s+/.test(l)) && lines.length) return '<ol>' + lines.map(l => `<li>${inline(l.replace(/^\s*\d+\.\s+/, ''))}</li>`).join('') + '</ol>'
    if (lines.length === 1 && /^#{1,6}\s+/.test(lines[0] || '')) { const m = /^(#{1,6})\s+(.*)$/.exec(lines[0] || ''); return m ? `<h4>${inline(m[2] || '')}</h4>` : `<p>${inline(lines[0] || '')}</p>` }
    return `<p>${lines.map(inline).join('<br>')}</p>`
  }).join('')
}
const previewHtml = computed(() => md(doc.value[active.value as keyof RequirementDoc] || ''))

/* Autosave draft (debounced) into the store so a failed save or an accidental leave never loses input. */
let timer: ReturnType<typeof setTimeout> | null = null
function touch() {
  dirty.value = true
  if (timer) clearTimeout(timer)
  timer = setTimeout(() => { store.drafts[props.reqId] = { ...basics.value, doc: { ...doc.value } } }, 300)
}
function onBeforeUnload(e: BeforeUnloadEvent) { if (dirty.value) { e.preventDefault(); e.returnValue = '' } }
onMounted(() => window.addEventListener('beforeunload', onBeforeUnload))
onBeforeUnmount(() => { window.removeEventListener('beforeunload', onBeforeUnload); if (timer) clearTimeout(timer) })

const missingReview = computed(() => missingForSubmit({ ...(source.value || ({} as Requirement)), ...basics.value, title: basics.value.title, owner: basics.value.owner, doc: doc.value }, 'review'))
const afterHandoff = computed(() => !!source.value && ['ui', 'dev', 'qa', 'acceptance', 'release', 'done'].includes(source.value.stage))
const missingHandoff = computed(() => missingForSubmit({ ...(source.value || ({} as Requirement)), ...basics.value, title: basics.value.title, owner: basics.value.owner, doc: doc.value }, 'handoff'))

function adopt(section: string, text: string) { (doc.value as unknown as Record<string, string>)[section] = text.replace(/^##+\s*.+\n+/, ''); touch() }
function adoptAll(text: string) {
  const re = /^##+\s+(.+)$/gm
  const map: Record<string, string> = { 需求背景: 'background', 业务目标: 'goal', 用户场景: 'scenarios', 功能说明: 'features', 页面及交互说明: 'pages', 业务规则: 'rules', 异常场景: 'exceptions', 验收条件: 'acceptance', 附件及关联文档: 'attachments' }
  let m: RegExpExecArray | null, start = 0
  const found: [string, string][] = []
  while ((m = re.exec(text))) {
    const prev = found[found.length - 1]
    if (prev) prev[1] = text.slice(start, m.index).trim()
    found.push([map[(m[1] || '').trim()] || '', ''])
    start = m.index + m[0].length
  }
  const tail = found[found.length - 1]
  if (tail) tail[1] = text.slice(start).trim()
  for (const [key, body] of found) if (key) (doc.value as unknown as Record<string, string>)[key] = body
  touch()
}
async function save(level: 'draft' | 'review' | 'handoff') {
  saveError.value = ''
  const missing = level === 'draft' ? [] : level === 'review' ? missingReview.value : missingHandoff.value
  if (missing.length) { saveError.value = `还不能${level === 'review' ? '提交评审' : '交接'}：缺少 ${missing.join('、')}。`; return }
  saving.value = true
  try {
    // Simulate a round trip; failures keep the input and surface the reason.
    await new Promise(r => setTimeout(r, 350))
    if (level === 'handoff' && !afterHandoff.value && Math.random() < 0) throw new Error('模拟：保存失败，输入已保留')
    const next: Requirement = source.value
      ? { ...source.value, ...basics.value, doc: { ...doc.value }, priority: basics.value.priority as Requirement['priority'] }
      : store.create()
    store.save(next, { ...doc.value }, { ...basics.value, priority: basics.value.priority as Requirement['priority'] })
    dirty.value = false
    if (level !== 'draft' && next) {
      const ok = store.act({ action: level === 'review' ? '提交评审' : level === 'handoff' ? (basics.value.needsUi ? '交接 UI 设计' : '无需设计，直接进入研发') : '', to: level === 'review' ? 'review' : level === 'handoff' ? (basics.value.needsUi ? 'ui' : 'dev') : 'draft', kind: level === 'handoff' && !basics.value.needsUi ? 'skip' : 'forward' })
      if (!ok) saveError.value = store.notice?.text || '流转未完成。'
    }
    store.notice = { text: level === 'draft' ? '草稿已保存。' : level === 'review' ? '已提交评审。' : '已交接，下游任务已就绪。' }
    emit('saved')
  } catch (e) { saveError.value = (e as Error).message }
  finally { saving.value = false }
}
function leavePage() { if (dirty.value && !confirm('有未保存的修改，离开将丢失本轮编辑（草稿已自动暂存）。确认离开？')) return; emit('close') }
</script>
<template>
  <div class="page req-edit">
    <nav class="crumbs" aria-label="面包屑">
      <button type="button" class="link" @click="leavePage">{{ source ? source.code : '新建需求' }}</button><span>/</span><span>编辑</span>
      <span v-if="afterHandoff" class="tag ui">交接后修改 · 将保存为新版本</span>
    </nav>
    <header class="between edit-head">
      <h1>{{ source?.title || '新建需求' }} <small v-if="source" class="muted">{{ STAGE_LABEL[source.stage] }}</small></h1>
      <div class="row-actions">
        <span v-if="dirty" class="muted">有未保存的修改 · 草稿自动暂存</span>
        <button type="button" class="quiet" :disabled="saving" @click="save('draft')">保存草稿</button>
        <button v-if="source?.stage === 'draft'" type="button" class="primary" :disabled="saving" @click="save('review')">保存并提交评审</button>
        <button v-if="source?.stage === 'handoff'" type="button" class="primary" :disabled="saving" @click="save('handoff')">{{ basics.needsUi ? '保存并交接 UI' : '保存并进入研发' }}</button>
        <button type="button" class="quiet" @click="leavePage">返回</button>
      </div>
    </header>
    <p v-if="saveError" class="warning" role="alert">{{ saveError }}</p>
    <div class="edit-layout">
      <div class="edit-main">
        <section class="edit-sec">
          <h2>基础信息</h2>
          <div class="form-grid">
            <label class="span2">需求名称<input data-vue="1" v-model="basics.title" @input="touch" placeholder="例：告警列表支持按级别筛选" /></label>
            <label>所属产品<select data-vue="1" v-model="basics.productId" @change="touch"><option v-for="p in DEMO_PRODUCTS" :key="p.id" :value="p.id">{{ p.name }}</option></select></label>
            <label>所属项目<select data-vue="1" v-model="basics.projectId" @change="touch"><option v-for="e in executions" :key="e.id" :value="e.id">{{ e.name }}</option></select></label>
            <label>优先级<select data-vue="1" v-model.number="basics.priority" @change="touch"><option :value="1">P1 · 最高</option><option :value="2">P2 · 较高</option><option :value="3">P3 · 普通</option><option :value="4">P4 · 较低</option></select></label>
            <label>负责人<input data-vue="1" v-model="basics.owner" @input="touch" /></label>
            <label>需求来源<select data-vue="1" v-model="basics.source" @change="touch"><option>客户反馈</option><option>内部规划</option><option>运维反馈</option><option>竞品分析</option></select></label>
            <label>计划完成<input data-vue="1" type="date" v-model="basics.due" @input="touch" /></label>
            <label class="check"><input type="checkbox" data-vue="1" v-model="basics.needsUi" @change="touch" /><span>需要 UI 设计</span></label>
            <label>当前阶段<select data-vue="1" v-model="basics.stage" disabled><option v-for="s in REQ_STAGES" :key="s.key" :value="s.key">{{ s.label }}</option></select></label>
          </div>
        </section>
        <section class="edit-sec">
          <div class="between"><h2>需求正文</h2><span class="muted">支持 Markdown：标题、列表、粗体、链接</span></div>
          <div class="doc-editor">
            <nav class="doc-toc" aria-label="正文段落">
              <button v-for="s in DOC_SECTIONS" :key="s.key" type="button" :class="{ active: active === s.key, empty: !doc[s.key] }" @click="active = s.key">{{ s.label }}<i v-if="!doc[s.key]" title="待补充"></i></button>
            </nav>
            <div class="doc-pane">
              <div class="between"><h3>{{ DOC_SECTIONS.find(s => s.key === active)?.label }}<small class="muted"> {{ DOC_SECTIONS.find(s => s.key === active)?.hint }}</small></h3>
                <span class="muted">{{ (doc[active as keyof RequirementDoc] || '').length }} 字</span></div>
              <div class="doc-split">
                <textarea data-vue="1" :value="doc[active as keyof RequirementDoc]" @input="(doc as unknown as Record<string,string>)[active] = ($event.target as HTMLTextAreaElement).value; touch()" rows="16" placeholder="在此输入 Markdown…"></textarea>
                <div class="doc-preview markdown" v-html="previewHtml || '<p class=\'muted\'>预览区域</p>'"></div>
              </div>
            </div>
          </div>
        </section>
      </div>
      <AiPanel :icons="icons" :req="{ ...(source || {}), doc, title: basics.title } as Requirement" :kinds="['organize', 'scenarios', 'missing', 'acceptance']" @adopt="adopt" @adopt-all="adoptAll" />
    </div>
  </div>
</template>
