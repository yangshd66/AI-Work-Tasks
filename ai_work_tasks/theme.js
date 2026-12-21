'use strict';

/* 主题预加载：必须是外部文件（内容安全策略禁止内联脚本），且在样式表之前同步执行，避免刷新时闪一下默认主题。
   主题名只接受白名单值，存储与链接参数都不可信。
   data-theme-next 循环切换（每日工时页）与 data-theme 直选（工作台）共用本文件。 */
(function () {
  const ORDER = ['mint', 'violet', 'aurora'];
  const allowed = value => ORDER.includes(value) ? value : '';
  let requested = '';
  try {
    requested = allowed(new URLSearchParams(location.search).get('theme'))
      || allowed(localStorage.getItem('aiwork.theme')) || 'mint';
  } catch (error) {
    requested = 'mint';
  }
  const root = document.documentElement;
  const current = () => allowed(root.dataset.theme) || 'mint';
  const persist = theme => {
    try { localStorage.setItem('aiwork.theme', theme); } catch (error) { /* 无法持久化时仅本次生效 */ }
  };
  const show = theme => {
    if (theme === 'mint') delete root.dataset.theme;
    else root.dataset.theme = theme;
    document.querySelectorAll('[data-theme-next]').forEach(dot => {
      const id = dot.classList.contains('violet') ? 'violet' : dot.classList.contains('aurora') ? 'aurora' : 'mint';
      dot.setAttribute('aria-pressed', String(id === theme));
    });
  };
  show(requested);
  // 预加载脚本在 body 之前执行，此时圆点尚未渲染；就绪后补一次高亮同步。
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => show(current()), { once:true });
  }
  document.addEventListener('click', event => {
    const dot = event.target.closest('[data-theme-next]');
    if (!dot) return;
    const next = dot.classList.contains('violet') ? 'violet' : dot.classList.contains('aurora') ? 'aurora' : 'mint';
    persist(next);
    show(next);
  });
})();
