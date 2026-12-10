"""
sprezzature_cli_gui.schema
===================

The one shape every CLI framework gets flattened into, and the function
that does the flattening.

Whichever of the three supported frameworks built the target CLI, this
module reduces it to the same plain dict shape (``prog`` / ``description`` /
``actions`` / ``sub_commands``), so the renderer that builds the HTML page
never has to know or care which framework it came from. This module holds
the pieces every adapter shares (a sentinel value marking "no default was
given", and a helper that makes a default JSON-serialisable), plus
:func:`walk`, the single entry point the rest of the package calls.

:func:`walk` imports the actual per-framework adapters only when it runs,
inside the function body rather than at the top of this file. That keeps
this module's own imports free of any dependency on
:mod:`sprezzature_cli_gui.adapters`, which avoids a circular import: the
adapters need this module's shared helpers, and if this module imported
them back at load time, the two would need each other before either had
finished loading.

Author
------
`Warith HARCHAOUI, Ph.D. <https://www.linkedin.com/in/warith-harchaoui/>`_
"""

from __future__ import annotations

import argparse
from typing import Any

#: Sentinel returned by :func:`_safe_default` for defaults we cannot
#: safely serialise to JSON. The HTML treats it as "no default
#: published" and leaves the form field empty.
NO_DEFAULT: object = object()


def _safe_default(default: Any) -> Any:
    """Return a JSON-serialisable representation of an argparse default."""
    if default is argparse.SUPPRESS or default is None:
        return None
    if isinstance(default, (str, int, float, bool)):
        return default
    if isinstance(default, (list, tuple)):
        return [_safe_default(d) for d in default]
    return str(default)


#: The field kinds the renderer draws.
KINDS: frozenset[str] = frozenset({"bool", "count", "int", "float", "choice", "file", "text"})

#: How deep sub-commands may nest in a tree received from outside. The
#: deepest real CLI in the suite's tests nests three levels; past this, a
#: tree is a recursion bomb, and it used to reach the renderer and answer 500.
MAX_DEPTH: int = 32

#: How many actions a received tree may hold, all sub-commands counted.
MAX_ACTIONS: int = 5000


def check_tree(tree: Any) -> None:
    """
    Refuse a tree the renderer would misread, before it reads it.

    The HTTP surface takes trees from callers it does not know. A tree with
    ``"flags": "--name"`` (a string, not a list) rendered a field for the
    flag ``-``, a plausible page that builds a wrong command; a tree nested a
    few thousand levels deep raised ``RecursionError`` and answered 500.

    Parameters
    ----------
    tree : Any
        What the caller sent as a tree.

    Raises
    ------
    ValueError
        Naming the first place that is not the walker's shape, or the limit
        crossed (:data:`MAX_DEPTH`, :data:`MAX_ACTIONS`).
    """
    budget = [MAX_ACTIONS]

    def node(value: Any, where: str, depth: int) -> None:
        if depth > MAX_DEPTH:
            raise ValueError(f"{where}: sub-commands nest deeper than {MAX_DEPTH} levels")
        if not isinstance(value, dict):
            raise ValueError(f"{where}: expected an object, got {type(value).__name__}")
        if not isinstance(value.get("prog"), str) and depth == 0:
            raise ValueError(f"{where}.prog: expected a string")
        if not isinstance(value.get("description", ""), str):
            raise ValueError(f"{where}.description: expected a string")
        actions = value.get("actions")
        if not isinstance(actions, list):
            raise ValueError(f"{where}.actions: expected a list")
        budget[0] -= len(actions)
        if budget[0] < 0:
            raise ValueError(f"the tree holds more than {MAX_ACTIONS} actions")
        for i, action in enumerate(actions):
            here = f"{where}.actions[{i}]"
            if not isinstance(action, dict):
                raise ValueError(f"{here}: expected an object")
            if not isinstance(action.get("dest"), str) or not action["dest"]:
                raise ValueError(f"{here}.dest: expected a non-empty string")
            for key in ("flags", "off_flags"):
                flags = action.get(key, [])
                if flags is None and key == "off_flags":
                    continue
                if not isinstance(flags, list) or not all(isinstance(f, str) for f in flags):
                    raise ValueError(f"{here}.{key}: expected a list of strings")
            if action.get("kind") not in KINDS:
                raise ValueError(f"{here}.kind: expected one of {sorted(KINDS)}")
            choices = action.get("choices")
            if choices is not None and not isinstance(choices, list):
                raise ValueError(f"{here}.choices: expected a list or null")
        subs = value.get("sub_commands", {})
        if not isinstance(subs, dict):
            raise ValueError(f"{where}.sub_commands: expected an object")
        for name, sub in subs.items():
            node(sub, f"{where}.sub_commands[{name!r}]", depth + 1)

    node(tree, "tree", 0)


def walk(obj: Any, *, prog: str | None = None) -> dict[str, Any]:
    """
    Walk a CLI object (argparse, Click or Typer) into the canonical tree.

    Single entry point for the HTML renderer: it does not need to
    know which framework produced the input.

    Parameters
    ----------
    obj : argparse.ArgumentParser, click.Command or typer.Typer
        The CLI to introspect. A ``typer.Typer`` is converted with typer's own
        ``get_command`` and then walked as Click, because that is what it
        becomes; there is no third adapter.
    prog : str or None, optional
        Override the top-level ``prog`` field, which both the page
        header and the built command line are seeded from. Needed
        because a Click ``Group`` has no equivalent of argparse's
        explicit ``prog=`` kwarg: its own ``name`` defaults to the
        decorated function's name (e.g. ``main``), which is usually
        not the installed console-script name (e.g.
        ``sprezzature-maps``). Left unset, that mismatch means the
        page's "Build command" output assembles a command line that
        does not exist. Only affects the root of the tree; a
        sub-command's own name is unaffected.

    Returns
    -------
    dict
        Canonical parser tree (``prog``, ``description``, ``actions``,
        ``sub_commands``).

    Raises
    ------
    TypeError
        If ``obj`` is none of the three. The message names what was passed,
        because the common mistake is handing over the *module* or the
        *function* rather than the parser.
    """
    if isinstance(obj, argparse.ArgumentParser):
        # Lazy import keeps this module free of a top-level dependency
        # on the adapters package (which imports back from here).
        from sprezzature_cli_gui.adapters.argparse import walk_parser

        tree = walk_parser(obj)
        if prog is not None:
            tree["prog"] = prog
        return tree
    # Click is a base dependency, but the import stays lazy and guarded so
    # the argparse path never pays for it and survives its removal by hand.
    try:
        import click  # noqa: WPS433
    except ImportError:
        click = None  # type: ignore[assignment]
    if click is not None and isinstance(obj, click.Command):
        from sprezzature_cli_gui.adapters.click import walk_click

        return walk_click(obj, prog=prog)
    # A Typer app is NOT a click.Command -- typer builds one on demand -- so it
    # reached the refusal below and the documented support was a claim only.
    #
    # The route this adapter's own docstring named, ``app.cli``, does not exist
    # on typer 0.20: checked, not assumed. ``typer.main.get_command`` is the
    # supported conversion and returns a ``TyperCommand``, which *is* a
    # ``click.Command`` -- so the result goes through the Click adapter rather
    # than growing a third one for a framework that is Click underneath.
    try:
        import typer  # noqa: WPS433
    except ImportError:
        typer = None  # type: ignore[assignment]
    if typer is not None and isinstance(obj, typer.Typer):
        from typer.main import get_command

        from sprezzature_cli_gui.adapters.click import walk_click

        return walk_click(get_command(obj), prog=prog)

    raise TypeError(
        "walk() expected argparse.ArgumentParser, click.Command or typer.Typer, "
        f"got {type(obj).__name__}"
    )
