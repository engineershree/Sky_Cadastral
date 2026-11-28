import test from 'node:test';
import assert from 'node:assert';
import path from 'path';
import fs from 'fs';
import { fileURLToPath } from 'url';
import { parseCadastralPdf } from '../../../pdf_parser.js';
import { query } from '../../../db.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PROJECT_ROOT = path.resolve(__dirname, '../../../');

const samplePdfPath = path.join(PROJECT_ROOT, 'sample_cadastral_layout.pdf');

test('Unit: Actual extraction response is forwarded with genuine geometries and no dummy plots', async () => {
  const result = await parseCadastralPdf(samplePdfPath);
  assert.ok(result, 'Result must be returned');
  assert.strictEqual(result.plots.length, 3, 'Sample layout must contain exactly 3 genuine plots');
  
  // Ensure plots are genuine and not mocked
  result.plots.forEach(p => {
    assert.ok(p.plotNumber, 'Plot number must exist');
    assert.ok(Array.isArray(p.polygonGeometry), 'polygonGeometry must be an array');
    assert.ok(p.polygonGeometry.length >= 4, 'Must have at least 4 vertices');
    assert.ok(p.officialAreaSqm > 0, 'Area must be positive');
  });

  // Ensure no dummy/mock artifacts injected
  assert.ok(!result.plots.some(p => String(p.plotNumber).includes('MOCK')), 'No mock plot numbers');
  assert.ok(!result.plots.some(p => p.plotId === 'DUMMY'), 'No dummy IDs');
});

test('Unit: Invalid or corrupted buffer rejects cleanly without false-success mock response', async () => {
  const corruptedBuffer = Buffer.from('NOT_A_VALID_PDF_STREAM_FOR_PARSER_TESTING');
  await assert.rejects(
    async () => {
      await parseCadastralPdf(corruptedBuffer);
    },
    (err) => {
      assert.ok(err.message.includes('valid %PDF-') || err.message.includes('Security Error'), 'Must reject on invalid header');
      return true;
    }
  );
});

test('Unit: Polygon coordinate ring closure invariant (V_0 === V_n)', async () => {
  const result = await parseCadastralPdf(samplePdfPath);
  result.plots.forEach((p) => {
    const coords = p.polygonGeometry;
    const first = coords[0];
    const last = coords[coords.length - 1];
    assert.strictEqual(first[0], last[0], `X of first and last vertex must match in plot ${p.plotNumber}`);
    assert.strictEqual(first[1], last[1], `Y of first and last vertex must match in plot ${p.plotNumber}`);
  });
});

test('Unit: Database query error rethrows when DATABASE_URL is configured (No silent memory fallback)', async () => {
  if (process.env.DATABASE_URL) {
    // A syntax error in SQL must throw rather than silently falling back to in-memory Maps
    await assert.rejects(
      async () => {
        await query('SELECT * FROM non_existent_table_for_testing_error_rethrow_99999');
      },
      (err) => {
        assert.ok(err, 'Database error must be thrown');
        return true;
      }
    );
  }
});
