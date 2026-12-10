"""
The page works for a visitor on a keyboard, a screen reader or weak eyes.

Defects this file pins, by class:

* ids joined from the sub-command path and the ``dest`` collided (sub-command
  ``a`` with ``--b-c`` and ``a_b`` with ``--c`` both gave ``a_b_c``), so a
  label pointed at the wrong field;
* "required" was an asterisk hidden from assistive technology and nothing
  else, help text was not tied to its field, and the built line appeared
  without being announced;
* the scroll to the built line was smooth even for a visitor who asked for
  reduced motion;
* text and control colours under WCAG AA in light mode: help at 3.3:1, the
  button label at 3.5:1, a field's edge at 2.2:1.

Author
------
`Warith HARCHAOUI, Ph.D. <https://www.linkedin.com/in/warith-harchaoui/>`_
"""

from __future__ import annotations

import argparse
import re
from collections import Counter

import pytest

from sprezzature_cli_gui import render_html, walk
from sprezzature_cli_gui.tailwind import THEME


def _colliding() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tool")
    parser.add_argument("--name", required=True, help="Who.")
    subs = parser.add_subparsers(dest="cmd")
    subs.add_parser("a").add_argument("--b-c")
    subs.add_parser("a_b").add_argument("--c")
    return parser


def test_field_ids_are_unique_in_the_page() -> None:
    """Every id once, and every label's ``for`` names an id that exists."""
    page = render_html(walk(_colliding()))
    ids = re.findall(r'\sid="([^"]+)"', page)
    assert [i for i, n in Counter(ids).items() if n > 1] == []
    for target in re.findall(r'<label for="([^"]+)"', page):
        assert target in ids


def test_a_required_field_says_so_to_assistive_technology() -> None:
    """``aria-required`` on the control and the word for a screen reader."""
    page = render_html(walk(_colliding()))
    field = re.search(r'<input id="name"[^>]*>', page)
    assert field is not None and 'aria-required="true"' in field.group(0)
    assert '<span class="sr-only"> (required)</span>' in page


def test_help_is_tied_to_its_field() -> None:
    """``aria-describedby`` names the help paragraph's id."""
    page = render_html(walk(_colliding()))
    field = re.search(r'<input id="name"[^>]*aria-describedby="([^"]+)"', page)
    assert field is not None
    assert f'<p id="{field.group(1)}"' in page


def test_the_built_line_is_announced_and_scrolls_without_motion_on_request() -> None:
    """A live region, and a jump instead of a glide under reduced motion."""
    page = render_html(walk(_colliding()))
    assert '<pre id="cli-out" aria-live="polite"' in page
    assert "prefers-reduced-motion: reduce" in page


def test_the_title_defaults_to_the_program_name() -> None:
    """The library agrees with the command line and the HTTP surface."""
    assert "<title>tool</title>" in render_html(walk(_colliding()))


def _luminance(hex_colour: str) -> float:
    channels = [int(hex_colour.lstrip("#")[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _ratio(a: str, b: str) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


_C = THEME["extend"]["colors"]  # type: ignore[index]
_SURFACES = ("#FFFFFF", _C["surface"]["secondary"])


@pytest.mark.parametrize(
    ("what", "colour", "minimum"),
    [
        ("help text", _C["label"]["muted"], 4.5),
        ("required asterisk", _C["brand"]["red"]["strong"], 4.5),
        ("field edge", _C["outline"], 3.0),
    ],
)
def test_light_mode_colours_pass_wcag_aa(what: str, colour: str, minimum: float) -> None:
    """Each token the page draws with, on both light surfaces it sits on."""
    for surface in _SURFACES:
        assert _ratio(colour, surface) >= minimum, f"{what} on {surface}"


def test_the_button_label_passes_wcag_aa() -> None:
    """White on the button's blue, and the page uses that blue."""
    assert _ratio("#FFFFFF", _C["brand"]["blue"]["strong"]) >= 4.5
    page = render_html(walk(_colliding()))
    assert "bg-brand-blue-strong" in page
    assert "text-label-muted" in page and "border-outline" in page


def test_free_text_takes_its_own_direction() -> None:
    """A Hebrew or Arabic description runs right to left inside an English page."""
    parser = argparse.ArgumentParser(prog="tool", description="כלי לדוגמה")
    parser.add_argument("--x", help="عربي")
    page = render_html(walk(parser))
    assert '<p dir="auto" class="text-[14px]' in page
    assert re.search(r'<p id="x-help" dir="auto"', page)
