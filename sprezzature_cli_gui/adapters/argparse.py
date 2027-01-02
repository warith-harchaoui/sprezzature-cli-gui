"""
sprezzature_cli_gui.adapters.argparse
==============================

The `argparse` adapter, for Python's own built-in way of building
command-line tools.

It reads an :class:`argparse.ArgumentParser` and reduces it to the shared
parser-tree dict, dropping the ``--help`` and ``--version`` actions along
the way: they make sense on a terminal, where a person types commands one
at a time, but not on a generated form, which shows every option to fill
in at once. Since argparse ships with every Python installation, this
adapter needs no extra dependency and is always available; :func:`walk`
reaches for it whenever the target factory returns an argparse parser.

One naming detail worth flagging: this file is itself named
``argparse.py``, yet its own ``import argparse`` line still reaches
Python's standard-library module of the same name, not itself. Python 3
resolves that import from the top-level package search path first (an
"absolute import"), so a file's own name never shadows the standard
library, and no special handling was needed to make this work.

Author
------
`Warith HARCHAOUI, Ph.D. <https://www.linkedin.com/in/warith-harchaoui/>`_
"""

from __future__ import annotations

import argparse
from typing import Any

from sprezzature_cli_gui.schema import NO_DEFAULT, _safe_default

# Re-exported for parity with the original single-module namespace, where
# the sentinel lived alongside these adapters.
__all__ = ["NO_DEFAULT", "_action_kind", "serialize_action", "walk_parser"]


def _action_kind(a: argparse.Action) -> str:
    """
    Map an :class:`argparse.Action` to an HTML form-field kind string.

    Returns one of: ``"bool"``, ``"count"``, ``"int"``, ``"float"``,
    ``"choice"``, ``"text"``, ``"file"`` (for actions whose ``type`` looks
    like :func:`open` / :class:`argparse.FileType`).
    """
    if isinstance(
        a,
        (argparse._StoreTrueAction, argparse._StoreFalseAction, argparse.BooleanOptionalAction),
    ):
        return "bool"
    # ``action="count"`` takes no value: ``-vvv`` is three ``-v``. As an
    # ``int`` it built ``-v 3``, which argparse rejects.
    if isinstance(a, argparse._CountAction):
        return "count"
    # ``store_const`` and ``append_const`` take no value either (``nargs`` is
    # 0). Rendered as a text field they built ``--flag value``, and argparse
    # read the value as a stray positional.
    if a.nargs == 0:
        return "bool"
    if a.choices:
        return "choice"
    if a.type is None:
        return "text"
    if a.type is int:
        return "int"
    if a.type is float:
        return "float"
    if isinstance(a.type, argparse.FileType):
        return "file"
    # ``type=open`` or callable: render as text and let the user paste a path.
    return "text"


def _printed_help(a: argparse.Action, parser: argparse.ArgumentParser | None) -> str:
    """The option's help as ``--help`` prints it.

    argparse fills ``%(default)s``, ``%(prog)s`` and ``%%`` only when it
    prints; read raw, they reached the page and its visitor as they are.
    """
    if not a.help or parser is None:
        return a.help or ""
    try:
        return parser._get_formatter()._expand_help(a)
    except (KeyError, TypeError, ValueError):  # a lone "%": --help itself fails on it
        return a.help


def serialize_action(
    a: argparse.Action, parser: argparse.ArgumentParser | None = None
) -> dict[str, Any]:
    """Project one :class:`argparse.Action` of ``parser`` into a JSON-friendly dict."""
    flags: list[str] = list(a.option_strings)
    # ``BooleanOptionalAction`` registers ``--x`` and ``--no-x`` on one action.
    # The off spelling is kept apart, so the page can build either one.
    off_flags: list[str] = []
    if isinstance(a, argparse.BooleanOptionalAction):
        off_flags = [f for f in flags if f.startswith("--no-")]
        flags = [f for f in flags if f not in off_flags]
    return {
        "dest": a.dest,
        "flags": flags,
        "off_flags": off_flags,
        "kind": _action_kind(a),
        "choices": list(a.choices) if a.choices else None,
        "required": bool(a.required),
        "default": _safe_default(a.default),
        "help": _printed_help(a, parser).strip(),
        "nargs": a.nargs if isinstance(a.nargs, (str, int)) else None,
        # ``append`` and ``extend`` take the flag once per value (``--tag a
        # --tag b``); the page repeats it rather than writing ``--tag 'a b'``.
        "multiple": isinstance(a, (argparse._AppendAction, argparse._ExtendAction)),
        "metavar": (
            a.metavar
            if isinstance(a.metavar, str)
            else (a.metavar[0] if isinstance(a.metavar, tuple) else None)
        ),
    }


def walk_parser(parser: argparse.ArgumentParser) -> dict[str, Any]:
    """
    Walk an :class:`argparse.ArgumentParser` into a serialisable tree.

    The shape mirrors ``argparse`` itself: a ``prog`` / ``description``
    pair, a list of leaf actions, and a (possibly empty)
    ``sub_commands`` dict for any nested sub-parsers.

    Help / version actions are filtered out; they exist only on the
    CLI surface, not in a GUI.

    See also :func:`walk` for the framework-agnostic entry point that
    dispatches between this and :func:`walk_click`.
    """
    actions: list[dict[str, Any]] = []
    sub_commands: dict[str, dict[str, Any]] = {}
    for a in parser._actions:
        if isinstance(a, argparse._SubParsersAction):
            # ``add_parser("checkout", aliases=["co"])`` files the same parser
            # under every alias in ``choices``: each alias became a second,
            # identical section of the page. One section per parser, under
            # the name it was declared with.
            seen: set[int] = set()
            for name, sub in a.choices.items():
                if id(sub) in seen:
                    continue
                seen.add(id(sub))
                sub_commands[name] = walk_parser(sub)
        elif isinstance(a, (argparse._HelpAction,)) or a.dest == argparse.SUPPRESS:
            continue
        elif a.help == argparse.SUPPRESS:
            # ``help=argparse.SUPPRESS`` is the author hiding an option. The
            # page showed it anyway, with "==SUPPRESS==" as its help text.
            continue
        elif getattr(a, "version", None) is not None:
            # ``action="version"``: version banner, not a user input.
            continue
        else:
            actions.append(serialize_action(a, parser))
    description: str = parser.description or ""
    if "%(prog)" in description:  # the one case where argparse formats it
        description = description % {"prog": parser.prog}
    return {
        "prog": parser.prog,
        "description": description.strip(),
        "actions": actions,
        "sub_commands": sub_commands,
    }
