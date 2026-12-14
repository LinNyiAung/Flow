"""GET /api/currencies: the currency list, public (no sign-in; the app reads it before anyone signs in). Served from the
in-memory list, switched-off currencies included; the aliases are the readers' business and are not sent."""
from fastapi import APIRouter

import currency_list

public_router = APIRouter(prefix="/api/currencies", tags=["currencies"])


@public_router.get("")
async def list_currencies():
    return {"items": [{"code": i.code, "symbol": i.symbol, "name": i.name, "name_my": i.name_my,
                       "decimals": i.decimals, "position": i.position, "active": i.active}
                      for i in currency_list.all()]}
