import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { once } from 'node:events';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright-core';

const root = fileURLToPath(new URL('../../', import.meta.url));
const localPython = `${root}../.venv/bin/python`;
const python = process.env.PYTHON || (existsSync(localPython) ? localPython : 'python3');
const read = path => readFileSync(`${root}app${path}`);
const types = { js: 'text/javascript', css: 'text/css', png: 'image/png' };

function buildWorkers(scope, stylesheet) {
  const script = `
import json, sys, tempfile, shutil
from pathlib import Path
from app import shell
scope, stylesheet = sys.argv[1:]
with tempfile.TemporaryDirectory() as tmp:
    static = Path(tmp) / 'static'
    shutil.copytree(shell._STATIC, static)
    shell._STATIC, shell._FRONTEND = static, static / 'frontend'
    original = shell._worker(scope).body.decode()
    with (static / stylesheet.removeprefix('/static/')).open('a') as out:
        out.write('/* revision 2 */')
    print(json.dumps([original, shell._worker(scope).body.decode()]))
`;
  return JSON.parse(execFileSync(python, ['-c', script, scope, stylesheet], { cwd: root, encoding: 'utf8' }));
}

async function check(browser, scope) {
  const portal = scope === 'portal';
  const other = portal ? 'admin' : 'portal';
  const stylesheet = `/static/frontend/assets/${portal ? 'MediaDetailView' : 'AdminApp'}.css`;
  const workers = buildWorkers(scope, stylesheet);
  const configs = workers.map(worker => JSON.parse(worker.split('\n')[0].slice('const APEX_PWA = '.length, -1)));
  const names = configs.map(c => `emby-apex-ui-${scope}-${c.version}`);
  assert.notEqual(names[0], names[1], '仅动态样式变化也应更新缓存版本');
  const { assets, lazyAssets } = configs[0];
  const allowed = new Set([...assets, ...lazyAssets]);
  const login = lazyAssets.find(path => path.includes(portal ? '/AuthApp-' : '/LoginApp-'));
  assert.ok(login && lazyAssets.includes(stylesheet));
  const untouched = `emby-apex-ui-${other}-other`;
  let revision = 0, offline = false;
  const requests = [];
  const server = createServer((req, res) => {
    if (offline) return req.socket.destroy();
    const { pathname } = new URL(req.url, 'http://localhost');
    requests.push(pathname);
    const send = (type, body) => {
      res.writeHead(200, { 'Content-Type': type, 'Cache-Control': 'no-cache' });
      res.end(body);
    };
    if (pathname === '/sw.js') return send('text/javascript', workers[revision]);
    if (['/login', '/account', '/dashboard'].includes(pathname)) return send('text/html; charset=utf-8', read(`/static/frontend/${scope}.html`));
    if (pathname.startsWith('/api/')) return send('application/json', JSON.stringify({ ok: true, data: {
      username: 'private-test-user', csrf_token: 'test-only', status: { label: '正常', tone: 'ok' },
      summary: {}, watch_time: { hours: 0, users: [] }, sessions: [], trend: [], logs: [], servers: [],
    } }));
    if (allowed.has(pathname)) {
      const body = read(pathname);
      return send(types[pathname.split('.').pop()], revision && pathname === stylesheet ? `${body}/* revision 2 */` : body);
    }
    res.writeHead(404).end();
  });
  const context = await browser.newContext({ serviceWorkers: 'allow', viewport: { width: 390, height: 844 }, reducedMotion: 'reduce', isMobile: true });
  try {
    server.listen(0, '127.0.0.1');
    await once(server, 'listening');
    const origin = `http://127.0.0.1:${server.address().port}`;
    const page = await context.newPage();
    page.setDefaultTimeout(8000);
    const session = await context.newCDPSession(page);
    await session.send('Emulation.setSafeAreaInsetsOverride', { insets: { top: 47, bottom: 34, left: 0, right: 0 } });
    const cachePaths = name => page.evaluate(async key => (await (await caches.open(key)).keys()).map(request => new URL(request.url).pathname), name);
    const get = path => page.evaluate(async url => (await fetch(url, { cache: 'no-store' })).text(), path);
    const ready = page.locator('.login-form button[type=submit]:enabled');
    await page.goto(`${origin}/login`);
    await ready.waitFor();
    await page.waitForFunction(() => !!navigator.serviceWorker.controller);
    assert.deepEqual(new Set(await cachePaths(names[0])), new Set(assets));
    assert.ok(!requests.includes(stylesheet));
    await page.reload();
    await ready.waitFor();
    assert.ok((await cachePaths(names[0])).includes(login));
    assert.equal(await get(stylesheet), read(stylesheet).toString());
    await get('/api/v1/account');
    await get(`${stylesheet}?private=1`);
    const cached = await page.evaluate(async name => (await (await caches.open(name)).keys()).map(r => r.url), names[0]);
    assert.ok(cached.every(url => allowed.has(url.slice(origin.length))));
    await page.evaluate(async key => { await caches.open(key); await caches.open('emby-apex-ui-v1'); }, untouched);
    await page.goto(origin + (portal ? '/account' : '/dashboard'));
    await page.locator(portal ? '.vue-account-facts' : '.dashboard-panels').first().waitFor();
    const header = await page.locator('.portal-header.bar:visible').boundingBox();
    const dock = await page.locator('.apex-mobile-dock-card:visible').first().boundingBox();
    assert.ok(header.y >= 47 && dock && dock.y + dock.height <= 844 - 34, JSON.stringify({ header, dock }));
    offline = true;
    await context.setOffline(true);
    await page.waitForFunction(() => !navigator.onLine);
    if (portal) await page.locator('.vue-account-app .actions button:disabled').first().waitFor();
    for (const path of [login, stylesheet, `/static/frontend/${scope}.js`]) assert.equal(await get(path), read(path).toString());
    await assert.rejects(get('/api/v1/account'), /Failed to fetch/);
    const response = await page.goto(`${origin}/login?from=offline`);
    assert.equal(response.status(), 503);
    assert.ok(response.fromServiceWorker());
    const reconnect = page.getByRole('link', { name: '重新连接' });
    await reconnect.waitFor();
    assert.deepEqual(await page.evaluate(() => [getComputedStyle(document.body).paddingTop, getComputedStyle(document.body).paddingBottom, document.documentElement.scrollWidth <= innerWidth]), ['47px', '34px', true]);
    offline = false;
    await context.setOffline(false);
    await reconnect.click();
    await ready.waitFor();
    assert.equal(page.url(), `${origin}/login?from=offline`);
    revision = 1;
    assert.ok((await get(stylesheet)).endsWith('/* revision 2 */'));
    await page.evaluate(async () => {
      const registration = await navigator.serviceWorker.ready;
      const changed = new Promise((resolve, reject) => {
        const timer = setTimeout(() => reject(new Error('新版 Service Worker 未接管页面')), 8000);
        navigator.serviceWorker.addEventListener('controllerchange', () => {
          clearTimeout(timer);
          resolve();
        }, { once: true });
      });
      await Promise.all([changed, registration.update()]);
    });
    await page.waitForFunction(() => navigator.serviceWorker.controller?.state === 'activated');
    assert.deepEqual((await page.evaluate(() => caches.keys())).sort(), [names[1], untouched].sort());
    await page.reload();
    await ready.waitFor();
    assert.ok((await cachePaths(names[1])).includes(login));
    console.log(`${scope}: 安装、按需缓存、API 隔离、安全区、离线重连、样式更新与旧缓存清理通过`);
  } finally {
    await context.close();
    server.close();
    server.closeAllConnections();
  }
}

const browser = await chromium.launch(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : { channel: 'chrome' });
try {
  for (const scope of ['admin', 'portal']) await check(browser, scope);
} finally {
  await browser.close();
}
