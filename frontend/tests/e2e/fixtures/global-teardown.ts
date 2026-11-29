import { setTimeout as delay } from 'node:timers/promises';

export default async function globalTeardown() {
  const token = process.env.TG_RADAR_E2E_SHUTDOWN_TOKEN;
  if (!token) throw new Error('Missing test shutdown token');
  for (const port of [8766, 5173]) {
    const base = `http://127.0.0.1:${port}`;
    const response = await fetch(`${base}/__e2e_shutdown`, {
      method: 'POST', headers: { 'X-TG-Radar-Test-Token': token },
      signal: AbortSignal.timeout(5000),
    });
    // A pre-existing Vite server is not owned by this run and has no test hook.
    if (port === 5173 && (!response.ok || response.headers.get('X-TG-Radar-Test-Server') !== '1')) continue;
    if (!response.ok) throw new Error(`Test server ${port} refused shutdown: ${response.status}`);
    let stopped = false;
    for (let attempt = 0; attempt < 100; attempt++) {
      try { await fetch(base, { signal: AbortSignal.timeout(500) }); }
      catch { stopped = true; break; }
      await delay(100);
    }
    if (!stopped) throw new Error(`Test server ${port} did not shut down`);
  }
}
