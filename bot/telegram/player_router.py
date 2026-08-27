"""Routing boundary for player-owned callback and text workflows."""
from __future__ import annotations

from . import country, trades


async def handle_text(update, context) -> bool:
    if await country.handle_deal_quantity_input(update, context):
        return True
    if "awaiting_amount" in context.user_data:
        await trades.handle_trade_amount_input(update, context)
        return True
    return False
