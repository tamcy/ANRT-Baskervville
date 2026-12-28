#!/usr/bin/env python3
"""
Step 5: Export merge-ready assets (.pfa, self-contained .fea, glyphs.json) from
editable masters in ANRT-Baskervville/masters/<style>/.

Applies reusable UFO transforms (from ufo_transforms.py) on an in-memory export
copy (leaving masters/ untouched):
  - Swaps .lf lining figures to default (oldstyle -> *.osf)
  - Injects missing CJK-friendly space glyphs:
      * thinspace (U+2009, U+202F @ 125u)
      * hairspace (U+200A @ 42u)
  - Compiles self-contained AFDKO .fea via ufo2ft (GSUB + kern + mark + mkmk)
  - Decomposes components and invokes AFDKO `tx -t1` to produce .pfa files.

Usage:
    .venv/Scripts/python.exe pipeline/05_export_merge_assets.py --style Roman
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import ufo2ft
import ufoLib2
from ufo2ft.featureCompiler import FeatureCompiler
from ufo2ft.filters.decomposeComponents import DecomposeComponentsFilter

from ufo_transforms import (
    add_extra_space_glyphs,
    normalize_fea_for_afdko_merger,
    swap_lining_figures_to_default,
)

# Guard against accidentally running under an older Python env (e.g. afdko_env with ufo2ft 2.x),
# which emits `lookup kern_ltr` and multi-anchor `pos base` blocks incompatible with the PHP merger.
_ufo2ft_major = int(str(getattr(ufo2ft, "__version__", "0")).split(".")[0])
if _ufo2ft_major < 3:
    raise SystemExit(
        f"ERROR: ufo2ft {getattr(ufo2ft, '__version__', 'unknown')} detected, but ufo2ft >= 3.0 is required.\n"
        f"Please run with the project venv:\n"
        f'  ANRT-Baskervville\\.venv\\Scripts\\python.exe ANRT-Baskervville\\pipeline\\05_export_merge_assets.py --style all'
    )


ROOT = Path(__file__).resolve().parent.parent
MASTERS_DIR = ROOT / "masters"
EXPORT_DIR = ROOT / "build" / "export"

DEFAULT_TX_CANDIDATES = [
    "tx",
    r"D:\Work\Fonts\afdko_env\Scripts\tx.exe",
]


def find_tx(explicit_tx: str | None) -> str | None:
    if explicit_tx:
        return explicit_tx
    for cand in DEFAULT_TX_CANDIDATES:
        found = shutil.which(cand)
        if found:
            return found
        if Path(cand).is_file():
            return cand
    return None


def compile_full_fea(font: ufoLib2.Font) -> str:
    compiler = FeatureCompiler(font)
    compiler.setupFeatures()
    fea_text = compiler.features
    # Verify the generated FEA actually compiles to OpenType tables cleanly
    compiler.buildTables()
    return normalize_fea_for_afdko_merger(fea_text)


def export_style(
    style: str,
    tx_bin: str | None,
    keep_oldstyle_default: bool = False,
    skip_extra_spaces: bool = False,
) -> None:
    mdir = MASTERS_DIR / style
    if style == "Roman":
        master_map = [
            ("ExtraLight", "Baskervville-ExtraLight.ufo"),
            ("Regular", "Baskervville-Regular.ufo"),
            ("Heavy", "Baskervville-Bold.ufo"),
        ]
    else:
        master_map = [
            ("ExtraLight", "Baskervville-ExtraLightItalic.ufo"),
            ("Regular", "Baskervville-Italic.ufo"),
            ("Heavy", "Baskervville-BoldItalic.ufo"),
        ]

    ufo_out_dir = EXPORT_DIR / "ufo" / style
    fea_out_dir = EXPORT_DIR / "fea" / style
    pfa_out_dir = EXPORT_DIR / "pfa" / style
    for d in (ufo_out_dir, fea_out_dir, pfa_out_dir):
        d.mkdir(parents=True, exist_ok=True)

    glyphs_meta: dict[str, dict[str, Any]] = {}

    for export_name, ufo_filename in master_map:
        src_path = mdir / ufo_filename
        if not src_path.is_dir():
            print(f"[{style}] Skipping {export_name}: {src_path} not found")
            continue

        print(f"\n[{style}] Exporting {export_name} (from {ufo_filename}) ...")
        font = ufoLib2.Font.open(src_path)

        if not keep_oldstyle_default:
            swapped = swap_lining_figures_to_default(font)
            print(f"  Swapped {len(swapped)} lining-figure pairs to default (oldstyle -> *.osf)")

        if not skip_extra_spaces:
            space_actions = add_extra_space_glyphs(font)
            if space_actions:
                print(f"  Extra spaces: {'; '.join(space_actions)}")

        # Compile self-contained FEA (GSUB + kern + mark + mkmk) BEFORE decomposing components
        fea_text = compile_full_fea(font)
        fea_path = fea_out_dir / f"{export_name}.fea"
        fea_path.write_text(fea_text, encoding="utf-8")
        print(f"  Wrote FEA: {fea_path} ({fea_text.count(chr(10)) + 1} lines)")

        # Collect glyph metadata (unicodes + width per master) for glyphs.json
        glyph_order = font.lib.get("public.glyphOrder") or list(font.keys())
        for gname in glyph_order:
            if gname not in font:
                continue
            g = font[gname]
            if gname not in glyphs_meta:
                unis = [f"U+{u:04X}" for u in g.unicodes] if g.unicodes else None
                glyphs_meta[gname] = {"unicodes": unis, "width": {}}
            glyphs_meta[gname]["width"][export_name] = g.width

        # Decompose components for clean Type 1 (.pfa) export
        DecomposeComponentsFilter()(font)
        font.info.postscriptFontName = f"Baskervville-{style}-{export_name}"
        export_ufo_path = ufo_out_dir / f"{export_name}.ufo"
        font.save(export_ufo_path, overwrite=True)
        print(f"  Wrote decomposed UFO: {export_ufo_path}")

        pfa_path = pfa_out_dir / f"{export_name}.pfa"
        if tx_bin:
            cmd = [tx_bin, "-t1", str(export_ufo_path), str(pfa_path)]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode != 0:
                raise RuntimeError(f"tx failed for {export_name}:\n{res.stderr}\n{res.stdout}")
            print(f"  Wrote PFA: {pfa_path} ({pfa_path.stat().st_size:,} bytes)")
        else:
            print(f"  [SKIP PFA] `tx` not found. Run manually in AFDKO env:")
            print(f'    tx -t1 "{export_ufo_path}" "{pfa_path}"')

    # Merge into build/export/glyphs.json
    glyphs_json_path = EXPORT_DIR / "glyphs.json"
    all_meta = json.loads(glyphs_json_path.read_text(encoding="utf-8")) if glyphs_json_path.is_file() else {}
    all_meta[style] = glyphs_meta
    glyphs_json_path.write_text(json.dumps(all_meta, indent=4, ensure_ascii=False), encoding="utf-8")
    print(f"\n[{style}] Updated {glyphs_json_path} ({len(glyphs_meta)} glyphs)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Export merge-ready PFA, FEA, and glyphs.json from Baskervville masters.")
    parser.add_argument("--style", choices=["Roman", "Italic", "all"], default="Roman")
    parser.add_argument("--tx", default=None, help="Path to AFDKO tx executable (auto-detected if omitted).")
    parser.add_argument("--skip-pfa", action="store_true", help="Skip running tx -t1 (export UFO, FEA, and glyphs.json only).")
    parser.add_argument("--keep-oldstyle-default", action="store_true", help="Do NOT swap .lf lining figures to default.")
    parser.add_argument("--skip-extra-spaces", action="store_true", help="Do NOT add thinspace/hairspace glyphs.")
    args = parser.parse_args()

    tx_bin = None if args.skip_pfa else find_tx(args.tx)
    print(f"Using tx: {tx_bin or '(skipped / not found)'}")

    styles = ["Roman", "Italic"] if args.style == "all" else [args.style]
    for style in styles:
        export_style(
            style,
            tx_bin,
            keep_oldstyle_default=args.keep_oldstyle_default,
            skip_extra_spaces=args.skip_extra_spaces,
        )


if __name__ == "__main__":
    main()
