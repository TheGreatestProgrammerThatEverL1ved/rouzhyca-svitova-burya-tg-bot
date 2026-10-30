"""Session-only country return context for the existing Resolution callbacks."""
from secrets import token_urlsafe

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from . import player_country_context

_KEY = "resolution_country_screens"


def create(country_token):
    return {"country_token": country_token, "page": 0}


def country_flow(context, query, db, navigation):
    flow = player_country_context.resolve(
        context, query, db, navigation["country_token"])
    if (flow is None or context.application.bot_data.get("db") is not db
            or flow["database_session"] != player_country_context._database_session(context)):
        return None
    return flow


def bind(context, navigation, markup):
    """Keep long response/selector identities server-side, under Telegram's limit."""
    screens = context.user_data.setdefault(_KEY, {})
    token = token_urlsafe(9)
    actions = []
    rows = []
    for row in markup.inline_keyboard:
        buttons = []
        for button in row:
            actions.append(button.callback_data)
            buttons.append(InlineKeyboardButton(
                button.text, callback_data=f"r:c:{token}:{len(actions) - 1}"))
        rows.append(buttons)
    screens[token] = (dict(navigation), tuple(actions))
    while len(screens) > 100:
        screens.pop(next(iter(screens)))
    return InlineKeyboardMarkup(rows)


def resolve(context, query, db, token, index):
    screen = context.user_data.get(_KEY, {}).get(token)
    if screen is None or not index.isdecimal():
        return None
    navigation, actions = screen
    number = int(index)
    if number >= len(actions) or country_flow(context, query, db, navigation) is None:
        return None
    return dict(navigation), actions[number]
