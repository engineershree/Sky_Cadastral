# SKY CADASTRAL — PHASE 1 FINAL BACKEND READINESS REPORT

**Date:** 2026-12-17  
**Scope:** Render Docker/OCR deployment configuration, OCR status states, source PDF discrepancy handling, 11-category classification accuracy, CRS georeferencing gate, original PDF access security, and full regression.  
**UI Boundary:** Admin Panel and Client Website were NOT modified.

---

## 1. Files Modified / Added (Phase 1.2)

| File | Purpose |
| :--- | :--- |
| [Dockerfile](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/Dockerfile) | Docker image (`node:22-bookworm-slim`) installing `python3`, `tesseract-ocr`, `tesseract-ocr-eng`, `libgl1`, `libglib2.0-0`, Python deps (`requirements.txt`), and Node deps (`npm ci && npm run build`), preserving `npm start` on port `10000`. |
| [render.yaml](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/render.yaml) | Switched Render web service to `env: docker`, `dockerfilePath: ./Dockerfile`, `healthCheckPath: /api/health`, preserving all environment variables. |
| [cadastral_raster_ocr.py](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/cadastral_raster_ocr.py) | Added explicit OCR status states (`OCR_UNAVAILABLE`, `NO_TEXT_DETECTED`, `OCR_PARTIAL`, `OCR_SUCCESS`). |
| [cadastral_extractor.py](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/cadastral_extractor.py) | Added `ocrStatus` aggregation, `declared_table_total_sqm` detection, `sourceDocumentValidation` discrepancy reporting, and strict georeferencing gate for `rfc7946GeoJsonFeatureCollection`. |
| [test_phase_1_1_critical_fixes.py](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/test/python/test_phase_1_1_critical_fixes.py) | Updated tests for `sourceDocumentValidation`, `NOT_GEOREFERENCED` vs `EXPORTED_WGS84` gate, and all 4 OCR status states. |

---

## 2. Render Deployment Changes

- Added [Dockerfile](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/Dockerfile) with Node.js 22 + Python 3 + `tesseract-ocr` + `tesseract-ocr-eng` + OpenCV/PyMuPDF shared libraries (`libgl1`, `libglib2.0-0`).
- Updated [render.yaml](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/render.yaml) to `env: docker` with `healthCheckPath: /api/health` (`index.js` line 106).
- Existing `npm start` (`node index.js`) and all API endpoints remain unchanged.

---

## 3. Linux OCR Environment Evidence

- **Implemented & Unit-Tested:** `cadastral_raster_ocr.py` distinguishes `OCR_UNAVAILABLE`, `NO_TEXT_DETECTED`, `OCR_PARTIAL`, and `OCR_SUCCESS` (verified under mocked `sys.platform = "linux"` in `test_linux_ocr_unavailable_vs_tesseract_mock`).
- **Live Linux Host Limitation:** On this Windows 11 host, neither Docker nor a WSL Linux distro nor a `tesseract` binary is installed. Therefore, **live Docker build and live Linux Tesseract execution were NOT run locally** and remain pending verification on Render or a Linux/Docker host.

---

## 4. Actual Scanned PDF & Image Extraction Results (Windows Host)

Tested via `POST /api/cadastral/parse-document` and `parse_cadastral_pdf` using `Windows.Media.Ocr` + OpenCV contour/line/color segmentation:
- **Scanned PDF (`RASTER_PDF`):** Extracted contours, color-segmented regions, and OCR text spans; HTTP 200 in `universal_document_extraction.test.js` and `test_scanned_pdf_raster_and_ocr`.
- **PNG & JPG Layouts (`RASTER_IMAGE`):** Extracted contours, lines, and OCR labels; HTTP 200 for both PNG and JPG; uncalibrated images correctly marked `calibrationStatus: "UNCALIBRATED"`, `measurementState: "UNCALIBRATED"`, `canPublish: false`.
- **Hybrid PDF (`HYBRID_PDF`):** Extracted vector plot boundaries + embedded raster features (`test_mixed_vector_and_raster_hybrid_pdf`).

---

## 5. Feature Classification Accuracy

Observed counts on representative 11-category vector fixture (`_create_rich_vector_pdf`) and reference layouts:

| Entity Type | Expected (Rich Fixture) | Extracted (Rich Fixture) | Geometry Type | Valid Geometries | Notes |
| :--- | :---: | :---: | :--- | :---: | :--- |
| `PLOT` | 3 | 3 | `Polygon` | 3 / 3 | `reference_77_plots.pdf`: 76/76; `master_30`: 30/30 |
| `ROAD` | 2 (split into 4 segments) | 4 | `Polygon` | 4 / 4 | `roadPlotOverlapCount: 0` |
| `ROAD_BOUNDARY` | 4 | 4 | `LineString` | 4 / 4 | Derived from road polygons |
| `ADJACENT_PROPERTY` | 1 | 1 | `Polygon` | 1 / 1 | Keyword + polygon match |
| `BUILDING` | 1 | 1 | `Polygon` | 1 / 1 | Enclosed footprint / label |
| `OPEN_SPACE` | 1 | 1 | `Polygon` | 1 / 1 | `reference_77_plots.pdf`: 4 |
| `WATER_BODY` | 1 | 1 | `Polygon` | 1 / 1 | Keyword + blue region |
| `UTILITY_CORRIDOR` | 1 | 1 | `Polygon` | 1 / 1 | Keyword + polygon |
| `SURVEY_BOUNDARY` | 1 + envelope | 2 | `Polygon` | 2 / 2 | Outer rect + site envelope |
| `LANDMARK` | 1 | 1 | `Polygon` | 1 / 1 | Keyword + polygon |
| `ANNOTATION` | 2 | 2 | `Point` | 2 / 2 | `NORTH`, `SCALE 1:500` |

`unmatchedPolygons`: `0` on rich fixture (`NEEDS_REVIEW` preserved for unknown polygons on general documents); `invalidGeometriesCount: 0`; `duplicateIds: []`.

---

## 6. Source PDF Discrepancy Handling (`reference_77_plots.pdf`)

`forensicReport.sourceDocumentValidation` reports:
- `status`: `"DISCREPANCIES_FOUND"`
- `tableRecordsCount`: `76` (`1..73, 77, 78, 79`; `74, 75, 76` absent in source PDF)
- `tableRecordsSumSqm`: `19109.1`
- `declaredTableTotalSqm`: `19292.44`
- `tableTotalDiscrepancySqm`: `183.34` (`SCHEDULE_TOTAL_DISCREPANCY`)
- Plot `51`: `GEOMETRY_MISMATCH` (`calculatedAreaSqm: 302.74`, `officialAreaSqm: 219.44`, `differenceSqm: 83.3`)
- `canPublish`: `False` (prevents unresolved discrepancies from being published as verified).

---

## 7. CRS Validation

- `geoJsonFeatureCollection.metadata.crsStandard` = `"LOCAL_PROJECTED_METERS"` (or `"LOCAL_UNCALIBRATED_UNITS"`), `rfc7946Compliant: false` — preserves existing 2D/3D renderer contract.
- `rfc7946GeoJsonFeatureCollection` is **`None` (`null`)** when ungeoreferenced (`rfc7946ExportStatus: "NOT_GEOREFERENCED"`). No arbitrary `(0.0, 0.0)` lat/lon coordinates are generated.
- When valid `georeference={"anchorLat", "anchorLon"}` or `CADASTRAL_ANCHOR_LAT` / `CADASTRAL_ANCHOR_LON` is provided on a calibrated layout, `rfc7946GeoJsonFeatureCollection` is emitted with `crsStandard: "RFC_7946_WGS84"`, `rfc7946Compliant: true`, `georeferenced: true`, and `units: "degrees"`.

---

## 8. Original PDF Access Security

- Audited `index.js`: `original_pdf_url` is stored as a metadata string; there is no unauthenticated `/docs/` static file-serving route exposing raw uploaded PDFs.
- `POST /api/cadastral/parse-pdf` and `POST /api/cadastral/parse-document` enforce MIME allowlisting, magic-byte signature validation (`%PDF-`, PNG, JPEG), 50-byte min / 50 MB max size bounds, path-traversal guards, and automatic temp-file cleanup.

---

## 9. API & Full Regression Results

- **Python (`python -m pytest test/python -v`):** **42 / 42 passed** (18.96s).
- **JavaScript (`node --test test/js/unit/pdf_parser.test.js test/js/regression/golden_city_77_plots.test.js test/js/integration/api_parse_pdf.test.js test/js/integration/universal_document_extraction.test.js`):** **23 / 23 passed** (14.02s).
- All existing plot IDs (`Entity-<plotNumber>`), `POST /api/cadastral/parse-pdf`, `POST /api/cadastral/parse-document`, and 2D/3D geometry contracts remain intact.

---

## 10. Deployment Status

- `Dockerfile` and `render.yaml` are configured and committed-ready for Render Docker deployment, **not yet deployed to a live Render instance** from this local workspace.

---

## 11. Remaining Blockers

1. **Live Linux/Docker Build & Tesseract OCR Smoke Test:** Must be executed on Render (or a Linux/Docker host) since Docker/WSL/Tesseract are not installed on this Windows machine.

---

## 12. Final Production Readiness Decision

- **Backend Architecture & API Contract:** **FROZEN & READY FOR ADMIN PANEL INTEGRATION** for vector PDFs, CRS handling, discrepancy reporting, calibration safety, and API security.
- **Live Render Raster OCR:** **PENDING LIVE DOCKER/RENDER VERIFICATION** (run `POST /api/cadastral/parse-document` with a scanned PDF/PNG once deployed to Render to confirm `ocrCapabilities.status === "OCR_READY_TESSERACT"`).
