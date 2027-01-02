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


_TWO_COMMANDS = """\
Usage: tool [OPTIONS] COMMAND

Commands:
  good  Works.
  bad   Fails on --help.
"""


def _help_where(failure: BaseException) -> object:
    """A ``_run_help`` stand-in: ``tool bad --help`` raises ``failure``."""

    def run(cmdline: str) -> str:
        if cmdline == "tool":
            return _TWO_COMMANDS
        if cmdline == "tool bad":
            raise failure
        return "Usage: tool good\n"

    return run


def test_a_sub_command_whose_help_fails_is_named_on_stderr(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """It used to vanish from the page with no word said."""
    monkeypatch.setattr(help_text, "_run_help", _help_where(OSError("timed out")))
    tree = walk_from_help("tool")
    assert list(tree["sub_commands"]) == ["good"]
    err = capsys.readouterr().err
    assert "bad" in err and "timed out" in err


def test_a_bug_while_reading_a_sub_command_is_raised(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only a command that cannot run is skipped; a bug in the reader is not."""
    monkeypatch.setattr(help_text, "_run_help", _help_where(KeyError("bug")))
    with pytest.raises(KeyError):
        walk_from_help("tool")


def test_claps_possible_values_are_a_set_of_choices(monkeypatch: pytest.MonkeyPatch) -> None:
    """EXAMPLES.md promises a dropdown when the help line spells the choices out."""
    text = (
        "Usage: tool [OPTIONS]\n\nOptions:\n"
        "  -f, --format <FORMAT>  Output [default: json] [possible values: json, yaml]\n"
    )
    (action,) = _walk(monkeypatch, text)["actions"]
    assert (action["kind"], action["choices"], action["default"]) == (
        "choice",
        ["json", "yaml"],
        "json",
    )


@pytest.mark.parametrize(
    ("cmdline", "text", "prog"),
    [
        ("docker compose", "Usage:  docker compose [OPTIONS] COMMAND\n", "docker compose"),
        ("/usr/bin/docker compose", "Usage:  docker compose [OPTIONS]\n", "docker compose"),
        ("python3 tool.py", "usage: tool.py [-h]\n", "tool.py"),
        ("git commit", "no usage line here\n", "git commit"),
        ("./mytool --global-flag x", "no usage line here\n", "mytool"),
    ],
)
def test_the_words_of_a_sub_command_stay_in_the_command(cmdline: str, text: str, prog: str) -> None:
    """The page of ``docker compose`` built ``docker up``, which is another command."""
    assert help_text._extract_prog(cmdline, text) == prog


def test_a_manual_page_is_read_through_its_bold(tmp_path: Path) -> None:
    """``git commit --help`` prints a man page: piped, bold is a letter, a backspace, the letter."""
    script = tmp_path / "man.py"
    script.write_text(
        "def bold(s): return ''.join(c + chr(8) + c for c in s)\n"
        "print(bold('OPTIONS') + '\\n       ' + bold('-a') + ', ' + bold('--all'))\n"
        "print('           Everything.')\n",
        encoding="utf-8",
    )
    tree = walk_from_help(f"{shlex.quote(sys.executable)} {shlex.quote(str(script))}")
    assert [(a["flags"], a["help"]) for a in tree["actions"]] == [(["-a", "--all"], "Everything.")]


def test_a_help_that_reads_as_nothing_says_so(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A page with no field came out with exit 0 and no word said."""
    assert _walk(monkeypatch, "Just prose.\n")["actions"] == []
    assert "the page has no field" in capsys.readouterr().err
