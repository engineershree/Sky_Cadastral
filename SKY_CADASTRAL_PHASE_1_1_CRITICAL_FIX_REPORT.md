# SKY CADASTRAL — PHASE 1.1 CRITICAL FIX & PRODUCTION READINESS REPORT

**Date:** 2026-12-17  
**Scope:** Backend extraction engine, CRS consistency, raster calibration, OCR compatibility, security, and regression testing.  
**UI Boundary:** Admin Panel and Client Website were NOT modified.

---

## 1. Critical Issues Identified

1. **77-Plot Reconciliation Discrepancy (`reference_77_plots.pdf`):** Expected 77 plots vs 76 extracted plots, plus Plot 51 `GEOMETRY_MISMATCH` (`302.74` sqm vs `219.44` sqm) and schedule `TOTAL 19292.44` vs sum `19109.10` sqm.
2. **Road/Plot Geometry Overlaps:** `reference_77_plots.pdf` reported `roadPlotOverlapCount: 37` (`1.12–6.59` pt²).
3. **CRS Labeling Inconsistency:** `geoJsonFeatureCollection` in `LOCAL_PROJECTED` meters was previously described as RFC 7946 without WGS84 coordinates or a dedicated RFC 7946 export.
4. **Unsafe Raster Measurement Calibration:** `DEFAULT_POINT_CALIBRATION = 10.86` was applied to unknown-scale raster images and scanned PDFs, producing unverified `sqm`/`sqft` values.
5. **Production OCR Compatibility:** `requirements.txt` and `Backend/requirements.txt` lacked `opencv-python-headless`, `Pillow`, and `pytesseract`; `OCR_UNAVAILABLE` was not distinguished from `NO_TEXT_DETECTED`; and `render.yaml` (`env: node`) has no `tesseract-ocr` system package.

---

## 2. Root Cause of Each Issue

| Issue | Root Cause |
| :--- | :--- |
| **76 vs 77 plots** | Direct inspection of `reference_77_plots.pdf` (both `pymupdf` word extraction and `pdfplumber` table extraction) proves the source PDF's schedule table has **76 rows** (`1..73, 77, 78, 79` across 3 columns: `27 + 27 + 22 = 76`), and the map itself omits `74, 75, 76`. The `183.34` sqm difference (`19292.44 - 19109.10`) and Plot 51's `219.44` vs `302.74` sqm mismatch are defects inside the source PDF itself, not parser omissions. |
| **37 road/plot overlaps** | In `cadastral_extractor.py`, `road_diff = site_poly.difference(blocks_union)` was followed by `buffer(-0.08, join_style=2).buffer(0.08, join_style=2)` and `simplify(..., tolerance=0.15)`, pushing the road corridor boundary `0.08–0.15` pt into adjacent plot polygons. |
| **CRS inconsistency** | `geoJsonFeatureCollection` stored `LOCAL_PROJECTED` meter coordinates for the 2D/3D renderer without a separate WGS84 `[lon, lat]` RFC 7946 transformation or explicit `rfc7946Compliant: false` metadata flag. |
| **Unsafe `10.86` calibration** | `parse_cadastral_pdf` fell back to `pts_per_sqm = 10.86` whenever `raw_ratios` was empty, even on uncalibrated `RASTER_PDF` / `RASTER_IMAGE` inputs. |
| **OCR deployment gaps** | `Windows.Media.Ocr` is Windows-only; `pytesseract` + `tesseract-ocr` were missing from `requirements.txt` and `render.yaml`, and no `get_ocr_capabilities()` runtime check existed. |

---

## 3. Files Modified

- [cadastral_extractor.py](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/cadastral_extractor.py) — Subtract `blocks_union` from reconstructed road corridors (`r_poly.difference(blocks_union)`); remove `10.86` fallback on raster inputs; add `calibration` parameter, `measurementState`, `ocrCapabilities`, explicit `LOCAL_PROJECTED_METERS` contract, and `rfc7946GeoJsonFeatureCollection`.
- [cadastral_features.py](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/cadastral_features.py) — Added `MEASUREMENT_STATES`, `export_rfc7946_geojson(...)`, and `is_calibrated` / `measurement_state` propagation across all 11 entity types.
- [cadastral_raster_ocr.py](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/cadastral_raster_ocr.py) — Added `get_ocr_capabilities()` and explicit `OCR_UNAVAILABLE` vs `TESSERACT_OCR:NO_TEXT_DETECTED` / `WINDOWS_MEDIA_OCR:NO_TEXT_DETECTED` status reporting.
- [pdf_parser.js](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/pdf_parser.js) — Preserved `measurementState`, `rawAreaPt2`, and `rfc7946GeoJsonFeatureCollection`; prevented fabricating `length`/`width`/`area` for `UNCALIBRATED` plots.
- [index.js](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/index.js) — Added `rfc7946GeoJsonFeatureCollection` to `POST /api/cadastral/parse-document` plus strict MIME, magic-byte signature, size, and path-traversal checks.
- [requirements.txt](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/requirements.txt) & [Backend/requirements.txt](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/Backend/requirements.txt) — Added `opencv-python-headless>=4.9.0`, `Pillow>=10.0.0`, `pytesseract>=0.3.10`.
- [test_phase_1_1_critical_fixes.py](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/test/python/test_phase_1_1_critical_fixes.py) — New unit/integration tests for 76/76 reconciliation, 0 road overlaps, CRS consistency, uncalibrated raster states, and Linux OCR mocks.
- [universal_document_extraction.test.js](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/test/js/integration/universal_document_extraction.test.js) — Added invalid signature and unsupported MIME rejection tests.

---

## 4. 77/77 Plot Reconciliation Evidence

- `reference_77_plots.pdf` schedule table contains **76** plot records (`1..73, 77, 78, 79`), all 76 of which are extracted and matched (`matchedPlotCount: 76`, `missingPlotIdsInSource: []`, `duplicateIdsFound: []`).
- Plots `74, 75, 76` do not exist in the source PDF's map or schedule table.
- Plot `51` is preserved as `GEOMETRY_MISMATCH` (`measurementState: "REQUIRES_REVIEW"`, calculated `302.74` sqm vs table `219.44` sqm) rather than masked.

---

## 5. Road/Plot Overlap Investigation

- All 37 previously reported overlaps (`1.12–6.59` pt²) were minor boundary-edge slivers caused by `buffer(-0.08).buffer(0.08)` and `simplify(0.15)` on the reconstructed road corridor.
- Applying `r_poly = r_poly.difference(blocks_union)` after smoothing/simplification eliminated all 37 slivers without modifying any plot geometry.
- **Verified result on `reference_77_plots.pdf`:** `roadPlotOverlapCount: 0`, `roadPlotSeparationVerified: True`.

---

## 6. Coordinate System Clarification

- **Internal Geometry (`geoJsonFeatureCollection`):** Explicitly marked `crsStandard: "LOCAL_PROJECTED_METERS"` (or `"LOCAL_UNCALIBRATED_UNITS"`), `rfc7946Compliant: false`, `coordinateSystem: "LOCAL_PROJECTED"`, preserving the 2D/3D renderer contract.
- **RFC 7946 Export (`rfc7946GeoJsonFeatureCollection`):** Transforms local meter coordinates into WGS84 `[longitude, latitude]` degrees (`crsStandard: "RFC_7946_WGS84"`, `rfc7946Compliant: true`, `units: "degrees"`), preserving all `id`, `properties`, and `measurements`. `georeferenced` is `false` unless `CADASTRAL_ANCHOR_LAT` and `CADASTRAL_ANCHOR_LON` are configured.

---

## 7. Raster Calibration Corrections

- Removed `10.86` default calibration for `RASTER_PDF` and `RASTER_IMAGE` inputs.
- Added explicit `measurementState` values: `VERIFIED`, `CALCULATED`, `UNCALIBRATED`, `REQUIRES_REVIEW`, `UNAVAILABLE`.
- Unknown-scale raster inputs now report `calibrationStatus: "UNCALIBRATED"`, `canPublish: false`, `ptsPerSqm: null`, and preserve `rawAreaPt2` without fabricating `areaSqm`/`areaSqft`.
- Added `calibration={"ptsPerSqm": ...}` parameter for future manual calibration.

---

## 8. OCR Deployment Validation

- `get_ocr_capabilities()` checks Tesseract binary (`TESSERACT_OCR`) first, then `Windows.Media.Ocr` on `win32`, returning `OCR_UNAVAILABLE` if neither is present.
- `run_ocr_on_image` distinguishes `OCR_UNAVAILABLE` from `TESSERACT_OCR:NO_TEXT_DETECTED` and `WINDOWS_MEDIA_OCR:NO_TEXT_DETECTED`.
- **Host Limitation:** This host is Windows 11 with no WSL distro, no Docker, and no `tesseract` binary installed. Linux `pytesseract` behavior was verified via unit mocks (`test_linux_ocr_unavailable_vs_tesseract_mock`), NOT in a live Linux container.

---

## 9. Feature Classification Test Coverage

All 11 entity types (`PLOT`, `ROAD`, `ROAD_BOUNDARY`, `ADJACENT_PROPERTY`, `BUILDING`, `OPEN_SPACE`, `WATER_BODY`, `UTILITY_CORRIDOR`, `SURVEY_BOUNDARY`, `LANDMARK`, `ANNOTATION`) are covered in `test_universal_feature_extraction.py` (Vector PDF, Scanned PDF, PNG/JPG, Hybrid PDF), with unknown polygons preserved in `unmatchedPolygons` (`NEEDS_REVIEW`).

---

## 10. API and Security Validation

- `POST /api/cadastral/parse-pdf` preserves strict `.pdf` + `%PDF-` signature validation and 50 MB limit.
- `POST /api/cadastral/parse-document` enforces MIME allowlist (`application/pdf`, `image/png`, `image/jpeg`, `image/jpg`, `application/octet-stream`), magic-byte signature validation (`%PDF-`, PNG, JPEG), 50-byte minimum / 50 MB maximum size bounds, path traversal rejection, and OS temp cleanup.
- No unauthenticated static `/docs/` file-serving route exists in `index.js`.

---

## 11. Python and JavaScript Test Results

- **Python (`python -m pytest test/python -v`):** **42 / 42 passed** (17.52s).
- **JavaScript (`node --test test/js/unit/pdf_parser.test.js test/js/regression/golden_city_77_plots.test.js test/js/integration/api_parse_pdf.test.js test/js/integration/universal_document_extraction.test.js`):** **23 / 23 passed** (13.74s).

---

## 12. Remaining Blockers

1. **Live Linux + Tesseract OCR Verification:** Neither WSL nor Docker is available on this Windows host, and `render.yaml` currently uses `env: node` without `tesseract-ocr` installed. Production Linux OCR must be verified in a Linux/Docker environment with `tesseract-ocr` installed before enabling raster OCR in production.
2. **Source PDF Data Discrepancies (`reference_77_plots.pdf`):** Source PDF itself contains 76 plots (skipping 74–76), a `183.34` sqm `TOTAL` discrepancy, and Plot 51's `219.44` vs `302.74` sqm mismatch (correctly flagged as `GEOMETRY_MISMATCH`).

---

## 13. Production Readiness Assessment

- **Vector PDF Extraction & Reconciliation:** **READY** (42/42 Python, 23/23 JS passing; 0 road/plot overlaps; explicit CRS separation; honest mismatch reporting).
- **Raster/Image Extraction on Render (Linux):** **BLOCKED ON DEPLOYMENT ENV** until `render.yaml` is updated to a Docker/Linux image with `tesseract-ocr` and tested in a live Linux container (vector extraction and uncalibrated safety guards are ready).
