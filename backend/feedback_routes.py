import uuid
from datetime import datetime, UTC
from typing import List, Optional

from fastapi import APIRouter, HTTPException, status, Depends
from models import FeedbackCreate, FeedbackResponse
from save_once import Repeated, SaveOnce, claimed, save_once
from utils import get_current_user
from sql import feedback as feedback_db

router = APIRouter(prefix="/api/feedback", tags=["feedback"])

@router.post("", response_model=FeedbackResponse)
async def submit_feedback(
    feedback_data: FeedbackCreate,
    current_user: dict = Depends(get_current_user),
    once: SaveOnce = Depends(save_once)
):
    """Submit user feedback"""
    async def stored(ids: dict) -> Optional[FeedbackResponse]:
        row = await feedback_db.get_feedback(ids["feedback"])
        if row is None or row["user_id"] != current_user["_id"]:
            return None
        return FeedbackResponse(id=row["_id"], user_id=row["user_id"], category=row["category"], message=row["message"],
                                rating=row["rating"], created_at=row["created_at"], status=row["status"])

    return await once.answer(feedback_data, None, lambda: _submit_feedback(feedback_data, current_user, once), stored)


async def _submit_feedback(feedback_data: FeedbackCreate, current_user: dict, once: SaveOnce) -> FeedbackResponse:
    try:
        feedback_id = str(uuid.uuid4())
        now = datetime.now(UTC)

        new_feedback = {
            "_id": feedback_id,
            "user_id": current_user["_id"],
            "category": feedback_data.category.value,
            "message": feedback_data.message,
            "rating": feedback_data.rating,
            "screenshot_url": feedback_data.screenshot_url,
            "created_at": now,
            "status": "pending"
        }

        async with claimed(once.claim(feedback=feedback_id)):
            await feedback_db.insert_feedback(new_feedback)

        return FeedbackResponse(
            id=feedback_id,
            user_id=current_user["_id"],
            category=feedback_data.category,
            message=feedback_data.message,
            rating=feedback_data.rating,
            created_at=now,
            status="pending"
        )

    except (HTTPException, Repeated):
        raise
    except Exception as e:
        print(f"Error submitting feedback: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to submit feedback"
        )