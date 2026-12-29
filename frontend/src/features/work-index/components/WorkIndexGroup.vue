<script setup lang="ts">
import WorkIndexRow from './WorkIndexRow.vue'
import type { WorkItem, WorkGroup, WorkProject } from '../types'
defineProps<{
  group: Omit<WorkGroup, 'projects'> & { count: number; projects: (WorkProject & { rows: WorkItem[] })[] }
  icons: Record<string, string>
}>()
</script>
<template>
  <section class="card work-index-group"><h3>{{ group.name }} <small>{{ group.count }} 项</small></h3><details v-for="child in group.projects" :key="child.id + ':' + child.execution_id" class="work-index-child" open><summary>{{ child.name }} <small>{{ child.rows.length }} 项</small></summary><WorkIndexRow v-for="row in child.rows" :key="row.key" :row="row" :icons="icons" /></details></section>
</template>
