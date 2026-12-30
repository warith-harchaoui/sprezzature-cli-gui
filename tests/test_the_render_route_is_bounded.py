"""
One unauthenticated POST to ``/v1/render`` costs the server a bounded amount.

Defects pinned here:

* the tree had no size limit, so one request could hand the renderer and the
  Tailwind compiler megabytes of descriptions;
* ``offline`` defaulted to false, so any caller could make the server ask the
  CDN for a release and download a ~40 MB Tailwind CLI;
* nothing limited how many Tailwind processes ran at once: each request
  started its own.

Author
------
`Warith HARCHAOUI, Ph.D. <https://www.linkedin.com/in/warith-harchaoui/>`_
"""

from __future__ import annotations

import threading
import time
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sprezzature_cli_gui import api

client = TestClient(api.app, raise_server_exceptions=False)


def _tree(description: str = "") -> dict[str, Any]:
    return {"prog": "x", "description": description, "actions": [], "sub_commands": {}}


def test_an_oversized_tree_is_refused_with_413() -> None:
    """Refused before the renderer or the compiler sees it."""
    response = client.post("/v1/render", json={"tree": _tree("x" * api.MAX_TREE_BYTES)})
    assert response.status_code == 413
    assert str(api.MAX_TREE_BYTES) in response.json()["detail"]


def test_the_http_route_never_asks_the_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Offline unless the caller says otherwise, and saying otherwise is a 400."""
    seen: list[bool] = []

    def fake(tree: dict[str, Any], *, title: str | None, offline: bool) -> str:
        seen.append(offline)
        return "<html></html>"

    monkeypatch.setattr(api, "render_html", fake)
    assert client.post("/v1/render", json={"tree": _tree()}).status_code == 200
    assert seen == [True]
    refused = client.post("/v1/render", json={"tree": _tree(), "offline": False})
    assert refused.status_code == 400
    assert "offline" in refused.json()["detail"]
    assert seen == [True]


def test_compiles_run_a_few_at_a_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """Eight requests at once start at most MAX_CONCURRENT_COMPILES compiles."""
    lock = threading.Lock()
    running = [0, 0]  # now, highest

    def fake(tree: dict[str, Any], *, title: str | None, offline: bool) -> str:
        with lock:
            running[0] += 1
            running[1] = max(running)
        time.sleep(0.2)
        with lock:
            running[0] -= 1
        return "<html></html>"

    monkeypatch.setattr(api, "render_html", fake)
    threads = [
        threading.Thread(
            target=client.post, args=("/v1/render",), kwargs={"json": {"tree": _tree()}}
        )
        for _ in range(8)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert 1 <= running[1] <= api.MAX_CONCURRENT_COMPILES
