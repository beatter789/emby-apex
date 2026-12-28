import assert from 'node:assert/strict';

export async function holdRoute(page, path, onRequest) {
  let capture;
  const intercepted = new Promise(resolve => { capture = resolve; });
  await page.route(url => url.pathname === path, route => {
    onRequest?.();
    capture(route);
  }, { times: 1 });
  return async response => {
    let timer;
    const timeout = new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error(`未收到请求：${path}`)), 5000);
    });
    try {
      const route = await Promise.race([intercepted, timeout]);
      return route.fulfill(response);
    } finally {
      clearTimeout(timer);
    }
  };
}

export async function checkLoading(browser, serve, data) {
  const page = await browser.newPage({ viewport: { width: 320, height: 740 }, serviceWorkers: 'block', reducedMotion: 'reduce' });
  page.setDefaultTimeout(5000);
  const errors = [], writes = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('request', request => {
    if (request.method() !== 'GET') writes.push(new URL(request.url()).pathname);
  });
  await page.route('**/*', serve);
  const once = (path, handler) => page.route(url => url.pathname === `/api/v1${path}`, handler, { times: 1 });
  const ok = payload => ({ json: { ok: true, data: payload } });
  const failure = { status: 503, json: { ok: false, error: '暂时无法读取' } };
  async function hold(path) {
    const release = await holdRoute(page, `/api/v1${path}`);
    return (response = ok(data)) => release(response);
  }
  const alert = page.locator('[role="alert"]:visible');
  const retry = alert.getByRole('button', { name: '重试' });
  const loading = page.locator('.apex-ui-loading:visible');
  const headerRefresh = page.locator('.portal-header:visible .actions button').first();
  const tile = page.locator('.media-tile:visible h3');
  const item = { id: 7, media_type: 'movie', tmdb_id: 123, title: '样例作品' };
  try {
    const account = await hold('/account');
    await page.goto('https://portal.test/account');
    await loading.waitFor();
    await account({ status: 503, json: { ok: false, error: '网络异常'.repeat(25) } });
    await retry.waitFor();
    assert.ok(await alert.evaluate(el => el.scrollWidth <= el.clientWidth && el.getBoundingClientRect().right <= innerWidth));
    await retry.click();
    const facts = page.locator('.vue-account-facts');
    await facts.waitFor();
    await once('/account/status', route => route.fulfill(failure));
    await headerRefresh.click();
    await alert.waitFor();
    assert.ok(await facts.isVisible() && await headerRefresh.isEnabled());
    await headerRefresh.click();
    await page.waitForFunction(() => Number(localStorage.getItem('apex-refresh-account')) > Date.now());

    await once('/account/activation', route => route.fulfill(ok({})));
    await page.goto('https://portal.test/account#activation');
    await retry.waitFor();
    assert.equal(await page.locator('.activation-quota, .activation-empty').count(), 0);
    await retry.click();
    await page.locator('.activation-quota').waitFor();
    await once('/account/redeem-codes', route => route.fulfill(failure));
    await page.getByRole('tab', { name: '兑换码激活' }).click();
    await retry.waitFor();
    assert.equal(await page.locator('.used-code-section .empty').count(), 0);
    await retry.click();
    await page.locator('.used-code-section .empty').waitFor();
    await once('/account/redeem', route => route.fulfill(ok({ account: data })));
    await once('/account/redeem-codes', route => route.fulfill(failure));
    await page.locator('.activation-form input').fill('TEST');
    await page.getByRole('button', { name: '提交兑换' }).click();
    await retry.click();
    await page.locator('.used-code-section .empty').waitFor();
    assert.deepEqual(writes, ['/api/v1/account/redeem']);

    await page.setViewportSize({ width: 1440, height: 800 });
    const nav = path => page.locator(`aside a[href="${path}"]`).click();
    const image = await hold('/account/activation-image');
    await once('/account/activation', route => route.fulfill(ok({ ...data, scan_image_url: '/api/v1/account/activation-image' })));
    const imageRequest = page.waitForRequest('**/account/activation-image');
    await nav('/account#scan');
    await imageRequest;
    await nav('/account');
    await facts.waitFor();
    await nav('/account#scan');
    await page.getByText('暂未上传扫码图片').waitFor();
    await image(failure);
    assert.equal(await alert.count(), 0);
    console.log('账户：首次加载、窄屏重试、冷却、激活额度、兑换写入次数与扫码切换通过');

    await once('/account', route => route.fulfill(ok({ ...data, csrf_token: '' })));
    const csrf = await hold('/auth/csrf');
    const list = await hold('/requests');
    await page.goto('https://portal.test/requests?tab=pending');
    await loading.waitFor();
    assert.equal(await page.getByText('还没有进行中的求片。').count(), 0);
    await list(ok({ pending: [] }));
    await retry.waitFor();
    await csrf();
    await once('/requests', route => route.fulfill(ok({ ...data, pending: [item] })));
    await retry.click();
    await tile.waitFor();
    const refresh = await hold('/requests');
    await headerRefresh.click();
    assert.ok(await tile.isVisible());
    await refresh(failure);
    await retry.waitFor();
    assert.equal(await tile.innerText(), item.title);
    await retry.click();
    await page.getByText('还没有进行中的求片。').waitFor();

    const tabs = page.locator('.vue-request-tabs button');
    await tabs.first().click();
    const input = page.locator('.search-form input[type=search]');
    const search = page.locator('.search-form button[type=submit]');
    await input.fill('作品');
    await once('/requests/search', route => route.fulfill(ok({})));
    await search.click();
    await retry.waitFor();
    assert.equal(await page.getByText('没有找到匹配作品').count(), 0);
    await once('/requests/search', route => route.fulfill(ok({ results: [item] })));
    await retry.click();
    await tile.waitFor();
    const stale = await hold('/requests/search');
    await search.click();
    assert.equal(await tile.innerText(), item.title);
    await tabs.nth(1).click();
    await stale(failure);
    await tabs.first().click();
    assert.equal(await tile.innerText(), item.title);
    assert.ok(await search.isEnabled());
    await input.fill('新关键词');
    const second = await hold('/requests/search');
    await search.click();
    await loading.waitFor();
    await nav('/account');
    await facts.waitFor();
    await second(failure);
    await nav('/requests');
    await search.click();
    await page.getByText('没有找到匹配作品').waitFor();
    await once('/requests/search', route => route.fulfill({ status: 401, json: { ok: false } }));
    await search.click();
    await alert.locator('a[href="/login"]').waitFor();
    assert.equal(await retry.count(), 0);
    console.log('求片：慢列表、异常响应、旧内容保留、搜索取消、空结果与登录失效通过');

    const users = await hold('/users');
    await page.goto('https://admin.test/users');
    await loading.waitFor();
    await users(failure);
    await retry.click();
    await page.locator('.create-user').waitFor();
    const pending = await hold('/users');
    await headerRefresh.click();
    assert.ok(await page.locator('.create-user').isVisible());
    await nav('/requests');
    await page.locator('.request-filter-row').waitFor();
    await pending();
    assert.equal(await page.evaluate(() => localStorage.getItem('apex-refresh-admin')), null);
    await once('/requests', route => route.fulfill(failure));
    await page.locator('.request-filter-row').getByText('已入库').click();
    await retry.waitFor();
    assert.equal(await page.getByText('暂无求片记录。').count(), 0);
    await retry.click();
    await page.getByText('暂无求片记录。').waitFor();
    await nav('/settings');
    const draft = page.locator('#settings-form .settings-grid input[type=text]').first();
    await draft.fill('草稿');
    let confirmations = 0;
    page.on('dialog', dialog => ++confirmations === 1 ? dialog.accept() : dialog.dismiss());
    await once('/settings', route => route.fulfill(ok({})));
    await headerRefresh.click();
    await retry.waitFor();
    assert.equal(await draft.inputValue(), '草稿');
    await retry.click();
    assert.equal(confirmations, 2);
    assert.equal(await draft.inputValue(), '草稿');
    assert.deepEqual(errors, []);
    assert.deepEqual(writes, ['/api/v1/account/redeem']);
    console.log('管理端：慢请求、失败重试、切页取消、筛选失败与设置草稿保护通过');
  } catch (error) {
    throw new Error(`${page.url()}: ${error.message}`, { cause: error });
  } finally {
    await page.close();
  }
}
