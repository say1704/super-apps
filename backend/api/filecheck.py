"""File Check — stateless metadata reconciliation (compare two `ls -lah` / NetBackup pastes).

No DB writes, no sessions: paste Source A & B → reconcile → return results. Auth via
the app's own get_current_user (FileCheck's cookie-session/CSRF are intentionally dropped).
"""
import logging

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from database import get_db
from models import User
from api.dependencies import get_current_user, log_activity
from utils.filecheck.schemas import CompareRequest, CompareResponse
from utils.filecheck.compare_engine import run_comparison

logger = logging.getLogger("filecheck")

router = APIRouter(prefix="/filecheck", tags=["File Check"])


@router.post("/compare", response_model=CompareResponse)
async def compare(
    req: CompareRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Reconcile metadata of two pasted listings. Stateless — nothing is persisted."""
    # Pure-CPU work; run off the event loop so a large paste doesn't block the worker.
    res: CompareResponse = await run_in_threadpool(
        run_comparison, req.source_a_raw, req.source_b_raw, req.config, 0
    )
    try:
        log_activity(
            db, current_user.id, "VIEW", "filecheck",
            f"Compare {res.total_files} file ({res.detected_format}): "
            f"{res.match_count} match, {res.mismatch_count} mismatch, "
            f"{res.missing_in_a_count + res.missing_in_b_count} missing",
        )
    except Exception as e:  # logging must never fail the compare
        logger.debug("log_activity filecheck fail: %s", e)
    return res
