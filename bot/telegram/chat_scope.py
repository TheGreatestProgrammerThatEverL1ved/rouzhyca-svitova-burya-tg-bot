"""Application ingress boundary for the bot's private-conversation contract."""
from __future__ import annotations

from telegram import Update
from telegram.constants import ChatType
from telegram.ext import ApplicationHandlerStop, ContextTypes


async def require_private_user_chat(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    # Use the originating message, including for callbacks. Inline callbacks and
    # updates without message context cannot establish a private recipient.
    query = update.callback_query
    message = query.message if query is not None else update.effective_message
    user = update.effective_user
    chat = message.chat if message is not None else None
    if (
        user is None
        or user.is_bot
        or chat is None
        or chat.type != ChatType.PRIVATE
        or user.id <= 0
        or chat.id != user.id
    ):
        # Stop all later handler groups before routing, session refresh, rendering
        # or mutation. Silence is intentional for unsupported chat origins.
        raise ApplicationHandlerStop
