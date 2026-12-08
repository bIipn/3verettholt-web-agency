"""One loader for agents/config.yaml. CLAWBOT_CONFIG=<path> points tests at a
scratch copy (send_email.py refuses a real send while it is set)."""
from __future__ import annotations
import os
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent.parent
PATH = Path(os.getenv("CLAWBOT_CONFIG", "") or (HERE / "config.yaml")).expanduser()
CFG = yaml.safe_load(PATH.read_text()) or {}

DEMO_BUILD_KEYS = ("mark3d", "mark3d_logo")      # every key the demo_build section may hold


def _demo_build_written(text: str) -> tuple[int, str]:
    """(how many times demo_build is written at the top of the file, what is wrong with how it is written — ''
    when it is the one plain way: a block of `key: value` lines, each key once, nothing quoted, tagged, aliased
    or merged in). The parser's own events are read, so a key written a second time in quotes, in {braces}, as
    `? key`, or pulled in with `<<: *other` is seen for what it is — YAML keeps the LAST of two, which need not
    be the one a person reads — and an indented `mark3d:` under some other section is not mistaken for this one."""
    try:
        ev = list(yaml.parse(text, Loader=yaml.SafeLoader))
    except yaml.YAMLError as e:
        return 0, f"agents/config.yaml cannot be parsed ({type(e).__name__})"

    def skip(i):                                        # index just past the node that starts at i
        depth = 0
        while True:
            e = ev[i]
            if isinstance(e, (yaml.MappingStartEvent, yaml.SequenceStartEvent)):
                depth += 1
            elif isinstance(e, (yaml.MappingEndEvent, yaml.SequenceEndEvent)):
                depth -= 1
            i += 1
            if depth == 0:
                return i

    def plain(e):
        return isinstance(e, yaml.ScalarEvent) and e.style is None and e.anchor is None and e.tag is None

    top = next((i for i, e in enumerate(ev) if isinstance(e, yaml.MappingStartEvent)), None)
    if top is None:
        return 0, ""
    n, why, i = 0, "", top + 1
    while not isinstance(ev[i], yaml.MappingEndEvent):
        key, v = ev[i], i + 1
        if isinstance(key, yaml.AliasEvent):
            why = why or ("agents/config.yaml names a section through an alias (*name), so which section that is cannot be "
                          "read off the file")
        if isinstance(key, yaml.ScalarEvent) and key.value == "<<":
            why = why or "agents/config.yaml merges another section in at the top (<<), so what demo_build holds cannot be read off the file"
        if isinstance(key, yaml.ScalarEvent) and key.value == "demo_build":
            n += 1
            sec = ev[v]
            if not isinstance(sec, yaml.MappingStartEvent):
                why = why or "demo_build in agents/config.yaml is empty or not a section (write mark3d: true or false under it)"
            elif sec.anchor is not None or sec.flow_style or not plain(key):
                why = why or "demo_build is not written as a plain block of `key: value` lines (no braces, quotes, anchors)"
            else:
                seen, j = set(), v + 1
                while not isinstance(ev[j], yaml.MappingEndEvent):
                    k, val = ev[j], ev[j + 1]
                    if not plain(k) or k.value == "<<":
                        why = why or "a key under demo_build is quoted, tagged, anchored or merged in (<<): write `mark3d: true` plainly"
                    elif k.value in seen:
                        why = why or f"agents/config.yaml sets {k.value} twice under demo_build (only the last counts, so neither is trusted)"
                    elif not plain(val):
                        why = why or f"demo_build.{k.value} is not a plain true or false (no quotes, tags, aliases or lists)"
                    elif val.start_mark.line != k.start_mark.line:
                        why = why or f"demo_build.{k.value} has its value on another line than its key (write `{k.value}: true` on one line)"
                    seen.add(k.value if isinstance(k, yaml.ScalarEvent) else "")
                    j = skip(j + 1)
        i = skip(v) if not isinstance(key, (yaml.MappingStartEvent, yaml.SequenceStartEvent)) else skip(skip(i))
    return n, why


def _stray_off(node, path=()) -> str:
    """Where the file says `mark3d: false` OUTSIDE the demo_build section ('' when it does not): under another
    section, at the top level, in a demo_build written with a capital or indented into the section above it. An
    edit like that was meant to switch the mark off and would otherwise leave it on without a word. (A stray
    `mark3d: true` switches nothing either way and is left alone; a stray mark3d_logo never switches the logo on.)"""
    if isinstance(node, dict):
        for k, v in node.items():
            here = path + (str(k),)
            if here == ("demo_build",):
                continue
            if "".join(c for c in str(k).lower() if c.isalnum()) == "mark3d" and (v is False or v is None or str(v).strip().lower() in ("false", "off", "no", "0")):
                return ".".join(here)
            found = _stray_off(v, here)
            if found:
                return found
    elif isinstance(node, list):
        for i, v in enumerate(node):
            found = _stray_off(v, path + (str(i),))
            if found:
                return found
    return ""


def demo_build() -> tuple[bool, bool, str]:
    """(the 3D mark is on, their own logo may be the mark, why the mark is off). demo_build.mark3d is the one
    switch that takes the 3D mark off every build, and mark3d_logo the one that lets a business's own vector logo
    be it. With no demo_build section at all the mark is on (the seal) and the logo off. Anything that looks like
    a failed attempt to set them is OFF, with the reason — a switch that fails open is not one: a value that is
    not a plain true/false, a key the section does not have (mark_3d), an empty section, the section or a key
    written twice in any spelling (YAML keeps only the last, so the one in view may not be the one that counts),
    a section merged or aliased in from elsewhere, an empty file, `mark3d: false` written in the wrong place."""
    try:
        text = PATH.read_text()
    except OSError:
        text = ""
    if not text.strip():
        return False, False, "agents/config.yaml is empty or cannot be read"
    if not isinstance(CFG, dict):
        return False, False, "agents/config.yaml is not a set of sections"
    written, why = _demo_build_written(text)
    if why:
        return False, False, why
    if written > 1:
        return False, False, "agents/config.yaml has a demo_build section twice (only the last counts, so neither is trusted)"
    stray = _stray_off(CFG)
    if stray:
        return False, False, (f"agents/config.yaml switches the mark off outside the demo_build section ({stray}: false) — "
                              f"write mark3d: false under demo_build, at the start of a line, or take that line out")
    if "demo_build" not in CFG:
        return True, False, ""
    sec = CFG["demo_build"]
    if not isinstance(sec, dict) or not sec:
        return False, False, "demo_build in agents/config.yaml is empty or not a section (write mark3d: true or false under it)"
    unknown = [k for k in sec if k not in DEMO_BUILD_KEYS]
    if unknown:
        return False, False, (f"demo_build has a key it does not know ({unknown[0]!r}; its keys are "
                              f"{' and '.join(DEMO_BUILD_KEYS)})")
    on = sec.get("mark3d", True)
    if not isinstance(on, bool):
        return False, False, f"demo_build.mark3d is {on!r}, not true or false"
    return on, on and sec.get("mark3d_logo") is True, "" if on else "demo_build.mark3d: false"
