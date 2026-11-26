"""晚到复测与段级签发规则的无框架入口。"""
from .segments import (
    azimuth_segment,
    build_segment_reports,
    evaluate_records_against_snapshot,
    evaluate_segments,
    failed_segments,
    merge_invalid_segments,
    predict_with_signed_model,
    segment_of,
    snapshot_predict,
)
from .stencil import filter_active_handoff_rows

__all__ = [
    "azimuth_segment",
    "segment_of",
    "build_segment_reports",
    "evaluate_segments",
    "evaluate_records_against_snapshot",
    "failed_segments",
    "merge_invalid_segments",
    "predict_with_signed_model",
    "snapshot_predict",
    "filter_active_handoff_rows",
    "verify_retest_batch",
]


def verify_retest_batch(records, signed_result, tolerance=None, batch_id=None):
    """用一次签发计算结果中的模型快照核验整批复测。"""
    snapshot = (signed_result or {}).get("model_snapshot")
    if not snapshot:
        raise ValueError("签发结果缺少 model_snapshot，无法按签发时模型核验。")
    limit = signed_result.get("parameter", tolerance) if isinstance(signed_result, dict) else tolerance
    if limit is None:
        limit = tolerance if tolerance is not None else 2.5
    return evaluate_records_against_snapshot(records, snapshot, limit, batch_id)
