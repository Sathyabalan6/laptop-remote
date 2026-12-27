const { test, expect } = require('@playwright/test');
const { readFile } = require('node:fs/promises');
const path = require('node:path');

const STATIC = path.resolve(__dirname, '../../src/laptop_remote/static');
const ORIGIN = 'http://laptop-remote.test';
const MIME = { '.html': 'text/html', '.js': 'application/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.webmanifest': 'application/manifest+json' };
// A deterministic simulated host. No laptop input commands or external network
// requests are made by these UI tests.
const mockSocket = `
window.io = ({auth} = {}) => {
  const handlers = {};
  const socket = {
    connected: true,
    on(event, fn) {(handlers[event] ??= []).push(fn); return socket;},
    emit() {}, volatile: {emit() {}},
    timeout() {return socket;},
    emitWithAck() {return Promise.resolve({ok: true});},
    disconnect() {socket.connected = false; for (const f of handlers.disconnect || []) f();}
  };
  setTimeout(() => {
    for (const f of handlers.connect || []) f();
    for (const f of handlers.state || []) f({
      authorized: auth?.token === 'test', device_name: 'Test laptop', platform: 'Windows',
      battery: 74, overlay_available: true, screen_w: 1920, screen_h: 1080,
      audio: {volume: 52, muted: false}
    });
  }, 15);
  return socket;
};`;

async function openDeck(page, {paired = true, tab = 'mouse', width = 390, height = 844} = {}) {
  await page.setViewportSize({width, height});
  await page.addInitScript(({paired, tab}) => {
    if (paired) localStorage.setItem('session_token', 'test');
    localStorage.setItem('onboarding_seen', 'true');
    localStorage.setItem('active_tab', tab);
  }, {paired, tab});
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.origin !== ORIGIN) return route.abort();
    if (url.pathname === '/static/socket.io.min.js') return route.fulfill({contentType: MIME['.js'], body: mockSocket});
    if (url.pathname === '/pair') return route.fulfill({status: 400, json: {error: 'Invalid pairing PIN'}});
    if (url.pathname === '/devices') return route.fulfill({json: {devices: []}});
    let file;
    if (url.pathname === '/') file = path.join(STATIC, 'index.html');
    else if (url.pathname.startsWith('/static/')) file = path.resolve(STATIC, url.pathname.slice(8));
    if (!file || !file.startsWith(STATIC + path.sep)) return route.fulfill({status: 404, json: {}});
    try {
      return await route.fulfill({body: await readFile(file), contentType: MIME[path.extname(file)] || 'application/octet-stream'});
    } catch { return route.fulfill({status: 404, json: {}}); }
  });
  await page.goto(ORIGIN);
  if (paired) await expect(page.locator('#statusLabel')).toHaveText('Connected');
  else await expect(page.locator('#pinOverlay')).toHaveClass(/visible/);
}

test('invalid PIN is visible and six fields fit a narrow phone', async ({page}) => {
  await openDeck(page, {paired: false, width: 320, height: 568});
  const card = await page.locator('#pinOverlay > div').boundingBox();
  const boxes = await page.locator('.pin-boxes').boundingBox();
  expect(boxes.x).toBeGreaterThanOrEqual(card.x);
  expect(boxes.x + boxes.width).toBeLessThanOrEqual(card.x + card.width + 1);
  await page.locator('#pinInputHidden').fill('000000');
  await expect(page.locator('#pinError')).toBeVisible();
  await expect(page.locator('#pinError')).toHaveText('Invalid pairing PIN');
});

test('successful pairing reveals the app and releases background inert state', async ({page}) => {
  await openDeck(page, {paired: false});
  await page.route('**/pair', route => route.fulfill({json: {token: 'test'}}));
  await page.locator('#pinInputHidden').fill('123456');
  await expect(page.locator('#statusLabel')).toHaveText('Connected');
  await expect(page.locator('#pinOverlay')).toBeHidden();
  await expect(page.locator('main')).not.toHaveAttribute('inert', '');
  await expect(page.locator('#tab-btn-mouse')).toBeVisible();
});

test('saved tab is restored and keyboard navigation updates the selected panel', async ({page}) => {
  await openDeck(page, {tab: 'media'});
  await expect(page.locator('#tab-media')).toBeVisible();
  await expect(page.locator('#tab-btn-media')).toHaveAttribute('aria-selected', 'true');
  await page.locator('#tab-btn-media').focus();
  await page.keyboard.press('ArrowRight');
  await expect(page.locator('#tab-remote')).toBeVisible();
  await expect(page.locator('#tab-btn-remote')).toBeFocused();
});

test('modals keep hidden controls inert and restore trigger focus', async ({page}) => {
  await openDeck(page);
  await expect(page.locator('#helpModal')).toHaveAttribute('inert', '');
  await page.locator('#btnHeaderSettings').click();
  await expect(page.locator('#settingsModal')).toHaveClass(/active/);
  await expect(page.locator('#helpModal')).toHaveAttribute('inert', '');
  await expect(page.locator('main')).toHaveAttribute('inert', '');
  await page.keyboard.press('Escape');
  await expect(page.locator('#settingsModal')).toHaveAttribute('inert', '');
  await expect(page.locator('#btnHeaderSettings')).toBeFocused();
});

test('expanded trackpad and optional laser pad can be toggled', async ({page}) => {
  await openDeck(page);
  await expect(page.locator('#quickMediaDeck')).toHaveClass(/collapsed/);
  await page.locator('#btnExpandTrackpad').click();
  await expect(page.locator('nav')).toBeHidden();
  await page.keyboard.press('Escape');
  await expect(page.locator('nav')).toBeVisible();
  await page.locator('#tab-btn-present').click();
  await expect(page.locator('#presentPad')).toBeVisible();
  await page.locator('#btnToggleLaserPad').click();
  await expect(page.locator('#presentPad')).toBeHidden();
  await expect(page.locator('#btnNextSlide')).toBeVisible();
  await page.locator('#btnToggleLaserPad').click();
  await expect(page.locator('#presentPad')).toBeVisible();
});

test('media controls have truthful labels and disable unsupported preset shortcuts', async ({page}) => {
  await openDeck(page, {tab: 'media'});
  await expect(page.locator('#tab-media [aria-label="Play or pause"]')).toBeVisible();
  await expect(page.locator('#mediaShortcutGrid [data-action="audio_track_cycle"]')).toBeDisabled();
  await page.locator('#preset-btn-vlc').click();
  await expect(page.locator('#mediaShortcutGrid [data-action="audio_track_cycle"]')).toBeEnabled();
  await expect(page.locator('#mediaShortcutGrid [data-action="skip_intro"]')).toBeDisabled();
  await expect(page.locator('#tab-media [data-action="speed_up"]')).toHaveCount(1);
});

for (const [width, height] of [[320, 568], [360, 640], [390, 844], [844, 390], [1280, 800]]) {
  test(`all four modes fit horizontally and navigation does not cover content at ${width}×${height}`, async ({page}) => {
    await openDeck(page, {width,height});
    for (const tab of ['mouse','media','remote','present']) {
      await page.locator('#tab-btn-' + tab).click();
      await expect(page.locator('#tab-' + tab)).toBeVisible();
      const result = await page.evaluate(() => {
        const main = document.querySelector('main');
        const nav = document.querySelector('nav');
        return {mainWidth: main.clientWidth, scrollWidth: main.scrollWidth,
                bodyWidth: document.documentElement.scrollWidth,
                viewport: innerWidth,
                mainBottom: main.getBoundingClientRect().bottom,
                navTop: nav.getBoundingClientRect().top};
      });
      expect(result.scrollWidth).toBeLessThanOrEqual(result.mainWidth + 1);
      expect(result.bodyWidth).toBeLessThanOrEqual(result.viewport + 1);
      expect(result.mainBottom).toBeLessThanOrEqual(result.navTop + 1);
    }
  });
}
