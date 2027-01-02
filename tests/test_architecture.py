"""The code's conventions, checked so a new feature can't quietly break them.

Each test names one rule from CLAUDE.md or `.claude/rules/`. When one fails, follow
the rule rather than widening the test; a real exception goes in the test's allowlist
with its reason.
"""

import ast
import functools
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1] / "butterbot"
CORE = ROOT / "core"

SQL = re.compile(
    r"\b(SELECT\s.+\sFROM|INSERT\s+(OR\s+\w+\s+)?INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM)\b",
    re.S,
)
BALANCE_UPDATE = re.compile(
    r"UPDATE\s+(users|user_bank_stats)\s+SET[^;]*\b(bank_)?balance\b", re.S
)
REPLIES = {"send_message", "send", "edit_message", "edit_original_response", "edit",
           "reply"}  # fmt: skip


@functools.cache
def _parsed() -> tuple[tuple[pathlib.Path, ast.Module], ...]:
    """Every source file, parsed once for the whole module."""
    return tuple(
        (path, ast.parse(path.read_text(encoding="utf-8")))
        for path in sorted(ROOT.rglob("*.py"))
    )


def _files(name: str | None = None):
    """(path, tree) for every file, or only the files with this name."""
    return [(p, t) for p, t in _parsed() if name is None or p.name == name]


def _where(path: pathlib.Path, node: ast.AST) -> str:
    return f"{path.relative_to(ROOT.parent).as_posix()}:{node.lineno}"


def _docstrings(tree: ast.AST) -> set[int]:
    """ids of the string nodes that are docstrings (allowed to say anything)."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(
            node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
        ):
            body = node.body
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                found.add(id(body[0].value))
    return found


def _strings(tree: ast.AST):
    """Every string in the code except docstrings."""
    skip = _docstrings(tree)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in skip
        ):
            yield node


def _imports(tree: ast.AST) -> list[tuple[ast.AST, str]]:
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [(node, alias.name) for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.append((node, node.module))
    return found


def _calls(tree: ast.AST, *names: str):
    """Every call of a method or attribute with one of these names: x.name(...)."""
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in names
        ):
            yield node


# ---------------- Layers ----------------


def test_core_never_imports_a_feature():
    # extensions.py names the features as module paths in strings, not imports.
    found = [
        f"{_where(path, node)}: {module}"
        for path, tree in _files()
        if path.is_relative_to(CORE)
        for node, module in _imports(tree)
        if module.startswith("butterbot.features")
    ]
    assert found == []


def test_rules_have_no_discord_and_no_database():
    found = [
        f"{_where(path, node)}: {module}"
        for path, tree in _parsed()
        if path.name == "rules.py" or path.parent.name == "rules"  # a split one
        for node, module in _imports(tree)
        if module.split(".")[0] in {"discord", "aiosqlite", "sqlite3"}
        or module.startswith("butterbot.core.database")
    ]
    assert found == []


def test_sql_only_in_repositories():
    """Views, cogs and panels ask a repository; they don't write SQL."""
    allowed = {
        "core/database.py": "the database itself",
        "core/migrations.py": "schema changes",
        "core/uptime.py": "the bot's own heartbeat and downtime tables",
        "core/command_sync.py": "the saved command fingerprint",
    }
    found = [
        f"{_where(path, node)}: {node.value[:60]!r}"
        for path, tree in _files()
        if path.name != "repository.py"
        and path.relative_to(ROOT).as_posix() not in allowed
        for node in _strings(tree)
        if SQL.search(node.value)
    ]
    assert found == []


def test_balances_only_change_in_the_economy_repository():
    """Every wallet and bank change goes through EconomyRepository, so the ledger adds up."""
    owner = ROOT / "features" / "economy" / "repository.py"
    found = [
        f"{_where(path, node)}: {node.value[:60]!r}"
        for path, tree in _files()
        if path != owner
        for node in _strings(tree)
        if BALANCE_UPDATE.search(node.value)
    ]
    assert found == []


def test_services_are_built_in_one_place():
    """main.py and the tests' FakeBot both use services.build_services, so the
    tests run the same wiring as the bot."""
    main = ast.parse((ROOT.parent / "main.py").read_text(encoding="utf-8"))
    built = [
        ast.unparse(node.func)
        for node in ast.walk(main)
        if isinstance(node, ast.Call)
        and ast.unparse(node.func).endswith(("Service", "Repository"))
    ]
    assert built == []


# ---------------- Shared helpers ----------------


def test_channels_are_found_through_lookup():
    """core.lookup.find_channel (from the bot or one server) tries the cache, then
    Discord, and raises the same way everywhere. guild.get_channel misses threads,
    so a saved channel that's a thread would get nothing: use lookup (or
    guild.get_channel_or_thread for a cache-only check)."""
    lookup = CORE / "lookup.py"
    found = []
    for path, tree in _files():
        if path == lookup:
            continue
        found += [_where(path, n) for n in _calls(tree, "fetch_channel")]
        found += [_where(path, n) for n in _calls(tree, "get_channel")]
    assert found == []


def test_pages_use_the_shared_pager():
    """core/pagination.py has the Previous/Next buttons: PaginatedView for a paged
    embed, page_buttons() for a view that rebuilds its own items."""
    found = sorted(
        {
            path.relative_to(ROOT).as_posix()
            for path, tree in _files()
            for node in _strings(tree)
            if node.value == "Previous"
        }
    )
    assert found == ["core/pagination.py"]


# ---------------- Git and the changelog ----------------


def test_git_runs_in_one_place():
    """core/git.py runs every git command, so the checks for a missing git or a
    branch under test live in one place."""
    allowed = {CORE / "git.py"}
    found = [
        _where(path, node)
        for path, tree in _files()
        if path not in allowed
        for node in _strings(tree)
        if node.value == "git"
    ]
    assert found == []


def test_commands_sync_in_one_place():
    """command_sync.sync_scope sends the slash commands (startup and /sync): a
    bare tree.sync() globally would drop the Activity's Launch command, and
    Discord refuses that sync (decision 0019)."""
    allowed = {CORE / "command_sync.py"}
    found = [
        _where(path, node)
        for path, tree in _files()
        if path not in allowed
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and ast.unparse(node.func).endswith("tree.sync")
    ]
    assert found == []


def test_the_version_comes_from_the_bot():
    """main.py works out the version once (bot.version); features show that,
    instead of running git and reading CHANGELOG.md on every command."""
    found = [
        _where(path, node)
        for path, tree in _files()
        if path != CORE / "changelog.py"
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and getattr(node.func, "attr", getattr(node.func, "id", None))
        in ("current_version", "released_version")
    ]
    assert found == []


# ---------------- Times ----------------


def test_times_come_from_the_clock():
    """clock.utcnow() is the one place that reads the time, so tests can rely on it."""
    allowed = {CORE / "clock.py"}
    found = [
        _where(path, node)
        for path, tree in _files()
        if path not in allowed
        for node in _calls(tree, "now")
        if ast.unparse(node.func.value) == "datetime"
    ]
    assert found == []


def test_discord_timestamps_come_from_embeds():
    """embeds.when / relative / clock / full / date / nightly write every timestamp."""
    embeds = CORE / "embeds.py"
    found = []
    for path, tree in _files():
        if path == embeds:
            continue
        found += [_where(path, n) for n in _calls(tree, "format_dt")]
        found += [_where(path, n) for n in _strings(tree) if "<t:" in n.value]
    assert found == []


def test_player_text_never_says_utc():
    """Discord timestamps show each reader their own time zone."""
    found = [
        f"{_where(path, node)}: {node.value[:60]!r}"
        for path, tree in _files()
        for node in _strings(tree)
        if re.search(r"\bUTC\b", node.value)
    ]
    assert found == []


# ---------------- Replies ----------------


def test_replies_are_embeds():
    """Every reply, edit and DM is an embed, never plain text."""
    found = []
    for path, tree in _files():
        for node in _calls(tree, *REPLIES):
            # cache.edit(id, text) and similar aren't Discord calls.
            if ast.unparse(node.func.value).endswith("cache"):
                continue
            content = next((k for k in node.keywords if k.arg == "content"), None)
            text = content is not None and not (
                isinstance(content.value, ast.Constant) and content.value.value is None
            )
            if node.args or text:
                found.append(f"{_where(path, node)}: {ast.unparse(node)[:100]}")
    assert found == []


def test_errors_go_through_refuse():
    """replies.refuse() is the one way to send an error: privately, even after a
    public defer(), and without deleting a panel a button just redrew."""
    found = [
        _where(path, node)
        for path, tree in _files()
        if path != CORE / "replies.py"
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and ast.unparse(node.func).split(".")[-1] == "error_embed"
    ]
    assert found == []


def test_error_replies_are_private():
    """An error embed sent with send_message or followup.send says ephemeral=True."""
    found = []
    for path, tree in _files():
        for node in _calls(tree, "send_message", "send"):
            if node.func.attr == "send" and not ast.unparse(node.func.value).endswith(
                "followup"
            ):
                continue  # channel posts and DMs aren't replies
            embed = next((k.value for k in node.keywords if k.arg == "embed"), None)
            text = "" if embed is None else ast.unparse(embed)
            if "error" not in text.lower() and "failure" not in text:
                continue
            private = any(
                k.arg == "ephemeral"
                and isinstance(k.value, ast.Constant)
                and k.value.value is True
                for k in node.keywords
            )
            if not private:
                found.append(f"{_where(path, node)}: {ast.unparse(node)[:90]}")
    assert found == []


def test_scheduled_jobs_say_what_they_do():
    """Every @keep_running job has a docstring: its first line is the job's
    description on the /bot-stats Jobs tab."""
    missing = []
    for path, tree in _files():
        for node in ast.walk(tree):
            if not isinstance(node, ast.AsyncFunctionDef):
                continue
            names = {
                getattr(d, "id", getattr(d, "attr", None)) for d in node.decorator_list
            }
            if "keep_running" in names and not ast.get_docstring(node):
                missing.append(_where(path, node))
    assert not missing, f"Scheduled jobs without a docstring: {missing}"


def test_like_patterns_come_from_the_database_module():
    """Escaping what a player typed for LIKE is done once, in core.database.like."""
    found = [
        _where(path, node)
        for path, tree in _files()
        if path.parent != CORE
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and node.value == r"\%"
    ]
    assert not found, f"Use core.database.like instead: {found}"


def test_background_work_goes_through_core_background():
    """A bare create_task's failure is reported late or never, with no name."""
    found = [
        _where(path, node)
        for path, tree in _files()
        if path.name != "background.py"
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute) and node.attr == "create_task"
    ]
    assert not found, f"Use core.background.run instead: {found}"


def test_writes_commit_through_transactions():
    """A bare commit() means a write outside db.transaction(): on the shared
    connection it opens a transaction another task's BEGIN then trips over.
    Migrations run alone, before anything else starts."""
    found = [
        _where(path, node)
        for path, tree in _files()
        if path.name not in ("database.py", "migrations.py")
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "commit"
        and ast.unparse(node.func.value).split(".")[-1]
        in ("connection", "conn", "_conn")
    ]
    assert not found, f"Write inside db.transaction() instead: {found}"


# ---------------- Forms ----------------


def test_form_inputs_sit_in_a_label():
    """A modal's text box goes in a discord.ui.Label, whose description says what
    the player can enter (their wallet, what's left today); the old
    TextInput(label=...) has no room for that."""
    found = [
        _where(path, node)
        for path, tree in _files()
        for node in _calls(tree, "TextInput")
        if any(k.arg == "label" for k in node.keywords)
    ]
    assert found == []


def test_forms_time_out():
    """A form closed without submitting never answers; without a timeout
    discord.py keeps it (and the panel it points at) for good."""
    found = []
    for path, tree in _files():
        for cls in ast.walk(tree):
            if not isinstance(cls, ast.ClassDef) or not any(
                getattr(b, "attr", getattr(b, "id", None)) == "Modal" for b in cls.bases
            ):
                continue
            calls = [
                node
                for node in ast.walk(cls)
                if isinstance(node, ast.Call)
                and getattr(node.func, "attr", None) == "__init__"
            ]
            if not any(k.arg == "timeout" for c in calls for k in c.keywords):
                found.append(_where(path, cls))
    assert found == []


def test_tabs_use_tab_button():
    """Every tab looks the same: core.views.tab_button picks the style, so no
    panel chooses primary-or-secondary itself."""

    def is_style(node) -> bool:
        return isinstance(node, ast.Attribute) and "ButtonStyle" in ast.unparse(node)

    found = [
        _where(path, node)
        for path, tree in _files()
        if path != CORE / "views.py"
        for node in ast.walk(tree)
        if isinstance(node, ast.IfExp) and is_style(node.body) and is_style(node.orelse)
    ]
    assert found == []


def test_layouts_build_on_core_layout():
    """V2 screens extend core.layout.OwnedLayout (or LastingLayout, or send a
    Still card), which check Discord's limits and clear an old embed; never
    LayoutView directly."""
    found = [
        _where(path, node)
        for path, tree in _files()
        if path != CORE / "layout.py"
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef)
        and any(ast.unparse(b).endswith("LayoutView") for b in node.bases)
    ]
    assert found == []


def test_owned_panels_keep_the_owner_check():
    """Owned panels never override interaction_check: a button anyone may press
    (How to play) sets `button.anyone = True` instead, and core.views.Owned
    lets it through."""
    owned = ("OwnedView", "OwnedLayout", "PaginatedView", "Owned")
    found = [
        _where(path, node)
        for path, tree in _files()
        if path.parent != CORE
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef)
        and any(ast.unparse(b).split(".")[-1] in owned for b in node.bases)
        and any(
            isinstance(f, ast.AsyncFunctionDef) and f.name == "interaction_check"
            for f in node.body
        )
    ]
    assert found == []


# Lasting panels (never greyed out, buttons work after a restart), and why.
LASTING = {
    "PublicPanel": "the lottery panel: its numbers update live for everyone",
    "StreakReminder": "a DM read hours later: Claim daily must work after restarts",
    "ResultCard": "a daily game's result stays in the channel: Play works any day",
    "MovieBoard": "the server's movie board: posted once, used for weeks",
    "WelcomeCard": "posted once when the bot joins, pressed whenever mods get to it",
}


def test_lasting_layouts_are_few():
    """A LastingLayout is outside PANELS: a restart leaves its buttons live, so
    each needs fixed custom_ids and a bot.add_view in cog_load. Most panels
    should be Owned instead; a new one needs a reason here."""
    found = {
        node.name
        for _, tree in _files()
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef)
        and any(ast.unparse(b).endswith("LastingLayout") for b in node.bases)
    }
    assert found == set(LASTING)


def test_lasting_screens_are_forgotten_on_unload():
    """A cog that registers a core.lasting screen (decision 0015) forgets it
    in cog_unload, so a reload doesn't leave the old cog drawing it."""

    def keys(tree, name: str, arg: int) -> set[str]:
        return {
            ast.unparse(node.args[arg])
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and ast.unparse(node.func).split(".")[-1] == name
            and "lasting" in ast.unparse(node.func)
            and len(node.args) > arg
        }

    found = []
    for path, tree in _files():
        if path.parent == CORE:
            continue
        registered = keys(tree, "register", 1)
        if registered != keys(tree, "forget", 0):
            found.append(f"{path.relative_to(ROOT)}: {sorted(registered)}")
    assert found == []


# Panels left out of PANEL_LIMIT (`limited = False`), and why: one per server
# at most, and it ends on its own, so they can't pile up.
UNLIMITED = {
    "MusicPanel": "the server's player: greys out when the music stops",
}


def test_unlimited_panels_are_few():
    found = {
        node.name
        for _, tree in _files()
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef)
        and any(
            isinstance(s, ast.Assign)
            and any(getattr(t, "id", None) == "limited" for t in s.targets)
            and getattr(s.value, "value", True) is False
            for s in node.body
        )
    }
    assert found == set(UNLIMITED)


# Views that aren't Owned panels, and why (decision 0006: Owned panels grey out
# when the bot stops; these don't).
NOT_OWNED = {}


def test_panels_are_owned_so_they_grey_out_on_a_restart():
    """Panels extend OwnedView, OwnedLayout or PaginatedView, so core.views.PANELS
    can grey them out when the bot stops; never discord.ui.View directly."""
    found = [
        node.name
        for path, tree in _files()
        if path.parent != CORE
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef)
        and any(ast.unparse(b) in {"discord.ui.View", "View"} for b in node.bases)
    ]
    assert sorted(set(found) - set(NOT_OWNED)) == []
    assert set(NOT_OWNED) <= set(found), "an allowlisted view is gone: drop it"


def test_counts_and_records_use_the_shared_formats():
    """embeds.plural for counted words ("3 tickets", not "ticket(s)") and
    embeds.record for win/loss records ("5W-3L-1D", not "5W - 3L")."""
    odd = re.compile(r"\w\(s\)\W|\}W[ /-]+\{")
    found = [
        f"{path.relative_to(ROOT)}:{n}"
        for path, _ in _parsed()
        if path != CORE / "embeds.py"  # where record() is written
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if odd.search(line) and "record(s)" not in line and "result(s)" not in line
    ]
    assert not found, found


# Posts that go out through channels.broadcast as embeds, and why (decision 0007:
# the nightly posts are V2 cards).
EMBED_BROADCASTS: dict[str, str] = {}


def test_nightly_posts_are_cards():
    """channels.broadcast gets a layout.Post or Still, not an embed: a feature
    passing one (an `embed` name or an `..._embed(...)` call) needs a reason here."""
    found = set()
    for path, tree in _files():
        if path.parent.parent != ROOT / "features":
            continue
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "broadcast"
                and len(node.args) >= 3
                and re.search(r"\bembed\b|_embed\(", ast.unparse(node.args[2]))
            ):
                found.add(path.parent.name)
    assert found == set(EMBED_BROADCASTS)


def test_custom_emojis_come_from_app_emojis():
    """The bot's own emojis are uploaded from image files and looked up with
    app_emojis.get(name), never written into the code by id ("<:name:123>"):
    ids differ between the live bot and a test bot, and change on re-upload."""
    custom = re.compile(r"<a?:\w+:\d+>")
    found = []
    for path, tree in _files():
        found += [_where(path, n) for n in _strings(tree) if custom.search(n.value)]
    assert found == []


def test_pictures_have_alt_text():
    """Every thumbnail is made by layout.picture (or layout.top), which needs
    the alt text a screen reader says for it, so no picture goes without."""
    allowed = {CORE / "layout.py"}
    found = [
        _where(path, node)
        for path, tree in _files()
        if path not in allowed
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute) and node.attr == "Thumbnail"
    ]
    assert found == []


def test_message_edits_never_ping():
    """discord.py applies the bot's AllowedMentions.none() to a Message.edit only
    when it passes `content`; a V2 card edited without it pings everyone named in
    the card. Every such edit passes `allowed_mentions=NO_PINGS` (core.replies),
    including edits through partial(...) and ones whose arguments come in **kwargs."""
    found = []
    for path, tree in _files():
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            target, keywords = node.func, node.keywords
            if getattr(target, "id", None) == "partial" and node.args:
                target = node.args[0]  # partial(message.edit, ...) or (edit_via, ...)
            name = getattr(target, "attr", None) or getattr(target, "id", "")
            if not (name == "edit" or name.startswith("edit_via")):
                continue
            names = {k.arg for k in keywords}  # None stands for **kwargs
            sends = names & {"view", "embed", "embeds", None}
            if sends and not names & {"content", "allowed_mentions"}:
                found.append(_where(path, node))
    assert found == []


def test_panel_copies_are_private_and_timed():
    """A screen's open_copy (someone else's click) sends a private copy with
    timeout=COPY_TIMEOUT: a private message can only be edited for 15
    minutes, and a copy with no timer would count toward PANEL_LIMIT and
    push out a public panel."""
    found = []
    for path, tree in _files():
        for node in ast.walk(tree):
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "open_copy":
                if path == CORE / "views.py":
                    continue  # the default: no copy
                text = ast.unparse(node)
                if "COPY_TIMEOUT" not in text or "ephemeral=True" not in text:
                    found.append(_where(path, node))
    assert found == []
