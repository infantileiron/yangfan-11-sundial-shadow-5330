from fastapi import HTTPException
from sqlalchemy import select

from src.business.segments import evaluate_records_against_snapshot, trip_id_of
from src.constants.workflow import Decision, Stage
from src.models.dataset import Dataset
from src.models.review import Review
from src.models.run import Run
from src.models.base import utcnow
from src.schemas.resources import review_view
from src.services.audit import record


def holdout_rows(rows):
    return [
        row for row in rows
        if row.get("reference_deg") is not None and row.get("split") not in ("标定", "待放样")
    ]


def covered_segments(review, run):
    reports = review.segment_reports or []
    if isinstance(reports, dict):
        return set(reports.keys())
    segments = {item.get("segment") for item in reports if isinstance(item, dict) and item.get("segment")}
    if segments:
        return segments
    row_segments = {row["sample_id"]: row.get("segment") for row in (run.result or {}).get("rows", [])}
    return {row_segments[sample] for sample in (review.samples or []) if row_segments.get(sample)}


def apply_evaluation_to_review(db, review, run, evaluation, actor="system", source_id=None, complete=False):
    if review.decision != Decision.APPROVE.value:
        return []
    covered = covered_segments(review, run)
    segment_map = evaluation.get("segment_map") or {item["segment"]: item for item in evaluation.get("segments", [])}
    invalid = list(review.invalid_segments or [])
    newly_invalid = []
    updated_reports = []
    now = utcnow().isoformat()
    for report in review.segment_reports or []:
        if not isinstance(report, dict):
            continue
        segment = report.get("segment")
        current = segment_map.get(segment)
        new_report = dict(report)
        if segment in covered and current is not None:
            # 零散补录接口没有提供的段不能因“缺记录”被误作废；
            # 完整源数据更新则要求每个已签发段仍有留出点。
            if current.get("holdout_count", 0) == 0 and not complete:
                pass
            elif not current.get("qualified"):
                if segment not in invalid:
                    invalid.append(segment)
                    newly_invalid.append(segment)
                new_report["current_check"] = {
                    "status": current.get("status"),
                    "max_error_deg": current.get("max_error_deg"),
                    "batch_ids": current.get("batch_ids"),
                    "source_id": source_id,
                    "checked_at": now,
                }
        updated_reports.append(new_report)

    # 若签发时没有结构化段报告，仍按样本所在段失效。
    for segment in covered:
        current = segment_map.get(segment)
        if current is None:
            continue
        if current.get("holdout_count", 0) == 0 and not complete:
            continue
        if not current.get("qualified") and segment not in invalid:
            invalid.append(segment)
            newly_invalid.append(segment)

    if newly_invalid:
        review.invalid_segments = invalid
        review.segment_reports = updated_reports
        record(
            db, actor, "review_invalidated", run.id,
        )
    return newly_invalid


def evaluate_dataset_for_review(db, dataset, run, review, actor):
    snapshot = (run.result or {}).get("model_snapshot")
    if not snapshot:
        return None
    evaluation = evaluate_records_against_snapshot(
        holdout_rows(dataset.rows),
        snapshot,
        run.parameter,
        default_batch=f"DS-{str(dataset.checksum)[:12]}",
    )
    newly_invalid = apply_evaluation_to_review(
        db, review, run, evaluation, actor, dataset.id, complete=True
    )
    return {"evaluation": evaluation, "newly_invalid": newly_invalid}


def _related_dataset_ids(db, dataset):
    family = db.scalars(select(Dataset.id).where(
        (Dataset.name == dataset.name)
        | ((Dataset.source_key.is_not(None)) & (Dataset.source_key == (dataset.source_key or f"name:{dataset.name}")))
    )).all()
    ids = set(family)
    ids.add(dataset.id)

    new_samples = {str(row.get("sample_id")) for row in dataset.rows if row.get("sample_id")}
    candidates = db.scalars(select(Dataset).where(Dataset.id.not_in(ids))).all() if new_samples else []
    for old in candidates:
        old_samples = {str(row.get("sample_id")) for row in old.rows if row.get("sample_id")}
        common = old_samples & new_samples
        if len(common) >= 3 and len(common) / min(len(old_samples), len(new_samples)) >= 0.5:
            ids.add(old.id)
    return ids


def revalidate_source_update(db, dataset, actor="system"):
    """同名数据族或显式 source_key 更新后，立即作废超差段的旧签发。"""
    dataset_ids = _related_dataset_ids(db, dataset)
    runs = db.scalars(select(Run).where(Run.dataset_id.in_(dataset_ids), Run.status == Stage.SUCCEEDED.value)).all()
    affected = []
    for run in runs:
        review = db.scalar(select(Review).where(Review.run_id == run.id))
        if review is None:
            continue
        outcome = evaluate_dataset_for_review(db, dataset, run, review, actor)
        if outcome and outcome["newly_invalid"]:
            affected.append({
                "run_id": run.id,
                "review_id": review.id,
                "invalid_segments": outcome["newly_invalid"],
            })
    return affected


def evaluate_runtime_records(db, run, payload, actor):
    snapshot = (run.result or {}).get("model_snapshot")
    if not snapshot:
        raise HTTPException(409, "该计算单没有签发时冻结的模型，无法按旧模型验晚到复测。")
    records = payload.records or payload.rows
    try:
        if payload.csv:
            from src.business.profile import PROFILE
            from src.utils.csv_data import parse_csv
            records = parse_csv(payload.csv, PROFILE["columns"])
        if not records:
            raise ValueError("请提供至少一条晚到复测记录。")
        source_dataset = db.get(Dataset, run.dataset_id)
        source_rows = {str(row.get("sample_id")): row for row in (source_dataset.rows if source_dataset else [])}
        normalized_records = []
        for raw in records:
            record = dict(raw)
            for canonical, aliases in {
                "reference_deg": ("reference", "reference_angle_deg"),
                "azimuth_deg": ("azimuth", "azimuth_angle_deg"),
                "pitch_deg": ("pitch",),
            }.items():
                if record.get(canonical) is None:
                    for alias in aliases:
                        if record.get(alias) is not None:
                            record[canonical] = record[alias]
                            break
            sample_id = str(record.get("sample_id") or "")
            base = source_rows.get(sample_id, {})
            merged = {**base, **{key: value for key, value in record.items() if value is not None}}
            if payload.batch_id and not merged.get("batch_id"):
                merged["batch_id"] = payload.batch_id
            normalized_records.append(merged)
        records = normalized_records
        fit_trips = set((run.result or {}).get("fit_trips") or [])
        mixed_trips = sorted({trip for record in records if (trip := trip_id_of(record)) in fit_trips})
        if mixed_trips:
            raise ValueError("同一趟测量已用于拟合，不能再作为留出/复测：" + "、".join(mixed_trips))
        evaluation = evaluate_records_against_snapshot(records, snapshot, run.parameter, payload.batch_id)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (KeyError, TypeError) as exc:
        raise HTTPException(422, f"复测记录缺少必要字段：{exc}") from exc
    review = db.scalar(select(Review).where(Review.run_id == run.id))
    newly_invalid = []
    view = None
    if review is not None:
        newly_invalid = apply_evaluation_to_review(db, review, run, evaluation, actor, "runtime-retest")
        view = review_view(review)
    return {
        "run_id": run.id,
        "review": view,
        "newly_invalid": newly_invalid,
        **evaluation,
    }
