import test from 'node:test';
import assert from 'node:assert';
import http from 'http';
import { spawn } from 'child_process';
import path from 'path';
import { fileURLToPath } from 'url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PROJECT_ROOT = path.resolve(__dirname, '../../../');

const TEST_PORT = 3105;
const BASE_URL = `http://localhost:${TEST_PORT}`;

let serverProcess = null;

const TEST_ADMIN_EMAIL = 'admin@skycadastral.in';
const TEST_ADMIN_PASSWORD = 'ProductionGradeSecretPass_2026_Secure!';

test.before(async () => {
  serverProcess = spawn('node', ['index.js'], {
    cwd: PROJECT_ROOT,
    env: {
      ...process.env,
      PORT: String(TEST_PORT),
      JWT_SECRET: 'test_jwt_secret_login_security_suite',
      ADMIN_EMAIL: TEST_ADMIN_EMAIL,
      ADMIN_PASSWORD: TEST_ADMIN_PASSWORD
    },
    stdio: 'ignore'
  });

  // Wait for server online
  let ready = false;
  for (let i = 0; i < 30; i++) {
    await new Promise((r) => setTimeout(r, 300));
    try {
      const res = await fetch(`${BASE_URL}/api/health`);
      if (res.ok) {
        ready = true;
        break;
      }
    } catch (_) {}
  }
  assert.ok(ready, `Server failed to start on port ${TEST_PORT}`);
});

test.after(() => {
  if (serverProcess) {
    serverProcess.kill();
  }
});

// -----------------------------------------------------------------------------
// 1. Correct configured credentials
// -----------------------------------------------------------------------------
test('Login Security 1: Correct configured credentials succeed with signed token & HttpOnly cookie', async () => {
  const res = await fetch(`${BASE_URL}/api/auth/login`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'x-forwarded-for': '10.10.1.1'
    },
    body: JSON.stringify({ email: TEST_ADMIN_EMAIL, password: TEST_ADMIN_PASSWORD })
  });

  assert.strictEqual(res.status, 200);
  const data = await res.json();
  assert.strictEqual(data.success, true);
  assert.ok(data.token, 'Must return signed JWT token');
  assert.strictEqual(data.user.role, 'Lead Land Surveyor & Valuer');

  // Verify Set-Cookie header contains admin_session with HttpOnly and SameSite=Strict
  const setCookie = res.headers.get('set-cookie');
  assert.ok(setCookie, 'Must set session cookie');
  assert.ok(setCookie.includes('admin_session='), 'Cookie name must be admin_session');
  assert.ok(setCookie.toLowerCase().includes('httponly'), 'Cookie must be HttpOnly');
  assert.ok(setCookie.toLowerCase().includes('samesite=strict'), 'Cookie must be SameSite=Strict');
});

// -----------------------------------------------------------------------------
// 2. Incorrect credentials
// -----------------------------------------------------------------------------
test('Login Security 2: Incorrect password returns 401 Unauthorized', async () => {
  const res = await fetch(`${BASE_URL}/api/auth/login`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'x-forwarded-for': '10.10.2.1'
    },
    body: JSON.stringify({ email: TEST_ADMIN_EMAIL, password: 'wrong_password_999' })
  });

  assert.strictEqual(res.status, 401);
  const data = await res.json();
  assert.strictEqual(data.success, false);
  assert.strictEqual(data.error, 'Invalid email or password');
});

test('Login Security 2b: Incorrect email returns 401 Unauthorized', async () => {
  const res = await fetch(`${BASE_URL}/api/auth/login`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'x-forwarded-for': '10.10.2.2'
    },
    body: JSON.stringify({ email: 'wrong_email@other.com', password: TEST_ADMIN_PASSWORD })
  });

  assert.strictEqual(res.status, 401);
  const data = await res.json();
  assert.strictEqual(data.success, false);
  assert.strictEqual(data.error, 'Invalid email or password');
});

// -----------------------------------------------------------------------------
// 3. Missing admin credentials in environment (Fail-closed)
// -----------------------------------------------------------------------------
test('Login Security 3: Missing admin credentials fails closed with 500', async () => {
  const misconfiguredPort = 3106;
  const misconfiguredProc = spawn('node', ['index.js'], {
    cwd: PROJECT_ROOT,
    env: {
      ...process.env,
      PORT: String(misconfiguredPort),
      JWT_SECRET: 'test_jwt_secret',
      ADMIN_EMAIL: 'admin@skycadastral.in',
      ADMIN_PASSWORD: '' // Missing password
    },
    stdio: 'ignore'
  });

  try {
    let ready = false;
    for (let i = 0; i < 25; i++) {
      await new Promise((r) => setTimeout(r, 200));
      try {
        const h = await fetch(`http://localhost:${misconfiguredPort}/api/health`);
        if (h.ok) { ready = true; break; }
      } catch (_) {}
    }
    assert.ok(ready, 'Misconfigured server should boot');

    const res = await fetch(`http://localhost:${misconfiguredPort}/api/auth/login`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'x-forwarded-for': '10.10.3.1'
      },
      body: JSON.stringify({ email: 'admin@skycadastral.in', password: 'any_password' })
    });

    assert.strictEqual(res.status, 500, 'Must fail closed with HTTP 500');
    const data = await res.json();
    assert.strictEqual(data.success, false);
    assert.ok(data.error.includes('Server authentication misconfigured'), 'Must report configuration error');
  } finally {
    misconfiguredProc.kill();
  }
});

// -----------------------------------------------------------------------------
// 4. Empty credentials
// -----------------------------------------------------------------------------
test('Login Security 4: Empty email and password return 401/400 rejected', async () => {
  const cases = [
    { email: '', password: '' },
    { email: '   ', password: '   ' },
    { email: TEST_ADMIN_EMAIL, password: '' },
    { email: '', password: TEST_ADMIN_PASSWORD },
    {}
  ];

  let ipIdx = 1;
  for (const c of cases) {
    const res = await fetch(`${BASE_URL}/api/auth/login`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'x-forwarded-for': `10.10.4.${ipIdx++}`
      },
      body: JSON.stringify(c)
    });

    assert.ok(res.status === 401 || res.status === 400, `Empty credentials must be rejected with 401 or 400, got ${res.status}`);
    const data = await res.json();
    assert.strictEqual(data.success, false);
  }
});

// -----------------------------------------------------------------------------
// 5. Default/demo credentials (rejected)
// -----------------------------------------------------------------------------
test('Login Security 5: Legacy demo credentials (admin / admin123) are strictly rejected', async () => {
  const res = await fetch(`${BASE_URL}/api/auth/login`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'x-forwarded-for': '10.10.5.1'
    },
    body: JSON.stringify({ email: 'admin', password: 'admin123' })
  });

  assert.strictEqual(res.status, 401, 'Default demo credentials must never succeed');
  const data = await res.json();
  assert.strictEqual(data.success, false);
  assert.strictEqual(data.error, 'Invalid email or password');
});

test('Login Security 5b: Legacy demo credentials (admin@skycadastral.in / admin123) rejected', async () => {
  const res = await fetch(`${BASE_URL}/api/auth/login`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'x-forwarded-for': '10.10.5.2'
    },
    body: JSON.stringify({ email: 'admin@skycadastral.in', password: 'admin123' })
  });

  assert.strictEqual(res.status, 401, 'admin123 must be rejected when not configured');
  const data = await res.json();
  assert.strictEqual(data.success, false);
});

// -----------------------------------------------------------------------------
// 6. Normal user attempting admin login
// -----------------------------------------------------------------------------
test('Login Security 6: Normal client user credentials rejected on admin login endpoint', async () => {
  const res = await fetch(`${BASE_URL}/api/auth/login`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'x-forwarded-for': '10.10.6.1'
    },
    body: JSON.stringify({ email: 'client.user@gmail.com', password: 'ClientPassword2026!' })
  });

  assert.strictEqual(res.status, 401);
  const data = await res.json();
  assert.strictEqual(data.success, false);
});

// -----------------------------------------------------------------------------
// 7. Brute-force protection / Rate limiting
// -----------------------------------------------------------------------------
test('Login Security 7: Rapid repeated failed attempts trigger HTTP 429 Too Many Requests', async () => {
  const bruteForceIp = '198.51.100.42';

  let lastStatus = 0;
  let lastData = null;

  // Execute 6 consecutive failed attempts with simulated IP header
  for (let i = 0; i < 6; i++) {
    const res = await fetch(`${BASE_URL}/api/auth/login`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'x-forwarded-for': bruteForceIp
      },
      body: JSON.stringify({ email: TEST_ADMIN_EMAIL, password: `bad_guess_${i}` })
    });
    lastStatus = res.status;
    lastData = await res.json();
  }

  // 6th attempt must be blocked by rate limiter with 429
  assert.strictEqual(lastStatus, 429, 'Excessive failed attempts must trigger HTTP 429');
  assert.strictEqual(lastData.success, false);
  assert.ok(lastData.error.includes('Too many failed login attempts'), 'Must report lockout message');
});
