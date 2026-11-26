from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.business.segments import normalize_segment
from src.config.settings import Session
from src.constants.workflow import Decision, Stage
from src.models.review import Review
from src.schemas.resources import review_view
from src.services import runs
from src.services.audit import record


def lookup(db, run_id):
    return db.scalar(select(Review).where(Review.run_id == run_id))


def list_reviews():
    with Session() as db:
        return [review_view(review) for review in db.scalars(select(Review).order_by(Review.created_at.desc()))]


def _selected_segments(body, result):
    rows = {row["sample_id"]: row for row in result.get("rows", [])}
    segments = {rows[sample]["segment"] for sample in body.samples if sample in rows and rows[sample].get("segment")}
    requested = list(body.segments or [])
    if getattr(body, "segment", None):
        requested.append(body.segment)
    valid_codes = {report["segment"] for report in result.get("segments", [])}
    for segment in requested:
        normalized = normalize_segment(segment)
        if normalized not in valid_codes:
            raise HTTPException(422, f"方位段不属于这次计算：{segment}")
        segments.add(normalized)
    return segments


def _store_reports(result, segments):
    reports = result.get("segments") or []
    if isinstance(reports, dict):
        reports = list(reports.values())
    stored = []
    for report in reports:
        if report.get("segment") not in segments:
            continue
        item = {key: value for key, value in report.items() if key not in ("records", "holdouts")}
        records = report.get("records") or report.get("holdouts") or []
        item["holdout_sample_ids"] = [record.get("sample_id") for record in records if isinstance(record, dict)]
        stored.append(item)
    return stored


def sign(run_id, body, reviewer):
    with Session.begin() as db:
        run = runs.require(db, run_id)
        if run.status != Stage.SUCCEEDED.value or run.result is None:
            raise HTTPException(409, "计算成功后才能签审。")
        if lookup(db, run_id) is not None:
            raise HTTPException(409, "此计算单已有交接决定；超差段请重算后在新计算单重签。")
        valid = {row["sample_id"] for row in run.result["rows"]}
        samples = list(dict.fromkeys(body.samples))
        if set(samples) - valid:
            raise HTTPException(422, "签审样本不属于这次计算。")
        if body.decision == Decision.APPROVE and not samples:
            raise HTTPException(422, "签发至少需要勾选一条结果。")

        segments = _selected_segments(body, run.result)
        reports = _store_reports(run.result, segments)
        report_map = {item["segment"]: item for item in reports}
        if body.decision == Decision.APPROVE:
            unqualified = [
                f"{report_map[segment].get('segment_name', segment)}（{report_map[segment].get('reason', '未核验')}）"
                for segment in sorted(segments)
                if segment in report_map and not report_map[segment].get("qualified")
            ]
            missing_report = sorted(segment for segment in segments if segment not in report_map)
            if missing_report:
                unqualified.extend(f"{segment}（缺少段核验记录）" for segment in missing_report)
            if unqualified:
                raise HTTPException(409, "以下方位段尚不能签发：" + "；".join(unqualified))

        note = body.note or ""
        if body.batch_id and body.batch_id not in note:
            note = (note + f"；复测批次：{body.batch_id}").strip("；")
        decision_value = body.decision.value if isinstance(body.decision, Decision) else str(body.decision)
        review = Review(
            run_id=run_id,
            decision=decision_value,
            samples=samples,
            note=note,
            reviewer=reviewer,
            segment_reports=reports,
            invalid_segments=[],
        )
        db.add(review)
        record(db, reviewer, f"review_{decision_value}", run_id)
        try:
            db.flush()
        except IntegrityError as exc:
            raise HTTPException(409, "此计算单已有交接决定。") from exc
        return review_view(review)
