import test, { before, after } from 'node:test';
import assert from 'node:assert';
import path from 'path';
import fs from 'fs';
import { spawn } from 'child_process';
import { fileURLToPath } from 'url';
import { query } from '../../../db.js';
import { generateUserToken } from '../../../auth.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PROJECT_ROOT = path.resolve(__dirname, '../../../');

const TEST_PORT = 5097;
const BASE_URL = `http://127.0.0.1:${TEST_PORT}`;
const referencePdfPath = path.join(PROJECT_ROOT, 'reference_77_plots.pdf');

let serverProcess = null;
const TEST_LAYOUT_ID = `LAYOUT-PHASE2-E2E-${Date.now()}`;
const TEST_PROJECT_ID = `AREA-PHASE2-E2E-${Date.now()}`;
let adminToken = '';

before(async () => {
  serverProcess = spawn('node', ['index.js'], {
    cwd: PROJECT_ROOT,
    env: {
      ...process.env,
      PORT: String(TEST_PORT),
      JWT_SECRET: process.env.JWT_SECRET || 'test_jwt_secret_phase2_e2e_suite',
      ADMIN_EMAIL: process.env.ADMIN_EMAIL || 'admin@skycadastral.in',
      ADMIN_PASSWORD: process.env.ADMIN_PASSWORD || 'Phase2_TestAdmin_SecurePass_2026!'
    },
    stdio: 'ignore'
  });

  // Wait for server to come online
  let ready = false;
  for (let i = 0; i < 30; i++) {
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
  try {
    await query('DELETE FROM plots WHERE layout_id = $1', [TEST_LAYOUT_ID]);
    await query('DELETE FROM layouts WHERE id = $1', [TEST_LAYOUT_ID]);
    await query('DELETE FROM projects WHERE id = $1', [TEST_PROJECT_ID]);
  } catch (_) { }

  if (serverProcess) {
    serverProcess.kill();
  }
});

test('Phase 2: Complete Admin-to-Client User Journey (Steps 1 to 23)', async () => {
  // -------------------------------------------------------------
  // Step 1: Login as Administrator
  // -------------------------------------------------------------
  const loginRes = await fetch(`${BASE_URL}/api/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      email: process.env.ADMIN_EMAIL || 'admin@skycadastral.in',
      password: process.env.ADMIN_PASSWORD || 'Phase2_TestAdmin_SecurePass_2026!'
    })
  });
  assert.strictEqual(loginRes.status, 200, 'Step 1: Admin login must succeed');
  const loginJson = await loginRes.json();
  assert.strictEqual(loginJson.success, true);
  adminToken = loginJson.token;
  assert.ok(adminToken, 'Step 1: Must receive valid signed admin token');

  // -------------------------------------------------------------
  // Step 2 & 3: Upload Genuine PDF and Verify Extraction Response
  // -------------------------------------------------------------
  const pdfBytes = fs.readFileSync(referencePdfPath);
  const formData = new FormData();
  formData.append('pdfFile', new Blob([pdfBytes], { type: 'application/pdf' }), 'reference_77_plots.pdf');
  formData.append('layoutName', 'Phase 2 Master Subdivision Plan');
  formData.append('projectId', TEST_PROJECT_ID);
  formData.append('projectName', 'Phase 2 Golden City Project');

  const parseRes = await fetch(`${BASE_URL}/api/cadastral/parse-pdf`, {
    method: 'POST',
    body: formData
  });
  assert.strictEqual(parseRes.status, 200, 'Step 2: Parse PDF must return 200');
  const parseJson = await parseRes.json();
  assert.strictEqual(parseJson.success, true, 'Step 3: Parse response must be success');

  // -------------------------------------------------------------
  // Step 4: Verify Feature Count (76 parcel plots + openSpaces in infrastructureGeometry)
  // -------------------------------------------------------------
  const extractedPlots = parseJson.plots;
  assert.strictEqual(extractedPlots.length, 76, 'Step 4: Exactly 76 parcel plots must be extracted');
  const parcels = extractedPlots.filter(p => p.entityType === 'PLOT');
  assert.strictEqual(parcels.length, 76, '76 parcels');
  assert.ok(parseJson.infrastructureGeometry?.openSpaces?.length >= 2, 'Open spaces separated into infrastructureGeometry.openSpaces');
  assert.ok(parseJson.infrastructureGeometry?.roads?.length >= 1, 'Roads separated into infrastructureGeometry.roads');

  // -------------------------------------------------------------
  // Step 5: Verify PostgreSQL Persistence
  // -------------------------------------------------------------
  const saveRes = await fetch(`${BASE_URL}/api/cadastral/save-verified-layout`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Authorization': `Bearer ${adminToken}`
    },
    body: JSON.stringify({
      layoutId: TEST_LAYOUT_ID,
      projectId: TEST_PROJECT_ID,
      projectName: 'Phase 2 Golden City Project',
      name: 'Phase 2 Master Subdivision Plan',
      plots: extractedPlots.map(p => ({
        ...p,
        verificationStatus: p.verificationStatus || 'Needs Verification'
      })),
      infrastructureGeometry: parseJson.infrastructureGeometry,
      forensicReport: parseJson.forensicReport
    })
  });
  assert.strictEqual(saveRes.status, 200, 'Step 5: save-verified-layout must return 200');
  const saveJson = await saveRes.json();
  assert.strictEqual(saveJson.success, true);
  assert.strictEqual(saveJson.savedPlotsCount, 76);

  // -------------------------------------------------------------
  // Step 6: Inspect Layout in Admin Panel
  // -------------------------------------------------------------
  const layoutRes = await fetch(`${BASE_URL}/api/layouts/${TEST_LAYOUT_ID}`);
  assert.strictEqual(layoutRes.status, 200, 'Step 6: Admin layout fetch must return 200');
  const layoutJson = await layoutRes.json();
  assert.strictEqual(layoutJson.layout.id, TEST_LAYOUT_ID);
  assert.strictEqual(layoutJson.layout.extracted_plots_count, 76);

  // -------------------------------------------------------------
  // Step 7: Inspect Individual Plot Details
  // -------------------------------------------------------------
  const dbPlotRes = await query('SELECT * FROM plots WHERE layout_id = $1 ORDER BY plot_number ASC LIMIT 1', [TEST_LAYOUT_ID]);
  const testPlot = dbPlotRes.rows[0];
  assert.ok(testPlot, 'Step 7: Plot must exist in DB');

  const plotDetailRes = await fetch(`${BASE_URL}/api/plots/${testPlot.id}`);
  assert.strictEqual(plotDetailRes.status, 200, 'Step 7: Plot details fetch must return 200');
  const plotDetailJson = await plotDetailRes.json();
  assert.strictEqual(plotDetailJson.id, testPlot.id);

  // -------------------------------------------------------------
  // Step 8: Edit Plot Information (Admin)
  // -------------------------------------------------------------
  const updatePlotRes = await fetch(`${BASE_URL}/api/plots/${testPlot.id}`, {
    method: 'PUT',
    headers: {
      'Content-Type': 'application/json',
      'Authorization': `Bearer ${adminToken}`
    },
    body: JSON.stringify({
      status: 'Reserved',
      pricePerSqFt: 3500,
      valuationNotes: 'Audited by Phase 2 Integration Test'
    })
  });
  assert.strictEqual(updatePlotRes.status, 200, 'Step 8: Update plot details must return 200');

  // -------------------------------------------------------------
  // Step 9: Save Changes & Modify Plot Geometry
  // -------------------------------------------------------------
  const originalGeom = typeof testPlot.polygon_geometry === 'string' ? JSON.parse(testPlot.polygon_geometry) : testPlot.polygon_geometry;
  const updatedGeom = originalGeom.map((pt) => {
    const x = Array.isArray(pt) ? pt[0] : (pt.x !== undefined ? pt.x : 0);
    const y = Array.isArray(pt) ? pt[1] : (pt.y !== undefined ? pt.y : 0);
    return [Math.round(x + 1), Math.round(y + 1)];
  });
  // Ensure closed
  if (updatedGeom[0][0] !== updatedGeom[updatedGeom.length - 1][0] || updatedGeom[0][1] !== updatedGeom[updatedGeom.length - 1][1]) {
    updatedGeom.push([updatedGeom[0][0], updatedGeom[0][1]]);
  }

  const updateGeomRes = await fetch(`${BASE_URL}/api/plots/${testPlot.id}/geometry`, {
    method: 'PUT',
    headers: {
      'Content-Type': 'application/json',
      'Authorization': `Bearer ${adminToken}`
    },
    body: JSON.stringify({
      polygonGeometry: updatedGeom,
      area: 2500,
      verifiedBy: 'Phase 2 Test Surveyor'
    })
  });
  assert.strictEqual(updateGeomRes.status, 200, 'Step 9: Update plot geometry must return 200');

  // -------------------------------------------------------------
  // Step 10 & 11: Refresh Admin Interface & Verify Changes Persisted
  // -------------------------------------------------------------
  const refreshedPlotRes = await query('SELECT * FROM plots WHERE id = $1', [testPlot.id]);
  const refreshedPlot = refreshedPlotRes.rows[0];
  assert.strictEqual(refreshedPlot.status, 'Reserved', 'Step 11: Status must persist as Reserved');
  assert.strictEqual(Number(refreshedPlot.price_per_sqft), 3500, 'Step 11: Price must persist as 3500');
  assert.strictEqual(refreshedPlot.valuation_notes, 'Audited by Phase 2 Integration Test');

  // -------------------------------------------------------------
  // Step 12: Attempt Publishing Without Authentication (Must Fail 401)
  // -------------------------------------------------------------
  const unauthPub = await fetch(`${BASE_URL}/api/cadastral/publish-layout`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ layoutId: TEST_LAYOUT_ID, override: true })
  });
  assert.strictEqual(unauthPub.status, 401, 'Step 12: Unauthenticated publishing must return 401');

  // -------------------------------------------------------------
  // Step 13: Attempt Publishing as Normal User (Must Fail 401)
  // -------------------------------------------------------------
  const normalUserToken = generateUserToken({ email: 'client@skycadastral.in' }, 'user');
  const normalUserPub = await fetch(`${BASE_URL}/api/cadastral/publish-layout`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Authorization': `Bearer ${normalUserToken}`
    },
    body: JSON.stringify({ layoutId: TEST_LAYOUT_ID, override: true })
  });
  assert.strictEqual(normalUserPub.status, 401, 'Step 13: Normal user token must be rejected with 401');

  // -------------------------------------------------------------
  // Step 14: Attempt Unauthorized Override (Must Fail 401)
  // -------------------------------------------------------------
  const overrideNoAuth = await fetch(`${BASE_URL}/api/cadastral/publish-layout`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ layoutId: TEST_LAYOUT_ID, override: true, adminApproved: true })
  });
  assert.strictEqual(overrideNoAuth.status, 401, 'Step 14: Override without admin auth must return 401');

  // -------------------------------------------------------------
  // Step 15: Publish as Authorized Administrator (Must Succeed 200)
  // -------------------------------------------------------------
  const adminPubRes = await fetch(`${BASE_URL}/api/cadastral/publish-layout`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Authorization': `Bearer ${adminToken}`
    },
    body: JSON.stringify({
      layoutId: TEST_LAYOUT_ID,
      override: true,
      adminApproved: true
    })
  });
  assert.strictEqual(adminPubRes.status, 200, 'Step 15: Authorized admin publish must return 200');
  const adminPubJson = await adminPubRes.json();
  assert.strictEqual(adminPubJson.success, true);
  assert.strictEqual(adminPubJson.layout.status, 'Published');

  // -------------------------------------------------------------
  // Step 16: Fetch Published Layouts via Client API
  // -------------------------------------------------------------
  const publishedListRes = await fetch(`${BASE_URL}/api/client/published-layouts`);
  assert.strictEqual(publishedListRes.status, 200, 'Step 16: Published layouts must return 200');
  const publishedListJson = await publishedListRes.json();
  assert.ok(publishedListJson.layouts.some(l => l.id === TEST_LAYOUT_ID), 'Published layout must appear in listing');

  // -------------------------------------------------------------
  // Step 17: Open Layout on Client Website (GET /api/client/areas/:areaId)
  // -------------------------------------------------------------
  const clientAreaRes = await fetch(`${BASE_URL}/api/client/areas/${TEST_LAYOUT_ID}`);
  assert.strictEqual(clientAreaRes.status, 200, 'Step 17: Client area fetch must return 200');
  const clientAreaJson = await clientAreaRes.json();
  assert.strictEqual(clientAreaJson.success, true);
  assert.strictEqual(clientAreaJson.area.layoutId, TEST_LAYOUT_ID);
  assert.strictEqual(clientAreaJson.area.status, 'Published');

  // -------------------------------------------------------------
  // Step 18: Verify Plot Geometry and Counts on Client API
  // -------------------------------------------------------------
  const clientPlotsRes = await fetch(`${BASE_URL}/api/client/areas/${TEST_LAYOUT_ID}/plots`);
  assert.strictEqual(clientPlotsRes.status, 200, 'Step 18: Client plots fetch must return 200');
  const clientPlotsJson = await clientPlotsRes.json();
  assert.strictEqual(clientPlotsJson.plots.length, 76, 'Step 18: All 76 parcel plots returned to client');

  // Verify closed tuple polygon geometry invariant on all client plots
  clientPlotsJson.plots.forEach((p) => {
    const coords = p.polygonGeometry;
    assert.ok(Array.isArray(coords), 'Geometry must be array');
    assert.ok(coords.length >= 4, 'Must have >= 4 points');
    const first = coords[0];
    const last = coords[coords.length - 1];
    assert.ok(Array.isArray(first) && Array.isArray(last), `Coordinates must be [x, y] tuples on plot ${p.plotNumber}`);
    assert.strictEqual(first[0], last[0], `X ring closure failed on plot ${p.plotNumber}`);
    assert.strictEqual(first[1], last[1], `Y ring closure failed on plot ${p.plotNumber}`);
  });

  // -------------------------------------------------------------
  // Step 19 & 20: Refresh Client Website & Verify Area Metrics
  // -------------------------------------------------------------
  const refreshClientArea = await fetch(`${BASE_URL}/api/client/areas/${TEST_LAYOUT_ID}`);
  const refreshedAreaJson = await refreshClientArea.json();
  assert.strictEqual(refreshedAreaJson.area.totalPlots, 76);
  const expectedGrossSiteArea = Math.round(Number(parseJson.infrastructureGeometry.siteBoundary.calculatedAreaSqm) * 100) / 100;
  assert.strictEqual(refreshedAreaJson.area.grossSiteAreaSqm, expectedGrossSiteArea, 'Gross site area envelope');
  const expectedNetPlotArea = Math.round(clientPlotsJson.plots.reduce((sum, p) => sum + (Number(p.calculatedAreaSqm) || Number(p.areaSqm) || (Number(p.area) / 10.7639) || 0), 0) * 100) / 100;
  assert.strictEqual(refreshedAreaJson.area.netPlotAreaSqm, expectedNetPlotArea, 'Net plot area sum reflects exact persisted plot modifications');
  assert.strictEqual(refreshedAreaJson.area.infrastructureAreaSqm, Math.round((expectedGrossSiteArea - expectedNetPlotArea) * 100) / 100, 'Infrastructure area reflects Gross - Net');
  assert.ok(refreshedAreaJson.area.bounds, 'Viewport bounds must be present');
  assert.ok(refreshedAreaJson.area.viewCenter, 'Viewport center must be present');

  // -------------------------------------------------------------
  // Step 21: Verify Unpublished Layout Restrictions
  // -------------------------------------------------------------
  const unpublishRes = await fetch(`${BASE_URL}/api/layouts/${TEST_LAYOUT_ID}/unpublish`, {
    method: 'POST',
    headers: { 'Authorization': `Bearer ${adminToken}` }
  });
  assert.strictEqual(unpublishRes.status, 200, 'Unpublish endpoint must return 200');

  const clientAccessUnpub = await fetch(`${BASE_URL}/api/client/areas/${TEST_LAYOUT_ID}`);
  assert.strictEqual(clientAccessUnpub.status, 403, 'Step 21: Unpublished layout access must return 403 Forbidden');

  const clientPlotsUnpub = await fetch(`${BASE_URL}/api/client/areas/${TEST_LAYOUT_ID}/plots`);
  assert.strictEqual(clientPlotsUnpub.status, 403, 'Step 21: Unpublished plot access must return 403 Forbidden');

  // Re-publish to leave clean state
  await fetch(`${BASE_URL}/api/layouts/${TEST_LAYOUT_ID}/publish`, {
    method: 'POST',
    headers: { 'Authorization': `Bearer ${adminToken}` },
    body: JSON.stringify({ override: true })
  });

  // -------------------------------------------------------------
  // Step 22: Verify Failed Upload & Failed Persistence Behavior
  // -------------------------------------------------------------
  const corruptUploadRes = await fetch(`${BASE_URL}/api/cadastral/parse-pdf`, {
    method: 'POST',
    headers: { 'Authorization': `Bearer ${adminToken}`, 'Content-Type': 'application/pdf' },
    body: 'CORRUPT_NON_PDF_STREAM_123'
  });
  assert.strictEqual(corruptUploadRes.status, 400, 'Step 22: Corrupted PDF must reject with 400');

  // -------------------------------------------------------------
  // Step 23: Verify 2D and 3D Rendering Data Conformity
  // -------------------------------------------------------------
  // Confirm that coordinates are suitable for SVG <polygon points="..."> and THREE.Shape(vertices)
  clientPlotsJson.plots.forEach(p => {
    const pts = p.polygonGeometry || [];
    const pointsString = pts.map(pt => {
      const x = Array.isArray(pt) ? pt[0] : pt.x;
      const y = Array.isArray(pt) ? pt[1] : pt.y;
      return `${x},${y}`;
    }).join(' ');
    assert.ok(pointsString.length > 0, 'SVG points string valid');
    pts.forEach(pt => {
      const x = Array.isArray(pt) ? pt[0] : pt.x;
      const y = Array.isArray(pt) ? pt[1] : pt.y;
      assert.ok(Number.isFinite(x) && Number.isFinite(y), 'Coordinates must be finite numbers');
    });
  });
});
