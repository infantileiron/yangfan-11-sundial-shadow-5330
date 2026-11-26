from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, StringConstraints, field_validator, model_validator
from typing import Annotated, Any

from src.constants.workflow import Decision

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
LongNote = Annotated[str, StringConstraints(strip_whitespace=True, min_length=0, max_length=1000)]


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Request):
    email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    password: Annotated[str, StringConstraints(min_length=1, max_length=200)]


class Import(Request):
    model_config = ConfigDict(extra="allow")
    name: Name
    csv: Annotated[str | None, StringConstraints(min_length=1, max_length=1_000_000)] = None
    rows: list[dict[str, Any]] | None = None
    source_key: Annotated[str | None, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)] = None
    batch_id: Annotated[str | None, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)] = None
    batch: Annotated[str | None, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)] = None
    retest_batch: Annotated[str | None, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)] = None


class RunRequest(Request):
    model_config = ConfigDict(extra="allow")
    dataset_id: Annotated[str, StringConstraints(min_length=36, max_length=36)]
    label: Name
    parameter: FiniteFloat
    tolerance: FiniteFloat | None = None
    error_limit: FiniteFloat | None = None
    retape_deg: FiniteFloat | None = None
    threshold: FiniteFloat | None = None

    @model_validator(mode="before")
    @classmethod
    def choose_parameter(cls, data):
        if isinstance(data, dict) and data.get("parameter") is None:
            for key in ("retape_deg", "error_limit", "tolerance", "threshold"):
                if data.get(key) is not None:
                    data = dict(data)
                    data["parameter"] = data[key]
                    break
        return data


class ReviewRequest(Request):
    model_config = ConfigDict(extra="allow")
    decision: Decision | str
    samples: Annotated[list[Annotated[str, StringConstraints(min_length=1, max_length=120)]], Field(max_length=500)] = []
    note: LongNote = ""
    segments: list[Annotated[str, StringConstraints(min_length=1, max_length=20)]] | None = None
    segment: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)] = None
    batch_id: Annotated[str | None, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)] = None

    @field_validator("decision", mode="before")
    @classmethod
    def normalize_decision(cls, value):
        if not isinstance(value, str):
            return value
        normalized = value.strip().lower()
        aliases = {
            "approved": Decision.APPROVE.value,
            "approval": Decision.APPROVE.value,
            "sign": Decision.APPROVE.value,
            "signed": Decision.APPROVE.value,
            "签发": Decision.APPROVE.value,
            "同意": Decision.APPROVE.value,
            "rejected": Decision.HOLD.value,
            "reject": Decision.HOLD.value,
            "held": Decision.HOLD.value,
            "hold": Decision.HOLD.value,
            "暂缓": Decision.HOLD.value,
            "驳回": Decision.HOLD.value,
        }
        return aliases.get(normalized, normalized)


class RetestRequest(Request):
    model_config = ConfigDict(extra="allow")
    csv: Annotated[str | None, StringConstraints(min_length=1, max_length=1_000_000)] = None
    records: list[dict[str, Any]] | None = None
    rows: list[dict[str, Any]] | None = None
    batch_id: Annotated[str | None, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)] = None
    note: LongNote = ""
