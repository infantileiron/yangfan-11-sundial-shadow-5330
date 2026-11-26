from fastapi import APIRouter, Depends

from src.business.profile import PROFILE
from src.config.settings import Session
from src.controllers import workspace
from src.routes.dependencies import analyst, current_account, reviewer, staff
from src.schemas.requests import Import, RetestRequest, ReviewRequest, RunRequest
from src.services import audit, compliance, datasets, exports, reviews, runs

router = APIRouter(dependencies=[Depends(current_account)])


@router.get("/profile")
def profile():
    return PROFILE


@router.get("/datasets")
def list_datasets():
    return datasets.list_datasets()


@router.post("/datasets")
def import_dataset(body: Import, account=Depends(analyst)):
    return datasets.ingest(body, account.email)


router.add_api_route("/datasets/{dataset_id}", workspace.dataset_details, methods=["GET"])
router.add_api_route("/datasets/{dataset_id}/csv", workspace.dataset_csv, methods=["GET"])


@router.get("/runs")
def list_runs():
    return runs.list_runs()


@router.post("/runs", status_code=202)
def queue_run(body: RunRequest, account=Depends(analyst)):
    return runs.submit(body, account.email)


router.add_api_route("/runs/{run_id}", workspace.run_details, methods=["GET"])
router.add_api_route("/runs/{run_id}/csv", exports.download, methods=["GET"])
router.add_api_route("/runs/{run_id}/handoff.csv", exports.signed_download, methods=["GET"])
router.add_api_route("/runs/{run_id}/handoff", exports.manifest, methods=["GET"])
router.add_api_route("/domain/runs/{run_id}/handoff", exports.manifest, methods=["GET"])


@router.post("/runs/{run_id}/review", status_code=201)
def review_run(run_id: str, body: ReviewRequest, account=Depends(reviewer)):
    return reviews.sign(run_id, body, account.email)


def register_retest(path: str):
    @router.post(path, status_code=200)
    def record_retest(run_id: str, body: RetestRequest, account=Depends(staff)):
        with Session.begin() as db:
            run = runs.require(db, run_id)
            return compliance.evaluate_runtime_records(db, run, body, account.email)
    return record_retest


register_retest("/runs/{run_id}/retests")
register_retest("/runs/{run_id}/retest")
register_retest("/runs/{run_id}/retest-batches")
register_retest("/retest-batches/{run_id}")
register_retest("/domain/runs/{run_id}/retests")
register_retest("/domain/shadow-stencil/{run_id}/retests")
register_retest("/domain/retest-batches/{run_id}")


router.add_api_route("/reviews", reviews.list_reviews, methods=["GET"])
router.add_api_route("/audit", audit.recent, methods=["GET"])
