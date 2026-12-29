import { describe, expect, it } from 'vitest'
import { markdownPreview, parseInline, parseMarkdown, safeUrl } from './markdown'
import { highlight } from './highlight'

describe('safe urls', () => {
  it('allows http(s), mailto, root-relative and hash links only', () => {
    expect(safeUrl('https://example.com/a?b=1')).toBe('https://example.com/a?b=1')
    expect(safeUrl('mailto:a@b.c')).toBe('mailto:a@b.c')
    expect(safeUrl('/api/workspace/chat-image?sid=1')).toBe('/api/workspace/chat-image?sid=1')
    expect(safeUrl('#section')).toBe('#section')
    expect(safeUrl('javascript:alert(1)')).toBeNull()
    expect(safeUrl('data:text/html,<script>')).toBeNull()
    expect(safeUrl('vbscript:x')).toBeNull()
    expect(safeUrl('java\nscript:alert(1)')).toBeNull()
    expect(safeUrl('')).toBeNull()
  })
})

describe('inline markdown', () => {
  it('parses emphasis, code, links and images', () => {
    expect(parseInline('**bold** and *em* and __strong__ and _em_ and ~~del~~')).toEqual([
      { type: 'strong', children: [{ type: 'text', text: 'bold' }] }, { type: 'text', text: ' and ' },
      { type: 'em', children: [{ type: 'text', text: 'em' }] }, { type: 'text', text: ' and ' },
      { type: 'strong', children: [{ type: 'text', text: 'strong' }] }, { type: 'text', text: ' and ' },
      { type: 'em', children: [{ type: 'text', text: 'em' }] }, { type: 'text', text: ' and ' },
      { type: 'del', children: [{ type: 'text', text: 'del' }] }
    ])
    expect(parseInline('run `npm test` now')[1]).toEqual({ type: 'code', text: 'npm test' })
    const link = parseInline('[docs](https://example.com "title")')[0]
    expect(link).toEqual({ type: 'link', href: 'https://example.com', title: 'title', children: [{ type: 'text', text: 'docs' }] })
    expect(parseInline('![alt](/img.png "pic")')[0]).toEqual({ type: 'image', src: '/img.png', alt: 'alt' })
  })
  it('keeps literal asterisks that are not emphasis and escapes', () => {
    expect(parseInline('a * b * c')).toEqual([{ type: 'text', text: 'a * b * c' }])
    expect(parseInline('\\*not\\*')).toEqual([{ type: 'text', text: '*not*' }])
    expect(parseInline('snake_case_name')).toEqual([{ type: 'text', text: 'snake_case_name' }])
  })
  it('autolinks angle-bracket urls and leaves other angle brackets as text', () => {
    expect(parseInline('<https://a.b>')[0]).toMatchObject({ type: 'link', href: 'https://a.b' })
    expect(parseInline('<script>alert(1)</script>')).toEqual([{ type: 'text', text: '<script>alert(1)</script>' }])
  })
})

describe('blocks', () => {
  it('parses headings, paragraphs, fenced code, lists, quotes, tables and rules', () => {
    const doc = parseMarkdown([
      '# Title',
      '',
      'Intro **text**.',
      '',
      '```ts',
      'const a = 1',
      '```',
      '',
      '- one',
      '- two',
      '  - nested',
      '',
      '1. first',
      '2. second',
      '',
      '> quoted',
      '',
      '| a | b |',
      '|---|---:|',
      '| 1 | 2 |',
      '',
      '---',
      '',
      '    indented code'
    ].join('\n'))
    expect(doc.map(b => b.type)).toEqual(['heading', 'paragraph', 'code', 'list', 'list', 'quote', 'table', 'rule', 'code'])
    expect(doc[0]).toMatchObject({ level: 1 })
    expect((doc[2] as { lang: string }).lang).toBe('ts')
    const ul = doc[3] as { items: { type: string }[][] }
    expect(ul.items).toHaveLength(2)
    expect(ul.items[1]!.map(b => b.type)).toEqual(['paragraph', 'list'])
    expect(doc[4]).toMatchObject({ ordered: true, start: 1 })
    expect((doc[6] as { align: unknown[] }).align).toEqual([null, 'right'])
    expect((doc[8] as { text: string }).text).toBe('indented code')
  })
  it('never interprets raw html; it is preserved as text', () => {
    const doc = parseMarkdown('<img src=x onerror=alert(1)>\n\n<div>block</div>')
    expect(doc[0]!.type).toBe('paragraph')
    expect(JSON.stringify(doc)).toContain('onerror')
    expect(JSON.stringify(doc)).not.toContain('"type":"image"')
  })
  it('handles reference-style links', () => {
    const doc = parseMarkdown('[site][1]\n\n[1]: https://example.com "E"')
    const p = doc[0] as { children: { type: string; href: string }[] }
    expect(p.children[0]).toMatchObject({ type: 'link', href: 'https://example.com' })
  })
  it('makes a plain-text preview', () => {
    expect(markdownPreview('## Hi\n\nSome **bold** `code` [link](https://x) ![img](/i.png)')).toBe('Hi Some bold code link img')
    expect(markdownPreview('x'.repeat(100), 10)).toBe('xxxxxxxxxx…')
  })
})

describe('highlight', () => {
  it('tokenizes keywords, strings, comments and numbers without ever throwing', () => {
    const toks = highlight('const x = "hi"; // note\nreturn 42', 'ts')
    const kinds = toks.map(t => t.kind)
    expect(kinds).toContain('k')
    expect(kinds).toContain('s')
    expect(kinds).toContain('c')
    expect(kinds).toContain('n')
    expect(toks.map(t => t.text).join('')).toBe('const x = "hi"; // note\nreturn 42')
    for (const lang of ['python', 'bash', 'go', 'rust', 'sql', 'css', 'html', 'json', '', 'nope', 'c++']) {
      const out = highlight('a "b" 1 <x> # c\nfoo()', lang)
      expect(out.map(t => t.text).join('')).toBe('a "b" 1 <x> # c\nfoo()')
    }
  })
  it('renders html tags as punctuation + name, not as markup', () => {
    const toks = highlight('<a href="x">t</a>', 'html')
    expect(toks.some(t => t.kind === 'k' && t.text === 'a')).toBe(true)
    expect(toks.some(t => t.kind === 's')).toBe(true)
  })
})
