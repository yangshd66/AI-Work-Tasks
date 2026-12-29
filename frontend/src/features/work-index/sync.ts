import { computed, ref, shallowRef } from 'vue'
import { defineStore } from 'pinia'
import type { WorkspaceTransport } from '../../api/workspaceClient'
import type { SyncMeta } from '../dashboard/types'

/** Shared ZenTao synchronisation state. Every page (dashboard / tasks / Bugs / status bar) reads the
 * same ``meta`` and the same ``syncing`` flag, so one run updates all of them and nobody fires a
 * second request while one is in flight. The shell seeds ``meta`` from ``state.sync`` after each
 * ``load()``; ``run`` calls ``sync-all`` and the shell reloads its snapshot afterwards. */
export const useSyncStore = defineStore('sync', () => {
  const meta = shallowRef<SyncMeta | null>(null)
  const syncing = ref(false)
  const error = ref('')
  const lastMessage = ref('')
  let inFlight: Promise<SyncMeta | null> | null = null

  const updatedAt = computed(() => {
    const at = meta.value?.at
    if (!at) return 0
    const t = new Date(at).getTime()
    return Number.isFinite(t) ? t : 0
  })
  const failed = computed(() => !!meta.value && meta.value.ok === false)
  const summary = computed(() => Object.values(meta.value?.steps || {}).map(s => s.message).join(' · '))

  function seed(next: SyncMeta | null | undefined) { if (next) meta.value = next }

  /** The legacy shell runs its own ``sync`` request (it needs the imported keys); it announces
   * start / end through this event so every SyncStatus instance shows the same spinner. */
  if (typeof document !== 'undefined') {
    document.addEventListener('aiw:syncing', (e: Event) => {
      syncing.value = !!(e as CustomEvent<{ syncing?: boolean }>).detail?.syncing
    })
  }

  async function run(transport: WorkspaceTransport, background = false, notify?: (message: string, error?: boolean) => void): Promise<SyncMeta | null> {
    if (inFlight) return inFlight
    syncing.value = true
    error.value = ''
    const job = (async () => {
      try {
        const raw = await transport('sync-all', { background })
        const r = (raw || {}) as { message?: string; ok?: boolean; sync?: SyncMeta; warnings?: string[] }
        meta.value = r.sync || meta.value
        lastMessage.value = r.message || ''
        if (r.ok === false) {
          error.value = (r.warnings || []).join('；') || r.message || '同步部分失败'
          notify?.(r.message || '同步部分失败，已保留上次数据。', true)
        } else notify?.(r.message || '已同步禅道。')
        return meta.value
      } catch (e) {
        error.value = (e as Error).message || '同步失败。'
        notify?.(error.value, true)
        return null
      } finally { syncing.value = false; inFlight = null }
    })()
    inFlight = job
    return job
  }

  return { meta, syncing, error, lastMessage, updatedAt, failed, summary, seed, run }
})

export type SyncStore = ReturnType<typeof useSyncStore>
