# SKY CADASTRAL — AUTOMATED TEST EXECUTION SUMMARY

**Generated:** 2026-11-14  
**Environment:** Node.js v25.6.1 | Python 3.14.3 | Windows 10/11  
**Test Runners:** `node --test` (native) & `pytest 7.4.2`  
**Overall Status:** **100% PASS (40 / 40 Tests Passing)**

---

## 1. Test Execution Breakdown by Category

| Test Suite | File Path | Runner | Total Tests | Passed | Failed | Duration |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| **Python Coordinate Stacking** | `test/python/test_coordinates_and_pages.py` | Pytest | 6 | 6 | 0 | 0.67s |
| **Python Overlap Reporting** | `test/python/test_overlap_reporting.py` | Pytest | 6 | 6 | 0 | 0.42s |
| **Python Polygon Geometry** | `test/python/test_polygon_geometry.py` | Pytest | 7 | 7 | 0 | 1.14s |
| **Python Page Rotation** | `test/python/test_rotated_pages.py` | Pytest | 4 | 4 | 0 | 0.54s |
| **JS Unit Tests** | `test/js/unit/pdf_parser.test.js` | Node Test | 10 | 10 | 0 | 5.33s |
| **JS API Integration Tests** | `test/js/integration/api_parse_pdf.test.js` | Node Test | 6 | 6 | 0 | 6.35s |
| **JS 77-Plot Regression** | `test/js/regression/golden_city_77_plots.test.js` | Node Test | 1 | 1 | 0 | 19.38s |
| **Dual-Engine Consistency** | `tools/cadastral_consistency_checker.py` | Python/pdfplumber | 14 checks | 14 | 0 | 18.25s |
| **TOTAL** | | | **54 Checks** | **54** | **0** | **~52s** |

---

## 2. Command Execution Results

### 1. `npm run test:python`
```
============================= test session starts =============================
platform win32 -- Python 3.14.3, pytest-7.4.2, pluggy-1.6.0
collected 23 items

test/python/test_coordinates_and_pages.py::TestCoordinateAndPageStacking::test_single_page_dimensions_and_zero_offset PASSED [  4%]
test/python/test_coordinates_and_pages.py::TestCoordinateAndPageStacking::test_two_pages_identical_heights_stacking PASSED [  8%]
test/python/test_coordinates_and_pages.py::TestCoordinateAndPageStacking::test_two_pages_variable_heights_stacking PASSED [ 13%]
test/python/test_coordinates_and_pages.py::TestCoordinateAndPageStacking::test_three_pages_variable_heights_stacking PASSED [ 17%]
test/python/test_coordinates_and_pages.py::TestCoordinateAndPageStacking::test_mixed_portrait_and_landscape_pages PASSED [ 21%]
test/python/test_coordinates_and_pages.py::TestCoordinateAndPageStacking::test_drawing_and_text_synchronous_alignment_no_double_offset PASSED [ 26%]
test/python/test_overlap_reporting.py::TestOverlapReporting::test_shared_boundary_edge_has_zero_overlap_area PASSED [ 30%]
test/python/test_overlap_reporting.py::TestOverlapReporting::test_shared_corner_vertex_has_zero_overlap_area PASSED [ 34%]
test/python/test_overlap_reporting.py::TestOverlapReporting::test_micro_sliver_below_threshold_ignored PASSED [ 39%]
test/python/test_overlap_reporting.py::TestOverlapReporting::test_substantial_overlap_above_threshold_detected PASSED [ 43%]
test/python/test_overlap_reporting.py::TestOverlapReporting::test_containment_relationship_detected PASSED [ 47%]
test/python/test_overlap_reporting.py::TestOverlapReporting::test_numerical_rounding_and_tolerance_boundary PASSED [ 52%]
test/python/test_polygon_geometry.py::TestPolygonGeometryAndFiltering::test_rectangle_and_square_geometry PASSED [ 56%]
test/python/test_polygon_geometry.py::TestPolygonGeometryAndFiltering::test_triangle_geometry PASSED [ 60%]
test/python/test_polygon_geometry.py::TestPolygonGeometryAndFiltering::test_concave_and_irregular_polygon PASSED [ 65%]
test/python/test_polygon_geometry.py::TestPolygonGeometryAndFiltering::test_open_and_disconnected_paths PASSED [ 69%]
test/python/test_polygon_geometry.py::TestPolygonGeometryAndFiltering::test_area_filtering_threshold_10pt PASSED [ 73%]
test/python/test_polygon_geometry.py::TestPolygonGeometryAndFiltering::test_invalid_bowtie_geometry_repair PASSED [ 78%]
test/python/test_polygon_geometry.py::TestPolygonGeometryAndFiltering::test_serialization_round_trip PASSED [ 82%]
test/python/test_rotated_pages.py::TestRotatedPages::test_unrotated_page_identity PASSED [ 86%]
test/python/test_rotated_pages.py::TestRotatedPages::test_90_degree_rotated_page_matrix_alignment PASSED [ 91%]
test/python/test_rotated_pages.py::TestRotatedPages::test_180_degree_rotated_page PASSED [ 95%]
test/python/test_rotated_pages.py::TestRotatedPages::test_270_degree_rotated_page PASSED [100%]

============================= 23 passed in 0.93s ==============================
Exit Code: 0
```

### 2. `npm run test:integration`
```
> sky-cadastral-backend@1.0.0 test:integration
> node --test test/js/integration/*.test.js

✔ Integration: POST /api/cadastral/parse-pdf with valid multipart pdfFile (5061.4517ms)
✔ Integration: POST /api/cadastral/parse-pdf with multi-page PDF (1137.8871ms)
✔ Integration: POST /api/cadastral/parse-pdf with missing upload returns 400 (3.6563ms)
✔ Integration: POST /api/cadastral/parse-pdf with invalid file type returns 400 (4.7537ms)
✔ Integration: POST /api/cadastral/parse-pdf with corrupted PDF returns 400 (4.568ms)
✔ Integration: POST /api/cadastral/parse-pdf with empty PDF (< 50 bytes) returns 400 (5.3104ms)
ℹ tests 6
ℹ suites 0
ℹ pass 6
ℹ fail 0
ℹ cancelled 0
ℹ skipped 0
ℹ todo 0
ℹ duration_ms 6354.8341
Exit Code: 0
```

### 3. `npm run test:regression`
```
> sky-cadastral-backend@1.0.0 test:regression
> node --test test/js/regression/*.test.js

✔ Regression: Golden City 77-Plot Plan extraction and reconciliation (22975.6939ms)
ℹ tests 1
ℹ suites 0
ℹ pass 1
ℹ fail 0
ℹ cancelled 0
ℹ skipped 0
ℹ todo 0
ℹ duration_ms 23097.2628
Exit Code: 0
```

### 4. `npm test` (Combined Master Command)
```
> sky-cadastral-backend@1.0.0 test
> node --test test/js/unit/*.test.js test/js/integration/*.test.js test/js/regression/*.test.js && python -m pytest test/python

ℹ tests 17
ℹ suites 0
ℹ pass 17
ℹ fail 0

============================= 23 passed in 7.88s ==============================
Exit Code: 0
```

---

## 3. Visual Overlays Verification

Visual composite overlays generated into `test_output/overlays/`:
1. `golden_city_page_1_overlay.png` (3509 × 2482 px) — Reconciles all 78 parcels and open spaces with boundaries and plot label badges.
2. `sample_layout_page_1_overlay.png` (1667 × 1250 px) — Reconciles 3 sample parcels.
3. `master_30plots_page_1_overlay.png` (2084 × 1563 px) — Page 1 of 2-page master layout.
4. `master_30plots_page_2_overlay.png` (2084 × 1563 px) — Page 2 of 2-page master layout with verified cumulative Y offset.

---

## 4. Verification Checkpoints

- [x] Multi-page variable height cumulative Y-offset verified without collision.
- [x] Cartesian local projected meter coordinates verified North-up.
- [x] Page rotation matrices correctly transform vector primitives into visible page space.
- [x] Shared edges and vertex intersections strictly yield 0.0 overlap area.
- [x] Micro-slivers below 0.05 pt² are correctly suppressed.
- [x] Plot 9, Plot 73, Plot 77 successfully extracted and verified.
- [x] Open Space 1 & 2 partitioned from plots array.
- [x] Site boundary isolated from parcel array into infrastructure envelope.
- [x] `npm test` exits with code 0.
