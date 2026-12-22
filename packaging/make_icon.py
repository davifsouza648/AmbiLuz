"""Gera o AmbiLuz.icns: uma lâmpada com um halo colorido, como a luz atrás de uma TV.

uso: python packaging/make_icon.py SAIDA.icns   (macOS)
     python packaging/make_icon.py SAIDA.png    (Linux: 256 px, sem a margem do macOS)
"""
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

S = 1024


def rounded_mask(size, radius):
    m = Image.new("L", (size, size), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=255)
    return m


def icon() -> Image.Image:
    pad = 100  # margem padrão dos ícones do macOS
    inner = S - 2 * pad
    yy, xx = np.mgrid[0:inner, 0:inner] / inner
    # fundo: azul-noite com leve gradiente
    top, bottom = np.array([28, 30, 52]), np.array([10, 11, 22])
    bg = (top * (1 - yy[..., None]) + bottom * yy[..., None]).astype(np.uint8)
    base = Image.fromarray(bg, "RGB").convert("RGBA")

    # halo: gradiente cônico de matizes, borrado, em volta da lâmpada
    cx, cy = 0.5, 0.45
    ang = (np.degrees(np.arctan2(yy - cy, xx - cx)) + 360) % 360
    r = np.hypot(xx - cx, yy - cy)
    # HSV->RGB vetorizado (s=0.85, v=1)
    h6 = ang / 60

    def channel(n):
        k = (n + h6) % 6
        return 1 - 0.85 * np.clip(np.minimum(k, 4 - k), 0, 1)
    rgb = np.stack([channel(5), channel(3), channel(1)], axis=-1) * 255
    ring = np.clip(1 - np.abs(r - 0.30) / 0.17, 0, 1) ** 1.6
    halo = np.dstack([rgb, ring * 255]).astype(np.uint8)
    halo_img = Image.fromarray(halo, "RGBA").filter(ImageFilter.GaussianBlur(inner * 0.035))
    base = Image.alpha_composite(base, halo_img)

    d = ImageDraw.Draw(base)
    # lâmpada: bulbo + gargalo + rosca
    bx, by, br = inner * cx, inner * cy, inner * 0.17
    glow = Image.new("RGBA", base.size, (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([bx - br * 1.35, by - br * 1.35, bx + br * 1.35, by + br * 1.35],
                                 fill=(255, 244, 220, 150))
    base = Image.alpha_composite(base, glow.filter(ImageFilter.GaussianBlur(inner * 0.03)))
    d = ImageDraw.Draw(base)
    d.ellipse([bx - br, by - br, bx + br, by + br], fill=(255, 250, 238, 255))
    neck_top, neck_w = by + br * 0.72, br * 0.62
    d.polygon([(bx - br * 0.80, by + br * 0.55), (bx + br * 0.80, by + br * 0.55),
               (bx + neck_w, neck_top + br * 0.35), (bx - neck_w, neck_top + br * 0.35)], fill=(255, 250, 238, 255))
    y = neck_top + br * 0.42
    for i in range(3):
        w = neck_w * (1 - i * 0.08)
        d.rounded_rectangle([bx - w, y, bx + w, y + br * 0.2], radius=br * 0.1, fill=(150, 156, 178, 255))
        y += br * 0.27
    d.rounded_rectangle([bx - neck_w * 0.45, y, bx + neck_w * 0.45, y + br * 0.18], radius=br * 0.09,
                        fill=(110, 115, 135, 255))

    out = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    base.putalpha(rounded_mask(inner, int(inner * 0.225)))
    out.paste(base, (pad, pad), base)
    return out


def main(dest: str):
    img = icon()
    if dest.endswith(".png"):
        img.crop((100, 100, S - 100, S - 100)).resize((256, 256), Image.LANCZOS).save(dest, optimize=True)
        return
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / "AmbiLuz.iconset"
        iconset.mkdir()
        for size in (16, 32, 128, 256, 512):
            img.resize((size, size), Image.LANCZOS).save(iconset / f"icon_{size}x{size}.png")
            img.resize((size * 2, size * 2), Image.LANCZOS).save(iconset / f"icon_{size}x{size}@2x.png")
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", dest], check=True)
    img.save(Path(dest).with_suffix(".png"))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "AmbiLuz.icns")
