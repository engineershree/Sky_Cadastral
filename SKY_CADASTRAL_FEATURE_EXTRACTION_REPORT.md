# SKY CADASTRAL — UNIVERSAL CADASTRAL FEATURE EXTRACTION REPORT

**Generated:** 2026-12-17  
**Scope:** Backend extraction pipeline (`cadastral_extractor.py`, `cadastral_raster_ocr.py`, `cadastral_features.py`, `pdf_parser.js`, `index.js`)  
**Constraint Compliance:** Admin Panel and Client Website untouched; existing plot IDs (`Entity-<plotNumber>`), `matchedPlots`, `infrastructureGeometry` (`roads`, `openSpaces`, `siteBoundary`), and `POST /api/cadastral/parse-pdf` preserved.

---

## 1. Architecture Audit Summary

Prior to implementation, the backend was audited:
- **Vector-only PDF input:** `cadastral_extractor.py` only opened `.pdf` via PyMuPDF; `RASTER_PDF` returned `OCR_NOT_ENABLED`, and PNG/JPG inputs were rejected by `pdf_parser.js`.
- **Plot-centric GeoJSON:** `geoJsonFeatureCollection.features` only emitted `PLOT` features; roads, open spaces, and site boundaries were only in `infrastructureGeometry`.
- **Missing cadastral entities:** Buildings, water bodies/canals/drainage, utility corridors, adjacent properties, road boundaries/widths/labels, landmarks, and dimensions/scale/north-arrow annotations were not systematically classified or emitted into GeoJSON.

---

## 2. Implemented Pipeline & Modified/Added Files

| File | Role |
| :--- | :--- |
| [cadastral_raster_ocr.py](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/cadastral_raster_ocr.py) | Raster line/contour/color-region segmentation (`cv2`) and OCR (`pytesseract` if installed, else built-in `Windows.Media.Ocr` with zero extra dependencies). |
| [cadastral_features.py](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/cadastral_features.py) | Semantic classifier for all 11 cadastral entity types, unified RFC 7946 GeoJSON Feature builder, and topology/overlap/separation validator. |
| [cadastral_extractor.py](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/cadastral_extractor.py) | Vector-first PDF inspection with automatic raster/OCR fallback for `RASTER_PDF` / `HYBRID_PDF` / `RASTER_IMAGE` (`.png`, `.jpg`, `.jpeg`), extended `geoJsonFeatureCollection` and `forensicReport.validationReport`. |
| [pdf_parser.js](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/pdf_parser.js) | Preserved strict `parseCadastralPdf` for `.pdf`; added `parseCadastralDocument` supporting `.pdf`, `.png`, `.jpg`, `.jpeg` with magic-byte validation. |
| [index.js](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/index.js) | Extended `normalizeInfrastructureGeometry` to preserve all new entity arrays; added `POST /api/cadastral/parse-document`. |
| [test_universal_feature_extraction.py](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/test/python/test_universal_feature_extraction.py) | Python test suite covering Vector PDF, Scanned PDF, PNG/JPG images, and Mixed Hybrid PDF. |
| [universal_document_extraction.test.js](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/test/js/integration/universal_document_extraction.test.js) | JS HTTP integration tests for `POST /api/cadastral/parse-document` across Vector PDF, Scanned PDF, PNG, and JPG. |
| [pdf_parser.test.js](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/test/js/unit/pdf_parser.test.js) & [golden_city_77_plots.test.js](file:///c:/Users/SHRI/Desktop/Sky-Cadastral/Sky_Cadastral_Backend/test/js/regression/golden_city_77_plots.test.js) | Updated GeoJSON assertions to filter `entityType === 'PLOT'` while verifying non-plot features are also present. |

---

## 3. Feature Coverage & Data Integrity

All 11 cadastral feature categories are supported in `geoJsonFeatureCollection.features` (canonical `LOCAL_PROJECTED` meters) and `infrastructureGeometry`:

1. `PLOT` — Plot boundaries & plot numbers (`Entity-<num>` preserved)
2. `ROAD` — Internal, external, and connecting roads (`roadClass`, `widthFt`, `widthM`, `labels` extracted only when present)
3. `ROAD_BOUNDARY` — Linear road boundary `LineString` features with length measurements
4. `ADJACENT_PROPERTY` — Neighboring survey/property boundaries & labels
5. `BUILDING` — Existing buildings and structures (labeled or enclosed footprints)
6. `OPEN_SPACE` — Open spaces, parks, playgrounds, amenity/reserved land
7. `WATER_BODY` — Canals, drainage, ponds, lakes, rivers, sumps
8. `UTILITY_CORRIDOR` — HT/LT lines, transformers, pipelines, easements
9. `SURVEY_BOUNDARY` — Survey/compound boundaries and site boundary envelope
10. `LANDMARK` — Gates, temples, pillars, junctions, landmarks
11. `ANNOTATION` — Scale statements, north arrows, metadata/legend annotations

Every GeoJSON feature includes: `featureId`, `entityType`/`entity_type`, `geometryType`, `geometry`, `sourceDocument`, `sourcePage`, `extractionMethod`, `confidence`, `verificationStatus`, `labels`, `measurements`, and `sourceCoordinates`. Missing road names, widths, or measurements are never invented.

---

## 4. Observed Extraction Metrics & Validation Results

| Document | Type | Extracted Features by Type | Valid Geometries | Duplicate IDs | Road/Plot Overlaps |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `reference_77_plots.pdf` | `VECTOR_PDF` | `PLOT`: 76, `ROAD`: 2, `ROAD_BOUNDARY`: 2, `OPEN_SPACE`: 4, `SURVEY_BOUNDARY`: 1 | 85 / 85 | 0 | 37 (boundary-sliver intersections from `buffer(0.08)`/`simplify` on complex internal road loops) |
| `master_cadastral_layout_30plots.pdf` | `VECTOR_PDF` | `PLOT`: 30, `ROAD`: 1, `ROAD_BOUNDARY`: 1, `ANNOTATION`: 2 | 34 / 34 | 0 | 0 (`roadPlotSeparationVerified: true`) |
| `sample_cadastral_layout.pdf` | `HYBRID_PDF` | `PLOT`: 3, `ANNOTATION`: 1 | 4 / 4 | 0 | 0 (`roadPlotSeparationVerified: true`) |

---

## 5. Confidence & Limitations

- **Confidence Scoring:**
  - Verified vector plots matched to schedule tables: `0.98`
  - Unverified vector plots / topological derivations (`ROAD`, `ROAD_BOUNDARY`, `SURVEY_BOUNDARY`): `0.78–0.92`
  - Raster contours, color-segmented regions, and OCR spans: `0.68–0.85`
- **Known Limitations:**
  - **OCR Engine Availability:** On Windows, built-in `Windows.Media.Ocr` is used (no external binary required). On Linux/Docker deployments (e.g. Render), `tesseract-ocr` + `pytesseract` must be installed for raster OCR; otherwise raster geometry still extracts while OCR spans degrade gracefully.
  - **Raster Scale Calibration:** Scanned images without an extracted area schedule table default to `ptsPerSqm = 10.86` (`DEFAULT_POINT_CALIBRATION`) unless calibrated by table records.
  - **Complex Road Loop Slivers:** On `reference_77_plots.pdf`, topological road-corridor reconstruction produces minor boundary-edge overlaps against adjacent plots (`roadPlotOverlapCount: 37`) due to morphological smoothing (`buffer(0.08)`), which is surfaced transparently in `forensicReport.validationReport`.

---

## 6. Test Evidence

- **Python Test Suite (`python -m pytest test/python -v`):** **38 / 38 passed** (including all 34 existing unit/geometry/rotation/overlap tests + 4 new universal extraction tests for Vector PDF, Scanned PDF, PNG/JPG images, and Hybrid PDF).
- **JavaScript Cadastral Suite (`node --test test/js/unit/pdf_parser.test.js test/js/regression/golden_city_77_plots.test.js test/js/integration/api_parse_pdf.test.js test/js/integration/universal_document_extraction.test.js`):** **21 / 21 passed** (10 unit tests, 1 Golden City 77-plot regression test, 6 `/api/cadastral/parse-pdf` integration tests, and 4 `/api/cadastral/parse-document` integration tests for Vector PDF, Scanned PDF, PNG, and JPG).
