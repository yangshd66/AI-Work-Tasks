<script setup lang="ts">
import { computed } from 'vue'
import BaseIcon from '../../../shared/components/BaseIcon.vue'
import { useRequirements } from '../context'
import { BUCKET_LABEL, STAGE_LABEL, type Bucket } from '../domain'

/* Product-manager dashboard: only the things that need action. Each number is a link into the
 * filtered 我的需求 list; below it the current requirement list and the recent flow. No decorative
 * charts. */
const props = defineProps<{ icons: Record<string, string> }>()
const store = useRequirements()
const ORDER: Bucket[] = ['incomplete', 'review', 'handoff', 'rejected', 'acceptance', 'due']
const tiles = computed(() => ORDER.map(b => ({ key: b, label: BUCKET_LABEL[b], count: store.buckets[b]?.length || 0 })))
function jump(bucket: Bucket) {
  store.filters = { bucket }
  store.open('mine')
}
</script>
<template>
  <div class="page pm-home">
    <section class="pm-buckets" aria-label="待处理事项">
      <button v-for="t in tiles" :key="t.key" type="button" class="bucket" :class="[t.key, { zero: !t.count }]" @click="jump(t.key)">
        <strong>{{ t.count }}</strong><span>{{ t.label }}</span>
      </button>
    </section>
    <section class="pm-cols">
      <div class="pm-col">
        <header class="between"><h2>我的需求</h2><button type="button" class="quiet" @click="store.filters = {}; store.open('mine')">全部<BaseIcon :path="icons.arrow || ''" /></button></header>
        <ul class="pm-list">
          <li v-for="r in store.mine.slice(0, 6)" :key="r.id">
            <button type="button" class="pm-row" @click="store.open('requirement', { kind: 'requirement', id: r.id })">
              <span class="mono">{{ r.code }}</span><strong :title="r.title">{{ r.title || '（未命名）' }}</strong>
              <span class="tag" :class="r.stage">{{ STAGE_LABEL[r.stage] }}</span>
            </button>
          </li>
          <li v-if="!store.mine.length" class="empty-line">还没有需求。<button v-if="store.live" type="button" class="link" @click="store.open('edit', { kind: 'edit', id: 'new' })">新建需求</button></li>
        </ul>
      </div>
      <div class="pm-col">
        <header class="between"><h2>近期流转</h2></header>
        <ul class="pm-log">
          <li v-for="(l, i) in store.recentLogs" :key="i">
            <span class="tag" :class="l.role">{{ l.role === 'product' ? '产品' : l.role === 'ui' ? 'UI' : l.role === 'dev' ? '研发' : '测试' }}</span>
            <div><strong :title="l.reqTitle">{{ l.reqTitle }}</strong>
              <p>{{ STAGE_LABEL[l.from] }} → {{ STAGE_LABEL[l.to] }}<template v-if="l.note"> · {{ l.note }}</template></p></div>
          </li>
          <li v-if="!store.recentLogs.length" class="empty-line">还没有流转记录。</li>
        </ul>
      </div>
    </section>
  </div>
</template>
