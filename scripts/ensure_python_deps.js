import fs from 'fs';
import path from 'path';
import { execFileSync } from 'child_process';
import { fileURLToPath } from 'url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PROJECT_ROOT = path.resolve(__dirname, '..');

// Only run automatically during Render Linux builds so local Windows/macOS/CI installs stay fast and unaffected
if (process.platform !== 'linux' || process.env.RENDER !== 'true') {
  process.exit(0);
}

const markerPath = path.join(PROJECT_ROOT, '.cadastral_python_path');
const venvPython = path.join(PROJECT_ROOT, '.venv', 'bin', 'python');
const candidates = [];

if (fs.existsSync(markerPath)) {
  const recorded = fs.readFileSync(markerPath, 'utf8').trim();
  if (recorded && fs.existsSync(recorded)) candidates.push(recorded);
}
if (fs.existsSync(venvPython)) candidates.push(venvPython);

for (const py of candidates) {
  try {
    execFileSync(py, ['-c', 'import fitz, pymupdf'], { cwd: PROJECT_ROOT, stdio: 'ignore' });
    console.log(`[postinstall] PyMuPDF already verified at ${py}`);
    process.exit(0);
  } catch (_) {}
}

console.log('[postinstall] Render Linux detected without PyMuPDF; running scripts/install_python_deps.sh...');
execFileSync('bash', [path.join(PROJECT_ROOT, 'scripts', 'install_python_deps.sh')], {
  cwd: PROJECT_ROOT,
  stdio: 'inherit'
});
