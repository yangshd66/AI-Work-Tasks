<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { ConfirmStore } from '../composables/useConfirm'

/** Native ``<dialog>`` bound to a ``useConfirm`` store. Styled by the legacy ``dialog`` rules (same look
 * as the legacy ``#modal``). Escape / backdrop click = cancel; the confirm button is the submit. */
const props = defineProps<{ store: ConfirmStore }>()
const el = ref<HTMLDialogElement | null>(null)
const current = computed(() => props.store.pending.current)
watch(current, (next, prev) => {
  if (next && !prev) el.value?.showModal()
  else if (!next) el.value?.close()
}, { flush: 'post' })
function onBackdrop(e: MouseEvent) {
  if (e.target === el.value) props.store.settle(false)
}
</script>
<template>
  <dialog ref="el" class="confirm" @cancel="store.settle(false)" @click="onBackdrop">
    <form v-if="current" method="dialog" class="confirm-body" @submit.prevent="store.settle(true)">
      <h3>{{ current.title || '请确认' }}</h3>
      <p class="confirm-message">{{ current.message }}</p>
      <div class="actions">
        <button type="button" class="quiet" @click="store.settle(false)">{{ current.cancelLabel || '取消' }}</button>
        <button type="submit" :class="current.danger ? 'danger' : 'primary'">{{ current.okLabel || '确认' }}</button>
      </div>
    </form>
  </dialog>
</template>
