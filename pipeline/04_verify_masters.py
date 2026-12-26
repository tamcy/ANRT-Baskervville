#!/usr/bin/env python3
"""
Step 4: Verify editable masters in ANRT-Baskervville/masters/<style>/ after manual editing.

Checks:
  1. 100% VF compatibility between ExtraLight.ufo and Bold.ufo (glyph set, contours,
     point counts, point types, components).
  2. Geometry QC on ExtraLight.ufo (self-intersections, winding flips, smooth kinks).
  3. Full ufo2ft feature compilation (GSUB + kern + mark + mkmk) on both masters.
  4. Generates qc/<style>/masters_qc.html with:
     - Compatibility & QC summary
     - Flagged glyphs inspector
     - Full ASCII + core Latin glyph grid (for spotting connecting-contour overshoots/undershoots).

Usage:
    .venv/Scripts/python.exe pipeline/04_verify_masters.py --style Roman
"""

from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
from typing import Any

import ufoLib2
from ufo2ft.featureCompiler import FeatureCompiler


ROOT = Path(__file__).resolve().parent.parent
MASTERS_DIR = ROOT / "masters"
MASTER_UFO_DIR = ROOT / "build" / "master_ufo"
QC_DIR = ROOT / "qc"


def _load_qc_helpers():
    spec = importlib.util.spec_from_file_location("qc_mod", Path(__file__).parent / "02_extrapolate_and_qc.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def check_compatibility(el: ufoLib2.Font, bld: ufoLib2.Font) -> list[dict[str, str]]:
    incompat = []
    only_el = sorted(set(el.keys()) - set(bld.keys()))
    only_bld = sorted(set(bld.keys()) - set(el.keys()))
    for g in only_el:
        incompat.append({"glyph": g, "reason": "present only in ExtraLight"})
    for g in only_bld:
        incompat.append({"glyph": g, "reason": "present only in Bold"})

    for name in sorted(set(el.keys()) & set(bld.keys())):
        g1, g2 = el[name], bld[name]
        if len(g1.contours) != len(g2.contours):
            incompat.append({"glyph": name, "reason": f"contour count {len(g1.contours)} vs {len(g2.contours)}"})
            continue
        if len(g1.components) != len(g2.components):
            incompat.append({"glyph": name, "reason": f"component count {len(g1.components)} vs {len(g2.components)}"})
            continue
        for ci, (c1, c2) in enumerate(zip(g1.contours, g2.contours)):
            if len(c1) != len(c2):
                incompat.append({"glyph": name, "reason": f"contour {ci} point count {len(c1)} vs {len(c2)}"})
                break
            t1 = [p.type for p in c1]
            t2 = [p.type for p in c2]
            if t1 != t2:
                incompat.append({"glyph": name, "reason": f"contour {ci} point types mismatch"})
                break
    return incompat


def check_fea(font: ufoLib2.Font) -> tuple[bool, int, str | None]:
    try:
        c = FeatureCompiler(font)
        c.setupFeatures()
        lines = c.features.count("\n") + 1
        c.buildTables()
        return True, lines, None
    except Exception as e:
        return False, 0, str(e)


def render_single_glyph_svg(font: ufoLib2.Font, gname: str, helper) -> str:
    d = helper.glyph_to_svg_path(font, gname)
    w = max(font[gname].width, 400)
    pad = 100
    vb_w = w + pad * 2
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{-pad} -300 {vb_w} 1200" '
        f'style="width:92px;height:92px;background:#fff;border:1px solid #e0e0e0;border-radius:4px;">'
        f'<line x1="{-pad}" y1="0" x2="{w + pad}" y2="0" stroke="#eee" stroke-width="6"/>'
        f'<g transform="scale(1, -1)"><path d="{d}" fill="#111"/></g></svg>'
    )


def verify_masters(style: str) -> None:
    helper = _load_qc_helpers()
    mdir = MASTERS_DIR / style
    el_name = "Baskervville-ExtraLight.ufo" if style == "Roman" else "Baskervville-ExtraLightItalic.ufo"
    bld_name = "Baskervville-Bold.ufo" if style == "Roman" else "Baskervville-BoldItalic.ufo"
    reg_name = "Baskervville-Regular.ufo" if style == "Roman" else "Baskervville-Italic.ufo"

    el = ufoLib2.Font.open(mdir / el_name)
    reg = ufoLib2.Font.open(mdir / reg_name) if (mdir / reg_name).is_dir() else ufoLib2.Font.open(MASTER_UFO_DIR / style / reg_name)
    bld = ufoLib2.Font.open(mdir / bld_name)

    incompat_reg = check_compatibility(el, reg)
    incompat_bld = check_compatibility(el, bld)
    incompat = incompat_reg + [i for i in incompat_bld if i["glyph"] not in {x["glyph"] for x in incompat_reg}]
    qc = helper.run_qc(reg, el)
    reg_fea_ok, reg_fea_lines, reg_fea_err = check_fea(reg)
    bld_fea_ok, bld_fea_lines, bld_fea_err = check_fea(bld)

    print(f"[{style}] Master Verification ({mdir}):")
    print(f"  VF compatibility (EL vs Regular/Bold): {len(incompat)} incompatible glyph(s)")
    for item in incompat[:20]:
        print(f"    - {item['glyph']}: {item['reason']}")
    print(f"  ExtraLight QC: {qc['error_glyph_count']} error(s), {qc['warning_glyph_count']} warning(s)")
    if qc["error_glyphs"]:
        print(f"    Errors: {', '.join(qc['error_glyphs'])}")
    print(f"  ExtraLight FEA: ok={qc['ufo2ft_feature_compile_ok']} ({qc['ufo2ft_feature_lines']} lines)")
    print(f"  Regular FEA:    ok={reg_fea_ok} ({reg_fea_lines} lines)")
    print(f"  Bold FEA:       ok={bld_fea_ok} ({bld_fea_lines} lines)")

    # Build HTML proof with flagged glyphs + full ASCII/core Latin grid
    qc_out_dir = QC_DIR / style
    qc_out_dir.mkdir(parents=True, exist_ok=True)

    flagged_cards = []
    for gname in qc["error_glyphs"] + qc["warning_glyphs"]:
        is_err = gname in qc["error_glyphs"]
        svg = helper.render_glyph_overlay_svg(reg, el, gname, is_err)
        details = "<br>".join(
            f'<span class="{"err-txt" if i["severity"] == "error" else "warn-txt"}">[{i["kind"]}]</span> {i["detail"]}'
            for i in qc["issues_by_glyph"][gname]
        )
        flagged_cards.append(
            f'<div class="glyph-card">{svg}<div class="gname">{gname}</div><div class="gdetail">{details}</div></div>'
        )

    # Core glyph grid: all printable ASCII + small caps + common punctuation/symbols (non-empty)
    ascii_chars = [chr(c) for c in range(33, 127)]
    cmap = {}
    for g in el:
        for u in g.unicodes:
            cmap[u] = g.name
    core_glyphs = []
    seen = set()
    for ch in ascii_chars:
        gn = cmap.get(ord(ch))
        if gn and gn not in seen:
            core_glyphs.append(gn)
            seen.add(gn)
    # Also include .sc glyphs and ligatures
    for gn in sorted(el.keys()):
        if gn not in seen and (gn.endswith(".sc") or ".liga" in gn or gn in ("fi", "fl", "AE", "OE", "ae", "oe", "germandbls", "Germandbls")):
            core_glyphs.append(gn)
            seen.add(gn)

    grid_cards = []
    err_set = set(qc["error_glyphs"])
    warn_set = set(qc["warning_glyphs"])
    incompat_set = {i["glyph"] for i in incompat}
    for gn in core_glyphs:
        cls = "cell"
        if gn in incompat_set or gn in err_set:
            cls += " cell-err"
        elif gn in warn_set:
            cls += " cell-warn"
        svg = render_single_glyph_svg(el, gn, helper)
        grid_cards.append(f'<div class="{cls}">{svg}<div class="cname">{gn}</div></div>')

    incompat_html = (
        "<p class='ok'>0 incompatible glyphs — 100% VF point-compatible with Bold!</p>"
        if not incompat
        else "<ul>" + "".join(f"<li><strong>{i['glyph']}</strong>: {i['reason']}</li>" for i in incompat) + "</ul>"
    )

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>ANRT-Baskervville {style} — Editable Masters Verification</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 24px; color: #222; }}
  .ok {{ color: #2e7d32; font-weight: 600; }}
  .err-txt {{ color: #c62828; font-weight: 600; }}
  .warn-txt {{ color: #ef6c00; font-weight: 600; }}
  .glyph-grid {{ display: flex; flex-wrap: wrap; gap: 12px; margin-top: 12px; }}
  .glyph-card {{ width: 160px; padding: 8px; border: 1px solid #e0e0e0; border-radius: 6px; font-size: 11px; }}
  .gname {{ font-weight: 700; margin-top: 6px; font-size: 13px; }}
  .gdetail {{ color: #444; margin-top: 4px; }}
  .core-grid {{ display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }}
  .cell {{ width: 100px; text-align: center; padding: 4px; border-radius: 4px; border: 1px solid transparent; }}
  .cell-err {{ border-color: #c62828; background: #ffebee; }}
  .cell-warn {{ border-color: #ef6c00; background: #fff3e0; }}
  .cname {{ font-size: 11px; margin-top: 2px; word-break: break-all; }}
</style>
</head>
<body>
<h1>ANRT-Baskervville ({style}) — Masters Verification</h1>
<p>Source directory: <code>{mdir}</code></p>
<h2>1. VF Compatibility (ExtraLight vs Bold)</h2>
{incompat_html}
<p>ExtraLight FEA: <strong>{"OK" if qc["ufo2ft_feature_compile_ok"] else "FAIL"}</strong> ({qc["ufo2ft_feature_lines"]} lines) |
   Bold FEA: <strong>{"OK" if bld_fea_ok else "FAIL"}</strong> ({bld_fea_lines} lines)</p>

<h2>2. Flagged Glyphs ({qc["error_glyph_count"]} errors, {qc["warning_glyph_count"]} warnings)</h2>
<div class="glyph-grid">{"".join(flagged_cards) or "<p class='ok'>None!</p>"}</div>

<h2>3. Core Glyph Grid (ASCII, Small Caps, Ligatures — {len(core_glyphs)} glyphs)</h2>
<p style="font-size:12px;color:#666;">Scan for connecting-contour overshoots/undershoots. Red/orange border = QC flagged.</p>
<div class="core-grid">{"".join(grid_cards)}</div>
</body>
</html>
"""
    out_html = qc_out_dir / "masters_qc.html"
    out_html.write_text(html, encoding="utf-8")

    out_json = qc_out_dir / "masters_qc.json"
    out_json.write_text(
        json.dumps(
            {
                "style": style,
                "incompatible_count": len(incompat),
                "incompatible": incompat,
                "extralight_qc": qc,
                "bold_fea_ok": bld_fea_ok,
                "bold_fea_lines": bld_fea_lines,
                "bold_fea_error": bld_fea_err,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(f"Saved verification proof: {out_html}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify editable Baskervville masters.")
    parser.add_argument("--style", choices=["Roman", "Italic"], default="Roman")
    args = parser.parse_args()
    verify_masters(args.style)


if __name__ == "__main__":
    main()
