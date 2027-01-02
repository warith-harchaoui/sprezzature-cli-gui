"""
The page offers what the parser advertises, once, in the shape it takes.

Three ways the walk disagreed with the parser it read:

* an option the author hid (argparse ``help=SUPPRESS``, Click ``hidden=True``,
  a hidden Click command) was published, with "==SUPPRESS==" as its help;
* an argparse sub-command with aliases appeared once per alias, as identical
  sections;
* a zero-arity action other than ``store_true`` (``store_const``,
  ``append_const``) became a text field, so the page built ``--flag value``
  and argparse read the value as a stray positional.

Author
------
`Warith HARCHAOUI, Ph.D. <https://www.linkedin.com/in/warith-harchaoui/>`_
"""

from __future__ import annotations

import argparse
import json

import click

from sprezzature_cli_gui import render_html, walk


def _argparse_tool() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tool")
    parser.add_argument("--secret", help=argparse.SUPPRESS)
    parser.add_argument("--fast", dest="speed", action="store_const", const=9)
    parser.add_argument("--add", dest="items", action="append_const", const="x")
    subs = parser.add_subparsers(dest="cmd")
    checkout = subs.add_parser("checkout", aliases=["co"])
    checkout.add_argument("--branch")
    return parser


@click.group()
def _click_tool() -> None:
    """A group with a hidden option and a hidden command."""


@_click_tool.command()
@click.option("--internal", hidden=True)
@click.option("--name")
def run(internal: str, name: str) -> None:
    """Run."""


@_click_tool.command(hidden=True)
def debug() -> None:
    """Not for users."""


def test_a_hidden_option_stays_hidden() -> None:
    """Neither the tree nor the page names what the author suppressed."""
    tree = walk(_argparse_tool())
    assert "secret" not in [a["dest"] for a in tree["actions"]]
    assert "SUPPRESS" not in json.dumps(tree)
    click_tree = walk(_click_tool, prog="tool")
    assert list(click_tree["sub_commands"]) == ["run"]
    assert [a["dest"] for a in click_tree["sub_commands"]["run"]["actions"]] == ["name"]
    assert "--internal" not in render_html(click_tree)


def test_an_alias_is_not_a_second_sub_command() -> None:
    """One section per parser, under the name it was declared with."""
    tree = walk(_argparse_tool())
    assert list(tree["sub_commands"]) == ["checkout"]


def test_a_flag_that_takes_no_value_is_a_checkbox() -> None:
    """Every zero-arity action is a checkbox, and ticking it parses."""
    tree = walk(_argparse_tool())
    kinds = {a["dest"]: a["kind"] for a in tree["actions"]}
    assert kinds["speed"] == "bool" and kinds["items"] == "bool"
    page = render_html(tree)
    assert 'type="checkbox" data-cli-flag="--fast"' in page
    args = _argparse_tool().parse_args(["--fast", "--add"])
    assert (args.speed, args.items) == (9, ["x"])


def test_help_is_shown_as_help_prints_it() -> None:
    """``%(default)s`` and ``%%`` are argparse's own marks, filled when it prints."""
    parser = argparse.ArgumentParser(prog="tool", description="%(prog)s keeps 100%% of it")
    parser.add_argument("--mode", default="fast", help="Mode of %(prog)s (default: %(default)s), 50%%")
    # Set afterwards: Python 3.14 refuses a stray "%" as soon as it is declared.
    parser.add_argument("--odd").help = "at most 50%"
    tree = walk(parser)
    assert tree["description"] == "tool keeps 100% of it"
    assert [a["help"] for a in tree["actions"]] == [
        "Mode of tool (default: fast), 50%",
        "at most 50%",
    ]
