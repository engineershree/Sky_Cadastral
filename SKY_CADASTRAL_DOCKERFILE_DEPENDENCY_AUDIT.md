# SKY CADASTRAL — DOCKERFILE FORENSIC AUDIT & DEPENDENCY VERIFICATION

**Date:** 2026-12-17  
**Branch:** `backend` (`origin`: `https://github.com/engineershree/Sky_Cadastral.git`)  
**UI Boundary:** Admin Panel and Client Website were NOT modified. Production DB was NOT modified.

---

## 1. Original Dockerfile Findings

Inspecting the existing `Dockerfile` and project root revealed:
1. **Missing `.dockerignore`:** `COPY . .` would copy Windows `node_modules/`, `.env`, `.git/`, `scratch/`, `test_output/`, `__pycache__/`, and `.pytest_cache/` into the Linux Docker image, risking Windows binary contamination over `npm ci` and secret exposure.
2. **Silent frontend build mask:** `RUN npm run build || true` masked build failures instead of failing cleanly.
3. **Unpinned Python interpreter for Node subprocess:** `ENV CADASTRAL_PYTHON_BIN` was not set in `Dockerfile`, leaving `pdf_parser.js` to search `['python3', 'python']` rather than binding explicitly to `/usr/bin/python3`.
4. **Incomplete Tesseract-to-Python verification:** `Dockerfile` checked `import pytesseract` and `tesseract --version` separately, without calling `pytesseract.get_tesseract_version()` or importing `pymupdf` directly.

---

## 2. Missing or Incorrect Dependencies

AST scan of `cadastral_extractor.py`, `cadastral_raster_ocr.py`, and `cadastral_features.py` confirmed all third-party imports:
- `fitz` / `pymupdf` (`PyMuPDF>=1.23.0`)
- `cv2` (`opencv-python-headless>=4.9.0`)
- `PIL` (`Pillow>=10.0.0`)
- `numpy` (`numpy>=1.24.0`)
- `shapely` (`shapely>=2.0.0`)
- `pdfplumber` (`pdfplumber>=0.10.0`)
- `pytesseract` (`pytesseract>=0.3.10`)

All 7 are present in both `requirements.txt` and `Backend/requirements.txt` with no conflicting definitions.

---

## 3. Updated Dockerfile

Updated [Dockerfile](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/Dockerfile):
- Base image: `node:22-bookworm-slim`
- `ENV CADASTRAL_PYTHON_BIN=/usr/bin/python3`
- System packages: `python3`, `python3-pip`, `tesseract-ocr`, `tesseract-ocr-eng`, `libgl1`, `libglib2.0-0`
- Python install + build-time verification:
  `/usr/bin/python3 -m pip install --no-cache-dir --break-system-packages -r requirements.txt` followed by `/usr/bin/python3 -c "import fitz, pymupdf, cv2, PIL, numpy, shapely, pdfplumber, pytesseract; print('PyMuPDF:', fitz.__version__); print('OpenCV:', cv2.__version__); print('Tesseract via pytesseract:', pytesseract.get_tesseract_version())"`, `tesseract --version`, and `tesseract --list-langs | grep -q "eng"`
- Node install: `npm ci`, `COPY . .` (filtered by [.dockerignore](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/.dockerignore)), `RUN npm run build`
- `EXPOSE 10000`, `CMD ["npm", "start"]`

---

## 4. Python Environment Verification

- **Local Windows Python (`C:\Users\SHRI\AppData\Local\Python\pythoncore-3.14-64\python.exe`):** `fitz 1.28.2`, `cv2 5.0.0`, `PIL 12.3.0`, `numpy 2.4.3`, `shapely 2.1.2`, `pdfplumber 0.11.10` verified; `pytesseract` NOT installed locally.
- **Docker Container Python (`/usr/bin/python3`):** Configured with `--break-system-packages` and `CADASTRAL_PYTHON_BIN=/usr/bin/python3`; build-time import check will fail the Docker build if any package is missing.

---

## 5. PyMuPDF Verification

- Verified locally (`fitz 1.28.2`) across all 43 Python tests and 23 JS tests.
- Docker build-time check verifies both `import fitz` and `import pymupdf` and prints `fitz.__version__`.

---

## 6. Tesseract & Language-Data Verification

- **Local Windows Host:** `tesseract` binary is NOT installed on Windows (Linux Tesseract paths verified via mocks in `test_linux_ocr_unavailable_vs_tesseract_mock`).
- **Docker Image:** Installs `tesseract-ocr` and `tesseract-ocr-eng` and verifies `pytesseract.get_tesseract_version()`, `tesseract --version`, and `tesseract --list-langs | grep -q "eng"` at build time.

---

## 7. OpenCV System-Library Verification

- `Dockerfile` installs `libgl1` and `libglib2.0-0` alongside `opencv-python-headless>=4.9.0` and verifies `import cv2; print('OpenCV:', cv2.__version__)` at build time.

---

## 8. Node-to-Python Interpreter Verification

- `pdf_parser.js` prioritizes `process.env.CADASTRAL_PYTHON_BIN` before `['python3', 'python']` (Linux) or `['python', 'python3', 'py']` (Windows).
- `Dockerfile` sets `ENV CADASTRAL_PYTHON_BIN=/usr/bin/python3`, guaranteeing Node invokes the exact interpreter verified during `docker build`.

---

## 9. Render Configuration Verification

- [render.yaml](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/render.yaml): `env: docker`, `dockerfilePath: ./Dockerfile`, `healthCheckPath: /api/health`, `PORT=10000`, existing `envVars` preserved without hardcoded secrets.
- **Dashboard Note:** `origin/HEAD` is `main`; verify in the Render Dashboard that the `sky-cadastral` web service is configured to deploy from the `backend` branch (or merge `backend` into `main` after review) and uses Docker runtime.

---

## 10. Docker Build Results

- **Status:** **PENDING** — Docker daemon and WSL Linux are not installed on this Windows host, so `docker build` / `docker run` could not be executed locally.

### Exact Linux / Render Verification Commands
```bash
docker build -t sky-cadastral-backend .
docker run --rm -p 10000:10000 --env-file .env sky-cadastral-backend
# In another shell:
curl -f http://127.0.0.1:10000/api/health
curl -F "pdfFile=@sample_cadastral_layout.pdf" http://127.0.0.1:10000/api/cadastral/parse-pdf
curl -F "file=@sample_cadastral_layout.pdf" http://127.0.0.1:10000/api/cadastral/parse-document
```

---

## 11. Real Extraction Test Results (Local Windows Host)

- **Python (`python -m pytest test/python -v`):** **43 / 43 passed** (18.66s)
- **JavaScript (`node --test test/js/unit/pdf_parser.test.js test/js/regression/golden_city_77_plots.test.js test/js/integration/api_parse_pdf.test.js test/js/integration/universal_document_extraction.test.js`):** **23 / 23 passed** (13.33s)

---

## 12. Files Changed

- Created [.dockerignore](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/.dockerignore)
- Updated [Dockerfile](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/Dockerfile)
- Created [SKY_CADASTRAL_DOCKERFILE_DEPENDENCY_AUDIT.md](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/SKY_CADASTRAL_DOCKERFILE_DEPENDENCY_AUDIT.md)

---

## 13. Git Staged-File List

All backend changes are staged (not committed or pushed):
- `.dockerignore`
- `Dockerfile`
- `SKY_CADASTRAL_BACKEND_RUNTIME_REPAIR_REPORT.md`
- `SKY_CADASTRAL_DOCKERFILE_DEPENDENCY_AUDIT.md`
- `cadastral_extractor.py`
- `index.js`
- `pdf_parser.js`
- `test/python/test_phase_1_1_critical_fixes.py`

`.env`, `node_modules/`, `scratch/`, `test_output/`, `__pycache__/`, and `dist/` are excluded by `.gitignore` and `.dockerignore`.

---

## 14. Remaining Blockers

1. **Live Docker Build & Linux Container Smoke Test:** Cannot be executed on this Windows host without Docker/WSL; must be verified on Render or a Docker host.
2. **Render Dashboard Branch/Runtime Check:** Confirm Render service `sky-cadastral` builds from `backend` (or merge `backend` into `main`) with Docker runtime enabled.

---

## 15. Final GO / NO-GO Recommendation

- **Codebase & GitHub Push:** **GO** (all 43 Python tests and 23 JS tests pass; `.dockerignore` and `Dockerfile` build-time gates are in place).
- **Live Render Production:** **CONDITIONAL NO-GO UNTIL DEPLOYED** — push after your approval, run the Render Docker build, and verify `/api/health`, `/api/cadastral/parse-pdf`, and `/api/cadastral/parse-document` (including scanned PDF/PNG OCR) on the live Linux container.
