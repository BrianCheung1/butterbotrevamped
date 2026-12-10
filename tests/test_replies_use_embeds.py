"""Every reply, edit and DM the bot sends is an embed, never plain text."""

import ast
import pathlib

SENDS = {"send_message", "send", "edit_message", "edit_original_response", "edit",
         "reply"}  # fmt: skip
ROOT = pathlib.Path(__file__).resolve().parents[1] / "butterbot"


def _plain_text_replies() -> list[str]:
    found = []
    for path in sorted(ROOT.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in SENDS
            ):
                continue
            # cache.edit(id, text) and similar aren't Discord calls.
            if ast.unparse(node.func.value).endswith("cache"):
                continue
            content = next((k for k in node.keywords if k.arg == "content"), None)
            text_content = content is not None and not (
                isinstance(content.value, ast.Constant) and content.value.value is None
            )
            if node.args or text_content:
                rel = path.relative_to(ROOT.parent)
                found.append(f"{rel}:{node.lineno}: {ast.unparse(node)[:100]}")
    return found


def test_no_plain_text_replies():
    assert _plain_text_replies() == []
