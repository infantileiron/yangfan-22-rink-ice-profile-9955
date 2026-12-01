"""Pick one blade depth for each uninterrupted scrape segment.

History comes from signed scrape passes: every cell carries the actual blade
depth and the same-cell height measured before and after the pass.  Whole
passes (segments) are assigned to fit or holdout; no pass contributes cells to
both sides.  A linear residual model is fitted on fit segments and the
prediction band is calibrated with the worst absolute error on holdout
segments.

Only blade depths whose calibrated residual band lies completely between the
low-pit line and the scrape line are usable.  One continuous segment always
receives a single depth.  When the fewest-shift arrangement would leave a
scrape-able segment out, two arrangements are handed over: the fewest-shift
one and a full-coverage one, both annotated with residual bands and cells that
still need a repeat measurement.
"""

from collections import defaultdict
from itertools import groupby

import numpy as np

from .passes import STRIP_ORDER
from .reinspection import LOW_POINT_MM, MIN_SCRAPE_MM, SCRAPE

FIT = "拟合"
HOLDOUT = "留出"

# Residuals must stay strictly inside this corridor: below the low-pit line the
# pass would cut a high point into a hollow, above the scrape line another
# scrape pass would still be required.
LOW_LINE_MM = LOW_POINT_MM
SCRAPE_LINE_MM = MIN_SCRAPE_MM

MIN_FIT_SEGMENTS = 2
MIN_FIT_CELLS = 6
MIN_HOLDOUT_SEGMENTS = 1
MIN_HOLDOUT_CELLS = 3

EPSILON = 1e-9


def _cell_number(value, label, pass_id):
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"刮程段 {pass_id} 的{label}不是数字。") from exc
    if not np.isfinite(number) or not number.is_integer():
        raise ValueError(f"刮程段 {pass_id} 的{label}必须是整数。")
    return int(number)


def _signed_reading(row):
    return {
        "receipt_id": str(row["receipt_id"]),
        "pass_id": str(row["pass_id"]),
        "split": str(row["split"]),
        "scan_id": str(row["scan_id"]),
        "strip": str(row["strip"]),
        "from_cell": _cell_number(row["from_cell"], "段起格", row["pass_id"]),
        "through_cell": _cell_number(row["through_cell"], "段止格", row["pass_id"]),
        "cell": _cell_number(row["cell"], "格号", row["pass_id"]),
        "depth_mm": float(row["depth_mm"]),
        "before_mm": float(row["before_mm"]),
        "after_mm": float(row["after_mm"]),
    }


def normalize_segments(rows):
    """Collapse receipt retries and split signed passes into usable segments.

    A retry keeps the same receipt number and is counted once.  A pass whose
    after-scrape readings have not been backfilled for the whole cell range is
    excluded as a whole; it never contributes a partial sample.  Conflicting
    metadata or conflicting after-scrape values also exclude the whole pass.
    """
    unique = {}
    retries = 0
    conflicting_receipts = set()
    for row in rows:
        receipt = _signed_reading(row)
        receipt_id = receipt["receipt_id"]
        if receipt_id in unique:
            retries += 1
            if unique[receipt_id] != receipt:
                conflicting_receipts.add(receipt_id)
            continue
        unique[receipt_id] = receipt

    grouped = defaultdict(list)
    malformed = {}
    for receipt_id, receipt in unique.items():
        pass_id = receipt["pass_id"]
        if receipt_id in conflicting_receipts:
            malformed.setdefault(pass_id, "同一回执号出现不一致的重试内容，整段不入样本")
            continue
        try:
            if not receipt["scan_id"] or not receipt["strip"]:
                raise ValueError(f"刮程段 {pass_id} 缺少测次或条带。")
            if receipt["split"] not in (FIT, HOLDOUT):
                raise ValueError(f"刮程段 {pass_id} 的用途应为拟合或留出。")
            if receipt["depth_mm"] <= 0:
                raise ValueError(f"刮程段 {pass_id} 的实际刀深必须大于 0。")
            if receipt["from_cell"] > receipt["through_cell"]:
                raise ValueError(f"刮程段 {pass_id} 的起格晚于止格。")
            if not receipt["from_cell"] <= receipt["cell"] <= receipt["through_cell"]:
                raise ValueError(f"刮程段 {pass_id} 的格号落在段范围之外。")
        except ValueError as exc:
            malformed[pass_id] = str(exc)
            continue
        grouped[pass_id].append(receipt)

    segments = []
    excluded = []
    seen_passes = sorted({receipt["pass_id"] for receipt in unique.values()})
    for pass_id in seen_passes:
        receipts = grouped.get(pass_id, [])
        if pass_id in malformed:
            excluded.append({"pass_id": pass_id, "reason": malformed[pass_id]})
            continue
        header = receipts[0]
        signature = (
            header["split"], header["scan_id"], header["strip"],
            header["from_cell"], header["through_cell"], round(header["depth_mm"], 6),
        )
        if any(
            (row["split"], row["scan_id"], row["strip"], row["from_cell"],
             row["through_cell"], round(row["depth_mm"], 6)) != signature
            for row in receipts
        ):
            excluded.append({"pass_id": pass_id, "reason": "同一刮程段的用途、测次、条带、格范围或实际刀深不一致"})
            continue

        cells = {}
        conflict = False
        for row in receipts:
            existing = cells.get(row["cell"])
            if existing is None:
                cells[row["cell"]] = row
            elif (
                abs(existing["before_mm"] - row["before_mm"]) > EPSILON
                or abs(existing["after_mm"] - row["after_mm"]) > EPSILON
            ):
                conflict = True
                break
        if conflict:
            excluded.append({"pass_id": pass_id, "reason": "同一格出现不一致的刮后回执"})
            continue

        expected = set(range(header["from_cell"], header["through_cell"] + 1))
        if set(cells) != expected:
            missing = sorted(expected - set(cells))
            excluded.append({
                "pass_id": pass_id,
                "reason": f"刮后回执未补齐（缺格 {', '.join(map(str, missing))}），整段不入样本",
            })
            continue

        segments.append({
            "pass_id": pass_id,
            "split": header["split"],
            "scan_id": header["scan_id"],
            "strip": header["strip"],
            "from_cell": header["from_cell"],
            "through_cell": header["through_cell"],
            "depth_mm": round(header["depth_mm"], 6),
            "cells": [
                {
                    "cell": cell,
                    "before_mm": cells[cell]["before_mm"],
                    "after_mm": cells[cell]["after_mm"],
                }
                for cell in sorted(cells)
            ],
        })
    return {"segments": segments, "excluded": excluded, "retry_receipts": retries}


def _design(segments):
    features = []
    residual = []
    for segment in segments:
        for cell in segment["cells"]:
            features.append([1.0, cell["before_mm"], segment["depth_mm"]])
            residual.append(cell["after_mm"])
    return np.asarray(features, dtype=float), np.asarray(residual, dtype=float)


def _predict(coefficients, before_mm, depth_mm):
    return float(coefficients[0] + coefficients[1] * before_mm + coefficients[2] * depth_mm)


def fit_and_calibrate(segments):
    """Fit the residual model on fit passes and calibrate on holdout passes."""
    fit = [segment for segment in segments if segment["split"] == FIT]
    holdout = [segment for segment in segments if segment["split"] == HOLDOUT]
    fit_cells = sum(len(segment["cells"]) for segment in fit)
    holdout_cells = sum(len(segment["cells"]) for segment in holdout)
    if len(fit) < MIN_FIT_SEGMENTS or fit_cells < MIN_FIT_CELLS:
        raise ValueError(
            f"拟合刮程段至少需要 {MIN_FIT_SEGMENTS} 段、{MIN_FIT_CELLS} 个补齐的格，"
            f"当前为 {len(fit)} 段、{fit_cells} 格。"
        )
    if len(holdout) < MIN_HOLDOUT_SEGMENTS or holdout_cells < MIN_HOLDOUT_CELLS:
        raise ValueError(
            f"留出刮程段至少需要 {MIN_HOLDOUT_SEGMENTS} 段、{MIN_HOLDOUT_CELLS} 个补齐的格，"
            f"当前为 {len(holdout)} 段、{holdout_cells} 格。"
        )
    fit_x, fit_y = _design(fit)
    coefficients, _, rank, _ = np.linalg.lstsq(fit_x, fit_y, rcond=None)
    if rank < fit_x.shape[1] or not np.isfinite(coefficients).all():
        raise ValueError("已签刮程的刮前高差或实际刀深变化不足，无法拟合余高。")
    holdout_x, holdout_y = _design(holdout)
    errors = holdout_y - holdout_x @ coefficients
    margin = float(np.max(np.abs(errors)))
    if not np.isfinite(margin):
        raise ValueError("留出刮程段无法校准余高范围。")
    return {
        "coefficients": coefficients,
        "margin_mm": round(margin, 6),
        "fit_segments": len(fit),
        "fit_cells": fit_cells,
        "holdout_segments": len(holdout),
        "holdout_cells": holdout_cells,
    }


def _candidate_segments(rows):
    selected = sorted(
        (row for row in rows if row["decision"] == SCRAPE),
        key=lambda row: (row["scan_id"], STRIP_ORDER[row["strip"]], row["cell"]),
    )
    segments = []
    for _, strip_rows in groupby(selected, key=lambda row: (row["scan_id"], row["strip"])):
        cells = list(strip_rows)
        for _, group in groupby(enumerate(cells), key=lambda item: item[1]["cell"] - item[0]):
            members = [row for _, row in group]
            segments.append({
                "scan_id": members[0]["scan_id"],
                "strip": members[0]["strip"],
                "from_cell": members[0]["cell"],
                "through_cell": members[-1]["cell"],
                "cells": [
                    {
                        "sample_id": row["sample_id"],
                        "cell": int(row["cell"]),
                        "before_mm": float(row["mean_mm"]),
                    }
                    for row in members
                ],
            })
    return segments


def residual_band(segment, depth_mm, coefficients, margin_mm):
    values = [
        _predict(coefficients, cell["before_mm"], depth_mm)
        for cell in segment["cells"]
    ]
    return (
        float(round(min(values) - margin_mm, 4)),
        float(round(max(values) + margin_mm, 4)),
    )


def _usable(low_mm, high_mm):
    return low_mm >= LOW_LINE_MM - EPSILON and high_mm <= SCRAPE_LINE_MM + EPSILON


def _min_shift_assignment(feasible):
    """Fewest depth changes covering every scrape-able segment, in work order."""
    order = [index for index, options in enumerate(feasible) if options]
    if not order:
        return {}
    stages = []
    for index in order:
        if not stages:
            stages.append({depth: (0, None) for depth in feasible[index]})
            continue
        previous = stages[-1]
        current = {}
        for depth in feasible[index]:
            best = None
            for prior_depth, (changes, _) in previous.items():
                candidate = (changes + (prior_depth != depth), prior_depth)
                if best is None or candidate[0] < best[0]:
                    best = candidate
            current[depth] = best
        stages.append(current)
    final_depth = min(stages[-1], key=lambda depth: stages[-1][depth][0])
    assignment = {}
    depth = final_depth
    for position in range(len(order) - 1, -1, -1):
        assignment[order[position]] = depth
        if position:
            depth = stages[position][depth][1]
    return assignment


def _count_changes(candidates, assignment):
    depths = [
        assignment.get(index)
        for index in range(len(candidates))
        if assignment.get(index) is not None
    ]
    return sum(1 for previous, current in zip(depths, depths[1:]) if previous != current)


def _plan(name, candidates, feasible, assignment, coefficients, margin_mm):
    segments = []
    pending = []
    used = set()
    covered = 0
    for index, segment in enumerate(candidates):
        depth = assignment.get(index)
        if depth is None:
            reason = (
                "所有刀深的余高范围都无法完全落在低洼线与刮冰线之间，待复测"
                if not feasible[index]
                else "本排法未覆盖该可刮格，待复测确认"
            )
            for cell in segment["cells"]:
                pending.append({
                    "sample_id": cell["sample_id"],
                    "scan_id": segment["scan_id"],
                    "strip": segment["strip"],
                    "cell": cell["cell"],
                    "before_mm": round(cell["before_mm"], 4),
                    "candidate_depths_mm": feasible[index],
                    "reason": reason,
                })
            continue
        low_mm, high_mm = residual_band(segment, depth, coefficients, margin_mm)
        used.add(depth)
        covered += len(segment["cells"])
        segments.append({
            "scan_id": segment["scan_id"],
            "strip": segment["strip"],
            "from_cell": segment["from_cell"],
            "through_cell": segment["through_cell"],
            "depth_mm": depth,
            "residual_low_mm": low_mm,
            "residual_high_mm": high_mm,
            "sample_ids": [cell["sample_id"] for cell in segment["cells"]],
        })
    lows = [row["residual_low_mm"] for row in segments]
    highs = [row["residual_high_mm"] for row in segments]
    return {
        "name": name,
        "depth_changes": _count_changes(candidates, assignment),
        "depths_mm": sorted(used),
        "segments": segments,
        "pending_cells": pending,
        "covered_cells": covered,
        "scrape_cells": sum(len(segment["cells"]) for segment in candidates),
        "residual_low_mm": min(lows) if lows else None,
        "residual_high_mm": max(highs) if highs else None,
    }


def plan_blade_depths(rows, history_rows):
    """Return the calibrated depth arrangements for tonight's scrape segments."""
    if not history_rows:
        raise ValueError("已签刮程回执为空，无法选择刀深。")
    normalized = normalize_segments(history_rows)
    segments = normalized["segments"]
    calibration = fit_and_calibrate(segments)
    coefficients = calibration["coefficients"]
    margin_mm = calibration["margin_mm"]

    depths = sorted({segment["depth_mm"] for segment in segments})
    candidates = _candidate_segments(rows)
    if not candidates:
        raise ValueError("今晚没有连续的可刮格，无法选择刀深。")

    feasible = []
    for segment in candidates:
        options = []
        for depth in depths:
            low_mm, high_mm = residual_band(segment, depth, coefficients, margin_mm)
            if _usable(low_mm, high_mm):
                options.append(depth)
        feasible.append(options)

    total_cells = sum(len(segment["cells"]) for segment in candidates)
    feasible_cells = sum(
        len(candidates[index]["cells"])
        for index, options in enumerate(feasible)
        if options
    )

    coverage = {
        depth: sum(
            len(candidates[index]["cells"])
            for index, options in enumerate(feasible)
            if depth in options
        )
        for depth in depths
    }
    fewest_depth = sorted(depths, key=lambda depth: (-coverage[depth], depth))[0]
    fewest = {
        index: fewest_depth for index, options in enumerate(feasible)
        if fewest_depth in options
    }
    plans = [_plan("少换挡排法", candidates, feasible, fewest, coefficients, margin_mm)]

    missed = [index for index in range(len(candidates)) if feasible[index] and index not in fewest]
    if missed:
        full = _min_shift_assignment(feasible)
        plans.append(_plan("全覆盖排法", candidates, feasible, full, coefficients, margin_mm))

    calibration_text = (
        f"已签刮程按整段拟合 {calibration['fit_segments']} 段、留出 "
        f"{calibration['holdout_segments']} 段校准余量 {margin_mm:.3f} mm；"
    )
    if feasible_cells == 0:
        summary = (
            calibration_text
            + f"现有刀深都使余高范围越出 {LOW_LINE_MM:g}–{SCRAPE_LINE_MM:g} mm 走廊，"
            f"{total_cells} 个可刮格全部待复测。"
        )
    elif len(plans) == 1:
        summary = (
            calibration_text
            + f"单一刀深 {fewest_depth:g} mm 已覆盖全部 {total_cells} 个可刮格。"
        )
    elif missed:
        missed_cells = sum(len(candidates[index]["cells"]) for index in missed)
        summary = (
            calibration_text
            + f"少换挡排法用 {fewest_depth:g} mm 覆盖 {plans[0]['covered_cells']}/{total_cells} 格，"
            f"漏掉 {missed_cells} 格可刮格；全覆盖排法以 {plans[1]['depth_changes']} 次换挡覆盖全部 "
            f"{plans[1]['covered_cells']} 格，需复核两种排法。"
        )
    else:
        summary = (
            calibration_text
            + f"{total_cells} 个可刮格中有 {total_cells - feasible_cells} 格没有可行刀深，"
            f"少换挡排法覆盖 {plans[0]['covered_cells']}/{total_cells} 格，其余格待复测。"
        )

    return {
        "lines": {"low_mm": LOW_LINE_MM, "scrape_mm": SCRAPE_LINE_MM},
        "model": {
            "intercept_mm": round(float(coefficients[0]), 6),
            "before_coefficient": round(float(coefficients[1]), 6),
            "depth_coefficient": round(float(coefficients[2]), 6),
        },
        "calibration": {
            "fit_segments": calibration["fit_segments"],
            "fit_cells": calibration["fit_cells"],
            "holdout_segments": calibration["holdout_segments"],
            "holdout_cells": calibration["holdout_cells"],
            "margin_mm": margin_mm,
        },
        "available_depths_mm": depths,
        "retry_receipts": normalized["retry_receipts"],
        "excluded_segments": normalized["excluded"],
        "feasible_scrape_cells": feasible_cells,
        "scrape_cells": total_cells,
        "plans": plans,
        "summary": summary,
    }
