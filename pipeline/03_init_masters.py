#!/usr/bin/env python3
"""
Step 3: Initialize editable source-of-truth masters in ANRT-Baskervville/masters/<style>/
from the chosen extrapolated ExtraLight UFO and upstream Bold UFO, plus a .designspace
file ready to open in Fontra.

Refuses to overwrite existing masters unless --force is explicitly passed.

Usage:
    .venv/Scripts/python.exe pipeline/03_init_masters.py --style Roman --el-wght 67
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

import ufoLib2
from fontTools.designspaceLib import AxisDescriptor, DesignSpaceDocument, SourceDescriptor


ROOT = Path(__file__).resolve().parent.parent
MASTER_UFO_DIR = ROOT / "build" / "master_ufo"
EXTRAPOLATED_DIR = ROOT / "build" / "extrapolated"
MASTERS_DIR = ROOT / "masters"


def init_masters(style: str, el_wght: int, force: bool = False) -> None:
    target_dir = MASTERS_DIR / style
    el_src = EXTRAPOLATED_DIR / style / f"Baskervville-EL_w{el_wght}.ufo"
    reg_filename = "Baskervville-Regular.ufo" if style == "Roman" else "Baskervville-Italic.ufo"
    bold_filename = "Baskervville-Bold.ufo" if style == "Roman" else "Baskervville-BoldItalic.ufo"
    reg_src = MASTER_UFO_DIR / style / reg_filename
    bold_src = MASTER_UFO_DIR / style / bold_filename

    if not el_src.is_dir():
        raise FileNotFoundError(
            f"Extrapolated UFO not found: {el_src}\n"
            f"Run 02_extrapolate_and_qc.py --style {style} --weights {el_wght} first."
        )
    if not reg_src.is_dir() or not bold_src.is_dir():
        raise FileNotFoundError(
            f"Upstream master UFOs not found in {MASTER_UFO_DIR / style}\n"
            f"Run 01_convert_glyphs_to_ufo.py --style {style} first."
        )

    el_dst_name = "Baskervville-ExtraLight.ufo" if style == "Roman" else "Baskervville-ExtraLightItalic.ufo"
    reg_dst_name = reg_filename
    bold_dst_name = bold_filename
    el_dst = target_dir / el_dst_name
    reg_dst = target_dir / reg_dst_name
    bold_dst = target_dir / bold_dst_name
    ds_dst = target_dir / f"Baskervville-{style}.designspace"

    if (el_dst.exists() or reg_dst.exists() or bold_dst.exists()) and not force:
        raise FileExistsError(
            f"Masters already exist in {target_dir}. "
            f"To protect your manual edits, refusing to overwrite without --force."
        )

    target_dir.mkdir(parents=True, exist_ok=True)
    for dst in (el_dst, reg_dst, bold_dst):
        if dst.exists():
            shutil.rmtree(dst)

    # Copy UFOs and normalize style/PostScript names
    el_ufo = ufoLib2.Font.open(el_src)
    el_style = "ExtraLight" if style == "Roman" else "ExtraLight Italic"
    el_ps = "Baskervville-ExtraLight" if style == "Roman" else "Baskervville-ExtraLightItalic"
    el_ufo.info.styleName = el_style
    el_ufo.info.postscriptFontName = el_ps
    el_ufo.info.openTypeOS2WeightClass = 200
    el_ufo.save(el_dst, overwrite=True)

    reg_ufo = ufoLib2.Font.open(reg_src)
    reg_style = "Regular" if style == "Roman" else "Italic"
    reg_ps = "Baskervville-Regular" if style == "Roman" else "Baskervville-Italic"
    reg_ufo.info.styleName = reg_style
    reg_ufo.info.postscriptFontName = reg_ps
    reg_ufo.info.openTypeOS2WeightClass = 400
    reg_ufo.save(reg_dst, overwrite=True)

    bold_ufo = ufoLib2.Font.open(bold_src)
    bold_style = "Bold" if style == "Roman" else "Bold Italic"
    bold_ps = "Baskervville-Bold" if style == "Roman" else "Baskervville-BoldItalic"
    bold_ufo.info.styleName = bold_style
    bold_ufo.info.postscriptFontName = bold_ps
    bold_ufo.info.openTypeOS2WeightClass = 700
    bold_ufo.save(bold_dst, overwrite=True)

    # Create a 3-master designspace: ExtraLight (el_wght) -> Regular (85) -> Bold/Heavy (155)
    doc = DesignSpaceDocument()
    axis = AxisDescriptor(
        tag="wght",
        name="Weight",
        minimum=200,
        default=400,
        maximum=900,
        map=[
            (200, float(el_wght)),
            (400, 85.0),
            (900, 155.0),
        ],
    )
    doc.addAxis(axis)

    doc.addSource(
        SourceDescriptor(
            path=str(el_dst),
            filename=el_dst_name,
            name=f"Baskervville {el_style}",
            familyName="Baskervville",
            styleName=el_style,
            location={"Weight": float(el_wght)},
        )
    )
    doc.addSource(
        SourceDescriptor(
            path=str(reg_dst),
            filename=reg_dst_name,
            name=f"Baskervville {reg_style}",
            familyName="Baskervville",
            styleName=reg_style,
            location={"Weight": 85.0},
            copyLib=True,
            copyInfo=True,
            copyGroups=True,
            copyFeatures=True,
        )
    )
    doc.addSource(
        SourceDescriptor(
            path=str(bold_dst),
            filename=bold_dst_name,
            name=f"Baskervville {bold_style}",
            familyName="Baskervville",
            styleName=bold_style,
            location={"Weight": 155.0},
        )
    )
    doc.write(ds_dst)

    print(f"[{style}] Initialized editable masters in {target_dir}:")
    print(f"  - {el_dst_name} (from wght={el_wght})")
    print(f"  - {reg_dst_name} (upstream {reg_style}, wght=85)")
    print(f"  - {bold_dst_name} (upstream {bold_style}, wght=155)")
    print(f"  - {ds_dst.name}")
    print("\nTo edit in Fontra:")
    print(f'  fontra --launch filesystem "{target_dir}"')


def main() -> None:
    parser = argparse.ArgumentParser(description="Initialize editable Baskervville masters.")
    parser.add_argument("--style", choices=["Roman", "Italic"], default="Roman")
    parser.add_argument("--el-wght", type=int, default=67, help="Extrapolated wght to use for ExtraLight (default: 67).")
    parser.add_argument("--force", action="store_true", help="Overwrite existing masters (CAUTION: destroys manual edits).")
    args = parser.parse_args()
    init_masters(args.style, args.el_wght, force=args.force)


if __name__ == "__main__":
    main()
