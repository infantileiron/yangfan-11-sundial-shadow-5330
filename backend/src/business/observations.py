from collections import defaultdict
from dataclasses import dataclass

from .segments import arm_id_of, azimuth_segment, batch_id_of, trip_id_of, validate_trip_roles


@dataclass(frozen=True)
class ShadowPoint:
    sample_id: str
    minute: int
    azimuth: float
    pitch: float
    reference: float | None
    batch_id: str | None = None
    arm_id: str | None = None
    trip_id: str | None = None


def split_observations(rows):
    groups = defaultdict(list)
    validate_trip_roles(rows)
    for row in rows:
        minute = row["minute"]
        azimuth = row["azimuth_deg"] % 360
        reference = row["reference_deg"]
        split = row["split"]
        if int(minute) != minute:
            raise ValueError(f"{row['sample_id']} 的模拟分钟须为整数。")
        if (reference is None) != (split == "待放样"):
            raise ValueError("标定与留出点必须提供参考角，待放样点必须留空。")
        groups[split].append(
            ShadowPoint(
                row["sample_id"], int(minute), azimuth, row["pitch_deg"], reference,
                batch_id=batch_id_of(row), arm_id=arm_id_of(row), trip_id=trip_id_of(row),
            )
        )
    calibration, holdout, candidates = (groups[name] for name in ("标定", "留出", "待放样"))
    if len(calibration) < 36 or len(holdout) < 12 or not candidates:
        raise ValueError("至少需要 36 个标定点、12 个留出点与 1 个待放样点。")
    # 标定点仍须覆盖四个时间时段和四个方位段；留出缺段不能让整单失败，
    # 而要在段报告中标记 missing_holdout，并把该段待放样点判为返校。
    calibration_by_name = calibration
    if len({point.minute // 360 for point in calibration_by_name}) != 4:
        raise ValueError("标定测次须覆盖全部四个模拟时段（每段 6 小时）。")
    if len({azimuth_segment(point.azimuth) for point in calibration_by_name}) != 4:
        raise ValueError("标定测次须覆盖全部四个方位段（北段跨正北）。")
    if len({point.minute // 360 for point in holdout}) != 4:
        raise ValueError("留出测次须覆盖全部四个模拟时段（每段 6 小时）；缺少某个方位段时可在段结论中返校。")
    return calibration, holdout, candidates
