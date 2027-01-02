"""
sprezzature_cli_gui.loader
====================

Turns a ``"module:factory"`` string into the actual parser object it names.

The caller writes something like ``"mypkg.cli:build_parser"``: the part
before the colon locates the module, either as a dotted import path or as a
plain filesystem path to a ``.py`` file; the part after the colon names a
zero-argument function inside it. This module resolves that string, imports
or loads the file, calls the named function, and returns whatever it hands
back: an :class:`argparse.ArgumentParser`, a :class:`click.Command` or a
:class:`typer.Typer`.

The loader only reads the parser's own structure (flags, sub-commands,
defaults); it never calls ``parse_args`` itself. Importing the module still
runs its top level, so a script without an ``if __name__ == "__main__"``
guard does whatever that top level does; a top level that exits is reported
as one ``ImportError`` rather than obeyed.

Author
------
`Warith HARCHAOUI, Ph.D. <https://www.linkedin.com/in/warith-harchaoui/>`_
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any


@contextmanager
def _inside_the_target(doing: str) -> Iterator[None]:
    """
    Report a crash in the target's own code as one ``ImportError``.

    Importing the module and calling the factory run somebody else's code,
    which can raise anything: a ``SyntaxError``, a ``RuntimeError`` at import
    time, a missing file its own top level opens. Both front doors catch a
    fixed list of exception types to say one sentence and stop, so anything
    off the list used to arrive as a traceback through this package, as though
    the package had crashed.

    Parameters
    ----------
    doing : str
        What was being attempted, for the message.
    """
    try:
        yield
    except ImportError:
        raise
    except SystemExit as exc:
        # A script that parses its arguments at top level, with no
        # ``if __name__ == "__main__"`` guard, parses *this* command's argv on
        # import and exits: the generator then died with the target's usage
        # line and status 2, as though the user had mistyped. ``SystemExit`` is
        # not an ``Exception``, so the clause below never saw it.
        raise ImportError(
            f"{doing} exited (status {exc.code!r}) instead of returning; a script "
            "that parses its arguments at import time needs an "
            '`if __name__ == "__main__":` guard before it can be read'
        ) from exc
    except Exception as exc:
        raise ImportError(f"{doing} failed: {type(exc).__name__}: {exc}") from exc


def load_parser_from_spec(spec: str) -> Any:
    """
    Load a parser factory from a ``module:callable`` spec.

    Two forms are accepted, distinguished by whether the module part
    looks like a filesystem path:

    * ``"path/to/file.py:factory"``: load the file as an anonymous
      module via :mod:`importlib.util`; works on any standalone
      script, no package install needed.
    * ``"dotted.module:factory"``: :func:`importlib.import_module`;
      the module is installed, or sits under the current directory.

    The name after the colon is normally a zero-argument factory
    function that *returns* the parser or command; if it instead names
    an already-built ``argparse.ArgumentParser`` or ``click.Command`` /
    ``click.Group`` directly, that object is used as is rather than
    called. This matters for Click in particular: a ``click.Command``
    is itself callable, and calling one runs it for real instead of
    handing it back, so a raw command object is never invoked here.

    Parameters
    ----------
    spec : str
        The ``"<module>:<factory>"`` string.

    Returns
    -------
    argparse.ArgumentParser, click.Command or typer.Typer
        The parser resolved from the named factory (or object). The
        function does *not* call ``parse_args``; it consumes the
        parser by introspection only.

    Raises
    ------
    ValueError
        If ``spec`` contains no ``:`` separator, or the factory returns
        something that is none of the three parser types.
    FileNotFoundError
        If the module part is a file path that does not exist.
    AttributeError
        If the module has no attribute named after the colon.
    ImportError
        If the module cannot be imported, or its code or the factory raises.
    """
    if ":" not in spec:
        raise ValueError(
            f"Spec '{spec}' must be of the form 'module:factory' "
            f"(e.g. 'path/to/cli.py:make_parser')."
        )
    mod_part, _, factory_name = spec.rpartition(":")
    # File-path form?
    if mod_part.endswith(".py") or "/" in mod_part or mod_part.startswith("./"):
        mod_path: Path = Path(mod_part).resolve()
        if not mod_path.is_file():
            raise FileNotFoundError(f"No such file: {mod_path}")
        spec_obj = importlib.util.spec_from_file_location("_cli_to_gui_target", mod_path)
        if spec_obj is None or spec_obj.loader is None:
            raise ImportError(f"Could not load {mod_path} as a module")
        mod = importlib.util.module_from_spec(spec_obj)
        # Adding the file's parent dir to sys.path lets the target
        # script's own ``import`` statements resolve siblings.
        parent: str = str(mod_path.parent)
        if parent not in sys.path:
            sys.path.insert(0, parent)
        with _inside_the_target(f"importing {mod_path}"):
            spec_obj.loader.exec_module(mod)
    else:
        # An installed command gets its own bin/ on sys.path, never the current
        # directory as `python -m` does: from a project's root, `mypkg.cli:app`
        # answered "No module named 'mypkg'".
        here: str = os.getcwd()
        if here not in sys.path:
            sys.path.insert(0, here)
        with _inside_the_target(f"importing '{mod_part}'"):
            mod = importlib.import_module(mod_part)
    factory = getattr(mod, factory_name, None)
    if factory is None:
        raise AttributeError(f"Module '{mod_part}' has no attribute '{factory_name}'.")

    # Click and Typer are base dependencies. They are still imported lazily,
    # and guarded, so the argparse path keeps working in an environment where
    # one of them has been removed by hand (see CODING.md).
    try:
        import click  # noqa: WPS433  (lazy by design)
    except ImportError:
        click = None  # type: ignore[assignment]
    try:
        import typer  # noqa: WPS433  (lazy by design)
    except ImportError:
        typer = None  # type: ignore[assignment]

    # The documented contract is a zero-argument factory that RETURNS a
    # parser/command. But naming an already-built parser or command
    # object directly is a natural mistake, and for Click it is a real
    # footgun: click.Command / click.Group are themselves callable, and
    # calling one runs it for real (click.BaseCommand.__call__ invokes
    # ``main()``, which can raise SystemExit or execute the target
    # CLI's own logic against whatever is in sys.argv). So an object
    # that already looks like a parser is used as is; only something
    # else gets called as a factory.
    #
    # ``typer.Typer`` carries the identical footgun and was missing from this
    # list: it is callable too, and `sprezzature-cli-gui mod:app` on a Typer
    # app *ran the app*, which answered "No such command 'mod:app'" in Typer's
    # own rich box -- an error that looks like the user's CLI rejecting their
    # spec, when in fact this loader had just invoked it.
    if (
        isinstance(factory, argparse.ArgumentParser)
        or (click is not None and isinstance(factory, click.Command))
        or (typer is not None and isinstance(factory, typer.Typer))
    ):
        parser_obj = factory
    else:
        with _inside_the_target(f"calling '{spec}'"):
            parser_obj = factory()

    # Adapter dispatch (see :func:`walk`): an argparse.ArgumentParser
    # or any Click Command counts. Anything else is rejected with an
    # actionable error message: we name both frameworks the adapter
    # understands so the user knows what to return.
    if isinstance(parser_obj, argparse.ArgumentParser):
        return parser_obj
    if click is not None and isinstance(parser_obj, click.Command):
        return parser_obj
    # A Typer app is returned as is; `schema.walk` converts it with typer's own
    # `get_command`. Converting here instead would hide from the caller what
    # they actually handed over.
    if typer is not None and isinstance(parser_obj, typer.Typer):
        return parser_obj
    raise ValueError(
        f"Factory '{spec}' returned a "
        f"{type(parser_obj).__name__}; expected argparse.ArgumentParser, "
        f"click.Command or typer.Typer. Click and Typer both come with "
        f"`pip install sprezzature-cli-gui`; reinstall it if either is missing."
    )
