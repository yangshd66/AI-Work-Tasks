<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useBugsStore } from '../store'
import { candidateHint, candidateLabel, detailFacts, shortLink } from '../selectors'
import { RESOLUTIONS } from '../types'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import BugDevPanel from './BugDevPanel.vue'
import { useIcons } from '../../../shared/composables/useIcons'

/** Right-side drawer: Bug detail (repro steps, links, ZenTao history), task binding (change / unlink)
 * and the「解决 Bug」write-back form. One component, three modes; the resolve text lives in the store so
 * a failed write-back never clears what the user typed. Native ``<dialog>`` keeps focus / Escape
 * handling consistent with the legacy modal. */
const store = useBugsStore()
const icons = useIcons()
const emit = defineEmits<{ (e: 'resolve-submit', id: string): void; (e: 'bind-submit', id: string, key: string, createNew: boolean): void; (e: 'unbind', id: string): void; (e: 'close'): void; (e: 'develop', payload: { key: string; text: string; full: boolean }): void; (e: 'openTask', key: string): void }>()

const id = computed(() => store.dialogs.detail || store.dialogs.bind || store.dialogs.resolve)
const mode = computed(() => (store.dialogs.detail ? 'detail' : store.dialogs.bind ? 'bind' : store.dialogs.resolve ? 'resolve' : ''))
const row = computed(() => (id.value ? store.row(id.value) : undefined))
const detail = computed(() => (id.value ? store.detail[id.value] : undefined))
const facts = computed(() => (detail.value ? detailFacts(detail.value) : []))
const el = ref<HTMLDialogElement | null>(null)
const confirmUnlink = ref(false)
const createNew = ref(false)

watch(id, (next, prev) => {
  if (next && !prev) { confirmUnlink.value = false; store.bindError = ''; createNew.value = !store.bindPicker.items.some(t => t.selectable); el.value?.showModal() }
  else if (!next) el.value?.close()
}, { flush: 'post' })

function onBackdrop(e: MouseEvent) { if (e.target === el.value) close() }
function close() { store.closeDialogs(); emit('close') }
function submitBind() {
  emit('bind-submit', id.value, store.bindChoice, createNew.value)
}
</script>
<template>
  <dialog ref="el" class="confirm bug-dialog" @cancel="close" @click="onBackdrop">
    <div v-if="row || detail" class="bug-dialog-body">
      <header class="between bug-dialog-head">
        <h3><span class="bug-id">#{{ id }}</span> {{ detail?.title || row?.title || '' }}</h3>
        <button type="button" class="quiet" @click="close">关闭</button>
      </header>

      <!-- bind: pick a task (open first, closed disabled) or create a new 修 Bug task -->
      <section v-if="mode === 'bind'" class="stack small-gap">
        <p>将 Bug <strong>#{{ id }}</strong> {{ row?.title }} 绑定到任务；绑定后可在任务页按步骤修复并回写禅道。</p>
        <p class="hint" style="margin-top:0">{{ candidateHint(store.bindPicker, store.localBugCount) }}</p>
        <label v-if="store.bindPicker.items.length && !createNew">选择任务（本地修 Bug 任务 / 远端未完成任务）
          <select v-model="store.bindChoice">
            <option value="">请选择…</option>
            <option v-for="t in store.bindPicker.items" :key="t.key" :value="t.key" :disabled="!t.selectable || ['done','pause','closed','cancel'].includes(t.status)">{{ candidateLabel(t) }}{{ t.selectable && !['done','pause','closed','cancel'].includes(t.status) ? '' : ' — 不可选' }}</option>
          </select>
        </label>
        <label class="tick"><input v-model="createNew" type="checkbox"> 新建「修 Bug」任务并绑定</label>
        <p v-if="store.bindError" class="warning">{{ store.bindError }}</p>
        <div class="actions">
          <button type="button" class="quiet" @click="close">取消</button>
          <button type="button" class="primary" :disabled="store.loading || (!createNew && !store.bindChoice)" @click="submitBind">{{ createNew ? '新建并绑定' : '绑定并打开任务' }}</button>
        </div>
      </section>

      <!-- detail: facts, repro steps, links, history; binding change / unlink, open task, chat, resolve -->
      <section v-else-if="mode === 'detail'" class="stack small-gap">
        <div v-if="store.detailLoading === id" class="score-loading"><span class="spinner"></span><span>正在读取禅道 Bug 详情…</span></div>
        <p v-else-if="store.detailError" class="warning">{{ store.detailError }}</p>
        <template v-else-if="detail">
          <div class="task-facts bug-facts"><span v-for="[k, v] in facts" :key="k" class="fact"><small>{{ k }}</small>{{ v }}</span></div>
          <details v-if="detail.steps" class="source" open><summary>复现步骤</summary><p class="bug-steps">{{ detail.steps }}</p></details>
          <p v-else class="hint">这个 Bug 没有填写复现步骤。</p>
          <p v-if="detail.upstream_links?.length" class="hint">相关链接：<template v-for="l in detail.upstream_links" :key="l"><a :href="l" target="_blank" rel="noopener">{{ shortLink(l) }}</a> </template></p>
          <details v-if="detail.history?.length" class="source"><summary>禅道处理动态 · {{ detail.history.length }}</summary>
            <p v-for="(e, i) in detail.history" :key="i"><small>{{ e.when }} {{ e.who }} {{ e.action }}</small><template v-if="e.note"><br>{{ e.note }}</template></p>
          </details>
          <div class="between bug-dialog-bind">
            <p class="hint" style="margin:0">已绑定任务：<button v-if="row?.bound?.key" type="button" class="link" data-action="bug-open-task" :data-key="row.bound.key">{{ row.bound.name || row.bound.key }}</button><span v-else>未绑定</span><span v-if="row?.bound?.auto" class="tag auto">自动关联</span></p>
            <span class="actions">
              <button type="button" class="quiet" data-action="bug-bind-open" :data-id="id">更换关联</button>
              <button v-if="row?.bound?.key" type="button" class="quiet danger" @click="confirmUnlink = true">解除关联</button>
            </span>
          </div>
          <div v-if="confirmUnlink" class="confirm-inline">
            <p>解除后不再自动关联，禅道中的任务与 Bug 依然保持关联。解除关联？</p>
            <div class="actions">
              <button type="button" class="quiet" @click="confirmUnlink = false">取消</button>
              <button type="button" class="danger" @click="emit('unbind', id); confirmUnlink = false">解除关联</button>
            </div>
          </div>
          <div class="actions">
            <a v-if="detail.url" class="button text" :href="detail.url" target="_blank" rel="noopener">在禅道打开</a>
            <button type="button" class="quiet" data-action="bug-chat" :data-id="id">进入会话</button>
            <button v-if="detail.raw_status !== 'closed'" type="button" class="primary" data-action="bug-resolve-open" :data-id="id">解决 Bug</button>
          </div>
          <!-- 7.0 处理流程：研发记录 / 合并请求 / 验证 / 方案草稿，折叠在详情末尾。 -->
          <BugDevPanel :bug-id="id" :bound-key="row?.bound?.key" :bound-name="row?.bound?.name"
            @develop="p => emit('develop', p)" @open-task="k => emit('openTask', k)"
            @fill-resolve="t => { store.openResolve(id); store.resolveForm.comment = t }" />
        </template>
      </section>

      <!-- resolve: write-back form. Values live in the store; a failed write keeps the text. -->
      <section v-else-if="mode === 'resolve'" class="stack small-gap">
        <p><strong>#{{ id }}</strong> {{ row?.title }}</p>
        <label>处理记录（写入禅道备注）<textarea v-model="store.resolveForm.comment" rows="5" maxlength="6000" placeholder="根因、改动文件、验证步骤"></textarea></label>
        <div class="grid">
          <label>解决版本<input v-model="store.resolveForm.resolvedBuild" maxlength="100" placeholder="如 trunk / 2.3.1"></label>
          <label>解决方案<select v-model="store.resolveForm.resolution"><option v-for="[k, name] in RESOLUTIONS" :key="k" :value="k">{{ name }}</option></select></label>
        </div>
        <label class="tick"><input v-model="store.resolveForm.log_task" type="checkbox"> 是否记录日志到任务中{{ row?.bound?.name ? `（写入禅道任务「${row.bound.name}」备注）` : '（Bug 绑定禅道任务后生效）' }}</label>
        <p class="hint">解决会直接回写禅道；勾选后会同时把处理记录作为备注写入所绑定的禅道任务。</p>
        <p v-if="store.resolveError" class="warning">{{ store.resolveError }}</p>
        <div class="actions">
          <button type="button" class="quiet" @click="close">取消</button>
          <button type="button" class="primary" :disabled="store.submitting" @click="emit('resolve-submit', id)">{{ store.submitting ? '回写中…' : '回写禅道' }}</button>
        </div>
      </section>
    </div>
  </dialog>
</template>
