import test from 'node:test';
import assert from 'node:assert';
import { spawn } from 'child_process';
import path from 'path';
import { fileURLToPath } from 'url';
import { generateAdminToken, generateUserToken } from '../../../auth.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PROJECT_ROOT = path.resolve(__dirname, '../../../');

const TEST_PORT = 3107;
const BASE_URL = `http://localhost:${TEST_PORT}`;

let serverProcess = null;
let adminToken = '';
let userToken = '';

test.before(async () => {
  process.env.JWT_SECRET = 'test_jwt_secret_privileged_routes_suite_2026';
  process.env.ADMIN_EMAIL = 'admin@skycadastral.in';
  process.env.ADMIN_PASSWORD = 'PrivilegedAdminPass2026!';

  adminToken = generateAdminToken({ email: 'admin@skycadastral.in', role: 'admin' });
  userToken = generateUserToken({ email: 'normal.user@gmail.com' }, 'user');

  serverProcess = spawn('node', ['index.js'], {
    cwd: PROJECT_ROOT,
    env: {
      ...process.env,
      PORT: String(TEST_PORT),
      JWT_SECRET: process.env.JWT_SECRET,
      ADMIN_EMAIL: process.env.ADMIN_EMAIL,
      ADMIN_PASSWORD: process.env.ADMIN_PASSWORD
    },
    stdio: 'ignore'
  });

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
// Privileged Endpoints Matrix Test
// -----------------------------------------------------------------------------
const privilegedEndpoints = [
  { name: 'Publish Layout', method: 'POST', path: '/api/cadastral/publish-layout', body: { layoutId: 'LAYOUT-TEST-001' } },
  { name: 'Save Verified Layout', method: 'POST', path: '/api/cadastral/save-verified-layout', body: { layoutId: 'LAYOUT-TEST-001', plots: [] } },
  { name: 'Fix Overlaps', method: 'POST', path: '/api/cadastral/fix-overlaps', body: { layoutId: 'LAYOUT-TEST-001' } },
  { name: 'Direct Publish Layout', method: 'POST', path: '/api/layouts/LAYOUT-TEST-001/publish', body: {} },
  { name: 'Direct Unpublish Layout', method: 'POST', path: '/api/layouts/LAYOUT-TEST-001/unpublish', body: {} },
  { name: 'Update Plot Geometry', method: 'PUT', path: '/api/plots/PLOT-TEST-001/geometry', body: { coordinates: [[0,0],[10,0],[10,10],[0,10],[0,0]] } },
  { name: 'Verify Plot', method: 'PUT', path: '/api/plots/PLOT-TEST-001/verify', body: { verificationStatus: 'Verified' } },
  { name: 'Update Plot Details', method: 'PUT', path: '/api/plots/PLOT-TEST-001', body: { area: 1200 } },
  { name: 'Delete Plot', method: 'DELETE', path: '/api/plots/PLOT-TEST-001', body: {} },
  { name: 'Create Manual Plot', method: 'POST', path: '/api/plots', body: { plotNumber: '999', layoutId: 'LAYOUT-TEST-001' } },
  { name: 'Create Area/Project', method: 'POST', path: '/api/projects', body: { name: 'Test Area' } },
  { name: 'Update Area/Project', method: 'PUT', path: '/api/projects/AREA-TEST-001', body: { name: 'Renamed Area' } },
  { name: 'Delete Area/Project', method: 'DELETE', path: '/api/projects/AREA-TEST-001', body: {} }
];

for (const ep of privilegedEndpoints) {
  test(`Privileged Route Security: Unauthenticated ${ep.method} ${ep.path} returns 401`, async () => {
    const res = await fetch(`${BASE_URL}${ep.path}`, {
      method: ep.method,
      headers: { 'Content-Type': 'application/json' },
      body: ep.method !== 'GET' ? JSON.stringify(ep.body) : undefined
    });
    assert.strictEqual(res.status, 401, `Unauthenticated ${ep.method} ${ep.path} must return 401`);
  });

  test(`Privileged Route Security: Normal User (role: user) ${ep.method} ${ep.path} returns 401`, async () => {
    const res = await fetch(`${BASE_URL}${ep.path}`, {
      method: ep.method,
      headers: {
        'Content-Type': 'application/json',
        'Authorization': `Bearer ${userToken}`
      },
      body: ep.method !== 'GET' ? JSON.stringify(ep.body) : undefined
    });
    assert.strictEqual(res.status, 401, `Normal user ${ep.method} ${ep.path} must return 401`);
  });

  test(`Privileged Route Security: Body-spoofed override without header on ${ep.path} returns 401`, async () => {
    const spoofedBody = { ...ep.body, adminApproved: true, override: true, token: adminToken };
    const res = await fetch(`${BASE_URL}${ep.path}`, {
      method: ep.method,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(spoofedBody)
    });
    assert.strictEqual(res.status, 401, `Body override spoofing on ${ep.path} must return 401`);
  });
}

// -----------------------------------------------------------------------------
// Publishing Business Workflow & Conditional Auto-Publishing Policy
// -----------------------------------------------------------------------------
test('Publishing Workflow: Conditional autoPublish policy respects discrepancies', async () => {
  // Case A: Discrepancies present with autoPublish: true -> must remain in 'Needs Verification' / 'Draft'
  const discrepancyPayload = {
    layoutId: 'LAYOUT-DISCREPANCY-TEST',
    name: 'Discrepancy Layout',
    autoPublish: true,
    plots: [
      { id: '1', plotNumber: '1', verificationStatus: 'Verified', coordinates: [[0,0],[10,0],[10,10],[0,10],[0,0]] }
    ],
    forensicReport: {
      overlapCount: 2, // Blocking discrepancy!
      totalOverlapAreaSqft: 150
    }
  };

  const resA = await fetch(`${BASE_URL}/api/cadastral/save-verified-layout`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Authorization': `Bearer ${adminToken}`
    },
    body: JSON.stringify(discrepancyPayload)
  });

  assert.strictEqual(resA.status, 200);
  const dataA = await resA.json();
  assert.strictEqual(dataA.layout.status, 'Needs Verification', 'Layout with overlaps must NOT auto-publish');

  // Case B: Zero discrepancies with all plots verified and autoPublish: true -> Published!
  const cleanPayload = {
    layoutId: 'LAYOUT-CLEAN-TEST',
    name: 'Clean Layout',
    autoPublish: true,
    plots: [
      { id: '1', plotNumber: '1', verificationStatus: 'Verified', coordinates: [[0,0],[10,0],[10,10],[0,10],[0,0]] }
    ],
    forensicReport: {
      overlapCount: 0,
      missingPlotIdsInSource: [],
      duplicateIdsFound: [],
      geometryMismatchCount: 0
    }
  };

  const resB = await fetch(`${BASE_URL}/api/cadastral/save-verified-layout`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Authorization': `Bearer ${adminToken}`
    },
    body: JSON.stringify(cleanPayload)
  });

  assert.strictEqual(resB.status, 200);
  const dataB = await resB.json();
  assert.strictEqual(dataB.layout.status, 'Published', 'Clean layout with autoPublish must be Published');
});
