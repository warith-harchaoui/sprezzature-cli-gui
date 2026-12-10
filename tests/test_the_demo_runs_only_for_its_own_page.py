"""
The worked demo's ``POST /run`` runs the CLI only for its own page.

The demo is the pattern a reader copies to wire a page to a command. Its
``/run`` accepted any request: a ``text/plain`` POST from another website
open in the same browser needs no CORS preflight, so that site could run the
wrapped CLI; ``args`` was passed through ``list()`` unchecked, so a string
became one argument per character and a number made ``Popen`` raise after
the 200 had gone out.

Author
------
`Warith HARCHAOUI, Ph.D. <https://www.linkedin.com/in/warith-harchaoui/>`_
"""

from __future__ import annotations

import http.client
import importlib.util
import json
import threading
from collections.abc import Iterator
from http.server import ThreadingHTTPServer
from typing import Any

import pytest

from sprezzature_cli_gui import skill_path


@pytest.fixture()
def server() -> Iterator[tuple[Any, int]]:
    path = skill_path() / "assets" / "examples" / "cli-gui-demo" / "server.py"
    spec = importlib.util.spec_from_file_location("_demo_server", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), module.DemoHandler)
    port = httpd.server_address[1]
    module.PORT = port
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield module, port
    finally:
        httpd.shutdown()
        httpd.server_close()


def _post(port: int, body: Any, headers: dict[str, str]) -> int:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request("POST", "/run", body=json.dumps(body), headers=headers)
    status = conn.getresponse().status
    conn.close()
    return status


def test_a_request_from_another_origin_is_refused(server: tuple[Any, int]) -> None:
    """Another site's Origin, a rebound Host, or a text/plain body: never 200."""
    _, port = server
    body = {"cmd": "optimize", "args": []}
    json_type = {"Content-Type": "application/json"}
    host = {"Host": f"127.0.0.1:{port}"}
    assert _post(port, body, {**json_type, **host, "Origin": "https://evil.example"}) == 403
    assert _post(port, body, {**json_type, "Host": f"evil.example:{port}"}) == 403
    assert _post(port, body, {**host, "Content-Type": "text/plain"}) == 415


def test_args_must_be_a_list_of_strings(server: tuple[Any, int]) -> None:
    """A string or a number in ``args`` is a 400, before anything runs."""
    _, port = server
    headers = {"Content-Type": "application/json", "Host": f"127.0.0.1:{port}"}
    assert _post(port, {"cmd": "optimize", "args": "abc"}, headers) == 400
    assert _post(port, {"cmd": "optimize", "args": [1]}, headers) == 400
    assert _post(port, ["not", "an", "object"], headers) == 400
