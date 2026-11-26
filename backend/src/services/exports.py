from fastapi import HTTPException
from fastapi.responses import FileResponse, Response

from src.business.profile import PROFILE
from src.config.settings import ARTIFACTS, Session
from src.constants.workflow import Decision
from src.schemas.resources import review_view, utc
from src.services import reviews, runs
from src.utils.csv_data import render_csv

_BOM = "﻿"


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


def _handoff_context(db, run_id):
    run = runs.require(db, run_id)
    review = reviews.lookup(db, run_id)
    if review is None or review.decision != Decision.APPROVE.value:
        raise HTTPException(409, "复核员签发后才能下载交接单。")
    selected = set(review.samples)
    invalid_segments = set(review.invalid_segments or [])
    active, blocked = [], []
    for row in run.result["rows"]:
        if row["sample_id"] not in selected:
            continue
        item = {
            **row,
            "reviewer": review.reviewer,
            "review_note": review.note,
            "signed_at": utc(review.created_at),
        }
        if row.get("segment") in invalid_segments:
            blocked.append({**item, "grant_status": "invalidated"})
        else:
            active.append({**item, "grant_status": "active"})
    return run, review, invalid_segments, active, blocked


def manifest(run_id):
    with Session() as db:
        run, review, invalid_segments, active, blocked = _handoff_context(db, run_id)
        segment_source = review.segment_reports or run.result.get("segments", [])
        selected_segments = {row.get("segment") for row in active + blocked}
        segments = []
        for segment in segment_source:
            if not isinstance(segment, dict) or segment.get("segment") not in selected_segments:
                continue
            code = segment.get("segment")
            item = {key: value for key, value in segment.items() if key not in ("records", "holdouts")}
            item["grant_status"] = "invalidated" if code in invalid_segments else "active"
            segments.append(item)
        return {
            "run_id": run.id,
            "review": review_view(review),
            "invalid_segments": sorted(invalid_segments),
            "segments": segments,
            "rows": active,
            "blocked_rows": blocked,
            "handoff": active,
        }


def signed_download(run_id):
    with Session() as db:
        run, review, invalid_segments, rows, blocked_rows = _handoff_context(db, run_id)
        blocked = [row["sample_id"] for row in blocked_rows]
        if not rows:
            detail = "签发方位段已因源数据复测超差全部失效；请重算合格并重签。"
            if invalid_segments:
                detail += f" 失效段：{'、'.join(sorted(invalid_segments))}。"
            raise HTTPException(409, detail)
        keys = result_keys() + ["reviewer", "review_note", "grant_status", "signed_at"]
        contents = render_csv(rows, keys, protect=True)
        headers = {"Content-Disposition": f'attachment; filename="{run_id}-handoff.csv"'}
        if invalid_segments:
            headers["X-Invalidated-Segments"] = ",".join(sorted(invalid_segments))
        return Response(
            _BOM + contents,
            media_type="text/csv",
            headers=headers,
        )
