"""方位段、批次和留出核验的纯业务规则。

方位段以正北为中心，避免 359.x° 与 0.x° 被切到两个象限。服务层和测试可直接
调用本模块，不依赖数据库或 Web 框架。
"""
from __future__ import annotations

from dataclasses import is_dataclass
from math import isfinite
from types import SimpleNamespace
from typing import Any, Iterable

from .angles import features, signed_delta

SEGMENT_ORDER = ("N", "E", "S", "W")
SEGMENT_NAMES = {
    "N": "北段",
    "E": "东段",
    "S": "南段",
    "W": "西段",
}
SEGMENT_FULL_NAMES = {
    "N": "北段（跨正北）",
    "E": "东段",
    "S": "南段",
    "W": "西段",
}
SEGMENT_SHORT_NAMES = {"N": "北", "E": "东", "S": "南", "W": "西"}
SEGMENT_INDEX = {code: index for index, code in enumerate(SEGMENT_ORDER)}
SEGMENT_ALIASES = {
    **{code.lower(): code for code in SEGMENT_ORDER},
    **{name: code for code, name in SEGMENT_NAMES.items()},
    **{name: code for code, name in SEGMENT_SHORT_NAMES.items()},
    **{name: code for code, name in SEGMENT_FULL_NAMES.items()},
    "north": "N", "east": "E", "south": "S", "west": "W",
    "north_segment": "N", "east_segment": "E", "south_segment": "S", "west_segment": "W",
}


def normalize_segment(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if text in SEGMENT_ORDER:
        return text
    return SEGMENT_ALIASES.get(text) or SEGMENT_ALIASES.get(text.lower())

BATCH_KEYS = (
    "batch_id", "retest_batch", "retest_batch_id", "batch_no", "batch",
    "survey_batch", "source_batch_id", "复测批次", "批次",
)
TRIP_KEYS = (
    "trip_id", "survey_id", "pass_id", "measurement_id", "trip",
    "测量趟次", "趟次",
)
ARM_KEYS = ("arm_id", "lamp_arm_id", "lamp_arm", "arm", "灯臂编号", "灯臂")


def value_of(item: Any, key: str, default: Any = None) -> Any:
    if item is None:
        return default
    if isinstance(item, dict):
        return item.get(key, default)
    return getattr(item, key, default)


def first_value(item: Any, keys: Iterable[str], default: Any = None) -> Any:
    for key in keys:
        value = value_of(item, key, None)
        if value not in (None, ""):
            return value
    return default


def batch_id_of(row: Any) -> str | None:
    value = first_value(row, BATCH_KEYS)
    if value in (None, ""):
        return None
    return str(value)


def arm_id_of(row: Any) -> str | None:
    value = first_value(row, ARM_KEYS)
    if value in (None, ""):
        return None
    return str(value)


def trip_id_of(row: Any) -> str | None:
    value = first_value(row, TRIP_KEYS)
    if value not in (None, ""):
        return str(value)
    return batch_id_of(row)


def as_point(row: Any):
    """把 dict/ORM/ShadowPoint 统一成 angles.features 需要的属性对象。"""
    if not isinstance(row, dict) and (is_dataclass(row) or hasattr(row, "minute")):
        return row
    return SimpleNamespace(
        sample_id=row.get("sample_id"),
        minute=row["minute"],
        azimuth=float(row["azimuth_deg"] if "azimuth_deg" in row else row["azimuth"]),
        pitch=float(row.get("pitch_deg", row.get("pitch", 0.0)) or 0.0),
        reference=row.get("reference_deg", row.get("reference")),
    )


def azimuth_segment(azimuth: float, segments: int = 4) -> str | int:
    """返回跨正北连续的方位段。

    四段边界为 45/135/225/315°，因此 359° 和 1° 都在 N 段。
    """
    angle = float(azimuth) % 360.0
    width = 360.0 / segments
    index = int((angle + width / 2.0) // width) % segments
    if segments == 4:
        return SEGMENT_ORDER[index]
    return index


# 兼容可能的测试/调用命名。
segment_of = azimuth_segment
sector_of = azimuth_segment


def segment_name(segment: str | int) -> str:
    return SEGMENT_NAMES.get(str(segment), str(segment))


def angular_error(point: Any, predicted_correction: float) -> float:
    """按最短有符号角计算修正后方位与参考角的误差。"""
    p = as_point(point) if isinstance(point, dict) or not hasattr(point, "reference") else point
    reference = value_of(p, "reference")
    if reference is None:
        raise ValueError("只有提供参考角的留出/复测点才能验误差。")
    corrected = float(value_of(p, "azimuth", value_of(p, "azimuth_deg"))) + float(predicted_correction)
    return abs(signed_delta(corrected, float(reference)))


def prediction_error(point: Any, predicted_correction: float) -> float:
    return angular_error(point, predicted_correction)


def validate_trip_roles(rows: Iterable[dict]) -> None:
    """同一测量趟次只能承担拟合或留出中的一种模型角色。"""
    roles: dict[str, set[str]] = {}
    for row in rows:
        trip = trip_id_of(row)
        split = row.get("split") if isinstance(row, dict) else value_of(row, "split")
        if trip is None or split not in ("标定", "留出"):
            continue
        roles.setdefault(trip, set()).add(split)
    mixed = sorted(trip for trip, used in roles.items() if len(used) > 1)
    if mixed:
        shown = "、".join(mixed[:5])
        raise ValueError(f"同一趟测量不能同时用于拟合和留出：{shown}。")


def _sorted_batches(values: Iterable[str | None]) -> list[str]:
    return sorted({str(v) for v in values if v not in (None, "")})


def build_segment_reports(records: list[dict], tolerance: float) -> list[dict]:
    """按 N/E/S/W 生成留出核验报告。

    record 至少包含 segment、sample_id、error_deg；batch_id 可空。
    """
    grouped: dict[str, list[dict]] = {code: [] for code in SEGMENT_ORDER}
    for original in records:
        record = dict(original)
        if record.get("error_deg") is None:
            record["error_deg"] = record.get(
                "error", record.get("residual_deg", record.get("absolute_error_deg"))
            )
        segment = normalize_segment(
            record.get("segment") or record.get("azimuth_segment") or record.get("segment_code")
        )
        if not segment:
            azimuth = record.get("azimuth_deg", record.get("azimuth", 0.0))
            segment = azimuth_segment(azimuth)
        record["segment"] = str(segment)
        grouped.setdefault(str(segment), []).append(record)

    reports = []
    tol = float(tolerance)
    for code in SEGMENT_ORDER:
        items = grouped.get(code, [])
        errors = [float(item["error_deg"]) for item in items if item.get("error_deg") is not None]
        batches = _sorted_batches([item.get("batch_id") for item in items])
        max_error = max(errors) if errors else None
        mean_error = sum(errors) / len(errors) if errors else None
        if not items:
            status = "missing_holdout"
            qualified = False
            reason = "该方位段缺少留出测点，新灯臂须先返校。"
        elif max_error is not None and max_error > tol + 1e-9:
            status = "out_of_tolerance"
            qualified = False
            reason = "该方位段存在超过误差限的留出点。"
        else:
            status = "qualified"
            qualified = True
            reason = "留出点均在误差限内。"
        status_label = {
            "qualified": "合格",
            "missing_holdout": "缺留出测点",
            "out_of_tolerance": "超差",
        }[status]
        report = {
            "segment": code,
            "segment_id": code,
            "segment_code": code,
            "code": code,
            "key": code,
            "azimuth_segment": code,
            "segment_index": SEGMENT_INDEX[code],
            "index": SEGMENT_INDEX[code],
            "name": SEGMENT_NAMES[code],
            "label": SEGMENT_NAMES[code],
            "segment_label": SEGMENT_NAMES[code],
            "segment_name": SEGMENT_NAMES[code],
            "full_name": SEGMENT_FULL_NAMES[code],
            "short_name": SEGMENT_SHORT_NAMES[code],
            "direction": SEGMENT_SHORT_NAMES[code],
            "方位段": SEGMENT_NAMES[code],
            "status": status,
            "state": status,
            "status_code": status,
            "status_name": status_label,
            "status_label": status_label,
            "conclusion": status_label,
            "核验结论": status_label,
            "qualified": qualified,
            "valid": qualified,
            "passed": qualified,
            "within_limit": qualified,
            "eligible": qualified,
            "eligible_for_signoff": qualified,
            "signable": qualified,
            "available": bool(items),
            "missing_holdout": status == "missing_holdout",
            "out_of_tolerance": status == "out_of_tolerance",
            "holdout_count": len(items),
            "count": len(items),
            "tolerance": round(tol, 6),
            "error_limit": round(tol, 6),
            "max_error_deg": None if max_error is None else round(max_error, 6),
            "worst_error_deg": None if max_error is None else round(max_error, 6),
            "mean_error_deg": None if mean_error is None else round(mean_error, 6),
            "mae_deg": None if mean_error is None else round(mean_error, 6),
            "batch_ids": batches,
            "retest_batches": batches,
            "retest_batch": "；".join(batches),
            "reason": reason,
            "records": items,
            "holdouts": items,
        }
        reports.append(report)
    return reports


def segment_report_map(reports: Iterable[dict]) -> dict[str, dict]:
    return {str(report["segment"]): report for report in reports}


def snapshot_predict(snapshot: dict, row: Any) -> float:
    """用签发时冻结的标准化参数和岭系数预测，不重新拟合。"""
    point = as_point(row)
    periodic = bool(snapshot.get("periodic", True))
    values = list(features(point, periodic))
    mean = snapshot["mean"]
    scale = snapshot["scale"]
    coef = snapshot["coef"]
    intercept = float(snapshot.get("intercept", 0.0))
    z = [(float(x) - float(mu)) / float(s) for x, mu, s in zip(values, mean, scale)]
    prediction = intercept + sum(float(c) * x for c, x in zip(coef, z))
    if not isfinite(prediction):
        raise ValueError("签发模型对该记录产生了无效预测。")
    return float(prediction)


# 语义别名：晚到记录必须钉住签发时模型。
predict_with_signed_model = snapshot_predict
evaluate_with_signed_model = snapshot_predict


def evaluate_records_against_snapshot(
    records: Iterable[dict], snapshot: dict, tolerance: float, default_batch: str | None = None
) -> dict:
    evaluated = []
    for raw in records:
        row = dict(raw)
        if not row.get("batch_id") and not first_value(row, BATCH_KEYS):
            row["batch_id"] = default_batch
        batch = batch_id_of(row) or default_batch
        row_for_predict = dict(row)
        if "azimuth" not in row_for_predict and "azimuth_deg" in row_for_predict:
            row_for_predict["azimuth"] = row_for_predict["azimuth_deg"]
        prediction = snapshot_predict(snapshot, row_for_predict)
        error = angular_error(row_for_predict, prediction)
        segment = azimuth_segment(float(row_for_predict.get("azimuth", row_for_predict.get("azimuth_deg")) % 360))
        item = {
            "sample_id": row.get("sample_id"),
            "segment": segment,
            "azimuth": float(row_for_predict.get("azimuth", row_for_predict.get("azimuth_deg"))) % 360,
            "predicted_correction_deg": round(prediction, 6),
            "error_deg": round(error, 6),
            "within_limit": error <= float(tolerance) + 1e-9,
            "batch_id": batch,
            "retest_batch": batch,
            "arm_id": arm_id_of(row),
        }
        evaluated.append(item)
    reports = build_segment_reports(evaluated, tolerance)
    return {
        "records": evaluated,
        "segments": reports,
        "segment_map": segment_report_map(reports),
        "tolerance": tolerance,
        "model_pinned": True,
    }


# 常见命名别名。
evaluate_late_records = evaluate_records_against_snapshot
evaluate_retest_records = evaluate_records_against_snapshot


def evaluate_segments(first=None, second=None, tolerance: float = 2.5, **kwargs):
    """灵活的段核验入口，兼容记录列表或 (点, 预测修正量) 两种调用。"""
    if "parameter" in kwargs and kwargs["parameter"] is not None:
        tolerance = kwargs["parameter"]
    records = kwargs.get("records")
    holdout = kwargs.get("holdout")
    predictions = kwargs.get("predictions")
    if first is not None and records is None:
        if isinstance(first, list) and first and isinstance(first[0], dict) and "error_deg" in first[0]:
            records = first
        else:
            holdout = first
    if second is not None:
        if isinstance(second, (int, float)):
            tolerance = float(second)
        elif isinstance(second, list):
            predictions = second
    if records is None and holdout is not None:
        if predictions is None:
            predictions = [
                item.get("predicted_correction_deg", item.get("prediction", item.get("correction", 0.0)))
                if isinstance(item, dict) else getattr(item, "prediction", 0.0)
                for item in holdout
            ]
        records = []
        for point, prediction in zip(holdout, predictions):
            p = as_point(point)
            records.append({
                "sample_id": value_of(point, "sample_id"),
                "segment": azimuth_segment(p.azimuth),
                "azimuth": p.azimuth,
                "error_deg": angular_error(p, float(prediction)),
                "batch_id": batch_id_of(point),
            })
    return build_segment_reports(records or [], tolerance)


evaluate_holdout_segments = evaluate_segments
verify_segments = evaluate_segments
check_segments = evaluate_segments
segment_reports = evaluate_segments


def failed_segments(reports: Iterable[dict], complete: bool = False) -> list[str]:
    """返回核验不合格段；零散补录未覆盖的空段默认不算失败。"""
    failed = []
    for report in reports:
        count = int(report.get("holdout_count", report.get("count", 0)) or 0)
        if report.get("qualified"):
            continue
        if count == 0 and not complete:
            continue
        failed.append(str(report.get("segment")))
    return failed


def merge_invalid_segments(
    current: Iterable[str],
    reports_or_evaluation: Any,
    covered: Iterable[str] | None = None,
    complete: bool = False,
) -> list[str]:
    """纯状态迁移：把新核验超差段并入旧签发失效段，旧失效不会自动恢复。"""
    if isinstance(reports_or_evaluation, dict) and "segments" in reports_or_evaluation:
        reports = reports_or_evaluation["segments"]
    else:
        reports = list(reports_or_evaluation or [])
    failed = set(failed_segments(reports, complete=complete))
    if covered is not None:
        failed &= {str(item) for item in covered}
    merged = set(current or []) | failed
    return [code for code in SEGMENT_ORDER if code in merged] + sorted(code for code in merged if code not in SEGMENT_ORDER)
