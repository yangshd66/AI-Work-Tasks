/* Tiny syntax highlighter for fenced code blocks: no dependency, no ``innerHTML``.
 *
 * Produces tokens a Vue template renders as ``<span class="tok-…">``. It is intentionally
 * regex based (not a parser): good enough for the languages agent replies usually carry
 * (JS/TS/Vue/Python/Shell/JSON/Go/Rust/SQL/CSS/HTML), and never wrong about structure
 * because unknown text simply stays plain. */

export type TokKind = 'c' | 's' | 'k' | 'n' | 'f' | 't' | 'p' | 'o' | 'd'
export interface Token { kind: TokKind; text: string }
export type Tokens = Token[]

const KEYWORDS: Record<string, string[]> = {
  js: ['abstract', 'as', 'async', 'await', 'break', 'case', 'catch', 'class', 'const', 'continue', 'debugger', 'default', 'delete', 'do', 'else', 'enum', 'export', 'extends', 'finally', 'for', 'from', 'function', 'get', 'if', 'implements', 'import', 'in', 'instanceof', 'interface', 'let', 'new', 'of', 'package', 'private', 'protected', 'public', 'return', 'set', 'static', 'super', 'switch', 'this', 'throw', 'try', 'type', 'typeof', 'var', 'void', 'while', 'with', 'yield', 'undefined', 'null', 'true', 'false', 'NaN', 'Infinity'],
  py: ['and', 'as', 'assert', 'async', 'await', 'break', 'class', 'continue', 'def', 'del', 'elif', 'else', 'except', 'finally', 'for', 'from', 'global', 'if', 'import', 'in', 'is', 'lambda', 'nonlocal', 'not', 'or', 'pass', 'raise', 'return', 'try', 'while', 'with', 'yield', 'None', 'True', 'False', 'self', 'cls'],
  sh: ['if', 'then', 'else', 'elif', 'fi', 'for', 'while', 'do', 'done', 'case', 'esac', 'function', 'in', 'select', 'until', 'return', 'local', 'export', 'readonly', 'declare', 'unset', 'set', 'source', 'alias', 'exit'],
  go: ['break', 'case', 'chan', 'const', 'continue', 'default', 'defer', 'else', 'fallthrough', 'for', 'func', 'go', 'goto', 'if', 'import', 'interface', 'map', 'package', 'range', 'return', 'select', 'struct', 'switch', 'type', 'var', 'nil', 'true', 'false', 'iota', 'append', 'make', 'new', 'len', 'cap'],
  rs: ['as', 'async', 'await', 'break', 'const', 'continue', 'crate', 'dyn', 'else', 'enum', 'extern', 'fn', 'for', 'if', 'impl', 'in', 'let', 'loop', 'match', 'mod', 'move', 'mut', 'pub', 'ref', 'return', 'self', 'Self', 'static', 'struct', 'super', 'trait', 'type', 'unsafe', 'use', 'where', 'while', 'true', 'false', 'Some', 'None', 'Ok', 'Err'],
  sql: ['select', 'from', 'where', 'insert', 'into', 'values', 'update', 'set', 'delete', 'create', 'table', 'alter', 'drop', 'index', 'view', 'join', 'inner', 'left', 'right', 'outer', 'full', 'on', 'group', 'by', 'order', 'having', 'limit', 'offset', 'union', 'all', 'distinct', 'as', 'and', 'or', 'not', 'null', 'is', 'in', 'exists', 'between', 'like', 'case', 'when', 'then', 'else', 'end', 'primary', 'key', 'foreign', 'references', 'default', 'unique', 'constraint', 'begin', 'commit', 'rollback', 'transaction', 'with', 'recursive', 'asc', 'desc'],
  css: ['@media', '@import', '@keyframes', '@font-face', '@supports', '@layer', '@container', 'important', 'and', 'or', 'not', 'from', 'to'],
  json: ['true', 'false', 'null'],
  html: ['doctype', 'html', 'head', 'body', 'div', 'span', 'p', 'a', 'img', 'ul', 'ol', 'li', 'script', 'style', 'link', 'meta', 'title', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'table', 'tr', 'td', 'th', 'thead', 'tbody', 'form', 'input', 'button', 'label', 'select', 'option', 'textarea', 'br', 'hr', 'strong', 'em', 'code', 'pre', 'nav', 'header', 'footer', 'main', 'section', 'article', 'aside', 'template', 'slot'],
  c: ['auto', 'break', 'case', 'const', 'continue', 'default', 'do', 'else', 'enum', 'extern', 'for', 'goto', 'if', 'inline', 'register', 'restrict', 'return', 'sizeof', 'static', 'struct', 'switch', 'typedef', 'union', 'volatile', 'while', 'class', 'namespace', 'template', 'typename', 'using', 'virtual', 'override', 'final', 'new', 'delete', 'try', 'catch', 'throw', 'public', 'private', 'protected', 'constexpr', 'nullptr', 'true', 'false', 'NULL', 'include', 'define', 'ifdef', 'endif', 'pragma', 'ifndef', 'else', 'elif', 'error', 'undef']
}
KEYWORDS.ts = KEYWORDS.js!
KEYWORDS.javascript = KEYWORDS.js!
KEYWORDS.typescript = KEYWORDS.js!
KEYWORDS.vue = KEYWORDS.js!
KEYWORDS.bash = KEYWORDS.sh!
KEYWORDS.zsh = KEYWORDS.sh!
KEYWORDS.shell = KEYWORDS.sh!
KEYWORDS.python = KEYWORDS.py!
KEYWORDS.golang = KEYWORDS.go!
KEYWORDS.rust = KEYWORDS.rs!
KEYWORDS.postgresql = KEYWORDS.sql!
KEYWORDS.mysql = KEYWORDS.sql!
KEYWORDS.scss = KEYWORDS.css!
KEYWORDS.less = KEYWORDS.css!
KEYWORDS.csharp = KEYWORDS.c!
KEYWORDS.java = KEYWORDS.c!
KEYWORDS.cpp = KEYWORDS.c!
KEYWORDS['c++'] = KEYWORDS.c!
KEYWORDS.markdown = KEYWORDS.html!
KEYWORDS.xml = KEYWORDS.html!
KEYWORDS.yaml = []
KEYWORDS.toml = []
KEYWORDS.dockerfile = KEYWORDS.sh!

const FAMILY: Record<string, string> = {
  js: 'js', javascript: 'js', ts: 'js', typescript: 'js', jsx: 'js', tsx: 'js', vue: 'js', mjs: 'js', cjs: 'js',
  py: 'py', python: 'py', sh: 'sh', bash: 'sh', zsh: 'sh', shell: 'sh', console: 'sh', go: 'go', golang: 'go', rs: 'rs', rust: 'rs',
  sql: 'sql', mysql: 'sql', postgresql: 'sql', psql: 'sql', sqlite: 'sql', css: 'css', scss: 'css', less: 'css',
  json: 'json', html: 'html', xml: 'html', vuehtml: 'html', svg: 'html', c: 'c', cpp: 'c', 'c++': 'c', java: 'c', kt: 'c', kotlin: 'c',
  csharp: 'c', cs: 'c', gohtml: 'html', dockerfile: 'sh', makefile: 'sh', mk: 'sh', yaml: 'yaml', yml: 'yaml', toml: 'yaml', ini: 'yaml', properties: 'yaml',
  diff: 'diff', patch: 'diff'
}

export function langFamily(lang: string): string {
  const l = lang.toLowerCase().split(/[\s:+-]/)[0] || ''
  return FAMILY[l] || l
}

const NUMBER = /^(?:0[xX][0-9a-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|\d[\d_]*(?:\.[\d_]*)?(?:[eE][+-]?\d+)?n?)/
const IDENT = /^[A-Za-z_$][\w$]*/
const OPS = /^(?:=>|===|!==|==|!=|<=|>=|\*\*|&&|\|\||\?\?|\?\.|->|::|\+=|-=|\*=|\/=|%=|&=|\|=|\^=|<<=|>>=|\+\+|--|<<|>>|&&=|\|\|=|\?\?=|<=>|\.\.\.|\.\.\.)/

/** Tokenize ``code`` for the fence language ``lang``. Never throws; unknown languages fall back to
 *  a generic pass (strings, numbers, comments). */
export function highlight(code: string, lang: string): Tokens {
  const family = langFamily(lang)
  const out: Tokens = []
  let i = 0
  const push = (kind: TokKind, text: string) => { if (text) out.push({ kind, text }) }
  const lineComment = family === 'py' ? '#' : family === 'sql' ? '--' : family === 'yaml' ? '#' : family === 'c' ? '//' : family === 'go' ? '//' : family === 'rs' ? '//' : family === 'sh' ? '#' : family === 'json' ? '' : '//'
  const hashComment = family === 'py' || family === 'sh' || family === 'yaml' || family === 'c' || family === 'go' || family === 'rs' || family === 'js' || family === 'css'

  while (i < code.length) {
    const rest = code.slice(i)
    const ch = code[i]!
    // Whitespace stays plain but is preserved verbatim.
    if (/\s/.test(ch)) { let j = i; while (j < code.length && /\s/.test(code[j]!)) j++; push('t', code.slice(i, j)); i = j; continue }
    // Comments
    if (lineComment && rest.startsWith(lineComment)) {
      let j = code.indexOf('\n', i); if (j < 0) j = code.length
      push('c', code.slice(i, j)); i = j; continue
    }
    if (rest.startsWith('/*') || (family === 'css' && rest.startsWith('/*')) || (family === 'sql' && rest.startsWith('/*'))) {
      const j = code.indexOf('*/', i + 2)
      const end = j < 0 ? code.length : j + 2
      push('c', code.slice(i, end)); i = end; continue
    }
    if (family === 'html' && rest.startsWith('<!--')) {
      const j = code.indexOf('-->', i + 4)
      const end = j < 0 ? code.length : j + 3
      push('c', code.slice(i, end)); i = end; continue
    }
    if (family === 'py' && rest.startsWith('"""') || family === 'py' && rest.startsWith("'''")) {
      const q = rest.slice(0, 3)
      const j = code.indexOf(q, i + 3)
      const end = j < 0 ? code.length : j + 3
      push('s', code.slice(i, end)); i = end; continue
    }
    // Strings
    if (ch === '"' || ch === "'" || ch === '`') {
      let j = i + 1
      while (j < code.length) {
        if (code[j] === '\\') { j += 2; continue }
        if (code[j] === ch || (ch !== '`' && code[j] === '\n')) break
        j++
      }
      const end = j < code.length ? j + 1 : j
      push('s', code.slice(i, end)); i = end; continue
    }
    if (family === 'html' && ch === '<') {
      // Tag: punctuation + names + attribute strings.
      const tag = /^<\/?[A-Za-z][\w:-]*/.exec(rest)
      if (tag) { push('p', rest.slice(0, tag[0].startsWith('</') ? 2 : 1)); push('k', tag[0].replace(/^<\/?/, '')); i += tag[0].length; continue }
      if (rest.startsWith('<?') || rest.startsWith('<!')) { const j = code.indexOf('>', i); const end = j < 0 ? code.length : j + 1; push('c', code.slice(i, end)); i = end; continue }
    }
    if (family === 'css' && ch === '@') { const m = /^@[a-z-]+/.exec(rest); if (m) { push('k', m[0]); i += m[0].length; continue } }
    // Numbers
    if (/[\d]/.test(ch) || (ch === '.' && /\d/.test(code[i + 1] || ''))) {
      const m = NUMBER.exec(rest)
      if (m) { push('n', m[0]); i += m[0].length; continue }
    }
    // Identifiers / keywords / function calls
    if (/[A-Za-z_$]/.test(ch)) {
      const m = IDENT.exec(rest)!
      const word = m[0]
      const after = code[i + word.length]
      const kw = (KEYWORDS[family] || KEYWORDS[lang.toLowerCase()] || []).includes(word)
      if (kw) push('k', word)
      else if (after === '(') push('f', word)
      else if (/^[A-Z_][A-Z0-9_]+$/.test(word)) push('d', word)
      else if (family === 'html') push('d', word) // attribute names
      else push('t', word)
      i += word.length; continue
    }
    // Operators / punctuation
    const op = OPS.exec(rest)
    if (op) { push('o', op[0]); i += op[0].length; continue }
    if (/[{}()[\];,.:?]/.test(ch)) { push('p', ch); i++; continue }
    push('o', ch); i++
  }
  return out
}
