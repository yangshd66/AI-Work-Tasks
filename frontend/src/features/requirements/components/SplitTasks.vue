<script setup lang="ts">
import { computed, ref } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import { useRequirements } from '../context'
import { TASK_KIND_LABEL, type Requirement, type SplitTask, type TaskKind } from '../domain'

/* 需求拆分和分派. Starts from the existing split tasks, falls back to the rule-based suggestion,
 * and lets the product manager edit every column before a preview → submit. Tasks the requirement
 * does not need (UI for a backend-only requirement) are dropped on submit, never silently here. */
const props = defineProps<{ icons: Record<string, string>; req: Requirement }>()
const emit = defineEmits<{ close: []; submitted: [] }>()
const store = useRequirements()
const KINDS: TaskKind[] = ['ui', 'frontend', 'backend', 'test']
const PEOPLE: Record<TaskKind, string[]> = { ui: ['陈默'], frontend: ['赵一', '李晴'], backend: ['孙敏', '吴迪'], test: ['周琪', '冯雪'] }
const revision = props.req.updatedAt
const existing = computed(() => store.tasksOf(props.req.id))
const rows = ref<SplitTask[]>(existing.value.length ? existing.value.map(t => ({ ...t, deliverables: [...t.deliverables] })) : suggest())
const preview = ref(false)
const submitting = ref(false)
const error = ref('')
const linked = computed(() => store.live && existing.value.some(t => t.remoteId || t.publishId))
const locked = computed(() => store.live && (linked.value || props.req.archived || props.req.stage === 'done' ||
  store.bugsOf(props.req.id).length > 0 || store.casesOf(props.req.id).length > 0 ||
  existing.value.some(t => t.status !== 'pending' || t.deliverables.length > 0)))

function suggest(): SplitTask[] {
  if (store.live) return fallbackRows()
  const suggestions = store.ai.kind === 'split' && store.ai.text ? fromAi(store.ai.text) : fallbackRows()
  return suggestions.map(row => ({ ...row, owner: PEOPLE[row.kind][0] || '' }))
}
function suggestWithAi() { if (!store.live) store.runAi('split', props.req) }
function fallbackRows(): SplitTask[] {
  const base = { reqId: props.req.id, owner: '', estimate: 8, start: '', end: props.req.due, dependsOn: [] as string[], acceptance: props.req.doc.acceptance.split('\n')[0] || '', status: 'pending' as const, deliverables: [] as { label: string; url: string; version?: string }[] }
  const out: SplitTask[] = []
  if (props.req.needsUi) out.push({ ...base, id: 'ui', kind: 'ui', title: `${props.req.title} · UI 设计`, note: props.req.doc.pages, estimate: 16 })
  out.push({ ...base, id: 'fe', kind: 'frontend', title: `${props.req.title} · 前端`, note: `按「页面及交互说明」实现：${props.req.doc.pages.slice(0, 200)}`, estimate: 16, dependsOn: props.req.needsUi ? ['ui'] : [] })
  out.push({ ...base, id: 'be', kind: 'backend', title: `${props.req.title} · 后端`, note: `按「业务规则」实现接口与数据：${props.req.doc.rules.slice(0, 200)}`, estimate: 12 })
  out.push({ ...base, id: 'qa', kind: 'test', title: `${props.req.title} · 测试`, note: `按验收条件设计用例并回归：${props.req.doc.acceptance.slice(0, 200)}`, estimate: 8, dependsOn: ['fe', 'be'] })
  return out
}
/* Parse the AI suggestion table back into editable rows. */
function fromAi(text: string): SplitTask[] {
  const rows = fallbackRows()
  const lines = text.split('\n').filter(l => l.startsWith('|') && !l.includes('---') && !l.includes('类型'))
  return rows.map((r, i) => { const cells = (lines[i] || '').split('|').slice(1, -1).map(s => s.trim()); return cells.length ? { ...r, title: cells[1] || r.title, estimate: parseInt(cells[2] || '', 10) || r.estimate } : r })
}
function add(kind: TaskKind) {
  rows.value.push({ id: 'n' + Math.random().toString(36).slice(2, 7), reqId: props.req.id, kind, title: `${props.req.title} · ${TASK_KIND_LABEL[kind]}`, note: '', owner: '', estimate: 8, start: '', end: props.req.due, dependsOn: [], acceptance: '', status: 'pending', deliverables: [] })
}
function remove(row: SplitTask) { rows.value = rows.value.filter(r => r.id !== row.id); rows.value.forEach(r => { r.dependsOn = r.dependsOn.filter(d => d !== row.id) }) }
/* The dependency picker lists every other row by kind label + index so it stays readable. */
function depOptions(row: SplitTask) { return rows.value.filter(r => r.id !== row.id).map(r => ({ id: r.id, label: `${TASK_KIND_LABEL[r.kind]} · ${r.title.slice(0, 18)}` })) }
function toggleDep(row: SplitTask, id: string) { row.dependsOn = row.dependsOn.includes(id) ? row.dependsOn.filter(d => d !== id) : [...row.dependsOn, id] }
/* Preview = exactly what will be created, with the UI row removed for backend-only requirements. */
const effective = computed(() => rows.value.filter(r => r.kind !== 'ui' || props.req.needsUi))
const total = computed(() => effective.value.reduce((s, r) => s + (Number(r.estimate) || 0), 0))
const missing = computed(() => effective.value.filter(r => !r.title.trim() || !r.owner.trim()).map(r => `${TASK_KIND_LABEL[r.kind]}：${r.title || '未命名'}${!r.title.trim() ? '缺少名称' : ''}${!r.owner.trim() ? '缺少负责人' : ''}`))
function close() { if (!submitting.value) emit('close') }
async function submit() {
  if (submitting.value || store.busy || locked.value || !effective.value.length) return
  error.value = ''
  if (!preview.value) { preview.value = true; return }
  if (missing.value.length) return
  if (store.live && props.req.updatedAt !== revision) {
    error.value = '这条需求已有更新，请保留当前修改，关闭后重新打开拆分。'
    return
  }
  submitting.value = true
  try {
    // Prefix new local row IDs once and apply exactly the same mapping to dependency edges.
    const previous = new Set(existing.value.map(t => t.id))
    const ids = new Map(effective.value.map(t => [t.id, previous.has(t.id) ? t.id : `${props.req.id}-${t.id}`]))
    const tasks = effective.value.map(t => ({
      ...t, id: ids.get(t.id)!, title: t.title.trim(), owner: t.owner.trim(),
      dependsOn: t.dependsOn.filter(id => ids.has(id)).map(id => ids.get(id)!)
    }))
    const result = await store.applySplit(props.req, tasks)
    if (result === false) { error.value = store.notice?.text || '拆分未保存，请重试。'; return }
    emit('submitted')
  } catch (e) { error.value = (e as Error).message }
  finally { submitting.value = false }
}
</script>
<template>
  <div class="modal-mask" data-vue="1" @click.self="close">
    <section class="dialog split-dialog" role="dialog" aria-modal="true" aria-label="拆分任务">
      <header class="between"><h2>拆分任务 · {{ req.code }}</h2>
        <button type="button" class="mini" :disabled="submitting" aria-label="关闭" @click="close"><BaseIcon :path="icons.close || ''" /></button></header>
      <p class="muted">{{ store.live ? '负责人请填写禅道账号。拆分只保存任务分工，创建禅道任务需在需求详情中另行确认。' : '手工调整或参考 AI 建议，提交前可预览。' }}</p>
      <p v-if="error" class="warning" role="alert">{{ error }}</p>
      <p v-if="linked" class="warning" role="alert">任务已关联禅道或正在等待核验，无法重新拆分。</p>
      <p v-else-if="locked" class="warning" role="alert">这条需求已归档、已完成或任务已有进度，无法再拆分。</p>
      <div v-else-if="!preview" class="split-edit">
        <table class="split-table">
          <thead><tr><th>类型</th><th>任务名称</th><th>负责人</th><th>预估(h)</th><th>计划</th><th>依赖</th><th>验收</th><th></th></tr></thead>
          <tbody>
            <tr v-for="r in rows" :key="r.id" :class="{ dim: r.kind === 'ui' && !req.needsUi }">
              <td><span class="tag" :class="r.kind">{{ TASK_KIND_LABEL[r.kind] }}</span></td>
              <td><input data-vue="1" v-model="r.title" :disabled="r.kind === 'ui' && !req.needsUi" /></td>
              <td><input v-if="store.live" data-vue="1" v-model="r.owner" placeholder="禅道账号" :aria-label="TASK_KIND_LABEL[r.kind] + '负责人禅道账号'" />
                <select v-else data-vue="1" v-model="r.owner"><option value="">待定</option><option v-for="p in PEOPLE[r.kind]" :key="p" :value="p">{{ p }}</option></select></td>
              <td><input data-vue="1" type="number" min="0" v-model.number="r.estimate" /></td>
              <td class="range"><input data-vue="1" type="date" v-model="r.start" /><span>→</span><input data-vue="1" type="date" v-model="r.end" /></td>
              <td><details class="dep"><summary data-vue="1">{{ r.dependsOn.length ? r.dependsOn.length + ' 项' : '无' }}</summary>
                <label v-for="o in depOptions(r)" :key="o.id" class="check"><input type="checkbox" data-vue="1" :checked="r.dependsOn.includes(o.id)" @change="toggleDep(r, o.id)" />{{ o.label }}</label></details></td>
              <td><input data-vue="1" v-model="r.acceptance" placeholder="验收标准" /></td>
              <td><button type="button" class="mini" title="删除" @click="remove(r)"><BaseIcon :path="icons.trash || ''" /></button></td>
            </tr>
          </tbody>
        </table>
        <div class="between split-foot">
          <span class="row-actions">
            <button v-for="k in KINDS.filter(k => k !== 'ui' || req.needsUi)" :key="k" type="button" class="quiet" @click="add(k)"><BaseIcon :path="icons.plus || ''" />{{ TASK_KIND_LABEL[k] }}</button>
          </span>
          <span><button v-if="!store.live" type="button" class="quiet" @click="suggestWithAi">AI 重新建议</button>
            <button type="button" class="primary" :disabled="!effective.length" @click="submit">预览并提交</button></span>
        </div>
      </div>
      <div v-else class="split-preview">
        <h3>提交前预览</h3>
        <ul class="preview-list">
          <li v-for="r in effective" :key="r.id"><span class="tag" :class="r.kind">{{ TASK_KIND_LABEL[r.kind] }}</span><strong>{{ r.title }}</strong>
            <span class="muted">{{ r.owner || '待定' }} · {{ r.estimate }}h · {{ r.start || '?' }} → {{ r.end || '?' }}<template v-if="r.dependsOn.length"> · 依赖 {{ r.dependsOn.map(d => TASK_KIND_LABEL[(rows.find(x => x.id === d)?.kind) || 'frontend'] + '任务').join('、') }}</template></span></li>
          <li v-if="!req.needsUi" class="muted">当前需求无需 UI 设计，已跳过该项。</li>
        </ul>
        <p class="muted">共 {{ effective.length }} 个任务，预估 {{ total }} 小时。<template v-if="rows.length !== effective.length">已忽略 {{ rows.length - effective.length }} 个不适用于该需求的任务。</template></p>
        <p v-if="missing.length" class="warning" role="alert">{{ missing.join('；') }}。请返回补齐后再提交。</p>
        <div class="between"><button type="button" class="quiet" :disabled="submitting" @click="preview = false; error = ''">返回修改</button>
          <button type="button" class="primary" :disabled="!!missing.length || submitting || store.busy" @click="submit">确认拆分（{{ effective.length }} 个任务）</button></div>
      </div>
    </section>
  </div>
</template>
