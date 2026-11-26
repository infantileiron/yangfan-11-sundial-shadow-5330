from .angles import features, signed_delta
from .calibration import fit, model_snapshot
from .observations import split_observations
from .segments import (
    arm_id_of,
    azimuth_segment,
    batch_id_of,
    build_segment_reports,
)
from .stencil import correction_row


def analyze(rows, parameter):
    calibration, holdout, candidates = split_observations(rows)
    _, baseline_error = fit(calibration, holdout, periodic=False)
    model, periodic_error = fit(calibration, holdout, periodic=True)

    holdout_predictions = model.predict([features(point, periodic=True) for point in holdout])
    holdout_records = []
    for point, prediction in zip(holdout, holdout_predictions):
        prediction = float(prediction)
        target = signed_delta(point.azimuth, point.reference)
        residual = abs(prediction - target)
        # 与 angular_error 同口径；这里直接计算，避免 dataclass/参考角空值分支。
        error = abs((point.reference - (point.azimuth + prediction) + 180) % 360 - 180)
        holdout_records.append({
            "sample_id": point.sample_id,
            "segment": azimuth_segment(point.azimuth),
            "azimuth": point.azimuth,
            "target_correction_deg": round(float(target), 6),
            "predicted_correction_deg": round(prediction, 6),
            "residual_deg": round(float(residual), 6),
            "absolute_error_deg": round(float(error), 6),
            "error_deg": round(float(error), 6),
            "within_limit": float(error) <= float(parameter) + 1e-9,
            "batch_id": point.batch_id,
            "retest_batch": point.batch_id,
            "arm_id": point.arm_id,
        })
    segment_reports = build_segment_reports(holdout_records, parameter)
    segment_map = {report["segment"]: report for report in segment_reports}

    predictions = model.predict([features(point, periodic=True) for point in candidates])
    output = []
    for point, prediction in zip(candidates, predictions):
        seg = azimuth_segment(point.azimuth)
        output.append(correction_row(point, float(prediction), parameter, segment_map[seg]))
    output.sort(key=lambda row: (-abs(row["correction_deg"]), row["sample_id"]))
    rechecks = sum(row["decision"] == "转台返校" for row in output)
    blocked_segments = [
        report["segment"] for report in segment_reports if not report["qualified"]
    ]
    batches = sorted({
        batch for report in segment_reports for batch in report["batch_ids"]
    })
    arms = sorted({arm for group in (calibration, holdout, candidates) for p in group if (arm := p.arm_id)})
    fit_trips = sorted({p.trip_id for p in calibration if p.trip_id})
    holdout_trips = sorted({p.trip_id for p in holdout if p.trip_id})
    return {
        "summary": f"{len(output)} 条待放样影线，{rechecks} 条返校。",
        "rows": output,
        "segments": segment_reports,
        "blocked_segments": blocked_segments,
        "holdout_records": holdout_records,
        "retest_batches": batches,
        "arms": arms,
        "fit_trips": fit_trips,
        "holdout_trips": holdout_trips,
        "model_snapshot": model_snapshot(model, periodic=True),
        "metrics": [
            {"label": "原始分钟与方位角留出 MAE（°）", "value": round(baseline_error, 4)},
            {"label": "周期特征留出 MAE（°）", "value": round(periodic_error, 4)},
            {"label": "跨正北待放样点", "value": sum(row["crosses_north"] for row in output)},
        ],
        "notes": [
            "模拟时钟对应馆内投影灯顺序，整圈标定使用人工光源。",
            "旧标定可继续用于拟合；更换灯臂后，新灯臂各方位段须有留出点且全部在误差限内才可签发。",
            "同一测量趟次只归入拟合或留出；跨正北的 359° 与 0° 按同一北段核验。",
            "晚到复测按签发时冻结的模型验误差；源数据更新后，仅超差段的旧签发失效。",
        ],
    }
