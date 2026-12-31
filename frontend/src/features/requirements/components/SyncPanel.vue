<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { TASK_KIND_LABEL } from '../domain'
import { decodePreview, statusName } from '../sync'
import type { useRequirementStore } from '../store'

const props = defineProps<{ store: ReturnType<typeof useRequirementStore> }>()
const sync = computed(() => props.store.sync)
const req = computed(() => props.store.requirement)
const tasks = computed(() => req.value ? props.store.tasksOf(req.value.id) : [])
const published = computed(() => tasks.value.filter(t => t.remoteId))
const uncertain = computed(() => tasks.value.filter(t => t.publishId && !t.remoteId))
const remoteTasks = computed(() => {
  const seen = new Set(published.value.map(t => t.remoteId))
  return (req.value?.remoteTasks || []).filter(t => {
    if (!t.id || seen.has(t.id)) return false
    seen.add(t.id)
    return true
  })
})
const taskSummary = computed(() => {
  const counts = new Map<string, number>()
  for (const status of [...published.value.map(t => t.remoteStatus), ...remoteTasks.value.map(t => t.status)]) {
    const label = statusName(status)
    counts.set(label, (counts.get(label) || 0) + 1)
  }
  return [...counts].map(([name, count]) => name + ' ' + count).join('、')
})
const product = computed(() => props.store.products.find(p => p.id === req.value?.productId))
const productId = computed(() => product.value?.product_id || req.value?.remoteProductId)
const projectId = computed(() => product.value?.executions.find(p => p.id === req.value?.projectId)?.zentao_id)
const stories = computed(() => sync.value.stories.filter(s => s.product_id === productId.value))
const shared = computed(() => !!req.value?.teamRevision)
const writable = computed(() => !!req.value && props.store.role === 'product' && !req.value.archived &&
  req.value.stage !== 'done' && (!shared.value || (sync.value.enabled && sync.value.online)))
const lockedStory = computed(() => published.value.length > 0 || uncertain.value.length > 0)
const canPublish = computed(() => writable.value && !!req.value?.storyId && !!product.value?.product_id && !!projectId.value)
const expanded = ref(false)
const directory = ref('')
const story = ref('')
const recovery = ref<Record<string, string>>({})
const linking = ref('')
const preview = ref<(ReturnType<typeof decodePreview> & { taskId: string }) | null>(null)
const pending = ref('')
const busy = computed(() => !!pending.value || props.store.busy || props.store.loading)
const error = ref('')
const notice = ref('')
const sameTitle = computed(() => remoteTasks.value.filter(t => t.title.trim() === preview.value?.name.trim()))
let generation = 0

watch(() => sync.value.directory, path => { directory.value = path }, { immediate: true })
watch(() => req.value?.id, () => {
  generation++
  pending.value = error.value = notice.value = ''
  recovery.value = {}
  linking.value = ''
  expanded.value = false
})
watch([() => req.value?.id, () => req.value?.updatedAt, () => req.value?.storyId, () => sync.value.directory], () => {
  story.value = req.value?.storyId || ''
  preview.value = null
}, { immediate: true })
onBeforeUnmount(() => { generation++ })

async function run(action: string, body?: Record<string, unknown>) {
  if (busy.value) return
  const seq = ++generation
  const previous = req.value?.updatedAt
  if (action !== 'publish-reconcile') linking.value = ''
  pending.value = action
  error.value = notice.value = ''
  preview.value = null
  try {
    if (action === 'pick') {
      const picked = await props.store.pickDirectory()
      if (seq === generation && picked) directory.value = picked
      return
    }
    const result = await props.store.syncAction(action, body)
    if (seq !== generation) return
    if (action === 'publish-preview') {
      if (!canPublish.value || req.value?.updatedAt !== previous) throw Error('需求已更新，请重新预览。')
      const data = decodePreview(result)
      if (data.project !== projectId.value || data.story !== req.value?.storyId) {
        throw Error('预览的禅道项目或需求与当前记录不符，请先同步。')
      }
      preview.value = { ...data, taskId: String(body?.task_id) }
    } else if (action === 'publish-reconcile' || action === 'publish-clear') {
      delete recovery.value[String(body?.task_id)]
      linking.value = ''
      if (action === 'publish-clear') notice.value = '已解除待核验状态。系统不会自动重试，如需创建请重新预览。'
    } else if (action === 'team-set') {
      directory.value = sync.value.directory
    }
  } catch (reason) {
    if (seq === generation) {
      error.value = reason instanceof Error ? reason.message : '操作失败，请检查连接。'
      if (action === 'publish-confirm') notice.value = '请先核对禅道任务，避免重复创建。'
    }
  } finally {
    if (seq === generation) pending.value = ''
  }
}

function configure(path: string) {
  if (!path && !confirm('关闭后会隐藏这个团队目录的记录，重新连接可以恢复。确认关闭？')) return
  void run('team-set', { directory: path, confirm: true })
}
function share() {
  if (!writable.value || !sync.value.online || !req.value || shared.value) return
  if (confirm('将「' + (req.value.title || req.value.code) + '」共享到 ' + sync.value.directory +
    '？\n需求正文、附件链接、任务负责人、用例和 Bug 等记录将对目录成员可见，后续修改自动同步。')) {
    void run('team-share', { confirm: true })
  }
}
function publish() {
  const p = preview.value
  if (p && canPublish.value && tasks.value.some(t => t.id === p.taskId && !t.remoteId && !t.publishId)) {
    void run('publish-confirm', { task_id: p.taskId, ticket: p.ticket, confirm: true })
  }
}
function clearPending(taskId: string) {
  const task = uncertain.value.find(t => t.id === taskId)
  if (!task || !writable.value || busy.value) return
  if (confirm('你已在禅道核实「' + task.title + '」没有创建吗？\n如已创建，请取消并按编号关联，以免重复创建。提交满 5 分钟后才可解除，解除后不会自动重试。')) {
    void run('publish-clear', { task_id: taskId, confirm: true, checked_absent: true })
  }
}
</script>
<template>
  <section class="req-sync" aria-label="需求协作与同步" data-vue="1">
    <div class="between muted requirement-scope">
      <div class="req-sync-row">
        <span>{{ sync.enabled ? sync.online ? '团队已连接' : '团队离线' : '未启用团队共享' }}</span>
        <span v-if="req && sync.enabled">{{ shared ? '已共享' : '本机需求' }}</span>
        <span v-if="req?.storyId">禅道需求 #{{ req.storyId }} · {{ statusName(req.storyStatus) }}</span>
        <span v-if="taskSummary">禅道任务 {{ published.length + remoteTasks.length }} 项 · {{ taskSummary }}</span>
        <strong v-if="uncertain.length">{{ uncertain.length }} 项待核验</strong>
        <span v-if="sync.synced_at">上次同步 {{ sync.synced_at.replace('T', ' ').slice(0, 16) }}</span>
      </div>
      <div class="req-sync-row">
        <button type="button" class="link" :disabled="busy" @click="run('sync')">{{ pending === 'sync' ? '同步中…' : '立即同步' }}</button>
        <button type="button" class="link" :aria-expanded="expanded" :disabled="busy" @click="expanded = !expanded; preview = null">{{ expanded ? '收起' : '协作与禅道' }}</button>
      </div>
    </div>
    <p v-if="error" class="notice error" role="alert">{{ error }} {{ notice }}</p>
    <p v-else-if="notice" class="notice" role="status">{{ notice }}</p>
    <div v-if="sync.warnings.length" class="notice error" role="status">
      <div v-for="(message, index) in sync.warnings.slice(0, expanded ? undefined : 1)" :key="index">{{ message }}</div>
      <button v-if="!expanded && sync.warnings.length > 1" class="link" type="button" @click="expanded = true">查看全部 {{ sync.warnings.length }} 条</button>
    </div>
    <div v-if="expanded" class="req-sync-body">
      <div v-if="!req">
        <div class="req-sync-row">
          <strong>团队共享目录</strong>
          <input v-model="directory" class="grow" type="text" data-vue="1" aria-label="团队共享目录" placeholder="本机已挂载的团队目录路径" :disabled="busy" />
          <button type="button" class="quiet" :disabled="busy" @click="run('pick')">选择目录</button>
          <button type="button" class="primary" :disabled="busy || !directory.trim() || (sync.enabled && directory.trim() === sync.directory)" @click="configure(directory.trim())">{{ sync.enabled ? '切换目录' : '启用共享' }}</button>
          <button v-if="sync.enabled" type="button" class="quiet" :disabled="busy" @click="configure('')">关闭共享</button>
        </div>
        <p class="muted">请选择有访问控制的可信局域网共享目录。各设备挂载同一目录后自动读取共享需求，本机需求由产品经理逐条共享。</p>
        <p class="muted">同步会读取禅道需求和关联任务状态。创建禅道任务前需在需求详情中逐条确认。</p>
      </div>
      <template v-else>
        <div class="req-sync-row">
          <strong>团队共享</strong>
          <span v-if="!sync.enabled" class="muted">返回列表，在「协作与禅道」中启用团队目录。</span>
          <span v-else-if="!sync.online" class="muted">请重新连接共享目录并同步。</span>
          <span v-else-if="shared" class="muted">本条需求的后续修改会自动同步到团队目录。</span>
          <button v-else-if="writable" type="button" class="quiet" :disabled="busy" @click="share">共享这条需求</button>
          <span v-else class="muted">本条需求尚未共享。</span>
        </div>
        <div class="req-sync-row">
          <strong>禅道需求</strong>
          <template v-if="writable && productId && !lockedStory">
            <select v-model="story" class="grow" data-vue="1" aria-label="关联禅道需求" :disabled="busy || !!preview">
              <option value="">未关联</option>
              <option v-if="req.storyId && !stories.some(s => s.id === req?.storyId)" :value="req.storyId">#{{ req.storyId }} · 当前关联</option>
              <option v-for="s in stories" :key="s.id" :value="s.id">#{{ s.id }} {{ s.title }} · {{ statusName(s.status) }}</option>
            </select>
            <button type="button" class="quiet" :disabled="busy || story === (req.storyId || '')" @click="run('story-bind', { story_id: story })">{{ story ? '确认关联' : '解除关联' }}</button>
            <span v-if="!stories.length" class="muted">此产品暂无候选需求，请先同步。</span>
          </template>
          <span v-else-if="req.storyId">#{{ req.storyId }} {{ stories.find(s => s.id === req?.storyId)?.title }}</span>
          <span v-else class="muted">{{ writable ? '请先关联禅道产品。' : '未关联' }}</span>
        </div>
        <div v-if="remoteTasks.length" class="req-sync-tasks">
          <strong>禅道已有任务</strong>
          <div v-for="remote in remoteTasks" :key="remote.id" class="req-sync-row">
            <span>#{{ remote.id }}</span><span class="grow">{{ remote.title }}</span>
            <span>{{ remote.owner || '未指派' }} · {{ statusName(remote.status) }}</span>
          </div>
        </div>
        <div v-if="tasks.length" class="req-sync-tasks">
          <strong>已拆分任务</strong>
          <p v-if="writable && !canPublish" class="muted">请先选择对应的本机项目并关联禅道需求，再创建任务。</p>
          <div v-for="task in tasks" :key="task.id" class="req-sync-row">
            <span>{{ TASK_KIND_LABEL[task.kind] }}</span><span class="grow">{{ task.title }}</span><span>{{ task.owner || '未指派' }}</span>
            <span v-if="task.remoteId">禅道任务 #{{ task.remoteId }} · {{ statusName(task.remoteStatus) }}</span>
            <template v-else-if="task.publishId || linking === task.id">
              <strong v-if="task.publishId">结果待核验</strong>
              <template v-if="writable">
                <button v-if="!task.publishId" type="button" class="link" :disabled="busy" @click="linking = ''">取消</button>
                <input v-model.trim="recovery[task.id]" data-vue="1" inputmode="numeric" aria-label="待核验的禅道任务编号" placeholder="禅道任务编号" :disabled="busy" />
                <button type="button" class="quiet" :disabled="busy || !!preview || story !== req.storyId || !/^[1-9]\d*$/.test(recovery[task.id] || '')"
                  @click="run('publish-reconcile', { task_id: task.id, remote_id: recovery[task.id], confirm: true })">核验并关联</button>
                <button v-if="task.publishId" type="button" class="link" :disabled="busy || !!preview" @click="clearPending(task.id)">确认未创建</button>
              </template>
            </template>
            <template v-else-if="canPublish">
              <button type="button" class="link" :disabled="busy || !!preview || story !== req.storyId" @click="linking = task.id">关联已有任务</button>
              <button type="button" class="quiet" :disabled="busy || !!preview || story !== req.storyId" @click="run('publish-preview', { task_id: task.id })">预览创建</button>
            </template>
            <span v-else class="muted">未关联</span>
          </div>
          <p v-if="uncertain.length && writable" class="muted">请先到禅道核对。已创建的任务按编号关联，确实未创建的任务可在提交满 5 分钟后解除待核验状态，系统不会自动重试。</p>
        </div>
        <section v-if="preview && canPublish" class="req-sync-preview" aria-label="禅道任务预览">
          <strong>即将在禅道创建 1 项任务</strong>
          <dl>
            <div><dt>项目</dt><dd>#{{ preview.project }}</dd></div>
            <div><dt>关联需求</dt><dd>#{{ preview.story }}</dd></div>
            <div><dt>任务名称</dt><dd>{{ preview.name }}</dd></div>
            <div><dt>指派账号</dt><dd>{{ preview.assignedTo }}</dd></div>
            <div><dt>类型与优先级</dt><dd>{{ preview.type }} · P{{ preview.pri }}</dd></div>
            <div><dt>预计工时</dt><dd>{{ preview.estimate }} 小时</dd></div>
            <div><dt>起止日期</dt><dd>{{ preview.start || '未定' }} 至 {{ preview.deadline || '未定' }}</dd></div>
          </dl>
          <p v-if="preview.desc" class="req-sync-text">{{ preview.desc }}</p>
          <p v-if="sameTitle.length" class="notice error" role="alert">已有同名任务 {{ sameTitle.map(t => '#' + t.id).join('、') }}，请先核对，避免重复创建。</p>
          <p>请核对指派人的禅道账号。创建后无法在这里撤回。</p>
          <div class="req-sync-row">
            <button type="button" class="quiet" :disabled="busy" @click="preview = null">取消</button>
            <button type="button" class="primary" :disabled="busy" @click="publish">确认创建禅道任务</button>
          </div>
        </section>
      </template>
    </div>
  </section>
</template>
