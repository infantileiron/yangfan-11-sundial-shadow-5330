from .angles import clock_label, display_azimuth
from .segments import SEGMENT_NAMES, azimuth_segment, evaluate_segments, segment_of


def correction_row(point, correction, tolerance, segment_report=None):
    corrected = point.azimuth + correction
    segment = azimuth_segment(point.azimuth)
    report = segment_report or {}
    segment_qualified = bool(report.get("qualified", True))
    threshold_recheck = abs(correction) >= tolerance
    if threshold_recheck:
        decision = "转台返校"
        reason = "修正量达到返校阈值"
    elif not segment_qualified:
        decision = "转台返校"
        reason = report.get("reason") or "所在方位段缺少合格留出验证"
    else:
        decision = "按角放样"
        reason = "修正量和方位段留出误差均在限内"
    batches = report.get("batch_ids") or []
    batch_text = "；".join(batches)
    return {
        "sample_id": point.sample_id,
        "trip_id": getattr(point, "trip_id", None),
        "clock": clock_label(point.minute),
        "original_deg": display_azimuth(point.azimuth),
        "corrected_deg": display_azimuth(corrected),
        "correction_deg": round(float(correction), 3),
        "crosses_north": bool(not 0 <= corrected < 360),
        "segment": segment,
        "segment_id": segment,
        "segment_code": segment,
        "azimuth_segment": segment,
        "segment_index": {"N":0,"E":1,"S":2,"W":3}.get(segment),
        "quadrant": int(point.azimuth // 90),
        "legacy_quadrant": int(point.azimuth // 90),
        "segment_name": SEGMENT_NAMES[segment],
        "segment_label": SEGMENT_NAMES[segment],
        "short_name": {"N":"北","E":"东","S":"南","W":"西"}.get(segment),
        "direction": {"N":"北","E":"东","S":"南","W":"西"}.get(segment),
        "方位段": SEGMENT_NAMES[segment],
        "segment_status": report.get("status", "qualified"),
        "segment_qualified": segment_qualified,
        "retest_batch": batch_text,
        "retest_batches": batches,
        "retest_batch_id": batch_text,
        "retest_batch_ids": batch_text,
        "batch_id": batch_text,
        "复测批次": batch_text,
        "decision": decision,
        "decision_reason": reason,
    }


def workshop_stencil(rows):
    stencil = sorted(rows, key=lambda row: (row["clock"], row["sample_id"]))
    return {
        "layout": [row for row in stencil if row["decision"] == "按角放样"],
        "recheck": [row for row in stencil if row["decision"] == "转台返校"],
        "north_crossings": [row["sample_id"] for row in stencil if row["crosses_north"]],
        "segments": _stencil_segments(stencil),
        "angle_unit": "degree_clockwise_from_north",
    }


def _stencil_segments(rows):
    result = {}
    for row in rows:
        segment = row.get("segment") or azimuth_segment(row["original_deg"])
        item = result.setdefault(segment, {
            "segment": segment,
            "segment_name": row.get("segment_name") or SEGMENT_NAMES[segment],
            "layout": [],
            "recheck": [],
            "retest_batches": set(),
        })
        item["layout" if row["decision"] == "按角放样" else "recheck"].append(row["sample_id"])
        for batch in row.get("retest_batches") or []:
            item["retest_batches"].add(batch)
    segments = []
    for code, item in sorted(result.items()):
        batches = sorted(item["retest_batches"])
        segments.append({
            "segment": code,
            "segment_name": item["segment_name"],
            "layout": item["layout"],
            "recheck": item["recheck"],
            "retest_batches": batches,
            "retest_batch": "；".join(batches),
        })
    return segments


def filter_active_handoff_rows(rows, invalid_segments):
    """按段失效状态过滤交接行，返回 (有效行, 失效行)。"""
    blocked_segments = set(invalid_segments or [])
    active, blocked = [], []
    for row in rows:
        target = blocked if row.get("segment") in blocked_segments else active
        target.append(row)
    return active, blocked
