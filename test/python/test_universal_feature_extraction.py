import os
import sys
import tempfile
import unittest
import cv2
import numpy as np
import pymupdf

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from cadastral_extractor import parse_cadastral_pdf


REQUIRED_PROPS = (
    "featureId",
    "entityType",
    "entity_type",
    "geometryType",
    "sourceDocument",
    "sourcePage",
    "extractionMethod",
    "confidence",
    "verificationStatus",
    "labels",
    "measurements",
)


def _create_rich_vector_pdf(path):
    doc = pymupdf.open()
    page = doc.new_page(width=1200, height=900)

    # Site / Compound Boundary
    page.draw_rect(pymupdf.Rect(80, 80, 1100, 820), color=(0, 0, 0), width=2.0)
    page.insert_text((90, 72), "COMPOUND WALL / SITE BOUNDARY", fontsize=11)

    # External Main Road (top)
    page.draw_rect(pymupdf.Rect(80, 80, 1100, 140), color=(0.3, 0.3, 0.3), width=1.2)
    page.insert_text((420, 115), "60 FT EXTERNAL MAIN ROAD", fontsize=12)

    # Internal Road (horizontal middle)
    page.draw_rect(pymupdf.Rect(100, 320, 900, 370), color=(0.3, 0.3, 0.3), width=1.2)
    page.insert_text((400, 350), "30 FT INTERNAL ROAD", fontsize=11)

    # Plots 1, 2, 3
    for idx, x0 in enumerate([100, 260, 420], start=1):
        r = pymupdf.Rect(x0, 160, x0 + 140, 310)
        page.draw_rect(r, color=(0, 0, 0), width=1.5)
        page.insert_text((x0 + 45, 240), f"PLOT {idx}", fontsize=12)

    # Building inside Plot 1
    page.draw_rect(pymupdf.Rect(120, 180, 210, 225), color=(0.5, 0.1, 0.1), width=1.0)
    page.insert_text((130, 208), "BUILDING", fontsize=8)

    # Open Space / Park
    page.draw_rect(pymupdf.Rect(600, 160, 880, 310), color=(0.1, 0.6, 0.1), width=1.5)
    page.insert_text((680, 235), "OPEN SPACE PARK", fontsize=11)

    # Water Body / Canal
    page.draw_rect(pymupdf.Rect(100, 400, 420, 480), color=(0.1, 0.3, 0.8), width=1.5)
    page.insert_text((190, 445), "CANAL DRAINAGE", fontsize=11)

    # Utility Corridor
    page.draw_rect(pymupdf.Rect(460, 400, 880, 450), color=(0.8, 0.4, 0.0), width=1.2)
    page.insert_text((550, 430), "HT LINE UTILITY CORRIDOR", fontsize=10)

    # Adjacent Property
    page.draw_rect(pymupdf.Rect(100, 520, 420, 660), color=(0.4, 0.4, 0.4), width=1.0)
    page.insert_text((160, 595), "ADJACENT SURVEY NO 45", fontsize=10)

    # Landmark & Annotations (North + Scale)
    page.draw_rect(pymupdf.Rect(500, 520, 560, 570), color=(0.6, 0.2, 0.6), width=1.0)
    page.insert_text((505, 550), "TEMPLE", fontsize=9)
    page.insert_text((950, 120), "NORTH", fontsize=12)
    page.insert_text((950, 150), "SCALE 1:500", fontsize=10)

    doc.save(path)
    doc.close()


def _create_raster_cadastral_image(path):
    img = np.full((900, 1200, 3), 255, dtype=np.uint8)

    # Outer boundary
    cv2.rectangle(img, (60, 60), (1140, 840), (0, 0, 0), 3)

    # Plots 1, 2
    cv2.rectangle(img, (100, 150), (300, 350), (0, 0, 0), 3)
    cv2.putText(img, "PLOT 1", (150, 255), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2)

    cv2.rectangle(img, (320, 150), (520, 350), (0, 0, 0), 3)
    cv2.putText(img, "PLOT 2", (370, 255), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2)

    # Green Open Space
    cv2.rectangle(img, (560, 150), (840, 350), (180, 240, 180), -1)
    cv2.rectangle(img, (560, 150), (840, 350), (0, 120, 0), 3)
    cv2.putText(img, "OPEN SPACE", (620, 255), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 60, 0), 2)

    # Internal Road
    cv2.rectangle(img, (100, 380), (840, 460), (220, 220, 220), -1)
    cv2.rectangle(img, (100, 380), (840, 460), (0, 0, 0), 2)
    cv2.putText(img, "30 FT ROAD", (380, 430), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2)

    # Blue Canal / Water Body
    cv2.rectangle(img, (100, 500), (450, 620), (240, 200, 150), -1)
    cv2.rectangle(img, (100, 500), (450, 620), (180, 60, 0), 3)
    cv2.putText(img, "CANAL", (220, 570), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (100, 20, 0), 2)

    # Scale & North annotations
    cv2.putText(img, "NORTH", (950, 130), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 0), 2)
    cv2.putText(img, "SCALE 1:500", (920, 180), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2)

    cv2.imwrite(path, img)


class TestUniversalFeatureExtraction(unittest.TestCase):
    def _assert_feature_integrity(self, fc):
        self.assertEqual(fc["type"], "FeatureCollection")
        self.assertTrue(len(fc["features"]) > 0)
        seen_ids = set()
        for feat in fc["features"]:
            self.assertEqual(feat["type"], "Feature")
            self.assertIn("geometry", feat)
            self.assertIn("properties", feat)
            props = feat["properties"]
            for req in REQUIRED_PROPS:
                self.assertIn(req, props, f"Missing required property '{req}' on feature {feat.get('id')}")
            fid = props["featureId"]
            self.assertNotIn(fid, seen_ids, f"Duplicate featureId detected: {fid}")
            seen_ids.add(fid)

    def test_vector_pdf_all_cadastral_categories(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = os.path.join(tmp, "rich_vector.pdf")
            _create_rich_vector_pdf(pdf_path)

            res = parse_cadastral_pdf(pdf_path)
            fc = res["geoJsonFeatureCollection"]
            self._assert_feature_integrity(fc)

            entity_types = {f["properties"]["entityType"] for f in fc["features"]}
            for expected in ("PLOT", "ROAD", "ROAD_BOUNDARY", "OPEN_SPACE", "WATER_BODY", "UTILITY_CORRIDOR", "ADJACENT_PROPERTY", "BUILDING", "LANDMARK", "ANNOTATION"):
                self.assertIn(expected, entity_types, f"Expected entityType {expected} in vector PDF extraction")

            val = res["forensicReport"]["validationReport"]
            self.assertEqual(val["invalidGeometriesCount"], 0)
            self.assertEqual(len(val["duplicateIds"]), 0)

    def test_scanned_pdf_raster_and_ocr(self):
        with tempfile.TemporaryDirectory() as tmp:
            png_path = os.path.join(tmp, "scan_src.png")
            scanned_pdf_path = os.path.join(tmp, "scanned_layout.pdf")
            _create_raster_cadastral_image(png_path)

            doc = pymupdf.open()
            page = doc.new_page(width=1200, height=900)
            page.insert_image(pymupdf.Rect(0, 0, 1200, 900), filename=png_path)
            doc.save(scanned_pdf_path)
            doc.close()

            res = parse_cadastral_pdf(scanned_pdf_path)
            self.assertEqual(res["forensicReport"]["documentType"], "RASTER_PDF")
            fc = res["geoJsonFeatureCollection"]
            self._assert_feature_integrity(fc)
            entity_types = {f["properties"]["entityType"] for f in fc["features"]}
            self.assertTrue(len(entity_types) >= 2, f"Expected multiple semantic entity types from scanned PDF, got {entity_types}")

    def test_png_and_jpg_layout_drawings(self):
        with tempfile.TemporaryDirectory() as tmp:
            png_path = os.path.join(tmp, "layout.png")
            jpg_path = os.path.join(tmp, "layout.jpg")
            _create_raster_cadastral_image(png_path)
            img = cv2.imread(png_path)
            cv2.imwrite(jpg_path, img, [int(cv2.IMWRITE_JPEG_QUALITY), 95])

            for path in (png_path, jpg_path):
                res = parse_cadastral_pdf(path)
                self.assertEqual(res["forensicReport"]["documentType"], "RASTER_IMAGE")
                fc = res["geoJsonFeatureCollection"]
                self._assert_feature_integrity(fc)
                self.assertEqual(res["forensicReport"]["validationReport"]["invalidGeometriesCount"], 0)

    def test_mixed_vector_and_raster_hybrid_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            png_path = os.path.join(tmp, "overlay.png")
            hybrid_pdf_path = os.path.join(tmp, "hybrid_layout.pdf")
            img = np.full((300, 400, 3), 255, dtype=np.uint8)
            cv2.rectangle(img, (20, 20), (380, 280), (240, 200, 150), -1)
            cv2.putText(img, "LAKE WATER BODY", (60, 160), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2)
            cv2.imwrite(png_path, img)

            doc = pymupdf.open()
            page = doc.new_page(width=1000, height=700)
            # Vector plot
            page.draw_rect(pymupdf.Rect(100, 100, 260, 260), color=(0, 0, 0), width=1.5)
            page.insert_text((150, 185), "PLOT 1", fontsize=12)
            # Embedded raster image
            page.insert_image(pymupdf.Rect(400, 100, 800, 400), filename=png_path)
            doc.save(hybrid_pdf_path)
            doc.close()

            res = parse_cadastral_pdf(hybrid_pdf_path)
            self.assertEqual(res["forensicReport"]["documentType"], "HYBRID_PDF")
            fc = res["geoJsonFeatureCollection"]
            self._assert_feature_integrity(fc)
            entity_types = {f["properties"]["entityType"] for f in fc["features"]}
            self.assertIn("PLOT", entity_types)


if __name__ == "__main__":
    unittest.main()
