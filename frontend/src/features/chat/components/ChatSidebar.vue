<script setup lang="ts">
/* Session tree, Antumi-style: rows are **sub projects (nodes)** with the parent product in brackets,
 * tasks under them, sessions under tasks. Only paths carrying a session are listed; sessions on an
 * unregistered checkout go to「其他会话」with the folder as caption. Search, pin, rename, delete,
 * folding, and the drag handle for the width live here. */
import { computed, ref } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import { useChatStore } from '../store'
import { relativeTime } from '../selectors'
import type { ChatSessionSummary } from '../types'

const props = defineProps<{ icons: Record<string, string> }>()
const store = useChatStore()
const menu = ref<{ id: string; x: number; y: number } | null>(null)
const renaming = ref<{ id: string; value: string } | null>(null)
const tree = computed(() => store.tree)
const runningIn = (s: ChatSessionSummary) => s.status === 'running'
const currentId = computed(() => store.current?.id || '')
const menuPinned = computed(() => !!menu.value && !!store.state.sessions.find(s => s.id === menu.value?.id)?.pinned)

function contextMenu(event: MouseEvent, id: string) {
  event.preventDefault()
  menu.value = { id, x: event.clientX, y: event.clientY }
}
function closeMenu() { menu.value = null }
async function renameFromMenu() {
  const id = menu.value?.id
  if (!id) return
  const target = store.state.sessions.find(s => s.id === id)
  renaming.value = { id, value: target?.title || '' }
  closeMenu()
}
async function saveRename() {
  const r = renaming.value
  renaming.value = null
  if (!r || !r.value.trim()) return
  try { await store.rename(r.id, r.value.trim().slice(0, 60)) } catch (e) { store.runtime?.notify((e as Error).message, true) }
}
async function deleteFromMenu() {
  const id = menu.value?.id
  closeMenu()
  if (!id) return
  const target = store.state.sessions.find(s => s.id === id)
  if (!confirm(`删除会话「${target?.title || '新会话'}」？此操作不可恢复。`)) return
  try { await store.remove(id) } catch (e) { store.runtime?.notify((e as Error).message, true) }
}
async function togglePinFromMenu() {
  const id = menu.value?.id
  closeMenu()
  if (id) await store.togglePin(id)
}

/* Width drag: the handle sits on the sidebar's right edge; the value is persisted by the store. */
const dragging = ref(false)
function startDrag(event: MouseEvent) {
  dragging.value = true
  const startX = event.clientX
  const startWidth = store.width
  const move = (e: MouseEvent) => store.setWidth(startWidth + e.clientX - startX)
  const up = () => { dragging.value = false; window.removeEventListener('mousemove', move); window.removeEventListener('mouseup', up) }
  window.addEventListener('mousemove', move)
  window.addEventListener('mouseup', up)
  event.preventDefault()
}
</script>

<template>
  <aside class="chat-side" :class="{ collapsed: store.collapsed }">
    <header class="chat-side-head">
      <button type="button" class="chat-new-btn" @click="store.startNew()" title="新会话"><BaseIcon :path="icons.plus || ''" /><span>新会话</span></button>
      <button type="button" class="mini chat-side-toggle" :aria-label="store.collapsed ? '展开会话列表' : '折叠会话列表'" :title="store.collapsed ? '展开（⌘B）' : '折叠（⌘B）'"
        @click="store.setCollapsed(!store.collapsed)"><BaseIcon :path="icons.sidebar || ''" /></button>
    </header>
    <div class="chat-side-search">
      <BaseIcon :path="icons.search || ''" /><input data-vue="1" :value="store.query" @input="store.query = ($event.target as HTMLInputElement).value" placeholder="搜索会话" aria-label="搜索会话">
    </div>
    <div class="chat-side-list">
      <template v-if="tree.nodes.length">
        <section v-for="node in tree.nodes" :key="node.id" class="chat-tree-node">
          <div class="chat-proj-row">
            <button type="button" class="chat-proj-toggle" :aria-expanded="!store.folded.has('n:' + node.id)" @click="store.toggleFold('n:' + node.id)" :title="node.parent ? node.parent + ' / ' + node.name : node.name">
              <span class="chat-proj-caret"><BaseIcon :path="icons.chevron || ''" /></span>
              <BaseIcon :path="icons.layer || ''" class="chat-proj-icon" />
              <span class="chat-proj-name">{{ node.name }}</span>
              <small v-if="node.parent" class="chat-proj-parent">{{ node.parent }}</small>
            </button>
            <button type="button" class="mini chat-proj-add" :aria-label="'在 ' + node.name + ' 新建会话'" title="在这里新建会话" @click="store.newInNode(node)"><BaseIcon :path="icons.plus || ''" /></button>
          </div>
          <div v-if="!store.folded.has('n:' + node.id)" class="chat-tree-children">
            <button v-for="s in node.sessions" :key="s.id" type="button" class="chat-item chat-leaf" :class="{ selected: s.id === currentId }" :title="s.title" @click="store.open(s.id)" @contextmenu="contextMenu($event, s.id)">
              <span v-if="s.pinned" class="chat-pin" :title="'置顶'"><BaseIcon :path="icons.pin || ''" /></span>
              <span class="chat-item-main"><span class="chat-item-title">{{ s.title || '新会话' }}</span></span>
              <small class="chat-item-stamp">{{ relativeTime(s.updated) }}</small>
              <span v-if="runningIn(s)" class="chat-item-state running" aria-label="执行中"><i></i></span>
            </button>
            <div v-for="task in node.tasks" :key="task.key" class="chat-task-group">
              <button type="button" class="chat-task" :title="task.project || task.name" @click="store.newForTask(task.key, task.name)">
                <BaseIcon :path="icons.tasks || ''" /><span class="clip">{{ task.name }}</span>
              </button>
              <button v-for="s in task.sessions" :key="s.id" type="button" class="chat-item chat-leaf" :class="{ selected: s.id === currentId }" :title="s.title" @click="store.open(s.id)" @contextmenu="contextMenu($event, s.id)">
                <span v-if="s.pinned" class="chat-pin"><BaseIcon :path="icons.pin || ''" /></span>
                <span class="chat-item-main"><span class="chat-item-title">{{ s.title === task.name || !s.title ? s.title || task.name : s.title }}</span></span>
                <small class="chat-item-stamp">{{ relativeTime(s.updated) }}</small>
                <span v-if="runningIn(s)" class="chat-item-state running" aria-label="执行中"><i></i></span>
              </button>
            </div>
          </div>
        </section>
      </template>
      <section v-if="tree.other.length" class="chat-group">
        <div class="chat-group-title"><span>其他会话</span><b>{{ tree.other.length }}</b></div>
        <button v-for="s in tree.other" :key="s.id" type="button" class="chat-item chat-leaf" :class="{ selected: s.id === currentId }" :title="s.title" @click="store.open(s.id)" @contextmenu="contextMenu($event, s.id)">
          <span v-if="s.pinned" class="chat-pin"><BaseIcon :path="icons.pin || ''" /></span>
          <span class="chat-item-main"><small v-if="s._repo" class="chat-leaf-repo">{{ s._repo }}</small><span class="chat-item-title">{{ s.title || '新会话' }}</span></span>
          <small class="chat-item-stamp">{{ relativeTime(s.updated) }}</small>
          <span v-if="runningIn(s)" class="chat-item-state running" aria-label="执行中"><i></i></span>
        </button>
      </section>
      <div v-if="!tree.nodes.length && !tree.other.length" class="chat-tree-empty">
        <p>{{ store.query ? '没有匹配的会话。' : '还没有会话。' }}</p>
        <p v-if="!store.query" class="hint">点「新会话」选一个工作区开始；会话会按 子项目（主项目）→ 任务 整理在这里。</p>
      </div>
    </div>
    <div v-if="renaming" class="chat-inline-rename">
      <input v-model="renaming.value" maxlength="60" aria-label="会话标题" data-vue="1" @keydown.enter.prevent="saveRename" @keydown.esc="renaming = null" @blur="saveRename">
    </div>
    <div v-if="menu" class="chat-ctx-backdrop" @click="closeMenu" @contextmenu.prevent="closeMenu">
      <div class="chat-ctx" :style="{ left: menu.x + 'px', top: menu.y + 'px' }" role="menu">
        <button type="button" role="menuitem" @click="togglePinFromMenu">{{ menuPinned ? '取消置顶' : '置顶' }}</button>
        <button type="button" role="menuitem" @click="renameFromMenu">重命名</button>
        <button type="button" role="menuitem" class="danger" @click="deleteFromMenu">删除</button>
      </div>
    </div>
    <div v-if="!store.collapsed" class="chat-resize" role="separator" aria-orientation="vertical" @mousedown="startDrag"></div>
  </aside>
</template>
