"""
sprezzature_cli_gui.renderer
=====================

The HTML emitter: the module that turns a parsed command-line tool into an
actual web page.

Its input is the canonical parser-tree dict (``prog`` / ``description`` /
``actions`` / ``sub_commands``) that ``schema.walk`` already produced by
reading the CLI's parser, whichever of the three supported frameworks built
it. From that dict, this module writes one self-contained HTML file: every
flag becomes a form field, every sub-command a collapsible ``<details>``
block (a native HTML element for a section the visitor can expand or close,
no JavaScript needed for that part), and a small inline script assembles the
final command line as text once the visitor fills in the form, so it is
ready to copy or to hand to a ``Tauri`` desktop wrapper.

The output follows this project's own house rules for generated pages:
semantic HTML tags (``<form>``, ``<label>``, not bare ``<div>``s), styling
built only from Tailwind's utility classes, a working dark-mode variant on
every styled element, a visible keyboard-focus ring, and respect for
``prefers-reduced-motion`` (a browser setting that says "please skip
animations").

Author
------
`Warith HARCHAOUI, Ph.D. <https://www.linkedin.com/in/warith-harchaoui/>`_
"""

from __future__ import annotations

import html as html_lib
import json
from collections.abc import Sequence
from typing import Any

from sprezzature_cli_gui.tailwind import stylesheet


def _e(text: str) -> str:
    """Shorthand for :func:`html.escape` (HTML-attribute-safe)."""
    return html_lib.escape(text, quote=True)


def _js_string(text: str) -> str:
    """
    Encode *text* as a JavaScript string literal safe inside ``<script>``.

    JSON is a JavaScript literal; escaping ``<``, ``>`` and ``&`` on top keeps
    a ``</script>`` or a ``<!--`` in the text from ending or bending the script
    element it sits in. Pasting the text raw let a quote in a program name end
    the literal, and a ``</script>`` end the script.
    """
    return json.dumps(text).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def _is_multi(action: dict[str, Any]) -> bool:
    """
    Say whether a field takes several values.

    ``nargs`` of ``"+"``, ``"*"``, ``"..."`` or a count above one (argparse),
    ``-1`` or above one (Click), and ``append`` / ``multiple=True``. A single
    text field wrote ``--files 'a.txt b.txt'``, one argument where the
    parser wanted two.
    """
    if action.get("kind") in ("bool", "count"):
        return False
    if action.get("multiple"):
        return True
    nargs = action.get("nargs")
    if nargs in ("+", "*", "..."):
        return True
    return isinstance(nargs, int) and not isinstance(nargs, bool) and (nargs > 1 or nargs < 0)


def _unique_id(base: str, used: set[str]) -> str:
    """
    Return *base*, or *base* with a numeric suffix, never one already in *used*.

    Ids joined from the sub-command path and the ``dest`` collide: sub-command
    ``a`` with ``--b-c`` and sub-command ``a_b`` with ``--c`` both made
    ``a_b_c``, and a label then pointed at the wrong field.
    """
    candidate, n = base, 2
    while candidate in used:
        candidate, n = f"{base}-{n}", n + 1
    used.add(candidate)
    return candidate


#: Muted text: help lines, notes, the footer. ``label-secondary`` at 75 %, as
#: in sprezzature-ui: the 60 % grey read at 3.4:1 on white and 3.3:1 on the
#: section grey, under the 4.5:1 WCAG AA asks of 13 px text.
_MUTED = "text-label-secondary dark:text-label-secondary-dark"


def _field_html(action: dict[str, Any], prefix: str, used: set[str] | None = None) -> str:
    """
    Render one form field for an :func:`serialize_action` dict.

    ``prefix`` is the sub-command path joined by ``"_"`` (empty for the root
    parser). It is folded into the field ``id`` so the page can carry several
    sub-command forms; ``used`` holds the ids already given out, so two paths
    that join to the same text still get two ids.
    """
    flag: str = action["flags"][0] if action["flags"] else action["dest"]
    off_flags: list[str] = action.get("off_flags") or []
    label_text: str = action["dest"].replace("_", " ")
    if action["kind"] == "bool" and not off_flags and action["flags"]:
        # A lone flag's checkbox means "pass this flag", so it is named after
        # the flag: ``--no-cache`` (dest ``cache``) reads "no cache", not
        # "cache", which would say the opposite of what ticking it does.
        label_text = max(action["flags"], key=len).lstrip("-").replace("-", " ").replace("_", " ")
    help_text: str = action.get("help") or ""
    base_id: str = f"{prefix}_{action['dest']}" if prefix else action["dest"]
    field_id: str = _unique_id(base_id, used if used is not None else set())
    field_name: str = field_id
    help_id: str = f"{field_id}-help"

    required: bool = bool(action.get("required"))
    # The asterisk is drawn for the eye and hidden from assistive technology,
    # so the word is there for a screen reader, and ``aria-required`` on the
    # control says the same thing to the browser.
    required_marker: str = (
        ' <span class="text-brand-red-ink dark:text-brand-red-dark" '
        'aria-hidden="true">*</span><span class="sr-only"> (required)</span>'
        if required
        else ""
    )
    help_block: str = (
        f'<p id="{_e(help_id)}" dir="auto" class="mt-1 text-[13px] {_MUTED}">{_e(help_text)}</p>'
        if help_text
        else ""
    )
    described: str = f' aria-describedby="{_e(help_id)}"' if help_text else ""
    aria_required: str = ' aria-required="true"' if required else ""
    flag_block: str = (
        f'<span class="ml-2 font-mono text-[13px] {_MUTED}">{_e(flag)}</span>'
        if action["flags"]
        else ""
    )

    kind: str = action["kind"]
    multi: bool = _is_multi(action)
    default: Any = action.get("default")
    default_attr: str = (
        f' value="{_e(str(default))}"'
        if default not in (None, "", []) and kind != "bool" and not isinstance(default, list)
        else ""
    )
    common_classes: str = (
        "mt-1 block w-full min-h-11 rounded-xl border border-outline "
        "bg-white px-3 py-2 text-[17px] text-label-primary "
        "focus:outline-none focus-visible:ring-2 "
        "focus-visible:ring-brand-blue focus-visible:ring-offset-2 "
        # The field is white on the section's grey, and its border is
        # ``outline`` (3.7:1 there, 4.1:1 on the dark section): the
        # design system's ``separator`` measured 2.2:1, under the 3:1 a
        # control's edge needs, and almost vanished in dark mode.
        "dark:bg-black dark:text-label-primary-dark"
    )
    attrs: str = f'id="{_e(field_id)}" name="{_e(field_name)}"{described}'
    multi_attrs: str = ""
    if action.get("attach") and action["flags"]:
        # GNU ``--color[=WHEN]``: the value has to be joined to the flag.
        attrs += " data-cli-attach"
    if multi:
        multi_attrs = " data-cli-multi" + (" data-cli-repeat" if action.get("multiple") else "")

    if kind == "bool":
        # Ticked means "this flag is on the line". A lone flag is never
        # pre-ticked: the untouched form must build the parser's defaults, and
        # a pre-ticked ``store_false`` (default ``True``) built ``--no-cache``
        # and turned the option off. An on/off pair shows the default state
        # instead, and the script writes a spelling only when it changes.
        pair_attrs: str = ""
        checked: str = ""
        if off_flags:
            checked = " checked" if default is True else ""
            pair_attrs = (
                f' data-cli-flag-off="{_e(off_flags[0])}" '
                f'data-cli-default="{"true" if default is True else "false"}"'
            )
        # ``min-h-11`` on the checkbox satisfies the sprezzature-ux-laws Fitts
        # heuristic (44 px hit area); ``focus-visible:ring-2`` satisfies
        # the Aesthetic-Usability heuristic. The visible checkbox stays
        # small via the ``h-5 w-5`` token; the label extends the click
        # area through the ``for`` attribute.
        body: str = (
            f"<input {attrs} "
            f'type="checkbox" data-cli-flag="{_e(flag)}"{pair_attrs} '
            f'class="mt-1 h-5 w-5 min-h-11 rounded border-outline '
            f"text-brand-blue focus:outline-none "
            f"focus-visible:ring-2 focus-visible:ring-brand-blue "
            f'focus-visible:ring-offset-2"{checked}>'
        )
    elif kind == "choice":
        choices = action.get("choices") or []
        opts: list[str] = []
        if multi:
            # Several picks: a multiple select, and the script writes one
            # value per selected option.
            for c in choices:
                opts.append(f'<option value="{_e(str(c))}">{_e(str(c))}</option>')
            body = (
                f'<select {attrs} multiple data-cli-flag="{_e(flag)}"{multi_attrs}'
                f'{aria_required} class="{common_classes}">'
                f"{''.join(opts)}</select>"
            )
        else:
            # A select always has a value, so a choice with no default used to
            # send its first entry: the untouched form built ``--mode fast``
            # where the parser's default was no mode at all. An empty first
            # entry stands for "leave it to the parser".
            has_default = default is not None and str(default) in [str(c) for c in choices]
            if not has_default:
                blank = "(choose one)" if required else "(not given)"
                opts.append(f'<option value="" selected>{blank}</option>')
            for c in choices:
                sel: str = " selected" if has_default and str(c) == str(default) else ""
                opts.append(f'<option value="{_e(str(c))}"{sel}>{_e(str(c))}</option>')
            body = (
                f'<select {attrs} data-cli-flag="{_e(flag)}"{aria_required} '
                f'class="{common_classes}">'
                f"{''.join(opts)}</select>"
            )
    elif multi:
        # One value per line. Nothing is pre-filled: ``append`` adds to its
        # default rather than replacing it, so a pre-filled default would be
        # sent twice. The default is shown as the placeholder instead.
        shown: str = (
            ", ".join(str(d) for d in default)
            if isinstance(default, list)
            else ("" if default in (None, "") else str(default))
        )
        placeholder: str = "One value per line" + (f" (default: {shown})" if shown else "")
        body = (
            f'<textarea {attrs} rows="3" placeholder="{_e(placeholder)}" '
            f'data-cli-flag="{_e(flag)}"{multi_attrs}{aria_required} '
            f'class="{common_classes}"></textarea>'
        )
    elif kind == "count":
        # How many times to repeat the flag: ``3`` builds ``-v -v -v``.
        body = (
            f"<input {attrs} "
            f'type="number" min="0" step="1" data-cli-flag="{_e(flag)}" '
            f'data-cli-count class="{common_classes}"{default_attr}>'
        )
    elif kind in ("int", "float"):
        step: str = "1" if kind == "int" else "any"
        body = (
            f"<input {attrs} "
            f'type="number" step="{step}" data-cli-flag="{_e(flag)}"{aria_required} '
            f'class="{common_classes}"{default_attr}>'
        )
    elif kind == "file":
        # File-type actions still render as text; the user pastes the
        # path. A real file picker lives in the host (Tauri's
        # ``dialog`` API, or HTTP upload).
        body = (
            f"<input {attrs} "
            f'type="text" placeholder="path/to/file" '
            f'data-cli-flag="{_e(flag)}"{aria_required} '
            f'class="{common_classes}"{default_attr}>'
        )
    else:
        body = (
            f"<input {attrs} "
            f'type="text" data-cli-flag="{_e(flag)}"{aria_required} '
            f'class="{common_classes}"{default_attr}>'
        )

    return (
        '<div class="mb-4">'
        f'<label for="{_e(field_id)}" class="block text-[13px] '
        'font-normal text-label-primary dark:text-label-primary-dark">'
        f"{_e(label_text)}{required_marker}{flag_block}</label>"
        f"{body}{help_block}</div>"
    )


def _path_attr(path: list[str]) -> str:
    """
    Encode a sub-command path for ``data-subcommand``, as a JSON array.

    The path was joined with ``"."`` and split back in the browser, so a
    sub-command named ``v1.2`` built ``v1 2``. A JSON array keeps every name
    whole, whatever it contains.
    """
    return json.dumps(path, ensure_ascii=False, separators=(",", ":"))


def _form_html(node: dict[str, Any], path: list[str], used: set[str] | None = None) -> str:
    """Render one sub-command form (or the root form when path is empty)."""
    used = used if used is not None else set()
    prefix: str = "_".join(path) if path else ""
    fields: str = "\n".join(_field_html(a, prefix, used) for a in node["actions"])
    if not fields:
        fields = f'<p class="text-[13px] {_MUTED}">This sub-command takes no arguments.</p>'
    # The root form's description is already the page's standfirst, printed
    # in the <header> a few lines above it. Repeating it reads as a mistake,
    # because it is one. A sub-command's description is genuinely new
    # information at that point, so it stays.
    desc: str = (
        f'<p dir="auto" class="mb-3 text-[13px] {_MUTED}">{_e(node["description"])}</p>'
        if node.get("description") and path
        else ""
    )
    # ``brand-blue-ink``: white on the design system's ``brand-blue``
    # reads at 3.5:1, under the 4.5:1 a 15 px label needs.
    return (
        f'<form data-cli-form data-subcommand="{_e(_path_attr(path))}">'
        f"{desc}{fields}"
        f'<button type="button" data-cli-build class="mt-4 inline-flex '
        "min-h-11 items-center justify-center gap-2 rounded-full "
        "bg-brand-blue-ink px-5 py-3 text-[17px] font-bold text-white "
        "hover:opacity-90 active:scale-[0.97] "
        "focus:outline-none focus-visible:ring-2 "
        "focus-visible:ring-brand-blue focus-visible:ring-offset-2 "
        'motion-reduce:active:scale-100">Build command</button>'
        "</form>"
    )


def _children_html(node: dict[str, Any], path: list[str], used: set[str] | None = None) -> str:
    """Render nested sub-commands as collapsible ``<details>`` blocks."""
    used = used if used is not None else set()
    parts: list[str] = []
    for name, child in (node.get("sub_commands") or {}).items():
        body: str = _form_html(child, path + [name], used)
        inner_sub: str = _children_html(child, path + [name], used)
        parts.append(
            '<details class="mt-3 rounded-2xl bg-surface-secondary p-4 '
            'dark:bg-surface-secondary-dark">'
            # ``min-h-11`` + ``focus-visible:ring-*`` keep sprezzature-ux-laws
            # happy on the disclosure-control element. ``cursor-pointer``
            # is intentional here: the agent's anti-pattern refusal
            # targets clickable ``<div>``/``<span>``, not real ``<summary>``.
            f'<summary class="flex min-h-11 cursor-pointer items-center '
            "text-[17px] font-bold text-label-primary "
            "focus:outline-none focus-visible:ring-2 "
            "focus-visible:ring-brand-blue focus-visible:ring-offset-2 "
            'rounded-lg dark:text-label-primary-dark">'
            f"{_e(name)}</summary>"
            f'<div class="mt-3">{body}{inner_sub}</div>'
            "</details>"
        )
    return "".join(parts)


def _tailwind_block(content: Sequence[str], *, offline: bool) -> str:
    """
    Write the page's Tailwind: only the utilities *content* uses.

    Parameters
    ----------
    content : sequence of str
        The markup and scripts whose classes must be styled.
    offline : bool
        Use the newest cached Tailwind without asking the network.

    Returns
    -------
    str
        ``<head>`` markup: one comment and one ``<style>``.

    Raises
    ------
    TailwindUnavailable
        When no Tailwind CLI can be had.
    """
    sheet = stylesheet(content, offline=offline)
    return (
        f"<!-- Tailwind {_e(sheet.version)}: only the utilities this page uses, "
        "compiled when it was generated. -->\n"
        f"<style>\n{sheet.css}\n</style>\n"
    )


def render_html(
    tree: dict[str, Any],
    title: str | None = None,
    *,
    offline: bool = False,
    extra_content: Sequence[str] = (),
) -> str:
    """
    Compose the full HTML document from a walked parser tree.

    The page carries its Tailwind and loads nothing when it opens:
    :func:`sprezzature_cli_gui.tailwind.stylesheet` takes the full current
    release (fetched once, cached locally) and compiles from it only the
    utilities the page uses, about 10 kB.

    Parameters
    ----------
    tree : dict
        Output of :func:`walk_parser`.
    title : str or None, default None
        Page ``<title>``; the program name when None, as on the command
        line and the HTTP surface. The prog name appears in the visible
        header block regardless.
    offline : bool, default False
        Use the newest cached Tailwind without asking the network.
    extra_content : sequence of str
        Text whose class names must be styled too, such as a script the
        caller adds to the page that creates elements at run time.

    Returns
    -------
    str
        A complete, single-file HTML document. ``\n``-terminated.

    Raises
    ------
    TailwindUnavailable
        When no Tailwind CLI can be downloaded and none is cached.
    """
    if title is None:
        title = str(tree["prog"])
    used: set[str] = {"cli-out"}
    root_form: str = _form_html(tree, [], used) if tree["actions"] else ""
    sub_html: str = _children_html(tree, [], used)
    desc: str = (
        f'<p dir="auto" class="text-[13px] {_MUTED}">{_e(tree["description"])}</p>'
        if tree.get("description")
        else ""
    )

    # The JS payload below is intentionally tiny: walk every form,
    # collect data-cli-flag inputs, assemble the command string,
    # render it into <pre id="cli-out">. The host adapter (Tauri /
    # FastAPI / shell) takes it from there.
    js_payload: str = """
const escape = (s) => {
  // Conservative shell quoting: wrap in single quotes and escape
  // embedded ones. Good enough for clipboard / display; the host
  // adapter is free to use a stricter quoter.
  if (s === '' || /[^A-Za-z0-9_./:=,@%+-]/.test(s)) {
    return "'" + s.replace(/'/g, "'\\\\''") + "'";
  }
  return s;
};

// The rule that turns form state into an argument vector, kept apart from
// the DOM so it reads (and can be run) on plain objects. ``levels`` runs from
// the root to the form whose button was pressed: each level names its
// sub-command (none for the root) and carries its fields, so a group's own
// options land before the sub-command, where the parser reads them. An empty
// field, an unticked flag and an unchanged on/off pair write nothing.
const addParts = (parts, levels) => {
  for (const level of levels) {
    if (level.name) parts.push(escape(level.name));
    addFields(parts, level.fields);
  }
  return parts;
};

const addFields = (parts, fields) => {
  // ``--files a b`` takes every bare word that follows it, so an option of that
  // kind is written after the positionals of its form, never in front of one.
  const greedy = (f) => f.multi && !f.repeat && !f.attach && f.flag.startsWith('-');
  const end = fields.map((f) => f.flag.startsWith('-')).lastIndexOf(false) + 1;
  const head = fields.slice(0, end);
  const ordered = [
    ...head.filter((f) => !greedy(f)), ...head.filter(greedy), ...fields.slice(end),
  ];
  for (const f of ordered) {
    if (f.checkbox) {
      if (f.off) {
        // An on/off pair: write a spelling only when it differs from the default.
        if (f.checked !== f.def) parts.push(f.checked ? f.flag : f.off);
      } else if (f.checked) {
        parts.push(f.flag);
      }
      continue;
    }
    if (f.multi) {
      // One value per line: ``--files a b`` for nargs, ``--tag a --tag b``
      // for append / multiple, bare values for a positional.
      const values = (f.value || '').split('\\n').map((v) => v.trim()).filter(Boolean);
      if (!values.length) continue;
      if (!f.flag.startsWith('-')) parts.push(...values.map(escape));
      else if (f.attach) values.forEach((v) => parts.push(f.flag + '=' + escape(v)));
      else if (f.repeat) values.forEach((v) => parts.push(f.flag, escape(v)));
      else parts.push(f.flag, ...values.map(escape));
      continue;
    }
    const value = (f.value || '').trim();
    if (!value) continue;
    if (f.count) {
      // A counter takes no value: 3 is the flag three times (-v -v -v).
      const n = Number.parseInt(value, 10);
      for (let i = 0; i < n; i += 1) parts.push(f.flag);
      continue;
    }
    // ``--msg -fast`` reads as two options; ``--msg=-fast`` is one with its value.
    const joined = f.attach || (f.flag.startsWith('--') && value.startsWith('-'));
    if (joined) parts.push(f.flag + '=' + escape(value));
    else if (f.flag.startsWith('-')) parts.push(f.flag, escape(value));
    else parts.push(escape(value));
  }
  return parts;
};

const pathOf = (form) => JSON.parse(form.getAttribute('data-subcommand') || '[]');

const fieldsOf = (form) => [...form.querySelectorAll('[data-cli-flag]')].map((el) => ({
  flag: el.getAttribute('data-cli-flag'),
  checkbox: el.type === 'checkbox',
  checked: el.checked,
  value: el.multiple ? [...el.selectedOptions].map((o) => o.value).join('\\n') : el.value,
  off: el.getAttribute('data-cli-flag-off'),
  def: el.getAttribute('data-cli-default') === 'true',
  count: el.hasAttribute('data-cli-count'),
  multi: el.hasAttribute('data-cli-multi'),
  repeat: el.hasAttribute('data-cli-repeat'),
  attach: el.hasAttribute('data-cli-attach'),
}));

const forms = [...document.querySelectorAll('[data-cli-form]')];
const formAt = (path) => forms.find((f) => JSON.stringify(pathOf(f)) === JSON.stringify(path));

document.querySelectorAll('[data-cli-build]').forEach((btn) => {
  btn.addEventListener('click', (ev) => {
    const path = pathOf(ev.currentTarget.closest('form'));
    const levels = [];
    for (let depth = 0; depth <= path.length; depth += 1) {
      const owner = formAt(path.slice(0, depth));
      levels.push({name: depth ? path[depth - 1] : '', fields: owner ? fieldsOf(owner) : []});
    }
    const parts = [<<PROG>>];
    addParts(parts, levels);
    const pre = document.getElementById('cli-out');
    pre.textContent = parts.join(' ');
    // A smooth scroll is motion; a visitor who asked for less gets a jump.
    const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    pre.scrollIntoView({behavior: still ? 'auto' : 'smooth', block: 'nearest'});
  });
});
""".replace("<<PROG>>", _js_string(tree["prog"]))

    head_open: str = (
        "<!doctype html>\n"
        '<html lang="en" data-color-scheme="auto">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_e(title)}</title>\n"
    )
    head_close: str = (
        "<style>\n"
        "  :root { color-scheme: light dark; }\n"
        "  html, body { font-family: ui-sans-serif, system-ui, sans-serif; "
        "background-color: #FFFFFF; color: #000000; }\n"
        '  html.dark, html[data-color-scheme="dark"], '
        'html[data-color-scheme="dark"] body { background-color: #000000; '
        "color: #FFFFFF; }\n"
        "  *:focus { outline: none; }\n"
        "</style>\n"
        "</head>\n"
    )
    body: str = (
        '<body class="min-h-screen bg-white text-black dark:bg-black dark:text-white">\n'
        '<main class="mx-auto max-w-3xl px-4 py-8">\n'
        f'<header class="mb-6"><h1 class="text-[36px] font-bold">{_e(tree["prog"])}</h1>{desc}</header>\n'
        f"{root_form}\n"
        f"{sub_html}\n"
        '<section class="mt-8">\n'
        '  <h2 class="text-[17px] font-bold mb-2">Built command</h2>\n'
        '  <pre id="cli-out" aria-live="polite" translate="no" class="rounded-2xl bg-surface-secondary p-4 '
        "font-mono text-[13px] text-label-primary dark:bg-surface-secondary-dark "
        'dark:text-label-primary-dark overflow-x-auto">'
        "(press Build command above)</pre>\n"
        "</section>\n"
        f'<footer class="mt-8 text-[13px] {_MUTED}">\n'
        "  Generated by sprezzature-cli-gui. "
        "Wire the Build command output to your host "
        "(Tauri invoke / FastAPI SSE / Express / shell).\n"
        "</footer>\n"
        "</main>\n"
        '<script type="module">\n'
        f"{js_payload}\n"
        "</script>\n"
        "</body>\n"
        "</html>\n"
    )
    styling = _tailwind_block([body, *extra_content], offline=offline)
    return head_open + styling + head_close + body
