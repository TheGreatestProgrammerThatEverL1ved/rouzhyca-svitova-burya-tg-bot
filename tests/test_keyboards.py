from __future__ import annotations

import importlib
import sys
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))

keyboards = importlib.import_module("bot.keyboards")


@dataclass(frozen=True)
class LanguageMeta:
    code: str
    name: str
    flag: str


class StubTranslator:
    def __init__(self, mapping: dict[tuple[str, str], str] | None = None) -> None:
        self.mapping = mapping or {}

    def __call__(self, context: str, key: str, **kwargs) -> str:
        return self.mapping.get((context, key), f"{context}:{key}").format(**kwargs)


def test_main_menu_structure_translated_labels():
    translator = StubTranslator()

    keyboard = keyboards.main_menu(True, translator, is_sysadmin=True)

    assert len(keyboard.inline_keyboard) == 6
    assert [len(row) for row in keyboard.inline_keyboard] == [2, 1, 1, 1, 1, 1]

    assert keyboard.inline_keyboard[2][0].text == "menu:view_countries"
    assert keyboard.inline_keyboard[2][0].callback_data == "menu:view_countries"

    assert keyboard.inline_keyboard[1][0].text == "menu:world_overview"
    assert keyboard.inline_keyboard[1][0].callback_data == "menu:world"

    first_row = keyboard.inline_keyboard[0]
    assert first_row[0].text == "menu:my_country"
    assert first_row[0].callback_data == "menu:my_country"
    assert first_row[1].text == "menu:trades"
    assert first_row[1].callback_data == "menu:trades"

    assert keyboard.inline_keyboard[3][0].text == "menu:language_settings"
    assert keyboard.inline_keyboard[3][0].callback_data == "menu:language"

    assert keyboard.inline_keyboard[4][0].text == "menu:admin_panel"
    assert keyboard.inline_keyboard[4][0].callback_data == "menu:admin"

    assert keyboard.inline_keyboard[5][0].text == "menu:sysadmin_panel"
    assert keyboard.inline_keyboard[5][0].callback_data == "menu:sysadmin"


def test_trades_menu_structure_callbacks_and_labels():
    translator = StubTranslator()

    keyboard = keyboards.trades_menu(translator)

    assert [len(row) for row in keyboard.inline_keyboard] == [2, 1]

    first_row = keyboard.inline_keyboard[0]
    assert first_row[0].text == "trade:send_trade"
    assert first_row[0].callback_data == "trade:start"
    assert first_row[1].text == "trade:current_trades"
    assert first_row[1].callback_data == "trade:list"

    back_row = keyboard.inline_keyboard[1]
    assert back_row[0].text == "general:back"
    assert back_row[0].callback_data == "menu:main"


def test_countries_keyboard_respects_row_wrapping_and_translation():
    translator = StubTranslator()

    countries = ["Alpha", "Bravo", "VeryVeryLongCountryName"]
    keyboard = keyboards.countries_keyboard(countries, "trade:with", translator)

    assert [len(row) for row in keyboard.inline_keyboard] == [2, 1, 1]

    first_row = keyboard.inline_keyboard[0]
    assert first_row[0].callback_data == "trade:with:Alpha"
    assert first_row[1].callback_data == "trade:with:Bravo"

    long_row = keyboard.inline_keyboard[1]
    assert long_row[0].callback_data == "trade:with:VeryVeryLongCountryName"

    back_row = keyboard.inline_keyboard[2]
    assert back_row[0].text == "general:back"
    assert back_row[0].callback_data == "menu:trades"


def test_trade_creation_keyboard_translated_labels_and_routes():
    translator = StubTranslator()

    keyboard = keyboards.trade_creation_keyboard(False, translator, trade_type="peace")

    assert [len(row) for row in keyboard.inline_keyboard] == [2, 1, 2]

    first_row = keyboard.inline_keyboard[0]
    assert first_row[0].text == "trade:add_side_one"
    assert first_row[0].callback_data == "trade:add:from"
    assert first_row[1].text == "trade:add_side_two"
    assert first_row[1].callback_data == "trade:add:to"

    type_row = keyboard.inline_keyboard[1]
    assert type_row[0].text == "trade:type_peace"
    assert type_row[0].callback_data == "trade:type"

    action_row = keyboard.inline_keyboard[2]
    assert action_row[0].text == "trade:send_trade_disabled"
    assert action_row[0].callback_data == "trade:send"
    assert action_row[1].text == "general:cancel"
    assert action_row[1].callback_data == "trade:cancel"


def test_tradable_resource_keyboard_uses_translated_resource_labels():
    translator = StubTranslator(
        {
            ("resources", "steel"): "Steelworks",
            ("resources", "oil"): "Crude",
            ("resources", "food"): "Rations",
        }
    )

    keyboard = keyboards.tradable_resource_keyboard(
        "from",
        resources=["steel", "oil", "food"],
        resource_emojis={"steel": "🧱", "oil": "🛢️", "food": "🍞"},
        translate=translator,
    )

    assert [len(row) for row in keyboard.inline_keyboard] == [2, 1, 1]

    first_row = keyboard.inline_keyboard[0]
    assert first_row[0].text == "🧱 Steelworks"
    assert first_row[0].callback_data == "trade:resource:from:steel"
    assert first_row[1].text == "🛢️ Crude"
    assert first_row[1].callback_data == "trade:resource:from:oil"

    second_row = keyboard.inline_keyboard[1]
    assert second_row[0].text == "🍞 Rations"
    assert second_row[0].callback_data == "trade:resource:from:food"

    back_row = keyboard.inline_keyboard[2]
    assert back_row[0].text == "general:back"
    assert back_row[0].callback_data == "trade:creation"


def test_trade_notification_keyboard_buttons_and_labels():
    translator = StubTranslator()

    player_buttons = [
        keyboards.InlineKeyboardButton(text="Player A", callback_data="trade:noop")
    ]
    keyboard = keyboards.trade_notification_keyboard("abc", True, player_buttons, translator)

    assert [len(row) for row in keyboard.inline_keyboard] == [1, 1]
    assert keyboard.inline_keyboard[0][0].text == "Player A"

    action_row = keyboard.inline_keyboard[1]
    assert action_row[0].text == "trade:retract_signature"
    assert action_row[0].callback_data == "trade:revoke:abc"
    sign = keyboards.trade_notification_keyboard("abc", False, player_buttons, translator)
    assert sign.inline_keyboard[1][0].callback_data == "trade:sign:abc"


def test_build_language_keyboard_current_language_suffix_translation():
    translator = StubTranslator({("language", "current_suffix"): " (current!)"})

    languages = {
        "en": LanguageMeta(code="en", name="English", flag="🇬🇧"),
        "uk": LanguageMeta(code="uk", name="Ukrainian", flag="🇺🇦"),
    }
    keyboard = keyboards.build_language_keyboard(languages, "uk", translator)

    assert len(keyboard.inline_keyboard) == 3
    assert keyboard.inline_keyboard[0][0].callback_data == "language:set:en"

    current = keyboard.inline_keyboard[1][0]
    assert current.text == "✅ 🇺🇦 Ukrainian (current!)"
    assert current.callback_data == "language:set:uk"

    back_row = keyboard.inline_keyboard[2]
    assert back_row[0].text == "general:back"
    assert back_row[0].callback_data == "menu:main"


def test_admin_panel_keyboard_layout_and_callbacks():
    translator = StubTranslator()
    keyboard = keyboards.admin_panel_keyboard(translator, move_number=7)
    callbacks = [button.callback_data for row in keyboard.inline_keyboard for button in row]
    assert callbacks == [
        "admin:group:countries", "admin:group:economy", "admin:group:mechanics",
        "admin:group:world", "admin:group:communication", "admin:next_move:7", "menu:main",
    ]
    assert keyboard.inline_keyboard[0][0].text == "admin_panel:group_countries"
    assert keyboard.inline_keyboard[-1][0].text == "general:back"
    reachable = set()
    for group in keyboards.ADMIN_GROUPS:
        grouped = keyboards.admin_group_keyboard(group, translator)
        assert grouped.inline_keyboard[-1][0].callback_data == "admin:panel"
        assert all(len(button.callback_data.encode()) <= 64
                   for row in grouped.inline_keyboard for button in row)
        reachable.update(button.callback_data for row in grouped.inline_keyboard[:-1] for button in row)
    assert reachable == {
        "admin:country_hub", "admin:create_country", "admin:remove_country", "admin:add_player", "admin:remove_player",
        "admin:give_resources", "admin:take_resources", "admin:give_all", "admin:take_all",
        "admin:extra_resources", "admin:disabled_resources", "admin:countries_table", "admin:check_country",
        "admin:modifiers", "admin:resource_caps", "admin:national_goal", "admin:country_description",
        "admin:deals", "admin:tradable_resources", "admin:trade_access", "admin:control_decisions",
        "admin:campaign_effects", "admin:campaign_modifiers", "admin:wars", "admin:triggers",
        "admin:spirits", "admin:globals", "admin:wt_rules", "admin:announcement", "admin:edit_texts",
    }


def test_wars_admin_keyboard_structure_and_text():
    translator = StubTranslator()

    keyboard = keyboards.wars_admin_keyboard(translator)

    assert [len(row) for row in keyboard.inline_keyboard] == [2, 1, 1]
    assert keyboard.inline_keyboard[0][0].text == "wars:start"
    assert keyboard.inline_keyboard[0][0].callback_data == "admin:wars:start"
    assert keyboard.inline_keyboard[0][1].text == "wars:end"
    assert keyboard.inline_keyboard[0][1].callback_data == "admin:wars:end"

    assert keyboard.inline_keyboard[1][0].callback_data == "admin:wars:help"
    back_row = keyboard.inline_keyboard[2]
    assert back_row[0].text == "general:back"
    assert back_row[0].callback_data == "admin:panel:back"


def test_sysadmin_panel_keyboard_layout_and_text():
    translator = StubTranslator()

    keyboard = keyboards.sysadmin_panel_keyboard(translator)

    assert [len(row) for row in keyboard.inline_keyboard] == [1, 1, 1, 1, 1, 1]
    assert keyboard.inline_keyboard[0][0].text == "sysadmin_panel:awaiting_decisions"
    assert keyboard.inline_keyboard[0][0].callback_data == "r:i"
    assert [row[0].callback_data for row in keyboard.inline_keyboard[1:-1]] == [
        "sysadmin:group:" + group for group in keyboards.SYSADMIN_GROUPS]
    reachable = set()
    for group, actions in keyboards.SYSADMIN_GROUPS.items():
        grouped = keyboards.sysadmin_group_keyboard(group, translator)
        assert grouped.inline_keyboard[-1][0].callback_data == "sysadmin:panel"
        assert [row[0].callback_data for row in grouped.inline_keyboard[:-1]] == [
            "sysadmin:" + action for action in actions]
        reachable.update(row[0].callback_data for row in grouped.inline_keyboard[:-1])
    assert reachable == {
        "sysadmin:test_mode", "sysadmin:showcase_mode", "sysadmin:change_password", "sysadmin:i18n",
        "sysadmin:password_required:toggle", "sysadmin:self_test", "sysadmin:announcement",
        "sysadmin:database", "sysadmin:database_delete", "sysadmin:database_upload",
        "sysadmin:assign_roles", "sysadmin:env", "sysadmin:logs", "sysadmin:app_logs"}
    diagnostics = keyboards.sysadmin_group_keyboard("diagnostics", translator)
    assert diagnostics.inline_keyboard[0][0].text == "test_mode:status_off"
    assert diagnostics.inline_keyboard[1][0].text == "showcase_mode:status_off"
    assert diagnostics.inline_keyboard[2][0].text == "sysadmin_panel:self_test"
    assert keyboard.inline_keyboard[-1][0].text == "general:back"
    assert keyboard.inline_keyboard[-1][0].callback_data == "menu:main"


def test_control_decision_admin_keyboard_rows_and_callbacks():
    translator = StubTranslator()
    decisions = [
        {"number": 1, "name": "Alpha"},
        {"number": 2, "name": "Bravo"},
    ]

    keyboard = keyboards.control_decision_admin_keyboard(
        decisions,
        back_callback="admin:panel:back",
        country_callback="admin:panel:countries",
        translate=translator,
    )

    assert [len(row) for row in keyboard.inline_keyboard] == [2, 1, 2, 1, 1, 2, 1]

    first_row = keyboard.inline_keyboard[0]
    assert first_row[0].text == "control_decisions:edit_button"
    assert first_row[0].callback_data == "admin:control_decisions:edit:1"
    assert first_row[1].text == "control_decisions:disable_button"
    assert first_row[1].callback_data == "admin:control_decisions:toggle:1"

    delete_row = keyboard.inline_keyboard[1]
    assert delete_row[0].text == "control_decisions:delete_button"
    assert delete_row[0].callback_data == "admin:control_decisions:delete:1"

    add_row = keyboard.inline_keyboard[4]
    assert add_row[0].text == "control_decisions:add_button"
    assert add_row[0].callback_data == "admin:control_decisions:add"

    navigation_row = keyboard.inline_keyboard[5]
    assert navigation_row[0].text == "control_decisions:countries_button"
    assert navigation_row[0].callback_data == "admin:panel:countries"
    assert navigation_row[1].text == "admin_help:button"
    assert navigation_row[1].callback_data == "admin:control_decisions:help:list"

    back_row = keyboard.inline_keyboard[6]
    assert back_row[0].text == "general:back"
    assert back_row[0].callback_data == "admin:panel:back"


def test_control_decision_player_keyboard_selection_prefix():
    translator = StubTranslator()
    decisions = [
        {"number": 1, "name": "Alpha"},
        {"number": 2, "name": "Bravo"},
    ]

    keyboard = keyboards.control_decision_player_keyboard(
        decisions,
        2,
        translate=translator,
    )

    assert [len(row) for row in keyboard.inline_keyboard] == [1, 1, 1]

    first_row = keyboard.inline_keyboard[0]
    assert first_row[0].text == "control_decisions:player_option"
    assert first_row[0].callback_data == "country:decision_select:1:page:0"

    second_row = keyboard.inline_keyboard[1]
    assert second_row[0].text == "control_decisions:player_option"
    assert second_row[0].callback_data == "country:decision_select:2:page:0"

    back_row = keyboard.inline_keyboard[2]
    assert back_row[0].text == "general:back"
    assert back_row[0].callback_data == "country:decisions_back"
