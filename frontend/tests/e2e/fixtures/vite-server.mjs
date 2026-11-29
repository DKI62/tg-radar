// Test-only Vite instance with an authenticated, loopback-only shutdown hook.
import { createServer } from 'vite';
import process from 'node:process';
import { setImmediate } from 'node:timers';

const token = process.env.TG_RADAR_E2E_SHUTDOWN_TOKEN;
if (!token) throw new Error('Missing test shutdown token');
const server = await createServer({
  server: { host: '127.0.0.1', port: 5173, strictPort: true },
  plugins: [{
    name: 'tg-radar-e2e-shutdown',
    configureServer(vite) {
      vite.middlewares.use('/__e2e_shutdown', (request, response) => {
        if (request.method !== 'POST' || request.headers['x-tg-radar-test-token'] !== token) {
          response.writeHead(403).end();
          return;
        }
        response.writeHead(200, { 'X-TG-Radar-Test-Server': '1' }).end();
        setImmediate(() => void vite.close());
      });
    },
  }],
});
await server.listen();
