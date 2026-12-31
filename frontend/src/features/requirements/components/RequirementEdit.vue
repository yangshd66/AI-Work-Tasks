<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import MarkdownBody from '../../chat/components/MarkdownBody.vue'
import AiPanel from './AiPanel.vue'
import PreflightDialog from './PreflightDialog.vue'
import { useRequirements } from '../context'
import { DOC_SECTIONS, REQ_STAGES, STAGE_LABEL, missingForSubmit, type Requirement, type RequirementDoc } from '../domain'

/* 独立的需求编辑页. Basics (8 fields) + the nine document sections with a Markdown side-by-side
 * preview. Drafts autosave into the current store on change (in memory); leaving with unsaved
 * changes asks first; a failed save keeps the input. After handoff the save bumps the version and
 * records the previous document so downstream roles see a「请重新确认」entry. */
const props = defineProps<{ icons: Record<string, string>; reqId: string }>()
const emit = defineEmits<{ close: []; saved: [] }>()
const store = useRequirements()
const source = computed(() => store.requirements.find(r => r.id === props.reqId) || null)
const draft = computed(() => store.drafts[props.reqId] || null)
const revision = ref(draft.value?.updatedAt ?? source.value?.updatedAt)
const locked = computed(() => store.live && (source.value?.archived || source.value?.stage === 'done'))
const outdated = computed(() => store.live && !!source.value && revision.value !== source.value.updatedAt)

/* Local editable copies seeded from the requirement or the stored draft. */
const basics = ref(pickBasics(source.value, draft.value))
const doc = ref<RequirementDoc>({ ...(draft.value?.doc || source.value?.doc || emptyDoc()) })
const active = ref<keyof RequirementDoc>(DOC_SECTIONS[0]?.key || 'background')
const saving = ref(false)
const saveError = ref('')
const dirty = ref(!!draft.value)
const checking = ref(false)
const forward = computed(() => store.live && source.value && !dirty.value && !outdated.value
  ? store.optionsFor(source.value, store.role).find(o => o.kind !== 'reject') : undefined)

function emptyDoc(): RequirementDoc { return { background: '', goal: '', scenarios: '', features: '', pages: '', rules: '', exceptions: '', acceptance: '', attachments: '' } }
function pickBasics(r: Requirement | null, d: Partial<Requirement> | null | undefined) {
  const initial = store.live ? store.products.find(p => p.id === store.filters.product) : store.products[0]
  return {
    title: d?.title ?? r?.title ?? '', productId: d?.productId ?? r?.productId ?? initial?.id ?? '',
    projectId: d?.projectId ?? r?.projectId ?? (store.live ? '' : initial?.executions[0]?.id || ''),
    source: d?.source ?? r?.source ?? '客户反馈', priority: d?.priority ?? r?.priority ?? 3, owner: d?.owner ?? r?.owner ?? store.actor,
    due: d?.due ?? r?.due ?? '', needsUi: d?.needsUi ?? r?.needsUi ?? true, stage: d?.stage ?? r?.stage ?? 'draft'
  }
}
function restore() {
  delete store.drafts[props.reqId]
  revision.value = source.value?.updatedAt
  basics.value = pickBasics(source.value, null)
  doc.value = { ...(source.value?.doc || emptyDoc()) }
  dirty.value = false
  saveError.value = ''
}
function discard() {
  if (confirm('放弃当前未保存的修改，重新读取已保存的内容？')) restore()
}
watch(source, () => { if (!saving.value && !dirty.value) restore() })
const executions = computed(() => store.products.find(p => p.id === basics.value.productId)?.executions || [])
function changeProduct() {
  basics.value.projectId = store.live ? '' : executions.value[0]?.id || ''
  touch()
}

function touch() {
  dirty.value = true
  store.drafts[props.reqId] = { ...basics.value, doc: { ...doc.value }, updatedAt: revision.value }
}
function onBeforeUnload(e: BeforeUnloadEvent) { if (dirty.value) { e.preventDefault(); e.returnValue = '' } }
onMounted(() => window.addEventListener('beforeunload', onBeforeUnload))
onBeforeUnmount(() => window.removeEventListener('beforeunload', onBeforeUnload))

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
  if (saving.value || store.busy || locked.value || outdated.value) return
  saveError.value = ''
  const missing = level === 'draft' ? [] : level === 'review' ? missingReview.value : missingHandoff.value
  if (missing.length) { saveError.value = `还不能${level === 'review' ? '提交评审' : '交接'}：缺少 ${missing.join('、')}。`; return }
  saving.value = true
  try {
    const key = props.reqId
    const document = { ...doc.value }
    if (store.live) {
      const previous = source.value
      if (key !== 'new' && !previous) { saveError.value = '需求已不存在，请返回列表刷新。'; return }
      const saved = await store.save(previous, document, { ...basics.value })
      if (!saved) { saveError.value = store.notice?.text || '保存失败，输入已保留。'; return }
      revision.value = saved.updatedAt
    } else {
      store.save(source.value || store.create(), document, { ...basics.value })
    }
    delete store.drafts[key]
    dirty.value = false
    if (level !== 'draft') {
      if (store.live) {
        if (forward.value) checking.value = true
        else saveError.value = '已保存，请返回详情核对当前阶段。'
        return
      }
      const target = level === 'review' ? 'review' : basics.value.needsUi ? 'ui' : 'dev'
      const ok = await store.act({ action: level === 'review' ? '提交评审' : '交接', to: target })
      if (!ok) { saveError.value = store.notice?.text || '已保存，流转未完成。'; return }
    }
    emit('saved')
  } catch (e) { saveError.value = (e as Error).message }
  finally { saving.value = false }
}
async function confirmSaved() {
  checking.value = false
  if (!store.live || !forward.value || saving.value || store.busy) return
  if (await store.act(forward.value)) emit('saved')
  else saveError.value = store.notice?.text || '已保存，流转未完成。'
}
function leavePage() {
  if (saving.value || (dirty.value && !confirm('当前修改只在本次会话暂存，确认离开？'))) return
  emit('close')
}
</script>
<template>
  <div class="page req-edit">
    <PreflightDialog v-if="checking && source && forward" :req="source" :option="forward" saved
      @close="checking = false" @accept="confirmSaved" />
    <nav class="crumbs" aria-label="面包屑">
      <button type="button" class="link" @click="leavePage">{{ source ? source.code : '新建需求' }}</button><span>/</span><span>编辑</span>
      <span v-if="afterHandoff" class="tag ui">交接后修改 · 将保存为新版本</span>
    </nav>
    <header class="between edit-head">
      <h1>{{ source?.title || '新建需求' }} <small v-if="source" class="muted">{{ STAGE_LABEL[source.stage] }}</small></h1>
      <div class="row-actions">
        <span v-if="dirty" class="muted">有未保存的修改 · 已暂存</span>
        <button v-if="dirty" type="button" class="quiet" :disabled="saving" @click="discard">放弃修改</button>
        <button type="button" class="quiet" :disabled="saving || store.busy || locked || outdated" @click="save('draft')">{{ source && source.stage !== 'draft' ? '保存修改' : '保存草稿' }}</button>
        <button v-if="source?.stage === 'draft'" type="button" class="primary" :disabled="saving || store.busy || locked || outdated" @click="save('review')">保存并提交评审</button>
        <button v-if="source?.stage === 'handoff'" type="button" class="primary" :disabled="saving || store.busy || locked || outdated" @click="save('handoff')">{{ basics.needsUi ? '保存并交接 UI' : '保存并进入研发' }}</button>
        <button type="button" class="quiet" @click="leavePage">返回</button>
      </div>
    </header>
    <p v-if="saveError" class="warning" role="alert">{{ saveError }}</p>
    <p v-if="locked" class="warning" role="alert">该需求已归档或完成，不能继续编辑。</p>
    <p v-if="outdated" class="warning" role="alert">这条需求已更新。请先复制需要保留的修改，再点击「放弃修改」读取已保存的内容。</p>
    <div v-if="!locked" :class="{ 'edit-layout': !store.live }">
      <div class="edit-main">
        <section class="edit-sec">
          <h2>基础信息</h2>
          <p v-if="store.live && !store.products.length" class="muted">本机还没有产品。可先保存草稿，再到<button type="button" class="link" :disabled="saving" @click="store.open('projects')">项目</button>同步禅道产品和项目。</p>
          <div class="form-grid">
            <label class="span2">需求名称<input :disabled="saving" data-vue="1" v-model="basics.title" @input="touch" placeholder="例：告警列表支持按级别筛选" /></label>
            <label>所属产品<select :disabled="saving" data-vue="1" v-model="basics.productId" @change="changeProduct"><option value="">请选择产品</option><option v-if="basics.productId && !store.products.some(p => p.id === basics.productId)" :value="basics.productId">原产品（已移出目录）</option><option v-for="p in store.products" :key="p.id" :value="p.id">{{ p.name }}</option></select></label>
            <label>所属项目<select data-vue="1" v-model="basics.projectId" :disabled="saving || (!executions.length && !basics.projectId)" @change="touch"><option value="">{{ basics.productId ? '请选择项目' : '请先选择产品' }}</option><option v-if="basics.projectId && !executions.some(e => e.id === basics.projectId)" :value="basics.projectId">原项目（已移出目录）</option><option v-for="e in executions" :key="e.id" :value="e.id">{{ e.name }}</option></select></label>
            <label>优先级<select :disabled="saving" data-vue="1" v-model.number="basics.priority" @change="touch"><option :value="1">P1 · 最高</option><option :value="2">P2 · 较高</option><option :value="3">P3 · 普通</option><option :value="4">P4 · 较低</option></select></label>
            <label>负责人<input :disabled="saving" data-vue="1" v-model="basics.owner" @input="touch" /></label>
            <label>需求来源<input v-if="store.live" :disabled="saving" data-vue="1" v-model="basics.source" @input="touch" /><select v-else data-vue="1" v-model="basics.source" @change="touch"><option>客户反馈</option><option>内部规划</option><option>运维反馈</option><option>竞品分析</option></select></label>
            <label>计划完成<input :disabled="saving" data-vue="1" type="date" v-model="basics.due" @input="touch" /></label>
            <label class="check"><input type="checkbox" data-vue="1" v-model="basics.needsUi" :disabled="saving || (store.live && afterHandoff)" @change="touch" /><span>需要 UI 设计</span></label>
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
                <span class="muted">{{ (doc[active] || '').length }} 字</span></div>
              <div class="doc-split">
                <textarea :disabled="saving" data-vue="1" v-model="doc[active]" @input="touch" rows="16" placeholder="在此输入 Markdown…"></textarea>
                <div class="doc-preview markdown"><MarkdownBody v-if="doc[active]" :source="doc[active]" /><p v-else class="muted">预览区域</p></div>
              </div>
            </div>
          </div>
        </section>
      </div>
      <AiPanel v-if="!store.live" :icons="icons" :req="{ ...(source || {}), doc, title: basics.title } as Requirement" :kinds="['organize', 'scenarios', 'missing', 'acceptance']" @adopt="adopt" @adopt-all="adoptAll" />
    </div>
  </div>
</template>
