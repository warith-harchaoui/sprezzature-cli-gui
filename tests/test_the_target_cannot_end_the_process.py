"""
Reading a CLI must not let the CLI end the reading process.

A script that calls ``parse_args()`` at top level, with no main guard, parses
the *generator's* argv when it is imported and calls ``sys.exit``. The loader
caught ``Exception``, which ``SystemExit`` is not, so the generator died with
the target's usage line and status 2. The class is any exit from the
target's code, at import or in the factory.

Author
------
`Warith HARCHAOUI, Ph.D. <https://www.linkedin.com/in/warith-harchaoui/>`_
"""

from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner

from sprezzature_cli_gui.cli import main
from sprezzature_cli_gui.loader import load_parser_from_spec

_AT_IMPORT = """\
import argparse
p = argparse.ArgumentParser()
p.add_argument("--n", required=True)
p.parse_args()
def make():
    return p
"""

_IN_FACTORY = """\
import sys
def make():
    sys.exit(3)
"""


@pytest.mark.parametrize("source", [_AT_IMPORT, _IN_FACTORY], ids=["import", "factory"])
def test_an_exit_in_the_target_is_an_import_error(tmp_path: Path, source: str) -> None:
    """The loader turns the target's exit into the one error the front doors report."""
    script = tmp_path / "tool.py"
    script.write_text(source, encoding="utf-8")
    with pytest.raises(ImportError, match="exited"):
        load_parser_from_spec(f"{script}:make")


def test_the_command_line_says_one_sentence_for_an_exiting_target(tmp_path: Path) -> None:
    """The generator answers in its own name, not with the target's usage line."""
    script = tmp_path / "tool.py"
    script.write_text(_AT_IMPORT, encoding="utf-8")
    result = CliRunner().invoke(main, [f"{script}:make"])
    assert result.exit_code == 1
    assert "Error: GenerationError:" in result.output
    assert "__main__" in result.output
