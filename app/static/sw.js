// /sw.js receives APEX_PWA from the current listener's deployed entry.
const prefix = `emby-apex-ui-${APEX_PWA.scope}-`;
const cacheName = prefix + APEX_PWA.version;
const assets = new Set(APEX_PWA.assets);

self.addEventListener('install', event => {
  event.waitUntil((async () => {
    const cache = await caches.open(cacheName);
    await cache.addAll([...assets].map(path => new Request(path, {
      cache: 'reload', credentials: 'omit', redirect: 'error',
    })));
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter(key => key !== cacheName && (
      key.startsWith(prefix) || /^emby-apex-ui-v\d+$/.test(key)
    )).map(key => caches.delete(key)));
    await self.clients.claim();
  })());
});

function offlinePage() {
  return new Response(`<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="theme-color" content="#0b0f19"><title>连接中断 · Emby Apex</title>
    <style>
      body{margin:0;display:grid;place-items:center;min-height:100vh;background:#0b0f19;color:#f5f7ff;font:16px/1.6 system-ui;text-align:center}
      main{padding:24px}h1{font-size:24px}p{color:#b7c1d6}a{display:inline-block;background:#6953da;color:white;padding:10px 24px;border-radius:12px;text-decoration:none}
    </style><main><strong>Emby Apex</strong><h1>暂时无法连接服务</h1>
    <p>请检查网络或服务器状态，恢复后重试。</p><a href="">重新连接</a></main></html>`, {
    status: 503, headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' },
  });
}

self.addEventListener('fetch', event => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== 'GET' || url.origin !== self.location.origin) return;
  if (url.pathname === '/api' || url.pathname.startsWith('/api/')) return;
  if (request.mode === 'navigate') {
    event.respondWith(fetch(request).catch(offlinePage));
    return;
  }
  if (!assets.has(url.pathname + url.search)) return;
  // Only immutable chunks can be served cache-first. Stable entry URLs must
  // revalidate even while a newer worker is installing after a deployment.
  if (url.pathname.startsWith('/static/frontend/chunks/')) {
    event.respondWith(caches.match(request, { cacheName }).then(hit => hit || fetch(request)));
  } else {
    event.respondWith(fetch(request, { cache: 'no-cache' }).catch(async error => {
      const hit = await caches.match(request, { cacheName });
      if (hit) return hit;
      throw error;
    }));
  }
});
