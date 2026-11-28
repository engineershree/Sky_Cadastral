import pytest
import os
import sys

# Ensure project root is in path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../../')))

from cadastral_extractor import reconcile_plot_verification


class TestAreaReconciliationThresholds:
    """
    Independent unit tests for cadastral area reconciliation and verification status logic.
    Validates that:
    - Exact and near-exact matches are VERIFIED
    - Gross differences (50%, 100%) are GEOMETRY_MISMATCH and NEVER silently VERIFIED
    - Missing table records are UNVERIFIED_NO_TABLE_RECORD and NEVER treated as matches
    - Invalid, zero, or negative areas are rejected
    """

    def test_exact_area_match(self):
        status, official, diff = reconcile_plot_verification(200.0, 200.0, tolerance_sqm=5.0, tolerance_pct=0.10)
        assert status == "VERIFIED"
        assert official == 200.0
        assert diff == 0.0

    def test_small_area_difference_within_absolute_tolerance(self):
        # Diff = 3.0 sqm <= 5.0 sqm tolerance
        status, official, diff = reconcile_plot_verification(203.0, 200.0, tolerance_sqm=5.0, tolerance_pct=0.10)
        assert status == "VERIFIED"
        assert diff == 3.0

    def test_small_area_difference_within_percentage_tolerance(self):
        # 8% relative difference on a larger plot (1000 vs 1080 -> diff=80 > 5.0, but 80/1000 = 8% <= 10%)
        status, official, diff = reconcile_plot_verification(1080.0, 1000.0, tolerance_sqm=5.0, tolerance_pct=0.10)
        assert status == "VERIFIED"
        assert diff == 80.0

    def test_difference_just_above_absolute_threshold(self):
        # 5.5 sqm diff on a 50 sqm plot -> diff > 5.0 and 5.5/50 = 11% > 10%
        status, official, diff = reconcile_plot_verification(55.5, 50.0, tolerance_sqm=5.0, tolerance_pct=0.10)
        assert status == "GEOMETRY_MISMATCH"
        assert diff == 5.5

    def test_relative_difference_near_50_percent_fails(self):
        # 50% error (150 sqm calculated vs 100 sqm official) must NEVER be verified
        status, official, diff = reconcile_plot_verification(150.0, 100.0, tolerance_sqm=5.0, tolerance_pct=0.10)
        assert status == "GEOMETRY_MISMATCH"
        assert diff == 50.0

    def test_relative_difference_near_100_percent_fails(self):
        # 100% error (200 sqm calculated vs 100 sqm official) must NEVER be verified
        # This directly tests the defect where `diff_sqm / official_sqm <= 1.0` was allowed
        status, official, diff = reconcile_plot_verification(200.0, 100.0, tolerance_sqm=5.0, tolerance_pct=0.10)
        assert status == "GEOMETRY_MISMATCH"
        assert diff == 100.0

    def test_missing_official_table_record_is_unverified(self):
        # A plot without a table record in the source schedule must NOT be silently marked VERIFIED
        status, official, diff = reconcile_plot_verification(250.0, None, tolerance_sqm=5.0, tolerance_pct=0.10)
        assert status == "UNVERIFIED_NO_TABLE_RECORD"
        assert official == 250.0
        assert diff == 0.0

    def test_zero_official_area_is_invalid(self):
        status, official, diff = reconcile_plot_verification(200.0, 0.0, tolerance_sqm=5.0, tolerance_pct=0.10)
        assert status == "INVALID_MEASUREMENT"

    def test_negative_official_area_is_invalid(self):
        status, official, diff = reconcile_plot_verification(200.0, -100.0, tolerance_sqm=5.0, tolerance_pct=0.10)
        assert status == "INVALID_MEASUREMENT"

    def test_zero_or_negative_calculated_area_is_invalid_geometry(self):
        status, official, diff = reconcile_plot_verification(0.0, 200.0, tolerance_sqm=5.0, tolerance_pct=0.10)
        assert status == "INVALID_GEOMETRY"

        status_neg, _, _ = reconcile_plot_verification(-50.0, 200.0, tolerance_sqm=5.0, tolerance_pct=0.10)
        assert status_neg == "INVALID_GEOMETRY"
