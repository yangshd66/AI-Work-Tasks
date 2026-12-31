<script setup lang="ts">
import { computed } from 'vue'
import type { HoursTrend } from '../selectors'

/** Monday–Sunday hours as an inline SVG bar chart (same geometry as the legacy ``weekBars``). */
const props = defineProps<{ trend: HoursTrend; today: string; weekOffset: number }>()
const emit = defineEmits<{ page: [offset: number] }>()
const W = 620, H = 196, TOP = 24, BOTTOM = 28, LEFT = 34, RIGHT = 8
const geometry = computed(() => {
  const values = props.trend.values
  const plotH = H - TOP - BOTTOM
  const slot = (W - LEFT - RIGHT) / values.length
  const barW = Math.min(36, slot * 0.5)
  const peak = Math.max(...values)
  const max = Math.max(Math.ceil(peak / 2) * 2, 4)
  const y = (v: number) => TOP + plotH - (v / max) * plotH
  const bars = values.map((value, i) => {
    const day = props.trend.days[i] || ''
    const x = LEFT + i * slot + (slot - barW) / 2
    const weekday = new Date(day + 'T00:00:00').getDay()
    return { value, x, y: y(value), h: Math.max(TOP + plotH - y(value) + 2, 4), barW, cx: x + barW / 2,
      weekday, weekend: weekday === 0 || weekday === 6, isToday: day === props.today,
      label: day === props.today ? '今天' : '周' + '日一二三四五六'[weekday] }
  })
  const ticks = [0, max / 2, max].map(t => ({ y: y(t), label: `${t}h` }))
  return { bars, ticks, max }
})
const empty = computed(() => !props.trend.values.some(Boolean))
</script>
<template>
  <div class="hours-chart">
    <div class="between chart-head">
      <h3>工时趋势</h3>
      <span class="chart-pager">
        <button type="button" class="mini" aria-label="上一周" @click="emit('page', weekOffset - 1)">‹</button>
        <small>{{ weekOffset === 0 ? '本周' : weekOffset < 0 ? `${-weekOffset} 周前` : `${weekOffset} 周后` }} · 合计 {{ trend.total }} 小时</small>
        <button type="button" class="mini" aria-label="下一周" :disabled="weekOffset >= 0" @click="emit('page', weekOffset + 1)">›</button>
      </span>
    </div>
    <div v-if="empty" class="chart-empty"><strong>这一周还没有工时记录</strong><span>填写每日工时后，这里会显示每天投入的小时数。</span>
      <button type="button" class="nav" data-action="day-open">去填写工时</button></div>
    <svg v-else class="chart" :viewBox="`0 0 ${W} ${H}`" role="img" aria-label="本周工时柱状图">
      <defs><linearGradient id="aiw-bar-fill" x1="0" y1="0" x2="0" y2="1"><stop stop-color="var(--accent)"/><stop offset="1" stop-color="color-mix(in srgb, var(--accent) 62%, var(--surface))"/></linearGradient></defs>
      <g v-for="t in geometry.ticks" :key="t.label">
        <line class="grid" :x1="LEFT" :x2="W - RIGHT" :y1="t.y" :y2="t.y"/>
        <text class="tick" :x="LEFT - 8" :y="t.y + 4" text-anchor="end">{{ t.label }}</text>
      </g>
      <g v-for="b in geometry.bars" :key="b.cx" class="bar" :class="{ weekend: b.weekend, today: b.isToday }">
        <rect :x="b.x.toFixed(1)" :y="(b.y - 2).toFixed(1)" :width="b.barW.toFixed(1)" :height="b.h.toFixed(1)" rx="5" fill="url(#aiw-bar-fill)"/>
        <text v-if="b.value" class="value" :x="b.cx.toFixed(1)" :y="(b.y - 8).toFixed(1)" text-anchor="middle">{{ b.value }}</text>
        <text class="tick" :x="b.cx.toFixed(1)" :y="H - 8" text-anchor="middle">{{ b.label }}</text>
      </g>
    </svg>
  </div>
</template>
