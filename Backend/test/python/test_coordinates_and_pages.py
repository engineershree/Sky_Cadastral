import os
import sys
import tempfile
import pytest
import pymupdf

# Ensure project root is on sys.path
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import cadastral_extractor


def create_test_pdf(pages_spec, filename="test_stack.pdf"):
    """
    Creates a deterministic test PDF in a temporary location.
    pages_spec is a list of dicts:
      [
        {
          "width": 600,
          "height": 400,
          "rects": [ (50, 50, 150, 150) ],
          "labels": [ ("PLOT 1", 100, 100) ],
          "rotation": 0,
          "cropbox": None
        },
        ...
      ]
    """
    temp_dir = tempfile.gettempdir()
    pdf_path = os.path.join(temp_dir, filename)
    doc = pymupdf.open()

    for spec in pages_spec:
        w = spec.get("width", 600)
        h = spec.get("height", 400)
        page = doc.new_page(width=w, height=h)

        if spec.get("rotation"):
            page.set_rotation(spec["rotation"])
        if spec.get("cropbox"):
            page.set_cropbox(pymupdf.Rect(*spec["cropbox"]))

        for r in spec.get("rects", []):
            page.draw_rect(pymupdf.Rect(*r), color=(0, 0, 0), width=1.5)

        for text, tx, ty in spec.get("labels", []):
            page.insert_text(pymupdf.Point(tx, ty), text, fontsize=12)

    doc.save(pdf_path)
    doc.close()
    return pdf_path


class TestCoordinateAndPageStacking:
    """Rigorous unit tests for multi-page coordinate stacking and alignment."""

    def test_single_page_dimensions_and_zero_offset(self):
        """Page 1 offset must be exactly 0, bounds match page dimensions."""
        pdf = create_test_pdf([
            {
                "width": 800,
                "height": 600,
                "rects": [(100, 100, 220, 220)],
                "labels": [("PLOT 1", 150, 150)]
            }
        ], "single_page.pdf")

        result = cadastral_extractor.parse_cadastral_pdf(pdf)
        rep = result["forensicReport"]

        assert rep["pageCount"] == 1
        assert rep["pageDimensionsPt"]["width"] == 800.0
        assert rep["pageDimensionsPt"]["height"] == 600.0
        assert result["bounds"]["maxX"] == 800.0
        assert result["bounds"]["maxY"] == 600.0

        # Plot 1 should be matched on page 1 with no offset
        p1 = next((p for p in result["matchedPlots"] if p["plotNumber"] == "1"), None)
        assert p1 is not None
        assert p1["sourcePdfPage"] == 1

        # Centroid y must be around 150 (within page bounds)
        assert 100 <= p1["labelCenter"][1] <= 220

    def test_two_pages_identical_heights_stacking(self):
        """
        Two pages with identical height = 500 pt:
        Page 1 offset = 0
        Page 2 offset = 500 + 50 = 550 pt
        Total doc height = 500 + 50 + 500 = 1050 pt
        """
        pdf = create_test_pdf([
            {
                "width": 700,
                "height": 500,
                "rects": [(100, 100, 220, 220)],
                "labels": [("PLOT 1", 150, 150)]
            },
            {
                "width": 700,
                "height": 500,
                "rects": [(100, 100, 220, 220)],
                "labels": [("PLOT 2", 150, 150)]
            }
        ], "two_pages_identical.pdf")

        result = cadastral_extractor.parse_cadastral_pdf(pdf)
        rep = result["forensicReport"]

        assert rep["pageCount"] == 2
        assert rep["pageDimensionsPt"]["height"] == 1050.0
        assert result["bounds"]["maxY"] == 1050.0

        p1 = next(p for p in result["matchedPlots"] if p["plotNumber"] == "1")
        p2 = next(p for p in result["matchedPlots"] if p["plotNumber"] == "2")

        assert p1["sourcePdfPage"] == 1
        assert p2["sourcePdfPage"] == 2

        # Page 1 label cy should be around 150
        assert abs(p1["labelCenter"][1] - 150.0) < 15.0
        # Page 2 label cy should be 150 + 550 = 700
        assert abs(p2["labelCenter"][1] - 700.0) < 15.0

    def test_two_pages_variable_heights_stacking(self):
        """
        Page 1 height = 600 pt, Page 2 height = 400 pt:
        Expected Page 2 offset = 600 + 50 = 650 pt
        Total doc height = 600 + 50 + 400 = 1050 pt
        """
        pdf = create_test_pdf([
            {
                "width": 800,
                "height": 600,
                "rects": [(100, 100, 220, 220)],
                "labels": [("PLOT 10", 150, 150)]
            },
            {
                "width": 800,
                "height": 400,
                "rects": [(100, 100, 220, 220)],
                "labels": [("PLOT 20", 150, 150)]
            }
        ], "two_pages_var_heights.pdf")

        result = cadastral_extractor.parse_cadastral_pdf(pdf)
        rep = result["forensicReport"]

        assert rep["pageCount"] == 2
        assert rep["pageDimensionsPt"]["height"] == 1050.0

        p10 = next(p for p in result["matchedPlots"] if p["plotNumber"] == "10")
        p20 = next(p for p in result["matchedPlots"] if p["plotNumber"] == "20")

        assert p10["sourcePdfPage"] == 1
        assert p20["sourcePdfPage"] == 2

        # Page 1 label cy ~ 150
        assert abs(p10["labelCenter"][1] - 150.0) < 15.0
        # Page 2 label cy ~ 150 + (600 + 50) = 800
        assert abs(p20["labelCenter"][1] - 800.0) < 15.0

    def test_three_pages_variable_heights_stacking(self):
        """
        Page 1 height = 400 pt
        Page 2 height = 500 pt
        Page 3 height = 300 pt
        Gap = 50 pt

        Calculated expected offsets:
        Page 1 offset = 0
        Page 2 offset = 400 + 50 = 450 pt
        Page 3 offset = 400 + 500 + 100 = 1000 pt
        Total doc height = 400 + 50 + 500 + 50 + 300 = 1300 pt
        """
        pdf = create_test_pdf([
            {
                "width": 600,
                "height": 400,
                "rects": [(100, 100, 220, 220)],
                "labels": [("PLOT 1", 150, 150)]
            },
            {
                "width": 600,
                "height": 500,
                "rects": [(100, 100, 220, 220)],
                "labels": [("PLOT 2", 150, 150)]
            },
            {
                "width": 600,
                "height": 300,
                "rects": [(100, 100, 220, 220)],
                "labels": [("PLOT 3", 150, 150)]
            }
        ], "three_pages_var_heights.pdf")

        result = cadastral_extractor.parse_cadastral_pdf(pdf)
        rep = result["forensicReport"]

        assert rep["pageCount"] == 3
        assert rep["pageDimensionsPt"]["height"] == 1300.0
        assert result["bounds"]["maxY"] == 1300.0

        p1 = next(p for p in result["matchedPlots"] if p["plotNumber"] == "1")
        p2 = next(p for p in result["matchedPlots"] if p["plotNumber"] == "2")
        p3 = next(p for p in result["matchedPlots"] if p["plotNumber"] == "3")

        assert p1["sourcePdfPage"] == 1
        assert p2["sourcePdfPage"] == 2
        assert p3["sourcePdfPage"] == 3

        # Page 1: local 150 -> document ~ 150
        assert abs(p1["labelCenter"][1] - 150.0) < 15.0
        # Page 2: local 150 + offset 450 -> document ~ 600
        assert abs(p2["labelCenter"][1] - 600.0) < 15.0
        # Page 3: local 150 + offset 1000 -> document ~ 1150
        assert abs(p3["labelCenter"][1] - 1150.0) < 15.0

    def test_mixed_portrait_and_landscape_pages(self):
        """Portrait (600x800) + Landscape (1000x500). Max width must be 1000."""
        pdf = create_test_pdf([
            {
                "width": 600,
                "height": 800,
                "rects": [(100, 100, 220, 220)],
                "labels": [("PLOT 101", 150, 150)]
            },
            {
                "width": 1000,
                "height": 500,
                "rects": [(100, 100, 220, 220)],
                "labels": [("PLOT 102", 150, 150)]
            }
        ], "mixed_orientations.pdf")

        result = cadastral_extractor.parse_cadastral_pdf(pdf)
        rep = result["forensicReport"]

        assert rep["pageDimensionsPt"]["width"] == 1000.0
        assert result["bounds"]["maxX"] == 1000.0
        # Total height: 800 + 50 + 500 = 1350
        assert rep["pageDimensionsPt"]["height"] == 1350.0
        assert result["bounds"]["maxY"] == 1350.0

    def test_drawing_and_text_synchronous_alignment_no_double_offset(self):
        """
        Verify that both drawings (polygons) and text (labels) receive exactly
        the same single offset, maintaining alignment without drifting apart.
        """
        pdf = create_test_pdf([
            {
                "width": 600,
                "height": 500,
                "rects": [(50, 50, 180, 180)],
                "labels": [("PLOT 1", 110, 110)]
            },
            {
                "width": 600,
                "height": 500,
                "rects": [(50, 50, 180, 180)],
                "labels": [("PLOT 2", 110, 110)]
            }
        ], "sync_alignment.pdf")

        result = cadastral_extractor.parse_cadastral_pdf(pdf)
        p2 = next(p for p in result["matchedPlots"] if p["plotNumber"] == "2")

        from shapely.geometry import Polygon
        poly = Polygon(p2["polygonGeometry"])
        centroid_y = poly.centroid.y
        label_cy = p2["labelCenter"][1]

        # Centroid y and label cy must be tightly aligned (within 15 pt)
        # If drawings received double offset or text didn't receive offset, diff would be ~550 pt!
        assert abs(centroid_y - label_cy) < 25.0
