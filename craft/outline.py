"""Convert a single line of unshaped horizontal glyphs into an SVG path."""

import argparse
from pathlib import Path

from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont


def outline(font, text, spacing):
    glyphs = font.getGlyphSet()
    cmap = font.getBestCmap() or {}
    path = SVGPathPen(glyphs)
    bounds = BoundsPen(glyphs)
    x = 0
    for char in text:
        if ord(char) not in cmap:
            raise ValueError(f"Missing glyph U+{ord(char):04X}")
        glyph = glyphs[cmap[ord(char)]]
        transform = (1, 0, 0, -1, x, 0)
        for pen in (bounds, path):
            glyph.draw(TransformPen(pen, transform))
        x += glyph.width + spacing
    if not bounds.bounds:
        raise ValueError("No visible outlines")
    x0, y0, x1, y1 = bounds.bounds
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x0} {y0} {x1-x0} {y1-y0}">'
            f'<path fill="currentColor" d="{path.getCommands()}"/></svg>\n')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("font", type=Path, help="An OTF or TTF file")
    p.add_argument("text")
    p.add_argument("--spacing", type=int, default=0, help="Extra tracking in font units")
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    with TTFont(args.font) as font:
        svg = outline(font, args.text, args.spacing)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as f:
        f.write(svg)


if __name__ == "__main__":
    main()
