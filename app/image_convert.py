"""Image conversion and text watermark rendering with Pillow."""

from __future__ import annotations

import os
from typing import Optional

from PIL import Image, ImageDraw, ImageFont, ImageOps

_FONT_CANDIDATES = (
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
    r"C:\Windows\Fonts\arial.ttf",
)


def _load_font(size: int) -> ImageFont.ImageFont:
    size = max(8, int(size))
    for path in _FONT_CANDIDATES:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _hex_to_rgb(color: str) -> tuple[int, int, int]:
    value = (color or "#FFFFFF").strip().lstrip("#")
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    if len(value) != 6:
        return (255, 255, 255)
    try:
        return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))
    except ValueError:
        return (255, 255, 255)


def render_text_watermark(
    text: str,
    font_size: int,
    color: str,
    opacity: float,
    out_path: str,
) -> None:
    """Render the text watermark as a transparent RGBA PNG."""
    text = text or ""
    font = _load_font(font_size)
    temp = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    draw = ImageDraw.Draw(temp)
    bbox = draw.textbbox((0, 0), text, font=font)
    width = max(1, bbox[2] - bbox[0])
    height = max(1, bbox[3] - bbox[1])
    pad = max(6, int(font_size * 0.25))
    img = Image.new("RGBA", (width + pad * 2, height + pad * 2), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    r, g, b = _hex_to_rgb(color)
    alpha = int(max(0.05, min(1.0, float(opacity or 0.7))) * 255)
    draw.text((pad - bbox[0], pad - bbox[1]), text, font=font, fill=(r, g, b, alpha))
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    img.save(out_path, "PNG")


def convert_image(
    src: str,
    dst: str,
    fmt_key: str,
    quality: int = 85,
    resize: Optional[tuple[int, int]] = None,
    keep_aspect: bool = True,
    rotate: int = 0,
    flip_h: bool = False,
    flip_v: bool = False,
    crop: Optional[tuple[int, int, int, int]] = None,
) -> None:
    """Convert an image file to jpg/png/webp/bmp/tiff/ico using Pillow (with optional transforms)."""
    os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
    fmt_key = (fmt_key or "").lower()
    if fmt_key == "img_gif":
        fmt_key = "gif"
    quality = max(1, min(100, int(quality or 85)))

    with Image.open(src) as opened:
        img = ImageOps.exif_transpose(opened)
        try:
            if crop:
                cw, ch, cx, cy = (int(v) for v in crop)
                if cw > 0 and ch > 0:
                    cx = max(0, cx)
                    cy = max(0, cy)
                    box = (cx, cy, min(img.width, cx + cw), min(img.height, cy + ch))
                    if box[2] > box[0] and box[3] > box[1]:
                        img = img.crop(box)
            if resize and resize[0] > 0 and resize[1] > 0:
                tw, th = int(resize[0]), int(resize[1])
                if keep_aspect:
                    scale = min(tw / max(1, img.width), th / max(1, img.height))
                    nw = max(1, int(round(img.width * scale)))
                    nh = max(1, int(round(img.height * scale)))
                    img = img.resize((nw, nh), Image.Resampling.LANCZOS)
                else:
                    img = img.resize((tw, th), Image.Resampling.LANCZOS)
            rot = int(rotate or 0) % 360
            if rot == 90:
                img = img.transpose(Image.Transpose.ROTATE_270)
            elif rot == 180:
                img = img.transpose(Image.Transpose.ROTATE_180)
            elif rot == 270:
                img = img.transpose(Image.Transpose.ROTATE_90)
            if flip_h:
                img = img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            if flip_v:
                img = img.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
            if fmt_key == "jpg":
                if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                    background = Image.new("RGB", img.size, (255, 255, 255))
                    rgba = img.convert("RGBA")
                    background.paste(rgba, mask=rgba.split()[-1])
                    img = background
                elif img.mode != "RGB":
                    img = img.convert("RGB")
                img.save(dst, format="JPEG", quality=quality, optimize=True)
            elif fmt_key == "png":
                if img.mode not in ("RGB", "RGBA", "L", "LA", "P"):
                    img = img.convert("RGBA")
                img.save(dst, format="PNG", optimize=True)
            elif fmt_key == "webp":
                if img.mode not in ("RGB", "RGBA"):
                    img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
                img.save(dst, format="WEBP", quality=quality, method=4)
            elif fmt_key == "bmp":
                if img.mode not in ("RGB", "RGBA"):
                    img = img.convert("RGB")
                img.save(dst, format="BMP")
            elif fmt_key == "tiff":
                if img.mode not in ("RGB", "RGBA", "L"):
                    img = img.convert("RGB")
                img.save(dst, format="TIFF", compression="tiff_lzw")
            elif fmt_key == "ico":
                if img.mode != "RGBA":
                    img = img.convert("RGBA")
                side = 256
                square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
                copy = img.copy()
                copy.thumbnail((side, side), Image.Resampling.LANCZOS)
                offset = ((side - copy.width) // 2, (side - copy.height) // 2)
                square.paste(copy, offset, copy if copy.mode == "RGBA" else None)
                square.save(
                    dst,
                    format="ICO",
                    sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
                )
            elif fmt_key == "gif":
                if img.mode not in ("P", "L", "RGB"):
                    img = img.convert("RGB")
                img.save(dst, format="GIF")
            elif fmt_key == "tga":
                if img.mode not in ("RGB", "RGBA", "L", "LA", "P"):
                    img = img.convert("RGBA")
                img.save(dst, format="TGA")
            elif fmt_key == "ppm":
                target_img = img if img.mode in ("RGB", "L") else img.convert("RGB")
                target_img.save(dst, format="PPM")
            elif fmt_key == "pgm":
                target_img = img if img.mode == "L" else img.convert("L")
                target_img.save(dst, format="PPM")
            elif fmt_key == "pbm":
                target_img = img if img.mode == "1" else img.convert("1")
                target_img.save(dst, format="PPM")
            elif fmt_key == "pcx":
                target_img = img if img.mode in ("RGB", "L") else img.convert("RGB")
                target_img.save(dst, format="PCX")
            elif fmt_key == "icns":
                if img.mode != "RGBA":
                    img = img.convert("RGBA")
                side = 256
                square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
                copy = img.copy()
                copy.thumbnail((side, side), Image.Resampling.LANCZOS)
                offset = ((side - copy.width) // 2, (side - copy.height) // 2)
                square.paste(copy, offset, copy)
                square.save(dst, format="ICNS")
            elif fmt_key == "pdf":
                if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                    background = Image.new("RGB", img.size, (255, 255, 255))
                    rgba = img.convert("RGBA")
                    background.paste(rgba, mask=rgba.split()[-1])
                    target_img = background
                elif img.mode not in ("RGB", "L"):
                    target_img = img.convert("RGB")
                else:
                    target_img = img
                target_img.save(dst, format="PDF", resolution=150.0)
            elif fmt_key == "dds":
                if img.mode not in ("RGB", "RGBA", "L"):
                    img = img.convert("RGBA")
                img.save(dst, format="DDS")
            else:
                raise ValueError(f"不支持的图片格式: {fmt_key}")
        finally:
            img.close()
