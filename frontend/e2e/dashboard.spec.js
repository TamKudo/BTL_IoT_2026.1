import { expect, test } from '@playwright/test';

const routes = ['overview', 'devices', 'history', 'events', 'report', 'labels'];
const sizes = [[1920, 1080], [1366, 768], [768, 1024], [390, 844], [320, 740]];
const base = (mode) => `http://127.0.0.1:${mode === 'mock' ? 5181 : 5182}`;

async function ready(page, route, mode) {
  const content = page.locator('#main-content');
  if (route === 'overview') await expect(content.getByText('Total Nodes', { exact: true })).toBeVisible();
  if (route === 'devices') await expect(content.getByRole('link', { name: 'Xem chi tiết node N01' })).toBeVisible();
  if (route === 'history') await expect(content.getByRole('button', { name: 'Apply Filter' })).toBeVisible();
  if (route === 'events') {
    if (mode === 'api') await content.getByRole('button', { name: 'Tất cả', exact: true }).click();
    await expect(content.locator('table.events')).toBeVisible();
  }
  if (route === 'report') {
    if (mode === 'api') await content.getByLabel('Chọn tuần').fill('2026-11-23');
    await expect(content.locator('.analytics-report')).toBeVisible();
  }
  if (route === 'labels') await expect(content.locator('.labels-table')).toBeVisible();
  await expect(content.getByRole('status').filter({ hasText: 'Đang tải' })).toHaveCount(0);
}

for (const mode of ['mock', 'api']) for (const theme of ['light', 'dark']) for (const [width, height] of sizes) {
  test(`${mode} ${theme} ${width}: all pages fit viewport and render`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await page.addInitScript((value) => localStorage.setItem('iaq-theme', value), theme);
    const errors = [];
    page.on('pageerror', (error) => errors.push(error.message));
    page.on('console', (message) => {
      if (message.type() === 'error' && !message.text().startsWith('Failed to load resource: the server responded with a status of 404')) errors.push(message.text());
    });
    for (const route of routes) {
      await page.goto(`${base(mode)}/#${route}`);
      await ready(page, route, mode);
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
      const overflow = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, width: innerWidth }));
      expect(overflow.scroll, route).toBeLessThanOrEqual(overflow.width + 1);
      for (const chart of await page.locator('svg[role="img"]').all()) {
        const box = await chart.boundingBox();
        if (box) expect(box.x + box.width, `${route} chart`).toBeLessThanOrEqual(width + 1);
      }
      if ([390, 1366].includes(width) && ['overview', 'labels'].includes(route)) {
        await page.screenshot({ path: `test-results/polish-${mode}-${theme}-${width}-${route}.png`, fullPage: true });
      }
    }
    expect(errors).toEqual([]);
    if ([390, 1366].includes(width)) await page.screenshot({ path: `test-results/polish-${mode}-${theme}-${width}.png`, fullPage: true });
  });
}

test('mobile drawer, keyboard, theme persistence and hash navigation', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`${base('mock')}/`);
  await page.getByRole('button', { name: 'Mở menu', exact: true }).click();
  await expect(page.locator('.app-workspace')).toHaveAttribute('inert', '');
  await page.getByRole('button', { name: 'Đóng menu điều hướng' }).focus();
  await page.keyboard.press('Shift+Tab');
  await expect(page.locator('.sidebar').getByRole('link', { name: 'Settings', exact: true })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('button', { name: 'Mở menu', exact: true })).toBeFocused();
  await page.getByRole('button', { name: 'Bật Dark Mode' }).click();
  await page.reload();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await page.getByRole('button', { name: 'Mở menu', exact: true }).click();
  await page.locator('.sidebar').getByRole('link', { name: 'Devices', exact: true }).click();
  await ready(page, 'devices', 'mock');
  await expect(page.locator('.app-shell')).not.toHaveClass(/mobile-open/);
  await page.getByRole('link', { name: 'Xem chi tiết node N01' }).click();
  await expect(page.getByRole('heading', { name: 'Device Detail · N01' })).toBeVisible();
  await page.goBack();
  await ready(page, 'devices', 'mock');
});

test('API labels require review, POST idempotency and PATCH revision; History uses real API', async ({ page }) => {
  await page.goto(`${base('api')}/#labels`);
  await ready(page, 'labels', 'api');
  const writes = [];
  page.on('request', (request) => { if (['POST', 'PATCH'].includes(request.method())) writes.push(request); });
  await page.getByRole('button', { name: 'Tạo label' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('Room', { exact: true }).fill('R01');
  await dialog.getByLabel('Nguồn hoạt động').selectOption('frying');
  await dialog.getByLabel('Số người').fill('0');
  await dialog.getByRole('combobox', { name: 'Quạt', exact: true }).selectOption('false');
  await dialog.getByLabel('Ghi chú').fill('Browser test label');
  await dialog.getByRole('button', { name: 'Xem lại trước khi lưu' }).click();
  expect(writes).toHaveLength(0);
  const postResponse = page.waitForResponse((r) => r.request().method() === 'POST' && r.url().endsWith('/api/v1/labels'));
  await dialog.getByRole('button', { name: 'Xác nhận lưu' }).click();
  const created = await (await postResponse).json();
  await expect(dialog).toHaveCount(0);
  expect(writes[0].headers()['idempotency-key']).toBeTruthy();
  expect(writes[0].postDataJSON().context).toMatchObject({ occupancy: 0, fan_on: false });
  const row = page.getByRole('row').filter({ hasText: created.label_id });
  await row.getByRole('button', { name: 'Chỉnh sửa' }).click();
  await dialog.getByLabel('Ghi chú').fill('Updated by browser test');
  await dialog.getByRole('button', { name: 'Xem lại trước khi lưu' }).click();
  const patchResponse = page.waitForResponse((r) => r.request().method() === 'PATCH');
  await dialog.getByRole('button', { name: 'Xác nhận lưu' }).click();
  expect((await patchResponse).status()).toBe(200);
  expect(writes[1].postDataJSON()).toEqual({ revision: created.revision, details: 'Updated by browser test' });
  await expect(page.locator('.label-toast.success')).toContainText('Đã lưu');

  await page.goto(`${base('api')}/#history`);
  await page.getByLabel('Từ (giờ Việt Nam)').fill('2026-11-26T07:59');
  await page.getByLabel('Đến (giờ Việt Nam)').fill('2026-11-26T08:02');
  await page.getByRole('button', { name: 'Apply Filter' }).click();
  await expect(page.getByRole('region', { name: 'Bảng số đo' }).locator('tbody tr')).not.toHaveCount(0);
  await expect(page.locator('svg[role="img"]').first()).toBeVisible();
});

test('API event drawer and LLM confirmation persist, weekly room reports handle missing data', async ({ page }) => {
  await page.goto(`${base('api')}/#events`);
  await ready(page, 'events', 'api');
  await page.locator('.event-id-link').first().click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByText('Prediction timeline · ML predictions & LLM review')).toBeVisible();
  await dialog.getByLabel('Câu trả lời', { exact: true }).fill('Browser test context');
  await dialog.getByRole('button', { name: 'Gửi phản hồi', exact: true }).click();
  await expect(dialog.getByText('Browser test context', { exact: false })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await page.goto(`${base('api')}/#report`);
  await ready(page, 'report', 'api');
  await page.getByRole('button', { name: 'Tải báo cáo các phòng' }).click();
  await expect(page.locator('.room-stat')).toHaveCount(2);
  await expect(page.getByText('Chưa có báo cáo phòng.')).toBeVisible();
});

test('API errors and cleanup: aborted page stops polling and retries without duplicate active reads', async ({ page }) => {
  await page.goto(`${base('api')}/#overview`);
  await expect(page.locator('.system-stat strong').first()).toHaveText('2');
  await page.locator('.sidebar').getByRole('link', { name: 'Settings', exact: true }).click();
  const nodeRequests = [];
  page.on('request', (r) => { if (r.url().includes('/api/v1/nodes')) nodeRequests.push(r.url()); });
  await page.waitForTimeout(5600);
  expect(nodeRequests).toEqual([]);
  await page.route('**/api/v1/nodes**', (route) => route.abort('failed'));
  await page.locator('.sidebar').getByRole('link', { name: 'Devices', exact: true }).click();
  await expect(page.getByText('Không kết nối được backend.', { exact: false }).first()).toBeVisible();
  await page.unroute('**/api/v1/nodes**');
  await page.locator('#main-content').getByRole('button', { name: 'Refresh', exact: true }).click();
  await ready(page, 'devices', 'api');
});
