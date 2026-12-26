#!/usr/bin/env python3
"""
Step 1: Convert ANRT-Baskervville .glyphs source(s) to master UFOs + designspace.

Usage:
    .venv/Scripts/python.exe pipeline/01_convert_glyphs_to_ufo.py
    .venv/Scripts/python.exe pipeline/01_convert_glyphs_to_ufo.py --style Roman
    .venv/Scripts/python.exe pipeline/01_convert_glyphs_to_ufo.py --style Italic
"""

from __future__ import annotations

import argparse
from pathlib import Path
import glyphsLib


ROOT = Path(__file__).resolve().parent.parent
SOURCES_DIR = ROOT / "sources"
BUILD_DIR = ROOT / "build" / "master_ufo"

STYLE_FILES = {
    "Roman": "Baskervville.glyphs",
    "Italic": "Baskervville-Italic.glyphs",
}


def convert_style(style: str) -> Path:
    glyphs_path = SOURCES_DIR / STYLE_FILES[style]
    if not glyphs_path.is_file():
        raise FileNotFoundError(f"Source file not found: {glyphs_path}")

    out_dir = BUILD_DIR / style
    out_dir.mkdir(parents=True, exist_ok=True)
    ds_path = out_dir / f"Baskervville-{style}.designspace"

    print(f"[{style}] Converting {glyphs_path.name} -> {out_dir}")
    glyphsLib.build_masters(
        str(glyphs_path),
        str(out_dir),
        designspace_path=str(ds_path),
        propagate_anchors=True,
    )

    ufos = sorted(p.name for p in out_dir.glob("*.ufo"))
    print(f"[{style}] Generated designspace: {ds_path.name}")
    print(f"[{style}] Generated master UFOs: {', '.join(ufos)}")
    return ds_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Convert Baskervville .glyphs to master UFOs.")
    parser.add_argument(
        "--style",
        choices=["Roman", "Italic", "all"],
        default="Roman",
        help="Which style to convert (default: Roman).",
    )
    args = parser.parse_args()

    styles = ["Roman", "Italic"] if args.style == "all" else [args.style]
    for style in styles:
        convert_style(style)


if __name__ == "__main__":
    main()
