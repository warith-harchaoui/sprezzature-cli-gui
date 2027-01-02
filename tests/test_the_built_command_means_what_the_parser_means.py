"""
The command line the page builds must mean what the parser means.

Every other test of the renderer checks that a field exists. These check what
the field *does*: the line the "Build command" button assembles, run through
the parser it came from, has to land on the values the visitor chose, and an
untouched form has to land on the parser's own defaults. Four ways it did not:

* an argparse ``store_false`` flag (``--no-cache``) rendered pre-checked,
  because its default is ``True``, so the untouched form built
  ``--no-cache`` and turned caching off;
* a ``count`` option (``-v``, ``action="count"`` or Click's ``count=True``)
  rendered as a number field and built ``-v 3``, which both parsers reject;
* a Click ``--color/--no-color`` pair kept only ``--color``, so the page
  could never build the off spelling;
* the program name was pasted raw into the script, so a quote ended the
  string literal and a ``</script>`` ended the script.

The assembly runs in the visitor's browser, so the strongest check runs the
page's own JavaScript under ``node``, fed from the attributes the page
actually carries, and parses the result with the real parser. The
attribute-level tests above it need no JavaScript runtime.

Author
------
`Warith HARCHAOUI, Ph.D. <https://www.linkedin.com/in/warith-harchaoui/>`_
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import click
import pytest

from sprezzature_cli_gui.audit import audit
from sprezzature_cli_gui.renderer import render_html
from sprezzature_cli_gui.schema import walk

# ── reading the page the way the browser script does ───────────────────────


class _Fields(HTMLParser):
    """Collect, per form, the attributes the page's script reads.

    A select's value is its selected option's, else its first option's, as a
    browser gives it: reading every select as empty once hid a select that
    sent its first choice when the parser had no default.
    """

    def __init__(self) -> None:
        super().__init__()
        self.forms: list[dict[str, Any]] = []
        self._select: dict[str, Any] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "form" and "data-cli-form" in a:
            path = json.loads(a.get("data-subcommand") or "[]")
            self.forms.append({"path": path, "fields": []})
        elif tag == "option" and self._select is not None:
            if not self._select["multiple"] and (
                "selected" in a or not self._select["seen_option"]
            ):
                self._select["value"] = a.get("value") or ""
            elif self._select["multiple"] and "selected" in a:
                self._select["picked"].append(a.get("value") or "")
            self._select["seen_option"] = True
        elif "data-cli-flag" in a and self.forms:
            field: dict[str, Any] = {
                "flag": a["data-cli-flag"],
                "type": a.get("type") or tag,
                "checked": "checked" in a,
                "value": a.get("value") or "",
                "multiple": "multiple" in a,
            }
            for key in (
                "data-cli-flag-off",
                "data-cli-default",
                "data-cli-count",
                "data-cli-multi",
                "data-cli-repeat",
                "data-cli-attach",
            ):
                if key in a:
                    field[key] = a[key]
            if tag == "select":
                field.update(seen_option=False, picked=[])
                self._select = field
            self.forms[-1]["fields"].append(field)

    def handle_endtag(self, tag: str) -> None:
        if tag == "select" and self._select is not None:
            if self._select["multiple"]:
                self._select["value"] = "\n".join(self._select["picked"])
            self._select = None


def _forms(page: str) -> list[dict[str, Any]]:
    parser = _Fields()
    parser.feed(page)
    return parser.forms


def _field(page: str, flag: str) -> dict[str, Any]:
    for form in _forms(page):
        for field in form["fields"]:
            if field["flag"] == flag:
                return field
    raise AssertionError(f"no field for {flag}")


def _argparse_tool() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tool")
    parser.add_argument("--no-cache", dest="cache", action="store_false")
    parser.add_argument("-v", "--verbose", action="count", default=0)
    parser.add_argument("--color", action=argparse.BooleanOptionalAction, default=True)
    return parser


@click.command()
@click.option("--color/--no-color", default=True)
@click.option("--shout/--no-shout", default=False)
@click.option("-v", "--verbose", count=True)
def _click_tool(color: bool, shout: bool, verbose: int) -> None:
    """A tool with an on/off pair and a counter."""


# ── attributes: no JavaScript runtime needed ───────────────────────────────


def test_a_store_false_flag_is_not_pre_checked() -> None:
    """Checked means "pass this flag"; an untouched form passes nothing."""
    page = render_html(walk(_argparse_tool()))
    assert _field(page, "--no-cache")["checked"] is False


def test_a_count_option_is_marked_as_a_count() -> None:
    """Both parsers' counters carry the marker the script repeats on."""
    for page in (render_html(walk(_argparse_tool())), render_html(walk(_click_tool))):
        field = _field(page, "-v")
        assert field["type"] == "number"
        assert "data-cli-count" in field


def test_an_on_off_pair_keeps_its_off_spelling() -> None:
    """Click's secondary flag and argparse's BooleanOptionalAction both survive."""
    click_page = render_html(walk(_click_tool))
    color = _field(click_page, "--color")
    assert color["type"] == "checkbox"
    assert color["data-cli-flag-off"] == "--no-color"
    assert color["checked"] is True and color["data-cli-default"] == "true"
    assert _field(click_page, "--shout")["checked"] is False

    argparse_color = _field(render_html(walk(_argparse_tool())), "--color")
    assert argparse_color["type"] == "checkbox"
    assert argparse_color["data-cli-flag-off"] == "--no-color"


_NASTY = 'it\'s "x" </script><script>alert(1)</script>'


def test_a_program_name_cannot_break_out_of_the_script() -> None:
    """The name is encoded, and the module script ends where it should."""
    tree = walk(argparse.ArgumentParser(prog=_NASTY))
    page = render_html(tree)
    module = page.split('<script type="module">', 1)[1]
    script, _ = module.split("</script>", 1)
    assert "addEventListener" in script, "the script was cut short by the program name"
    assert "<script>alert(1)" not in page


def test_the_audit_reads_an_encoded_program_name() -> None:
    """A clean page with an awkward name is still clean."""
    tree = walk(argparse.ArgumentParser(prog=_NASTY))
    assert audit(tree, render_html(tree)) == []


def test_the_audit_still_reads_a_page_from_before_the_encoding() -> None:
    """Pages committed by 1.4.0 and earlier seed with a single-quoted literal."""
    tree = walk(argparse.ArgumentParser(prog="demo"))
    page = render_html(tree)
    legacy = re.sub(r"const parts = \[[^\]]*\]", "const parts = ['demo']", page)
    assert "const parts = ['demo']" in legacy
    assert audit(tree, legacy) == []


# ── behaviour: the page's own script, under node ───────────────────────────


def _node() -> str:
    node = shutil.which("node")
    if node is None:
        # A skip reads as a pass. Locally that is tolerable; on CI, where
        # the runner image ships node, a missing one means this file checked
        # nothing, and that has to be loud.
        if os.environ.get("CI"):
            pytest.fail("node is missing on CI; the page's script went unchecked")
        pytest.skip("node is not installed")
    return node


def _script_fields(form: dict[str, Any], edits: dict[str, Any]) -> list[dict[str, Any]]:
    """One form's fields as the page's ``fieldsOf`` hands them to ``addParts``."""
    fields = []
    for field in form["fields"]:
        field = {**field, **edits.get(field["flag"], {})}
        fields.append(
            {
                "flag": field["flag"],
                "checkbox": field["type"] == "checkbox",
                "checked": field["checked"],
                "value": str(field["value"]),
                "off": field.get("data-cli-flag-off"),
                "def": field.get("data-cli-default") == "true",
                "count": "data-cli-count" in field,
                "multi": "data-cli-multi" in field,
                "repeat": "data-cli-repeat" in field,
                "attach": "data-cli-attach" in field,
            }
        )
    return fields


def _build(page: str, form_index: int, edits: dict[str, Any], tmp_path: Path) -> list[str]:
    """Run the page's ``addParts`` for one form's button, after ``edits``.

    The levels run from the root form to the pressed one, as the page's click
    handler assembles them: each ancestor form contributes its fields before
    the next sub-command name.
    """
    script = page.split('<script type="module">', 1)[1].split("</script>", 1)[0]
    start = script.index("const escape")
    end = script.index("const pathOf")
    library = script[start:end]
    seed = json.loads(re.search(r"const parts = (\[.*?\]);", script).group(1))  # type: ignore[union-attr]
    forms = _forms(page)
    path = forms[form_index]["path"]
    levels = []
    for depth in range(len(path) + 1):
        owner = next((f for f in forms if f["path"] == path[:depth]), None)
        levels.append(
            {
                "name": path[depth - 1] if depth else "",
                "fields": _script_fields(owner, edits) if owner else [],
            }
        )
    program = (
        f"{library}\n"
        f"const parts = {json.dumps(seed)};\n"
        f"addParts(parts, {json.dumps(levels)});\n"
        "console.log(JSON.stringify(parts));\n"
    )
    source = tmp_path / "build.mjs"
    source.write_text(program, encoding="utf-8")
    out = subprocess.run([_node(), str(source)], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def test_the_untouched_form_builds_the_parsers_defaults(tmp_path: Path) -> None:
    """argparse: the default page, parsed back, equals parse_args([])."""
    parser = _argparse_tool()
    page = render_html(walk(parser))
    argv = _build(page, 0, {}, tmp_path)[1:]
    assert vars(parser.parse_args(argv)) == vars(parser.parse_args([]))


def test_ticking_and_counting_build_what_the_visitor_chose(tmp_path: Path) -> None:
    """argparse: ticked --no-cache, three -v and --color unticked."""
    parser = _argparse_tool()
    page = render_html(walk(parser))
    edits = {
        "--no-cache": {"checked": True},
        "-v": {"value": "3"},
        "--color": {"checked": False},
    }
    args = parser.parse_args(_build(page, 0, edits, tmp_path)[1:])
    assert (args.cache, args.verbose, args.color) == (False, 3, False)


def test_a_click_pair_and_counter_round_trip(tmp_path: Path) -> None:
    """Click: the off spelling is reachable and the counter repeats."""
    page = render_html(walk(_click_tool, prog="tool"))
    default_argv = _build(page, 0, {}, tmp_path)[1:]
    ctx = _click_tool.make_context("tool", default_argv)
    assert ctx.params == {"color": True, "shout": False, "verbose": 0}

    edits = {"--color": {"checked": False}, "--shout": {"checked": True}, "-v": {"value": "2"}}
    ctx = _click_tool.make_context("tool", _build(page, 0, edits, tmp_path)[1:])
    assert ctx.params == {"color": False, "shout": True, "verbose": 2}


def test_the_seed_is_the_program_name_even_when_it_is_awkward(tmp_path: Path) -> None:
    """The built line starts with the exact name, quotes and all."""
    parser = argparse.ArgumentParser(prog=_NASTY)
    parser.add_argument("--quiet", action="store_true")
    page = render_html(walk(parser))
    assert _build(page, 0, {}, tmp_path) == [_NASTY]


# ── shapes the first harness never fed it ──────────────────────────────────
#
# Four more ways the built line disagreed with the parser, each found by
# running hostile parsers through the page:
#
# * a multi-value option (nargs "+", "*", 2, -1; append; Click multiple) was a
#   single text field, so ``a.txt b.txt`` became one argument, ``'a.txt b.txt'``;
# * a choice with no default sent its first entry, because a select always
#   has a value: the untouched form built ``--mode fast``;
# * the sub-command path was joined on "." and split back, so ``v1.2`` built
#   ``v1 2``;
# * each form built from its own fields only, so a group's options could
#   never sit in front of a sub-command: ``tool --verbose run`` was unbuildable.


def _multi_argparse() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tool")
    parser.add_argument("files", nargs="+")
    parser.add_argument("--tag", action="append", default=[])
    parser.add_argument("--size", nargs=2, type=int)
    parser.add_argument("--mode", choices=["fast", "slow"])
    return parser


@click.command()
@click.option("--tag", multiple=True)
@click.option("--point", nargs=2, type=int)
@click.argument("srcs", nargs=-1)
def _multi_click(
    tag: tuple[str, ...], point: tuple[int, int] | None, srcs: tuple[str, ...]
) -> None:
    """Several values per option."""


def test_a_multi_value_option_builds_one_token_per_value(tmp_path: Path) -> None:
    """argparse and Click: one line per value, each its own argument."""
    parser = _multi_argparse()
    page = render_html(walk(parser))
    edits = {
        "files": {"value": "a b.txt\nc.txt"},
        "--tag": {"value": "x\ny z"},
        "--size": {"value": "3\n4"},
    }
    args = parser.parse_args(_build(page, 0, edits, tmp_path)[1:])
    assert (args.files, args.tag, args.size) == (["'a b.txt'", "c.txt"], ["x", "'y z'"], [3, 4])

    click_page = render_html(walk(_multi_click, prog="tool"))
    edits = {"--tag": {"value": "x\ny"}, "--point": {"value": "1\n2"}, "srcs": {"value": "p\nq"}}
    ctx = _multi_click.make_context("tool", _build(click_page, 0, edits, tmp_path)[1:])
    assert ctx.params == {"tag": ("x", "y"), "point": (1, 2), "srcs": ("p", "q")}


def test_a_choice_with_no_default_sends_nothing_untouched(tmp_path: Path) -> None:
    """The untouched select stands for the parser's default, not its first entry."""
    parser = argparse.ArgumentParser(prog="tool")
    parser.add_argument("--mode", choices=["fast", "slow"])
    parser.add_argument("--level", choices=["1", "2"], default="2")
    page = render_html(walk(parser))
    argv = _build(page, 0, {}, tmp_path)[1:]
    assert vars(parser.parse_args(argv)) == vars(parser.parse_args([]))
    picked = _build(page, 0, {"--mode": {"value": "slow"}}, tmp_path)[1:]
    assert parser.parse_args(picked).mode == "slow"


def test_a_sub_command_name_is_kept_whole(tmp_path: Path) -> None:
    """A dotted name comes back as itself."""
    parser = argparse.ArgumentParser(prog="tool")
    subs = parser.add_subparsers(dest="cmd")
    subs.add_parser("v1.2").add_argument("--x")
    page = render_html(walk(parser))
    argv = _build(page, 0, {"--x": {"value": "1"}}, tmp_path)[1:]
    assert argv[0] == "v1.2"
    assert parser.parse_args(argv).cmd == "v1.2"


@click.group()
@click.option("--verbose", is_flag=True)
def _group(verbose: bool) -> None:
    """A group with an option of its own."""


@_group.command()
@click.option("--x")
def run(x: str) -> None:
    """A sub-command."""


def test_a_group_option_lands_before_its_sub_command(tmp_path: Path) -> None:
    """The sub-command's button carries the group's fields, in front."""
    page = render_html(walk(_group, prog="tool"))
    forms = _forms(page)
    run_index = next(i for i, f in enumerate(forms) if f["path"] == ["run"])
    argv = _build(
        page, run_index, {"--verbose": {"checked": True}, "--x": {"value": "1"}}, tmp_path
    )
    assert argv == ["tool", "--verbose", "run", "--x", "1"]
    ctx = _group.make_context("tool", argv[1:])
    assert ctx.params == {"verbose": True}


def test_an_option_with_several_values_does_not_swallow_the_positional(tmp_path: Path) -> None:
    """``--columns a b in.csv`` gave the file name to ``--columns``: "input is required"."""
    parser = argparse.ArgumentParser(prog="tool")
    parser.add_argument("--columns", nargs="+")
    parser.add_argument("input")
    page = render_html(walk(parser))
    edits = {"--columns": {"value": "a\nb"}, "input": {"value": "in.csv"}}
    args = parser.parse_args(_build(page, 0, edits, tmp_path)[1:])
    assert (args.columns, args.input) == (["a", "b"], "in.csv")


def test_a_value_that_starts_with_a_dash_stays_a_value(tmp_path: Path) -> None:
    """argparse reads ``--msg -fast`` as an option without its value."""
    parser = argparse.ArgumentParser(prog="tool")
    parser.add_argument("--msg")
    page = render_html(walk(parser))
    args = parser.parse_args(_build(page, 0, {"--msg": {"value": "-fast"}}, tmp_path)[1:])
    assert args.msg == "-fast"
