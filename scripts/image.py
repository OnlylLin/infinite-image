"""Standalone image generation and editing with the configured PPT Master image channel."""
import argparse
import io
import json
import sys
from datetime import datetime
from pathlib import Path

import requests
from PIL import Image

from artwork import FORMATS, prepare, verify
from provider import config, decode, make_params, submit
from sizes import DEFAULT_MODEL

EXT = {"jpg": "jpeg", **{f: f for f in FORMATS}}


def emit(**record):
    print(json.dumps(record, ensure_ascii=False), flush=True)


def options():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("prompt", nargs="?")
    p.add_argument("--prompt-file", type=Path, help="UTF-8 text file")
    p.add_argument("--out", "-o", type=Path, help="Output file, format inferred from extension")
    p.add_argument("--reference-image", "--ref", action="append", default=[], help="Repeat in order")
    p.add_argument("--compact-refs", action="store_true", help="Upload smaller JPEG/WebP references")
    edit = p.add_mutually_exclusive_group()
    edit.add_argument("--region", help="x,y,width,height in reference pixels")
    edit.add_argument("--mask", help="White or transparent pixels mark the area to change")
    edit.add_argument("--expand", help="Add left,top,right,bottom pixels")
    p.add_argument("--view", help="Desired camera angle relative to reference 1")
    size = p.add_mutually_exclusive_group()
    size.add_argument("--aspect-ratio", "--aspect_ratio", "--ratio", help="W:H, defaults to source or 1:1")
    size.add_argument("--size", type=str.lower, help="WIDTHxHEIGHT or auto")
    p.add_argument("--image-size", "--image_size", type=str.upper, choices=["512PX", "1K", "2K", "4K"])
    p.add_argument("--quality", choices=["auto", "omit", "low", "medium", "high", "xhigh", "max"])
    p.add_argument("--model")
    p.add_argument("--count", type=int, default=1)
    p.add_argument("--background", choices=["auto", "opaque", "transparent"])
    p.add_argument("--format", choices=list(EXT))
    p.add_argument("--compression", type=int)
    p.add_argument("--gif-frames", type=int)
    p.add_argument("--gif-frame-ms", type=int)
    return p


def jobs(args):
    if not args.manifest:
        if args.resume:
            raise ValueError("--resume is only for --manifest.")
        return [args]
    defaults = vars(options().parse_args([]))
    if any(v != defaults[k] for k, v in vars(args).items()
           if k not in {"check", "manifest", "resume", "dry_run", "max_images"}):
        raise ValueError("Specify all image options inside the manifest.")
    root = args.manifest.resolve().parent
    content = json.loads(args.manifest.read_text(encoding="utf-8-sig"))
    items = content.get("items") if isinstance(content, dict) else None
    if not isinstance(items, list) or not items:
        raise ValueError("Expected a JSON object with nonempty items.")
    result = []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("prompt"), str):
            raise ValueError("Every item needs a prompt.")
        item = item.copy()
        prompt = item.pop("prompt")
        filename = item.pop("filename", None)
        if not isinstance(filename, str) or not filename:
            raise ValueError("Every item needs a filename.")
        argv = ["--out", str(root / filename)]
        for key, value in item.items():
            if key in {"reference_image", "reference_images"}:
                paths = value if isinstance(value, list) else [value]
                if not paths or not all(isinstance(p, str) and p for p in paths):
                    raise ValueError("No references supplied for edit.")
                for path in paths:
                    argv.extend(["--ref", str(root / path)])
            elif key == "compact_refs" and isinstance(value, bool):
                if value:
                    argv.append("--compact-refs")
            elif key in {"mask", "expand", "region", "view", "aspect_ratio", "size", "image_size",
                         "quality", "model", "count", "background", "format", "compression",
                         "gif_frames", "gif_frame_ms"}:
                if key == "mask":
                    if not isinstance(value, str) or not value:
                        raise ValueError("Mask must be an image path.")
                    value = root / value
                argv.append(f"--{key.replace('_', '-')}={value}")
            else:
                raise ValueError(f"Unknown manifest option: {key}")
        result.append(options().parse_args([*argv, "--", prompt]))
    return result


def plan(job, env):
    job = argparse.Namespace(**vars(job))
    if job.prompt_file:
        if job.prompt is not None:
            raise ValueError("Choose either prompt or --prompt-file.")
        job.prompt = job.prompt_file.read_text(encoding="utf-8-sig")
    if not job.prompt or not job.prompt.strip():
        raise ValueError("A non-empty prompt is required.")
    job.tier_explicit = bool(job.image_size)
    job.image_size = "512px" if job.image_size == "512PX" else job.image_size or "1K"
    fmt = job.format or ("gif" if job.gif_frames else env.get("OPENAI_OUTPUT_FORMAT") or "png")
    if job.out and job.out.suffix:
        suffix = job.out.suffix[1:].lower()
        if suffix not in EXT or (job.format and EXT[job.format] != EXT[suffix]):
            raise ValueError("Use a filename extension matching the requested format.")
        fmt = EXT[suffix]
    if fmt not in EXT:
        raise ValueError("Unsupported output format.")
    fmt = EXT[fmt]
    if (job.mask or job.region or job.expand) and fmt != "png":
        raise ValueError("Use PNG for a pixel-preserving edit.")
    if job.out is None:
        job.out = Path("output/images") / datetime.now().strftime("image-%Y%m%d-%H%M%S-%f")
    if not job.out.suffix:
        job.out = job.out.with_suffix("." + fmt)
    target = job.out.expanduser().absolute()
    prompt, files, source, mask = prepare(job)
    params = make_params(job, prompt, source, env, fmt)
    targets = [target] if job.count == 1 else [
        target.with_name(f"{target.stem}-{i:02d}{target.suffix}") for i in range(1, job.count + 1)
    ]
    return params, files, source, mask, targets


def run(args):
    if args.dry_run and not args.check:
        # Preflight works in a clean or isolated workspace with no credentials.
        env, base = {}, None
    else:
        env, base, origin = config()
    if args.check:
        emit(status="configured", source=origin, model=env.get("OPENAI_MODEL") or DEFAULT_MODEL,
             network=False)
        return 0
    tasks = jobs(args)
    claimed = set()
    pending = []
    for job in tasks:
        params, files, source, mask, targets = plan(job, env)
        remaining = []
        for target in targets:
            if target.resolve() in claimed:
                raise ValueError(f"Duplicate output: {target}")
            claimed.add(target.resolve())
            if target.exists():
                if not args.resume:
                    raise ValueError(f"Output exists, choose a new filename: {target}")
                with Image.open(target) as old:
                    if old.format != FORMATS[params["output_format"]]:
                        raise ValueError(f"Unexpected existing format: {target}")
                    old.load()
                emit(status="skipped", path=str(target))
            else:
                remaining.append(target)
        if remaining:
            emit(status="preview" if args.dry_run else "planned",
                 endpoint="edits" if files else "generations", references=len(files),
                 **{k: v for k, v in params.items() if k not in {"prompt", "n"}},
                 n=len(remaining), paths=list(map(str, remaining)))
            pending.append((job, remaining))
        del files, source, mask
    total = sum(len(t) for _, t in pending)
    if args.max_images is not None and total > args.max_images:
        raise ValueError(f"Planned {total} images exceed --max-images {args.max_images}. Nothing sent.")
    if args.dry_run:
        emit(status="preview_total", requests=len(pending), images=total,
             config="built-in defaults and supplied options only")
        return 0
    warned = False
    for job, targets in pending:
        params, files, source, mask, _ = plan(job, env)
        for target in targets:
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                raise ValueError(f"Output already exists: {target}")
        params["n"] = len(targets)
        results = submit(base, env["OPENAI_API_KEY"], params, files)
        for target, item in zip(targets, results):
            raw = decode(item)
            try:
                content, info = verify(raw, params, source, mask)
            except ValueError:
                # Preserve a valid but incompatible result as a separate file.
                with Image.open(io.BytesIO(raw)) as returned:
                    returned.load()
                    ext = next((k for k, v in FORMATS.items() if v == returned.format), None)
                    if ext:
                        alt = target.with_name(f"{target.stem}-returned-{datetime.now():%H%M%S%f}.{ext}")
                        with alt.open("xb") as out:
                            out.write(raw)
                        emit(status="unexpected_format_or_size", path=str(alt),
                             width=returned.width, height=returned.height,
                             frames=getattr(returned, "n_frames", 1))
                raise
            with target.open("xb") as out:
                out.write(content)
            emit(status="saved", path=str(target), **info)
            warned |= bool(info["warnings"])
        if len(results) != len(targets):
            raise RuntimeError(f"Received {len(results)} images for {len(targets)} requested. "
                               "Kept available requested results. No automatic retry.")
    return 2 if warned else 0


def main():
    parser = options()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--manifest", type=Path, help="UTF-8 JSON with items array")
    mode.add_argument("--check", action="store_true", help="Check local configuration only")
    parser.add_argument("--resume", action="store_true", help="Skip existing readable batch outputs")
    parser.add_argument("--max-images", type=int, help="Abort before submission if this run exceeds the limit")
    parser.add_argument("--dry-run", action="store_true", help="Validate locally using built-in defaults, no config or network")
    try:
        return run(parser.parse_args())
    except requests.RequestException as exc:
        errors = []
        cause = exc
        while cause and len(errors) < 6:
            errors.append(type(cause).__name__)
            cause = cause.__cause__ or cause.__context__
        emit(status="error", error=errors, detail="Network error. No automatic retry.")
    except (ValueError, OSError, RuntimeError, Image.DecompressionBombError) as exc:
        emit(status="error", error=str(exc))
    return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
