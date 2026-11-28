from fastapi import APIRouter

from ...self_improve.tracker import process_reply
from ...self_improve.niche import log_niche_result

router = APIRouter()


@router.post("/feedback/reply")
def log_reply(page_id: str, message: str, positive: bool = True, niche: str = "ecommerce"):
    process_reply(page_id, message, positive)
    log_niche_result(niche, positive)

    return {
        "status": "recorded",
        "page_id": page_id,
        "positive": positive,
        "niche": niche,
    }