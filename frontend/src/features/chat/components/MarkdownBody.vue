<script setup lang="ts">
/* Markdown rendered from the parser's AST through templates (recursive for nested blocks/inline).
 * Raw HTML in the source is shown as text (never interpreted); links open in a new tab with
 * ``noopener``; images only load from http(s) or same-origin paths. */
import { computed } from 'vue'
import type { MDBlock, MDInline } from '../markdown'
import { parseMarkdown, safeUrl } from '../markdown'
import CodeBlock from './CodeBlock.vue'

const props = withDefaults(defineProps<{ source?: string; blocks?: MDBlock[]; inline?: MDInline[]; copyIcon?: string; checkIcon?: string }>(), {
  source: '', blocks: () => [], inline: () => [], copyIcon: '', checkIcon: ''
})
const root = computed<MDBlock[]>(() => (props.blocks.length ? props.blocks : props.inline.length ? [] : props.source ? parseMarkdown(props.source) : []))
const hrefOf = (raw: string) => safeUrl(raw) || '#'
const srcOf = (raw: string) => safeUrl(raw) || ''
/* Lists and quotes carry nested blocks; their paragraph children render tight (no margins). */
const isParagraph = (b: MDBlock) => b.type === 'paragraph'
const paragraphText = (b: MDBlock) => (b.type === 'paragraph' ? b.children : [])
</script>

<template>
  <div v-if="!inline.length" class="md" :class="{ 'md-nested': blocks.length > 0 }">
    <template v-for="(block, i) in root" :key="i">
      <component :is="'h' + block.level" v-if="block.type === 'heading'" class="md-h"><MarkdownBody :inline="block.children" /></component>
      <p v-else-if="block.type === 'paragraph'" class="md-p"><MarkdownBody :inline="block.children" /></p>
      <CodeBlock v-else-if="block.type === 'code'" :code="block.text" :lang="block.lang" :copy-icon="copyIcon" :check-icon="checkIcon" />
      <ol v-else-if="block.type === 'list' && block.ordered" class="md-list" :start="block.start">
        <li v-for="(item, j) in block.items" :key="j">
          <template v-for="(sub, k) in item" :key="k">
            <MarkdownBody v-if="isParagraph(sub)" class="md-tight" :inline="paragraphText(sub)" />
            <MarkdownBody v-else :blocks="[sub]" />
          </template>
        </li>
      </ol>
      <ul v-else-if="block.type === 'list'" class="md-list">
        <li v-for="(item, j) in block.items" :key="j">
          <template v-for="(sub, k) in item" :key="k">
            <MarkdownBody v-if="isParagraph(sub)" class="md-tight" :inline="paragraphText(sub)" />
            <MarkdownBody v-else :blocks="[sub]" />
          </template>
        </li>
      </ul>
      <blockquote v-else-if="block.type === 'quote'" class="md-quote"><MarkdownBody :blocks="block.children" /></blockquote>
      <table v-else-if="block.type === 'table'" class="md-table">
        <thead><tr><th v-for="(cell, j) in block.head" :key="j" :style="block.align[j] ? { textAlign: block.align[j] } : undefined"><MarkdownBody :inline="cell" /></th></tr></thead>
        <tbody><tr v-for="(row, j) in block.rows" :key="j"><td v-for="(cell, k) in row" :key="k" :style="block.align[k] ? { textAlign: block.align[k] } : undefined"><MarkdownBody :inline="cell" /></td></tr></tbody>
      </table>
      <hr v-else-if="block.type === 'rule'" class="md-rule" />
      <pre v-else-if="block.type === 'html'" class="md-html">{{ block.text }}</pre>
    </template>
  </div>
  <span v-else class="md-in">
    <template v-for="(node, i) in inline" :key="i">
      <template v-if="node.type === 'text'">{{ node.text }}</template>
      <code v-else-if="node.type === 'code'" class="md-code-inline">{{ node.text }}</code>
      <strong v-else-if="node.type === 'strong'"><MarkdownBody :inline="node.children" /></strong>
      <em v-else-if="node.type === 'em'"><MarkdownBody :inline="node.children" /></em>
      <del v-else-if="node.type === 'del'"><MarkdownBody :inline="node.children" /></del>
      <a v-else-if="node.type === 'link'" :href="hrefOf(node.href)" target="_blank" rel="noopener noreferrer" :title="node.title || undefined"><MarkdownBody :inline="node.children" /></a>
      <img v-else-if="node.type === 'image'" :src="srcOf(node.src)" :alt="node.alt" loading="lazy" referrerpolicy="no-referrer">
      <br v-else-if="node.type === 'br'">
    </template>
  </span>
</template>
