"""
A page or a spec the commands cannot use is one sentence, never a traceback.

The audit read its page with ``read_text(encoding="utf-8")`` and no guard: a
page with one Latin-1 byte, or one this user may not read, ended in a
``UnicodeDecodeError`` or ``PermissionError`` traceback. An empty
``--from-help`` spec ran ``--help`` itself as the program. A closed pipe on the
generator's stdout printed "Exception ignored ... BrokenPipeError".

Author
------
`Warith HARCHAOUI, Ph.D. <https://www.linkedin.com/in/warith-harchaoui/>`_
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from sprezzature_cli_gui.audit_cli import main as audit_main
from sprezzature_cli_gui.cli import main as cli_main

_TOOL = """\
import argparse
def make():
    p = argparse.ArgumentParser(prog="tool")
    p.add_argument("--x")
    return p
def wide():
    p = argparse.ArgumentParser(prog="tool")
    for i in range(3000):
        p.add_argument(f"--option-{i}", help="enough text to fill a pipe buffer")
    return p
"""


def _tool(tmp_path: Path) -> str:
    script = tmp_path / "tool.py"
    script.write_text(_TOOL, encoding="utf-8")
    return f"{script}:make"


def test_a_page_in_another_encoding_is_audited(tmp_path: Path) -> None:
    """Replaced bytes, findings as usual, no traceback."""
    page = tmp_path / "page.html"
    page.write_bytes(b'<form data-cli-form data-subcommand="[]">\xff</form>')
    result = CliRunner().invoke(audit_main, [_tool(tmp_path), str(page)])
    assert result.exception is None or isinstance(result.exception, SystemExit)
    assert "flag-not-in-page" in result.output


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads every file")
def test_an_unreadable_page_is_one_sentence(tmp_path: Path) -> None:
    """Click's own usage error (status 2): a sentence that names the file."""
    page = tmp_path / "page.html"
    page.write_text("x", encoding="utf-8")
    page.chmod(0)
    try:
        result = CliRunner().invoke(audit_main, [_tool(tmp_path), str(page)])
    finally:
        page.chmod(0o644)
    assert result.exit_code == 2
    assert "not readable" in result.output


def test_an_empty_from_help_spec_says_it_is_empty() -> None:
    """Not "No such file or directory: '--help'"."""
    result = CliRunner().invoke(cli_main, ["--from-help", ""])
    assert result.exit_code == 1
    assert "empty" in result.output


def test_a_closed_pipe_is_not_a_traceback(tmp_path: Path) -> None:
    """A reader that leaves before the output is written (``| true``) ends quietly.

    Small output sits in Python's buffer and fails only when flushed at exit,
    which Click's own EPIPE handling never sees; large output fails inside
    the write, which Click does handle. Both are checked.
    """
    for factory in ("make", "wide"):
        spec = _tool(tmp_path).replace(":make", f":{factory}")
        proc = subprocess.run(
            f"{sys.executable} -m sprezzature_cli_gui.cli {spec} --json | true",
            shell=True,
            capture_output=True,
            text=True,
            check=False,
        )
        assert "Traceback" not in proc.stderr and "BrokenPipe" not in proc.stderr


@pytest.mark.parametrize(
    "raw",
    [b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR", "<html></html>".encode("utf-16-le")],
    ids=["png", "utf-16"],
)
def test_a_page_that_is_not_text_is_one_sentence(tmp_path: Path, raw: bytes) -> None:
    """Nothing in it can be read, and the report said the page had lost every option."""
    page = tmp_path / "page.html"
    page.write_bytes(raw)
    done = CliRunner().invoke(audit_main, [_tool(tmp_path), str(page)])
    assert done.exit_code == 2
    assert done.stdout == ""
    assert "page.html is not UTF-8 text" in done.stderr


def test_a_port_that_is_not_a_number_is_one_sentence(tmp_path: Path) -> None:
    """``SPREZZATURE_CLI_GUI_PORT=abc`` ended in a ``ValueError`` traceback."""
    done = subprocess.run(
        [sys.executable, "-m", "sprezzature_cli_gui.mcp"],
        capture_output=True,
        text=True,
        env={**os.environ, "SPREZZATURE_CLI_GUI_PORT": "abc"},
        cwd=tmp_path,
        timeout=60,
        check=False,
    )
    assert done.returncode == 2
    assert "'abc' is not a valid integer" in done.stderr
    assert "Traceback" not in done.stderr
