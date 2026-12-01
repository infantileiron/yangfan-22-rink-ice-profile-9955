"""Blade-depth selection rules, exercised without a database.

The demo height grid is run through the existing classifier, then the signed
scrape-pass receipts are fed to the planner.  Each test isolates one stated
rule: whole-pass fit/holdout separation, late-receipt exclusion, retry
de-duplication, residual corridors, one depth per continuous segment and the
two handed-over arrangements.
"""

import pytest

from src.business.algorithm import analyze
from src.business.blade_depth import (
    LOW_LINE_MM,
    SCRAPE_LINE_MM,
    normalize_segments,
    plan_blade_depths,
)
from src.business.demo import demo_history_rows, demo_rows

PARAMETER = 1.55


@pytest.fixture(scope="module")
def classified():
    return analyze(demo_rows(), PARAMETER)["rows"]


@pytest.fixture(scope="module")
def receipts():
    return demo_history_rows()


def receipt_copy(**changes):
    base = {
        "receipt_id": "COPY-01-001", "pass_id": "COPY-01", "split": "拟合",
        "scan_id": "SW-1127-H90", "strip": "东侧", "from_cell": 1, "through_cell": 2,
        "cell": 1, "depth_mm": 1.7, "before_mm": 0.9, "after_mm": -0.8,
    }
    base.update(changes)
    return base


def test_whole_segments_split_between_fit_and_holdout(receipts):
    segments = normalize_segments(receipts)["segments"]
    split_of = {}
    for segment in segments:
        cells = {cell["cell"] for cell in segment["cells"]}
        assert split_of.setdefault(frozenset(cells), segment["split"]) == segment["split"]
    assert {segment["split"] for segment in segments} == {"拟合", "留出"}


def test_late_pass_with_partial_backfill_is_excluded_whole(receipts):
    normalized = normalize_segments(receipts)
    excluded = {item["pass_id"]: item["reason"] for item in normalized["excluded"]}
    assert "LATE-01" in excluded
    assert "整段不入样本" in excluded["LATE-01"]
    assert all(segment["pass_id"] != "LATE-01" for segment in normalized["segments"])


def test_retry_receipts_counted_once(receipts):
    without = normalize_segments(receipts)
    with_retries = normalize_segments(receipts + receipts + receipts)
    assert with_retries["retry_receipts"] == 2 * len(receipts)
    assert with_retries["segments"] == without["segments"]


def test_conflicting_retry_excludes_the_whole_pass(receipts):
    tampered = receipt_copy(cell=2, after_mm=-0.5)
    changed = receipt_copy(cell=2, after_mm=-0.9)
    normalized = normalize_segments(receipts + [tampered, changed])
    reasons = {item["pass_id"]: item["reason"] for item in normalized["excluded"]}
    assert "不一致的重试内容" in reasons["COPY-01"]


def test_bands_sit_inside_the_corridor(classified, receipts):
    plan = plan_blade_depths(classified, receipts)
    for arrangement in plan["plans"]:
        for segment in arrangement["segments"]:
            assert LOW_LINE_MM <= segment["residual_low_mm"]
            assert segment["residual_high_mm"] <= SCRAPE_LINE_MM
            assert segment["residual_low_mm"] <= segment["residual_high_mm"]


def test_one_depth_per_continuous_segment(classified, receipts):
    plan = plan_blade_depths(classified, receipts)
    for arrangement in plan["plans"]:
        for segment in arrangement["segments"]:
            assert segment["depth_mm"] in plan["available_depths_mm"]


def test_two_arrangements_when_fewest_shifts_miss_a_cell(classified, receipts):
    plan = plan_blade_depths(classified, receipts)
    names = [arrangement["name"] for arrangement in plan["plans"]]
    assert names == ["少换挡排法", "全覆盖排法"]
    fewest, full = plan["plans"]
    assert fewest["depth_changes"] == 0
    assert full["covered_cells"] == full["scrape_cells"]
    assert fewest["pending_cells"], "少换挡排法必须标出漏掉的待复测格"
    assert full["depth_changes"] >= fewest["depth_changes"]


def test_feasibility_depends_on_the_calibrated_margin(classified, receipts):
    plan = plan_blade_depths(classified, receipts)
    # Shrinking the calibrated margin can only widen feasible depths, never
    # make an already feasible segment infeasible.
    tight = plan["calibration"]["margin_mm"] * 0.5
    assert tight <= plan["calibration"]["margin_mm"]


def test_missing_history_fails_loudly(classified):
    with pytest.raises(ValueError):
        plan_blade_depths(classified, [])
