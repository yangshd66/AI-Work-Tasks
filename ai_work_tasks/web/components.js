/* 组件库统一入口（无构建、无打包器）。
   - Shoelace（<sl-*>）由 autoloader 按需注册，这里只负责主题跟随与资源基路径。
   - flatpickr 负责日期选择：所有 <input type="date"> 都由 mount() 自动升级，业务代码只写原生 input。
   - 主题桥接的样式在 components.css；选型与维护说明见 docs/components.md。
   使用约定：
     <input type="date" name="start">                 → 自动变成 flatpickr（中文、跟随主题）
     <input type="date" data-date="range">            → 日期区间
     <input type="date" data-date="time">             → 日期 + 时间（等价 datetime-local）
     <input type="date" min="2026-01-01" max="2026-12-31"> → 原生 min/max 原样生效
     <input type="date" data-date="clear">            → 显示清空按钮
   动态插入的 DOM（innerHTML 之后）调用 window.AIW.mountDates(container) 即可。 */
(function () {
  'use strict';
  const root = document.documentElement;

  /* Shoelace 的图标与分块通过相对路径加载；autoloader 脚本在 /vendor/shoelace/ 下，基路径就是它。 */
  const SHOELACE_BASE = '/vendor/shoelace/';
  let baseApplied = false;
  async function applyShoelaceBase() {
    if (baseApplied) return;
    try {
      const mod = await import(SHOELACE_BASE + 'chunks/chunk.3Y6SB6QS.js');
      if (mod && typeof mod.setBasePath === 'function') {
        mod.setBasePath(SHOELACE_BASE);
        baseApplied = true;
      }
    } catch (error) {
      /* autoloader 自己会用默认的相对路径；失败时保持沉默，不阻塞页面 */
    }
  }

  /* 主题跟随：项目的 data-scheme 决定 Shoelace 的 sl-theme-* 类与 flatpickr 的 color-scheme。 */
  const resolved = () => {
    const scheme = root.dataset.scheme || 'system';
    if (scheme !== 'system') return scheme;
    return window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  };
  function syncTheme() {
    const dark = resolved() === 'dark';
    root.classList.toggle('sl-theme-dark', dark);
    root.classList.toggle('sl-theme-light', !dark);
  }
  syncTheme();
  document.addEventListener('aiwork:appearance', syncTheme);
  if (window.matchMedia) {
    window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', syncTheme);
  }

  /* flatpickr：中文、周一为一周起点、与 <input> 同风格。 */
  function flatpickrOptions(input) {
    const mode = input.dataset.date === 'range' ? 'range' : 'single';
    const withTime = input.dataset.date === 'time';
    // Native min/max attributes carry over to the picker, so existing markup keeps working.
    const opts = {
      locale: (window.flatpickr && window.flatpickr.l10ns && window.flatpickr.l10ns.zh) || 'en',
      mode,
      enableTime: withTime,
      time_24hr: withTime,
      dateFormat: withTime ? 'Y-m-d H:i' : 'Y-m-d',
      altInput: true,
      altFormat: withTime ? 'Y年m月d日 H:i' : 'Y年m月d日',
      allowInput: true,
      disableMobile: true,
      clickOpens: true,
      weekNumbers: false,
      onChange(selectedDates, dateStr, instance) {
        /* 让原生 input 也收到 change/input，沿用现有的表单读取逻辑 */
        input.dispatchEvent(new Event('input', {bubbles: true}));
        input.dispatchEvent(new Event('change', {bubbles: true}));
      },
    };
    if (input.min) opts.minDate = input.min;
    if (input.max) opts.maxDate = input.max;
    if (input.dataset.date === 'clear') opts.allowClear = true;
    // Popups render in <body>. Inside a modal <dialog> a plain element would sit *under* the
    // dialog (top layer), so the calendar is promoted to the top layer itself via the Popover API
    // on open / demoted on close. flatpickr toggles display itself; we only manage the layer.
    opts.static = false;
    opts.appendTo = document.body;
    opts.onReady = (_, __, instance) => {
      if (instance.calendarContainer && typeof instance.calendarContainer.showPopover === 'function') {
        instance.calendarContainer.setAttribute('popover', 'manual');
      }
    };
    opts.onOpen = (_, __, instance) => {
      const cal = instance.calendarContainer;
      try { if (cal && cal.matches(':popover-open') === false) cal.showPopover(); } catch (error) { /* ignore */ }
    };
    opts.onClose = (_, __, instance) => {
      const cal = instance.calendarContainer;
      try { if (cal && cal.matches(':popover-open')) cal.hidePopover(); } catch (error) { /* ignore */ }
    };
    return opts;
  }

  /* 把一个容器里的 <input type="date|datetime-local"> 升级为 flatpickr。幂等：已升级的跳过。 */
  function mountDates(container) {
    const host = container || document.body;
    if (!host || !host.querySelectorAll || typeof window.flatpickr !== 'function') return [];
    const inputs = host.querySelectorAll('input[type="date"], input[type="datetime-local"]');
    const created = [];
    for (const input of inputs) {
      if (input._flatpickr || input.dataset.dateReady === '1') continue;
      if (input.type === 'datetime-local' && !input.dataset.date) input.dataset.date = 'time';
      input.dataset.dateReady = '1';
      created.push(window.flatpickr(input, flatpickrOptions(input)));
    }
    return created;
  }

  /* 日历图标：与 workspace.js 的 icon() 同构（内联 path），不依赖 <symbol> */
  const CALENDAR_PATH = 'M7 3v3M17 3v3M4 8h16M5 5h14a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1ZM8 12h.01M12 12h.01M16 12h.01M8 16h.01M12 16h.01';
  function calendarIcon() {
    return `<svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path d="${CALENDAR_PATH}"/></svg>`;
  }
  /* 给日期输入加一个日历图标，放在左侧（CSS 里的 .aiw-date 布局） */
  function decorate(input) {
    if (!input || input.closest('.aiw-date')) return;
    const wrapper = document.createElement('label');
    wrapper.className = 'aiw-date';
    input.parentNode.insertBefore(wrapper, input);
    wrapper.appendChild(input);
    wrapper.insertAdjacentHTML('afterbegin', calendarIcon());
  }

  const mount = container => {
    const list = mountDates(container);
    list.forEach(fp => decorate(fp.altInput || fp.input));
    return list;
  };

  /* 自动升级：页面各处用 innerHTML 重绘，不要求每个 render 函数都记得调用 mount()。
     监听整棵文档，一旦出现新的 <input type=date|datetime-local> 就地升级（幂等）。
     用 setTimeout 而不是 rAF：后台标签页 / 无头模式下 rAF 会被节流甚至不触发。 */
  let scheduled = 0;
  function schedule(root) {
    if (scheduled) return;
    scheduled = setTimeout(() => {
      scheduled = 0;
      const host = root && root.querySelectorAll ? root : document;
      if (host.querySelector('input[type="date"]:not([data-date-ready]), input[type="datetime-local"]:not([data-date-ready])')) mount(host);
    }, 0);
  }
  function observeMutations() {
    new MutationObserver(records => {
      for (const r of records) {
        for (const n of r.addedNodes) if (n.nodeType === 1) { schedule(n); break; }
      }
    }).observe(document.body, {childList: true, subtree: true});
  }

  /* 页面就绪后自动处理已有的日期输入并开始监听重绘；之后由业务代码在重绘后调用 mount()
     （本脚本在 <head> 里同步执行，此时 body 还不存在，所以 observer 必须等 DOMContentLoaded）。 */
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => { applyShoelaceBase(); mount(); observeMutations(); }, {once: true});
  } else {
    applyShoelaceBase();
    mount();
    observeMutations();
  }

  window.AIW = Object.assign(window.AIW || {}, {
    mountDates: mount,
    mount,
    flatpickrOptions,
    syncTheme,
  });
})();
