"""Moves between accounts: POST /api/moves and DELETE /api/moves/{id} (spec:
docs/superpowers/specs/2026-12-11-accounts-design.md, "Moves"). Logic is in moves.py; X-Book doesn't matter."""
import uuid
from typing import Dict, Optional

from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, ConfigDict, Field

import moves
from models import NoteText, PositiveAmount
from save_once import SaveOnce, save_once
from tz_utils import WallClock
from utils import get_current_user

moves_router = APIRouter(prefix="/api/moves", tags=["accounts"])


class MoveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    from_account_id: str = Field(min_length=1, max_length=64)
    to_account_id: str = Field(min_length=1, max_length=64)
    amount: PositiveAmount
    date: WallClock  # the local date and time, as for a transaction
    description: Optional[NoteText] = None


@moves_router.post("")
async def create_move(body: MoveBody, current_user: dict = Depends(get_current_user),
                      once: SaveOnce = Depends(save_once)) -> Dict[str, str]:
    """Move money between two of the caller's accounts, or between one and their family's wallet."""
    move_id = str(uuid.uuid4())
    return await once.answer(
        body, None,
        lambda: moves.create_move(current_user, body.from_account_id, body.to_account_id, body.amount, body.date,
                                  body.description, move_id, once.claim(move=move_id)),
        lambda ids: moves.stored_move(current_user, ids["move"]))


@moves_router.delete("/{move_id}")
async def undo_move(move_id: str = Path(min_length=1, max_length=64),
                    current_user: dict = Depends(get_current_user)) -> Dict[str, str]:
    """Undo a move the caller made: both legs go together."""
    return await moves.undo_move(current_user, move_id)
