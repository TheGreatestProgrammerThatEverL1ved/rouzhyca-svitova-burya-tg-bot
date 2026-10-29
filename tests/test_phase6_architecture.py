import ast
import hashlib
from pathlib import Path
import subprocess
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
BOT_ROOT = PROJECT_ROOT / "bot"


def _python_tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def test_extracted_telegram_modules_do_not_import_main():
    for path in (BOT_ROOT / "telegram").glob("*.py"):
        tree = _python_tree(path)
        imports = [
            node
            for node in ast.walk(tree)
            if isinstance(node, (ast.Import, ast.ImportFrom))
        ]
        for node in imports:
            if isinstance(node, ast.Import):
                names = {alias.name for alias in node.names}
                assert "bot.main" not in names, path
            else:
                assert node.module not in {"main", "bot.main"}, path


def test_main_is_only_composition_startup_and_top_level_routing():
    path = BOT_ROOT / "main.py"
    tree = _python_tree(path)
    functions = {
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    assert functions == {
        "build_application",
        "post_init",
        "post_stop",
        "post_shutdown",
        "start",
        "language",
        "password",
        "handle_callback",
        "handle_menu_actions",
        "handle_language_actions",
        "main",
    }
    assert len(path.read_text(encoding="utf-8").splitlines()) < 400


def test_main_and_diagnostics_import_without_a_composition_cycle():
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            "import bot.main; import bot.diagnostics; import bot.telegram.sysadmin_router",
        ],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr


def test_callback_data_expression_inventory():
    expressions = []
    for path in sorted(BOT_ROOT.rglob("*.py")):
        tree = _python_tree(path)
        expressions.extend(
            ast.dump(keyword.value, include_attributes=False)
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            for keyword in node.keywords
            if keyword.arg == "callback_data"
        )

    fingerprint = hashlib.sha256(
        "\n".join(sorted(expressions)).encode("utf-8")
    ).hexdigest()
    # Includes public country selectors, shared Spirit callbacks and the separate
    # Deal quantity Cancel/return routes covered by test_deal_quantity_cancel.
    # Resolution Back now retains its inbox page and returns SysAdmins to their panel.
    # Empty and populated Countries Tables share one unchanged Admin-panel Back.
    assert len(expressions) == 385
    assert fingerprint == "aff4c2d9c0668ab02a0f1155f2b11fcfad2372d777901d1f3daefd9bbc68723d"


def test_domain_and_application_remain_telegram_independent():
    for package in (BOT_ROOT / "domain", BOT_ROOT / "application"):
        for path in package.glob("*.py"):
            tree = _python_tree(path)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    assert all(
                        not alias.name.startswith("telegram")
                        and not alias.name.startswith("bot.telegram")
                        for alias in node.names
                    ), path
                elif isinstance(node, ast.ImportFrom):
                    assert node.module not in {"telegram", "bot.telegram"}, path
                    assert not (node.module or "").startswith("telegram."), path


def _routed_commands(path: Path, function_name: str) -> set[str]:
    tree = _python_tree(path)
    function = next(
        node
        for node in tree.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == function_name
    )
    commands = set()
    for node in ast.walk(function):
        if not (
            isinstance(node, ast.Compare)
            and isinstance(node.left, ast.Name)
            and node.left.id == "command"
        ):
            continue
        for comparator in node.comparators:
            values = (
                comparator.elts
                if isinstance(comparator, (ast.List, ast.Set, ast.Tuple))
                else [comparator]
            )
            commands.update(
                value.value
                for value in values
                if isinstance(value, ast.Constant) and isinstance(value.value, str)
            )
    return commands


def test_complete_admin_and_sysadmin_command_inventory_remains_routed():
    admin_commands = _routed_commands(
        BOT_ROOT / "telegram" / "admin_router.py", "handle_admin_actions"
    )
    assert admin_commands == {
        "add_admin", "add_player", "announcement", "change_password",
        "campaign_effects", "campaign_modifiers", "check_country",
        "conditions", "conditions_page", "control_decisions", "countries_table", "help_topic", "field_help",
        "country_description", "country_hub", "create_country", "deals", "disabled_resources",
        "edit_texts", "extra_resources", "give_all", "give_resources", "globals", "group",
        "i18n", "modifiers", "national_goal", "next_move", "noop", "panel", "effects", "option_fields", "target_roles",
        "remove_country", "remove_player", "resource_adjust", "resource_caps",
        "take_all", "take_resources", "wt_rules",
            "tradable_resources", "trade_access", "triggers", "spirits", "spirit_pick", "wars",
    }

    sysadmin_commands = _routed_commands(
        BOT_ROOT / "telegram" / "sysadmin_router.py", "handle_sysadmin_actions"
    )
    assert sysadmin_commands == {
        "", "announcement", "app_logs", "assign_roles", "change_password",
        "database", "database_delete", "database_upload", "env", "i18n",
        "logs", "panel", "group", "password_required", "self_test", "test_mode", "showcase_mode",
    }
