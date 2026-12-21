// AI Work service worker: network-first for pages and API, cache as offline fallback.
// Static assets are stale-while-revalidate so updates arrive on the next load.
const VERSION = 'aiwork-v5';
const SHELL = [
  '/workspace',
  '/workspace.js',
  '/workspace-projects.js',
  '/workspace.css',
  '/theme.js',
  '/task-scope.js',
  '/manifest.webmanifest',
  '/icons/icon-192.png',
  '/icons/icon-512.png'
];
const DAILY = ['/daily/tasks', '/daily/tasks/app.js', '/daily/tasks/style.css'];

self.addEventListener('install', event => {
  event.waitUntil(caches.open(VERSION).then(cache => cache.addAll(SHELL).catch(() => undefined)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(key => key !== VERSION).map(key => caches.delete(key))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', event => {
  const request = event.request;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith('/api/')) {
    // Never cache API responses: they carry per-user data and session state.
    return;
  }
  if (request.mode === 'navigate') {
    event.respondWith(networkFirst(request, offlinePage(url)));
    return;
  }
  if (SHELL.includes(url.pathname) || DAILY.includes(url.pathname)) {
    event.respondWith(staleWhileRevalidate(request));
  }
});

async function networkFirst(request, fallback) {
  const cache = await caches.open(VERSION);
  try {
    const fresh = await fetch(request);
    if (fresh && fresh.ok) cache.put(request, fresh.clone());
    return fresh;
  } catch (error) {
    const cached = await cache.match(request);
    return cached || fallback();
  }
}

async function staleWhileRevalidate(request) {
  const cache = await caches.open(VERSION);
  const cached = await cache.match(request);
  const network = fetch(request).then(fresh => {
    if (fresh && fresh.ok) cache.put(request, fresh.clone());
    return fresh;
  }).catch(() => cached);
  return cached || network;
}

function offlinePage(url) {
  const daily = url.pathname.startsWith('/daily');
  const html = daily
    ? '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>离线 · AI Work</title><body style="font-family:system-ui;display:grid;place-items:center;height:100vh;margin:0;color:#334"><div style="text-align:center"><h2>当前处于离线状态</h2><p style="color:#889">连接服务器后即可继续填写工时。</p></div></body></html>'
    : '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>离线 · AI Work</title><body style="font-family:system-ui;display:grid;place-items:center;height:100vh;margin:0;color:#334"><div style="text-align:center"><h2>当前处于离线状态</h2><p style="color:#889">请检查网络连接，连接恢复后刷新页面即可继续工作。</p></div></body></html>';
  return new Response(html, {status: 200, headers: {'Content-Type': 'text/html; charset=utf-8'}});
}
