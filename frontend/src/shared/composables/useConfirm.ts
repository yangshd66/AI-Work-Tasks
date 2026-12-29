import { reactive } from 'vue'

export interface ConfirmOptions {
  title?: string
  /** Shown in the body; may describe consequences (what is kept, what is lost). */
  message: string
  okLabel?: string
  cancelLabel?: string
  /** Destructive actions render the confirm button in the danger tone. */
  danger?: boolean
}

interface Pending extends ConfirmOptions { resolve: (ok: boolean) => void }

/**
 * App-level confirmation dialog state. One ``ConfirmDialog`` is mounted per Vue root and reads this
 * store; ``ask`` resolves ``true`` when the user confirms. Nothing is sent anywhere — the caller
 * decides what to do after confirmation.
 */
export function useConfirm() {
  const pending = reactive<{ current: Pending | null }>({ current: null })
  function ask(options: ConfirmOptions): Promise<boolean> {
    return new Promise(resolve => { pending.current = { ...options, resolve } })
  }
  function settle(ok: boolean) {
    const p = pending.current
    pending.current = null
    p?.resolve(ok)
  }
  return { pending, ask, settle }
}

export type ConfirmStore = ReturnType<typeof useConfirm>
