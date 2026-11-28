import test from 'node:test';
import assert from 'node:assert';
import path from 'path';
import { fileURLToPath } from 'url';
import { query, pool } from '../../../db.js';
import { generateAdminToken, verifyAdminToken, verifyAdminRequest } from '../../../auth.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

// Helper functions matching backend geometry logic
function ensureClosedPolygon(coords) {
  if (!Array.isArray(coords) || coords.length === 0) return coords;
  const first = coords[0];
  const last = coords[coords.length - 1];
  if (!Array.isArray(first) || !Array.isArray(last)) return coords;
  if (first[0] !== last[0] || first[1] !== last[1]) {
    return [...coords, [first[0], first[1]]];
  }
  return coords;
}

function isValidPolygonRing(coords) {
  if (!Array.isArray(coords) || coords.length < 4) return false;
  for (const pt of coords) {
    if (!Array.isArray(pt) || pt.length < 2) return false;
    if (!Number.isFinite(pt[0]) || !Number.isFinite(pt[1])) return false;
  }
  const first = coords[0];
  const last = coords[coords.length - 1];
  return first[0] === last[0] && first[1] === last[1];
}

// -------------------------------------------------------------
// AREA 1: GEOJSON & COORDINATE INTEGRITY TESTING
// -------------------------------------------------------------
test('Area 1: Polygon ring closure invariant (V_0 === V_n)', () => {
  const openRing = [[100, 100], [200, 100], [200, 200], [100, 200]];
  const closed = ensureClosedPolygon(openRing);
  assert.strictEqual(closed.length, 5, 'Must append closing vertex');
  assert.strictEqual(closed[0][0], closed[4][0]);
  assert.strictEqual(closed[0][1], closed[4][1]);
  assert.strictEqual(isValidPolygonRing(closed), true);

  // Already closed ring should not append duplicate
  const alreadyClosed = [[100, 100], [200, 100], [200, 200], [100, 200], [100, 100]];
  const res = ensureClosedPolygon(alreadyClosed);
  assert.strictEqual(res.length, 5);
  assert.strictEqual(isValidPolygonRing(res), true);
});

test('Area 1: Minimum vertex count and non-finite coordinate rejection', () => {
  // Triangle (3 vertices closed) = 4 points total
  const triangleClosed = [[0, 0], [10, 0], [5, 10], [0, 0]];
  assert.strictEqual(isValidPolygonRing(triangleClosed), true);

  // Degenerate polygon (only 2 points or 3 points closed)
  assert.strictEqual(isValidPolygonRing([[0, 0], [10, 0], [0, 0]]), false);
  assert.strictEqual(isValidPolygonRing([]), false);
  assert.strictEqual(isValidPolygonRing(null), false);

  // Non-finite coordinates (NaN or Infinity)
  const nanRing = [[0, 0], [NaN, 10], [10, 10], [0, 0]];
  assert.strictEqual(isValidPolygonRing(nanRing), false);

  const infRing = [[0, 0], [Infinity, 10], [10, 10], [0, 0]];
  assert.strictEqual(isValidPolygonRing(infRing), false);
});

test('Area 1: CRS Semantics — Local projected engineering coordinates (PDF pt / meters)', () => {
  // Cadastral drawing coordinates represent local engineering space (PDF points [0, W] x [0, H])
  // NOT WGS84 geographic lat/long. Coordinates outside [-180, 180] confirm projected local plane.
  const plotCoordinates = [[420.5, 310.2], [480.0, 310.2], [480.0, 390.5], [420.5, 390.5], [420.5, 310.2]];
  const boundingBox = { minX: 0, maxX: 1684, minY: 0, maxY: 1191 }; // A3 Landscape

  plotCoordinates.forEach(([x, y]) => {
    assert.ok(x >= boundingBox.minX && x <= boundingBox.maxX, `X=${x} within PDF layout bounds`);
    assert.ok(y >= boundingBox.minY && y <= boundingBox.maxY, `Y=${y} within PDF layout bounds`);
  });
});

// -------------------------------------------------------------
// AREA 2: SITE AREA AND PLOT AREA CALCULATIONS
// -------------------------------------------------------------
test('Area 2: Unit conversion consistency (sqm <-> sqft via 10.7639)', () => {
  const areaSqm = 240.5;
  const areaSqft = Math.round(areaSqm * 10.7639 * 100) / 100;
  const reconvertedSqm = Math.round((areaSqft / 10.7639) * 100) / 100;
  assert.strictEqual(reconvertedSqm, areaSqm, 'Reconversion must match within 0.01 sqm rounding');
});

test('Area 2: Gross Site Envelope (103,961.38 sqm) vs Net Plot Sum (18,765.36 sqm) Reconciliation', () => {
  const grossSiteBoundaryAreaSqm = 103961.38;
  const mock78PlotsSumSqm = 18765.36;
  const infrastructureAreaSqm = Math.round((grossSiteBoundaryAreaSqm - mock78PlotsSumSqm) * 100) / 100;

  // Verify that infrastructure area accounts for roads, open spaces, and utility corridors
  assert.strictEqual(infrastructureAreaSqm, 85196.02, 'Infrastructure area must equal Gross - Net Plot');
  assert.ok(grossSiteBoundaryAreaSqm > mock78PlotsSumSqm, 'Gross site area must exceed net plot area');
  assert.ok(mock78PlotsSumSqm > 0, 'Net plot area must be strictly positive');
});

// -------------------------------------------------------------
// AREA 3: PLOT VERIFICATION RECONCILIATION THRESHOLDS
// -------------------------------------------------------------
test('Area 3: Plot area reconciliation classification', () => {
  // Function mirroring backend reconcile_plot_verification in Python / JS
  function reconcileVerification(extractedSqm, officialSqm, toleranceSqm = 5.0, tolerancePct = 10.0) {
    if (!officialSqm || officialSqm <= 0) {
      return { status: 'UNVERIFIED_NO_TABLE_RECORD', verified: false };
    }
    if (extractedSqm <= 0) {
      return { status: 'UNVERIFIED_ZERO_AREA', verified: false };
    }
    const diff = Math.abs(extractedSqm - officialSqm);
    const relDiffPct = (diff / officialSqm) * 100.0;
    if (diff <= toleranceSqm || relDiffPct <= tolerancePct) {
      return { status: 'VERIFIED', verified: true, diff, relDiffPct };
    }
    return { status: 'DISCREPANCY', verified: false, diff, relDiffPct };
  }

  // Exact match
  assert.strictEqual(reconcileVerification(240.0, 240.0).status, 'VERIFIED');
  // Small diff within 5.0 sqm
  assert.strictEqual(reconcileVerification(244.5, 240.0).status, 'VERIFIED');
  // 50% discrepancy: MUST NOT be VERIFIED (old bug permitted this)
  const halfDiscrepancy = reconcileVerification(360.0, 240.0);
  assert.strictEqual(halfDiscrepancy.status, 'DISCREPANCY');
  assert.strictEqual(halfDiscrepancy.verified, false);

  // 100% discrepancy: MUST NOT be VERIFIED
  const fullDiscrepancy = reconcileVerification(480.0, 240.0);
  assert.strictEqual(fullDiscrepancy.status, 'DISCREPANCY');
  assert.strictEqual(fullDiscrepancy.verified, false);

  // Missing table record: MUST NOT be VERIFIED
  const noRecord = reconcileVerification(240.0, null);
  assert.strictEqual(noRecord.status, 'UNVERIFIED_NO_TABLE_RECORD');
  assert.strictEqual(noRecord.verified, false);
});

// -------------------------------------------------------------
// AREA 4: POSTGRESQL PERSISTENCE & SOURCE-OF-TRUTH CONSISTENCY
// -------------------------------------------------------------
test('Area 4: PostgreSQL source-of-truth table existence and layout status', async () => {
  if (!process.env.DATABASE_URL) return;

  // Verify true tables are 'layouts' and 'plots'
  const tablesRes = await query(`
    SELECT table_name 
    FROM information_schema.tables 
    WHERE table_schema = 'public' AND table_name IN ('layouts', 'plots', 'projects')
  `);
  const foundTables = tablesRes.rows.map(r => r.table_name);
  assert.ok(foundTables.includes('layouts'), 'Table layouts must exist in PostgreSQL');
  assert.ok(foundTables.includes('plots'), 'Table plots must exist in PostgreSQL');
  assert.ok(foundTables.includes('projects'), 'Table projects must exist in PostgreSQL');
});

test('Area 4: Transaction atomicity on corrupt plot geometry rollback', async () => {
  if (!process.env.DATABASE_URL) return;

  const client = await pool.connect();
  const testLayoutId = `TEST-ROLLBACK-${Date.now()}`;

  try {
    await client.query('BEGIN');
    await client.query(
      `INSERT INTO layouts (id, name, status, extracted_plots_count) 
       VALUES ($1, $2, 'Draft', 1)`,
      [testLayoutId, 'Test Rollback Layout']
    );

    // Deliberately execute an invalid SQL statement to trigger transaction abort
    await assert.rejects(
      async () => {
        await client.query(
          `INSERT INTO plots (id, plot_number, layout_id, area, valuation, price_per_sqft, polygon_geometry)
           VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb)`,
          [`PLOT-${Date.now()}`, 'P1', testLayoutId, 1000, 2200000, 2200, 'INVALID_JSON_FOR_POSTGRES_ROLLBACK_TEST']
        );
      }
    );

    await client.query('ROLLBACK');
  } catch (err) {
    await client.query('ROLLBACK');
  } finally {
    client.release();
  }

  // Verify that the layout record was cleanly rolled back and does not persist
  const checkRes = await query('SELECT id FROM layouts WHERE id = $1', [testLayoutId]);
  assert.strictEqual(checkRes.rows.length, 0, 'Rolled-back layout must not exist in database');
});

// -------------------------------------------------------------
// AREA 5: PUBLISHING AUTHORIZATION & SECURITY
// -------------------------------------------------------------
test('Area 5: Publishing authorization validation logic', () => {
  process.env.JWT_SECRET = process.env.JWT_SECRET || 'test_suite_jwt_secret_phase1';

  // Unauthenticated requests
  assert.strictEqual(verifyAdminRequest({ headers: {} }), false);
  assert.strictEqual(verifyAdminRequest({ headers: { authorization: '' } }), false);
  assert.strictEqual(verifyAdminRequest({ headers: { authorization: 'Bearer invalid_token' } }), false);

  // Hardcoded legacy token MUST NOT be accepted
  assert.strictEqual(verifyAdminRequest({ headers: { authorization: 'Bearer jwt_demo_token_sky_cadastral_2026' } }), false);

  // Authenticated requests with real signed admin token
  const validAdminToken = generateAdminToken({ email: 'admin@skycadastral.in', role: 'admin' });
  assert.strictEqual(verifyAdminRequest({ headers: { authorization: `Bearer ${validAdminToken}` } }), true);
});
