<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import RoleAssistant from './RoleAssistant.vue'
import TeamExperience from './TeamExperience.vue'
import HandoffBrief from './HandoffBrief.vue'
import ReceiptPanel from './ReceiptPanel.vue'
import PreflightDialog from './PreflightDialog.vue'
import PriorityTag from '../../../shared/components/PriorityTag.vue'
import EmptyState from '../../../shared/components/EmptyState.vue'
import DeliverableLink from './DeliverableLink.vue'
import { useRequirements } from '../context'
import { linkedTasks, statusName } from '../sync'
import { DOC_SECTIONS, PRIORITY_LABEL, STAGE_LABEL, TASK_KIND_LABEL, TASK_STATUS_LABEL, tasksReady, type BugRecord, type SplitTask, type TransitionOption, type TestCase } from '../domain'

const props = defineProps<{ icons: Record<string, string>; reqId: string; initialTab?: string }>()
const store = useRequirements()
const TABS = ['需求详情', 'UI 设计', '研发任务', '测试验收', '流转记录'] as const
type Tab = typeof TABS[number]
const tab = ref<Tab>(TABS.find(t => t === props.initialTab) || '需求详情')
const rejecting = ref<TransitionOption | null>(null)
const note = ref('')
const delivery = ref<Record<string, string>>({})
const designLink = ref('')
const designVersion = ref('')
const newBug = ref(false)
const bugCaseId = ref('')
const submission = ref('')
const brief = ref('')
const selectedDesign = ref('')
const bugTitle = ref('')
const bugSteps = ref('')
const bugTaskId = ref('')
const bugSeverity = ref<1 | 2 | 3 | 4>(2)
const caseDraft = ref<TestCase | null>(null)
const req = computed(() => store.requirements.find(r => r.id === props.reqId) || null)
const hasDraft = computed(() => !!(submission.value || brief.value || designLink.value || designVersion.value ||
  caseDraft.value || newBug.value || note.value || Object.values(delivery.value).some(Boolean) ||
  (store.live && store.assistDrafts.has(props.reqId))))
const tasks = computed(() => store.tasksOf(props.reqId))
const blocked = computed(() => {
  if (!store.live) return ''
  if (req.value?.handoff?.canWork === false && store.role === req.value.stage) return '由该阶段的任务负责人交付。当前账号可查看进度。'
  if (req.value?.teamRevision && !store.sync.online) return '团队目录离线，当前只读。请恢复连接后点击「立即同步」。'
  if (tasks.value.some(t => t.publishId && !t.remoteId)) return '有任务的创建结果待核验，请产品经理在「协作与禅道」中核对禅道任务编号。'
  return ''
})
const currentStage = computed(() => !blocked.value && !req.value?.archived && req.value?.stage === store.role)
const canAssist = computed(() => store.live && !blocked.value && req.value && !req.value.archived &&
  (currentStage.value || (store.role === 'product' && ['draft', 'review', 'handoff', 'acceptance', 'release'].includes(req.value.stage))))
watch(() => req.value?.stage, () => { brief.value = ''; submission.value = '' })
function fillSubmission(text: string) {
  if (submission.value && !window.confirm('用本步结果替换当前提测说明？')) return
  submission.value = text
  tab.value = '研发任务'
}
const options = computed(() => {
  if (!req.value || req.value.archived || blocked.value) return []
  // Each role's forward action lives in its tab, next to the checks it depends on.
  return store.optionsFor(req.value, store.role).filter(o =>
    store.role === 'product' || (o.kind === 'reject' && store.role !== 'qa'))
})
const devTasks = computed(() => tasks.value.filter(t => t.kind === 'frontend' || t.kind === 'backend'))
const myWork = computed(() => store.live && store.role === 'dev' ? linkedTasks(req.value?.remoteTasks, tasks.value) : [])
const devRows = computed(() => {
  const localOnly = new Set(devTasks.value)
  const linked = myWork.value.map(remote => ({
    remote, local: remote.local && localOnly.delete(remote.local) ? remote.local : undefined
  }))
  return [...linked, ...Array.from(localOnly, local => ({ local, remote: undefined }))]
})
const openingWork = ref(false)
const workError = ref('')
async function openWork(id: string, chat: boolean) {
  if (!store.live || store.role !== 'dev' || openingWork.value || store.busy) return
  openingWork.value = true
  workError.value = ''
  try {
    await store.openWork(props.reqId, id, chat)
  } catch (error) {
    workError.value = error instanceof Error && error.message || '无法打开关联任务，请刷新后重试。'
  } finally {
    openingWork.value = false
  }
}
const cases = computed(() => store.casesOf(props.reqId))
const bugs = computed(() => store.bugsOf(props.reqId))
const activeBugs = computed(() => bugs.value.filter(b => b.status === 'active'))
const uiTasks = computed(() => tasks.value.filter(t => t.kind === 'ui'))
const availableDesigns = computed(() => uiTasks.value.filter(t => t.canWork !== false && t.status !== 'done' && !t.waiting))
const uiTask = computed(() => availableDesigns.value.find(t => t.id === selectedDesign.value) || availableDesigns.value[0])
const pendingDesigns = computed(() => uiTasks.value.some(t => t.status !== 'done'))
const testTasks = computed(() => tasks.value.filter(t => t.kind === 'test'))
const testTask = computed(() => testTasks.value.find(t => t.canWork !== false))
function canRun(c: TestCase) {
  return !c.taskId || testTasks.value.some(t => t.id === c.taskId && t.canWork !== false)
}
function canRetest(b: BugRecord) {
  return !b.caseId || cases.value.some(c => c.id === b.caseId && canRun(c))
}
const revisions = computed(() => req.value?.revisions || [])
const designVersions = computed(() => req.value?.handoff?.design.length ? req.value.handoff.design : uiTasks.value.length
  ? uiTasks.value.flatMap(t => t.deliverables)
  : (req.value?.logs || []).filter(l => l.role === 'ui' && l.to === 'dev' && l.deliverable)
    .reverse().map(l => ({ label: '设计稿', url: l.deliverable || '', version: l.note })))
const lastDesign = computed(() => designVersions.value[designVersions.value.length - 1])
const afterHandoff = computed(() => !!req.value && ['ui', 'dev', 'qa', 'acceptance', 'release', 'done'].includes(req.value.stage))
const canEdit = computed(() => !blocked.value && store.role === 'product' && !!req.value && !req.value.archived && req.value.stage !== 'done')
const canSplit = computed(() => canEdit.value && (!store.live || (!cases.value.length && !bugs.value.length &&
  tasks.value.every(t => !t.remoteId && !t.publishId && t.status === 'pending' && !t.deliverables.length))))
const devReady = computed(() => {
  const h = req.value?.handoff
  if (h && h.devDone < h.devCount) return { ok:false, missing:'研发任务已完成 ' + h.devDone + ' / ' + h.devCount + '，请等待全部交付。' }
  if (h?.activeBugs) return { ok:false, missing:'还有 ' + h.activeBugs + ' 个 Bug 未解决，请先完成修复。' }
  return tasksReady(tasks.value, 'dev')
})
const qaEditing = computed(() => store.live && (newBug.value || !!caseDraft.value))
const qaBlock = computed(() => {
  if (qaEditing.value) return '请先保存或取消正在编辑的用例与 Bug。'
  if (activeBugs.value.length) return '仍有未解决的 Bug，请退回研发修复。'
  if (!store.live) return ''
  if (!cases.value.length) return '请新增用例或从「查看需求测试与 Bug」加入禅道用例。'
  if (bugs.value.some(b => b.status !== 'closed')) return '请先完成所有 Bug 的回归验证。'
  if (cases.value.some(c => c.status !== 'pass')) return '还有未通过或未执行的用例。'
  if (testTasks.value.length > 1 && testTasks.value.some(t => t.status !== 'done')) return '请先完成各项测试任务。'
  return ''
})
const devBlock = computed(() => {
  if (!devReady.value.ok) return devReady.value.missing
  if (activeBugs.value.length) return '请先在「测试验收」中处理未解决的 Bug。'
  return store.live && !submission.value.trim() ? '请填写本轮提测说明。' : ''
})
const checking = ref(false)
const forward = computed(() => canAssist.value && req.value
  ? store.optionsFor(req.value, store.role).find(o => o.kind !== 'reject') : undefined)
const designUrl = computed(() => uiTask.value || !uiTasks.value.length ? designLink.value.trim() : lastDesign.value?.url || '')
const passSummary = computed(() => `用例 ${cases.value.filter(c => c.status === 'pass').length}/${cases.value.length} 通过`)
const pendingCount = computed(() => uiTasks.value.filter(t => t.status !== 'done').length)
// These are proposed writes only. No task status changes while the report is open.
const planned = computed(() => {
  if (store.role === 'ui') return {
    taskId: pendingCount.value === 1 ? uiTask.value?.id : '', note: designVersion.value.trim(), deliverable: designUrl.value,
    hold: pendingCount.value > 1 || (pendingDesigns.value && !uiTask.value) ? '请先完成其余设计任务。' : ''
  }
  if (store.role === 'qa') return {
    taskId: testTasks.value.length === 1 && testTask.value?.status !== 'done' ? testTask.value?.id : '',
    deliverable: passSummary.value, hold: qaBlock.value
  }
  if (store.role === 'dev') return { note: submission.value.trim(), hold: devBlock.value }
  return {}
})
function openCheck() {
  if (store.live && !store.busy && !store.loading && forward.value) checking.value = true
}
function acceptCheck() {
  const opt = forward.value
  checking.value = false
  if (!store.live || !opt || store.busy || store.loading || planned.value.hold) return
  if (store.role === 'dev') return submitBuild()
  if (store.role === 'qa') return submitTest()
  if (store.role === 'ui') return submitDesign(true)
  return store.act(opt, '', '', brief.value)
}
async function submitBuild() {
  const text = submission.value.trim()
  if (store.busy || devBlock.value) return
  if (await store.act({ action:'提交测试', to:'qa', kind:'forward' }, text, '', brief.value)) submission.value = ''
}
const roleLabel = (r: 'product' | 'ui' | 'dev' | 'qa') => ({ product: '产品', ui: 'UI', dev: '研发', qa: '测试' })[r]

function act(opt: TransitionOption) {
  if (!req.value || store.busy) return
  if (opt.needsNote) { rejecting.value = opt; note.value = ''; return }
  if (store.live) return openCheck()
  void store.act(opt)
}
async function confirmReject() {
  if (!rejecting.value || !req.value || store.busy) return
  if (await store.act(rejecting.value, note.value, '', brief.value)) rejecting.value = null
}
async function submitDesign(confirmed = false) {
  if (!req.value || store.busy) return
  // A failed transition after the task was saved can be retried without duplicating the version.
  const task = uiTask.value
  const link = designUrl.value
  const version = designVersion.value.trim()
  if (!link) { store.notice = { text: '请填写设计稿链接。', error: true }; return }
  if (!/^https?:\/\//i.test(link)) { store.notice = { text: '请使用 http 或 https 设计稿链接。', error: true }; return }
  if (store.live && !confirmed && pendingCount.value <= 1) return openCheck()
  if (task) {
    if (store.live) {
      if (!await store.setTaskStatus(task, 'done', link, version)) return
    } else {
      store.setTaskStatus(task, 'done', link)
      const updated = store.tasksOf(req.value.id).find(t => t.id === task.id)
      if (updated && version) {
        const deliverables = updated.deliverables.map((d, i) => i === updated.deliverables.length - 1 ? { ...d, version } : d)
        store.setSplit(req.value.id, tasks.value.map(t => t.id === task.id ? { ...t, deliverables } : t))
      }
    }
  }
  if (!pendingDesigns.value && !await store.act({ action: '提交设计', to: 'dev', kind: 'forward' }, version, link, brief.value)) return
  selectedDesign.value = ''; designLink.value = ''; designVersion.value = ''
}
async function markDev(t: SplitTask) {
  if (store.busy) return
  const material = store.live ? delivery.value[t.id]?.trim() : 'https://gitlab.example.test/mr/' + t.id
  if (store.live && !material) return
  if (await store.setTaskStatus(t, 'done', material)) delete delivery.value[t.id]
}
async function submitTest() {
  if (store.busy || qaBlock.value) return
  if (testTask.value && testTask.value.status !== 'done' && await store.setTaskStatus(testTask.value, 'done', '') === false) return
  await store.act({ action: '测试通过', to: 'acceptance', kind: 'forward' }, '', passSummary.value, brief.value)
}
async function addBugNow() {
  if (!req.value || !bugTitle.value.trim() || store.busy) return
  const reqId = req.value.id, taskId = bugTaskId.value || (devTasks.value.length === 1 ? devTasks.value[0]?.id : testTask.value?.id) || ''
  if (store.live) {
    if (!await store.addBug(reqId, taskId, bugTitle.value.trim(), bugSeverity.value, bugSteps.value.trim(), bugCaseId.value)) return
  } else store.addBug(reqId, taskId || devTasks.value[0]?.id || '', bugTitle.value.trim(), bugSeverity.value)
  resetBug()
}
function resetBug() {
  bugTitle.value = ''; bugSteps.value = ''; bugSeverity.value = 2
  bugTaskId.value = ''; bugCaseId.value = ''; newBug.value = false
}
function reportFailure(c: TestCase) {
  resetBug()
  bugCaseId.value = c.id
  bugTitle.value = c.title
  bugSteps.value = [c.steps, c.expected && '预期　' + c.expected, c.actual && '实际　' + c.actual].filter(Boolean).join('\n').slice(0, 5000)
  newBug.value = true
}
function editCase(c?: TestCase) {
  if (!req.value) return
  if (!store.live) return store.addCase(req.value.id, testTask.value?.id || '')
  caseDraft.value = c ? { ...c } : { id: '', reqId: props.reqId, taskId: testTask.value?.id || '', title: '', precondition: '', steps: '', expected: '', status: 'pending', actual: '' }
}
async function saveCase() {
  if (store.live && !store.busy && caseDraft.value && await store.commitCase(caseDraft.value)) caseDraft.value = null
}
</script>
<template>
  <div v-if="!req" class="page"><button type="button" class="link" @click="store.goBack()">返回列表</button><EmptyState title="需求不存在" text="它可能已被删除，或者链接有误。" /></div>
  <div v-else class="page req-detail">
    <nav class="crumbs" aria-label="面包屑"><button type="button" class="link" @click="store.goBack()">{{ store.live ? '返回列表' : store.role === 'product' ? '我的需求' : '工作台' }}</button><span>/</span><span class="mono">{{ req.code }}</span></nav>
    <header class="req-head">
      <div class="req-title">
        <PriorityTag :value="req.priority" /><span class="tag" :class="req.stage">{{ STAGE_LABEL[req.stage] }}</span>
        <h1 :title="req.title">{{ req.title || '（未命名）' }}</h1>
        <span v-if="req.rejected" class="tag rejected">被退回</span>
        <span v-if="req.version > 1" class="muted">v{{ req.version }} · 交接后修改</span>
      </div>
      <div v-if="!blocked" class="row-actions req-actions">
        <button v-if="store.live && forward" type="button" class="quiet" :disabled="store.busy || store.loading" @click="openCheck">交付检查</button>
        <button v-if="canEdit" type="button" class="quiet" @click="store.open('edit', { kind: 'edit', id: req.id })">{{ '编辑' }}</button>
        <button v-if="canSplit" type="button" class="quiet" @click="store.open('split', { kind: 'split', id: req.id })">{{ '拆分任务' }}</button>
        <button v-if="store.role === 'product' && !req.archived" type="button" class="quiet" :disabled="store.busy" @click="store.archive(req, true)">{{ '归档' }}</button>
        <button v-else-if="store.role === 'product' && req.archived" type="button" class="quiet" :disabled="store.busy" @click="store.archive(req, false)">{{ '恢复' }}</button>
      </div>
    </header>
    <p v-if="blocked" class="notice" role="status">{{ blocked }}</p>
    <p v-else-if="req.archived" class="notice">此需求已归档，恢复后可继续处理。</p>
    <ReceiptPanel v-if="store.live && req.teamRevision && req.receipt" :store="store" :receipt="req.receipt"
      :archived="req.archived" :has-draft="hasDraft" />
    <HandoffBrief v-if="store.live" :req="req" :tasks="tasks" :cases="cases" :bugs="bugs" @tab="tab = $event" />
    <RoleAssistant v-if="canAssist" :key="req.id + ':' + req.stage" :req="req" :brief="brief"
      @brief="brief = $event" @submit-note="fillSubmission" />
    <TeamExperience v-else-if="store.live && req.teamRevision && !req.archived" :req="req"
      :disabled="store.busy || !store.sync.online" />
    <section class="req-basics">
      <dl class="facts">
        <div><dt>所属产品</dt><dd>{{ req.productId ? store.productName(req.productId) : req.remoteProductName || (req.remoteProductId ? '禅道产品 #' + req.remoteProductId : '—') }}</dd></div>
        <div><dt>所属项目</dt><dd>{{ req.projectId ? store.projectName(req.projectId) : req.remoteProjectName || (req.remoteProjectId ? '禅道项目 #' + req.remoteProjectId : '—') }}</dd></div>
        <div><dt>优先级</dt><dd>{{ PRIORITY_LABEL[req.priority] }}</dd></div>
        <div><dt>负责人</dt><dd>{{ req.owner || '—' }}</dd></div>
        <div><dt>来源</dt><dd>{{ req.source || '—' }}</dd></div>
        <div><dt>计划完成</dt><dd class="mono">{{ req.due || '—' }}</dd></div>
        <div><dt>需要 UI</dt><dd>{{ req.needsUi ? '是' : '否（纯后端）' }}</dd></div>
        <div><dt>版本</dt><dd>v{{ req.version }}</dd></div>
      </dl>
      <div v-if="options.length" class="transition-box">
        <strong>下一步</strong>
        <button v-for="o in options" :key="o.action" type="button" :class="o.kind === 'reject' ? 'danger' : 'primary'" @click="act(o)" :disabled="store.busy">{{ o.action }}</button>
        <p v-if="req.stage === 'handoff' && !req.needsUi" class="muted">纯后端需求：直接进入研发，不创建 UI 设计任务。</p>
        <p v-if="req.stage === 'dev' && store.role === 'dev' && !devReady.ok" class="muted">{{ devReady.missing }}后可提测。</p>
      </div>
    </section>
    <nav class="tabs" role="tablist">
      <button v-for="t in TABS" :key="t" type="button" role="tab" :class="{ active: tab === t }" :aria-selected="tab === t" @click="tab = t">{{ t }}<b v-if="t === '测试验收' && activeBugs.length">{{ activeBugs.length }}</b></button>
    </nav>

    <section v-if="tab === '需求详情'" class="tab-body doc">
      <p v-if="afterHandoff" class="notice">需求已交接。之后的修改会保留历史版本（当前 v{{ req.version }}），并提示下游重新确认。</p>
      <section v-for="s in DOC_SECTIONS" :key="s.key" class="doc-sec">
        <h3>{{ s.label }}</h3>
        <pre v-if="req.doc[s.key]" class="doc-text">{{ req.doc[s.key] }}</pre><p v-else class="muted">{{ s.hint }}（待补充）</p>
        <ul v-if="s.key === 'attachments' && req.doc.attachments" class="links">
          <li v-for="l in req.doc.attachments.split('\n').filter(Boolean)" :key="l"><DeliverableLink :url="l" /></li>
        </ul>
      </section>
      <section v-if="revisions.length" class="doc-sec"><h3>历史版本</h3>
        <ul class="rev-list"><li v-for="v in revisions" :key="v.version"><strong>v{{ v.version }}</strong><span class="muted">{{ v.time.replace('T', ' ') }} · {{ v.by }} · {{ v.summary }}</span></li></ul>
      </section>
    </section>

    <section v-else-if="tab === 'UI 设计'" class="tab-body">
      <EmptyState v-if="!req.needsUi" title="该需求不需要 UI 设计" text="纯后端需求已跳过设计环节，直接进入研发。" />
      <template v-else>
        <div v-for="t in uiTasks" :key="t.id" class="task-card">
          <div class="between"><strong>{{ t.title }}</strong><span class="tag" :class="t.status">{{ TASK_STATUS_LABEL[t.status] }}</span></div>
          <p class="muted">负责人 {{ t.owner || '待定' }} · 预估 {{ t.estimate }}h · 截止 {{ t.end || '—' }}</p>
          <button v-if="store.live && currentStage && store.role === 'ui' && t.canWork !== false && !t.waiting && t.status === 'pending'" class="quiet" type="button" :disabled="store.busy || !!t.waiting" @click="store.setTaskStatus(t, 'doing')">开始设计</button>
        </div>
        <h4>设计稿版本</h4>
        <ul class="design-versions">
          <li v-for="(d, i) in designVersions" :key="i"><DeliverableLink :url="d.url" :label="d.label" /><span v-if="d.version" class="tag">{{ d.version }}</span></li>
          <li v-if="!designVersions.length" class="muted">设计稿尚未提交。</li>
        </ul>
        <h4>页面及交互说明（来自需求）</h4><pre class="doc-text">{{ req.doc.pages || '（待补充）' }}</pre>
        <div v-if="store.role === 'ui' && currentStage" class="ui-actions">
          <p v-if="pendingDesigns && !uiTask" class="muted">请等待其他设计任务或前置任务完成。</p>
          <template v-if="uiTask || !uiTasks.length">
            <label v-if="availableDesigns.length > 1">本次交付任务
              <select :value="uiTask?.id" data-vue="1" @change="selectedDesign = ($event.target as HTMLSelectElement).value">
                <option v-for="t in availableDesigns" :key="t.id" :value="t.id">{{ t.title }}</option>
              </select>
            </label>
            <strong v-if="uiTask && uiTasks.length > 1">本次交付 · {{ uiTask.title }}</strong>
            <label>设计稿链接<input data-vue="1" type="url" v-model="designLink" placeholder="粘贴设计稿的共享链接" /></label>
            <label>版本号<input data-vue="1" v-model="designVersion" placeholder="v1.0" /></label>
          </template>
          <div class="row-actions">
            <button type="button" class="primary" :disabled="store.busy || (pendingDesigns && !uiTask)" @click="submitDesign()">{{ pendingCount > 1 ? '提交当前设计稿' : '提交设计' }}</button>
          </div>
        </div>
        <p v-else-if="store.role === 'ui'" class="muted">需求当前处于「{{ STAGE_LABEL[req.stage] }}」。</p>
      </template>
    </section>

    <section v-else-if="tab === '研发任务'" class="tab-body">
      <p class="muted"><template v-if="myWork.length">我的禅道任务 {{ myWork.length }} 项</template><template v-else>共 {{ devTasks.length }} 个研发任务</template> · 设计稿 {{ designVersions.length ? designVersions.length + ' 个版本' : '无' }}<template v-if="lastDesign"> · <DeliverableLink v-bind="lastDesign" /></template></p>
      <p v-if="workError" class="notice error" role="alert">{{ workError }}</p>
      <ul class="task-cards">
        <li v-for="{ local: t, remote } in devRows" :key="remote ? 'remote:' + remote.id : 'local:' + t?.id" class="task-card">
          <div class="between">
            <strong>{{ remote ? '#' + remote.id + ' ' : '' }}{{ t?.title || remote?.title }}</strong>
            <span v-if="t" class="tag" :class="t.status">{{ remote ? '本地 · ' : '' }}{{ TASK_STATUS_LABEL[t.status] }}</span>
          </div>
          <div v-if="remote" class="req-sync-row">
            <span class="grow muted">禅道 · {{ statusName(remote.status) }}</span>
            <button type="button" class="quiet" :disabled="openingWork || store.busy" @click="openWork(remote.id, false)">查看任务</button>
            <button type="button" class="quiet" :disabled="openingWork || store.busy" @click="openWork(remote.id, true)">打开会话</button>
          </div>
          <template v-if="t">
            <p class="muted">{{ TASK_KIND_LABEL[t.kind] }} · {{ t.owner || '待定' }} · {{ t.estimate }}h · {{ t.start || '?' }} → {{ t.end || '?' }}<template v-if="t.dependsOn.length"> · 依赖 {{ t.dependsOn.length }} 项</template></p>
            <p v-if="t.note">{{ t.note }}</p>
            <p v-if="t.acceptance" class="muted">验收条件　{{ t.acceptance }}</p>
            <p v-if="t.waiting" class="warning">还有 {{ t.waiting }} 项前置任务未完成。</p>
            <details v-if="t.deliverables.length" class="deliv"><summary>交付物 {{ t.deliverables.length }}</summary><DeliverableLink v-for="(d, i) in t.deliverables" :key="i" v-bind="d" /></details>
            <div v-if="store.role === 'dev' && currentStage && t.status !== 'done'" class="row-actions">
              <template v-if="store.live">
                <input data-vue="1" v-model="delivery[t.id]" aria-label="交付链接或说明" placeholder="填写 MR 链接或交付说明" maxlength="2000" />
                <button v-if="t.status === 'pending'" class="quiet" type="button" :disabled="store.busy || !!t.waiting" @click="store.setTaskStatus(t, 'doing')">开始研发</button>
              </template>
              <button type="button" class="primary" :disabled="store.busy || !!t.waiting || (store.live && !delivery[t.id]?.trim())" @click="markDev(t)">标记完成</button>
              <span v-if="t.status === 'reopened'" class="tag rejected">被退回，需修复后重新完成</span>
            </div>
          </template>
        </li>
      </ul>
      <div v-if="store.role === 'dev' && currentStage" class="between dev-submit">
        <label v-if="store.live" class="handoff-note">提测说明
          <textarea v-model="submission" data-vue="1" rows="2" maxlength="2000" placeholder="本轮改动、测试环境或版本、验证步骤及重点回归范围"></textarea>
        </label>
        <p class="muted">{{ devBlock || '可以提交测试。' }}</p>
        <button type="button" class="primary" :disabled="store.busy || !!devBlock" @click="store.live ? openCheck() : submitBuild()">完成并提测</button>
      </div>
      <p v-if="!devRows.length" class="muted">尚未单独拆分研发任务。</p>
    </section>

    <section v-else-if="tab === '测试验收'" class="tab-body">
      <ul v-if="store.live && testTasks.length" class="task-cards">
        <li v-for="t in testTasks" :key="t.id" class="task-card">
          <div class="between"><strong>{{ t.title }}</strong><span class="tag" :class="t.status">{{ TASK_STATUS_LABEL[t.status] }}</span></div>
          <div v-if="store.role === 'qa' && currentStage && t.canWork !== false && t.status !== 'done'" class="row-actions">
            <button v-if="t.status === 'pending'" class="quiet" type="button" :disabled="store.busy || !!t.waiting" @click="store.setTaskStatus(t, 'doing')">开始测试</button>
            <button v-if="testTasks.length > 1" class="quiet" type="button" :disabled="store.busy || !!t.waiting" @click="store.setTaskStatus(t, 'done')">标记完成</button>
          </div>
        </li>
      </ul>
      <div class="qa-cols">
        <div>
          <div class="between"><h3>测试用例 <span class="muted">{{ cases.filter(c => c.status === 'pass').length }}/{{ cases.length }} 通过</span></h3>
            <button v-if="store.role === 'qa' && currentStage" type="button" class="quiet" :disabled="!!caseDraft || store.busy" @click="editCase()">新增用例</button></div>
          <template v-if="store.live">
            <form v-if="caseDraft" class="ui-actions" data-vue="1" @submit.prevent="saveCase">
              <label>用例名称<input v-model="caseDraft.title" data-vue="1" required /></label>
              <label v-if="testTasks.length > 1">测试任务<select v-model="caseDraft.taskId" data-vue="1"><option v-for="t in testTasks.filter(it => it.canWork !== false)" :key="t.id" :value="t.id">{{ t.title }}</option></select></label>
              <label>前置条件<input v-model="caseDraft.precondition" data-vue="1" /></label>
              <label>操作步骤<textarea v-model="caseDraft.steps" rows="2" data-vue="1"></textarea></label>
              <label>预期结果<textarea v-model="caseDraft.expected" rows="2" data-vue="1"></textarea></label>
              <label>执行结果<select v-model="caseDraft.status" data-vue="1"><option value="pending">未执行</option><option value="pass">通过</option><option value="fail">失败</option></select></label>
              <label>实际结果<input v-model="caseDraft.actual" data-vue="1" /></label>
              <div class="row-actions">
                <button class="primary" :disabled="!currentStage || store.busy || !caseDraft.title.trim()" type="submit">保存用例</button>
                <button class="quiet" :disabled="store.busy" type="button" @click="caseDraft = null">取消</button>
              </div>
            </form>
            <ul class="task-cards">
              <li v-for="c in cases" :key="c.id" class="task-card">
                <div class="between"><strong>{{ c.title }}</strong><span class="tag" :class="c.status">{{ c.status === 'pending' ? '未执行' : c.status === 'pass' ? '通过' : '失败' }}</span></div>
                <p v-if="c.remoteCaseId" class="muted">禅道用例 #{{ c.remoteCaseId }} · v{{ c.remoteCaseVersion }} · 测试单 #{{ c.remoteTestTaskId }} · 执行 #{{ c.remoteRunId }}</p>
                <details v-if="c.results?.length">
                  <summary>历史执行 · {{ c.results.length }} 次</summary>
                  <p v-for="r in c.results" :key="r.round">第 {{ r.round }} 轮 · {{ r.status === 'pass' ? '通过' : r.status === 'fail' ? '失败' : '未执行' }} · {{ r.actor }}　{{ r.actual }}</p>
                </details>
                <p v-if="c.precondition">前置条件　{{ c.precondition }}</p>
                <p v-if="c.steps">步骤　{{ c.steps }}</p>
                <p v-if="c.expected">预期　{{ c.expected }}</p>
                <p v-if="c.actual">实际　{{ c.actual }}</p>
                <div v-if="store.role === 'qa' && currentStage" class="row-actions">
                  <button v-if="canRun(c)" type="button" class="link" :disabled="!!caseDraft || store.busy" @click="editCase(c)">编辑用例</button>
                  <button v-if="canRun(c) && c.status === 'fail'" type="button" class="link" :disabled="newBug || store.busy" @click="reportFailure(c)">从失败用例登记 Bug</button>
                </div>
              </li>
            </ul>
          </template>
          <table v-else class="case-table"><thead><tr><th>用例</th><th>步骤</th><th>预期</th><th>结果</th><th>实际</th></tr></thead>
            <tbody><tr v-for="c in cases" :key="c.id">
              <td><input data-vue="1" v-model="c.title" :disabled="store.role !== 'qa'" placeholder="用例名称" /><small class="muted">{{ c.precondition }}</small></td>
              <td><textarea data-vue="1" rows="2" v-model="c.steps" :disabled="store.role !== 'qa'"></textarea></td>
              <td><textarea data-vue="1" rows="2" v-model="c.expected" :disabled="store.role !== 'qa'"></textarea></td>
              <td><select data-vue="1" v-model="c.status" :disabled="store.role !== 'qa'"><option value="pending">未执行</option><option value="pass">通过</option><option value="fail">失败</option></select></td>
              <td><input data-vue="1" v-model="c.actual" :disabled="store.role !== 'qa'" placeholder="实际结果" /></td>
            </tr></tbody></table>
          <p v-if="!cases.length" class="muted">还没有用例。</p>
        </div>
        <div>
          <div class="between"><h3>Bug <span class="muted">{{ activeBugs.length }} 未解决</span></h3>
            <button v-if="store.role === 'qa' && currentStage" type="button" class="quiet" :disabled="store.busy || newBug" @click="newBug = true">登记 Bug</button></div>
          <form v-if="newBug" class="bug-form" data-vue="1" @submit.prevent="addBugNow">
            <input data-vue="1" v-model="bugTitle" placeholder="Bug 标题" required />
            <select v-if="store.live && devTasks.length" data-vue="1" aria-label="关联研发任务" v-model="bugTaskId">
              <option value="">{{ devTasks.length === 1 ? devTasks[0]?.title : '关联研发任务（可选）' }}</option>
              <option v-for="t in devTasks" :key="t.id" :value="t.id">{{ t.title }} · {{ t.owner }}</option>
            </select>
            <select v-if="store.live && cases.length" data-vue="1" aria-label="关联测试用例" v-model="bugCaseId">
              <option value="">关联测试用例（可选）</option>
              <option v-for="c in cases.filter(canRun)" :key="c.id" :value="c.id">{{ c.title }}</option>
            </select>
            <textarea v-if="store.live" data-vue="1" v-model="bugSteps" rows="2" placeholder="复现步骤（可选）"></textarea>
            <select data-vue="1" v-model="bugSeverity"><option :value="1">严重 1</option><option :value="2">严重 2</option><option :value="3">严重 3</option><option :value="4">严重 4</option></select>
            <button type="submit" class="primary" :disabled="!currentStage || store.busy || !bugTitle.trim()">添加</button><button type="button" class="quiet" :disabled="store.busy" @click="resetBug">取消</button>
          </form>
          <ul class="bug-list">
            <li v-for="b in bugs" :key="b.id"><span class="prio" :class="'p' + b.severity">严重{{ b.severity }}</span><strong>{{ b.title }}</strong><span v-if="b.steps">{{ b.steps }}</span>
              <small v-if="b.caseId" class="muted">关联用例　{{ cases.find(c => c.id === b.caseId)?.title || b.caseId }}</small>
              <span class="tag" :class="b.status === 'active' ? 'rejected' : b.status">{{ b.status === 'active' ? '未解决' : b.status === 'resolved' ? '已修复' : '已关闭' }}</span>
              <span v-if="b.regression && b.regression !== 'pending'" class="tag" :class="b.regression === 'pass' ? 'done' : 'rejected'">回归{{ b.regression === 'pass' ? '通过' : '失败' }}</span>
              <span v-if="store.role === 'dev' && b.status === 'active' && currentStage" class="row-actions"><button type="button" class="quiet" :disabled="store.busy" @click="store.resolveBug(b)">标记已修复</button></span>
              <small v-if="store.role === 'qa' && b.status === 'resolved' && currentStage && !canRetest(b)" class="muted">等待关联用例负责人回归</small>
              <span v-else-if="store.role === 'qa' && b.status === 'resolved' && currentStage" class="row-actions">
                <button type="button" class="quiet" :disabled="store.busy || (!!b.caseId && !cases.some(c => c.id === b.caseId && c.status === 'pass'))" @click="store.regressBug(b, true)">回归通过</button><button type="button" class="danger" :disabled="store.busy" @click="store.regressBug(b, false)">回归失败</button></span>
            </li>
            <li v-if="!bugs.length" class="muted">还没有 Bug。</li>
          </ul>
        </div>
      </div>
      <div v-if="store.role === 'qa' && currentStage" class="between qa-actions">
        <p class="muted">{{ qaBlock || '可以提交产品验收。' }}</p>
        <div class="row-actions">
          <button type="button" class="danger" :disabled="store.busy || qaEditing" @click="act({ action: '退回研发', to: 'dev', needsNote: true, kind: 'reject' })">退回研发</button>
          <button type="button" class="primary" :disabled="store.busy || !!qaBlock" @click="store.live ? openCheck() : submitTest()">测试通过</button>
        </div>
      </div>
    </section>

    <section v-else class="tab-body">
      <ol class="flow-log">
        <li v-for="(l, i) in req.logs" :key="i" :class="{ task: l.from === l.to }">
          <span class="tag" :class="l.role">{{ roleLabel(l.role) }}</span>
          <div><strong>{{ l.actor }}</strong><span class="muted">{{ l.time.replace('T', ' ') }}</span>
            <p v-if="l.from !== l.to">{{ STAGE_LABEL[l.from] }} → {{ STAGE_LABEL[l.to] }}<template v-if="l.note"> · {{ l.note }}</template></p>
            <p v-else class="muted">{{ l.note }}</p>
            <p v-if="l.brief" class="handoff-text"><strong>交接说明</strong>　{{ l.brief }}</p>
            <DeliverableLink v-if="l.deliverable" :url="l.deliverable" /></div>
        </li>
      </ol>
    </section>

    <PreflightDialog v-if="checking && forward" :req="req" :option="forward" :brief="brief" v-bind="planned"
      @close="checking = false" @accept="acceptCheck" />
    <div v-if="rejecting" class="modal-mask" data-vue="1" @click.self="rejecting = null">
      <section class="dialog" role="dialog" aria-modal="true" aria-label="退回">
        <header><h2>{{ rejecting.action }}</h2></header>
        <p class="muted">退回后相关任务将重新打开，需求回到「{{ STAGE_LABEL[rejecting.to] }}」。请说明原因，便于上游处理。</p>
        <button v-if="brief && brief.length <= 2000" type="button" class="link" :disabled="!!note" @click="note = brief">用交接说明填写原因</button>
        <label>退回原因 / 待补充内容<textarea data-vue="1" rows="4" maxlength="2000" v-model="note" placeholder="例：缺少异常场景说明"></textarea></label>
        <p v-if="store.notice?.error" class="warning" role="alert">{{ store.notice.text }}</p>
        <div class="between"><button type="button" class="quiet" @click="rejecting = null">取消</button>
          <button type="button" class="danger" :disabled="store.busy || !note.trim()" @click="confirmReject">确认退回</button></div>
      </section>
    </div>
  </div>
</template>
