"""
The HTTP surface refuses what it cannot render, and takes what the command line takes.

Defects pinned here, by class:

* a malformed tree reached the renderer or the audit: ``"flags": "--a"`` (a
  string) rendered a field for the flag ``-``; a tree nested 3000 levels
  answered 500 (``RecursionError``); a malformed schema sent to ``/v1/audit``
  answered 500;
* the page given to ``/v1/audit`` had no size limit;
* options the command line takes (``--prog``, ``--offline``) were missing
  from ``/v1/render``, ``--prog`` was missing from ``/v1/audit``, and the
  title defaulted to "CLI GUI" where the command line uses the program name.

Author
------
`Warith HARCHAOUI, Ph.D. <https://www.linkedin.com/in/warith-harchaoui/>`_
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sprezzature_cli_gui import api
from sprezzature_cli_gui.audit_cli import main as audit_main
from sprezzature_cli_gui.cli import main as cli_main

client = TestClient(api.app, raise_server_exceptions=False)


def _tree() -> dict[str, Any]:
    return client.get("/v1/example").json()["tree"]


def _deep(levels: int) -> dict[str, Any]:
    root: dict[str, Any] = {"prog": "x", "description": "", "actions": [], "sub_commands": {}}
    node = root
    for _ in range(levels):
        child: dict[str, Any] = {"prog": "s", "description": "", "actions": [], "sub_commands": {}}
        node["sub_commands"]["s"] = child
        node = child
    return root


@pytest.mark.parametrize(
    "tree",
    [
        _deep(3000),
        {"prog": "x", "actions": [{"dest": "a", "flags": "--a", "kind": "text"}]},
        {"prog": "x", "actions": [{"dest": "a", "flags": ["--a"], "kind": "slider"}]},
        {"prog": "x", "actions": [1]},
        {"prog": "x", "actions": [], "sub_commands": ["a"]},
    ],
    ids=["too-deep", "flags-a-string", "unknown-kind", "action-not-object", "subs-a-list"],
)
def test_a_malformed_tree_is_refused_on_both_routes(tree: dict[str, Any]) -> None:
    """400 with a reason, never a page and never a 500."""
    render = client.post("/v1/render", json={"tree": tree})
    assert render.status_code == 400, render.text[:200]
    audit = client.post("/v1/audit", json={"schema": tree, "page": "<html></html>"})
    assert audit.status_code == 400, audit.text[:200]


def test_an_oversized_page_is_refused() -> None:
    """413, before any regular expression runs over it."""
    page = "x" * (api.MAX_PAGE_BYTES + 1)
    assert client.post("/v1/audit", json={"schema": _tree(), "page": page}).status_code == 413


def test_a_lone_surrogate_in_the_page_is_audited_not_a_500() -> None:
    """Valid JSON that UTF-8 cannot encode: the size check used to raise on it."""
    body = json.dumps({"schema": _tree(), "page": "<html>SURROGATE</html>"})
    body = body.replace("SURROGATE", "\\ud800")
    response = client.post(
        "/v1/audit", content=body.encode(), headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 200, response.text[:200]


def test_the_render_route_takes_every_option_of_the_command_line() -> None:
    """Same names as the generator's options, except those that only make sense in a shell."""
    shell_only = {"spec", "from_help", "out", "json_"}
    cli_options = {p.name for p in cli_main.params} - shell_only - {"version", "help"}
    assert cli_options <= set(api.RenderRequest.model_fields)
    audit_options = {p.name for p in audit_main.params} - {"spec", "page", "fmt", "as_json"}
    audit_options -= {"version", "help"}
    assert audit_options <= set(api.AuditRequest.model_fields)


def test_the_title_and_prog_mean_what_they_mean_on_the_command_line() -> None:
    """The title defaults to the program name; prog replaces it everywhere."""
    page = client.post("/v1/render", json={"tree": _tree(), "offline": True}).text
    assert "<title>greet</title>" in page
    renamed = client.post("/v1/render", json={"tree": _tree(), "prog": "hello"}).text
    assert "<title>hello</title>" in renamed and 'const parts = ["hello"]' in renamed
    findings = client.post(
        "/v1/audit", json={"schema": _tree(), "page": renamed, "prog": "hello"}
    ).json()
    assert findings["findings_total"] == 0
