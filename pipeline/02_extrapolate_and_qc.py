#!/usr/bin/env python3
"""
Step 2: Extrapolate ExtraLight candidate UFOs from Baskervville Regular & Bold,
run geometry/kerning/feature QC, and generate an HTML/SVG visual proof sheet.

Usage:
    .venv/Scripts/python.exe pipeline/02_extrapolate_and_qc.py --style Roman --weights 35 45 55 65
"""

from __future__ import annotations

import argparse
import copy
import json
import math
from pathlib import Path
from typing import Any

import pathops
import ufoLib2
from fontTools.pens.areaPen import AreaPen
from fontTools.pens.svgPathPen import SVGPathPen
from ufo2ft.featureCompiler import FeatureCompiler


ROOT = Path(__file__).resolve().parent.parent
MASTER_UFO_DIR = ROOT / "build" / "master_ufo"
EXTRAPOLATED_DIR = ROOT / "build" / "extrapolated"
QC_DIR = ROOT / "qc"

REG_WGHT = 85.0
BOLD_WGHT = 155.0


def lerp(a: float, b: float, t: float) -> float:
    return a + t * (b - a)


def lerp_round(a: float, b: float, t: float) -> int:
    return int(round(lerp(a, b, t)))


def extrapolate_ufo(
    reg: ufoLib2.Font,
    bld: ufoLib2.Font,
    target_wght: float,
    kern_damp: float = 0.5,
    round_coords: bool = True,
) -> tuple[ufoLib2.Font, dict[str, Any]]:
    """
    Create an extrapolated UFO from Regular (85) and Bold (155) at `target_wght`.
    Preserves exact point/contour/component structure for VF compatibility.
    """
    t = (target_wght - REG_WGHT) / (BOLD_WGHT - REG_WGHT)
    t_kern = t * kern_damp

    out = copy.deepcopy(reg)
    style_tag = f"ExtraLight_w{int(round(target_wght))}"
    out.info.styleName = style_tag
    out.info.postscriptFontName = f"Baskervville-{style_tag}"
    out.info.openTypeOS2WeightClass = max(100, min(900, int(round(200 + (target_wght - 35) * 4))))

    # Extrapolate numeric font info metrics
    for attr in [
        "xHeight",
        "capHeight",
        "ascender",
        "descender",
        "openTypeHheaAscender",
        "openTypeHheaDescender",
        "openTypeOS2TypoAscender",
        "openTypeOS2TypoDescender",
        "openTypeOS2StrikeoutPosition",
        "openTypeOS2StrikeoutSize",
        "postscriptUnderlinePosition",
        "postscriptUnderlineThickness",
    ]:
        v1 = getattr(reg.info, attr, None)
        v2 = getattr(bld.info, attr, None)
        if isinstance(v1, (int, float)) and isinstance(v2, (int, float)):
            setattr(out.info, attr, lerp_round(v1, v2, t))

    for list_attr in ["postscriptStemSnapH", "postscriptStemSnapV", "postscriptBlueValues", "postscriptOtherBlues"]:
        l1 = getattr(reg.info, list_attr, None)
        l2 = getattr(bld.info, list_attr, None)
        if l1 and l2 and len(l1) == len(l2):
            vals = [lerp_round(a, b, t) for a, b in zip(l1, l2)]
            if "StemSnap" in list_attr:
                vals = [max(1, v) for v in vals]
            setattr(out.info, list_attr, vals)

    # Extrapolate glyphs (outlines, components, anchors, widths)
    for name in out.keys():
        g_reg = reg[name]
        g_bld = bld[name]
        g_out = out[name]

        g_out.width = max(0, lerp_round(g_reg.width, g_bld.width, t)) if g_reg.width != 0 else 0

        for c_out, c_reg, c_bld in zip(g_out.contours, g_reg.contours, g_bld.contours):
            for p_out, p_reg, p_bld in zip(c_out.points, c_reg.points, c_bld.points):
                x = lerp(p_reg.x, p_bld.x, t)
                y = lerp(p_reg.y, p_bld.y, t)
                if round_coords:
                    p_out.x = round(x)
                    p_out.y = round(y)
                else:
                    p_out.x = round(x, 2)
                    p_out.y = round(y, 2)

        for comp_out, comp_reg, comp_bld in zip(g_out.components, g_reg.components, g_bld.components):
            t1 = comp_reg.transformation
            t2 = comp_bld.transformation
            comp_out.transformation = tuple(
                round(lerp(a, b, t), 4) if i < 4 else (round(lerp(a, b, t)) if round_coords else round(lerp(a, b, t), 2))
                for i, (a, b) in enumerate(zip(t1, t2))
            )

        # Extrapolate anchors matched by name
        bld_anchors = {a.name: a for a in g_bld.anchors if a.name is not None}
        for a_out, a_reg in zip(g_out.anchors, g_reg.anchors):
            if a_reg.name in bld_anchors:
                a_bld = bld_anchors[a_reg.name]
                a_out.x = lerp_round(a_reg.x, a_bld.x, t)
                a_out.y = lerp_round(a_reg.y, a_bld.y, t)

    # Extrapolate kerning with damping
    kern_flips = []
    new_kerning = {}
    all_pairs = set(reg.kerning.keys()) | set(bld.kerning.keys())
    for pair in all_pairs:
        k1 = reg.kerning.get(pair, 0)
        k2 = bld.kerning.get(pair, 0)
        val = lerp_round(k1, k2, t_kern)
        if k1 != 0 and val != 0 and (k1 > 0) != (val > 0):
            kern_flips.append({"pair": list(pair), "reg": k1, "bold": k2, "extrapolated": val})
            # Clamp sign flips to 0 so kerning doesn't invert direction
            val = 0
        if val != 0:
            new_kerning[pair] = val
    out.kerning.clear()
    out.kerning.update(new_kerning)

    meta = {
        "target_wght": target_wght,
        "t": round(t, 4),
        "t_kern": round(t_kern, 4),
        "stemV": out.info.postscriptStemSnapV,
        "stemH": out.info.postscriptStemSnapH,
        "xHeight": out.info.xHeight,
        "capHeight": out.info.capHeight,
        "kerning_pairs": len(out.kerning),
        "kerning_sign_flips_clamped": len(kern_flips),
        "kerning_sign_flip_samples": kern_flips[:15],
    }
    return out, meta


def contour_signed_area(contour) -> float:
    pen = AreaPen()
    contour.draw(pen)
    return pen.value


def contour_self_intersects(contour) -> tuple[bool, int]:
    """
    Use skia-pathops to test if a single closed contour self-intersects.
    A simple non-self-intersecting closed contour stays 1 contour after simplify().
    If it self-intersects (bow-tie / loop inversion), simplify() splits it into >=2 contours
    or collapses it to 0 contours.
    """
    p = pathops.Path()
    pen = p.getPen()
    contour.draw(pen)
    try:
        simplified = pathops.simplify(p, fix_winding=False)
    except Exception:
        return True, -1
    count = len(list(simplified.contours))
    return count != 1, count


def check_smooth_kinks(g_reg, g_ext, angle_threshold: float = 8.0, delta_threshold: float = 5.0) -> list[dict[str, Any]]:
    """Check smooth on-curve points whose tangent angle breaks after extrapolation."""
    kinks = []
    for ci, (c_reg, c_ext) in enumerate(zip(g_reg.contours, g_ext.contours)):
        pts_r = c_reg.points
        pts_e = c_ext.points
        n = len(pts_r)
        if n < 3:
            continue
        for i in range(n):
            p_r = pts_r[i]
            p_e = pts_e[i]
            if not p_r.smooth or p_r.type is None:
                continue
            prev_r, next_r = pts_r[(i - 1) % n], pts_r[(i + 1) % n]
            prev_e, next_e = pts_e[(i - 1) % n], pts_e[(i + 1) % n]

            def kink_deg(prev_p, cur_p, next_p) -> float | None:
                v1x, v1y = cur_p.x - prev_p.x, cur_p.y - prev_p.y
                v2x, v2y = next_p.x - cur_p.x, next_p.y - cur_p.y
                l1 = math.hypot(v1x, v1y)
                l2 = math.hypot(v2x, v2y)
                if l1 < 1e-3 or l2 < 1e-3:
                    return None
                cos_a = max(-1.0, min(1.0, (v1x * v2x + v1y * v2y) / (l1 * l2)))
                return math.degrees(math.acos(cos_a))

            ang_r = kink_deg(prev_r, p_r, next_r)
            ang_e = kink_deg(prev_e, p_e, next_e)
            if ang_r is not None and ang_e is not None:
                if ang_e > angle_threshold and (ang_e - ang_r) > delta_threshold:
                    kinks.append({
                        "contour": ci,
                        "point": i,
                        "reg_deg": round(ang_r, 1),
                        "ext_deg": round(ang_e, 1),
                    })
    return kinks


def run_qc(reg: ufoLib2.Font, ext: ufoLib2.Font) -> dict[str, Any]:
    issues_by_glyph: dict[str, list[dict[str, Any]]] = {}

    def add_issue(gname: str, kind: str, severity: str, detail: str):
        issues_by_glyph.setdefault(gname, []).append({
            "kind": kind,
            "severity": severity,
            "detail": detail,
        })

    for name in sorted(ext.keys()):
        g_reg = reg[name]
        g_ext = ext[name]

        if g_ext.width < 0:
            add_issue(name, "negative_width", "error", f"width={g_ext.width}")

        for ci, (c_reg, c_ext) in enumerate(zip(g_reg.contours, g_ext.contours)):
            area_r = contour_signed_area(c_reg)
            area_e = contour_signed_area(c_ext)
            if abs(area_r) > 50:
                if area_r * area_e < 0:
                    add_issue(
                        name,
                        "winding_flip",
                        "error",
                        f"contour {ci} area flipped: {round(area_r)} -> {round(area_e)}",
                    )
                elif abs(area_e) < 0.08 * abs(area_r):
                    add_issue(
                        name,
                        "collapsed_contour",
                        "warning",
                        f"contour {ci} area shrank >92%: {round(area_r)} -> {round(area_e)}",
                    )

            is_self_int, simp_count = contour_self_intersects(c_ext)
            if is_self_int:
                # Only flag if Regular did NOT already self-intersect in the same way
                reg_self_int, _ = contour_self_intersects(c_reg)
                if not reg_self_int:
                    add_issue(
                        name,
                        "self_intersection",
                        "error",
                        f"contour {ci} self-intersects (simplified contours={simp_count})",
                    )

        kinks = check_smooth_kinks(g_reg, g_ext)
        if kinks:
            worst = max(kinks, key=lambda k: k["ext_deg"])
            add_issue(
                name,
                "smooth_kink",
                "warning",
                f"{len(kinks)} kink(s), max {worst['reg_deg']}° -> {worst['ext_deg']}° (contour {worst['contour']})",
            )

    # Dry-run ufo2ft feature compiler to verify GSUB + kern + mark + mkmk generation
    fea_ok = True
    fea_error = None
    fea_lines = 0
    try:
        compiler = FeatureCompiler(ext)
        compiler.setupFeatures()
        fea_text = compiler.features
        fea_lines = fea_text.count("\n") + 1
        # Also dry-run full table compilation to confirm zero AFDKO syntax/semantic errors
        compiler.buildTables()
    except Exception as e:
        fea_ok = False
        fea_error = str(e)

    error_glyphs = [g for g, lst in issues_by_glyph.items() if any(i["severity"] == "error" for i in lst)]
    warn_glyphs = [g for g, lst in issues_by_glyph.items() if g not in error_glyphs]

    return {
        "total_glyphs": len(ext),
        "error_glyph_count": len(error_glyphs),
        "warning_glyph_count": len(warn_glyphs),
        "error_glyphs": error_glyphs,
        "warning_glyphs": warn_glyphs,
        "issues_by_glyph": issues_by_glyph,
        "ufo2ft_feature_compile_ok": fea_ok,
        "ufo2ft_feature_lines": fea_lines,
        "ufo2ft_feature_error": fea_error,
    }


def glyph_to_svg_path(font: ufoLib2.Font, glyph_name: str) -> str:
    pen = SVGPathPen(font)
    font[glyph_name].draw(pen)
    return pen.getCommands()


def render_text_svg(font: ufoLib2.Font, text: str, scale: float = 0.045, fill: str = "#111") -> str:
    """Render a string of characters from a UFO into an inline SVG using cmap + kerning."""
    cmap = {}
    for g in font:
        for u in g.unicodes:
            cmap[u] = g.name

    # Build group lookup for kerning
    first_group = {}
    second_group = {}
    for grp_name, members in font.groups.items():
        if grp_name.startswith("public.kern1."):
            for m in members:
                first_group[m] = grp_name
        elif grp_name.startswith("public.kern2."):
            for m in members:
                second_group[m] = grp_name

    def get_kern(g1: str, g2: str) -> int:
        for k1 in (g1, first_group.get(g1)):
            if k1 is None:
                continue
            for k2 in (g2, second_group.get(g2)):
                if k2 is None:
                    continue
                if (k1, k2) in font.kerning:
                    return font.kerning[(k1, k2)]
        return 0

    x = 0.0
    paths = []
    prev_g = None
    for ch in text:
        gname = cmap.get(ord(ch))
        if gname is None:
            x += 500
            prev_g = None
            continue
        if prev_g is not None:
            x += get_kern(prev_g, gname)
        d = glyph_to_svg_path(font, gname)
        if d:
            paths.append(f'<path d="{d}" transform="translate({x:.1f}, 0)"/>')
        x += font[gname].width
        prev_g = gname

    w_px = max(10, int(math.ceil((x + 40) * scale)))
    h_px = int(math.ceil(1250 * scale))
    baseline_y = int(round(920 * scale))
    inner = "".join(paths)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w_px}" height="{h_px}" '
        f'viewBox="0 0 {w_px} {h_px}" style="display:block;max-width:100%;height:auto;">'
        f'<g transform="translate(8, {baseline_y}) scale({scale:.5f}, {-scale:.5f})" fill="{fill}">'
        f"{inner}</g></svg>"
    )


def render_glyph_overlay_svg(reg: ufoLib2.Font, ext: ufoLib2.Font, gname: str, is_error: bool) -> str:
    d_reg = glyph_to_svg_path(reg, gname)
    d_ext = glyph_to_svg_path(ext, gname)
    w = max(reg[gname].width, ext[gname].width, 500)
    pad = 120
    vb_w = w + pad * 2
    color = "#c62828" if is_error else "#1565c0"
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{-pad} -320 {vb_w} 1250" '
        f'style="width:140px;height:140px;background:#fafafa;border:1px solid #ddd;border-radius:4px;">'
        f'<line x1="{-pad}" y1="0" x2="{w + pad}" y2="0" stroke="#e0e0e0" stroke-width="6"/>'
        f'<g transform="scale(1, -1)">'
        f'<path d="{d_reg}" fill="rgba(0,0,0,0.14)" stroke="rgba(0,0,0,0.28)" stroke-width="4"/>'
        f'<path d="{d_ext}" fill="{color}" fill-opacity="0.72"/>'
        f'</g></svg>'
    )


def generate_html_proof(
    style: str,
    reg: ufoLib2.Font,
    bld: ufoLib2.Font,
    candidates: list[tuple[float, ufoLib2.Font, dict[str, Any], dict[str, Any]]],
    out_html: Path,
) -> None:
    samples = [
        "HAMBURGEVONS hamburgevons 0123456789",
        "The quick brown fox jumps over the lazy dog. & @ $ % ? !",
        "AVAWToTeVaWaYaLyTr — “Baskervville” (1815) ÀÉÎÕÜçßœæ",
    ]

    rows_html = []
    for wght, font, meta, qc in candidates:
        status_badge = (
            f'<span class="badge err">{qc["error_glyph_count"]} errors</span>'
            if qc["error_glyph_count"] > 0
            else '<span class="badge ok">0 errors</span>'
        )
        warn_badge = f'<span class="badge warn">{qc["warning_glyph_count"]} warnings</span>'
        fea_badge = (
            f'<span class="badge ok">fea OK ({qc["ufo2ft_feature_lines"]} lines)</span>'
            if qc["ufo2ft_feature_compile_ok"]
            else f'<span class="badge err">fea FAIL</span>'
        )
        rows_html.append(
            f"<tr>"
            f"<td><strong>wght={int(round(wght))}</strong> (t={meta['t']})</td>"
            f"<td>{meta['stemV']}</td>"
            f"<td>{meta['stemH']}</td>"
            f"<td>{meta['xHeight']}</td>"
            f"<td>{meta['kerning_pairs']} (clamped {meta['kerning_sign_flips_clamped']})</td>"
            f"<td>{status_badge} {warn_badge} {fea_badge}</td>"
            f"</tr>"
        )

    waterfall_blocks = []
    all_fonts = [(w, f, f"Extrapolated wght={int(round(w))} (t={m['t']})") for w, f, m, _ in candidates]
    all_fonts.append((REG_WGHT, reg, "Source Regular (wght=85, t=0.0)"))
    all_fonts.append((BOLD_WGHT, bld, "Source Bold / Heavy target (wght=155, t=1.0)"))

    for sample in samples:
        block = [f'<div class="sample-group"><h3>{sample}</h3>']
        for _, f, label in all_fonts:
            svg = render_text_svg(f, sample, scale=0.042)
            block.append(f'<div class="specimen-row"><div class="label">{label}</div>{svg}</div>')
        block.append("</div>")
        waterfall_blocks.append("\n".join(block))

    # Flagged glyph sections per candidate
    qc_sections = []
    for idx, (wght, font, meta, qc) in enumerate(candidates):
        cards = []
        flagged = qc["error_glyphs"] + qc["warning_glyphs"]
        for gname in flagged:
            is_err = gname in qc["error_glyphs"]
            svg = render_glyph_overlay_svg(reg, font, gname, is_err)
            details = "<br>".join(
                f'<span class="{"err-txt" if i["severity"] == "error" else "warn-txt"}">[{i["kind"]}]</span> {i["detail"]}'
                for i in qc["issues_by_glyph"][gname]
            )
            cards.append(
                f'<div class="glyph-card">'
                f'{svg}'
                f'<div class="gname">{gname}</div>'
                f'<div class="gdetail">{details}</div>'
                f'</div>'
            )
        cards_html = "".join(cards) if cards else "<p>No issues flagged!</p>"
        qc_sections.append(
            f'<details {"open" if idx == 0 else ""}>'
            f'<summary><strong>wght={int(round(wght))}</strong> — '
            f'{qc["error_glyph_count"]} error glyph(s), {qc["warning_glyph_count"]} warning glyph(s)</summary>'
            f'<p class="hint">Light gray = Regular (85); Red/Blue = Extrapolated wght={int(round(wght))}</p>'
            f'<div class="glyph-grid">{cards_html}</div>'
            f'</details>'
        )

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>ANRT-Baskervville {style} — ExtraLight Extrapolation Proof & QC</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 24px; color: #222; line-height: 1.45; }}
  h1, h2, h3 {{ margin-top: 1.2em; }}
  table {{ border-collapse: collapse; width: 100%; margin: 16px 0; font-size: 14px; }}
  th, td {{ border: 1px solid #ddd; padding: 8px 10px; text-align: left; }}
  th {{ background: #f5f5f5; }}
  .badge {{ display: inline-block; padding: 2px 7px; border-radius: 4px; font-size: 12px; font-weight: 600; margin-right: 4px; }}
  .badge.ok {{ background: #e8f5e9; color: #2e7d32; }}
  .badge.warn {{ background: #fff3e0; color: #ef6c00; }}
  .badge.err {{ background: #ffebee; color: #c62828; }}
  .sample-group {{ margin: 24px 0; padding: 14px; border: 1px solid #e5e5e5; border-radius: 6px; background: #fff; }}
  .specimen-row {{ margin: 8px 0; }}
  .specimen-row .label {{ font-size: 12px; color: #666; margin-bottom: 2px; }}
  details {{ margin: 14px 0; border: 1px solid #ddd; border-radius: 6px; padding: 10px 14px; }}
  summary {{ cursor: pointer; font-size: 15px; }}
  .hint {{ font-size: 12px; color: #666; }}
  .glyph-grid {{ display: flex; flex-wrap: wrap; gap: 12px; margin-top: 12px; }}
  .glyph-card {{ width: 160px; padding: 8px; border: 1px solid #e0e0e0; border-radius: 6px; background: #fff; font-size: 11px; }}
  .gname {{ font-weight: 700; margin-top: 6px; font-size: 13px; word-break: break-all; }}
  .gdetail {{ color: #444; margin-top: 4px; }}
  .err-txt {{ color: #c62828; font-weight: 600; }}
  .warn-txt {{ color: #ef6c00; font-weight: 600; }}
</style>
</head>
<body>
<h1>ANRT-Baskervville ({style}) — ExtraLight Extrapolation Proof & QC</h1>
<p>Extrapolated linearly from <code>Regular (wght=85)</code> and <code>Bold (wght=155)</code>. Heavy master uses <code>Bold (wght=155)</code> directly.</p>

<h2>1. Candidate Summary</h2>
<table>
  <thead>
    <tr>
      <th>Candidate</th>
      <th>stemSnapV</th>
      <th>stemSnapH</th>
      <th>xHeight</th>
      <th>Kerning Pairs</th>
      <th>QC Status</th>
    </tr>
  </thead>
  <tbody>
    {"".join(rows_html)}
  </tbody>
</table>

<h2>2. Visual Weight Comparison</h2>
{"".join(waterfall_blocks)}

<h2>3. Flagged Glyphs Inspector</h2>
{"".join(qc_sections)}
</body>
</html>
"""
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(html, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Extrapolate ExtraLight candidates and run QC.")
    parser.add_argument("--style", choices=["Roman", "Italic"], default="Roman")
    parser.add_argument(
        "--weights",
        type=float,
        nargs="+",
        default=[35, 45, 55, 65],
        help="Target wght designspace coordinates to extrapolate (Regular=85, Bold=155).",
    )
    parser.add_argument(
        "--kern-damp",
        type=float,
        default=0.5,
        help="Damping factor for kerning extrapolation (default: 0.5).",
    )
    args = parser.parse_args()

    ufo_dir = MASTER_UFO_DIR / args.style
    reg_name = "Baskervville-Regular.ufo" if args.style == "Roman" else "Baskervville-Italic.ufo"
    bld_name = "Baskervville-Bold.ufo" if args.style == "Roman" else "Baskervville-BoldItalic.ufo"

    reg = ufoLib2.Font.open(ufo_dir / reg_name)
    bld = ufoLib2.Font.open(ufo_dir / bld_name)

    out_ufo_dir = EXTRAPOLATED_DIR / args.style
    out_ufo_dir.mkdir(parents=True, exist_ok=True)
    qc_out_dir = QC_DIR / args.style
    qc_out_dir.mkdir(parents=True, exist_ok=True)

    candidates = []
    full_report: dict[str, Any] = {
        "style": args.style,
        "regular_wght": REG_WGHT,
        "bold_wght": BOLD_WGHT,
        "kern_damp": args.kern_damp,
        "candidates": {},
    }

    for wght in sorted(args.weights):
        print(f"\n[{args.style}] Extrapolating wght={wght:g} ...")
        ext_ufo, meta = extrapolate_ufo(reg, bld, wght, kern_damp=args.kern_damp)
        ufo_path = out_ufo_dir / f"Baskervville-EL_w{int(round(wght))}.ufo"
        ext_ufo.save(ufo_path, overwrite=True)

        qc = run_qc(reg, ext_ufo)
        print(
            f"  t={meta['t']}, stemV={meta['stemV']}, stemH={meta['stemH']} | "
            f"errors={qc['error_glyph_count']}, warnings={qc['warning_glyph_count']}, "
            f"fea_ok={qc['ufo2ft_feature_compile_ok']} ({qc['ufo2ft_feature_lines']} lines)"
        )
        if qc["error_glyphs"]:
            print(f"  Error glyphs ({len(qc['error_glyphs'])}): {', '.join(qc['error_glyphs'][:25])}")

        candidates.append((wght, ext_ufo, meta, qc))
        full_report["candidates"][str(int(round(wght)))] = {
            "ufo_path": str(ufo_path),
            "meta": meta,
            "qc": qc,
        }

    report_path = qc_out_dir / "qc_report.json"
    report_path.write_text(json.dumps(full_report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved QC JSON report: {report_path}")

    proof_path = qc_out_dir / "proof_extralight.html"
    generate_html_proof(args.style, reg, bld, candidates, proof_path)
    print(f"Saved HTML proof sheet: {proof_path}")


if __name__ == "__main__":
    main()
