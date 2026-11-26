from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.business.profile import PROFILE
from src.config.settings import Session
from src.models.dataset import Dataset
from src.schemas.resources import dataset_view
from src.services.audit import record
from src.services.compliance import revalidate_source_update
from src.utils.csv_data import digest, parse_csv, render_csv


def require(db, dataset_id):
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise HTTPException(404, "数据版本不存在。")
    return dataset


def list_datasets():
    with Session() as db:
        return [dataset_view(row) for row in db.scalars(select(Dataset).order_by(Dataset.created_at.desc(), Dataset.id.desc()))]


def save_in(db, name, rows, author, audit=True, source_key=None):
    checksum = digest(rows)
    existing = db.scalar(select(Dataset).where(Dataset.checksum == checksum))
    if existing is not None:
        return existing, False
    item = Dataset(name=name, checksum=checksum, rows=rows, author=author, source_key=source_key)
    try:
        with db.begin_nested():
            db.add(item)
            db.flush()
    except IntegrityError:
        existing = db.scalar(select(Dataset).where(Dataset.checksum == checksum).with_for_update())
        if existing is None:
            raise
        return existing, False
    if audit:
        record(db, author, "dataset_imported", item.id)
    return item, True


def _rows_from_payload(body):
    contents = getattr(body, "csv", None)
    if contents:
        try:
            return parse_csv(contents, PROFILE["columns"])
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    raw_rows = getattr(body, "rows", None)
    if raw_rows is not None:
        if not isinstance(raw_rows, list) or not raw_rows:
            raise HTTPException(422, "rows 至少需要一条记录。")
        try:
            fieldnames = [field["key"] for field in PROFILE["columns"]]
            alias_to_key = {
                alias: field["key"]
                for field in PROFILE["columns"]
                for alias in field.get("aliases", [])
            }
            normalized_rows = []
            for raw_row in raw_rows:
                normalized_rows.append({alias_to_key.get(key, key): value for key, value in raw_row.items()})
            return parse_csv(render_csv(normalized_rows, fieldnames), PROFILE["columns"])
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    raise HTTPException(422, "请提供完整 CSV 字符串 csv 或 rows 记录。")


def ingest(body, author):
    rows = _rows_from_payload(body)
    batch_id = getattr(body, "batch_id", None) or getattr(body, "retest_batch", None) or getattr(body, "batch", None)
    if not batch_id:
        extra = getattr(body, "model_extra", None) or {}
        batch_id = extra.get("retest_batch_id") or extra.get("batch_no")
    if batch_id:
        for row in rows:
            if not row.get("batch_id"):
                row["batch_id"] = batch_id
    with Session.begin() as db:
        item, created = save_in(
            db, body.name, rows, author,
            source_key=getattr(body, "source_key", None),
        )
        affected = revalidate_source_update(db, item, author) if created else []
        response = {**dataset_view(item), "created": created}
        if affected:
            response["invalidated_reviews"] = affected
        return response
