"""Moves between accounts: POST /api/moves and DELETE /api/moves/{id} (spec:
docs/superpowers/specs/2026-12-11-accounts-design.md, "Moves"). Logic is in moves.py; X-Book doesn't matter."""
from typing import Dict, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Path
from pydantic import BaseModel, ConfigDict, Field

import moves
from models import PositiveAmount
from tz_utils import WallClock
from utils import get_current_user

moves_router = APIRouter(prefix="/api/moves", tags=["accounts"])


class MoveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    from_account_id: str = Field(min_length=1, max_length=64)
    to_account_id: str = Field(min_length=1, max_length=64)
    amount: PositiveAmount
    date: WallClock  # the local date and time, as for a transaction
    description: Optional[str] = None


@moves_router.post("")
async def create_move(body: MoveBody, background_tasks: BackgroundTasks,
                      current_user: dict = Depends(get_current_user)) -> Dict[str, str]:
    """Move money between two of the caller's accounts, or between one and their family's wallet."""
    return await moves.create_move(current_user, body.from_account_id, body.to_account_id, body.amount, body.date,
                                   body.description, background_tasks)


@moves_router.delete("/{move_id}")
async def undo_move(background_tasks: BackgroundTasks, move_id: str = Path(min_length=1, max_length=64),
                    current_user: dict = Depends(get_current_user)) -> Dict[str, str]:
    """Undo a move the caller made: both legs go together."""
    return await moves.undo_move(current_user, move_id, background_tasks)
