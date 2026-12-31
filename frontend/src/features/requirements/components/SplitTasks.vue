<script setup lang="ts">
import { computed, ref } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import { useRequirements } from '../context'
import { TASK_KIND_LABEL, type Requirement, type SplitTask, type TaskKind } from '../domain'
import { extendPlan, mayDepend, missingStages, planErrors } from '../splitPlan'

const props = defineProps<{ icons: Record<string, string>; req: Requirement }>()
const emit = defineEmits<{ close: []; submitted: [] }>()
const store = useRequirements()
const KINDS: TaskKind[] = ['ui', 'frontend', 'backend', 'test']
const PEOPLE: Record<TaskKind, string[]> = { ui: ['陈默'], frontend: ['赵一', '李晴'], backend: ['孙敏', '吴迪'], test: ['周琪', '冯雪'] }
const revision = props.req.updatedAt
const existing = computed(() => store.tasksOf(props.req.id))
const rows = ref<SplitTask[]>(existing.value.map(t => ({ ...t, dependsOn: [...t.dependsOn], deliverables: [...t.deliverables] })))
const preview = ref(false)
const submitting = ref(false)
const error = ref('')
const linked = computed(() => store.live && existing.value.some(t => t.remoteId || t.publishId))
const locked = computed(() => store.live && (linked.value || props.req.archived || props.req.stage === 'done' ||
  store.bugsOf(props.req.id).length > 0 || store.casesOf(props.req.id).length > 0 ||
  existing.value.some(t => t.status !== 'pending' || t.deliverables.length > 0)))
const kinds = computed(() => KINDS.filter(k => k !== 'ui' || props.req.needsUi))
const effective = computed(() => rows.value.filter(r => kinds.value.includes(r.kind)))
const total = computed(() => effective.value.reduce((s, r) => s + (Number(r.estimate) || 0), 0))
const incomplete = computed(() => missingStages(effective.value, props.req.needsUi))
const context = computed(() => {
  const r = props.req
  const product = r.remoteProductName || (r.remoteProductId ? '产品 #' + r.remoteProductId : store.productName(r.productId))
  const project = r.remoteProjectName || (r.remoteProjectId ? '项目 #' + r.remoteProjectId : store.projectName(r.projectId))
  return [product, project].filter(s => s && s !== '—').join(' / ')
})
const errors = computed(() => planErrors(props.req, effective.value, store.live))

function add(kind?: TaskKind) {
  const previous = new Set(rows.value.map(t => t.id))
  const next = extendPlan(props.req, rows.value, kind)
  if (!store.live) {
    const lines = store.ai.kind === 'split' ? store.ai.text.split('\n').filter(l => l.startsWith('|') && !l.includes('---') && !l.includes('类型')) : []
    for (const t of next) {
      if (previous.has(t.id)) continue
      const cells = lines[kinds.value.indexOf(t.kind)]?.split('|').map(s => s.trim())
      t.title = cells?.[2] || t.title
      t.estimate = parseInt(cells?.[3] || '', 10) || t.estimate
      t.owner = PEOPLE[t.kind][0] || ''
    }
  }
  rows.value = next
}
if (!rows.value.length) add()

function remove(id: string) {
  rows.value = rows.value.filter(r => r.id !== id)
  for (const r of rows.value) r.dependsOn = r.dependsOn.filter(d => d !== id)
}
function invalidDependencies(row: SplitTask) {
  return row.dependsOn.filter(id => !effective.value.some(t => t.id === id))
}
function close() { if (!submitting.value) emit('close') }
async function submit() {
  if (submitting.value || store.busy || locked.value || !effective.value.length) return
  error.value = ''
  if (!preview.value) { preview.value = true; return }
  if (errors.value.length) return
  if (store.live && props.req.updatedAt !== revision) {
    error.value = '这条需求已有更新，请保留当前修改，关闭后重新打开拆分。'
    return
  }
  submitting.value = true
  try {
    const tasks = effective.value.map(t => ({ ...t, title: t.title.trim(), owner: t.owner.trim(), end: t.end || props.req.due }))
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
      <p v-if="error" class="warning" role="alert">{{ error }}</p>
      <p v-if="linked" class="warning" role="alert">任务已关联禅道或正在等待核验，无法重新拆分。</p>
      <p v-else-if="locked" class="warning" role="alert">这条需求已归档、已完成或任务已有进度，无法再拆分。</p>
      <template v-else>
        <div class="req-sync-row">
          <strong class="grow">产品评审 → {{ req.needsUi ? 'UI 设计 → ' : '' }}研发提测 → 测试回归 → 产品验收</strong>
          <span>{{ effective.length }} 项 · 预计 {{ total }} 小时</span>
        </div>
        <p v-if="context" class="muted">{{ context }}</p>
        <p class="muted" v-if="store.live">请填写负责人的禅道登录账号。拆分只保存分工，创建禅道任务需在需求详情另行确认。</p>
        <p v-else class="muted">预览使用示例人员，调整分工不会写入正式数据。</p>
        <p v-if="!store.live && store.ai.kind === 'split'" class="muted">{{ store.ai.running ? '正在生成建议…' : '新增或补齐任务将使用最新建议，保留已填写的内容。' }}</p>
        <p v-if="!req.needsUi" class="muted">当前需求无需 UI 设计，已跳过该项。</p>
        <p v-if="incomplete" class="warning">尚未安排{{ incomplete }}任务，可先保存现有分工。</p>
        <div v-if="!preview" class="split-edit">
          <div class="req-filters">
            <button type="button" class="quiet" :disabled="kinds.every(k => rows.some(t => t.kind === k))" @click="add()">补齐建议任务</button>
            <button v-for="k in kinds" :key="k" type="button" class="quiet" @click="add(k)"><BaseIcon :path="icons.plus || ''" />{{ TASK_KIND_LABEL[k] }}</button>
            <button v-if="!store.live" type="button" class="quiet" @click="store.runAi('split', req)">AI 重新建议</button>
            <button type="button" class="primary" :disabled="!effective.length" @click="submit">预览并提交</button>
          </div>
          <ol class="task-cards">
            <li v-for="(r, i) in effective" :key="r.id" class="task-card">
              <div class="req-sync-row">
                <span class="tag" :class="r.kind">{{ i + 1 }} · {{ TASK_KIND_LABEL[r.kind] }}</span>
                <input class="grow" data-vue="1" v-model="r.title" :aria-label="TASK_KIND_LABEL[r.kind] + '任务名称'" maxlength="200" placeholder="任务名称" />
                <input v-if="store.live" data-vue="1" v-model="r.owner" placeholder="禅道账号" :aria-label="TASK_KIND_LABEL[r.kind] + '负责人禅道账号'" maxlength="100" />
                <select v-else data-vue="1" v-model="r.owner" aria-label="示例负责人"><option value="">待定</option><option v-for="p in PEOPLE[r.kind]" :key="p" :value="p">{{ p }}</option></select>
                <button type="button" class="mini" title="删除" :aria-label="'删除第 ' + (i + 1) + ' 项'" @click="remove(r.id)"><BaseIcon :path="icons.trash || ''" /></button>
              </div>
              <details class="dep">
                <summary data-vue="1">计划与验收 · {{ r.estimate }} 小时 · {{ r.dependsOn.length }} 项依赖 · {{ r.acceptance ? '已填写验收条件' : '待补充验收条件' }}</summary>
                <div class="req-sync-row">
                  <label>预计工时<input data-vue="1" type="number" min="0" max="1000" step="1" v-model.number="r.estimate" /></label>
                  <label>计划开始<input data-vue="1" type="date" v-model="r.start" /></label>
                  <label>计划截止<input data-vue="1" type="date" v-model="r.end" /></label>
                </div>
                <div class="doc-split">
                  <label>任务说明<textarea data-vue="1" v-model="r.note" rows="3" maxlength="2000" placeholder="说明交付范围和注意事项"></textarea></label>
                  <label>验收条件<textarea data-vue="1" v-model="r.acceptance" rows="3" maxlength="2000" placeholder="写明可验证的结果"></textarea></label>
                </div>
                <div class="req-sync-row">
                  <span class="muted">前置任务</span>
                  <label v-for="o in effective.filter(t => mayDepend(r, t) || r.dependsOn.includes(t.id))" :key="o.id" class="check">
                    <input type="checkbox" data-vue="1" :value="o.id" v-model="r.dependsOn" />
                    {{ TASK_KIND_LABEL[o.kind] }} · {{ o.title.slice(0, 28) }}
                  </label>
                  <button v-for="id in invalidDependencies(r)" :key="id" type="button" class="quiet"
                    @click="r.dependsOn = r.dependsOn.filter(d => d !== id)">移除失效依赖 {{ id }}</button>
                  <span v-if="!r.dependsOn.length && !effective.some(t => mayDepend(r, t))" class="muted">暂无可选任务</span>
                </div>
              </details>
            </li>
          </ol>
        </div>
        <div v-else class="split-preview">
          <h3>提交前预览</h3>
          <p v-for="issue in errors" :key="issue" class="warning" role="alert">{{ issue }}</p>
          <ul class="task-cards">
            <li v-for="(r,i) in effective" :key="r.id" class="task-card">
              <strong>{{ i + 1 }} · {{ TASK_KIND_LABEL[r.kind] }} · {{ r.title }}</strong>
              <span class="muted">{{ r.owner || '待定' }} · {{ r.estimate }} 小时 · {{ r.start || '未定' }} → {{ r.end || req.due || '未定' }}</span>
              <p v-if="r.dependsOn.length">前置任务　{{ r.dependsOn.map(d => effective.find(x => x.id === d)?.title || '已移除').join('、') }}</p>
              <p v-if="r.note">任务说明　{{ r.note }}</p>
              <p>验收条件　{{ r.acceptance || '待补充' }}</p>
            </li>
          </ul>
          <div class="between split-foot"><button type="button" class="quiet" :disabled="submitting" @click="preview = false; error = ''">返回修改</button>
            <button type="button" class="primary" :disabled="!!errors.length || submitting || store.busy" @click="submit">确认拆分（{{ effective.length }} 个任务）</button></div>
        </div>
      </template>
    </section>
  </div>
</template>
