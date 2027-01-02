"""
The audit command — ``sprezzature-cli-gui-audit``.

Takes the same parser spec the generator takes, plus the page it produced,
and reports where the two have drifted apart. Running it on a page you just
generated is pointless by construction; running it on a page committed last
month, against a CLI that has moved since, is the whole point.

Author
------
`Warith HARCHAOUI, Ph.D. <https://www.linkedin.com/in/warith-harchaoui/>`_
"""

from __future__ import annotations

from pathlib import Path

import click
from os_helper import envelope as _envelope

from sprezzature_cli_gui import _contract
from sprezzature_cli_gui._generate import build_tree
from sprezzature_cli_gui.audit import audit

#: How much of a page is searched for a NUL: git's own test for a binary file.
_BINARY_HEAD: int = 8000


class _Audit(_contract.Command):
    """A yes/no check: 0 covered, 1 faults found, 2 could not run, as grep."""

    exit_code_on_failure = 2


@click.command(
    cls=_Audit,
    context_settings={"help_option_names": ["-h", "--help"]},
    help=(
        "Check that a generated GUI still covers the command-line tool it was "
        "generated from: every flag reachable, no field building an option the "
        "parser rejects, no choice quietly dropped."
    ),
    epilog=(
        "Examples:\n\n"
        "  \b\n"
        "  sprezzature-cli-gui-audit mytool.cli:build_parser gui.html\n"
        "  sprezzature-cli-gui-audit pkg.mod:factory gui.html --json\n\n"
        "Exits 1 when the page and the parser disagree, so it gates a build "
        "the way the lint half of every other brick does, and 2 when the "
        "audit could not run (a bad spec, an unreadable page).\n\n"
        "⭐️ on GitHub: https://github.com/warith-harchaoui/sprezzature-cli-gui"
    ),
)
@click.version_option(package_name="sprezzature-cli-gui")
@click.argument("spec")
@click.argument("page", type=click.Path(path_type=Path))
@click.option(
    "--prog",
    default=None,
    help=(
        "Override the program name, as the generator's --prog does. A Click "
        "group reports its function name, which is rarely the installed "
        "console-script name."
    ),
)
# JSON is --json since lot 7 (2026-12-28); --format names it when asked.
@click.option(
    "--format",
    "fmt",
    type=_contract.FormatChoice(["text"]),
    default="text",
    show_default=True,
    help="Output shape of the report. JSON is --json.",
)
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    help="Print one JSON envelope {ok, data, error} instead of the text report.",
)
def main(spec: str, page: Path, prog: str | None, fmt: str, as_json: bool) -> None:
    """Report where a generated page no longer matches its CLI."""
    # `fmt` is read by nobody on purpose: FormatChoice only lets "text" through,
    # so the option exists to refuse --format json with the flag that replaced it.
    # Failures are raised, not printed: the contract makes each one Error: line,
    # a failed envelope under --json, and exit 2, which tells "could not run"
    # from "the page disagrees" (1). Before 1.9.0 both exited 1.
    if not page.is_file():
        reason = "not a regular file" if page.exists() else "no such file"
        raise FileNotFoundError(f"{page}: {reason}")
    # A page in another encoding is read anyway. Bytes that are not UTF-8 are
    # replaced: the attributes the audit reads are ASCII, so a replaced byte
    # costs no finding. A NUL near the start (git's own test) is the exception:
    # a binary file or a UTF-16 page has no attribute to read, and the report
    # said that the page had lost every option.
    raw = page.read_bytes()
    if b"\0" in raw[:_BINARY_HEAD]:
        raise ValueError(
            f"{page} is not UTF-8 text: it holds NUL bytes, as a binary file or a UTF-16 "
            "page does. Save it as UTF-8."
        )
    text = raw.decode("utf-8", errors="replace")
    tree = build_tree(spec, prog=prog)
    findings = audit(tree, text)

    if as_json:
        _envelope.emit(
            {
                "findings_total": len(findings),
                "findings": [
                    {"rule": f.rule, "subject": f.subject, "message": f.message} for f in findings
                ],
            }
        )
    else:
        for finding in findings:
            click.echo(str(finding))
        click.echo(f"{len(findings)} finding(s)." if findings else "The page covers the CLI.")
    if findings:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
