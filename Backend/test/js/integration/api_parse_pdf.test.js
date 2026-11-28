import test, { before, after } from 'node:test';
import assert from 'node:assert';
import path from 'path';
import fs from 'fs';
import { spawn } from 'child_process';
import { fileURLToPath } from 'url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PROJECT_ROOT = path.resolve(__dirname, '../../../');

const TEST_PORT = 5092;
const BASE_URL = `http://127.0.0.1:${TEST_PORT}`;
const samplePdfPath = path.join(PROJECT_ROOT, 'sample_cadastral_layout.pdf');
const masterPdfPath = path.join(PROJECT_ROOT, 'master_cadastral_layout_30plots.pdf');

let serverProcess = null;

before(async () => {
  serverProcess = spawn('node', ['index.js'], {
    cwd: PROJECT_ROOT,
    env: { ...process.env, PORT: String(TEST_PORT) },
    stdio: 'ignore'
  });

  // Wait for server to come up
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
});

test('Integration: POST /api/cadastral/parse-pdf with valid multipart pdfFile', async () => {
  const formData = new FormData();
  const fileBytes = fs.readFileSync(samplePdfPath);
  const blob = new Blob([fileBytes], { type: 'application/pdf' });
  formData.append('pdfFile', blob, 'sample_cadastral_layout.pdf');

  const res = await fetch(`${BASE_URL}/api/cadastral/parse-pdf`, {
    method: 'POST',
    body: formData
  });

  assert.strictEqual(res.status, 200, 'HTTP status must be 200');
  const body = await res.json();
  assert.strictEqual(body.success, true, 'success field must be true');
  assert.ok(Array.isArray(body.plots), 'plots must be an array');
  assert.strictEqual(body.plots.length, 3, 'Sample layout contains 3 plots');
  assert.ok(body.forensicReport, 'forensicReport must be included');
  assert.strictEqual(body.forensicReport.pageCount, 1);
});

test('Integration: POST /api/cadastral/parse-pdf with multi-page PDF', async () => {
  const formData = new FormData();
  const fileBytes = fs.readFileSync(masterPdfPath);
  const blob = new Blob([fileBytes], { type: 'application/pdf' });
  formData.append('pdfFile', blob, 'master_cadastral_layout_30plots.pdf');

  const res = await fetch(`${BASE_URL}/api/cadastral/parse-pdf`, {
    method: 'POST',
    body: formData
  });

  assert.strictEqual(res.status, 200);
  const body = await res.json();
  assert.strictEqual(body.success, true);
  assert.strictEqual(body.plots.length, 30);
  assert.strictEqual(body.forensicReport.pageCount, 2);
  assert.ok(body.forensicReport.pageDimensionsPt.height > 750, 'Stacked height must exceed single page height');
});

test('Integration: POST /api/cadastral/parse-pdf with missing upload returns 400', async () => {
  const formData = new FormData();
  // No file appended

  const res = await fetch(`${BASE_URL}/api/cadastral/parse-pdf`, {
    method: 'POST',
    body: formData
  });

  assert.strictEqual(res.status, 400, 'Missing upload must yield 400 Bad Request');
  const body = await res.json();
  assert.strictEqual(body.success, false);
  assert.ok(body.error, 'Error message must be present');
});

test('Integration: POST /api/cadastral/parse-pdf with invalid file type returns 400', async () => {
  const formData = new FormData();
  const fakeText = Buffer.from('Hello world this is not a pdf');
  const blob = new Blob([fakeText], { type: 'text/plain' });
  formData.append('pdfFile', blob, 'notes.txt');

  const res = await fetch(`${BASE_URL}/api/cadastral/parse-pdf`, {
    method: 'POST',
    body: formData
  });

  assert.strictEqual(res.status, 400, 'Non-PDF file must yield 400 Bad Request');
  const body = await res.json();
  assert.strictEqual(body.success, false);
  assert.ok(body.error, 'Error message must be present');
});

test('Integration: POST /api/cadastral/parse-pdf with corrupted PDF returns 400', async () => {
  const formData = new FormData();
  const corruptedBytes = Buffer.from('CORRUPTED_BYTES_WITHOUT_PDF_MAGIC_HEADER_12345678901234567890');
  const blob = new Blob([corruptedBytes], { type: 'application/pdf' });
  formData.append('pdfFile', blob, 'corrupt.pdf');

  const res = await fetch(`${BASE_URL}/api/cadastral/parse-pdf`, {
    method: 'POST',
    body: formData
  });

  assert.strictEqual(res.status, 400, 'Corrupted PDF must yield 400 Bad Request');
  const body = await res.json();
  assert.strictEqual(body.success, false);
  assert.ok(body.error, 'Error message must be present');
});

test('Integration: POST /api/cadastral/parse-pdf with empty PDF (< 50 bytes) returns 400', async () => {
  const formData = new FormData();
  const emptyBytes = Buffer.alloc(20);
  const blob = new Blob([emptyBytes], { type: 'application/pdf' });
  formData.append('pdfFile', blob, 'empty.pdf');

  const res = await fetch(`${BASE_URL}/api/cadastral/parse-pdf`, {
    method: 'POST',
    body: formData
  });

  assert.strictEqual(res.status, 400, 'Empty PDF must yield 400 Bad Request');
  const body = await res.json();
  assert.strictEqual(body.success, false);
  assert.ok(body.error, 'Error message must be present');
});
