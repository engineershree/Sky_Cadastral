# SKY CADASTRAL — BACKEND RUNTIME REPAIR & GITHUB PUSH PREPARATION REPORT

**Date:** 2026-12-17  
**Branch:** `backend` (`origin`: `https://github.com/engineershree/Sky_Cadastral.git`)  
**UI Boundary:** Admin Panel and Client Website were NOT modified. Production database was NOT modified.

---

## 1. Root Cause Identified

1. **`POST /api/cadastral/parse-pdf` → `422 PARSER_FAILURE` (`PyMuPDF is not installed`):**
   - `remotes/origin/HEAD` points to `origin/main`, whereas the Phase 1.1/1.2 Docker + `requirements.txt` updates were only on `backend` (`7839245`).
   - Prior to `7839245`, `render.yaml` used `env: node` with `pip install ... || true`, which silently swallowed Python dependency installation failures in Render's Node runtime.
   - `Dockerfile` did not fail the build when `fitz` or `tesseract` was missing, and `pdf_parser.js` did not support an explicit `CADASTRAL_PYTHON_BIN` override.
2. **`PNG/JPG upload` → `400 INVALID_PDF_SIGNATURE`:**
   - `/api/cadastral/parse-pdf` strictly requires `%PDF-` (correct for PDF-only route); image uploads must go to `POST /api/cadastral/parse-document` (which was added on `backend` and not yet deployed to Render).
   - Additionally, `POST /api/cadastral/parse-document` in `index.js` was returning raw `extractionResult.plots` instead of `formatExtractedPlots(...)`, which has now been unified.
3. **Publishing Safety Gap:**
   - `POST /api/cadastral/save-verified-layout` and `POST /api/cadastral/publish-layout` did not block `UNCALIBRATED` layouts, `sourceDocumentValidation.status === 'DISCREPANCIES_FOUND'`, or raster documents with `OCR_UNAVAILABLE` / `NO_TEXT_DETECTED`.

---

## 2. Files Inspected

- `Dockerfile`, `render.yaml`, `package.json`, `requirements.txt`, `Backend/requirements.txt`, `.gitignore`
- `cadastral_extractor.py`, `cadastral_raster_ocr.py`, `cadastral_features.py`
- `pdf_parser.js`, `index.js`
- `test/python/*.py`, `test/js/unit/pdf_parser.test.js`, `test/js/regression/golden_city_77_plots.test.js`, `test/js/integration/api_parse_pdf.test.js`, `test/js/integration/universal_document_extraction.test.js`, `test/js/integration/phase2_admin_client_journey.test.js`

---

## 3. Files Changed

| File | Change |
| :--- | :--- |
| [Dockerfile](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/Dockerfile) | Added build-time verification failing loudly if `fitz`, `cv2`, `PIL`, `numpy`, `shapely`, `pdfplumber`, `pytesseract`, `tesseract --version`, or `eng` language data is missing. |
| [pdf_parser.js](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/pdf_parser.js) | Added `CADASTRAL_PYTHON_BIN` support ahead of default Python candidate discovery. |
| [cadastral_extractor.py](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/cadastral_extractor.py) | Enforced `raster_ocr_ok` in `canPublish` (`OCR_UNAVAILABLE` does not block vector-only PDFs, but blocks raster-dependent documents). |
| [index.js](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/index.js) | Extracted top-level `formatExtractedPlots` shared by `parse-pdf` and `parse-document`; enforced `UNCALIBRATED`, `DISCREPANCIES_FOUND`, and incomplete raster OCR blocks in `save-verified-layout` and `publish-layout`. |
| [test_phase_1_1_critical_fixes.py](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/test/python/test_phase_1_1_critical_fixes.py) | Added `test_publishing_safety_vector_vs_raster_ocr_unavailable`. |

---

## 4. PyMuPDF Installation Verification

- **Local Windows Python (`C:\Users\SHRI\AppData\Local\Python\pythoncore-3.14-64\python.exe`):** `fitz 1.28.2` installed and verified across 43/43 Python tests and 24/24 JS tests.
- **Docker Build:** `Dockerfile` now executes `python3 -c "import fitz, cv2, PIL, numpy, shapely, pdfplumber, pytesseract; print('PyMuPDF:', fitz.__version__)"` during build; **not yet built locally** (no Docker daemon on this Windows host).

---

## 5. Tesseract Installation & OCR Verification

- **Local Windows Host:** `tesseract` binary is NOT installed on Windows; raster OCR on Windows uses `Windows.Media.Ocr`, and Linux Tesseract paths were tested via unit mocks (`test_linux_ocr_unavailable_vs_tesseract_mock`).
- **Docker/Render Config:** `Dockerfile` installs `tesseract-ocr` and `tesseract-ocr-eng` and verifies `tesseract --version` and `tesseract --list-langs | grep -q "eng"`. Live Linux Tesseract execution remains **pending** until built/deployed on Render or a Linux/Docker host.

---

## 6. Docker Build Results

- **Status:** **PENDING** (no Docker daemon or WSL Linux distro available on this Windows host).

---

## 7. Render Configuration Verification

- `render.yaml` is configured for `env: docker`, `dockerfilePath: ./Dockerfile`, `healthCheckPath: /api/health`, preserving `PORT=10000` and all existing `envVars` (`DATABASE_URL`, `JWT_SECRET`, `ADMIN_API_KEY`, `ADMIN_EMAIL`, `ADMIN_PASSWORD`).
- **Deployment Note:** Ensure Render service `sky-cadastral` is pointed to the `backend` branch (or merge `backend` into `main` after review) and uses Docker runtime.

---

## 8. API Endpoint Compatibility

- `POST /api/cadastral/parse-pdf` — Preserved strict `.pdf` + `%PDF-` signature validation, 50 MB limit, `Entity-<num>` plot IDs, and 2D/3D geometry contracts.
- `POST /api/cadastral/parse-document` — Accepts PDF, PNG, JPG, JPEG; enforces MIME allowlist and magic-byte validation; now returns the exact same `formatExtractedPlots` schema as `parse-pdf`.

---

## 9. Real Extraction Test Results (Local Windows Host)

| Fixture | Route / Engine | HTTP | Mode | OCR Status | Plots | Validation |
| :--- | :--- | :---: | :--- | :--- | :---: | :--- |
| `sample_cadastral_layout.pdf` | `/api/cadastral/parse-pdf` | 200 | `HYBRID_PDF` | `NOT_NEEDED` | 3 | 0 overlaps |
| `master_cadastral_layout_30plots.pdf` | `/api/cadastral/parse-pdf` & `parse-document` | 200 | `VECTOR_PDF` | `NOT_NEEDED` | 30 | `canPublish: true` |
| `reference_77_plots.pdf` | `parse_cadastral_pdf` | — | `VECTOR_PDF` | `NOT_NEEDED` | 76/76 | 0 road/plot overlaps; Plot 51 `GEOMETRY_MISMATCH` |
| Synthetic Scanned PDF | `/api/cadastral/parse-document` | 200 | `RASTER_PDF` | `OCR_SUCCESS` (Win) | — | `UNCALIBRATED` |
| Synthetic PNG & JPG | `/api/cadastral/parse-document` | 200 | `RASTER_IMAGE` | `OCR_SUCCESS` (Win) | — | `UNCALIBRATED` |
| Invalid signature / MIME | `/api/cadastral/parse-document` | 400 | — | — | — | Rejected before Python |

---

## 10. Geometry & Measurement Regression Results

- All 11 entity types, `LOCAL_PROJECTED_METERS` vs `RFC_7946_WGS84` georeferencing gate, `UNCALIBRATED` safety guards, and 0 road/plot overlaps on `reference_77_plots.pdf` passed.

---

## 11. Publishing Safety Results

- `test_publishing_safety_vector_vs_raster_ocr_unavailable` verified:
  - Calibrated vector PDF with 0 discrepancies remains `canPublish: true` even when OCR is unavailable.
  - Raster image with `OCR_UNAVAILABLE` has `canPublish: false` even with manual calibration.
- `index.js` `save-verified-layout` and `publish-layout` enforce `UNCALIBRATED`, `DISCREPANCIES_FOUND`, and incomplete raster OCR restrictions server-side.

---

## 12. Test Suite Summary

- **Python (`python -m pytest test/python -v`):** **43 / 43 passed** (18.60s).
- **JavaScript (`node --test ...`):** **24 / 24 passed** (70.28s across `pdf_parser.test.js`, `golden_city_77_plots.test.js`, `api_parse_pdf.test.js`, `universal_document_extraction.test.js`, and `phase2_admin_client_journey.test.js`).

---

## 13. Git Status & Staged Files

Staged for review (not committed or pushed):
- `Dockerfile`
- `cadastral_extractor.py`
- `index.js`
- `pdf_parser.js`
- `test/python/test_phase_1_1_critical_fixes.py`
- `SKY_CADASTRAL_BACKEND_RUNTIME_REPAIR_REPORT.md`

No `.env` files, secrets, private uploads, cache files, or Admin Panel / Client Website files are staged.

---

## 14. Proposed Commit Message

```
fix(backend): harden Docker PyMuPDF/Tesseract checks, unify parse-document schema, and enforce publishing safety
```

---

## 15. Remaining Blockers

1. **Docker Build & Live Render Linux OCR Smoke Test:** Must be executed on Render (deploying `backend` branch with `env: docker`) since Docker/WSL/Tesseract are not installed on this Windows host.
2. **Branch Alignment:** `origin/HEAD` is `main`; Render must either deploy from `backend` or `backend` must be merged to `main` after your review.

---

## 16. Final GO / NO-GO Recommendation

- **Local Codebase & GitHub Push:** **GO** (all 43 Python tests and 24 JS tests pass; staged diff is clean).
- **Production Live Readiness on Render:** **CONDITIONAL NO-GO UNTIL DEPLOYED** — push `backend` (or merge to `main`) and run the Render Docker build + live smoke test on `POST /api/cadastral/parse-pdf` and `POST /api/cadastral/parse-document` to confirm `fitz` and `tesseract` in the live container.
