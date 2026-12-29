/* A small, dependency-free Markdown reader for assistant replies.
 *
 * Output is an AST rendered through Vue templates, so nothing here ever touches ``innerHTML``:
 * raw HTML in a reply is shown as text, link URLs are restricted to http(s)/mailto/relative
 * paths, and images only load same-origin or http(s) sources. Supports what agent answers use:
 * headings, paragraphs, fenced + indented code, inline code, emphasis, links, images, ordered /
 * unordered lists (nested), block quotes, tables and horizontal rules. */

export type MDInline =
  | { type: 'text'; text: string }
  | { type: 'code'; text: string }
  | { type: 'strong'; children: MDInline[] }
  | { type: 'em'; children: MDInline[] }
  | { type: 'del'; children: MDInline[] }
  | { type: 'link'; href: string; title: string; children: MDInline[] }
  | { type: 'image'; src: string; alt: string }
  | { type: 'br' }

export type MDBlock =
  | { type: 'heading'; level: 1 | 2 | 3 | 4 | 5 | 6; children: MDInline[] }
  | { type: 'paragraph'; children: MDInline[] }
  | { type: 'code'; lang: string; text: string }
  | { type: 'list'; ordered: boolean; start: number; items: MDBlock[][] }
  | { type: 'quote'; children: MDBlock[] }
  | { type: 'table'; align: ('left' | 'right' | 'center' | null)[]; head: MDInline[][]; rows: MDInline[][][] }
  | { type: 'rule' }
  | { type: 'html'; text: string }

const SAFE_URL = /^(https?:\/\/|mailto:|\/(?!\/)|\.\/|\.\.\/|#)/i

export const safeUrl = (raw: string): string | null => {
  const url = raw.trim()
  if (!url) return null
  // Strip control characters and anything that could smuggle a scheme.
  if (/[\u0000-\u001f\u007f\s]/.test(url)) return null
  if (!SAFE_URL.test(url)) return null
  return url
}

/* ------------------------------------------------------------------ inline ---------------- */

const INLINE_STOP = /[\\`*_~\[<!]/g

export function parseInline(text: string): MDInline[] {
  const out: MDInline[] = []
  let buffer = ''
  const push = (node: MDInline) => { if (buffer) { out.push({ type: 'text', text: buffer }); buffer = '' } out.push(node) }
  let i = 0
  while (i < text.length) {
    const ch = text[i]!
    if (ch === '\\' && i + 1 < text.length && /[\\`*_~[\]()#+\-.!>]/.test(text[i + 1]!)) { buffer += text[i + 1]; i += 2; continue }
    if (ch === '`') {
      const run = /^`+/.exec(text.slice(i))![0]
      const close = text.indexOf(run, i + run.length)
      if (close > 0) { push({ type: 'code', text: text.slice(i + run.length, close) }); i = close + run.length; continue }
    }
    if (ch === '\n') { push({ type: 'br' }); i++; continue }
    if (ch === '*' || ch === '_') {
      const double = text[i + 1] === ch
      const marker = double ? ch + ch : ch
      // Underscore emphasis only at word boundaries; asterisks anywhere.
      if (ch === '_' && double && /[A-Za-z0-9]/.test(text[i - 1] || '')) { buffer += ch; i++; continue }
      const rest = text.slice(i + marker.length)
      const close = findEmphasisClose(rest, marker)
      if (close > 0 && double) {
        push({ type: 'strong', children: parseInline(rest.slice(0, close)) })
        i += marker.length + close + marker.length
        continue
      }
      const single = text.slice(i + 1)
      const close1 = findEmphasisClose(single, ch)
      if (close1 > 0) {
        push({ type: 'em', children: parseInline(single.slice(0, close1)) })
        i += 1 + close1 + 1
        continue
      }
    }
    if (ch === '~' && text[i + 1] === '~') {
      const close = text.indexOf('~~', i + 2)
      if (close > 0) { push({ type: 'del', children: parseInline(text.slice(i + 2, close)) }); i = close + 2; continue }
    }
    if (ch === '!' && text[i + 1] === '[') {
      const link = readLink(text, i + 1)
      if (link) { push({ type: 'image', src: link.href, alt: link.label.replace(/[*_`]/g, '') }); i = link.end; continue }
    }
    if (ch === '[') {
      const link = readLink(text, i)
      if (link) { push({ type: 'link', href: link.href, title: link.title, children: parseInline(link.label) }); i = link.end; continue }
    }
    if (ch === '<') {
      // Autolink <https://…> or <mailto:…>; anything else (raw HTML) is literal text.
      const auto = /^<((?:https?:\/\/|mailto:)[^\s<>]+)>/.exec(text.slice(i))
      if (auto) { push({ type: 'link', href: auto[1]!, title: '', children: [{ type: 'text', text: auto[1]! }] }); i += auto[0].length; continue }
    }
    buffer += ch
    i++
  }
  if (buffer) out.push({ type: 'text', text: buffer })
  return out
}

function findEmphasisClose(text: string, marker: string): number {
  // The closing run must not be followed by an alphanumeric when it is an underscore,
  // and must be preceded by a non-space character (so "a * b * c" stays literal).
  for (let i = 0; i < text.length; i++) {
    if (text[i] !== marker[0]) continue
    if (marker.length === 2 && text[i + 1] !== marker[0]) continue
    const before = text[i - 1] ?? ''
    if (/\s/.test(before)) continue
    const after = text[i + marker.length] ?? ''
    if (marker[0] === '_' && /[A-Za-z0-9]/.test(after)) continue
    return i
  }
  return -1
}

function readLink(text: string, start: number): { label: string; href: string; title: string; end: number } | null {
  // Find the matching ``]`` (nesting allowed), then an optional ``(href "title")``.
  let depth = 0
  let i = start
  for (; i < text.length; i++) {
    const ch = text[i]!
    if (ch === '\\') { i++; continue }
    if (ch === '[') depth++
    else if (ch === ']') { depth--; if (depth === 0) break }
  }
  if (i >= text.length || depth !== 0) return null
  const label = text.slice(start + 1, i)
  let href = ''
  let title = ''
  let end = i + 1
  if (text[end] === '(') {
    let j = end + 1
    for (; j < text.length && text[j] !== ')'; j++) if (text[j] === '\\') j++
    if (text[j] === ')') {
      const inner = text.slice(end + 1, j).trim()
      const spaced = /^(\S+)(?:\s+(?:"([^"]*)"|'([^']*)'|\(([^)]*)\)))?$/.exec(inner)
      href = spaced?.[1] ?? ''
      title = spaced?.[2] ?? spaced?.[3] ?? spaced?.[4] ?? ''
      end = j + 1
    }
  } else if (text[end] === '[') {
    // Reference-style link: ``[label][id]`` — resolved against definitions collected by the caller.
    const close = text.indexOf(']', end)
    if (close > 0) {
      const id = text.slice(end + 1, close).toLowerCase()
      const ref = REFS.get(id) || REFS.get(label.toLowerCase())
      if (ref) { href = ref.href; title = ref.title; end = close + 1 }
    }
  }
  return { label, href, title, end }
}

/* ------------------------------------------------------------------ blocks ---------------- */

let REFS = new Map<string, { href: string; title: string }>()

const isRule = (line: string) => /^(?:\*\s*){3,}$|^(?:-\s*){3,}$|^(?:_\s*){3,}$/.test(line)
const isHeading = (line: string) => /^#{1,6}\s+\S/.test(line)
const LIST_RE = /^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/
const FENCE_RE = /^\s*(`{3,}|~{3,})\s*([^\s`]*)/

export function parseMarkdown(source: string): MDBlock[] {
  REFS = new Map()
  const lines = source.replace(/\r\n?/g, '\n').split('\n')
  // Collect link reference definitions first.
  for (const line of lines) {
    const m = /^ {0,3}\[([^\]]+)\]:\s*(\S+)(?:\s+(?:"([^"]*)"|'([^']*)'|\(([^)]*)\)))?\s*$/.exec(line)
    if (m) REFS.set(m[1]!.toLowerCase(), { href: m[2]!, title: m[3] ?? m[4] ?? m[5] ?? '' })
  }
  return parseBlocks(lines, 0, lines.length)
}

function parseBlocks(lines: string[], start: number, end: number): MDBlock[] {
  const out: MDBlock[] = []
  let i = start
  while (i < end) {
    const line = lines[i]!
    if (!line.trim()) { i++; continue }
    // Skip reference definitions.
    if (/^ {0,3}\[([^\]]+)\]:\s*\S/.test(line)) { i++; continue }
    if (isRule(line)) { out.push({ type: 'rule' }); i++; continue }
    if (isHeading(line)) {
      const m = /^(#{1,6})\s+(.*?)\s*#*\s*$/.exec(line)!
      out.push({ type: 'heading', level: m[1]!.length as 1 | 2 | 3 | 4 | 5 | 6, children: parseInline(m[2]!) })
      i++; continue
    }
    const fence = FENCE_RE.exec(line)
    if (fence) {
      const marker = fence[1]!
      const lang = fence[2] || ''
      const body: string[] = []
      i++
      while (i < end && !lines[i]!.trim().startsWith(marker)) body.push(lines[i]!), i++
      i++ // closing fence
      out.push({ type: 'code', lang, text: body.join('\n') })
      continue
    }
    if (line.trim().startsWith('>')) {
      const inner: string[] = []
      while (i < end && (lines[i]!.trim().startsWith('>') || (lines[i]!.trim() && !isBlockStart(lines[i]!)))) {
        inner.push(lines[i]!.replace(/^\s{0,3}>\s?/, ''))
        i++
      }
      out.push({ type: 'quote', children: parseBlocks(inner, 0, inner.length) })
      continue
    }
    const list = LIST_RE.exec(line)
    if (list && !isRule(line)) {
      const parsed = parseList(lines, i, end)
      out.push(parsed.block)
      i = parsed.end
      continue
    }
    if (line.includes('|') && i + 1 < end && /^\s*\|?\s*:?-{3,}/.test(lines[i + 1]!) && lines[i + 1]!.includes('-')) {
      const table = parseTable(lines, i, end)
      if (table) { out.push(table.block); i = table.end; continue }
    }
    if (/^ {4}/.test(line) && !list) {
      const body: string[] = []
      while (i < end && (/^ {4}/.test(lines[i]!) || !lines[i]!.trim())) { if (lines[i]!.trim() || body.length) body.push(lines[i]!.replace(/^ {4}/, '')); i++ }
      while (body.length && !body[body.length - 1]!.trim()) body.pop()
      out.push({ type: 'code', lang: '', text: body.join('\n') })
      continue
    }
    // Paragraph: consecutive non-blank lines that don't start another block.
    const para: string[] = []
    while (i < end && lines[i]!.trim() && !startsNewBlock(lines, i)) para.push(lines[i]!), i++
    if (para.length) out.push({ type: 'paragraph', children: parseInline(para.join('\n')) })
    else i++
  }
  return out
}

function startsNewBlock(lines: string[], i: number): boolean {
  const line = lines[i]!
  if (isRule(line) || isHeading(line) || FENCE_RE.test(line)) return true
  if (line.trim().startsWith('>')) return true
  const m = LIST_RE.exec(line)
  if (m && !isRule(line)) {
    // "a\n- b" is a list; "a\n-1" is not. Require the marker to be a real bullet.
    return m[2]!.length <= 2 || /\d/.test(m[2]![0]!)
  }
  if (line.includes('|') && i + 1 < lines.length && /^\s*\|?\s*:?-{3,}/.test(lines[i + 1]!)) return true
  return false
}

const isBlockStart = (line: string) => isRule(line) || isHeading(line) || FENCE_RE.test(line) || line.trim().startsWith('>')

function parseList(lines: string[], start: number, end: number): { block: MDBlock; end: number } {
  const first = LIST_RE.exec(lines[start]!)!
  const indent = first[1]!.length
  const ordered = /\d/.test(first[2]![0]!)
  const startNo = ordered ? parseInt(first[2]!, 10) : 1
  const items: MDBlock[][] = []
  let i = start
  while (i < end) {
    const m = LIST_RE.exec(lines[i]!)
    if (!m || m[1]!.length !== indent || (/\d/.test(m[2]![0]!) !== ordered)) break
    const content: string[] = [m[3]!]
    i++
    // Continuation lines: a deeper-indented list starts a nested list; other deeper-indented
    // lines or lazy paragraph lines continue this item; a blank line only continues it when a
    // deeper-indented line follows.
    while (i < end) {
      const l = lines[i]!
      if (!l.trim()) {
        let j = i
        while (j < end && !lines[j]!.trim()) j++
        if (j < end && lines[j]!.length - lines[j]!.trimStart().length > indent) { content.push(''); i++; continue }
        break
      }
      const depth = l.length - l.trimStart().length
      const nested = LIST_RE.exec(l)
      if (nested && !isRule(l) && depth > indent) { content.push(l); i++; continue }
      if (depth > indent) { content.push(l.slice(indent + Math.min(2, depth - indent))); i++; continue }
      if (!startsNewBlock(lines, i)) { content.push(l); i++; continue }
      break
    }
    const cleaned = content.map(l => l.replace(new RegExp(`^ {0,${indent}}`), ''))
    items.push(parseBlocks(cleaned, 0, cleaned.length))
  }
  return { block: { type: 'list', ordered, start: startNo, items }, end: i }
}

function parseTable(lines: string[], start: number, end: number): { block: MDBlock; end: number } | null {
  const split = (line: string) => {
    let s = line.trim()
    if (s.startsWith('|')) s = s.slice(1)
    if (s.endsWith('|') && !s.endsWith('\\|')) s = s.slice(0, -1)
    return s.split(/(?<!\\)\|/).map(c => c.replace(/\\\|/g, '|').trim())
  }
  const head = split(lines[start]!)
  const alignLine = split(lines[start + 1]!)
  if (alignLine.some(c => !/^:?-{3,}:?$/.test(c))) return null
  const align: ('left' | 'right' | 'center' | null)[] = alignLine.map(c => {
    const start = c.startsWith(':'), end = c.endsWith(':')
    return start && end ? 'center' : end ? 'right' : start ? 'left' : null
  })
  const rows: MDInline[][][] = []
  let i = start + 2
  while (i < end && lines[i]!.trim() && lines[i]!.includes('|')) rows.push(split(lines[i]!).map(parseInline)), i++
  return { block: { type: 'table', align, head: head.map(parseInline), rows }, end: i }
}

/* ------------------------------------------------------------------ helpers --------------- */

/** Plain-text preview of a reply for the sidebar / ``aria`` labels. */
export function markdownPreview(source: string, max = 80): string {
  const text = source
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/[#>*_~|-]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
  return text.length > max ? text.slice(0, max) + '…' : text
}

/** Detect a language name for the ``<pre>`` label from the fence info string. */
export const langLabel = (lang: string) => {
  const l = lang.toLowerCase().split(/\s+/)[0] || ''
  const known: Record<string, string> = {
    js: 'JavaScript', javascript: 'JavaScript', ts: 'TypeScript', typescript: 'TypeScript', vue: 'Vue', py: 'Python', python: 'Python',
    sh: 'Shell', bash: 'Shell', zsh: 'Shell', shell: 'Shell', json: 'JSON', yaml: 'YAML', yml: 'YAML', md: 'Markdown', html: 'HTML',
    css: 'CSS', scss: 'SCSS', sql: 'SQL', go: 'Go', rs: 'Rust', rust: 'Rust', java: 'Java', kt: 'Kotlin', c: 'C', cpp: 'C++',
    'c++': 'C++', xml: 'XML', toml: 'TOML', diff: 'Diff', text: 'Text', txt: 'Text', http: 'HTTP', dockerfile: 'Dockerfile'
  }
  return known[l] || l || 'Text'
}
