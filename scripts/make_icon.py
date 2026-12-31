"""Dessine l'icône de l'application (build/Braise.icns)."""

import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

out = Path(__file__).resolve().parent.parent / "build"
folder = out / "Braise.iconset"
folder.mkdir(parents=True, exist_ok=True)
S = 1024
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
g = ImageDraw.Draw(img)
g.rounded_rectangle((100, 100, 924, 924), 186, fill="#221E1C")
# seize pas ; les allumés montent comme une flamme
lit = {(0, 3): 1, (1, 3): 1, (2, 3): 1, (3, 3): 1, (1, 2): 0.85, (2, 2): 0.85, (3, 2): 0.6, (1, 1): 0.6, (2, 0): 0.45}
for x in range(4):
    for y in range(4):
        t = lit.get((x, y), 0)
        a, b = (0x3F, 0x38, 0x34), (0xFF, 0x7B, 0x3A)
        color = tuple(round(p + (q - p) * t) for p, q in zip(a, b, strict=True))
        px, py = 206 + x * 158, 206 + y * 158
        g.rounded_rectangle((px, py, px + 138, py + 138), 30, fill=color)
for n in (16, 32, 128, 256, 512):
    img.resize((n, n), Image.LANCZOS).save(folder / f"icon_{n}x{n}.png")
    img.resize((2 * n, 2 * n), Image.LANCZOS).save(folder / f"icon_{n}x{n}@2x.png")
img.save(out / "braise.ico", sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])  # pour Windows
subprocess.run(["iconutil", "-c", "icns", str(folder), "-o", str(out / "Braise.icns")], check=True)
