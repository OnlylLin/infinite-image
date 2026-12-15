"""Prepare ordered references and pixel-preserving edits, then verify API results."""
import io
from pathlib import Path

from PIL import Image, ImageOps

FORMATS = {"png": "PNG", "jpeg": "JPEG", "webp": "WEBP", "gif": "GIF"}


def read_image(path):
    path = Path(path).expanduser()
    if not path.is_file():
        raise ValueError(f"Missing input image: {path}")
    with Image.open(path) as source:
        if getattr(source, "n_frames", 1) != 1:
            raise ValueError(f"Use a single still frame as input: {path}")
        return ImageOps.exif_transpose(source).convert("RGBA")


def encode(image, fmt="png"):
    result = io.BytesIO()
    if fmt == "jpeg":
        image = image.convert("RGB")
    image.save(result, FORMATS[fmt], **({"lossless": True, "exact": True} if fmt == "webp" else {}))
    return result.getvalue()


def rectangle(spec):
    values = [int(x) for x in spec.split(",")]
    if len(values) != 4 or min(values) < 0:
        raise ValueError("Expected four non-negative integers separated by commas.")
    return values


def local_edit(source, args):
    width, height = source.size
    if args.expand:
        left, top, right, bottom = rectangle(args.expand)
        size = width + left + right, height + top + bottom
        if size[0] * size[1] > 40_000_000 or size == source.size:
            raise ValueError("Invalid expansion or canvas exceeds 40 megapixels.")
        mask = Image.new("L", size, 255)
        mask.paste(0, (left, top, left + width, top + height))
        source = ImageOps.expand(source, (left, top, right, bottom), fill=(255, 255, 255, 255))
    elif args.region:
        x, y, w, h = rectangle(args.region)
        if not w or not h or x + w > width or y + h > height:
            raise ValueError("Region must be inside the first image, specified as x,y,width,height.")
        mask = Image.new("L", source.size)
        mask.paste(255, (x, y, x + w, y + h))
    else:
        supplied = read_image(args.mask)
        if supplied.size != source.size:
            raise ValueError("Mask dimensions must match the first reference.")
        alpha = supplied.getchannel("A")
        mask = ImageOps.invert(alpha) if alpha.getextrema()[0] < 255 else supplied.convert("L")
    if not mask.getbbox():
        raise ValueError("Empty edit mask. Use white or transparent for the area to change.")
    return source, mask


def prepare(args):
    refs = [read_image(p) for p in args.reference_image]
    source = refs[0] if refs else None
    prompt = args.prompt.strip()
    mask = None
    if args.view:
        if not refs:
            raise ValueError("--view requires a reference image.")
        prompt += f"\n将相机移至{args.view}，保持主体的身份、形状、材质、色彩与场景一致，按新视点重建透视和遮挡关系。"
    if args.mask or args.region or args.expand:
        if not refs:
            raise ValueError("A local edit requires the source image first.")
        if args.gif_frames or args.view or args.size or args.aspect_ratio:
            raise ValueError("Local edits keep canvas dimensions. Omit GIF, view, size and ratio.")
        source, mask = local_edit(source, args)
        refs[0] = source
        blue = Image.new("RGBA", source.size, (0, 100, 255, 0))
        blue.putalpha(mask.point(lambda x: int(x * 0.5)))
        refs.append(Image.alpha_composite(source, blue))
        goal = ("向外自然延展原图，衔接边缘光线和透视。以原图边界为准，"
                "新增物件须完整落在新增画幅内且与接缝有足够间隔，"
                "接缝两侧只延续相同的背景纹理，不能有物件跨越接缝。") if args.expand else ""
        prompt = (
            f"图1为底图，图{len(refs)}用蓝色标明可编辑区域。仅在标注范围内作画，"
            "保持画布、未标注区域和构图不变。请交付去除蓝色标记的完整图像。"
            f"{goal}\n{prompt}"
        )
    # Re-encoding also normalizes orientation and omits EXIF, including GPS and thumbnails.
    files = []
    for i, im in enumerate(refs, 1):
        if args.compact_refs:
            im = im.copy()
            im.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            if im.getchannel("A").getextrema()[0] == 255:
                im.convert("RGB").save(buf, "JPEG", quality=93, subsampling=0)
                files.append(("image[]", (f"ref{i}.jpg", buf.getvalue(), "image/jpeg")))
            else:
                im.save(buf, "WEBP", quality=93, method=4)
                files.append(("image[]", (f"ref{i}.webp", buf.getvalue(), "image/webp")))
        else:
            files.append(("image[]", (f"ref{i}.png", encode(im), "image/png")))
    return prompt, files, source, mask


def retime_gif(data, duration, expected):
    """Patch only GIF graphic control delays, keeping frame pixels and palettes intact."""
    output = bytearray(data)
    delay = (duration // 10).to_bytes(2, "little")

    def table_length(packed):
        return 3 * (2 << (packed & 7)) if packed & 128 else 0

    pos = 13 + table_length(output[10])
    changed = 0
    try:
        while pos < len(output):
            kind = output[pos]
            if kind == 0x3B:
                break
            if kind == 0x21:
                if output[pos + 1] == 0xF9 and output[pos + 2] == 4:
                    output[pos + 4:pos + 6] = delay
                    changed += 1
                pos += 2
            elif kind == 0x2C:
                pos += 10 + table_length(output[pos + 9]) + 1
            else:
                return data
            while output[pos]:
                pos += 1 + output[pos]
            pos += 1
    except IndexError:
        return data
    return bytes(output) if changed == expected else data


def verify(data, params, source, mask):
    """Return bytes ready for disk, properties and any discrepancies with the request."""
    warnings = []
    details = {}
    fmt = params["output_format"]
    with Image.open(io.BytesIO(data)) as im:
        width, height = im.size
        actual = im.format
        im.load()
        if fmt == "gif":
            if actual != "GIF":
                raise ValueError("Expected animated GIF but received a different format.")
            frames = im.n_frames
            durations = []
            for i in range(frames):
                im.seek(i)
                im.load()
                durations.append(im.info.get("duration"))
            if frames != params["frame_count"]:
                warnings.append(f"GIF returned {frames} frames, requested {params['frame_count']}.")
            duration = params.get("frame_duration_ms")
            if duration and any(d != duration for d in durations):
                edited = retime_gif(data, duration, frames)
                with Image.open(io.BytesIO(edited)) as check:
                    updated = []
                    for i in range(check.n_frames):
                        check.seek(i)
                        updated.append(check.info.get("duration"))
                if updated == [duration] * frames:
                    details["retimed_locally"] = True
                    data, durations = edited, updated
                else:
                    warnings.append("GIF frame duration differs from the request.")
            details["frame_ms"] = durations
            image = im.convert("RGBA")
        else:
            if getattr(im, "n_frames", 1) > 1:
                raise ValueError("Unexpected animated image.")
            image = im.convert("RGBA")
            frames = 1
            if mask is not None:
                if abs(width * source.height / (height * source.width) - 1) > 0.04:
                    raise ValueError("Returned aspect ratio cannot be aligned with the local edit.")
                fitted = image.resize(source.size, Image.Resampling.LANCZOS)
                image = Image.composite(fitted, source, mask)
                data = encode(image, fmt)
            elif actual != FORMATS[fmt]:
                data = encode(image, fmt)
    if params.get("size") and f"{width}x{height}" != params["size"]:
        warnings.append(f"Provider returned {width}x{height}, requested {params['size']}.")
    alpha_min, alpha_max = image.getchannel("A").getextrema()
    if params.get("background") == "transparent" and alpha_min == 255:
        warnings.append("The result has no transparent pixels.")
    if not alpha_max and fmt != "gif":
        warnings.append("The entire result is transparent.")
    return data, dict(width=image.width, height=image.height, frames=frames,
                      transparent=alpha_min < 255, warnings=warnings, **details)
