import test, { before, after } from 'node:test';
import assert from 'node:assert';
import path from 'path';
import fs from 'fs';
import { spawn } from 'child_process';
import { fileURLToPath } from 'url';
import { query } from '../../../db.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PROJECT_ROOT = path.resolve(__dirname, '../../../');

const TEST_PORT = 5095;
const BASE_URL = `http://127.0.0.1:${TEST_PORT}`;
const samplePdfPath = path.join(PROJECT_ROOT, 'sample_cadastral_layout.pdf');

let serverProcess = null;
const TEST_LAYOUT_ID = `LAYOUT-TEST-PHASE1-${Date.now()}`;
const TEST_PROJECT_ID = `AREA-TEST-PHASE1-${Date.now()}`;

before(async () => {
  serverProcess = spawn('node', ['index.js'], {
    cwd: PROJECT_ROOT,
    env: { ...process.env, PORT: String(TEST_PORT) },
    stdio: 'ignore'
  });

  // Wait for server to come online
  let ready = false;
  for (let i = 0; i < 25; i++) {
    await new Promise(r => setTimeout(r, 400));
    try {
      const res = await fetch(`${BASE_URL}/api/health`);
      if (res.ok) {
        ready = true;
        break;
      }
    } catch (_) { }
  }

  assert.ok(ready, `Server failed to start on port ${TEST_PORT}`);
});

after(async () => {
  // Clean up isolated test database records
  try {
    await query('DELETE FROM plots WHERE layout_id = $1', [TEST_LAYOUT_ID]);
    await query('DELETE FROM layouts WHERE id = $1', [TEST_LAYOUT_ID]);
    await query('DELETE FROM projects WHERE id = $1', [TEST_PROJECT_ID]);
  } catch (_) { }

  if (serverProcess && !serverProcess.killed) {
    serverProcess.kill('SIGTERM');
  }
});

test('Integration Phase 1: End-to-End Real Data PDF Pipeline (Steps A - J)', async () => {
  // --- Step A: Submit Real PDF to parse-pdf endpoint ---
  const formData = new FormData();
  const fileBytes = fs.readFileSync(samplePdfPath);
  const blob = new Blob([fileBytes], { type: 'application/pdf' });
  formData.append('pdfFile', blob, 'sample_cadastral_layout.pdf');
  formData.append('layoutName', 'Phase 1 Integration Test Layout');
  formData.append('projectId', TEST_PROJECT_ID);
  formData.append('projectName', 'Phase 1 Integration Project');

  const parseRes = await fetch(`${BASE_URL}/api/cadastral/parse-pdf`, {
    method: 'POST',
    body: formData
  });

  // --- Step B & C: Verify Actual Extraction Engine processes file & returns genuine response ---
  assert.strictEqual(parseRes.status, 200, 'POST /api/cadastral/parse-pdf must return 200');
  const parseData = await parseRes.json();
  assert.strictEqual(parseData.success, true);
  assert.ok(Array.isArray(parseData.plots));
  assert.strictEqual(parseData.plots.length, 3, 'Must extract exactly 3 plots from sample_cadastral_layout.pdf');
  assert.ok(parseData.geoJsonFeatureCollection, 'Must include GeoJSON FeatureCollection');
  assert.strictEqual(parseData.geoJsonFeatureCollection.features.length, 3);
  assert.strictEqual(parseData.forensicReport.pageCount, 1);

  // --- Step C.1: Admin Authentication ---
  const loginRes = await fetch(`${BASE_URL}/api/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      email: process.env.ADMIN_EMAIL || 'admin@skycadastral.in',
      password: process.env.ADMIN_PASSWORD || 'AdminPass_SkyCadastral_2026_Secure!'
    })
  });
  assert.strictEqual(loginRes.status, 200, 'Admin login must succeed');
  const loginData = await loginRes.json();
  const adminToken = loginData.token;
  assert.ok(adminToken, 'Admin token must be present');

  // --- Step D: Save Actual Extracted Data to PostgreSQL ---
  const saveRes = await fetch(`${BASE_URL}/api/cadastral/save-verified-layout`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Authorization': `Bearer ${adminToken}`
    },
    body: JSON.stringify({
      layoutId: TEST_LAYOUT_ID,
      projectId: TEST_PROJECT_ID,
      projectName: 'Phase 1 Integration Project',
      name: 'Phase 1 Integration Test Layout',
      plots: parseData.plots.map(p => ({
        ...p,
        verificationStatus: 'Needs Verification' // Start in unverified/draft state
      })),
      infrastructureGeometry: parseData.infrastructureGeometry,
      forensicReport: parseData.forensicReport
    })
  });

  assert.strictEqual(saveRes.status, 200, 'POST /api/cadastral/save-verified-layout must return 200');
  const saveData = await saveRes.json();
  assert.strictEqual(saveData.success, true);
  assert.strictEqual(saveData.savedPlotsCount, 3);
  assert.strictEqual(saveData.layout.status, 'Needs Verification');

  // --- Step E: Query Saved Layout via Admin Endpoint ---
  const getLayoutRes = await fetch(`${BASE_URL}/api/layouts/${TEST_LAYOUT_ID}`);
  assert.strictEqual(getLayoutRes.status, 200);
  const layoutDetail = await getLayoutRes.json();
  assert.strictEqual(layoutDetail.success, true);
  assert.strictEqual(layoutDetail.layout.id, TEST_LAYOUT_ID);
  assert.strictEqual(layoutDetail.layout.status, 'Needs Verification');

  // --- Step F: Verify Unpublished Layout is NOT exposed to public client endpoints ---
  const clientAreaBeforePub = await fetch(`${BASE_URL}/api/client/areas/${TEST_LAYOUT_ID}`);
  assert.strictEqual(clientAreaBeforePub.status, 403, 'Public client endpoint must restrict unpublished layout (403)');

  const clientPlotsBeforePub = await fetch(`${BASE_URL}/api/client/areas/${TEST_LAYOUT_ID}/plots`);
  assert.strictEqual(clientPlotsBeforePub.status, 403, 'Public client plots must restrict unpublished layout (403)');

  // --- Step G.0: Security Verification — Unauthenticated and Legacy Demo Token Rejections ---
  const unauthPubRes = await fetch(`${BASE_URL}/api/cadastral/publish-layout`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ layoutId: TEST_LAYOUT_ID, adminApproved: true, override: true })
  });
  assert.strictEqual(unauthPubRes.status, 401, 'Unauthenticated publishing must return 401');

  const legacyDemoPubRes = await fetch(`${BASE_URL}/api/cadastral/publish-layout`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Authorization': 'Bearer jwt_demo_token_sky_cadastral_2026'
    },
    body: JSON.stringify({ layoutId: TEST_LAYOUT_ID, adminApproved: true, override: true })
  });
  assert.strictEqual(legacyDemoPubRes.status, 401, 'Legacy demo token must return 401 Unauthorized');

  // --- Step G: Publish Saved Layout with Authenticated Administrator Credentials ---
  const pubRes = await fetch(`${BASE_URL}/api/cadastral/publish-layout`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Authorization': `Bearer ${adminToken}`
    },
    body: JSON.stringify({
      layoutId: TEST_LAYOUT_ID,
      adminApproved: true,
      override: true
    })
  });

  assert.strictEqual(pubRes.status, 200, 'POST /api/cadastral/publish-layout must succeed');
  const pubData = await pubRes.json();
  assert.strictEqual(pubData.success, true);
  assert.strictEqual(pubData.layout.status, 'Published');

  // --- Step H: Call Existing Client-Facing Endpoints ---
  const clientAreaRes = await fetch(`${BASE_URL}/api/client/areas/${TEST_LAYOUT_ID}`);
  assert.strictEqual(clientAreaRes.status, 200, 'Published layout must return 200 on /api/client/areas/:areaId');
  const clientAreaData = await clientAreaRes.json();
  assert.strictEqual(clientAreaData.success, true);
  assert.strictEqual(clientAreaData.area.layoutId, TEST_LAYOUT_ID);
  assert.strictEqual(clientAreaData.plots.length, 3);

  const clientPlotsRes = await fetch(`${BASE_URL}/api/client/areas/${TEST_LAYOUT_ID}/plots`);
  assert.strictEqual(clientPlotsRes.status, 200, 'Published layout must return 200 on /api/client/areas/:areaId/plots');
  const clientPlotsData = await clientPlotsRes.json();
  assert.strictEqual(clientPlotsData.success, true);
  assert.strictEqual(clientPlotsData.plots.length, 3);

  // --- Step I: Verify Returned Records Match Database Contents & Preserve GeoJSON ---
  const dbPlots = await query('SELECT * FROM plots WHERE layout_id = $1 ORDER BY plot_number ASC', [TEST_LAYOUT_ID]);
  assert.strictEqual(dbPlots.rows.length, 3, 'PostgreSQL must contain exactly 3 plots for test layout');

  clientPlotsData.plots.forEach((cp, idx) => {
    const dbp = dbPlots.rows[idx];
    assert.strictEqual(cp.plotNumber, dbp.plot_number);
    assert.strictEqual(cp.area, Number(dbp.area));
    assert.ok(Array.isArray(cp.polygonGeometry), 'polygonGeometry must be an array');
    assert.ok(Array.isArray(cp.polygonGeometry[0]), 'polygonGeometry vertices must be [x, y] tuples');
    assert.strictEqual(cp.polygonGeometry[0][0], cp.polygonGeometry[cp.polygonGeometry.length - 1][0], 'Closed ring invariant X');
    assert.strictEqual(cp.polygonGeometry[0][1], cp.polygonGeometry[cp.polygonGeometry.length - 1][1], 'Closed ring invariant Y');
  });

  // --- Step J: Verify No Dummy or Duplicate Data Appears ---
  const plotNumbers = clientPlotsData.plots.map(p => p.plotNumber);
  const uniquePlotNumbers = new Set(plotNumbers);
  assert.strictEqual(plotNumbers.length, uniquePlotNumbers.size, 'No duplicate plot numbers');
  assert.ok(!plotNumbers.some(p => p.includes('MOCK')), 'No mock plot numbers');
});
