from fastapi import APIRouter, Depends, HTTPException

from src.config.settings import Session
from src.routes.dependencies import current_account
from src.schemas.resources import review_view
from src.services import reviews
from src.services.runs import require

from .stencil import workshop_stencil

router = APIRouter()


@router.get("/domain/shadow-stencil/{run_id}", summary="读取按模拟时刻排序的影线放样单")
def read_stencil(run_id: str):
    with Session() as db:
        run = require(db, run_id)
        if run.status != "succeeded" or run.result is None:
            raise HTTPException(409, "计算完成后才能生成影线放样单。")
        stencil = workshop_stencil(run.result["rows"])
        simple_segments = stencil.pop("segments", [])
        review = reviews.lookup(db, run_id)
        return {
            "run_id": run.id,
            **stencil,
            # 优先返回含误差限、批次和状态的完整段报告。
            "segments": run.result.get("segments") or simple_segments,
            "stencil_segments": simple_segments,
            "review": review_view(review) if review else None,
        }


@router.get("/domain/segments/{run_id}", summary="读取跨正北方位段留出核验")
@router.get("/domain/shadow-stencil/{run_id}/segments", include_in_schema=False)
def read_segments(run_id: str, account=Depends(current_account)):
    with Session() as db:
        run = require(db, run_id)
        if run.status != "succeeded" or run.result is None:
            raise HTTPException(409, "计算完成后才能核验方位段。")
        review = reviews.lookup(db, run_id)
        return {
            "run_id": run.id,
            "segments": run.result.get("segments", []),
            "holdout_records": run.result.get("holdout_records", []),
            "review": review_view(review) if review else None,
        }
