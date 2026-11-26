from datetime import datetime, timezone


def utc(value: datetime | None):
    return value.replace(tzinfo=timezone.utc).isoformat() if value else None


def dataset_view(dataset, include_rows=False):
    item = {
        "id": dataset.id, "name": dataset.name,
        "source_key": getattr(dataset, "source_key", None),
        "count": len(dataset.rows),
        "checksum": dataset.checksum, "author": dataset.author, "created_at": utc(dataset.created_at),
    }
    if include_rows:
        item["rows"] = dataset.rows
    return item


def run_view(run, include_result=False):
    item = {
        "id": run.id, "dataset_id": run.dataset_id, "label": run.label, "parameter": run.parameter,
        "status": run.status, "error": run.error, "actor": run.actor,
        "created_at": utc(run.created_at), "started_at": utc(run.started_at),
        "finished_at": utc(run.finished_at),
    }
    if include_result:
        item["result"] = run.result
    return item


def review_view(review):
    invalid = list(getattr(review, "invalid_segments", None) or [])
    covered = _covered_segments(review)
    decision = review.decision
    has_valid_segment = any(segment not in invalid for segment in covered)
    if decision == "approve" and invalid:
        effective_decision = "partially_invalidated" if has_valid_segment else "invalidated"
    else:
        effective_decision = decision
    reports = getattr(review, "segment_reports", None) or []
    is_invalidated = bool(invalid) and decision == "approve"
    return {
        "id": review.id, "run_id": review.run_id, "decision": decision,
        "effective_decision": effective_decision,
        "status": effective_decision,
        "invalid": is_invalidated,
        "invalidated": is_invalidated and effective_decision == "invalidated",
        "partially_invalidated": effective_decision == "partially_invalidated",
        "valid": not is_invalidated,
        "is_valid": not is_invalidated,
        "samples": review.samples, "note": review.note, "reviewer": review.reviewer,
        "invalid_segments": invalid,
        "invalidated_segments": invalid,
        "blocked_segments": invalid,
        "valid_segments": [segment for segment in covered if segment not in invalid],
        "segment_reports": reports,
        "segments": reports,
        "created_at": utc(review.created_at),
    }


def _covered_segments(review):
    reports = getattr(review, "segment_reports", None) or []
    if isinstance(reports, dict):
        return list(reports.keys())
    return [report.get("segment") for report in reports if isinstance(report, dict) and report.get("segment")]


def audit_view(event):
    return {"actor": event.actor, "action": event.action, "subject": event.subject, "created_at": utc(event.created_at)}
