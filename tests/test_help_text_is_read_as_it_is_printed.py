"""
``--from-help`` reads help text in the shapes real tools print it.

Three shapes it misread:

* GNU ``--output=FILE`` and ``--color[=WHEN]``: the whole token became the
  flag, with no value, so a checkbox built ``--output=FILE`` literally;
* positional arguments: the section went through the options parser, which
  only knows lines starting with ``-``, so every positional was dropped;
* help printed in a non-UTF-8 encoding raised ``UnicodeDecodeError`` from
  inside subprocess, a traceback instead of a page.

Author
------
`Warith HARCHAOUI, Ph.D. <https://www.linkedin.com/in/warith-harchaoui/>`_
"""

from __future__ import annotations

import shlex
import sys
from pathlib import Path

import pytest

from sprezzature_cli_gui import render_html
from sprezzature_cli_gui.adapters import help_text
from sprezzature_cli_gui.adapters.help_text import walk_from_help
from tests.test_the_built_command_means_what_the_parser_means import _build

_GNU = """\
Usage: gnu [OPTION]... [FILE]...

Options:
  -a, --all                  do not ignore entries starting with .
      --color[=WHEN]         colour the output WHEN
  -o, --output=FILE          write to FILE
"""

_ARGPARSE = """\
usage: tool [-h] [--n N] src [dst] {run,stop} ...

positional arguments:
  src         the source
  dst         the destination,
              written over
  {run,stop}
    run       run it
    stop      stop it

options:
  -h, --help  show this help message and exit
  --n N       a count
"""


def _walk(monkeypatch: pytest.MonkeyPatch, text: str) -> dict:
    monkeypatch.setattr(help_text, "_run_help", lambda cmd: text if " " not in cmd.strip() else "")
    return walk_from_help("tool")


def test_a_value_written_into_the_flag_is_split_off(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """``--output=FILE`` is the flag ``--output`` taking a FILE, joined back with ``=``."""
    tree = _walk(monkeypatch, _GNU)
    actions = {a["dest"]: a for a in tree["actions"]}
    assert actions["output"]["flags"] == ["--output", "-o"]
    assert actions["output"]["kind"] == "file" and actions["output"]["attach"] is True
    assert actions["color"]["flags"] == ["--color"] and actions["color"]["metavar"] == "WHEN"
    page = render_html(tree)
    edits = {"--color": {"value": "always"}, "--output": {"value": "x.txt"}}
    assert _build(page, 0, edits, tmp_path)[1:] == ["--color=always", "--output=x.txt"]


def test_positionals_are_read_and_sub_commands_are_not_positionals(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``src`` and ``dst`` are fields; ``run`` and ``stop`` stay sub-commands."""
    tree = _walk(monkeypatch, _ARGPARSE)
    positionals = [a for a in tree["actions"] if not a["flags"]]
    assert [a["dest"] for a in positionals] == ["src", "dst"]
    assert positionals[1]["help"] == "the destination, written over"


def test_help_in_another_encoding_is_read_not_raised(tmp_path: Path) -> None:
    """A Latin-1 byte costs one replaced glyph, not a traceback."""
    script = tmp_path / "latin.py"
    script.write_text(
        "import sys\n"
        "sys.stdout.buffer.write(b'Usage: bad\\n\\nOptions:\\n  --caf\\xe9   the flag\\n')\n",
        encoding="utf-8",
    )
    tree = walk_from_help(f"{shlex.quote(sys.executable)} {shlex.quote(str(script))}")
    assert [a["dest"] for a in tree["actions"]] == ["caf�"]
