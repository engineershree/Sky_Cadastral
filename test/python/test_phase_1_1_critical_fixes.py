import os
import sys
import tempfile
import unittest
from unittest import mock
import cv2
import numpy as np

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from cadastral_extractor import parse_cadastral_pdf
import cadastral_raster_ocr as ocr_mod


class TestPhase11CriticalFixes(unittest.TestCase):
    def test_reference_pdf_reconciliation_and_zero_road_overlap(self):
        ref_pdf = os.path.join(PROJECT_ROOT, "reference_77_plots.pdf")
        res = parse_cadastral_pdf(ref_pdf)
        fr = res["forensicReport"]
        val = fr["validationReport"]

        self.assertEqual(fr["tableRecordsExtracted"], 76)
        self.assertEqual(fr["matchedPlotCount"], 76)
        self.assertEqual(fr["missingPlotIdsInSource"], [])
        self.assertEqual(fr["duplicateIdsFound"], [])
        self.assertEqual(val["roadPlotOverlapCount"], 0)
        self.assertTrue(val["roadPlotSeparationVerified"])

        # Plot 51 genuine source-table mismatch and schedule total discrepancy must be reported transparently
        p51 = next(p for p in res["matchedPlots"] if p["plotNumber"] == "51")
        self.assertEqual(p51["verificationStatus"], "GEOMETRY_MISMATCH")
        self.assertEqual(p51["measurementState"], "REQUIRES_REVIEW")

        sdv = fr["sourceDocumentValidation"]
        self.assertEqual(sdv["status"], "DISCREPANCIES_FOUND")
        self.assertEqual(sdv["tableRecordsSumSqm"], 19109.1)
        self.assertEqual(sdv["declaredTableTotalSqm"], 19292.44)
        self.assertEqual(sdv["tableTotalDiscrepancySqm"], 183.34)
        self.assertFalse(fr["canPublish"])
        disc_types = {d["type"] for d in sdv["discrepancies"]}
        self.assertIn("GEOMETRY_MISMATCH", disc_types)
        self.assertIn("SCHEDULE_TOTAL_DISCREPANCY", disc_types)

    def test_crs_consistency_local_vs_rfc7946(self):
        master_pdf = os.path.join(PROJECT_ROOT, "master_cadastral_layout_30plots.pdf")
        res_ungeo = parse_cadastral_pdf(master_pdf)
        self.assertIsNone(res_ungeo["rfc7946GeoJsonFeatureCollection"])
        self.assertEqual(res_ungeo["geoJsonFeatureCollection"]["metadata"]["rfc7946ExportStatus"], "NOT_GEOREFERENCED")

        res = parse_cadastral_pdf(master_pdf, georeference={"anchorLat": 17.27, "anchorLon": 74.53})

        local_fc = res["geoJsonFeatureCollection"]
        wgs84_fc = res["rfc7946GeoJsonFeatureCollection"]

        self.assertIsNotNone(wgs84_fc)
        self.assertFalse(local_fc["metadata"]["rfc7946Compliant"])
        self.assertEqual(local_fc["metadata"]["crsStandard"], "LOCAL_PROJECTED_METERS")
        self.assertEqual(local_fc["metadata"]["units"], "meters")

        self.assertTrue(wgs84_fc["metadata"]["rfc7946Compliant"])
        self.assertTrue(wgs84_fc["metadata"]["georeferenced"])
        self.assertEqual(wgs84_fc["metadata"]["crsStandard"], "RFC_7946_WGS84")
        self.assertEqual(wgs84_fc["metadata"]["units"], "degrees")
        self.assertEqual(len(local_fc["features"]), len(wgs84_fc["features"]))

        # Verify IDs and properties preserved during WGS84 transformation
        f_local = local_fc["features"][0]
        f_wgs = wgs84_fc["features"][0]
        self.assertEqual(f_local["id"], f_wgs["id"])
        self.assertEqual(f_local["properties"]["entityType"], f_wgs["properties"]["entityType"])
        self.assertEqual(f_local["properties"]["measurements"], f_wgs["properties"]["measurements"])

        pt0 = f_wgs["geometry"]["coordinates"][0][0]
        self.assertTrue(74.0 <= pt0[0] <= 75.0)
        self.assertTrue(17.0 <= pt0[1] <= 18.0)

    def test_uncalibrated_raster_never_marked_verified(self):
        with tempfile.TemporaryDirectory() as tmp:
            png_path = os.path.join(tmp, "uncalibrated.png")
            img = np.full((600, 800, 3), 255, dtype=np.uint8)
            cv2.rectangle(img, (80, 80), (300, 300), (0, 0, 0), 3)
            cv2.putText(img, "PLOT 1", (140, 195), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2)
            cv2.imwrite(png_path, img)

            res = parse_cadastral_pdf(png_path)
            fr = res["forensicReport"]
            self.assertEqual(fr["calibrationStatus"], "UNCALIBRATED")
            self.assertFalse(fr["canPublish"])
            self.assertIsNone(fr["coordinateTransformation"]["ptsPerSqm"])

            for feat in res["geoJsonFeatureCollection"]["features"]:
                props = feat["properties"]
                self.assertNotEqual(props["verificationStatus"], "VERIFIED")
                if feat["geometry"]["type"] == "Polygon":
                    self.assertEqual(props["measurementState"], "UNCALIBRATED")
                    self.assertNotIn("areaSqm", props["measurements"])

            # Manual calibration contract
            res_cal = parse_cadastral_pdf(png_path, calibration={"ptsPerSqm": 10.0})
            self.assertEqual(res_cal["forensicReport"]["calibrationStatus"], "CALIBRATED_MANUAL")
            self.assertEqual(res_cal["forensicReport"]["coordinateTransformation"]["ptsPerSqm"], 10.0)

    def test_linux_ocr_unavailable_vs_tesseract_mock(self):
        img = np.full((200, 300, 3), 255, dtype=np.uint8)
        with mock.patch.object(ocr_mod.sys, "platform", "linux"), \
             mock.patch.object(ocr_mod, "_detect_tesseract_binary", return_value=False):
            caps = ocr_mod.get_ocr_capabilities()
            self.assertFalse(caps["available"])
            self.assertEqual(caps["status"], "OCR_UNAVAILABLE")
            spans, eng = ocr_mod.run_ocr_on_image(img)
            self.assertEqual(spans, [])
            self.assertEqual(eng, "OCR_UNAVAILABLE")

        fake_tess = mock.MagicMock()
        fake_tess.Output.DICT = "DICT"
        fake_tess.image_to_data.return_value = {"text": ["", ""], "conf": ["-1", "-1"], "left": [0, 0], "top": [0, 0], "width": [0, 0], "height": [0, 0]}
        with mock.patch.object(ocr_mod.sys, "platform", "linux"), \
             mock.patch.object(ocr_mod, "_detect_tesseract_binary", return_value=True), \
             mock.patch.object(ocr_mod, "pytesseract", fake_tess, create=True):
            caps = ocr_mod.get_ocr_capabilities()
            self.assertTrue(caps["available"])
            self.assertEqual(caps["status"], "OCR_READY_TESSERACT")
            spans, eng = ocr_mod.run_ocr_on_image(img)
            self.assertEqual(spans, [])
            self.assertEqual(eng, "NO_TEXT_DETECTED")

            # OCR_SUCCESS when high-confidence words detected
            fake_tess.image_to_data.return_value = {
                "text": ["PLOT", "1"],
                "conf": ["92", "90"],
                "left": [10, 50],
                "top": [10, 10],
                "width": [30, 15],
                "height": [20, 20],
            }
            spans_ok, eng_ok = ocr_mod.run_ocr_on_image(img)
            self.assertEqual(len(spans_ok), 2)
            self.assertEqual(eng_ok, "TESSERACT_OCR:OCR_SUCCESS")

            # OCR_PARTIAL when low-confidence words detected
            fake_tess.image_to_data.return_value = {
                "text": ["PLOT", "1"],
                "conf": ["92", "45"],
                "left": [10, 50],
                "top": [10, 10],
                "width": [30, 15],
                "height": [20, 20],
            }
            spans_part, eng_part = ocr_mod.run_ocr_on_image(img)
            self.assertEqual(len(spans_part), 2)
            self.assertEqual(eng_part, "TESSERACT_OCR:OCR_PARTIAL")

    def test_publishing_safety_vector_vs_raster_ocr_unavailable(self):
        # 1. Vector PDF with verified table & 0 discrepancies must remain publishable even if OCR is unavailable
        master_pdf = os.path.join(PROJECT_ROOT, "master_cadastral_layout_30plots.pdf")
        with mock.patch("cadastral_extractor.get_ocr_capabilities", return_value={"available": False, "engine": "NONE", "status": "OCR_UNAVAILABLE"}):
            res_vec = parse_cadastral_pdf(master_pdf)
            self.assertEqual(res_vec["forensicReport"]["ocrStatus"], "NOT_NEEDED")
            self.assertTrue(res_vec["forensicReport"]["canPublish"])

        # 2. Raster image with OCR_UNAVAILABLE must NOT be publishable even with manual calibration
        with tempfile.TemporaryDirectory() as tmp:
            png_path = os.path.join(tmp, "raster_block.png")
            img = np.full((300, 400, 3), 255, dtype=np.uint8)
            cv2.rectangle(img, (40, 40), (200, 200), (0, 0, 0), 3)
            cv2.imwrite(png_path, img)
            with mock.patch("cadastral_extractor.run_ocr_on_image", return_value=([], "OCR_UNAVAILABLE")), \
                 mock.patch("cadastral_extractor.get_ocr_capabilities", return_value={"available": False, "engine": "NONE", "status": "OCR_UNAVAILABLE"}):
                res_ras = parse_cadastral_pdf(png_path, calibration={"ptsPerSqm": 10.0})
                self.assertEqual(res_ras["forensicReport"]["ocrStatus"], "OCR_UNAVAILABLE")
                self.assertFalse(res_ras["forensicReport"]["canPublish"])


if __name__ == "__main__":
    unittest.main()
