import test, { before, after } from 'node:test';
import assert from 'node:assert';
import path from 'path';
import fs from 'fs';
import { spawn } from 'child_process';
import { fileURLToPath } from 'url';
import { execFileSync } from 'child_process';
import os from 'os';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PROJECT_ROOT = path.resolve(__dirname, '../../../');

const TEST_PORT = 5094;
const BASE_URL = `http://127.0.0.1:${TEST_PORT}`;
const samplePdfPath = path.join(PROJECT_ROOT, 'master_cadastral_layout_30plots.pdf');

let serverProcess = null;
let tmpDir = null;
let pngPath = null;
let jpgPath = null;
let scannedPdfPath = null;

before(async () => {
  tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'sky_cadastral_doc_test_'));
  pngPath = path.join(tmpDir, 'layout_test.png');
  jpgPath = path.join(tmpDir, 'layout_test.jpg');
  scannedPdfPath = path.join(tmpDir, 'scanned_test.pdf');

  // Generate synthetic PNG, JPG, and scanned PDF assets using Python/OpenCV/PyMuPDF
  const pyGen = `
import cv2, numpy as np, pymupdf
img = np.full((800, 1000, 3), 255, dtype=np.uint8)
cv2.rectangle(img, (50, 50), (950, 750), (0, 0, 0), 3)
cv2.rectangle(img, (80, 120), (260, 300), (0, 0, 0), 3)
cv2.putText(img, "PLOT 1", (130, 215), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2)
cv2.rectangle(img, (300, 120), (540, 300), (180, 240, 180), -1)
cv2.rectangle(img, (300, 120), (540, 300), (0, 120, 0), 3)
cv2.putText(img, "OPEN SPACE", (340, 215), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 60, 0), 2)
cv2.rectangle(img, (80, 340), (700, 410), (220, 220, 220), -1)
cv2.rectangle(img, (80, 340), (700, 410), (0, 0, 0), 2)
cv2.putText(img, "30 FT ROAD", (300, 385), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2)
cv2.putText(img, "NORTH", (800, 110), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2)
cv2.imwrite(r"${pngPath.replace(/\\/g, '\\\\')}", img)
cv2.imwrite(r"${jpgPath.replace(/\\/g, '\\\\')}", img, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
doc = pymupdf.open()
p = doc.new_page(width=1000, height=800)
p.insert_image(pymupdf.Rect(0, 0, 1000, 800), filename=r"${pngPath.replace(/\\/g, '\\\\')}")
doc.save(r"${scannedPdfPath.replace(/\\/g, '\\\\')}")
doc.close()
`;
  execFileSync('python', ['-c', pyGen], { stdio: 'inherit' });

  serverProcess = spawn('node', ['index.js'], {
    cwd: PROJECT_ROOT,
    env: { ...process.env, PORT: String(TEST_PORT) },
    stdio: 'ignore'
  });

  let ready = false;
  for (let i = 0; i < 25; i++) {
    await new Promise(r => setTimeout(r, 400));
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

after(() => {
  if (serverProcess && !serverProcess.killed) {
    serverProcess.kill('SIGTERM');
  }
  if (tmpDir && fs.existsSync(tmpDir)) {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});

test('Integration: POST /api/cadastral/parse-document handles Vector PDF', async () => {
  const formData = new FormData();
  formData.append('file', new Blob([fs.readFileSync(samplePdfPath)], { type: 'application/pdf' }), 'sample_cadastral_layout.pdf');
  const res = await fetch(`${BASE_URL}/api/cadastral/parse-document`, { method: 'POST', body: formData });
  assert.strictEqual(res.status, 200);
  const body = await res.json();
  assert.strictEqual(body.success, true);
  assert.strictEqual(body.forensicReport.documentType, 'VECTOR_PDF');
  assert.ok(body.geoJsonFeatureCollection.features.length >= 3);
});

test('Integration: POST /api/cadastral/parse-document handles Scanned PDF', async () => {
  const formData = new FormData();
  formData.append('file', new Blob([fs.readFileSync(scannedPdfPath)], { type: 'application/pdf' }), 'scanned_test.pdf');
  const res = await fetch(`${BASE_URL}/api/cadastral/parse-document`, { method: 'POST', body: formData });
  assert.strictEqual(res.status, 200);
  const body = await res.json();
  assert.strictEqual(body.success, true);
  assert.strictEqual(body.forensicReport.documentType, 'RASTER_PDF');
  assert.ok(body.geoJsonFeatureCollection.features.length >= 1);
});

test('Integration: POST /api/cadastral/parse-document handles PNG layout image', async () => {
  const formData = new FormData();
  formData.append('file', new Blob([fs.readFileSync(pngPath)], { type: 'image/png' }), 'layout_test.png');
  const res = await fetch(`${BASE_URL}/api/cadastral/parse-document`, { method: 'POST', body: formData });
  assert.strictEqual(res.status, 200);
  const body = await res.json();
  assert.strictEqual(body.success, true);
  assert.strictEqual(body.forensicReport.documentType, 'RASTER_IMAGE');
  assert.ok(body.geoJsonFeatureCollection.features.length >= 1);
});

test('Integration: POST /api/cadastral/parse-document handles JPG layout image', async () => {
  const formData = new FormData();
  formData.append('file', new Blob([fs.readFileSync(jpgPath)], { type: 'image/jpeg' }), 'layout_test.jpg');
  const res = await fetch(`${BASE_URL}/api/cadastral/parse-document`, { method: 'POST', body: formData });
  assert.strictEqual(res.status, 200);
  const body = await res.json();
  assert.strictEqual(body.success, true);
  assert.strictEqual(body.forensicReport.documentType, 'RASTER_IMAGE');
  assert.ok(body.geoJsonFeatureCollection.features.length >= 1);
});

test('Integration: POST /api/cadastral/parse-document rejects invalid file signature with 400', async () => {
  const formData = new FormData();
  formData.append('file', new Blob([Buffer.from('A'.repeat(120))], { type: 'application/pdf' }), 'fake.pdf');
  const res = await fetch(`${BASE_URL}/api/cadastral/parse-document`, { method: 'POST', body: formData });
  assert.strictEqual(res.status, 400);
  const body = await res.json();
  assert.strictEqual(body.success, false);
  assert.strictEqual(body.category, 'INVALID_FILE_SIGNATURE');
});

test('Integration: POST /api/cadastral/parse-document rejects unsupported MIME type with 400', async () => {
  const formData = new FormData();
  formData.append('file', new Blob([Buffer.from('A'.repeat(120))], { type: 'text/plain' }), 'notes.txt');
  const res = await fetch(`${BASE_URL}/api/cadastral/parse-document`, { method: 'POST', body: formData });
  assert.strictEqual(res.status, 400);
  const body = await res.json();
  assert.strictEqual(body.success, false);
  assert.strictEqual(body.category, 'UNSUPPORTED_MIME_TYPE');
});
