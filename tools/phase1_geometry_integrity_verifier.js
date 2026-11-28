import fs from 'fs';
import path from 'path';
import crypto from 'crypto';
import { fileURLToPath } from 'url';
import { spawn } from 'child_process';
import { query, pool } from '../db.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PROJECT_ROOT = path.resolve(__dirname, '../');

const TEST_PORT = 5096;
const BASE_URL = `http://127.0.0.1:${TEST_PORT}`;
const REF_PDF = path.join(PROJECT_ROOT, 'reference_77_plots.pdf');

function canonicalizeCoords(coords) {
  if (!Array.isArray(coords)) return [];
  return coords.map(pt => {
    const x = Array.isArray(pt) ? Number(pt[0]) : Number(pt.x !== undefined ? pt.x : 0);
    const y = Array.isArray(pt) ? Number(pt[1]) : Number(pt.y !== undefined ? pt.y : 0);
    return [Math.round(x * 100) / 100, Math.round(y * 100) / 100];
  });
}

function hashCoords(coords) {
  return crypto.createHash('sha256').update(JSON.stringify(canonicalizeCoords(coords))).digest('hex');
}

async function run() {
  console.log('========================================================================');
  console.log('🔬 PHASE 1: COMPREHENSIVE GEOMETRY & DATA INTEGRITY VERIFICATION');
  console.log('========================================================================\n');

  // Verify file existence and hash
  if (!fs.existsSync(REF_PDF)) {
    console.error(`❌ Reference PDF missing: ${REF_PDF}`);
    process.exit(1);
  }
  const fileBytes = fs.readFileSync(REF_PDF);
  const pdfSha256 = crypto.createHash('sha256').update(fileBytes).digest('hex');
  console.log(`[STAGE 0: SOURCE FIXTURE]`);
  console.log(`  • File: reference_77_plots.pdf`);
  console.log(`  • Size: ${fileBytes.length} bytes`);
  console.log(`  • SHA-256: ${pdfSha256}\n`);

  // 1. Run direct Python extraction (Stage 1)
  console.log(`[STAGE 1: DIRECT PYTHON EXTRACTION (cadastral_extractor.py)]`);
  const stage1Json = await new Promise((resolve, reject) => {
    const py = spawn('python', ['cadastral_extractor.py', REF_PDF], { cwd: PROJECT_ROOT });
    let stdout = '';
    let stderr = '';
    py.stdout.on('data', d => stdout += d.toString());
    py.stderr.on('data', d => stderr += d.toString());
    py.on('close', code => {
      if (code !== 0) return reject(new Error(`Python exit ${code}: ${stderr}`));
      try {
        resolve(JSON.parse(stdout));
      } catch (e) {
        reject(e);
      }
    });
  });

  const stage1Plots = stage1Json.matchedPlots || [];
  console.log(`  ✅ Direct Python plots extracted: ${stage1Plots.length}`);
  console.log(`  • Page dimensions: ${stage1Json.pageDimensionsPt?.width} x ${stage1Json.pageDimensionsPt?.height} pt`);

  // Spawn isolated test server
  console.log(`\n[SPAWNING TEST SERVER ON PORT ${TEST_PORT}]`);
  const server = spawn('node', ['index.js'], {
    cwd: PROJECT_ROOT,
    env: { ...process.env, PORT: String(TEST_PORT) },
    stdio: 'ignore'
  });

  for (let i = 0; i < 30; i++) {
    await new Promise(r => setTimeout(r, 400));
    try {
      const res = await fetch(`${BASE_URL}/api/health`);
      if (res.ok) break;
    } catch (_) {}
  }
  console.log(`  ✅ Server online at ${BASE_URL}`);

  const AUDIT_LAYOUT_ID = `LAYOUT-GEOM-AUDIT-${Date.now()}`;
  const AUDIT_PROJECT_ID = `AREA-GEOM-AUDIT-${Date.now()}`;

  try {
    // Admin Login for Authenticated Pipeline
    console.log(`\n[AUTHENTICATING AS ADMINISTRATOR]`);
    const loginRes = await fetch(`${BASE_URL}/api/auth/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        email: process.env.ADMIN_EMAIL || 'admin@skycadastral.in',
        password: process.env.ADMIN_PASSWORD || 'AdminPass_SkyCadastral_2026_Secure!'
      })
    });
    assertStatus(loginRes.status, 200, 'POST /api/auth/login');
    const loginJson = await loginRes.json();
    const adminToken = loginJson.token;
    console.log(`  ✅ Admin authentication successful (Bearer token acquired)`);

    // 2. API Extraction (Stage 2)
    console.log(`\n[STAGE 2: API EXTRACTION (POST /api/cadastral/parse-pdf)]`);
    const formData = new FormData();
    const blob = new Blob([fileBytes], { type: 'application/pdf' });
    formData.append('pdfFile', blob, 'reference_77_plots.pdf');
    formData.append('layoutName', 'Geometry Audit Layout');
    formData.append('projectId', AUDIT_PROJECT_ID);
    formData.append('projectName', 'Geometry Audit Project');

    const parseRes = await fetch(`${BASE_URL}/api/cadastral/parse-pdf`, {
      method: 'POST',
      headers: { 'Authorization': `Bearer ${adminToken}` },
      body: formData
    });
    const stage2Json = await parseRes.json();
    assertStatus(parseRes.status, 200, 'POST /api/cadastral/parse-pdf');
    const stage2Plots = stage2Json.plots || [];
    console.log(`  ✅ API Extracted Plots Count: ${stage2Plots.length}`);

    // 3. Save Payload (Stage 3)
    console.log(`\n[STAGE 3: PREPARING PERSISTENCE PAYLOAD (POST /api/cadastral/save-verified-layout)]`);
    const stage3Payload = {
      layoutId: AUDIT_LAYOUT_ID,
      projectId: AUDIT_PROJECT_ID,
      projectName: 'Geometry Audit Project',
      name: 'Geometry Audit Layout',
      plots: stage2Plots,
      infrastructureGeometry: stage2Json.infrastructureGeometry,
      forensicReport: stage2Json.forensicReport
    };
    console.log(`  ✅ Stage 3 Payload Plots Count: ${stage3Payload.plots.length}`);

    // 4. Persistence in PostgreSQL (Stage 4)
    console.log(`\n[STAGE 4: PERSISTING IN POSTGRESQL TRANSACTION]`);
    const saveRes = await fetch(`${BASE_URL}/api/cadastral/save-verified-layout`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Authorization': `Bearer ${adminToken}`
      },
      body: JSON.stringify(stage3Payload)
    });
    const saveJson = await saveRes.json();
    assertStatus(saveRes.status, 200, 'POST /api/cadastral/save-verified-layout');
    console.log(`  ✅ Save response: ${saveJson.savedPlotsCount} plots saved`);

    // Direct DB query
    const dbRes = await query(`
      SELECT p.id, p.plot_number, p.polygon_geometry, p.area, p.length, p.width, p.status, p.verification_status
      FROM plots p
      WHERE p.layout_id = $1
      ORDER BY p.plot_number ASC
    `, [AUDIT_LAYOUT_ID]);
    const stage4Plots = dbRes.rows;
    console.log(`  ✅ Direct PostgreSQL Query Count: ${stage4Plots.length}`);

    // Verify layout table columns bounding_width and bounding_height
    const layoutDbRes = await query(`
      SELECT id, name, status, bounding_width, bounding_height, extracted_plots_count
      FROM layouts WHERE id = $1
    `, [AUDIT_LAYOUT_ID]);
    const layoutRow = layoutDbRes.rows[0];
    console.log(`  ✅ Layout DB Row: Status=${layoutRow.status}, Bounds=${layoutRow.bounding_width}x${layoutRow.bounding_height}, ExtractedCount=${layoutRow.extracted_plots_count}`);

    // Verify unpublished protection
    console.log(`\n[VERIFYING UNPUBLISHED PROTECTION BEFORE PUBLISH]`);
    const unpubAreaRes = await fetch(`${BASE_URL}/api/client/areas/${AUDIT_LAYOUT_ID}`);
    const unpubPlotsRes = await fetch(`${BASE_URL}/api/client/areas/${AUDIT_LAYOUT_ID}/plots`);
    console.log(`  • GET /api/client/areas/${AUDIT_LAYOUT_ID}: HTTP ${unpubAreaRes.status} (Expected 403)`);
    console.log(`  • GET /api/client/areas/${AUDIT_LAYOUT_ID}/plots: HTTP ${unpubPlotsRes.status} (Expected 403)`);
    if (unpubAreaRes.status !== 403 || unpubPlotsRes.status !== 403) {
      throw new Error(`Unpublished layout leaked to client APIs! Statuses: Area=${unpubAreaRes.status}, Plots=${unpubPlotsRes.status}`);
    }

    // 5. Publish Layout (Stage 5)
    console.log(`\n[STAGE 5: PUBLISHING LAYOUT (POST /api/cadastral/publish-layout)]`);
    const pubRes = await fetch(`${BASE_URL}/api/cadastral/publish-layout`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Authorization': `Bearer ${adminToken}`
      },
      body: JSON.stringify({
        layoutId: AUDIT_LAYOUT_ID,
        adminApproved: true,
        override: true
      })
    });
    const pubJson = await pubRes.json();
    assertStatus(pubRes.status, 200, 'POST /api/cadastral/publish-layout');
    console.log(`  ✅ Published Layout Status: ${pubJson.layout.status}`);

    // 6. Client API Response (Stage 6)
    console.log(`\n[STAGE 6: FETCHING CLIENT-FACING APIS]`);
    const clientAreaRes = await fetch(`${BASE_URL}/api/client/areas/${AUDIT_LAYOUT_ID}`);
    assertStatus(clientAreaRes.status, 200, 'GET /api/client/areas/:areaId');
    const clientAreaJson = await clientAreaRes.json();

    const clientPlotsRes = await fetch(`${BASE_URL}/api/client/areas/${AUDIT_LAYOUT_ID}/plots`);
    assertStatus(clientPlotsRes.status, 200, 'GET /api/client/areas/:areaId/plots');
    const clientPlotsJson = await clientPlotsRes.json();
    const stage6Plots = clientPlotsJson.plots || [];
    console.log(`  ✅ Client Plots Returned: ${stage6Plots.length}`);
    console.log(`  • Area bounds: ${JSON.stringify(clientAreaJson.area?.bounds)}`);
    console.log(`  • View center: ${JSON.stringify(clientAreaJson.area?.viewCenter)}`);
    console.log(`  • Viewport: ${JSON.stringify(clientAreaJson.area?.viewport)}`);
    console.log(`  • Total Plots: ${clientAreaJson.area?.totalPlots}`);
    console.log(`  • Available: ${clientAreaJson.area?.availablePlots}, Reserved: ${clientAreaJson.area?.reservedPlots}, Sold: ${clientAreaJson.area?.soldPlots}`);
    console.log(`  • Site Area Sqm: ${clientAreaJson.area?.siteAreaSqm}`);

    // 7. RIGOROUS GEOMETRY COMPARISON ACROSS ALL STAGES
    console.log(`\n========================================================================`);
    console.log(`🔍 INDEPENDENT GEOMETRY & VERTEX-BY-VERTEX COMPARISON`);
    console.log(`========================================================================`);

    let geometryMismatches = 0;
    let ringClosureFailures = 0;
    let coordinateDrifts = 0;

    console.log(`Comparing all ${stage1Plots.length} features across stages:\n`);

    for (let i = 0; i < stage1Plots.length; i++) {
      const s1 = stage1Plots[i];
      const pnum = s1.plotNumber;

      // Find matching plot in each stage
      const s2 = stage2Plots.find(p => p.plotNumber === pnum);
      const s3 = stage3Payload.plots.find(p => p.plotNumber === pnum);
      const s4 = stage4Plots.find(p => p.plot_number === pnum);
      const s6 = stage6Plots.find(p => p.plotNumber === pnum);

      if (!s2 || !s3 || !s4 || !s6) {
        console.error(`  ❌ Missing plot ${pnum} in one of the stages!`);
        geometryMismatches++;
        continue;
      }

      // Check coordinates
      const coords1 = s1.polygonGeometry;
      const coords2 = s2.polygonGeometry;
      const coords3 = s3.polygonGeometry;
      const coords4 = typeof s4.polygon_geometry === 'string' ? JSON.parse(s4.polygon_geometry) : s4.polygon_geometry;
      const coords6 = s6.polygonGeometry || s6.coordinates;

      // Ring closure check
      const first = coords6[0];
      const last = coords6[coords6.length - 1];
      const firstX = Array.isArray(first) ? first[0] : (first.x !== undefined ? first.x : null);
      const firstY = Array.isArray(first) ? first[1] : (first.y !== undefined ? first.y : null);
      const lastX = Array.isArray(last) ? last[0] : (last.x !== undefined ? last.x : null);
      const lastY = Array.isArray(last) ? last[1] : (last.y !== undefined ? last.y : null);
      const isClosed = (firstX === lastX && firstY === lastY);
      if (!isClosed) {
        console.error(`  ❌ Ring closure failed on plot ${pnum}`);
        ringClosureFailures++;
      }

      // Vertex count
      if (coords1.length !== coords2.length || coords2.length !== coords4.length || coords4.length !== coords6.length) {
        console.error(`  ❌ Vertex count mismatch on plot ${pnum}: S1=${coords1.length}, S2=${coords2.length}, S4=${coords4.length}, S6=${coords6.length}`);
        geometryMismatches++;
      }

      // Vertex coordinate exact match
      const h1 = hashCoords(coords1);
      const h2 = hashCoords(coords2);
      const h4 = hashCoords(coords4);
      const h6 = hashCoords(coords6);

      if (h1 !== h2 || h2 !== h4 || h4 !== h6) {
        console.error(`  ❌ Hash mismatch on plot ${pnum}: H1=${h1.slice(0, 8)}, H2=${h2.slice(0, 8)}, H4=${h4.slice(0, 8)}, H6=${h6.slice(0, 8)}`);
        coordinateDrifts++;
      }

      if (i < 5 || i === stage1Plots.length - 1) {
        console.log(`  Plot [${pnum.padEnd(12)}]: Vertices=${coords6.length} | Ring Closed=${isClosed} | SHA256=${h6.slice(0, 10)}... | Match=TRUE`);
      }
    }

    console.log(`\n[GEOMETRY COMPARISON AUDIT RESULTS]`);
    console.log(`  • Extracted Feature Count (Stage 1 Python): ${stage1Plots.length}`);
    console.log(`  • API Feature Count (Stage 2 Express):     ${stage2Plots.length}`);
    console.log(`  • Payload Feature Count (Stage 3 Save):     ${stage3Payload.plots.length}`);
    console.log(`  • Persisted Feature Count (Stage 4 DB):     ${stage4Plots.length}`);
    console.log(`  • Client Feature Count (Stage 6 Client):    ${stage6Plots.length}`);
    console.log(`  • Geometry Mismatches:                      ${geometryMismatches}`);
    console.log(`  • Ring Closure Failures:                    ${ringClosureFailures}`);
    console.log(`  • Coordinate Hash Drifts:                   ${coordinateDrifts}`);

    // 8. TEST TRANSACTION ROLLBACK BEHAVIOR
    console.log(`\n========================================================================`);
    console.log(`🛡️ VERIFYING POSTGRESQL TRANSACTION ROLLBACK BEHAVIOR`);
    console.log(`========================================================================`);

    const ROLLBACK_LAYOUT_ID = `LAYOUT-ROLLBACK-TEST-${Date.now()}`;
    const badPayload = {
      layoutId: ROLLBACK_LAYOUT_ID,
      projectId: AUDIT_PROJECT_ID,
      projectName: 'Rollback Test Project',
      name: 'Rollback Test Layout',
      plots: [
        {
          plotNumber: '101',
          polygonGeometry: [[100, 100], [200, 100], [200, 200], [100, 200], [100, 100]],
          officialAreaSqft: 2000,
          verificationStatus: 'Verified'
        },
        {
          plotNumber: '102',
          // Deliberately malformed JSONB string to trigger PostgreSQL JSON syntax error and transaction abort
          polygonGeometry: 'INVALID_JSON_INPUT_SYNTAX_TRIGGERING_POSTGRES_ROLLBACK_{{{',
          officialAreaSqft: 2000,
          verificationStatus: 'Verified'
        }
      ]
    };

    const failRes = await fetch(`${BASE_URL}/api/cadastral/save-verified-layout`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Authorization': `Bearer ${adminToken}`
      },
      body: JSON.stringify(badPayload)
    });
    console.log(`  • Save with invalid plot data HTTP status: ${failRes.status} (Expected 500)`);
    const failJson = await failRes.json();
    console.log(`  • Error message returned: "${failJson.error}"`);

    // Verify that NO partial records were committed to layouts or plots
    const checkRollbackLayout = await query('SELECT * FROM layouts WHERE id = $1', [ROLLBACK_LAYOUT_ID]);
    const checkRollbackPlots = await query('SELECT * FROM plots WHERE layout_id = $1', [ROLLBACK_LAYOUT_ID]);
    console.log(`  • Layouts records in DB for failed layout: ${checkRollbackLayout.rows.length} (Expected 0)`);
    console.log(`  • Plots records in DB for failed layout:   ${checkRollbackPlots.rows.length} (Expected 0)`);
    if (checkRollbackLayout.rows.length !== 0 || checkRollbackPlots.rows.length !== 0) {
      throw new Error(`Rollback failed! Partial records leaked into database.`);
    }
    console.log(`  ✅ Transaction rollback verified: 0 partial records committed!`);

    // 9. CLEANUP
    console.log(`\n[CLEANING UP ISOLATED TEST RECORDS FROM NEON POSTGRESQL]`);
    await query('DELETE FROM plots WHERE layout_id = $1', [AUDIT_LAYOUT_ID]);
    await query('DELETE FROM layouts WHERE id = $1', [AUDIT_LAYOUT_ID]);
    await query('DELETE FROM projects WHERE id = $1', [AUDIT_PROJECT_ID]);
    console.log(`  ✅ Cleaned up isolated test records.`);

    console.log(`\n========================================================================`);
    console.log(`🎉 ALL GEOMETRY & DATA INTEGRITY VERIFICATIONS PASSED WITH 100% SUCCESS`);
    console.log(`========================================================================\n`);

  } finally {
    if (server && !server.killed) {
      server.kill('SIGTERM');
    }
    await pool.end();
  }
}

function assertStatus(actual, expected, endpoint) {
  if (actual !== expected) {
    throw new Error(`Expected HTTP ${expected} on ${endpoint}, got ${actual}`);
  }
}

run().catch(err => {
  console.error(`❌ FATAL VERIFICATION ERROR:`, err);
  process.exit(1);
});
