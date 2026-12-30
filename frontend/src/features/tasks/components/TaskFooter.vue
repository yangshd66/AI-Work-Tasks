<script setup lang="ts">
import { computed } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import { useIcons } from '../../../shared/composables/useIcons'
import { useTasksStore } from '../store'
import type { TaskDetail } from '../types'

/** Detail footer: the save / cancel / restore actions and the save-state line. Buttons keep
 * ``data-action`` so the legacy dispatcher runs validation, the unsaved-changes guard and the
 * dialogs (finish / archive / restore); the line is driven by the store so it never goes stale. */
const props = defineProps<{ task: TaskDetail }>()
const store = useTasksStore()
const icons = useIcons()

const archived = computed(() => !!props.task.archived)
const saved = computed(() => !!props.task.key)
/** 「已保存在本机」only once nothing is pending; the shell reports ``dirty`` through the store. */
const stateText = computed(() => {
  if (archived.value) return '已归档，仅供查看'
  if (!saved.value) return '尚未创建'
  return store.dirty ? '有未保存的修改' : '已保存在本机'
})
</script>
<template>
  <footer class="task-footer">
    <small id="save-state">{{ stateText }}</small>
    <div class="actions">
      <button v-if="archived" type="button" class="primary" data-action="restore"><BaseIcon :path="icons.back || ''" />恢复任务</button>
      <template v-else>
        <button v-if="!saved" type="button" class="quiet" data-action="cancel-new">取消</button>
        <button type="button" :class="{ primary: !saved }" data-action="save">{{ saved ? '保存' : '创建任务' }}</button>
      </template>
    </div>
  </footer>
</template>
