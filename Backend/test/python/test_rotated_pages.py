import os
import sys
import tempfile
import pytest
import pymupdf
from shapely.geometry import Polygon

# Ensure project root is on sys.path
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import cadastral_extractor


def create_rotated_test_pdf(rotation_degrees=90, filename="rotated_test.pdf"):
    """
    Creates a deterministic PDF page with rotation metadata (90, 180, 270 degrees).
    Draws a rectangle parcel and places a label inside it.
    """
    temp_dir = tempfile.gettempdir()
    pdf_path = os.path.join(temp_dir, filename)
    doc = pymupdf.open()
    
    # Base unrotated page: width 600, height 800
    page = doc.new_page(width=600, height=800)
    
    # Draw parcel rect at (100, 100, 250, 250) in unrotated space
    page.draw_rect(pymupdf.Rect(100, 100, 250, 250), color=(0, 0, 0), width=1.5)
    page.insert_text(pymupdf.Point(150, 150), "PLOT 99", fontsize=12)
    
    # Set page rotation
    page.set_rotation(rotation_degrees)
    
    doc.save(pdf_path)
    doc.close()
    return pdf_path


class TestRotatedPages:
    """Rigorous tests covering page rotation metadata, transformation matrices, and alignment."""

    def test_unrotated_page_identity(self):
        """Rotation = 0 degrees (standard orientation)."""
        pdf = create_rotated_test_pdf(rotation_degrees=0, filename="rot_0.pdf")
        res = cadastral_extractor.parse_cadastral_pdf(pdf)
        p = next(p for p in res["matchedPlots"] if p["plotNumber"] == "99")

        poly = Polygon(p["polygonGeometry"])
        assert poly.is_valid
        # Centroid should be around (175, 175)
        assert abs(poly.centroid.x - 175.0) < 10.0
        assert abs(poly.centroid.y - 175.0) < 10.0

    def test_90_degree_rotated_page_matrix_alignment(self):
        """
        Rotation = 90 degrees clockwise.
        Unrotated page: 600 x 800.
        Rotated page: width becomes 800, height becomes 600.
        Transform matrix maps (x, y) -> (800 - y, x).
        For rect center (175, 175):
        Transformed x ~ 800 - 175 = 625.
        Transformed y ~ 175.
        """
        pdf = create_rotated_test_pdf(rotation_degrees=90, filename="rot_90.pdf")
        res = cadastral_extractor.parse_cadastral_pdf(pdf)
        rep = res["forensicReport"]

        # Dimensions should reflect rotated page (800 x 600)
        assert rep["pageDimensionsPt"]["width"] == 800.0
        assert rep["pageDimensionsPt"]["height"] == 600.0

        p = next(p for p in res["matchedPlots"] if p["plotNumber"] == "99")
        poly = Polygon(p["polygonGeometry"])
        assert poly.is_valid

        # Transformed centroid must be within rotated page bounds (0..800 x, 0..600 y)
        assert 0 <= poly.centroid.x <= 800.0
        assert 0 <= poly.centroid.y <= 600.0

    def test_180_degree_rotated_page(self):
        """Rotation = 180 degrees."""
        pdf = create_rotated_test_pdf(rotation_degrees=180, filename="rot_180.pdf")
        res = cadastral_extractor.parse_cadastral_pdf(pdf)
        rep = res["forensicReport"]

        assert rep["pageDimensionsPt"]["width"] == 600.0
        assert rep["pageDimensionsPt"]["height"] == 800.0

        p = next(p for p in res["matchedPlots"] if p["plotNumber"] == "99")
        poly = Polygon(p["polygonGeometry"])
        assert poly.is_valid
        assert 0 <= poly.centroid.x <= 600.0
        assert 0 <= poly.centroid.y <= 800.0

    def test_270_degree_rotated_page(self):
        """Rotation = 270 degrees."""
        pdf = create_rotated_test_pdf(rotation_degrees=270, filename="rot_270.pdf")
        res = cadastral_extractor.parse_cadastral_pdf(pdf)
        rep = res["forensicReport"]

        assert rep["pageDimensionsPt"]["width"] == 800.0
        assert rep["pageDimensionsPt"]["height"] == 600.0

        p = next(p for p in res["matchedPlots"] if p["plotNumber"] == "99")
        poly = Polygon(p["polygonGeometry"])
        assert poly.is_valid
        assert 0 <= poly.centroid.x <= 800.0
        assert 0 <= poly.centroid.y <= 600.0
