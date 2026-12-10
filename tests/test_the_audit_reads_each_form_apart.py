"""
The audit compares form by form, because a field is reachable only from its own form.

It used to collect every ``data-cli-flag`` of the page in one set. Two
sub-commands that both take ``--verbose`` then shared one entry: the field
could vanish from one of them and the audit still found it in the other.
The same held for choices.

Author
------
`Warith HARCHAOUI, Ph.D. <https://www.linkedin.com/in/warith-harchaoui/>`_
"""

from __future__ import annotations

import argparse
import re

from sprezzature_cli_gui import audit, render_html, walk


def _tool() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tool")
    subs = parser.add_subparsers(dest="cmd")
    for name in ("push", "pull"):
        sub = subs.add_parser(name)
        sub.add_argument("--verbose", action="store_true")
        sub.add_argument("--mode", choices=["a", "b"])
    return parser


def _drop_from_form(page: str, form_path: str, pattern: str, replacement: str) -> str:
    """Edit one form's body only."""
    marker = f'data-subcommand="{form_path}"'
    start = page.index(marker)
    end = page.index("</form>", start)
    return page[:start] + re.sub(pattern, replacement, page[start:end]) + page[end:]


def test_the_audit_sees_a_flag_dropped_from_one_sub_command_only() -> None:
    """The other sub-command's field does not cover for the missing one."""
    tree = walk(_tool())
    page = render_html(tree)
    assert audit(tree, page) == []
    broken = _drop_from_form(page, "[&quot;pull&quot;]", r'data-cli-flag="--verbose"', "")
    findings = audit(tree, broken)
    assert [(f.rule, f.subject) for f in findings] == [("flag-not-in-page", "pull --verbose")]


def test_the_audit_sees_a_choice_dropped_from_one_sub_command_only() -> None:
    """Options are counted per select, not over the whole page."""
    tree = walk(_tool())
    page = render_html(tree)
    broken = _drop_from_form(page, "[&quot;push&quot;]", r'<option value="b">b</option>', "")
    findings = audit(tree, broken)
    assert [(f.rule, f.subject) for f in findings] == [("choice-dropped", "push --mode")]


def test_the_audit_reads_a_page_with_dotted_paths() -> None:
    """Pages from 1.7 and earlier joined the path with dots; they still read."""
    tree = walk(_tool())
    page = (
        render_html(tree)
        .replace("[&quot;push&quot;]", "push")
        .replace("[&quot;pull&quot;]", "pull")
    )
    assert audit(tree, page) == []
