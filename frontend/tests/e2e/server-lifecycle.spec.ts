import { expect, test } from '@playwright/test';

test('test servers refuse unauthenticated shutdown and remain available', async ({ request }) => {
  for (const port of [5173, 8766]) {
    const base = `http://127.0.0.1:${port}`;
    expect((await request.post(`${base}/__e2e_shutdown`, { headers: { 'X-TG-Radar-Test-Token': 'wrong' } })).status()).toBe(403);
    expect((await request.get(base)).ok()).toBe(true);
  }
});
