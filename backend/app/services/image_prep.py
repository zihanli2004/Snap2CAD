"""Server-side image validation, EXIF orientation normalization, resizing, and optional foreground cleanup."""

from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from PIL import Image, ImageOps


@dataclass
class PreparedImage:
    index: int
    path: Path
    clean_path: Optional[Path]
    width: int
    height: int
    size_bytes: int


def prepare_uploaded_image(
    raw_bytes: bytes,
    output_dir: Path,
    index: int,
    *,
    max_edge: int = 1280,
    enable_foreground_cleanup: bool = False,
) -> PreparedImage:
    """
    Validate raw image bytes, apply EXIF auto-orientation, normalize to RGB,
    constrain longest edge to `max_edge`, and optionally generate a foreground-isolated PNG.
    """
    if not raw_bytes:
        raise ValueError(f"第 {index + 1} 张图片内容为空")

    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img = ImageOps.exif_transpose(img)
            if img.mode in ("RGBA", "LA", "P"):
                bg = Image.new("RGB", img.size, (245, 247, 250))
                rgba = img.convert("RGBA")
                bg.paste(rgba, mask=rgba.split()[-1])
                rgb = bg
            else:
                rgb = img.convert("RGB")
    except Exception as exc:
        raise ValueError(f"第 {index + 1} 张图片格式无效或已损坏: {exc}") from exc

    w, h = rgb.size
    if w < 32 or h < 32:
        raise ValueError(f"第 {index + 1} 张图片分辨率过低 ({w}×{h})")

    longest = max(w, h)
    if longest > max_edge:
        scale = max_edge / float(longest)
        new_size = (max(1, int(round(w * scale))), max(1, int(round(h * scale))))
        rgb = rgb.resize(new_size, Image.Resampling.LANCZOS)
        w, h = rgb.size

    output_dir.mkdir(parents=True, exist_ok=True)
    out_path = output_dir / f"input_{index}.jpg"
    rgb.save(out_path, format="JPEG", quality=88, optimize=True)

    clean_path: Optional[Path] = None
    if enable_foreground_cleanup and index == 0:
        clean_path = _try_foreground_cleanup(rgb, output_dir / f"input_{index}_clean.png")

    return PreparedImage(
        index=index,
        path=out_path,
        clean_path=clean_path,
        width=w,
        height=h,
        size_bytes=out_path.stat().st_size,
    )


def _try_foreground_cleanup(rgb: Image.Image, target_path: Path) -> Optional[Path]:
    """Optional background removal via `rembg`; never fails the pipeline if unavailable."""
    try:
        from rembg import remove  # type: ignore

        fg = remove(rgb)
        if isinstance(fg, Image.Image):
            bbox = fg.getbbox()
            if bbox:
                fg = fg.crop(bbox)
            white = Image.new("RGB", fg.size, (248, 250, 252))
            if fg.mode == "RGBA":
                white.paste(fg, mask=fg.split()[-1])
            else:
                white.paste(fg)
            white.save(target_path, format="PNG")
            return target_path
    except Exception:
        return None
    return None
