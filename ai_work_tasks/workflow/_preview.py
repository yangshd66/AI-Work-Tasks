"""Generate a safe, self-contained static preview from design markup.

The output keeps only an allowlist of presentational tags and attributes,
drops scripts, event handlers, forms, frames, embeds, meta refreshes and any
external request (``src``/``href``/CSS ``url()`` pointing off-page). Designers
get a page they can look at; nothing in it can execute or phone home. The
front end should still serve the result inside a sandboxed frame with a strict
CSP -- this module is the first line of defence, not the only one.
"""
import html
import re
from html.parser import HTMLParser

ALLOWED_TAGS = {
    'a', 'div', 'span', 'p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'ul', 'ol', 'li', 'section', 'article', 'aside',
    'header', 'footer', 'main', 'nav', 'figure', 'figcaption', 'blockquote', 'pre', 'code', 'small', 'strong',
    'em', 'b', 'i', 'u', 's', 'br', 'hr', 'table', 'thead', 'tbody', 'tfoot', 'tr', 'td', 'th', 'caption',
    'dl', 'dt', 'dd', 'details', 'summary', 'svg', 'g', 'path', 'rect', 'circle', 'ellipse', 'line', 'polyline',
    'polygon', 'text', 'tspan', 'defs', 'use', 'title', 'desc',
}
VOID_TAGS = {'br', 'hr', 'img', 'input', 'meta', 'link', 'source', 'wbr', 'area', 'base', 'col', 'embed', 'param', 'track'}
# SVG <use> may reference an internal id only; drop it entirely to be safe.
DROP_TAGS = {'script', 'style', 'iframe', 'frame', 'frameset', 'object', 'embed', 'applet', 'form', 'input', 'button',
             'select', 'option', 'textarea', 'label', 'fieldset', 'legend', 'datalist', 'output', 'progress', 'meter',
             'link', 'meta', 'base', 'canvas', 'audio', 'video', 'source', 'track', 'map', 'area', 'dialog', 'slot',
             'template', 'noscript', 'math', 'use', 'foreignobject', 'animate', 'set', 'animatetransform',
             'animatemotion', 'foreignObject'}
ALLOWED_ATTRS = {
    'class', 'id', 'title', 'role', 'alt', 'width', 'height', 'colspan', 'rowspan', 'lang', 'dir', 'open', 'hidden',
    'align', 'valign', 'span', 'headers', 'scope', 'datetime', 'cite',
    # SVG geometry / painting only
    'd', 'fill', 'stroke', 'stroke-width', 'stroke-linecap', 'stroke-linejoin', 'stroke-dasharray', 'stroke-opacity',
    'fill-opacity', 'fill-rule', 'clip-rule', 'opacity', 'transform', 'viewBox', 'viewbox', 'x', 'y', 'x1', 'y1',
    'x2', 'y2', 'cx', 'cy', 'r', 'rx', 'ry', 'points', 'offset', 'marker-start', 'marker-mid', 'marker-end',
    'font-size', 'font-family', 'font-weight', 'text-anchor', 'dominant-baseline', 'xmlns',
}
URL_ATTRS = {'href', 'src', 'poster', 'data', 'action', 'formaction', 'background', 'xlink:href', 'srcset', 'ping',
             'cite', 'longdesc', 'usemap', 'profile', 'manifest', 'codebase', 'classid', 'archive'}
STYLE_MAX = 100_000
MAX_INPUT = 2_000_000
CSS_COMMENT = re.compile(r'/\*.*?\*/', re.S)
CSS_FORBIDDEN_FUNCS = re.compile(r'url\s*\(|expression\s*\(|image-set\s*\(|element\s*\(|-webkit-image-set|paint\s*\(|attr\s*\(|var\s*\(\s*--', re.I)
SAFE_CSS_PROPS = {
    'align-content', 'align-items', 'align-self', 'background', 'background-color', 'background-image',
    'background-position', 'background-repeat', 'background-size', 'border', 'border-bottom', 'border-color',
    'border-left', 'border-radius', 'border-right', 'border-style', 'border-top', 'border-width', 'bottom', 'box-shadow',
    'box-sizing', 'color', 'display', 'flex', 'flex-basis', 'flex-direction', 'flex-flow', 'flex-grow',
    'flex-shrink', 'flex-wrap', 'float', 'font', 'font-family', 'font-size', 'font-style', 'font-variant',
    'font-weight', 'gap', 'grid', 'grid-area', 'grid-auto-columns', 'grid-auto-flow', 'grid-auto-rows', 'grid-column',
    'grid-column-end', 'grid-column-start', 'grid-gap', 'grid-row', 'grid-row-end', 'grid-row-start', 'grid-template',
    'height', 'justify-content', 'left', 'letter-spacing', 'line-height', 'list-style', 'margin', 'max-height',
    'max-width', 'min-height', 'min-width', 'object-fit', 'opacity', 'order', 'outline', 'overflow', 'padding',
    'position', 'right', 'row-gap', 'text-align', 'text-decoration', 'text-indent', 'text-overflow', 'text-shadow',
    'text-transform', 'top', 'transform', 'vertical-align', 'visibility', 'white-space', 'width', 'word-break',
    'word-spacing', 'word-wrap', 'z-index', 'aspect-ratio', 'inset', 'pointer-events', 'resize', 'table-layout',
    'text-justify', 'user-select', 'writing-mode', 'direction', 'unicode-bidi', 'quotes', 'counter-reset',
    'counter-increment', 'list-style-type', 'list-style-position', 'border-collapse', 'border-spacing',
    'caption-side', 'empty-cells', 'backdrop-filter', 'filter', 'mix-blend-mode', 'clip-path', 'mask',
    'transition', 'animation', 'scroll-behavior', 'overscroll-behavior', 'cursor', 'accent-color', 'caret-color',
    'appearance', 'all', 'columns', 'column-count', 'column-gap', 'column-width', 'line-clamp', 'zoom',
}
# Properties that can move the element off-screen/over everything are harmless inside a sandbox but
# `position: fixed` combined with a full-viewport overlay can spoof the chrome of the preview; keep it simple.
CSS_FORBIDDEN_PROPS = {'position'}
CSS_FORBIDDEN_VALUES = re.compile(r'fixed|sticky', re.I)
CSS_IMPORT = re.compile(r'@import|@charset|@namespace|javascript:|behavior\s*:|-moz-binding', re.I)
CSS_ESCAPE = re.compile(r'\\[0-9a-fA-F]{1,6}\s?|\\.', re.S)
ALLOWED_URL_PROTOCOLS = ('http:', 'https:', 'mailto:')


def _safe_href(value):
    """Only http(s)/mailto links survive; relative URLs are kept because they stay in the sandbox origin."""
    stripped = value.strip()
    if not stripped or stripped.startswith('#'):
        return stripped
    # Controls and whitespace are ignored by browsers inside a scheme (``java\tscript:``), so test without them.
    lowered = re.sub(r'[\s\x00-\x1f\x7f]', '', stripped).lower()
    if lowered.startswith('javascript:') or lowered.startswith('data:') or lowered.startswith('vbscript:'):
        return ''
    if re.match(r'^[a-z][a-z0-9+.-]*:', lowered) and not lowered.startswith(ALLOWED_URL_PROTOCOLS):
        return ''
    # A scheme hidden behind a control character is never a legitimate relative URL.
    if re.match(r'^[a-z]+[\s\x00-\x1f\x7f]+:', stripped, re.I):
        return ''
    return stripped


def _safe_css_value(value):
    """Keep literals, lists and plain functions (colours, sizes, transforms); drop anything that fetches or executes."""
    value = CSS_COMMENT.sub('', value)
    if CSS_ESCAPE.search(value):
        # Escapes can hide ``url(``, ``;`` and ``}`` from the checks below, so the whole value is dropped.
        return ''
    if not value.strip() or len(value) > 2_000:
        return ''
    if CSS_FORBIDDEN_FUNCS.search(value) or CSS_IMPORT.search(value) or any(c in value for c in ';{}<>\\@'):
        return ''
    # Tokenise: identifiers, numbers with units, hex colours, quoted strings, parentheses, commas.
    tokens = re.findall(r'"[^"]*"|\'[^\']*\'|#[0-9a-fA-F]{3,8}|-?(?:\d+\.?\d*|\.\d+)(?:px|em|rem|%|vh|vw|vmin|vmax|ch|ex|pt|pc|cm|mm|in|s|ms|deg|grad|rad|turn|fr)?'
                        r'|[A-Za-z_-][A-Za-z0-9_-]*|[(),]|\s+|.', value)
    for token in tokens:
        if token.isspace() or token in '(),':
            continue
        if re.fullmatch(r'"[^"]*"|\'[^\']*\'|#[0-9a-fA-F]{3,8}|[A-Za-z_-][A-Za-z0-9_-]*', token):
            continue
        if re.fullmatch(r'-?(?:\d+\.?\d*|\.\d+)(?:px|em|rem|%|vh|vw|vmin|vmax|ch|ex|pt|pc|cm|mm|in|s|ms|deg|grad|rad|turn|fr)?', token):
            continue
        return ''
    return re.sub(r'\s+', ' ', value).strip()


def sanitize_css(text):
    """Return a style string limited to safe properties, values and length."""
    result = []
    for declaration in text.split(';'):
        if ':' not in declaration:
            continue
        prop, _, raw = declaration.partition(':')
        prop = prop.strip().lower()
        if prop not in SAFE_CSS_PROPS or prop in CSS_FORBIDDEN_PROPS:
            continue
        value = _safe_css_value(raw)
        if not value or CSS_FORBIDDEN_VALUES.search(value):
            continue
        result.append(f'{prop}:{value}')
    joined = ';'.join(result)
    return joined[:STYLE_MAX]


class _Sanitizer(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self.stack = []
        self.skip = 0

    def _attrs(self, attrs):
        rendered = []
        for name, value in attrs:
            name = name.lower()
            if name.startswith('on') or name in URL_ATTRS and name not in ('href', 'xlink:href'):
                continue
            if name == 'style':
                css = sanitize_css(value or '')
                if css:
                    rendered.append(f'style="{html.escape(css, quote=True)}"')
                continue
            if name in ('href', 'xlink:href'):
                safe = _safe_href(value or '')
                if safe:
                    rendered.append(f'href="{html.escape(safe, quote=True)}" rel="noopener noreferrer" target="_blank"')
                continue
            if name.startswith('data-') or name not in ALLOWED_ATTRS:
                continue
            if value is None:
                rendered.append(name)
                continue
            if len(value) > 2_000 or '\x00' in value:
                continue
            rendered.append(f'{name}="{html.escape(value, quote=True)}"')
        return (' ' + ' '.join(rendered)) if rendered else ''

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in DROP_TAGS:
            if tag not in VOID_TAGS:
                self.skip += 1
            return
        if self.skip or tag not in ALLOWED_TAGS:
            return
        self.out.append(f'<{tag}{self._attrs(attrs)}>')
        if tag not in VOID_TAGS:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        tag = tag.lower()
        if self.skip or tag in DROP_TAGS or tag not in ALLOWED_TAGS:
            return
        self.out.append(f'<{tag}{self._attrs(attrs)} />')

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in DROP_TAGS:
            if self.skip:
                self.skip -= 1
            return
        if self.skip or tag not in self.stack:
            return
        while self.stack:
            open_tag = self.stack.pop()
            self.out.append(f'</{open_tag}>')
            if open_tag == tag:
                break

    def handle_data(self, data):
        if not self.skip:
            self.out.append(html.escape(data, quote=False))

    def close(self):
        super().close()
        while self.stack:
            self.out.append(f'</{self.stack.pop()}>')
        return ''.join(self.out)


def sanitize_fragment(markup):
    """Reduce untrusted design markup to inert HTML."""
    if not isinstance(markup, str):
        return ''
    parser = _Sanitizer()
    try:
        parser.feed(markup[:MAX_INPUT])
    except (ValueError, RecursionError):
        pass
    return parser.close()


SELECTOR = re.compile(r'^[A-Za-z0-9_\-\s.#:>~,*+()]+$')
AT_RULE = re.compile(r'@\w+[^{]*(\{(?:[^{}]*|\{[^{}]*\})*\})?', re.S)


def sanitize_stylesheet(text):
    """Keep simple rule sets (``selector{decls}``) with sanitised selectors and declarations."""
    if not isinstance(text, str) or not text.strip() or len(text) > STYLE_MAX:
        return ''
    text = CSS_COMMENT.sub('', text)
    # Drop at-rules (imports, media, keyframes, font-face) including their nested block, repeatedly.
    previous = None
    while previous != text:
        previous = text
        text = AT_RULE.sub('', text)
    rules = []
    for match in re.finditer(r'([^{}]+)\{([^{}]*)\}', text):
        selector, body = match.group(1).strip(), match.group(2)
        if not selector or not SELECTOR.match(selector) or len(selector) > 300:
            continue
        decls = sanitize_css(body)
        if decls:
            rules.append(f'{selector}{{{decls}}}')
    return '\n'.join(rules)[:STYLE_MAX]


def preview_html(markup, *, title='设计稿预览', styles='', body=''):
    """Build a complete static preview document from untrusted design content.

    ``markup`` is the AI/user authored design (sanitised). ``styles`` is an
    optional stylesheet limited to safe rules. Returns a string safe to serve
    with ``Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'``.
    """
    title_text = html.escape(re.sub(r'[\x00-\x1f]', '', str(title))[:120] or '设计稿预览', quote=False)
    content = sanitize_fragment(markup if markup else body)
    css = sanitize_stylesheet(styles)
    base_css = ('body{margin:0;padding:24px;background:#f5f6f8;color:#1f2329;'
                'font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Helvetica Neue",Arial,sans-serif}'
                'h1,h2,h3{line-height:1.3}pre,code{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}'
                'table{border-collapse:collapse}td,th{border:1px solid #dee0e3;padding:6px 10px}img{max-width:100%}'
                '.ai-preview-frame{background:#fff;max-width:1200px;margin:0 auto;padding:24px;border-radius:8px;'
                'box-shadow:0 1px 3px rgba(0,0,0,.08)}')
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            f'<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; '
            'img-src data:; font-src data:; form-action \'none\'; base-uri \'none\'; frame-ancestors \'self\'">'
            f'<meta name="referrer" content="no-referrer"><title>{title_text}</title>'
            f'<style>{base_css}{css}</style></head><body><div class="ai-preview-frame">{content}</div></body></html>')


__all__ = ['sanitize_css', 'sanitize_fragment', 'sanitize_stylesheet', 'preview_html']
