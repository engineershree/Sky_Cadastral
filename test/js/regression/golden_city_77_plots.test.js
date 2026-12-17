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

  const { plots, forensicReport, geoJsonFeatureCollection, infrastructureGeometry } = result;

  // 1. Plot count verification: 76 numeric parcels (1..73, 77, 78, 79)
  // Open spaces and roads are separated into infrastructureGeometry
  assert.strictEqual(plots.length, 76, 'Total extracted parcel plots should be 76');

  // 2. Parcel vs Open Space / Infrastructure separation
  const parcels = plots.filter(p => p.entityType === 'PLOT');
  assert.strictEqual(parcels.length, 76, '76 subdivision parcels (1..73, 77, 78, 79)');
  assert.ok(infrastructureGeometry, 'infrastructureGeometry must be present');
  assert.ok(Array.isArray(infrastructureGeometry.openSpaces) && infrastructureGeometry.openSpaces.length >= 2, 'Open spaces separated into infrastructureGeometry.openSpaces');
  assert.ok(Array.isArray(infrastructureGeometry.roads) && infrastructureGeometry.roads.length >= 1, 'Internal roads separated into infrastructureGeometry.roads');
  assert.ok(infrastructureGeometry.siteBoundary && Array.isArray(infrastructureGeometry.siteBoundary.coordinates), 'Site boundary separated into infrastructureGeometry.siteBoundary');

  // 3. No circular callout rings among parcels (e.g. 16+ vertices with minR ~= maxR <= 15 pt)
  for (const p of parcels) {
    const coords = p.polygonGeometry;
    assert.ok(Array.isArray(coords) && coords.length >= 4, `Plot ${p.plotNumber} must have valid ring`);
    assert.ok(Array.isArray(coords[0]), `Plot ${p.plotNumber} coordinates must be [x, y] tuples`);
    const xs = coords.map(c => c[0]);
    const ys = coords.map(c => c[1]);
    const bw = Math.max(...xs) - Math.min(...xs);
    const bh = Math.max(...ys) - Math.min(...ys);
    assert.ok(bw > 25 && bh > 25, `Plot ${p.plotNumber} bbox (${bw.toFixed(1)}x${bh.toFixed(1)}) must not be a small callout circle`);
  }

  // 4. Verification of key parcels (using PLOT NO column from schedule table)
  const p9 = plots.find(p => p.plotNumber === '9');
  assert.ok(p9, 'Plot 9 must be present');
  assert.strictEqual(p9.verificationStatus, 'VERIFIED');
  assert.strictEqual(p9.officialAreaSqm, 274.2);
  assert.ok(Math.abs(p9.calculatedAreaSqm - 274.2) <= 2.0, `Plot 9 calculated area (${p9.calculatedAreaSqm}) must match 274.2 sqm`);
  assert.ok(p9.length >= 50 && p9.width >= 40, 'Plot 9 dimensions in feet must reflect true parcel');

  // Plot 73: Matched and labelled with true parcel area
  const p73 = plots.find(p => p.plotNumber === '73');
  assert.ok(p73, 'Plot 73 must be matched and labelled');
  assert.strictEqual(p73.plotNumber, '73');
  assert.strictEqual(p73.verificationStatus, 'VERIFIED');

  // Plot 77: Matched and labelled with true parcel area
  const p77 = plots.find(p => p.plotNumber === '77');
  assert.ok(p77, 'Plot 77 must be present and matched');
  assert.strictEqual(p77.plotNumber, '77');
  assert.strictEqual(p77.verificationStatus, 'VERIFIED');

  // Plots 74, 75, 76 do not exist in plan sequence
  assert.ok(!plots.some(p => p.plotNumber === '74'), 'Plot 74 does not exist in subdivision');
  assert.ok(!plots.some(p => p.plotNumber === '75'), 'Plot 75 does not exist in subdivision');
  assert.ok(!plots.some(p => p.plotNumber === '76'), 'Plot 76 does not exist in subdivision');

  // 5. Overlap verification: 0 positive-area overlaps
  assert.strictEqual(forensicReport.overlapCount, 0, 'Zero positive-area overlaps allowed');
  assert.strictEqual(forensicReport.totalOverlapAreaSqft, 0, 'Total overlap area must be 0 sq.ft');

  // 6. Site Boundary envelope & Open Space cleanly separated into infrastructure
  assert.ok(
    !plots.some(p => p.plotNumber === 'SITE_BOUNDARY' || p.entityType === 'SITE_BOUNDARY' || p.entityType === 'OPEN_SPACE'),
    'SITE_BOUNDARY and OPEN_SPACE must not pollute parcels array'
  );

  // 7. RFC 7946 GeoJSON FeatureCollection (Plots + Infrastructure/Site Features)
  assert.ok(geoJsonFeatureCollection, 'GeoJSON FeatureCollection must be present');
  const geoPlotFeatures = geoJsonFeatureCollection.features.filter(f => f.properties?.entityType === 'PLOT');
  assert.strictEqual(geoPlotFeatures.length, 76);
  assert.ok(geoJsonFeatureCollection.features.length > 76, 'FeatureCollection should also contain roads, open spaces, and survey boundary features');
});
