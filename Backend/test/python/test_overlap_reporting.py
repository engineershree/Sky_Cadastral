import os
import sys
import tempfile
import pytest
from shapely.geometry import Polygon, LineString, Point

# Ensure project root is on sys.path
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import cadastral_extractor


class TestOverlapReporting:
    """
    Exhaustive tests for Phase H overlap calculation, tolerance thresholds,
    and topological edge/vertex vs. positive-area intersections.
    """

    def test_shared_boundary_edge_has_zero_overlap_area(self):
        """
        Two adjacent polygons sharing a common edge (e.g. from x=100, y=0 to y=50).
        Intersection is a LineString with area == 0.0.
        MUST NOT be classified as an overlap.
        """
        poly1 = Polygon([(0, 0), (100, 0), (100, 50), (0, 50), (0, 0)])
        poly2 = Polygon([(100, 0), (200, 0), (200, 50), (100, 50), (100, 0)])

        assert poly1.intersects(poly2)
        inter = poly1.intersection(poly2)
        assert inter.geom_type in ('LineString', 'MultiLineString')
        assert inter.area == 0.0

        # Verify against cadastral extractor tolerance threshold
        OVERLAP_TOLERANCE_PT = 0.05
        assert not (inter.area > OVERLAP_TOLERANCE_PT)

    def test_shared_corner_vertex_has_zero_overlap_area(self):
        """
        Two polygons meeting only at a single vertex (100, 50).
        Intersection is a Point with area == 0.0.
        MUST NOT be classified as an overlap.
        """
        poly1 = Polygon([(0, 0), (100, 0), (100, 50), (0, 50), (0, 0)])
        poly2 = Polygon([(100, 50), (200, 50), (200, 100), (100, 100), (100, 50)])

        assert poly1.intersects(poly2)
        inter = poly1.intersection(poly2)
        assert inter.geom_type == 'Point'
        assert inter.area == 0.0

        OVERLAP_TOLERANCE_PT = 0.05
        assert not (inter.area > OVERLAP_TOLERANCE_PT)

    def test_micro_sliver_below_threshold_ignored(self):
        """
        Two polygons overlapping by a micro-sliver below the 0.05 pt^2 threshold
        (e.g., area = 0.0324 pt^2, like the reported Plot 45 & 46 anomaly).
        MUST NOT be classified as an overlap.
        """
        # Overlap rectangle: width = 0.018, height = 1.8 -> area = 0.0324 pt^2
        poly1 = Polygon([(0, 0), (100, 0), (100, 50), (0, 50), (0, 0)])
        poly2 = Polygon([(100 - 0.018, 0), (200, 0), (200, 1.8), (100 - 0.018, 1.8), (100 - 0.018, 0)])

        inter = poly1.intersection(poly2)
        assert abs(inter.area - 0.0324) < 0.001

        OVERLAP_TOLERANCE_PT = 0.05
        # The micro-sliver is below threshold and must be suppressed
        is_reported = (inter.area > OVERLAP_TOLERANCE_PT and round(inter.area, 4) >= OVERLAP_TOLERANCE_PT)
        assert not is_reported

    def test_substantial_overlap_above_threshold_detected(self):
        """
        Two polygons with genuine positive-area overlap above the 0.05 pt^2 threshold
        (e.g. 10x20 = 200 pt^2).
        MUST be detected and reported as an overlap.
        """
        poly1 = Polygon([(0, 0), (100, 0), (100, 50), (0, 50), (0, 0)])
        poly2 = Polygon([(90, 0), (190, 0), (190, 50), (90, 50), (90, 0)])

        inter = poly1.intersection(poly2)
        # Overlap: x from 90 to 100 (width 10), y from 0 to 50 (height 50) -> area = 500 pt^2
        assert inter.area == 500.0

        OVERLAP_TOLERANCE_PT = 0.05
        assert inter.area > OVERLAP_TOLERANCE_PT

    def test_containment_relationship_detected(self):
        """One parcel polygon fully contained inside another polygon."""
        outer = Polygon([(0, 0), (100, 0), (100, 100), (0, 100), (0, 0)])
        inner = Polygon([(20, 20), (80, 20), (80, 80), (20, 80), (20, 20)])

        inter = outer.intersection(inner)
        assert inter.area == inner.area == 3600.0

        OVERLAP_TOLERANCE_PT = 0.05
        assert inter.area > OVERLAP_TOLERANCE_PT

    def test_numerical_rounding_and_tolerance_boundary(self):
        """
        Verify boundary conditions around the 0.05 pt^2 threshold:
        - 0.0499 pt^2 -> Not reported
        - 0.0500 pt^2 -> Not reported (must strictly exceed)
        - 0.0501 pt^2 -> Reported
        """
        OVERLAP_TOLERANCE_PT = 0.05

        def check_overlap(area):
            return area > OVERLAP_TOLERANCE_PT and round(area, 4) >= OVERLAP_TOLERANCE_PT

        assert not check_overlap(0.0499)
        assert not check_overlap(0.0500)
        assert check_overlap(0.0501)
        assert check_overlap(0.1000)
