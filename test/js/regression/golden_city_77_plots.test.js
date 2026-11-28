import test from 'node:test';
import assert from 'node:assert';
import path from 'path';
import { fileURLToPath } from 'url';
import { parseCadastralPdf } from '../../../pdf_parser.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PROJECT_ROOT = path.resolve(__dirname, '../../../');

const referencePdfPath = path.join(PROJECT_ROOT, 'reference_77_plots.pdf');

test('Regression: Golden City 77-Plot Plan extraction and reconciliation', async () => {
  const result = await parseCadastralPdf(referencePdfPath);
  assert.ok(result, 'Extraction result must not be null');

  const { plots, forensicReport, geoJsonFeatureCollection } = result;

  // 1. Plot count verification
  // 76 numeric parcels + 2 open spaces = 78 total extracted items
  assert.strictEqual(plots.length, 78, 'Total extracted items should be 78');

  // 2. Parcel vs Open Space separation
  const parcels = plots.filter(p => p.entityType === 'PLOT');
  const openSpaces = plots.filter(p => p.entityType === 'OPEN_SPACE');
  assert.strictEqual(parcels.length, 76, '76 subdivision parcels (1..73, 77, 78, 79)');
  assert.strictEqual(openSpaces.length, 2, '2 dedicated open space reserves');

  // 3. Verification of previously debated plots
  // Plot 9: Verified parcel with official table schedule area
  const p9 = plots.find(p => p.plotNumber === '9');
  assert.ok(p9, 'Plot 9 must be present');
  assert.strictEqual(p9.verificationStatus, 'VERIFIED');
  assert.strictEqual(p9.officialAreaSqm, 278.68);

  // Plot 73: Previously reportedly detected but unlabelled
  const p73 = plots.find(p => p.plotNumber === '73');
  assert.ok(p73, 'Plot 73 must be matched and labelled');
  assert.strictEqual(p73.plotNumber, '73');

  // Plot 77: Previously reportedly missing
  const p77 = plots.find(p => p.plotNumber === '77');
  assert.ok(p77, 'Plot 77 must be present and matched');
  assert.strictEqual(p77.plotNumber, '77');

  // Plots 74, 75, 76 do not exist in plan sequence
  assert.ok(!plots.some(p => p.plotNumber === '74'), 'Plot 74 does not exist in subdivision');
  assert.ok(!plots.some(p => p.plotNumber === '75'), 'Plot 75 does not exist in subdivision');
  assert.ok(!plots.some(p => p.plotNumber === '76'), 'Plot 76 does not exist in subdivision');

  // 4. Overlap verification: 0 positive-area overlaps
  assert.strictEqual(forensicReport.overlapCount, 0, 'Zero positive-area overlaps allowed');
  assert.strictEqual(forensicReport.totalOverlapAreaSqft, 0, 'Total overlap area must be 0 sq.ft');

  // 5. Site Boundary envelope cleanly separated into infrastructure
  assert.ok(
    !plots.some(p => p.plotNumber === 'SITE_BOUNDARY' || p.entityType === 'SITE_BOUNDARY'),
    'SITE_BOUNDARY must not pollute parcels array'
  );

  // 6. RFC 7946 GeoJSON FeatureCollection
  assert.ok(geoJsonFeatureCollection, 'GeoJSON FeatureCollection must be present');
  assert.strictEqual(geoJsonFeatureCollection.features.length, 78);
});
