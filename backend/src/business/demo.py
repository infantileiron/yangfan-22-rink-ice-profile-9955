from random import Random

STRIPS = (("E", "东侧"), ("M", "中线"), ("W", "西侧"))
HISTORY_DEPTHS = (1.7, 2.1)


def point(code, split, scan, strip, cell, primary, secondary):
    return {
        "sample_id": f"SW-{code}",
        "split": split,
        "scan_id": scan,
        "strip": strip,
        "cell": cell,
        "delta_mm": round(primary, 3),
        "repeat_mm": round(secondary, 3),
    }


def demo_rows():
    rng = Random(2292026)
    rows = []
    for scan_index in range(1, 6):
        split = "拟合" if scan_index < 4 else "留出"
        scan = f"SW-1129-H{scan_index:02}"
        for strip_code, strip in STRIPS:
            for cell in range(1, 17):
                typical_height = min(2.1, rng.lognormvariate(-1.2, 0.85)) - 0.43
                primary = typical_height + rng.gauss(0, 0.024)
                secondary = typical_height + rng.gauss(0, 0.024)
                rows.append(point(f"H{scan_index:02}-{strip_code}{cell:02}", split, scan, strip, cell, primary, secondary))

    readings = {
        "E": ((0.10, 0.12), (1.92, 1.90), (1.55, 1.60), (-0.83, -0.81), (2.1, 2.06)),
        "M": ((0.19, 0.13), (1.20, 0.46), (0.03, 0.06), (1.55, 1.54), (1.70, 1.67)),
        "W": ((0.03, 0.05), (-0.62, -0.66), (0.15, 0.17), (1.38, 1.43), (-0.21, -0.24)),
    }
    for strip_code, strip in STRIPS:
        for cell, (primary, secondary) in enumerate(readings[strip_code], 1):
            rows.append(point(f"N-{strip_code}{cell:02}", "待排程", "SW-1129-N", strip, cell, primary, secondary))
    return rows


def demo_history_rows():
    """Signed passes from previous nights, whole segments marked fit or holdout.

    The after-scrape height follows ``before - depth + 0.05`` with a small
    deterministic measurement wobble, so a depth of 1.7 mm lands every pass
    safely between the -0.55 mm low-pit line and the 0.35 mm scrape line while
    2.1 mm over-cuts the taller segments into the low line.
    """
    rng = Random(2292027)
    layout = (
        ("SW-1127-H01", "拟合", (("东侧", 2, 4, 1.7), ("中线", 7, 9, 1.7), ("西侧", 11, 14, 2.1))),
        ("SW-1127-H02", "拟合", (("东侧", 21, 24, 2.1), ("中线", 6, 8, 1.7), ("西侧", 30, 32, 1.7))),
        ("SW-1127-H03", "拟合", (("东侧", 40, 42, 1.7), ("中线", 18, 21, 2.1), ("西侧", 50, 52, 1.7))),
        ("SW-1128-H04", "留出", (("东侧", 60, 63, 1.7), ("中线", 25, 27, 2.1), ("西侧", 70, 73, 1.7))),
        ("SW-1128-H05", "留出", (("东侧", 80, 82, 1.7), ("中线", 33, 35, 1.7), ("西侧", 88, 91, 2.1))),
    )
    rows = []
    for scan, split, passes in layout:
        for strip, start, end, depth in passes:
            pass_id = f"{scan[-3:]}-{strip[0]}{start:02d}"
            for cell in range(start, end + 1):
                before = round(rng.uniform(0.55, 1.15), 3)
                after = round(before - depth + 0.05 + rng.uniform(-0.05, 0.05), 3)
                rows.append({
                    "receipt_id": f"{pass_id}-{cell:03d}",
                    "pass_id": pass_id,
                    "split": split,
                    "scan_id": scan,
                    "strip": strip,
                    "from_cell": start,
                    "through_cell": end,
                    "cell": cell,
                    "depth_mm": depth,
                    "before_mm": before,
                    "after_mm": after,
                })
    # A late pass backfilled only partway: the whole pass must stay out of the sample.
    rows.append({
        "receipt_id": "LATE-01-001", "pass_id": "LATE-01", "split": "拟合",
        "scan_id": "SW-1128-H06", "strip": "东侧", "from_cell": 100, "through_cell": 104,
        "cell": 100, "depth_mm": 1.7, "before_mm": 0.9, "after_mm": -0.75,
    })
    return rows
