<script setup lang="ts">
import { computed, ref } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import PriorityTag from '../../../shared/components/PriorityTag.vue'
import EmptyState from '../../../shared/components/EmptyState.vue'
import SplitTasks from './SplitTasks.vue'
import { usePreviewStore } from '../../preview/store'
import { DEMO_PRODUCTS } from '../../preview/demo'
import { DOC_SECTIONS, PRIORITY_LABEL, STAGE_LABEL, TASK_KIND_LABEL, TASK_STATUS_LABEL, tasksReady, type SplitTask, type TransitionOption } from '../domain'

/* 需求详情: the basics on top, five tabs below. Every tab is a real view over the shared demo data:
 * UI 设计 shows the design task and its deliverable versions, 研发任务 the dev tasks with the
 * requirement's design links, 测试验收 the cases and Bugs, 流转记录 the full history (including
 * task-level entries). Transitions render as buttons for the current preview role; a rejection
 * asks for a note first. The preview store is passed in (same Pinia instance for every page). */
const props = defineProps<{ icons: Record<string, string>; reqId: string; initialTab?: string }>()
const store = usePreviewStore()
const TABS = ['需求详情', 'UI 设计', '研发任务', '测试验收', '流转记录'] as const
type Tab = typeof TABS[number]
const tab = ref<Tab>((TABS as readonly string[]).includes(props.initialTab || '') ? (props.initialTab as Tab) : '需求详情')
const rejecting = ref<TransitionOption | null>(null)
const note = ref('')
const deliverable = ref('')
const designLink = ref('')
const designVersion = ref('')
const newBug = ref(false)
const bugTitle = ref('')
const bugSeverity = ref<1 | 2 | 3 | 4>(2)

const req = computed(() => store.requirements.find(r => r.id === props.reqId) || null)
const options = computed(() => {
  // The role's own "finish my stage" action lives in its tab (UI: 提交设计 insists on a design
  // link; QA: 测试通过 is blocked by open Bugs) — the header box only offers the remaining
  // transitions so the same action is never available twice with different rules.
  const all = req.value ? store.optionsFor(req.value, store.role) : []
  return all.filter(o => !((store.role === 'ui' && o.to === 'dev' && o.kind === 'forward') || (store.role === 'qa' && o.to === 'acceptance')))
})
const tasks = computed(() => (req.value ? store.tasksOf(req.value.id) : []))
const devTasks = computed(() => tasks.value.filter(t => t.kind === 'frontend' || t.kind === 'backend'))
const cases = computed(() => (req.value ? store.casesOf(req.value.id) : []))
const bugs = computed(() => (req.value ? store.bugsOf(req.value.id) : []))
const activeBugs = computed(() => bugs.value.filter(b => b.status === 'active'))
const uiTask = computed(() => tasks.value.find(t => t.kind === 'ui') || null)
const testTask = computed(() => tasks.value.find(t => t.kind === 'test') || null)
const revisions = computed(() => req.value?.revisions || [])
const designVersions = computed(() => uiTask.value?.deliverables || [])
const afterHandoff = computed(() => !!req.value && ['ui', 'dev', 'qa', 'acceptance', 'release', 'done'].includes(req.value.stage))
const canEdit = computed(() => store.role === 'product' && !!req.value && req.value.stage !== 'done')
const devReady = computed(() => tasksReady(tasks.value, 'dev'))
const roleLabel = (r: 'product' | 'ui' | 'dev' | 'qa') => (r === 'product' ? '产品' : r === 'ui' ? 'UI' : r === 'dev' ? '研发' : '测试')

function act(opt: TransitionOption) {
  if (!req.value) return
  if (opt.needsNote) { rejecting.value = opt; note.value = ''; return }
  store.act(opt, '')
}
function confirmReject() {
  if (!rejecting.value || !req.value) return
  if (store.act(rejecting.value, note.value)) rejecting.value = null
}
function submitDesign() {
  if (!uiTask.value || !req.value) return
  const link = designLink.value.trim()
  if (!link) { store.notice = { text: '请填写设计稿链接。', error: true }; return }
  // Record the deliverable with its version on the design task, then hand the requirement to dev.
  store.setTaskStatus(uiTask.value, 'done', link)
  const updated = store.tasksOf(req.value.id).find(t => t.id === uiTask.value?.id)
  if (updated && designVersion.value.trim()) {
    const deliverables = updated.deliverables.map((d, i) => (i === updated.deliverables.length - 1 ? { ...d, version: designVersion.value.trim() } : d))
    store.setSplit(req.value.id, store.tasksOf(req.value.id).map(t => (t.id === updated.id ? { ...t, deliverables } : t)))
  }
  store.act({ action: '提交设计', to: 'dev', kind: 'forward' }, '', link)
  designLink.value = ''; designVersion.value = ''
}
function markDev(t: SplitTask) { store.setTaskStatus(t, 'done', 'https://gitlab.example.test/mr/' + t.id) }
function submitTest() {
  if (testTask.value) store.setTaskStatus(testTask.value, 'done', '')
  store.act({ action: '测试通过', to: 'acceptance', kind: 'forward' }, '', `用例 ${cases.value.filter(c => c.status === 'pass').length}/${cases.value.length} 通过`)
}
function addBugNow() {
  if (!req.value || !bugTitle.value.trim()) return
  store.addBug(req.value.id, testTask.value?.id || devTasks.value[0]?.id || '', bugTitle.value.trim(), bugSeverity.value)
  bugTitle.value = ''; newBug.value = false
}
function caseStatus(c: { status: 'pending' | 'pass' | 'fail' }, value: string) { store.setCase(c as never, { status: value as 'pending' | 'pass' | 'fail' }) }
</script>
<template>
  <div v-if="!req" class="page"><EmptyState title="需求不存在" text="它可能已被删除，或者链接有误。" /></div>
  <div v-else class="page req-detail">
    <nav class="crumbs" aria-label="面包屑"><button type="button" class="link" @click="store.goBack()">{{ store.role === 'product' ? '我的需求' : '工作台' }}</button><span>/</span><span class="mono">{{ req.code }}</span></nav>
    <header class="req-head">
      <div class="req-title">
        <PriorityTag :value="req.priority" /><span class="tag" :class="req.stage">{{ STAGE_LABEL[req.stage] }}</span>
        <h1 :title="req.title">{{ req.title || '（未命名）' }}</h1>
        <span v-if="req.rejected" class="tag rejected">被退回</span>
        <span v-if="req.version > 1" class="muted">v{{ req.version }} · 交接后修改</span>
      </div>
      <div class="row-actions req-actions">
        <button v-if="canEdit" type="button" class="quiet" @click="store.open('edit', { kind: 'edit', id: req.id })">{{ '编辑' }}</button>
        <button v-if="canEdit" type="button" class="quiet" @click="store.open('split', { kind: 'split', id: req.id })">{{ '拆分任务' }}</button>
        <button v-if="store.role === 'product' && !req.archived && req.stage !== 'done'" type="button" class="quiet" @click="store.archive(req, true)">{{ '归档' }}</button>
        <button v-else-if="store.role === 'product' && req.archived" type="button" class="quiet" @click="store.archive(req, false)">{{ '恢复' }}</button>
      </div>
    </header>
    <section class="req-basics">
      <dl class="facts">
        <div><dt>所属产品</dt><dd>{{ store.productName(req.productId) }}</dd></div>
        <div><dt>所属项目</dt><dd>{{ store.projectName(req.projectId) }}</dd></div>
        <div><dt>优先级</dt><dd>{{ PRIORITY_LABEL[req.priority] }}</dd></div>
        <div><dt>负责人</dt><dd>{{ req.owner || '—' }}</dd></div>
        <div><dt>来源</dt><dd>{{ req.source || '—' }}</dd></div>
        <div><dt>计划完成</dt><dd class="mono">{{ req.due || '—' }}</dd></div>
        <div><dt>需要 UI</dt><dd>{{ req.needsUi ? '是' : '否（纯后端）' }}</dd></div>
        <div><dt>版本</dt><dd>v{{ req.version }}</dd></div>
      </dl>
      <div v-if="options.length" class="transition-box">
        <strong>下一步</strong>
        <button v-for="o in options" :key="o.action" type="button" :class="o.kind === 'reject' ? 'danger' : 'primary'" @click="act(o)">{{ o.action }}</button>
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
          <li v-for="l in req.doc.attachments.split('\n').filter(Boolean)" :key="l"><a v-if="l.startsWith('http')" :href="l" target="_blank" rel="noopener">{{ l }}</a><span v-else>{{ l }}</span></li>
        </ul>
      </section>
      <section v-if="revisions.length" class="doc-sec"><h3>历史版本</h3>
        <ul class="rev-list"><li v-for="v in revisions" :key="v.version"><strong>v{{ v.version }}</strong><span class="muted">{{ v.time.replace('T', ' ') }} · {{ v.by }} · {{ v.summary }}</span></li></ul>
      </section>
    </section>

    <section v-else-if="tab === 'UI 设计'" class="tab-body">
      <EmptyState v-if="!req.needsUi" title="该需求不需要 UI 设计" text="纯后端需求已跳过设计环节，直接进入研发。" />
      <template v-else-if="uiTask">
        <div class="between"><h3>{{ uiTask.title }}</h3><span class="tag" :class="uiTask.status">{{ TASK_STATUS_LABEL[uiTask.status] }}</span></div>
        <p class="muted">负责人 {{ uiTask.owner || '待定' }} · 预估 {{ uiTask.estimate }}h · 截止 {{ uiTask.end || '—' }}</p>
        <h4>设计稿版本</h4>
        <ul class="design-versions">
          <li v-for="(d, i) in designVersions" :key="i"><a :href="d.url" target="_blank" rel="noopener">{{ d.label }}</a><span class="tag">{{ d.version || 'v?' }}</span></li>
          <li v-if="!designVersions.length" class="muted">设计稿尚未提交。</li>
        </ul>
        <h4>页面及交互说明（来自需求）</h4><pre class="doc-text">{{ req.doc.pages || '（待补充）' }}</pre>
        <div v-if="store.role === 'ui' && req.stage === 'ui'" class="ui-actions">
          <label>设计稿链接<input data-vue="1" v-model="designLink" placeholder="https://www.figma.com/design/…" /></label>
          <label>版本号<input data-vue="1" v-model="designVersion" placeholder="v1.0" /></label>
          <div class="row-actions">
            <button type="button" class="primary" @click="submitDesign">提交设计</button>
            <button type="button" class="danger" @click="rejecting = { action: '退回需求补充', to: 'handoff', needsNote: true, kind: 'reject' }; note = ''">退回需求</button>
          </div>
        </div>
        <p v-else-if="store.role === 'ui'" class="muted">需求当前处于「{{ STAGE_LABEL[req.stage] }}」，{{ req.stage === 'handoff' ? '等待产品经理交接设计。' : '设计环节已结束。' }}</p>
      </template>
      <EmptyState v-else title="尚未拆分设计任务" text="回到需求详情，由产品经理在「拆分任务」中创建 UI 设计任务。" />
    </section>

    <section v-else-if="tab === '研发任务'" class="tab-body">
      <p class="muted">共 {{ devTasks.length }} 个研发任务 · 设计稿 {{ designVersions.length ? designVersions.length + ' 个版本' : '无' }}<template v-if="designVersions.length">：<a :href="designVersions[designVersions.length - 1]?.url" target="_blank" rel="noopener">{{ designVersions[designVersions.length - 1]?.label }}</a></template></p>
      <ul class="task-cards">
        <li v-for="t in devTasks" :key="t.id" class="task-card">
          <div class="between"><strong>{{ t.title }}</strong><span class="tag" :class="t.status">{{ TASK_STATUS_LABEL[t.status] }}</span></div>
          <p class="muted">{{ TASK_KIND_LABEL[t.kind] }} · {{ t.owner || '待定' }} · {{ t.estimate }}h · {{ t.start || '?' }} → {{ t.end || '?' }}<template v-if="t.dependsOn.length"> · 依赖 {{ t.dependsOn.length }} 项</template></p>
          <p>{{ t.note }}</p>
          <details v-if="t.deliverables.length" class="deliv"><summary>交付物 {{ t.deliverables.length }}</summary><a v-for="d in t.deliverables" :key="d.url + d.label" :href="d.url" target="_blank" rel="noopener">{{ d.label }}<em v-if="d.version">{{ d.version }}</em></a></details>
          <div v-if="store.role === 'dev' && req.stage === 'dev' && t.status !== 'done'" class="row-actions">
            <button type="button" class="primary" @click="markDev(t)">标记完成</button>
            <span v-if="t.status === 'reopened'" class="tag rejected">被退回，需修复后重新完成</span>
          </div>
        </li>
      </ul>
      <div v-if="store.role === 'dev' && req.stage === 'dev'" class="between dev-submit">
        <p class="muted">{{ devReady.ok ? '研发任务全部完成，可以提测。' : devReady.missing + '后可提测。' }}</p>
        <button type="button" class="primary" :disabled="!devReady.ok" @click="act({ action: '提交测试', to: 'qa', kind: 'forward' })">完成并提测</button>
      </div>
      <EmptyState v-if="!devTasks.length" title="尚未拆分研发任务" text="由产品经理在「拆分任务」中创建。" />
    </section>

    <section v-else-if="tab === '测试验收'" class="tab-body">
      <div class="qa-cols">
        <div>
          <div class="between"><h3>测试用例 <span class="muted">{{ cases.filter(c => c.status === 'pass').length }}/{{ cases.length }} 通过</span></h3>
            <button v-if="store.role === 'qa' && req.stage === 'qa'" type="button" class="quiet" @click="store.addCase(req.id, testTask?.id || '')">新增用例</button></div>
          <table class="case-table"><thead><tr><th>用例</th><th>步骤</th><th>预期</th><th>结果</th><th>实际</th></tr></thead>
            <tbody><tr v-for="c in cases" :key="c.id">
              <td><input data-vue="1" v-model="c.title" :disabled="store.role !== 'qa'" placeholder="用例名称" /><small class="muted">{{ c.precondition }}</small></td>
              <td><textarea data-vue="1" rows="2" v-model="c.steps" :disabled="store.role !== 'qa'"></textarea></td>
              <td><textarea data-vue="1" rows="2" v-model="c.expected" :disabled="store.role !== 'qa'"></textarea></td>
              <td><select data-vue="1" :value="c.status" :disabled="store.role !== 'qa'" @change="caseStatus(c, ($event.target as HTMLSelectElement).value)"><option value="pending">未执行</option><option value="pass">通过</option><option value="fail">失败</option></select></td>
              <td><input data-vue="1" v-model="c.actual" :disabled="store.role !== 'qa'" placeholder="实际结果" /></td>
            </tr></tbody></table>
          <p v-if="!cases.length" class="muted">还没有用例。</p>
        </div>
        <div>
          <div class="between"><h3>Bug <span class="muted">{{ activeBugs.length }} 未解决</span></h3>
            <button v-if="store.role === 'qa' && req.stage === 'qa'" type="button" class="quiet" @click="newBug = !newBug">登记 Bug</button></div>
          <form v-if="newBug" class="bug-form" data-vue="1" @submit.prevent="addBugNow">
            <input data-vue="1" v-model="bugTitle" placeholder="Bug 标题" required />
            <select data-vue="1" v-model="bugSeverity"><option :value="1">严重 1</option><option :value="2">严重 2</option><option :value="3">严重 3</option><option :value="4">严重 4</option></select>
            <button type="submit" class="primary">添加</button><button type="button" class="quiet" @click="newBug = false">取消</button>
          </form>
          <ul class="bug-list">
            <li v-for="b in bugs" :key="b.id"><span class="prio" :class="'p' + b.severity">严重{{ b.severity }}</span><strong>{{ b.title }}</strong>
              <span class="tag" :class="b.status === 'active' ? 'rejected' : b.status">{{ b.status === 'active' ? '未解决' : b.status === 'resolved' ? '已修复' : '已关闭' }}</span>
              <span v-if="b.regression && b.regression !== 'pending'" class="tag" :class="b.regression === 'pass' ? 'done' : 'rejected'">回归{{ b.regression === 'pass' ? '通过' : '失败' }}</span>
              <span v-if="store.role === 'dev' && b.status === 'active' && req.stage === 'dev'" class="row-actions"><button type="button" class="quiet" @click="store.resolveBug(b)">标记已修复</button></span>
              <span v-if="store.role === 'qa' && b.status === 'resolved' && req.stage === 'qa'" class="row-actions">
                <button type="button" class="quiet" @click="store.regressBug(b, true)">回归通过</button><button type="button" class="danger" @click="store.regressBug(b, false)">回归失败</button></span>
            </li>
            <li v-if="!bugs.length" class="muted">还没有 Bug。</li>
          </ul>
        </div>
      </div>
      <div v-if="store.role === 'qa' && req.stage === 'qa'" class="between qa-actions">
        <p class="muted">测试任务：{{ testTask ? TASK_STATUS_LABEL[testTask.status] : '未拆分' }} · 未解决 Bug {{ activeBugs.length }} 个<template v-if="activeBugs.length">（存在未解决 Bug 时不能判定通过）</template></p>
        <div class="row-actions">
          <button type="button" class="danger" @click="rejecting = { action: '退回研发', to: 'dev', needsNote: true, kind: 'reject' }; note = ''">退回研发</button>
          <button type="button" class="primary" :disabled="!!activeBugs.length" @click="submitTest">测试通过</button>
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
            <a v-if="l.deliverable" :href="l.deliverable" target="_blank" rel="noopener">{{ l.deliverable }}</a></div>
        </li>
      </ol>
    </section>

    <div v-if="rejecting" class="modal-mask" data-vue="1" @click.self="rejecting = null">
      <section class="dialog" role="dialog" aria-modal="true" aria-label="退回">
        <header><h2>{{ rejecting.action }}</h2></header>
        <p class="muted">退回后相关任务将重新打开，需求回到「{{ STAGE_LABEL[rejecting.to] }}」。请说明原因，便于上游处理。</p>
        <label>退回原因 / 待补充内容<textarea data-vue="1" rows="4" v-model="note" placeholder="例：缺少异常场景说明"></textarea></label>
        <div class="between"><button type="button" class="quiet" @click="rejecting = null">取消</button>
          <button type="button" class="danger" :disabled="!note.trim()" @click="confirmReject">确认退回</button></div>
      </section>
    </div>
  </div>
</template>
