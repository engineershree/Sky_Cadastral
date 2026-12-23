import test, { before, after } from 'node:test';
import assert from 'node:assert';
import path from 'path';
import { spawn } from 'child_process';
import { fileURLToPath } from 'url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PROJECT_ROOT = path.resolve(__dirname, '../../../');

const TEST_PORT = 5095;
const BASE_URL = `http://127.0.0.1:${TEST_PORT}`;
const ADMIN_EMAIL = 'admin@skycadastral.in';
const ADMIN_PASSWORD = 'TestSecurityPassword!2026';
const JWT_SECRET = 'test-security-jwt-secret-12345';

let serverProcess = null;
let adminToken = '';

before(async () => {
  serverProcess = spawn('node', ['index.js'], {
    cwd: PROJECT_ROOT,
    env: {
      ...process.env,
      PORT: String(TEST_PORT),
      DATABASE_URL: '',
      JWT_SECRET,
      ADMIN_API_KEY: 'test-security-api-key-12345',
      ADMIN_EMAIL,
      ADMIN_PASSWORD
    },
    stdio: 'ignore'
  });

  let ready = false;
  for (let i = 0; i < 25; i++) {
    await new Promise((r) => setTimeout(r, 400));
    try {
      const res = await fetch(`${BASE_URL}/api/health`);
      if (res.ok) {
        ready = true;
        break;
      }
    } catch (_) {}
  }
  assert.ok(ready, `Server failed to start on port ${TEST_PORT}`);

  const loginRes = await fetch(`${BASE_URL}/api/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email: ADMIN_EMAIL, password: ADMIN_PASSWORD })
  });
  const loginData = await loginRes.json();
  adminToken = loginData.token || '';
  assert.ok(adminToken, 'Expected valid admin JWT from login');
});

after(() => {
  if (serverProcess && !serverProcess.killed) {
    serverProcess.kill('SIGTERM');
  }
});

test('Functional: GET / and HEAD / return 200 without 404 on backend-only deploy', async () => {
  const getRes = await fetch(`${BASE_URL}/`);
  assert.strictEqual(getRes.status, 200);
  const headRes = await fetch(`${BASE_URL}/`, { method: 'HEAD' });
  assert.strictEqual(headRes.status, 200);
});

test('Functional: GET /api/layouts/:id returns 404 for nonexistent layout', async () => {
  const res = await fetch(`${BASE_URL}/api/layouts/NONEXISTENT_LAYOUT_999`);
  assert.strictEqual(res.status, 404);
});

test('Security: Admin and financial endpoints reject unauthenticated requests with 401', async () => {
  const protectedRoutes = [
    ['GET', '/api/notifications'],
    ['POST', '/api/layouts/upload'],
    ['GET', '/api/bookings'],
    ['PUT', '/api/bookings/BK-1/mark-sold'],
    ['PUT', '/api/bookings/BK-1/cancel'],
    ['GET', '/api/revenue'],
    ['POST', '/api/revenue'],
    ['GET', '/api/expenses'],
    ['POST', '/api/expenses'],
    ['GET', '/api/diary'],
    ['GET', '/api/diary/2026-01-01'],
    ['PUT', '/api/diary/2026-01-01'],
    ['POST', '/api/diary/2026-01-01/tasks'],
    ['GET', '/api/settings'],
    ['POST', '/api/settings'],
    ['GET', '/api/dashboard/stats'],
    ['GET', '/api/audit-logs']
  ];

  for (const [method, route] of protectedRoutes) {
    const res = await fetch(`${BASE_URL}${route}`, {
      method,
      headers: { 'Content-Type': 'application/json' },
      body: method === 'GET' ? undefined : JSON.stringify({})
    });
    assert.strictEqual(res.status, 401, `Expected 401 for unauthenticated ${method} ${route}, got ${res.status}`);
  }
});

test('Security: Authenticated admin can access /api/notifications', async () => {
  const res = await fetch(`${BASE_URL}/api/notifications`, {
    headers: { Authorization: `Bearer ${adminToken}` }
  });
  assert.strictEqual(res.status, 200);
});

test('Security: CORS blocks untrusted origins and security headers are present', async () => {
  const evilRes = await fetch(`${BASE_URL}/api/health`, {
    headers: { Origin: 'https://evil-attacker.example.com' }
  });
  assert.strictEqual(evilRes.status, 200);
  assert.strictEqual(evilRes.headers.get('access-control-allow-origin'), null);
  assert.strictEqual(evilRes.headers.get('x-powered-by'), null);
  assert.strictEqual(evilRes.headers.get('x-content-type-options'), 'nosniff');
  assert.strictEqual(evilRes.headers.get('x-frame-options'), 'SAMEORIGIN');

  const localRes = await fetch(`${BASE_URL}/api/health`, {
    headers: { Origin: 'http://localhost:5173' }
  });
  assert.strictEqual(localRes.headers.get('access-control-allow-origin'), 'http://localhost:5173');
});
