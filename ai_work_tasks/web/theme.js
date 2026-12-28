'use strict';

/* 主题预加载：必须是外部文件（内容安全策略禁止内联脚本），且在样式表之前同步执行，避免刷新时闪一下默认主题。
   两个维度：data-palette（配色，五选一）、data-scheme（浅/深/跟随系统）。
   所有取值都只接受白名单，存储与链接参数都不可信。配色与浅深定义在 workspace.css 的令牌层。 */
(function () {
  const PALETTES = ['terracotta', 'indigo', 'nord', 'paper', 'catppuccin'];
  const SCHEMES = ['light', 'dark', 'system'];
  const DEFAULT_PALETTE = 'terracotta';
  const DEFAULT_SCHEME = 'system';
  const pick = (value, list, fallback) => list.includes(value) ? value : fallback;
  const read = (key, fallback, list) => {
    try { return pick(localStorage.getItem('aiwork.' + key), list, fallback); } catch (error) { return fallback; }
  };
  const params = (() => {
    try { return new URLSearchParams(location.search); } catch (error) { return new URLSearchParams(); }
  })();
  let palette = pick(params.get('palette'), PALETTES, read('palette', DEFAULT_PALETTE, PALETTES));
  let scheme = pick(params.get('scheme'), SCHEMES, read('scheme', DEFAULT_SCHEME, SCHEMES));
  const root = document.documentElement;
  const current = () => ({
    palette: pick(root.dataset.palette, PALETTES, DEFAULT_PALETTE),
    scheme: pick(root.dataset.scheme, SCHEMES, DEFAULT_SCHEME),
  });
  const persist = (key, value) => {
    try { localStorage.setItem('aiwork.' + key, value); } catch (error) { /* 无法持久化时仅本次生效 */ }
  };
  const sync = () => {
    const now = current();
    document.querySelectorAll('[data-palette-pick]').forEach(button => {
      button.setAttribute('aria-checked', String(button.dataset.palettePick === now.palette));
    });
    document.querySelectorAll('[data-scheme-pick]').forEach(button => {
      button.setAttribute('aria-checked', String(button.dataset.schemePick === now.scheme));
    });
  };
  const show = () => {
    root.dataset.palette = palette;
    root.dataset.scheme = scheme;
    sync();
  };
  show();
  // 切换后通知页面（设置中心里的「当前配色 / 方案」文案与预览要跟着变）。
  const announce = () => document.dispatchEvent(new CustomEvent('aiwork:appearance'));
  const change = (nextPalette, nextScheme) => {
    palette = nextPalette;
    scheme = nextScheme;
    show();
    announce();
  };
  // 预加载脚本在 body 之前执行，此时按钮尚未渲染；就绪后补一次同步。
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', sync, { once: true });
  }
  // 设置中心、侧栏等处通过 data-palette-set / data-scheme-set 直接切换并记住选择。
  document.addEventListener('click', event => {
    const p = event.target.closest('[data-palette-set]');
    if (p) {
      const next = pick(p.dataset.paletteSet, PALETTES, DEFAULT_PALETTE);
      persist('palette', next);
      change(next, scheme);
      return;
    }
    const s = event.target.closest('[data-scheme-set]');
    if (s) {
      const next = pick(s.dataset.schemeSet, SCHEMES, DEFAULT_SCHEME);
      persist('scheme', next);
      change(palette, next);
    }
  });
})();
