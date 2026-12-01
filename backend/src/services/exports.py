from fastapi import HTTPException
from fastapi.responses import FileResponse, Response

from src.business.profile import PROFILE
from src.config.settings import ARTIFACTS, Session
from src.constants.workflow import Decision
from src.services import reviews, runs
from src.utils.csv_data import render_csv


def result_keys():
    return [column["key"] for column in PROFILE["result_columns"]]


def download(run_id):
    with Session() as db:
        run = runs.require(db, run_id)
        if not run.artifact:
            raise HTTPException(409, "计算完成后才能导出。")
        path = ARTIFACTS / run.artifact
        if not path.is_file():
            raise HTTPException(409, "找不到导出产物，请创建新的计算单。")
        return FileResponse(path, media_type="text/csv; charset=utf-8", filename=f"{run_id}-analysis.csv")


def blade_depth_download(run_id):
    with Session() as db:
        run = runs.require(db, run_id)
        plan = (run.result or {}).get("blade_depth")
        if not plan:
            raise HTTPException(409, "计算完成后才能导出刀深排法。")
        rows = []
        for arrangement in plan["plans"]:
            for segment in arrangement["segments"]:
                rows.append({
                    "arrangement": arrangement["name"],
                    "kind": "刮程段",
                    "scan_id": segment["scan_id"],
                    "strip": segment["strip"],
                    "from_cell": segment["from_cell"],
                    "through_cell": segment["through_cell"],
                    "depth_mm": segment["depth_mm"],
                    "residual_low_mm": segment["residual_low_mm"],
                    "residual_high_mm": segment["residual_high_mm"],
                    "sample_ids": " ".join(segment["sample_ids"]),
                    "reason": "",
                })
            for cell in arrangement["pending_cells"]:
                rows.append({
                    "arrangement": arrangement["name"],
                    "kind": "待复测格",
                    "scan_id": cell["scan_id"],
                    "strip": cell["strip"],
                    "from_cell": cell["cell"],
                    "through_cell": cell["cell"],
                    "depth_mm": "",
                    "residual_low_mm": "",
                    "residual_high_mm": "",
                    "sample_ids": cell["sample_id"],
                    "reason": cell["reason"],
                })
        keys = [
            "arrangement", "kind", "scan_id", "strip", "from_cell", "through_cell",
            "depth_mm", "residual_low_mm", "residual_high_mm", "sample_ids", "reason",
        ]
        contents = render_csv(rows, keys, protect=True)
        return Response(
            "\ufeff" + contents,
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{run_id}-blade-depth.csv"'},
        )


def signed_download(run_id):
    with Session() as db:
        run = runs.require(db, run_id)
        review = reviews.lookup(db, run_id)
        if review is None or review.decision != Decision.APPROVE.value:
            raise HTTPException(409, "复核员签发后才能下载交接单。")
        selected = set(review.samples)
        rows = [
            {**row, "reviewer": review.reviewer, "review_note": review.note}
            for row in run.result["rows"] if row["sample_id"] in selected
        ]
        contents = render_csv(rows, result_keys() + ["reviewer", "review_note"], protect=True)
        return Response(
            "\ufeff" + contents,
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{run_id}-handoff.csv"'},
        )
