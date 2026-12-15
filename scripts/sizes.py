"""GPT Image size mapping and GIF grids extracted from PPT Master 6.11.0.
Adapted from image_backends/backend_common.py and backend_openai.py.
Copyright (c) 2025-2026 Hugo He. MIT, see ../LICENSE.
"""
import math
from decimal import Decimal, InvalidOperation
from fractions import Fraction


def parse_aspect_ratio(value) -> Fraction:
    """Parse any positive `W:H` (integers or decimals, e.g. `7:2`, `1.85:1`) exactly."""
    text = str(value).strip()
    parts = text.split(":")
    if len(parts) != 2:
        raise ValueError(f"Invalid aspect ratio '{value}'. Expected W:H, e.g. 16:9 or 1.85:1.")
    try:
        width, height = (Fraction(Decimal(part.strip())) for part in parts)
    except (InvalidOperation, ValueError, OverflowError) as exc:
        raise ValueError(
            f"Invalid aspect ratio '{value}'. Expected W:H with positive numbers."
        ) from exc
    if width <= 0 or height <= 0:
        raise ValueError(f"Invalid aspect ratio '{value}'. Both sides must be positive.")
    return width / height

def bounded_ratio(value) -> float:
    """Return a W:H (string or Fraction) as a float clamped to 1e-6..1e6 for size math."""
    ratio = parse_aspect_ratio(value) if isinstance(value, str) else Fraction(value)
    return float(min(max(ratio, Fraction(1, 10**6)), Fraction(10**6)))

def match_aspect_ratio(value, choices) -> str | None:
    """Return the choice numerically equal to `value` (`32:18` matches `16:9`), else None."""
    target = parse_aspect_ratio(value)
    for choice in choices:
        if parse_aspect_ratio(choice) == target:
            return choice
    return None

def fit_size(
    ratio,
    *,
    pixels: int,
    step: int = 1,
    min_edge: int = 1,
    max_edge: int | None = None,
    min_pixels: int | None = None,
    max_pixels: int | None = None,
    max_ratio: float | None = None,
) -> tuple[int, int]:
    """
    Compute a legal `(width, height)` for any ratio under a model's size rules.

    The ratio is clamped to what `max_ratio` and the edge limits allow (orientation
    kept), the pixel budget is clamped into `[min_pixels, max_pixels]`, and both
    edges are rounded to `step`. Raises ValueError only when the rules themselves
    admit no size.
    """
    r = bounded_ratio(ratio)
    limit = max_ratio or math.inf
    lo_edge = math.ceil(min_edge / step) * step
    hi_edge = math.floor(max_edge / step) * step if max_edge else None
    if hi_edge:
        limit = min(limit, hi_edge / lo_edge)
    r = min(max(r, 1 / limit), limit)

    budget = pixels
    if min_pixels:
        budget = max(budget, min_pixels)
    if max_pixels:
        budget = min(budget, max_pixels)
    width, height = math.sqrt(budget * r), math.sqrt(budget / r)
    short, long_ = min(width, height), max(width, height)
    if short < lo_edge:
        long_, short = long_ * lo_edge / short, lo_edge
    if hi_edge and long_ > hi_edge:
        short, long_ = short * hi_edge / long_, hi_edge

    def snap(edge: float) -> int:
        snapped = max(lo_edge, round(edge / step) * step)
        return min(snapped, hi_edge) if hi_edge else snapped

    short, long_ = snap(short), snap(long_)
    while max_pixels and short * long_ > max_pixels and short > lo_edge:
        long_ -= step
        short = snap(long_ / r if r >= 1 else long_ * r)
    while min_pixels and short * long_ < min_pixels and (not hi_edge or long_ < hi_edge):
        long_ += step
        short = snap(long_ / r if r >= 1 else long_ * r)
    # Rounding can push a clamped ratio just past the limit; pull it back inside.
    while long_ / short > limit:
        widened = short + step
        if (not max_pixels or widened * long_ <= max_pixels) and (not hi_edge or widened <= hi_edge):
            short = widened
        else:
            long_ -= step

    width, height = (long_, short) if r >= 1 else (short, long_)
    area = width * height
    if (max_pixels and area > max_pixels) or (min_pixels and area < min_pixels) or long_ / short > limit:
        raise ValueError(
            f"No legal size for ratio {ratio} under the model's limits "
            f"(got {width}x{height}, pixels {min_pixels}-{max_pixels})."
        )
    return width, height


GPT_IMAGE_2_SIZES = {
    "512px": {
        "1:1": "1024x1024", "16:9": "1280x720", "9:16": "720x1280",
        "3:2": "1248x832", "2:3": "832x1248", "4:3": "1024x768",
        "3:4": "768x1024", "4:5": "896x1120", "5:4": "1120x896",
        "21:9": "1280x544",
    },
    "1K": {
        "1:1": "1024x1024", "16:9": "1280x720", "9:16": "720x1280",
        "3:2": "1248x832", "2:3": "832x1248", "4:3": "1024x768",
        "3:4": "768x1024", "4:5": "896x1120", "5:4": "1120x896",
        "21:9": "1280x544",
    },
    "2K": {
        "1:1": "2048x2048", "16:9": "2048x1152", "9:16": "1152x2048",
        "3:2": "2016x1344", "2:3": "1344x2016", "4:3": "1920x1440",
        "3:4": "1440x1920", "4:5": "1600x2000", "5:4": "2000x1600",
        "21:9": "2560x1088",
    },
    "4K": {
        "1:1": "2880x2880", "16:9": "3840x2160", "9:16": "2160x3840",
        "3:2": "3520x2352", "2:3": "2352x3520", "4:3": "3264x2448",
        "3:4": "2448x3264", "4:5": "2560x3200", "5:4": "3200x2560",
        "21:9": "3840x1648",
    },
}

IMAGE_SIZE_TO_QUALITY = {
    "512px": "low",
    "1K":    "medium",
    "2K":    "high",
    "4K":    "high",
}

DEFAULT_MODEL = "gpt-image-2.6-sunburst"

GPT_IMAGE_2_MIN_PIXELS = 655_360

GPT_IMAGE_2_MAX_PIXELS = 8_294_400

GPT_IMAGE_2_MAX_EDGE = 3840

GPT_IMAGE_2_MAX_RATIO = 3

def parse_size(size: str) -> tuple[int, int]:
    try:
        width_s, height_s = size.lower().split("x", 1)
        return int(width_s), int(height_s)
    except Exception as exc:
        raise ValueError(f"Invalid image size '{size}'. Expected WIDTHxHEIGHT.") from exc

def validate_size(size: str) -> None:
    width, height = parse_size(size)
    if min(width, height) <= 0:
        raise ValueError("Both pixel dimensions must be positive.")
    total_pixels = width * height
    long_edge = max(width, height)
    short_edge = min(width, height)

    errors = []
    if long_edge > GPT_IMAGE_2_MAX_EDGE:
        errors.append(f"max edge {long_edge}px exceeds {GPT_IMAGE_2_MAX_EDGE}px")
    if width % 16 != 0 or height % 16 != 0:
        errors.append("both edges must be multiples of 16px")
    if long_edge / short_edge > GPT_IMAGE_2_MAX_RATIO:
        errors.append("long:short edge ratio must not exceed 3:1")
    if not (GPT_IMAGE_2_MIN_PIXELS <= total_pixels <= GPT_IMAGE_2_MAX_PIXELS):
        errors.append(
            f"total pixels {total_pixels:,} must be between "
            f"{GPT_IMAGE_2_MIN_PIXELS:,} and {GPT_IMAGE_2_MAX_PIXELS:,}"
        )
    if errors:
        raise ValueError(f"Invalid gpt-image-2 size '{size}': {', '.join(errors)}")

def select_size(
    aspect_ratio: str,
    image_size: str,
    gif_frames: int | None = None,
) -> str:
    """Map a requested ratio and resolution to a still or GIF frame size."""
    if gif_frames is not None:
        if gif_frames <= 8:
            grids = ((2, 4), (4, 2))
        elif gif_frames == 9:
            grids = ((3, 3),)
        elif gif_frames <= 12:
            grids = ((3, 4), (4, 3), (4, 4))
        else:
            grids = ((4, 4),)
        ratio = float(min(max(parse_aspect_ratio(aspect_ratio), 1 / GPT_IMAGE_2_MAX_RATIO),
                          GPT_IMAGE_2_MAX_RATIO))
        sizes = []
        for columns, rows in grids:
            max_width = GPT_IMAGE_2_MAX_EDGE // columns
            max_height = GPT_IMAGE_2_MAX_EDGE // rows
            # Translate the per-axis caps into fit_size's single long-edge cap.
            max_edge = (min(max_width, max_height * ratio) if ratio >= 1
                        else min(max_height, max_width / ratio))
            pixels = GPT_IMAGE_2_MAX_PIXELS // (columns * rows)
            sizes.append(fit_size(
                aspect_ratio,
                pixels=pixels,
                step=16,
                max_edge=int(max_edge),
                max_pixels=pixels,
                max_ratio=GPT_IMAGE_2_MAX_RATIO,
            ))
        width, height = max(sizes, key=lambda size: size[0] * size[1])
        return f"{width}x{height}"
    sizes = GPT_IMAGE_2_SIZES[image_size]
    listed = match_aspect_ratio(aspect_ratio, sizes)
    if listed:
        size = sizes[listed]
    else:
        square_w, square_h = parse_size(sizes["1:1"])
        width, height = fit_size(
            aspect_ratio,
            pixels=square_w * square_h,
            step=16,
            max_edge=GPT_IMAGE_2_MAX_EDGE,
            min_pixels=GPT_IMAGE_2_MIN_PIXELS,
            max_pixels=GPT_IMAGE_2_MAX_PIXELS,
            max_ratio=GPT_IMAGE_2_MAX_RATIO,
        )
        size = f"{width}x{height}"
    validate_size(size)
    return size
