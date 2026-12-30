"""
sprezzature-cli-gui: the FastAPI HTTP surface.

Module summary
--------------
Turns a command-line parser's *schema* into a working web form. The schema
is a plain JSON tree — ``prog``, ``description``, ``actions``,
``sub_commands`` — exactly what :func:`sprezzature_cli_gui.schema.walk`
produces from an ``argparse`` parser or a ``click`` command.

The one thing this surface deliberately will not do
----------------------------------------------------
It does **not** accept a ``module:factory`` spec.
:func:`sprezzature_cli_gui.loader.load_parser_from_spec` imports an
arbitrary file or module and calls the factory it names; behind an HTTP
endpoint that is unauthenticated remote code execution, and no amount of
allow-listing makes it safe enough to be worth it.

So the split is: **you** introspect your own parser, in your own process,
with the library — ``walk(parser)`` — and post the resulting tree here to
get the GUI back. The dangerous step never crosses the network, and the
part that does is a pure function of its input.

What ships here
---------------
- ``GET  /health``: a liveness probe.
- ``GET  /v1/example``: a small schema tree, so a caller can see the shape.
- ``POST /v1/render``: schema tree in, GUI HTML out.
- ``POST /v1/audit``: schema tree and generated page in, findings out.

FastAPI and uvicorn are base dependencies since 2026-11-01, so there
is no extra to ask for::

    pip install 'sprezzature-cli-gui'

Then run the app with any ASGI server::

    uvicorn sprezzature_cli_gui.api:app --host 0.0.0.0 --port 8000

Usage example
-------------
>>> # In your own process, with your own parser:
>>> #   from sprezzature_cli_gui.schema import walk
>>> #   tree = walk(build_parser())
>>> # Then:
>>> #   curl -X POST localhost:8000/v1/render \\
>>> #        -H 'content-type: application/json' -d "{\\"tree\\": $tree}"
>>> # Full OpenAPI docs at http://localhost:8000/docs

Author
------
`Warith HARCHAOUI, Ph.D. <https://www.linkedin.com/in/warith-harchaoui/>`_
"""

from __future__ import annotations

import argparse
import json
import threading
from typing import Any

try:
    from fastapi import FastAPI, HTTPException
    from fastapi.responses import HTMLResponse, RedirectResponse
except ImportError as exc:  # pragma: no cover - dependency guard
    raise ImportError(
        "The FastAPI HTTP surface could not import fastapi, which is a base "
        "dependency since 2026-11-01 -- so this is a broken install rather "
        "than a missing extra. Reinstall with: "
        "pip install 'sprezzature-cli-gui'"
    ) from exc

from pydantic import BaseModel, Field

from . import __version__ as _VERSION
from .renderer import render_html
from .schema import check_tree, walk
from .tailwind import TailwindUnavailable

#: The largest page ``/v1/audit`` reads. A generated page is about 20 kB; the
#: audit runs regular expressions over the whole text, so an unbounded page
#: is an unbounded amount of work for one request.
MAX_PAGE_BYTES: int = 5_000_000

#: The largest tree ``/v1/render`` takes, measured as its JSON. The example
#: tree is under 2 kB; a real CLI with every flag described stays far below
#: this. The renderer and the Tailwind compiler both read every byte of it.
MAX_TREE_BYTES: int = 1_000_000

#: How many Tailwind compiles the HTTP surface runs at once. Each one is a
#: subprocess; the route is unauthenticated, so the server sets the pace.
MAX_CONCURRENT_COMPILES: int = 2

_COMPILE_SLOTS = threading.BoundedSemaphore(MAX_CONCURRENT_COMPILES)

app = FastAPI(
    title="sprezzature CLI-GUI API",
    description=(
        "HTTP surface for sprezzature-cli-gui: turn a command-line parser's "
        "schema into a working web form. Schema in, HTML out."
    ),
    version=_VERSION,
    docs_url="/docs",
    redoc_url="/redoc",
)


class RenderRequest(BaseModel):
    """Body for ``POST /v1/render``."""

    tree: dict[str, Any] = Field(
        description=(
            "Parser schema, as sprezzature_cli_gui.schema.walk() returns: "
            "prog, description, actions, sub_commands."
        )
    )
    title: str | None = Field(
        default=None,
        description="Page title for the generated GUI; the program name when omitted.",
    )
    prog: str | None = Field(
        default=None,
        description=(
            "Override the program name in the page and in the built command line, "
            "as the command line's --prog does."
        ),
    )
    offline: bool = Field(
        default=True,
        description=(
            "Compile with the newest Tailwind cached on the server, without asking "
            "the CDN which release is current, as the command line's --offline does. "
            "Always true over HTTP: false is refused with 400, since it would let "
            "any caller make the server download a Tailwind CLI."
        ),
    )


def _example_tree() -> dict[str, Any]:
    """
    A small, real schema tree — walked from a real parser, not hand-written.

    Hand-writing the example would let it drift from what ``walk`` actually
    emits, which is exactly the kind of documentation that is worse than
    none. Building it from a throwaway parser keeps it honest.

    Returns
    -------
    dict
        The schema tree for a two-flag demo parser.
    """
    parser = argparse.ArgumentParser(prog="greet", description="Greet somebody.")
    parser.add_argument("--name", help="Who to greet.")
    parser.add_argument("--loud", action="store_true", help="Shout it.")
    return walk(parser)


@app.get(
    "/health",
    tags=["meta"],
    operation_id="health",
    summary="Check that this GUI-builder server is up",
)
def health() -> dict:
    """
    Liveness probe — no dependency check, just proves the app is up.

    Call this only to diagnose a connection problem.

    Returns
    -------
    dict
        ``{"status": "ok"}``.
    """
    return {"status": "ok"}


@app.get(
    "/v1/example",
    tags=["meta"],
    operation_id="get_example_schema",
    summary="Show the schema shape the renderer expects",
)
def example() -> dict:
    """
    A small schema tree, so a caller can see the shape ``/v1/render`` wants.

    Call this FIRST, before `render_gui`, unless you already know the tree
    format. It returns a worked two-flag example: copy its shape, swap in the
    real command's sub-commands and flags. Reading one example beats guessing
    at a nested schema and getting a 422.

    Returns
    -------
    dict
        ``{"tree": ...}`` for a two-flag demo parser.
    """
    return {"tree": _example_tree()}


@app.post(
    "/v1/render",
    tags=["actions"],
    operation_id="render_gui",
    summary="Turn a command-line tool into a web form",
    response_class=HTMLResponse,
)
def render(request: RenderRequest) -> HTMLResponse:
    """
    Render a parser schema as a self-contained GUI page.

    This is the tool for "wrap my CLI in a GUI", "build a UI for this
    script", "a web form for my command", « une interface pour mon script ».
    Returns one self-contained HTML page: sub-commands become collapsible
    sections, flags become inputs, file arguments become text fields for a
    path.

    It takes a SCHEMA TREE, not source code -- it does not read a Python file
    and work out the argparse calls. Describe the command's sub-commands and
    flags in the shape `get_example_schema` returns, and send that.

    The page is markup only: it builds the command line, it does not run it.
    Nothing here executes a user's CLI, which is why this can be an ordinary
    HTTP tool at all.

    Parameters
    ----------
    request : RenderRequest
        The schema tree and a page title.

    Returns
    -------
    fastapi.responses.HTMLResponse
        The complete GUI page.

    Raises
    ------
    fastapi.HTTPException
        413 when the tree is over :data:`MAX_TREE_BYTES` as JSON. 400 when
        ``offline`` is false, when the tree is missing the keys the renderer
        needs, or when it holds an action or a sub-command the renderer cannot
        read. Rendering a malformed tree would produce a plausible-looking but
        wrong form, which is worse than refusing. 503 when the server finds no
        Tailwind CLI in its cache to compile the page with.
    """
    size = len(json.dumps(request.tree))
    if size > MAX_TREE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"schema tree is {size} bytes as JSON; the limit is {MAX_TREE_BYTES}. "
            "Run sprezzature-cli-gui on your parser instead.",
        )
    if not request.offline:
        raise HTTPException(
            status_code=400,
            detail="offline must stay true over HTTP: the server compiles with the "
            "Tailwind it has cached and never downloads one for a request.",
        )
    missing = [k for k in ("prog", "actions") if k not in request.tree]
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"schema tree is missing {missing}; see GET /v1/example for the shape",
        )
    try:
        check_tree(request.tree)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"schema tree is malformed ({exc}); see GET /v1/example for the shape",
        ) from exc
    tree = request.tree if request.prog is None else {**request.tree, "prog": request.prog}
    try:
        with _COMPILE_SLOTS:  # a few Tailwind subprocesses at a time, whatever the load
            page = render_html(tree, title=request.title, offline=True)
        return HTMLResponse(page)
    except TailwindUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except (KeyError, TypeError, AttributeError) as exc:
        # The two top-level keys are present but something inside them is not
        # the walker's shape. The caller's mistake, so not a 500.
        raise HTTPException(
            status_code=400,
            detail=f"schema tree is malformed ({exc!r}); see GET /v1/example for the shape",
        ) from exc


@app.get("/docs-redirect", include_in_schema=False)
def docs_redirect() -> RedirectResponse:
    """Convenience redirect to the interactive API docs."""
    return RedirectResponse(url="/docs")


# ── The audit half ───────────────────────────────────────────────────────


class AuditRequest(BaseModel):
    """A generated page, and the tool it claims to cover."""

    schema_: dict = Field(
        alias="schema",
        description="The canonical parser tree the page was rendered from.",
    )
    page: str = Field(description="The generated HTML to check.")
    prog: str | None = Field(
        default=None,
        description=(
            "Override the program name the page is checked against, as the audit "
            "command's --prog does."
        ),
    )

    model_config = {"populate_by_name": True}


@app.post(
    "/v1/audit",
    tags=["actions"],
    operation_id="audit_gui",
    summary="Check that a generated form still covers its command-line tool",
)
def audit_gui(request: AuditRequest) -> dict:
    """Report where a generated page and its parser have drifted apart.

    The make side of this brick turns a CLI into a form; this is the side
    that asks whether the form still matches. A page that lost a flag renders
    and behaves perfectly — the option is simply unreachable — so the
    disagreement has to be looked for rather than noticed.

    Send the tree the page was rendered from (``schema``) and the page's HTML
    (``page``). Returns ``findings_total`` and one finding per disagreement,
    each with a ``rule`` (``flag-not-in-page``, ``field-has-no-flag``,
    ``choice-dropped``, ``prog-missing``, ``prog-mismatch``), the ``subject``
    as a person would type it, and a ``message``. Answers 400 for a schema
    that is not the walker's shape and 413 for a page over 5 MB.
    """
    from sprezzature_cli_gui.audit import audit as run_audit

    # A lone surrogate is valid JSON that strict UTF-8 refuses to encode; the
    # size is measured all the same, and the audit only reads text.
    if len(request.page.encode("utf-8", "surrogatepass")) > MAX_PAGE_BYTES:
        raise HTTPException(status_code=413, detail=f"page is larger than {MAX_PAGE_BYTES} bytes")
    try:
        check_tree(request.schema_)
    except ValueError as exc:
        # A malformed schema used to reach the audit and answer 500.
        raise HTTPException(status_code=400, detail=f"schema is malformed ({exc})") from exc
    schema = request.schema_ if request.prog is None else {**request.schema_, "prog": request.prog}
    findings = run_audit(schema, request.page)
    return {
        "findings_total": len(findings),
        "findings": [
            {"rule": f.rule, "subject": f.subject, "message": f.message} for f in findings
        ],
    }
