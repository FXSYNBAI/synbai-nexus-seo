"""Create the PNG assets required by the existing Microsoft Store identity."""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageOps


def build_square(logo: Image.Image, side: int) -> Image.Image:
    canvas = Image.new("RGBA", (side, side), (10, 15, 13, 255))
    margin = max(2, round(side * 0.14))
    mark = ImageOps.contain(logo, (side - margin * 2, side - margin * 2), Image.Resampling.LANCZOS)
    canvas.alpha_composite(mark, ((side - mark.width) // 2, (side - mark.height) // 2))
    return canvas.convert("RGB")


def main(source: Path, output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    with Image.open(source) as image:
        logo = image.convert("RGBA")
    alpha = logo.getchannel("A")
    bounds = alpha.getbbox()
    if bounds:
        logo = logo.crop(bounds)
    for name, side in (
        ("StoreLogo.png", 50),
        ("Square44x44Logo.png", 44),
        ("Square150x150Logo.png", 150),
    ):
        build_square(logo, side).save(output / name, format="PNG", optimize=True)

    wide = Image.new("RGBA", (310, 150), (10, 15, 13, 255))
    mark = ImageOps.contain(logo, (122, 122), Image.Resampling.LANCZOS)
    wide.alpha_composite(mark, (14, (150 - mark.height) // 2))
    wide.convert("RGB").save(output / "Wide310x150Logo.png", format="PNG", optimize=True)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: make_assets.py <logo.webp> <assets-output-dir>")
    main(Path(sys.argv[1]), Path(sys.argv[2]))
