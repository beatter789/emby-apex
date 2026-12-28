import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright-core';
import { checkLoading, holdRoute } from './loading.mjs';

const routes = {
  admin: [
    ['/dashboard', '总览', '.dashboard-panels'], ['/users', '用户', '.create-user'],
    ['/servers', '服务器', '.create-server'], ['/requests', '求片', '.request-filter-row'],
    ['/codes', '兑换码', '.create-codes'], ['/history', '历史', '.history-panel'],
    ['/logs', '日志', '.panel:not(.vue-state)'], ['/settings', '设置', '.settings-toolbar'],
  ],
  portal: [
    ['/account', '账户概览', '.vue-account-facts'], ['/account#activation', '激活', '.activation-form'],
    ['/account#scan', '扫码', '.scan-page'], ['/account#settings', '账户设置', '.setting-section'],
    ['/requests', '求片中心', '.vue-request-search'],
    ['/requests?tab=pending', '求片中心', '.vue-request-list-panel', '已求片'],
    ['/requests?tab=library', '求片中心', '.vue-request-list-panel', '已入库'],
  ],
};
const data = {
  username: '样例', status: { tone: 'ok', label: '正常' }, csrf_token: 'mock',
  summary: {}, watch_time: { hours: 0, users: [] }, sessions: [], trend: [], logs: [],
  users: [], servers: [], registration_servers: [], codes: [], pending_codes: [], records: [], requests: [],
  used_today: 0, remaining_today: 3, scan_image_url: '',
  pending: [], in_library: [], rejected: [], results: [], items: [],
  fields: [{ name: 'moviepilot_url', kind: 'str', value: '' }],
};

// Serve the production entries at their real route paths without a backend or network access.
async function serve(route) {
  const { hostname, pathname } = new URL(route.request().url());
  if (!['admin.test', 'portal.test'].includes(hostname)) return route.abort();
  if (pathname.startsWith('/api/v1/')) return route.fulfill({ json: { ok: true, data } });
  const file = route.request().isNavigationRequest()
    ? `/static/frontend/${hostname.split('.')[0]}.html` : pathname;
  if (!file.startsWith('/static/')) return route.abort();
  return route.fulfill({ path: fileURLToPath(new URL(`../../app${file}`, import.meta.url)) });
}

function measure(header) {
  const pane = header.closest('.admin-main, .vue-account-app, .vue-request-app');
  const workspace = pane.closest('.admin-layout, .portal-workspace');
  const title = header.querySelector('h1 span');
  const rect = header.getBoundingClientRect();
  return {
    title: title.textContent.trim(), clipped: title.scrollWidth > title.clientWidth,
    top: Math.round(rect.top), height: Math.round(rect.height),
    contentTop: Math.round(header.nextElementSibling.getBoundingClientRect().top),
    fixed: getComputedStyle(workspace).position === 'fixed',
    overflow: [document.documentElement, workspace, pane, header].some(el => el.scrollWidth > el.clientWidth),
  };
}

async function checkViewport(browser, width) {
  const page = await browser.newPage({ viewport: { width, height: 740 }, serviceWorkers: 'block', reducedMotion: 'reduce' });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  page.setDefaultTimeout(5000);
  await page.route('**/*', serve);
  const phone = width <= 680;
  try {
    for (const [app, pages] of Object.entries(routes)) {
      for (const [path, title, ready, tab] of pages) {
        await page.goto(`https://${app}.test${path}`);
        await page.locator(ready).first().waitFor();
        const header = page.locator('.portal-header.bar:visible');
        assert.deepEqual(await header.evaluate(measure), {
          title, clipped: false, top: phone ? 10 : 16, height: 58,
          contentTop: phone ? 84 : 94, fixed: true, overflow: false,
        });
        if (path.startsWith('/requests')) {
          const bar = page.locator(app === 'admin' ? '.panel:has(> .request-filter-row)' : '.vue-request-tabs');
          const bounds = await bar.boundingBox();
          const titleBar = await header.boundingBox();
          assert.ok(Math.abs(bounds.x - titleBar.x) <= 1 && Math.abs(bounds.x + bounds.width - titleBar.x - titleBar.width) <= 1
            && bounds.height <= 58, `求片分类外框未与页头对齐：${JSON.stringify({ bounds, titleBar })}`);
          if (app === 'admin') {
            const group = await bar.locator('.request-filter-row').boundingBox();
            assert.ok(group.width <= 400 && Math.abs(group.x + group.width / 2 - bounds.x - bounds.width / 2) <= 1,
              `求片按钮组未紧凑居中：${JSON.stringify(group)}`);
            const card = await page.locator('.panel.empty').boundingBox();
            assert.ok(Math.abs(card.x - bounds.x) <= 1 && Math.abs(card.width - bounds.width) <= 1, '求片分类外框未与内容卡片对齐');
          }
          const buttons = bar.locator('button');
          assert.equal(await buttons.count(), app === 'admin' ? 4 : 3);
          assert.ok(await buttons.evaluateAll(items => items.every(item => item.offsetHeight >= 44
            && item.offsetWidth >= 44 && item.scrollWidth <= item.clientWidth)), '分类按钮过小或文字溢出');
        }
        if (app === 'portal') {
          assert.equal(await page.locator('.portal-sidebar').isVisible(), width >= 1270, '侧栏');
          assert.equal(await page.locator('.apex-mobile-dock').isVisible(), width < 1270, '底部导航');
          if (path.startsWith('/requests')) {
            const active = page.locator('.vue-request-tabs [aria-pressed="true"]');
            assert.ok((await active.innerText()).startsWith(tab ?? '求片'), '求片分类');
          }
        }
        if (app === 'admin' && path === '/requests') {
          const empty = page.locator('.panel.empty').filter({ hasText: '暂无求片记录。' });
          const metrics = await empty.evaluate(el => {
            const icon = el.querySelector('svg').getBoundingClientRect();
            const text = el.querySelector('span').getBoundingClientRect();
            const panel = el.getBoundingClientRect();
            return {
              offsetY: (icon.top + icon.bottom - text.top - text.bottom) / 2,
              offsetX: (icon.left + text.right - panel.left - panel.right) / 2,
              gap: text.left - icon.right,
            };
          });
          assert.ok(Math.abs(metrics.offsetY) <= 1 && Math.abs(metrics.offsetX) <= 1 && metrics.gap >= 8,
            `求片空状态图文未对齐：${JSON.stringify(metrics)}`);
        }
        if (app === 'admin' && path === '/settings') {
          await page.locator('.admin-main').evaluate(el => { el.scrollTop = 500; });
          const toolbar = await page.locator('.settings-toolbar').evaluate(el => {
            const { left, top } = el.getBoundingClientRect();
            const header = document.querySelector('.admin-header').getBoundingClientRect();
            return top >= header.bottom && el.contains(document.elementFromPoint(left + 10, top + 10));
          });
          assert.ok(toolbar, '设置工具栏被遮挡');
        }
        assert.deepEqual(errors, []);
      }
    }
    console.log(`${width}px: ${routes.admin.length + routes.portal.length} 个页面通过`);
  } catch (error) {
    throw new Error(`${width}px ${page.url()}: ${error.message}`, { cause: error });
  } finally {
    await page.close();
  }
}

async function checkPerformance(browser) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 800 }, serviceWorkers: 'block', reducedMotion: 'reduce' });
  page.setDefaultTimeout(5000);
  const reads = [];
  page.on('request', request => reads.push(new URL(request.url()).pathname));
  const chunks = name => reads.filter(path => path.includes(`/chunks/${name}-`) && path.endsWith('.js')).length;
  const enter = async (host, path) => {
    reads.length = 0;
    await page.goto(`https://${host}.test${path}`);
  };
  const pending = Array.from({ length: 100 }, (_, i) => ({ id: i + 1, tmdb_id: i + 1, media_type: 'movie', title: `长列表作品${i}` }));
  await page.route('**/*', route => new URL(route.request().url()).pathname === '/api/v1/requests'
    ? route.fulfill({ json: { ok: true, data: { ...data, pending } } }) : serve(route));
  try {
    for (const [host, login, workspace] of [['admin', 'LoginApp', 'AdminApp'], ['portal', 'AuthApp', 'AccountApp']]) {
      await enter(host, '/login');
      await page.locator('input[type=password]').first().waitFor();
      assert.deepEqual([chunks(login), chunks(workspace), chunks('RequestApp'), chunks('MediaDetailView')], [1, 0, 0, 0]);
    }
    await enter('portal', '/account');
    await page.locator('.vue-account-facts').waitFor();
    assert.deepEqual([chunks('RequestApp'), chunks('MediaDetailView')], [0, 0]);
    await page.locator('aside a[href="/requests"]').click();
    await page.locator('.vue-request-search').waitFor();
    assert.deepEqual([chunks('RequestApp'), chunks('MediaDetailView')], [1, 0]);
    const account = await holdRoute(page, '/api/v1/account');
    await enter('portal', '/requests?tab=pending');
    const tiles = page.locator('.media-tile');
    await tiles.first().waitFor();
    assert.equal(await tiles.count(), 24);
    await account({ json: { ok: true, data } });
    await page.locator('aside button:enabled').first().waitFor();
    await page.locator('.request-more').click();
    assert.equal(await tiles.count(), 48);
    await page.locator('.vue-request-tabs button').filter({ hasText: '已入库' }).click();
    await page.locator('.vue-request-tabs button').filter({ hasText: '已求片' }).click();
    await tiles.first().waitFor();
    for (const [path, count] of [['account', 1], ['auth/csrf', 0], ['requests', 1]]) {
      assert.equal(reads.filter(url => url === `/api/v1/${path}`).length, count, path);
    }
    assert.equal(chunks('MediaDetailView'), 0);
    await tiles.first().click();
    await page.locator('.mp-detail-modal').waitFor();
    assert.equal(chunks('MediaDetailView'), 1);
    await page.route(/\/chunks\/AuthApp-.*\.js$/, route => route.abort(), { times: 1 });
    await enter('portal', '/login');
    await page.getByRole('button', { name: '刷新页面' }).click();
    await page.locator('input[type=password]').first().waitFor();
    console.log('分包加载时机、资源失败恢复、100 条列表分批渲染和请求复用通过');
  } finally {
    await page.close();
  }
}

async function checkMediaDetail(browser) {
  const page = await browser.newPage({ viewport: { width: 320, height: 740 }, serviceWorkers: 'block', reducedMotion: 'reduce' });
  page.setDefaultTimeout(5000);
  const errors = [];
  const writes = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('request', request => { if (request.method() !== 'GET') writes.push(request.url()); });
  const item = {
    tmdb_id: 123, media_type: 'tv', title: '季集回归样例', poster_local_url: '/test-local.png', poster_url: '/test-remote.png',
    season_info: [{ season_number: 1, episode_count: 2 }],
  };
  const episodes = [
    { season_number: 1, episode_number: 1, name: '已播第一集', air_date: '2020-01-01', library_state: 'in_library' },
    { season_number: 1, episode_number: 2, name: '已播第二集', air_date: '2020-01-02', library_state: 'not_in_library' },
  ];
  const detail = { ...item, overview: '详情接口简介', backdrop_url: '/test-backdrop.png',
    cast: [{ name: '样例演员', profile_url: '/test-cast.png' }], library_checked_date: '2026-12-27',
    library_episode_numbers: { 1: [1] }, episodes_info: { 1: episodes } };
  const detailPath = '/api/v1/requests/tmdb/tv/123';
  const seasonPath = `${detailPath}/season/1`;
  let seasonReads = 0;
  const ok = payload => ({ json: { ok: true, data: payload } });
  const hold = async path => {
    const release = await holdRoute(page, path, () => {
      if (path === seasonPath) seasonReads++;
    });
    return (payload, status = 200) => release({ ...ok(payload), status });
  };
  await page.route('**/*', route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/v1/requests/search') return route.fulfill(ok({ results: [item] }));
    if (path === detailPath) return route.fulfill(ok(detail));
    if (path === seasonPath) { seasonReads++; return route.fulfill(ok(episodes)); }
    if (path === '/test-remote.png') return route.fulfill({ path: fileURLToPath(new URL('../../app/static/logoicon.png', import.meta.url)) });
    if (path.startsWith('/test-')) return route.fulfill({ contentType: 'image/png', body: 'invalid image' });
    return serve(route);
  });
  try {
    await page.goto('https://portal.test/requests');
    await page.getByRole('searchbox', { name: '名称' }).fill(item.title);
    await page.getByRole('button', { name: '搜索', exact: true }).click();
    const tile = page.getByRole('button', { name: /季集回归样例/ });
    await tile.locator('img[src="/test-remote.png"]:not(.media-pending)').waitFor();
    assert.equal(await tile.locator('.tile-poster').getAttribute('loading'), 'lazy');
    const firstDetail = await hold(detailPath);
    await tile.click();
    const dialog = page.getByRole('dialog', { name: item.title });
    await dialog.getByText('正在加载详情…', { exact: true }).waitFor();
    const poster = dialog.locator('.mp-detail-poster');
    const posterBefore = await poster.boundingBox();
    await firstDetail(detail);
    await dialog.getByText(detail.overview).waitFor();
    await dialog.locator('.mp-detail-backdrop-image.media-unavailable[aria-hidden="true"]').waitFor({ state: 'attached' });
    assert.equal(await dialog.locator('.mp-detail-backdrop img').count(), 0);
    await dialog.locator('.mp-cast-avatar').scrollIntoViewIfNeeded();
    await dialog.locator('.mp-cast-avatar[src="/static/logoicon.png"]:not(.media-pending)').waitFor();
    const posterAfter = await poster.boundingBox();
    assert.equal(posterBefore.width, posterAfter.width);
    assert.equal(posterBefore.height, posterAfter.height);
    assert.equal(posterAfter.height, posterAfter.width * 1.5);
    assert.equal(await dialog.locator('.mp-detail-modal').evaluate(el => el.scrollWidth <= el.clientWidth), true);
    const dock = page.locator('.apex-mobile-dock');
    assert.deepEqual(await dock.evaluate(el => [el.inert, getComputedStyle(el).opacity]), [true, '0']);

    const toggle = dialog.getByRole('button', { name: '第 1 季剧集' });
    const refresh = dialog.getByRole('button', { name: '刷新状态' });
    const retry = dialog.getByRole('button', { name: '重试' });
    const episodeList = dialog.locator('.mp-episodes-list');
    const firstSeason = await hold(seasonPath);
    await toggle.click();
    await dialog.getByText('正在刷新状态…', { exact: true }).waitFor();
    await episodeList.getByText(/已播第一集/).waitFor();
    await firstSeason(episodes);
    await refresh.waitFor();
    assert.deepEqual(await episodeList.locator('.mp-episode-status').allTextContents(), ['已入库', '已播缺失']);
    await toggle.click();
    await toggle.click();
    await refresh.waitFor();
    assert.equal(seasonReads, 1);

    const empty = await hold(seasonPath);
    await refresh.click();
    await dialog.getByText('正在刷新状态…', { exact: true }).waitFor();
    assert.equal(await episodeList.locator('.mp-episode-item').count(), 2);
    await empty([]);
    await dialog.getByText(/仍显示上次结果/).waitFor();
    assert.equal(await episodeList.locator('.mp-episode-item').count(), 2);
    for (const incomplete of [{}, [episodes[0]], [episodes[0], episodes[0]], [{ ...episodes[0], season_number: 2 }]]) {
      const invalid = await hold(seasonPath);
      await retry.click();
      await invalid(incomplete);
      await dialog.getByText(/仍显示上次结果/).waitFor();
      assert.equal(await episodeList.locator('.mp-episode-item').count(), 2);
    }
    const unauthorized = await hold(seasonPath);
    await retry.click();
    await unauthorized(null, 401);
    await dialog.getByRole('link', { name: '重新登录' }).waitFor();

    const stale = await hold(seasonPath);
    await toggle.click();
    await toggle.click();
    await dialog.getByText('正在刷新状态…', { exact: true }).waitFor();
    const aborted = page.waitForEvent('requestfailed', request => new URL(request.url()).pathname === seasonPath);
    await toggle.click();
    await aborted;
    const latest = await hold(seasonPath);
    await toggle.click();
    await latest(episodes.map(episode => ({ ...episode, library_state: 'in_library' })));
    await dialog.getByText('已全部入库 2/2').first().waitFor();
    await stale(episodes).catch(() => {});
    assert.deepEqual(await episodeList.locator('.mp-episode-status').allTextContents(), ['已入库', '已入库']);
    assert.equal(await dialog.locator('input[type=checkbox]').isDisabled(), true);

    const checkPath = `${detailPath}/library`;
    const recheck = dialog.getByRole('button', { name: '重新检测' });
    const status = dialog.locator('.mp-library-summary [role=status]');
    const pendingSeason = await hold(seasonPath);
    await refresh.click();
    await dialog.getByText('正在刷新状态…', { exact: true }).waitFor();
    const seasonAborted = page.waitForEvent('requestfailed', request => new URL(request.url()).pathname === seasonPath);
    const pendingCheck = await hold(checkPath);
    await recheck.click();
    await status.getByText('正在检测…', { exact: true }).waitFor();
    await seasonAborted;
    assert.equal(await refresh.isDisabled(), true);
    assert.equal(await recheck.isDisabled(), true);
    await pendingCheck({ library_state: 'unknown', library_check_error: 'unavailable' });
    await status.getByText('状态未知', { exact: true }).waitFor();
    await dialog.getByText('暂时无法确认媒体库状态，请重试。').waitFor();
    await pendingSeason(episodes).catch(() => {});
    assert.deepEqual(await episodeList.locator('.mp-episode-status').allTextContents(), ['未知', '未知']);
    const retryCheck = await hold(checkPath);
    const stamp = '2026-12-27T19:00:00+00:00';
    await recheck.click();
    await retryCheck({ library_state: 'not_in_library', library_checked_at: stamp, library_episode_numbers: {} });
    await status.getByText('未发现已入库剧集', { exact: true }).waitFor();
    assert.equal(await dialog.locator('.mp-library-check time').getAttribute('datetime'), stamp);
    assert.deepEqual(await episodeList.locator('.mp-episode-status').allTextContents(), ['已播缺失', '已播缺失']);

    await page.keyboard.press('Escape');
    await dialog.waitFor({ state: 'hidden' });
    await page.waitForFunction(() => !location.hash && document.activeElement?.classList.contains('media-tile'));
    const reopened = await hold(detailPath);
    await tile.click();
    await dialog.getByText('正在加载详情…', { exact: true }).waitFor();
    await dialog.getByText(detail.overview).waitFor();
    assert.equal(await dialog.getByText('已全部入库 2/2').count(), 0);
    await reopened(detail);
    await dialog.getByText('正在加载详情…', { exact: true }).waitFor({ state: 'hidden' });
    assert.deepEqual(errors, []);
    assert.deepEqual(writes, []);
    console.log('求片详情：海报回退、窄屏尺寸、快速重开、季集复用、失败重试与读取取消通过');
  } finally {
    await page.close();
  }
}

async function checkAdmin(browser) {
  const page = await browser.newPage({ viewport: { width: 320, height: 740 }, serviceWorkers: 'block', reducedMotion: 'reduce' });
  page.setDefaultTimeout(5000);
  const errors = [], dialogs = [], batches = [], patches = [];
  let accept = false;
  page.on('pageerror', error => errors.push(error.message));
  page.on('dialog', dialog => {
    dialogs.push(dialog.type());
    return accept ? dialog.accept() : dialog.dismiss();
  });
  const servers = [{ id: 1, name: '主服' }, { id: 2, name: '备服' }];
  const users = ['admin', '甲&乙', '乙', '丙', '丁'].map((username, id) => ({
    id, username, is_admin: id === 0, is_disabled: id === 3, server_id: id === 4 ? 2 : 1, server_name: id === 4 ? '备服' : '主服',
  }));
  const fields = [...data.fields, { name: 'registration_enabled', kind: 'bool', value: true },
    { name: 'moviepilot_password', kind: 'secret', value: '', configured: true }, { name: 'notify_proxy_url', kind: 'str', value: '' }];
  const ok = data => ({ json: { ok: true, data } });
  const nav = path => page.locator(`aside a[href="${path}"]`).click();
  const api = path => url => url.pathname === `/api/v1/${path}`;
  await page.route('**/*', serve);
  await page.route(api('users'), route => {
    const params = new URL(route.request().url()).searchParams;
    return route.fulfill(ok({ servers, users: users.filter(u => u.username.includes(params.get('q') || '')
      && (!params.has('server_id') || u.server_id === Number(params.get('server_id')))) }));
  });
  await page.route(api('settings'), route => {
    const req = route.request();
    if (req.method() === 'PATCH') patches.push(req.postDataJSON());
    const values = Object.assign({}, ...patches);
    return route.fulfill(ok({ registration_servers: servers, registration_server_id: values.registration_server_id || 1,
      fields: fields.map(row => ({ ...row, value: values[row.name] ?? row.value })) }));
  });
  page.on('request', req => {
    if (api('users/batch')(new URL(req.url()))) batches.push(req.postDataJSON());
  });
  try {
    await page.goto('https://admin.test/users');
    const search = page.getByLabel('搜索用户名');
    const server = page.getByLabel('筛选服务器');
    const status = page.getByLabel('筛选用户状态');
    const all = page.getByLabel('全选普通用户');
    const selected = page.locator('.user-pick input:checked');
    await search.fill('甲&乙');
    await search.press('Enter');
    await page.getByText('1 个用户', { exact: true }).waitFor();
    await search.fill('');
    await server.selectOption('1');
    await page.getByText('4 个用户', { exact: true }).waitFor();
    await status.selectOption('enabled');
    await all.check();
    assert.equal(await selected.count(), 2);
    await page.reload();
    await all.waitFor();
    assert.deepEqual([await server.inputValue(), await status.inputValue(), await selected.count()], ['1', 'enabled', 0]);
    await all.check();
    await status.selectOption('all');
    assert.equal(await selected.count(), 0);
    await all.check();
    assert.equal(await selected.count(), 3);
    assert.ok(await page.locator('.user-list').evaluate(el => el.scrollWidth <= el.clientWidth));
    const actions = page.locator('.batch-actions');
    const disable = actions.getByRole('button', { name: '停用账号', exact: true });
    await page.context().setOffline(true);
    await actions.locator('button:disabled').first().waitFor();
    assert.equal(await actions.locator('button:disabled').count(), 4);
    assert.ok(await all.isDisabled());
    await page.context().setOffline(false);
    await actions.locator('button:enabled').first().waitFor();
    assert.equal(await selected.count(), 3);
    await disable.click();
    assert.equal(batches.length, 0);
    accept = true;
    const release = await holdRoute(page, '/api/v1/users/batch');
    await disable.click();
    await page.getByText('处理中…').waitFor();
    assert.ok(await disable.isDisabled());
    await release(ok({ results: [{ id: 2, ok: false, message: '操作失败' }, { id: 1, ok: true }] }));
    await page.getByText(/丙.*结果未知/).waitFor();
    await page.locator('.batch-actions button:enabled').first().waitFor();
    assert.match(await page.locator('.batch-report').textContent(), /成功 1 \/ 3.*乙.*操作失败/);
    assert.equal(await page.getByText('操作已完成。').count(), 0);
    assert.equal(await selected.count(), 2);
    await page.route(api('users/batch'), route => route.fulfill(ok({ results: [2, 3].map(id => ({ id, ok: true })) })));
    await page.getByRole('button', { name: '允许播放', exact: true }).click();
    await page.getByText('允许播放：成功 2 / 2').waitFor();
    assert.equal(await selected.count(), 0);
    assert.deepEqual(batches, [{ action: 'disable', user_ids: [1, 2, 3], csrf_token: 'mock' },
      { action: 'playback_enable', user_ids: [2, 3], csrf_token: 'mock' }]);
    await page.setViewportSize({ width: 1440, height: 800 });
    await nav('/requests');
    await page.getByRole('button', { name: '已忽略' }).click();
    await page.locator('.request-filter-row button[aria-pressed=true]').filter({ hasText: '已忽略' }).waitFor();
    await nav('/logs');
    await page.locator('.vue-section-heading select').selectOption('warning');
    await page.locator('.vue-section-heading select').waitFor();
    for (const [path, key, value] of [['requests', 'state', 'rejected'], ['logs', 'level', 'warning']]) {
      const request = page.waitForRequest(req => api(path)(new URL(req.url())));
      await page.goto(`https://admin.test/${path}`);
      assert.equal(new URL((await request).url()).searchParams.get(key), value);
    }
    await nav('/settings');
    const draft = page.locator('.settings-draft');
    const input = page.locator('.settings-grid input[type=text]').first();
    const tab = name => page.getByRole('tab', { name }).click();
    const save = page.getByRole('button', { name: '保存设置' });
    const proxy = page.locator('.notification-shared-card input');
    const guard = () => page.evaluate(() => !dispatchEvent(new Event('beforeunload', { cancelable: true })));
    await input.fill('初稿');
    assert.ok(await guard());
    await input.fill('');
    assert.ok(!await guard());
    await page.locator('.registration-target-field select').selectOption('2');
    await draft.waitFor();
    await input.fill('常规草稿');
    await tab('通知');
    await proxy.fill('通知草稿');
    await nav('/users');
    await all.waitFor();
    accept = false;
    await page.getByRole('button', { name: '退出登录' }).click();
    assert.equal(dialogs.length, 4);
    await nav('/settings');
    assert.equal(await proxy.inputValue(), '通知草稿');
    await tab('常规设置');
    await save.click();
    await page.getByText('未保存：通知', { exact: true }).waitFor();
    assert.equal(patches[0].registration_server_id, 2);
    assert.ok(!('moviepilot_password' in patches[0]) && !('notify_proxy_url' in patches[0]));
    await tab('通知');
    assert.equal(await proxy.inputValue(), '通知草稿');
    await save.click();
    await draft.waitFor({ state: 'detached' });
    assert.ok(!await guard());
    await page.locator('.admin-header .actions button').first().click();
    await page.getByText(/刷新 \(/).first().waitFor();
    assert.equal(dialogs.length, 4);
    assert.deepEqual(errors, []);
    console.log('管理端：筛选记忆、批量选择与部分失败、跨页草稿、分类保存及离开提醒通过');
  } finally { await page.close(); }
}

async function checkTouch(browser, scope) {
  const admin = scope === 'admin';
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true,
    serviceWorkers: 'block', reducedMotion: 'reduce' });
  page.setDefaultTimeout(5000);
  const errors = [], writes = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('request', req => { if (req.method() !== 'GET') writes.push(req.url()); });
  const item = { tmdb_id: 9, media_type: 'movie', title: '触屏样例', overview: '详情简介' };
  const session = await page.context().newCDPSession(page);
  const settle = () => page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
  const keyboard = async (height, offsetTop = 0) => {
    await page.evaluate(({ height, offsetTop }) => {
      const view = window.visualViewport;
      for (const [key, value] of Object.entries({ height, offsetTop })) {
        if (height) Object.defineProperty(view, key, { configurable: true, value });
        else delete view[key];
      }
      view.dispatchEvent(new Event('resize'));
    }, { height, offsetTop });
    await settle();
  };
  const reachable = async locator => {
    const result = await locator.evaluate(el => {
      const { left, top, right, bottom, width, height } = el.getBoundingClientRect();
      const view = window.visualViewport;
      return { left, top, right, bottom, height, visible: top >= view.offsetTop && bottom <= view.offsetTop + view.height
        && left >= 0 && right <= view.width && el.contains(document.elementFromPoint(left + width / 2, top + height / 2)) };
    });
    assert.ok(result.visible, `${scope} ${locator}: ${JSON.stringify(result)}`);
    return result;
  };
  try {
    await page.route('**/*', serve);
    await page.route('**/api/v1/**', route => {
      const path = new URL(route.request().url()).pathname;
      const payload = path.endsWith('/users') ? { ...data, users: [{ id: 1, username: '示例', server_name: '主服' }] }
        : path.endsWith('/search') ? { results: [item] } : path.endsWith('/movie/9') ? item : data;
      return route.fulfill({ json: { ok: true, data: payload } });
    });
    await page.goto(admin ? 'https://admin.test/users' : 'https://portal.test/requests');
    const search = admin ? page.getByLabel('搜索用户名') : page.getByRole('searchbox', { name: '名称' });
    await search.tap();
    await keyboard(390, 24);
    await reachable(search);
    assert.ok(!await page.locator('.apex-mobile-dock').isVisible());
    await keyboard(0);
    assert.ok(await page.locator('.apex-mobile-dock').isVisible());
    if (admin) {
      const pick = page.locator('.user-pick');
      const box = await pick.boundingBox();
      assert.ok(box.width >= 44 && box.height >= 44);
      await pick.tap({ position: { x: 5, y: 5 } });
      assert.ok(await pick.locator('input').isChecked());
      assert.equal(await page.locator('.user-detail-dialog').count(), 0);
      await page.locator('.user-card-title').first().tap();
    } else {
      await search.fill(item.title);
      await page.getByRole('button', { name: '搜索', exact: true }).tap();
      await page.getByRole('button', { name: item.title, exact: false }).first().tap();
      await page.getByText(item.overview).waitFor();
    }
    const panel = page.locator(admin ? '.user-detail-dialog .apex-dialog-panel' : '.mp-detail-modal');
    const close = panel.locator(admin ? '.apex-dialog-header .icon-button' : '.mp-icon-btn');
    const input = panel.locator(admin ? 'textarea' : '.mp-note input');
    const target = await reachable(close);
    assert.ok(target.right - target.left >= 44 && target.height >= 44);
    await input.tap();
    await input.fill('旋转后仍保留');
    assert.ok(await input.evaluate(el => parseFloat(getComputedStyle(el).fontSize) >= 16));
    for (const [width, height, available, side] of [[390, 844, 398, 0], [844, 390, 178, 47], [820, 1180, 640, 0]]) {
      await page.setViewportSize({ width, height });
      await session.send('Emulation.setSafeAreaInsetsOverride', { insets: { top: side ? 0 : 32, bottom: 21, left: side, right: side } });
      await settle();
      await keyboard(available, 12);
      const box = await panel.boundingBox();
      assert.ok(box.x >= side && box.x + box.width <= width - side && box.y >= 12 && box.y + box.height <= available + 12, JSON.stringify(box));
      assert.ok(await panel.evaluate(el => el.clientWidth >= el.scrollWidth));
      await reachable(input);
      if (!admin) await reachable(panel.locator('.mp-action-btn'));
      assert.equal(await input.inputValue(), '旋转后仍保留');
      await keyboard(0);
      await reachable(input);
    }
    await panel.evaluate(el => { el.scrollTop = 0; });
    await close.tap();
    await panel.waitFor({ state: 'detached' });
    assert.deepEqual(errors, []);
    assert.deepEqual(writes, []);
    console.log(`${scope}: 触屏、手机旋转、平板、安全区和模拟键盘收放通过`);
  } finally { await page.close(); }
}

const browser = await chromium.launch(process.env.CHROME_PATH
  ? { executablePath: process.env.CHROME_PATH } : { channel: 'chrome' });
try {
  for (const scope of ['admin', 'portal']) await checkTouch(browser, scope);
  await checkAdmin(browser);
  await checkPerformance(browser);
  for (const width of [320, 390, 820, 1440]) await checkViewport(browser, width);
  await checkLoading(browser, serve, data);
  await checkMediaDetail(browser);
} finally {
  await browser.close();
}
