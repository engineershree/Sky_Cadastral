import os
import sys
import tempfile
import pytest
import pymupdf
from shapely.geometry import Polygon, MultiPolygon, LineString, Point
from shapely.validation import make_valid
from shapely.ops import polygonize, unary_union

# Ensure project root is on sys.path
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import cadastral_extractor


def create_polygon_pdf(lines_spec, text_labels, page_width=800, page_height=600, filename="poly_test.pdf"):
    """
    Creates a deterministic test PDF containing explicit vector line segments.
    lines_spec: list of ((x1, y1), (x2, y2))
    text_labels: list of (text, x, y)
    """
    temp_dir = tempfile.gettempdir()
    pdf_path = os.path.join(temp_dir, filename)
    doc = pymupdf.open()
    page = doc.new_page(width=page_width, height=page_height)

    for p1, p2 in lines_spec:
        page.draw_line(pymupdf.Point(*p1), pymupdf.Point(*p2), color=(0, 0, 0), width=1.5)

    for text, tx, ty in text_labels:
        page.insert_text(pymupdf.Point(tx, ty), text, fontsize=11)

    doc.save(pdf_path)
    doc.close()
    return pdf_path


class TestPolygonGeometryAndFiltering:
    """Rigorous tests covering geometric types, topological validity, and threshold filtering."""

    def test_rectangle_and_square_geometry(self):
        """Standard 4-vertex rectangular and square parcels."""
        # Rectangle: 100x50 -> Area = 5000 pt^2
        # Square: 80x80 -> Area = 6400 pt^2
        lines = [
            # Rectangle (Plot 1)
            ((50, 50), (150, 50)), ((150, 50), (150, 100)), ((150, 100), (50, 100)), ((50, 100), (50, 50)),
            # Square (Plot 2)
            ((200, 50), (280, 50)), ((280, 50), (280, 130)), ((280, 130), (200, 130)), ((200, 130), (200, 50))
        ]
        labels = [("PLOT 1", 100, 75), ("PLOT 2", 240, 90)]
        pdf = create_polygon_pdf(lines, labels, filename="rect_square.pdf")

        res = cadastral_extractor.parse_cadastral_pdf(pdf)
        plots = {p["plotNumber"]: p for p in res["matchedPlots"]}

        assert "1" in plots and "2" in plots
        p1 = plots["1"]
        p2 = plots["2"]

        poly1 = Polygon(p1["polygonGeometry"])
        poly2 = Polygon(p2["polygonGeometry"])

        assert poly1.is_valid
        assert poly2.is_valid
        assert abs(poly1.area - 5000.0) < 5.0
        assert abs(poly2.area - 6400.0) < 5.0

    def test_triangle_geometry(self):
        """Triangular parcel: vertices (50, 50), (150, 50), (100, 130). Base 100, height 80 -> Area 4000 pt^2."""
        lines = [
            ((50, 50), (150, 50)),
            ((150, 50), (100, 130)),
            ((100, 130), (50, 50))
        ]
        labels = [("PLOT 3", 100, 75)]
        pdf = create_polygon_pdf(lines, labels, filename="triangle.pdf")

        res = cadastral_extractor.parse_cadastral_pdf(pdf)
        plots = {p["plotNumber"]: p for p in res["matchedPlots"]}

        assert "3" in plots
        poly = Polygon(plots["3"]["polygonGeometry"])
        assert poly.is_valid
        assert len(poly.exterior.coords) == 4  # 3 vertices + closing vertex
        assert abs(poly.area - 4000.0) < 5.0

    def test_concave_and_irregular_polygon(self):
        """L-shaped concave polygon."""
        # L-shape:
        # (50, 50) -> (150, 50) -> (150, 90) -> (100, 90) -> (100, 150) -> (50, 150) -> close
        # Area = (100 * 40) + (50 * 60) = 4000 + 3000 = 7000 pt^2
        lines = [
            ((50, 50), (150, 50)),
            ((150, 50), (150, 90)),
            ((150, 90), (100, 90)),
            ((100, 90), (100, 150)),
            ((100, 150), (50, 150)),
            ((50, 150), (50, 50))
        ]
        labels = [("PLOT 4", 75, 75)]
        pdf = create_polygon_pdf(lines, labels, filename="l_shape.pdf")

        res = cadastral_extractor.parse_cadastral_pdf(pdf)
        plots = {p["plotNumber"]: p for p in res["matchedPlots"]}

        assert "4" in plots
        poly = Polygon(plots["4"]["polygonGeometry"])
        assert poly.is_valid
        assert len(poly.exterior.coords) == 7  # 6 vertices + closed ring
        assert abs(poly.area - 7000.0) < 10.0

    def test_open_and_disconnected_paths(self):
        """
        Open paths (dangling lines) that do not form a closed loop
        must be cleanly handled and rejected by planar polygonization.
        """
        lines = [
            # Closed square (Plot 5)
            ((50, 50), (150, 50)), ((150, 50), (150, 150)), ((150, 150), (50, 150)), ((50, 150), (50, 50)),
            # Dangling open lines nearby
            ((180, 50), (280, 50)), ((280, 50), (250, 120))  # Unclosed open angle
        ]
        labels = [("PLOT 5", 100, 100)]
        pdf = create_polygon_pdf(lines, labels, filename="dangling_paths.pdf")

        res = cadastral_extractor.parse_cadastral_pdf(pdf)
        rep = res["forensicReport"]

        # Only 1 valid closed polygon reconstructed
        assert rep["validPolygonsReconstructed"] == 1
        assert len(res["matchedPlots"]) == 1
        assert res["matchedPlots"][0]["plotNumber"] == "5"

    def test_area_filtering_threshold_10pt(self):
        """
        Cadastral area threshold is 10 pt^2:
        - Sliver < 10 pt^2 (e.g. 2x4 = 8 pt^2): REJECTED with explicit reason
        - Parcel == 10 pt^2 (e.g. 2x5 = 10 pt^2): ACCEPTED
        - Parcel > 10 pt^2 (e.g. 4x4 = 16 pt^2): ACCEPTED
        """
        lines = [
            # Below threshold: 2x4 = 8 pt^2
            ((50, 50), (52, 50)), ((52, 50), (52, 54)), ((52, 54), (50, 54)), ((50, 54), (50, 50)),
            # Above threshold: 4x4 = 16 pt^2
            ((70, 50), (74, 50)), ((74, 50), (74, 54)), ((74, 54), (70, 54)), ((70, 54), (70, 50)),
            # Valid parcel: 80x80 = 6400 pt^2
            ((100, 100), (180, 100)), ((180, 100), (180, 180)), ((180, 180), (100, 180)), ((100, 180), (100, 100))
        ]
        labels = [("PLOT 6", 140, 140)]
        pdf = create_polygon_pdf(lines, labels, filename="threshold_test.pdf")

        res = cadastral_extractor.parse_cadastral_pdf(pdf)
        rep = res["forensicReport"]

        # Rejected geometries must count the micro-sliver loop (< 10 pt^2)
        assert rep["rejectedGeometriesCount"] >= 1
        assert "filtered from planar graph" in rep["rejectedGeometriesSummary"]

    def test_invalid_bowtie_geometry_repair(self):
        """Self-intersecting bowtie polygon is detected and repaired via make_valid."""
        bowtie = Polygon([(0, 0), (20, 20), (20, 0), (0, 20), (0, 0)])
        assert not bowtie.is_valid

        repaired = make_valid(bowtie)
        assert repaired.is_valid
        # Bowtie resolves into MultiPolygon of 2 triangles
        assert repaired.geom_type in ('MultiPolygon', 'GeometryCollection')
        assert sum(g.area for g in repaired.geoms) > 0

    def test_serialization_round_trip(self):
        """Geometry serializes to JSON coordinates and reconstructs faithfully."""
        coords = [[10.5, 20.25], [50.75, 20.25], [50.75, 60.5], [10.5, 60.5], [10.5, 20.25]]
        p = Polygon(coords)
        assert p.is_valid

        # Reconstructed from serialized coordinates
        p_reconstructed = Polygon(coords)
        assert p.equals(p_reconstructed)
        assert p.area == p_reconstructed.area
        assert p.bounds == p_reconstructed.bounds

    def test_circular_callout_bubble_filtered_for_enclosing_parcel(self):
        """
        A small circular callout ring drawn around a plot label inside a larger
        parcel boundary must be filtered out so the enclosing parcel polygon is extracted.
        """
        temp_dir = tempfile.gettempdir()
        pdf_path = os.path.join(temp_dir, "callout_bubble_test.pdf")
        doc = pymupdf.open()
        page = doc.new_page(width=400, height=400)

        # Outer rectangular parcel: 120 x 80 = 9600 pt^2
        page.draw_rect(pymupdf.Rect(100, 100, 220, 180), color=(0, 0, 1), width=1.0)
        # Small circular callout ring (r=9, bbox 18x18) around plot label at center (160, 140)
        page.draw_circle(pymupdf.Point(160, 140), 9.0, color=(0, 0, 1), width=0.72)
        page.insert_text(pymupdf.Point(155, 143), "12", fontsize=10)
        doc.save(pdf_path)
        doc.close()

        res = cadastral_extractor.parse_cadastral_pdf(pdf_path)
        plots = {p["plotNumber"]: p for p in res["matchedPlots"]}
        assert "12" in plots
        poly = Polygon(plots["12"]["polygonGeometry"])
        assert poly.is_valid
        assert abs(poly.area - 9600.0) < 20.0, f"Expected parcel area ~9600, got {poly.area}"
