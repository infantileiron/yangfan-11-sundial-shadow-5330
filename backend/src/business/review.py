"""段级签发规则的业务别名；数据库流程在 src.services.reviews。"""
from .segments import (
    build_segment_reports,
    failed_segments,
    merge_invalid_segments,
)
from .stencil import filter_active_handoff_rows

APPROVE = "approve"
HOLD = "hold"


def approvable_segments(segment_reports):
    return [report["segment"] for report in segment_reports if report.get("qualified")]


def validate_segment_signoff(segment_reports, selected_segments):
    report_map = {report["segment"]: report for report in segment_reports}
    blocked = []
    for segment in selected_segments:
        report = report_map.get(segment)
        if report is None or not report.get("qualified"):
            blocked.append(segment)
    return {
        "ok": not blocked,
        "blocked_segments": blocked,
        "approvable_segments": approvable_segments(segment_reports),
    }


__all__ = [
    "APPROVE", "HOLD", "build_segment_reports", "failed_segments",
    "merge_invalid_segments", "filter_active_handoff_rows",
    "approvable_segments", "validate_segment_signoff",
]
