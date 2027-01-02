"""
The command-line contract of lot 7 (2026-12-28), held by both commands here.

stdout carries the result alone; JSON is one envelope ``{ok, data, error}``
asked for with ``--json``; a failure from outside the code is one line on
stderr; Ctrl-C exits 130; a bug keeps its traceback. The audit is a yes/no
check that gates a build, so it answers as grep does: 0 covered, 1 faults
found, 2 when it could not run.

Author
------
`Warith HARCHAOUI, Ph.D. <https://www.linkedin.com/in/warith-harchaoui/>`_
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import click
import pytest
from click.testing import CliRunner
from os_helper import envelope as _envelope

from sprezzature_cli_gui import _contract, audit_cli
from sprezzature_cli_gui import cli as generator

REPO = Path(__file__).resolve().parents[1]
SPEC = "argparse:ArgumentParser"


def _runner() -> CliRunner:
    return CliRunner()


def test_the_walked_tree_is_a_successful_envelope() -> None:
    result = _runner().invoke(generator.main, [SPEC, "--json"])
    assert result.exit_code == 0, result.output
    envelope = json.loads(result.stdout)
    assert envelope["ok"] is True and envelope["error"] is None
    assert "options" in envelope["data"] or "prog" in envelope["data"]


def test_the_json_file_holds_the_bare_tree(tmp_path: Path) -> None:
    out = tmp_path / "tree.json"
    result = _runner().invoke(generator.main, [SPEC, "--json", "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert result.stdout == ""
    assert "ok" not in json.loads(out.read_text(encoding="utf-8"))
    assert "wrote" in result.stderr


def test_a_bad_spec_is_a_failed_envelope_and_one_line() -> None:
    result = _runner().invoke(generator.main, ["no_such_module_here:factory", "--json"])
    assert result.exit_code == 1
    envelope = json.loads(result.stdout)
    assert envelope["ok"] is False and envelope["data"] is None
    assert envelope["error"]["type"] == "GenerationError"
    assert len(result.stderr.strip().splitlines()) == 1
    assert result.stderr.startswith("Error: GenerationError: ")


@pytest.mark.parametrize("tool", [generator.main, audit_cli.main])
def test_a_usage_error_under_json_prints_the_failed_envelope(tool: click.Command) -> None:
    """A mistyped option left stdout empty: the caller parsed nothing."""
    result = _runner().invoke(tool, ["--nope", "--json"])
    assert result.exit_code == 2 and "--nope" in result.stderr
    assert json.loads(result.stdout)["error"]["type"] == "NoSuchOption"


def test_a_missing_page_makes_the_audit_exit_two(tmp_path: Path) -> None:
    page = tmp_path / "missing.html"
    result = _runner().invoke(audit_cli.main, [SPEC, str(page), "--json"])
    assert result.exit_code == 2
    assert json.loads(result.stdout)["error"]["type"] == "FileNotFoundError"
    assert result.stderr.strip().splitlines() == [f"Error: FileNotFoundError: {page}: no such file"]


def test_faults_found_stay_ok_and_exit_one(tmp_path: Path) -> None:
    page = tmp_path / "page.html"
    page.write_text("<html></html>", encoding="utf-8")
    parser_spec = tmp_path / "tool.py"
    parser_spec.write_text(
        "import argparse\n\ndef make():\n"
        "    p = argparse.ArgumentParser(prog='t')\n"
        "    p.add_argument('--loud', action='store_true')\n"
        "    return p\n",
        encoding="utf-8",
    )
    result = _runner().invoke(audit_cli.main, [f"{parser_spec}:make", str(page), "--json"])
    assert result.exit_code == 1, result.output
    envelope = json.loads(result.stdout)
    assert envelope["ok"] is True and envelope["data"]["findings_total"] >= 1


def test_writing_a_file_keeps_stdout_empty(tmp_path: Path) -> None:
    out = tmp_path / "gui.json"
    result = _runner().invoke(generator.main, [SPEC, "--json", "--out", str(out)])
    assert result.stdout == "" and result.stderr


def test_ctrl_c_exits_130(monkeypatch: pytest.MonkeyPatch) -> None:
    def interrupted(*_a: object, **_kw: object) -> dict:
        raise KeyboardInterrupt

    monkeypatch.setattr(generator, "build_tree", interrupted)
    result = _runner().invoke(generator.main, [SPEC, "--json"])
    assert result.exit_code == _envelope.INTERRUPTED
    assert json.loads(result.stdout)["error"]["type"] == "KeyboardInterrupt"


def test_a_bug_keeps_its_traceback(monkeypatch: pytest.MonkeyPatch) -> None:
    def buggy(*_a: object, **_kw: object) -> dict:
        raise ZeroDivisionError("a bug")

    monkeypatch.setattr(generator, "build_tree", buggy)
    result = _runner().invoke(generator.main, [SPEC])
    assert isinstance(result.exception, ZeroDivisionError)


def test_format_json_is_refused_with_the_flag_that_replaced_it(tmp_path: Path) -> None:
    page = tmp_path / "page.html"
    page.write_text("<html></html>", encoding="utf-8")
    result = _runner().invoke(audit_cli.main, [SPEC, str(page), "--format", "json"])
    assert result.exit_code == 2
    assert "--json" in result.stderr


def test_both_commands_keep_the_contract() -> None:
    assert isinstance(generator.main, _contract.Command)
    assert isinstance(audit_cli.main, _contract.Command)


def test_no_command_offers_json_as_a_format_choice() -> None:
    for command in (generator.main, audit_cli.main):
        for param in command.params:
            if isinstance(param.type, click.Choice):
                assert "json" not in param.type.choices, (command.name, param.name)
    pattern = re.compile(r"Choice\(\s*\[[^\]]*[\"']json[\"']", re.S)
    sources = [*REPO.glob("sprezzature_cli_gui/**/*.py"), *REPO.glob("scripts/*.py")]
    assert [str(p) for p in sources if pattern.search(p.read_text(encoding="utf-8"))] == []


def test_the_envelope_comes_from_os_helper_and_stays_light() -> None:
    """No copy of the envelope is left, and the CLI imports pull neither requests nor yaml."""
    assert not (REPO / "sprezzature_cli_gui" / "_envelope.py").exists()
    probe = (
        "import sys\n"
        "import sprezzature_cli_gui.cli, sprezzature_cli_gui._contract\n"
        "heavy = sorted(m for m in sys.modules if m.split('.')[0] in ('requests', 'yaml'))\n"
        "print('os_helper.envelope' in sys.modules, heavy)\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", probe], cwd=REPO, capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.strip() == "True []"
