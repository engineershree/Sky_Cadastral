import test from 'node:test';
import assert from 'node:assert';
import path from 'path';
import fs from 'fs';
import { fileURLToPath } from 'url';
import { parseCadastralPdf } from '../../../pdf_parser.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PROJECT_ROOT = path.resolve(__dirname, '../../../');

const samplePdfPath = path.join(PROJECT_ROOT, 'sample_cadastral_layout.pdf');
const master30PdfPath = path.join(PROJECT_ROOT, 'master_cadastral_layout_30plots.pdf');

test('Unit: parseCadastralPdf accepts valid file path string', async () => {
  const res = await parseCadastralPdf(samplePdfPath);
  assert.ok(res, 'Result should be non-null');
  assert.ok(Array.isArray(res.plots), 'plots should be an array');
  assert.strictEqual(res.plots.length, 3, 'Sample layout contains 3 plots');
  assert.ok(res.forensicReport, 'forensicReport should be present');
});

test('Unit: parseCadastralPdf accepts raw binary Buffer', async () => {
  const buf = fs.readFileSync(samplePdfPath);
  const res = await parseCadastralPdf(buf);
  assert.ok(res, 'Result should be non-null');
  assert.strictEqual(res.plots.length, 3, 'Buffer extraction should yield 3 plots');
});

test('Unit: Security guard rejects non-existent file path', async () => {
  await assert.rejects(
    async () => {
      await parseCadastralPdf('non_existent_file.pdf');
    },
    /Security Error: Target PDF file does not exist/
  );
});

test('Unit: Security guard rejects invalid file extension', async () => {
  await assert.rejects(
    async () => {
      await parseCadastralPdf('test.txt');
    },
    /Expected a \.pdf file/
  );
});

test('Unit: Security guard rejects null bytes or command flags in path', async () => {
  await assert.rejects(
    async () => {
      await parseCadastralPdf('--malicious-flag.pdf');
    },
    /Illegal characters or command flags/
  );
  await assert.rejects(
    async () => {
      await parseCadastralPdf('test\0bad.pdf');
    },
    /Illegal characters or command flags/
  );
});

test('Unit: Security guard rejects corrupted buffer missing %PDF- header', async () => {
  const fakeBuf = Buffer.from('NOT_A_REAL_PDF_HEADER_DATA_1234567890_1234567890_1234567890');
  await assert.rejects(
    async () => {
      await parseCadastralPdf(fakeBuf);
    },
    /valid %PDF- magic header/
  );
});

test('Unit: Security guard rejects empty buffer < 50 bytes', async () => {
  const emptyBuf = Buffer.alloc(20);
  await assert.rejects(
    async () => {
      await parseCadastralPdf(emptyBuf);
    },
    /empty or corrupted/
  );
});

test('Unit: Temporary files are cleanly reaped without leak in temp directory', async () => {
  const buf = fs.readFileSync(samplePdfPath);
  await parseCadastralPdf(buf);
  // Verify no temp file left in root directory
  const rootFiles = fs.readdirSync(PROJECT_ROOT).filter(f => f.startsWith('cadastral_') && f.endsWith('.pdf'));
  assert.strictEqual(rootFiles.length, 0, 'No temporary files should leak into project root');
});

test('Unit: GeoJSON FeatureCollection conforms strictly to RFC 7946', async () => {
  const res = await parseCadastralPdf(master30PdfPath);
  const fc = res.geoJsonFeatureCollection;
  assert.ok(fc, 'FeatureCollection should exist');
  assert.strictEqual(fc.type, 'FeatureCollection');
  assert.ok(Array.isArray(fc.features));
  const plotFeatures = fc.features.filter(f => f.properties?.entityType === 'PLOT');
  assert.strictEqual(plotFeatures.length, 30, 'Plot feature count should match 30 plots');
  assert.ok(fc.features.length >= 30, 'FeatureCollection should include plots and non-plot cadastral features');

  const f0 = plotFeatures[0];
  assert.strictEqual(f0.type, 'Feature');
  assert.strictEqual(f0.geometry.type, 'Polygon');
  assert.ok(Array.isArray(f0.geometry.coordinates));
  assert.ok(f0.properties.plotNumber);
  assert.ok(f0.properties.areaSqm > 0);
});

test('Unit: Plot fields adhere to backend cadastral contract', async () => {
  const res = await parseCadastralPdf(samplePdfPath);
  const p = res.plots[0];
  const requiredFields = [
    'plotId', 'plotNumber', 'entityType', 'area', 'calculatedAreaSqft',
    'calculatedAreaSqm', 'officialAreaSqm', 'edgeDimensions', 'verificationStatus',
    'sourcePdfPage', 'canonicalGeometry', 'polygonGeometry'
  ];

  for (const field of requiredFields) {
    assert.ok(p[field] !== undefined, `Required field "${field}" must be present`);
  }
  assert.strictEqual(p.sourcePdfPage, 1, 'Sample plot sourcePdfPage should be 1');
  assert.ok(p.area > 0, 'Plot area must be positive');
  assert.ok(Array.isArray(p.edgeDimensions), 'edgeDimensions must be an array');
});
