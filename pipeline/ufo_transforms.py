#!/usr/bin/env python3
"""
Reusable UFO transformation routines for preparing Latin fonts before merging
into Source Han CJK fonts:

  - add_extra_space_glyphs(): Inject missing fixed-width Unicode space glyphs
    (e.g. thinspace U+2009/U+202F @ 125u, hairspace U+200A @ 42u), with
    automatic UPM scaling and collision-safe codepoint assignment.
  - swap_lining_figures_to_default(): Promote .lf lining figures to default
    encoded digits (moving oldstyle defaults to *.osf) while updating components,
    glyphOrder, kerning groups/pairs, and OpenType features.
"""

from __future__ import annotations

import re
from typing import Any

import ufoLib2


# Default CJK-friendly extra space glyphs (widths defined on a 1000 UPM scale)
DEFAULT_EXTRA_SPACE_SPECS: list[dict[str, Any]] = [
    {"name": "thinspace", "unicodes": [0x2009, 0x202F], "width": 125},
    {"name": "hairspace", "unicodes": [0x200A], "width": 42},
]

DEFAULT_LF_SWAP_BASES: list[str] = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "percent",
    "perthousand",
]


def add_extra_space_glyphs(
    font: ufoLib2.Font,
    specs: list[dict[str, Any]] | None = None,
    reference_upm: float = 1000.0,
) -> list[str]:
    """
    Add missing fixed-width whitespace glyphs to `font` in-place.

    Each spec in `specs` is a dict:
        {"name": "thinspace", "unicodes": [0x2009, 0x202F], "width": 125}

    Behavior:
      - Widths are scaled proportionally if font.info.unitsPerEm != reference_upm.
      - Any codepoint already mapped to an existing glyph in `font` is NOT stolen.
      - If the target glyph name already exists, only unmapped codepoints from
        `unicodes` are attached to it.
      - Newly created glyphs are appended to `public.glyphOrder` when present.

    Returns a list of human-readable action summaries.
    """
    specs = specs if specs is not None else DEFAULT_EXTRA_SPACE_SPECS
    upm = float(font.info.unitsPerEm or reference_upm)
    scale = upm / reference_upm

    existing_cmap: dict[int, str] = {}
    for g in font:
        for u in g.unicodes:
            existing_cmap[u] = g.name

    actions: list[str] = []
    for spec in specs:
        gname = spec["name"]
        desired_unis = list(spec.get("unicodes", []))
        scaled_width = int(round(spec["width"] * scale))

        available_unis = [u for u in desired_unis if u not in existing_cmap]

        if gname in font:
            g = font[gname]
            added_unis = []
            for u in available_unis:
                if u not in g.unicodes:
                    g.unicodes.append(u)
                    existing_cmap[u] = gname
                    added_unis.append(f"U+{u:04X}")
            if added_unis:
                actions.append(f"attached {', '.join(added_unis)} to existing {gname}")
            continue

        if not available_unis and desired_unis:
            # All requested codepoints are already covered by other glyphs
            continue

        new_glyph = font.newGlyph(gname)
        new_glyph.width = scaled_width
        new_glyph.unicodes = available_unis
        for u in available_unis:
            existing_cmap[u] = gname

        if "public.glyphOrder" in font.lib and gname not in font.lib["public.glyphOrder"]:
            font.lib["public.glyphOrder"].append(gname)

        uni_str = ", ".join(f"U+{u:04X}" for u in available_unis)
        actions.append(f"added {gname} ({uni_str}, width={scaled_width})")

    return actions


def _rewrite_feature_block(fea_text: str, tag: str, transform_fn) -> str:
    pattern = re.compile(rf"(feature\s+{tag}\s*\{{)(.*?)(\}}\s*{tag}\s*;)", re.S)
    return pattern.sub(lambda m: m.group(1) + transform_fn(m.group(2)) + m.group(3), fea_text)


def _replace_tokens(text: str, mapping: dict[str, str]) -> str:
    if not mapping:
        return text
    token_re = re.compile(
        r"(?<![A-Za-z0-9._-])("
        + "|".join(re.escape(k) for k in sorted(mapping, key=len, reverse=True))
        + r")(?![A-Za-z0-9._-])"
    )
    return token_re.sub(lambda m: mapping[m.group(1)], text)


def swap_lining_figures_to_default(
    font: ufoLib2.Font,
    bases: list[str] | None = None,
) -> list[str]:
    """
    In-place swap on an export copy of `font`:
      - X (oldstyle) -> X.osf (unencoded)
      - X.lf (lining) -> X (encoded with original X's unicodes)
    Updates components, glyphOrder, kerning groups/pairs, and features.fea.
    Returns list of base glyph names swapped.
    """
    bases = bases if bases is not None else DEFAULT_LF_SWAP_BASES
    swapped = [base for base in bases if base in font and f"{base}.lf" in font]
    if not swapped:
        return []

    rename_map: dict[str, str] = {}
    for base in swapped:
        rename_map[base] = f"{base}.osf"
        rename_map[f"{base}.lf"] = base

    # 1. Swap glyphs & unicodes
    for base in swapped:
        orig_unicodes = list(font[base].unicodes)
        g_old = font[base].copy(name=f"{base}.osf")
        g_old.unicodes = []

        g_lf = font[f"{base}.lf"].copy(name=base)
        g_lf.unicodes = orig_unicodes

        del font[base]
        del font[f"{base}.lf"]
        font[base] = g_lf
        font[f"{base}.osf"] = g_old

    # 2. Remap component baseGlyph references across all glyphs
    for g in font:
        for comp in g.components:
            if comp.baseGlyph in rename_map:
                comp.baseGlyph = rename_map[comp.baseGlyph]

    # 3. Update public.glyphOrder if present
    if "public.glyphOrder" in font.lib:
        font.lib["public.glyphOrder"] = [rename_map.get(gn, gn) for gn in font.lib["public.glyphOrder"]]

    # 4. Update kerning groups & direct kerning pairs
    new_groups = {}
    for grp_name, members in font.groups.items():
        new_groups[grp_name] = [rename_map.get(m, m) for m in members]
    font.groups.clear()
    font.groups.update(new_groups)

    new_kerning = {}
    for (k1, k2), val in font.kerning.items():
        nk1 = k1 if k1.startswith("public.kern") else rename_map.get(k1, k1)
        nk2 = k2 if k2.startswith("public.kern") else rename_map.get(k2, k2)
        new_kerning[(nk1, nk2)] = val
    font.kerning.clear()
    font.kerning.update(new_kerning)

    # 5. Update features.fea cleanly
    fea = font.features.text or ""
    fea = _rewrite_feature_block(fea, "lnum", lambda body: _replace_tokens(body, rename_map))
    fea = _rewrite_feature_block(fea, "onum", lambda body: _replace_tokens(body, rename_map))
    fea = _rewrite_feature_block(fea, "case", lambda body: _replace_tokens(body, rename_map))
    lf_to_base = {f"{b}.lf": b for b in swapped}
    fea = _rewrite_feature_block(fea, "pnum", lambda body: _replace_tokens(body, lf_to_base))
    fea = _rewrite_feature_block(fea, "tnum", lambda body: _replace_tokens(body, rename_map))

    # Sanity check: ensure no stale `.lf` glyph references remain in features.fea
    stale_pattern = r"\b(?:" + "|".join(re.escape(b) for b in swapped) + r")\.lf\b"
    stale_lf = sorted(set(re.findall(stale_pattern, fea)))
    if stale_lf:
        raise RuntimeError(f"Stale .lf references left in features.fea: {stale_lf}")

    font.features.text = fea
    return swapped


def normalize_fea_for_afdko_merger(fea_text: str) -> str:
    """
    Normalize ufo2ft-generated AFDKO .fea text for compatibility with the PHP
    FeatureFileLoader / MarkFeatureParser / FeatureDataMerger pipeline:
      1. Flatten multi-line `pos base|mark <glyph>\\n <anchor x y> mark @class;`
         into single-line statements expected by MarkFeatureParser.
      2. Pad inline glyph class brackets `@MFS_* = [a b];` -> `@MFS_* = [ a b ];`
         so MarkFeatureParser's class regex matches UseMarkFilteringSet classes.
      3. Remove `lookup mark2liga* { ... } mark2liga*;` blocks (pos ligature is
         not handled by MarkFeatureParser and would otherwise serialize empty).
      4. Add `useExtension` to top-level `lookup kern_*` blocks to prevent
         16-bit GPOS subtable overflow in large CJK+Latin fonts.
    """
    # 1. Flatten multi-line single-anchor `pos base` / `pos mark` statements
    fea_text = re.sub(
        r"^([ \t]*pos (?:base|mark) [^\r\n]+?)\r?\n[ \t]+(<anchor [0-9-]+ [0-9-]+> mark @[^;\r\n]+;)",
        r"\1 \2",
        fea_text,
        flags=re.M,
    )

    # 2. Pad `[...]` -> `[ ... ]` on `@MFS_*` glyph class definitions inside mkmk
    fea_text = re.sub(
        r"^([ \t]*@MFS_[^\s=]+\s*=\s*\[)([^\s\]].*?[^\s\[])(\];)",
        r"\1 \2 \3",
        fea_text,
        flags=re.M,
    )

    # 3. Strip `lookup mark2liga* { ... } mark2liga*;` blocks
    fea_text = re.sub(
        r"\r?\n?[ \t]*lookup (mark2liga\w*) \{.*?\}\s*\1;",
        "",
        fea_text,
        flags=re.S,
    )

    # 4. Add `useExtension` to top-level `lookup kern_* {`
    fea_text = re.sub(
        r"^(lookup kern_\w+)\s*\{",
        r"\1 useExtension {",
        fea_text,
        flags=re.M,
    )

    # 5. Remove unwanted `sub w w w by w_w_w;` discretionary ligature rule
    fea_text = re.sub(r"^[ \t]*sub\s+w\s+w\s+w\s+by\s+w_w_w;\r?\n?", "", fea_text, flags=re.M)

    # 6. Wrap bare `feature liga` / `feature dlig` bodies in named lookups so their
    #    `lookupflag IgnoreMarks;` does not clash with Source Han Serif's `lookupflag 0` rules.
    #    Drop any block that became empty (e.g. Roman `dlig` after removing `w_w_w`).
    for tag, lookup_name in [("liga", "BASKERVVILLE_LIGA"), ("dlig", "BASKERVVILLE_DLIG")]:
        pattern = re.compile(rf"\r?\n?^(feature\s+{tag}\s*\{{)(.*?)(\}}\s*{tag}\s*;)", re.S | re.M)

        def _wrap_lookup(m, lname=lookup_name):
            body = m.group(2)
            # Check if any actual rule remains (ignore comments, blank lines, and lookupflag)
            has_rules = any(
                line.strip()
                and not line.strip().startswith("#")
                and not line.strip().startswith("lookupflag ")
                for line in body.splitlines()
            )
            if not has_rules:
                return ""
            if f"lookup {lname}" in body:
                return m.group(0)
            indented = "\n".join(
                ("    " + line if line.strip() else "") for line in body.strip("\r\n").splitlines()
            )
            return f"\n{m.group(1)}\n    lookup {lname} {{\n{indented}\n    }} {lname};\n{m.group(3)}"

        fea_text = pattern.sub(_wrap_lookup, fea_text)

    return fea_text

