import { computed, ref, shallowRef } from 'vue'
import { defineStore } from 'pinia'
import { buildProjectList } from './selectors'
import type { ProjectListInput } from './types'

export interface ProjectsSnapshot extends ProjectListInput {
  role: 'dev' | 'test' | 'admin' | string
  tools: Record<string, string>
}

/* The legacy shell owns the request transport and the workspace snapshot; this store only
 * keeps what the project list needs between renders (search, folded groups, sync state). */
export const useProjectsStore = defineStore('projects', () => {
  const snapshot = shallowRef<ProjectsSnapshot>({ profiles: [], tasks: [], defaults: {}, toolOrder: [], week: '', role: '', tools: {} })
  const query = ref('')
  const collapsed = ref<Set<string>>(new Set())
  const syncing = ref(false)
  const syncingTasks = ref(false)

  const input = computed<ProjectListInput>(() => ({
    profiles: snapshot.value.profiles, tasks: snapshot.value.tasks, defaults: snapshot.value.defaults,
    toolOrder: snapshot.value.toolOrder, week: snapshot.value.week
  }))
  /** 研发 / 测试 only see projects that carry one of their unfinished tasks; admins see the whole tree. */
  const isAdmin = computed(() => snapshot.value.role === 'admin')
  const mineOnly = computed(() => !isAdmin.value)
  const view = computed(() => buildProjectList(input.value, query.value, mineOnly.value))
  const isEmpty = computed(() => !view.value.active.length && !view.value.archived.length && !view.value.unbound.length)

  function replace(next: ProjectsSnapshot) { snapshot.value = next }
  function setQuery(value: string) { query.value = value }
  function toggle(id: string) {
    const next = new Set(collapsed.value)
    if (next.has(id)) next.delete(id); else next.add(id)
    collapsed.value = next
  }
  return { snapshot, query, collapsed, syncing, syncingTasks, view, isEmpty, isAdmin, mineOnly, replace, setQuery, toggle }
})
