"""OpenAI-compatible image transport. No credential or URL in diagnostics."""
import base64
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import requests
from dotenv import dotenv_values

from sizes import DEFAULT_MODEL, IMAGE_SIZE_TO_QUALITY, parse_aspect_ratio, select_size, validate_size


def config():
    path = Path.home() / ".ppt-master" / ".env"
    # Keep the key and endpoint together. Never read the project .env or mix providers.
    if path.is_file():
        env = dotenv_values(path, encoding="utf-8-sig", interpolate=False)
        origin = str(path)
    else:
        env, origin = os.environ, "process"
    backend = (env.get("IMAGE_BACKEND") or "openai").lower()
    if backend not in {"openai", "openai-compatible", "openai_compatible"}:
        raise ValueError("This skill needs PPT Master's OpenAI-compatible image backend.")
    base = (env.get("OPENAI_BASE_URL") or "").rstrip("/")
    base = re.sub(r"/images/(edits|generations)$", "", base)
    parsed = urlsplit(base)
    if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Set OPENAI_BASE_URL to the image API root including /v1.")
    if parsed.scheme != "https" and not (
        parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    ):
        raise ValueError("Use HTTPS for a remote API or HTTP for localhost.")
    if not env.get("OPENAI_API_KEY"):
        raise ValueError("Missing OPENAI_API_KEY in the image configuration.")
    return env, base, origin


def make_params(args, prompt, source, env, fmt):
    model = args.model or env.get("OPENAI_MODEL") or DEFAULT_MODEL
    if not re.fullmatch(r"[\w./:-]+", model):
        raise ValueError("Invalid model identifier.")
    minor = re.search(r"gpt-image-2\.(\d+)(?:-|$)", model.lower())
    quality = args.quality or env.get("OPENAI_QUALITY") or IMAGE_SIZE_TO_QUALITY[args.image_size]
    if quality not in {"auto", "omit", "low", "medium", "high", "xhigh", "max"}:
        raise ValueError("Unsupported quality setting.")
    if quality in {"xhigh", "max"} and (not minor or int(minor[1]) < 5):
        raise ValueError("This quality requires a compatible GPT Image 2.5+ model.")
    if not 1 <= args.count <= 15:
        raise ValueError("Use 1 to 15 variants per request.")
    params = dict(model=model, prompt=prompt, n=args.count, output_format=fmt)
    if quality != "omit":
        params["quality"] = quality
    if args.gif_frames is not None:
        if not minor or int(minor[1]) < 6 or not 2 <= args.gif_frames <= 16:
            raise ValueError("GIF requires GPT Image 2.6+ and 2 to 16 frames.")
        if args.size or fmt != "gif":
            raise ValueError("GIF uses automatic frame sizes. Use --aspect-ratio and .gif.")
        params["frame_count"] = args.gif_frames
        if args.gif_frame_ms is not None:
            if not 10 <= args.gif_frame_ms <= 655350 or args.gif_frame_ms % 10:
                raise ValueError("Use a GIF duration of 10 to 655350 ms, in steps of 10 ms.")
            params["frame_duration_ms"] = args.gif_frame_ms
    elif args.gif_frame_ms is not None or fmt == "gif":
        raise ValueError("Set --gif-frames for animated images.")
    if args.size:
        if args.size != "auto":
            if not re.fullmatch(r"\d+x\d+", args.size):
                raise ValueError("Use WIDTHxHEIGHT or auto.")
            validate_size(args.size)
            params["size"] = args.size
    else:
        ratio = args.aspect_ratio or (f"{source.width}:{source.height}" if source else "1:1")
        if not 1 / 3 <= float(parse_aspect_ratio(ratio)) <= 3:
            raise ValueError("Use a ratio between 1:3 and 3:1.")
        size = select_size(ratio, args.image_size, args.gif_frames)
        if source and not args.aspect_ratio and not args.gif_frames and not args.tier_explicit:
            original = f"{source.width}x{source.height}"
            try:
                validate_size(original)
            except ValueError:
                pass
            else:
                size = original
        params["size"] = size
    background = args.background or env.get("OPENAI_BACKGROUND")
    if background:
        if background not in {"transparent", "opaque", "auto"}:
            raise ValueError("Invalid background setting.")
        if background == "transparent" and fmt == "jpeg":
            raise ValueError("Use PNG or WebP for transparency.")
        params["background"] = background
    compression = args.compression if args.compression is not None else env.get("OPENAI_OUTPUT_COMPRESSION")
    if compression is not None:
        if fmt not in {"jpeg", "webp"} or not 0 <= int(compression) <= 100:
            raise ValueError("Compression requires JPEG/WebP and a value from 0 to 100.")
        params["output_compression"] = int(compression)
    if "gpt-image" not in model.lower():
        params["response_format"] = "b64_json"
    return params


def submit(base, key, params, files):
    route = "edits" if files else "generations"
    payload = dict(data=params, files=files) if files else dict(json=params)
    response = requests.post(
        f"{base}/images/{route}", headers={"Authorization": f"Bearer {key}"},
        timeout=(90, 600), allow_redirects=False, stream=True, **payload
    )
    if not 200 <= response.status_code < 300:
        hint = {
            400: "check unsupported parameters, prompt or input",
            401: "check the image API credentials",
            403: "check model access or provider restrictions",
            404: "check the base URL and model",
            413: "reduce reference size",
            429: "rate or spending limit",
        }.get(response.status_code, "request failed")
        # Parse only a short machine-readable error code. Messages can include
        # provider URLs, prompts or other confidential information.
        with response:
            try:
                err = response.json().get("error", {})
                code = err.get("code") or err.get("type") if isinstance(err, dict) else ""
                if code and re.fullmatch(r"[a-z_]{2,48}", str(code)):
                    hint += f" ({code})"
            except (ValueError, AttributeError, requests.RequestException):
                pass
        raise RuntimeError(f"HTTP {response.status_code} from /images/{route}, {hint}. No retry.")
    # Some gateways close a chunked transfer after the JSON but before the final
    # empty chunk. Keep a complete document, never retry an ambiguous POST.
    body = bytearray()
    interrupted = False
    with response:
        try:
            for chunk in response.iter_content(chunk_size=65536):
                body.extend(chunk)
        except requests.exceptions.ChunkedEncodingError:
            interrupted = True
    try:
        result = json.loads(body)
    except ValueError:
        detail = "transfer interrupted" if interrupted else "invalid image API response"
        raise RuntimeError(f"HTTP {response.status_code}, {detail}, "
                           f"{len(body.strip())} non-padding bytes. No retry.") from None
    if not isinstance(result, dict) or result.get("error"):
        raise RuntimeError("Image service returned an error. No retry.")
    images = result.get("data") or result.get("images") or result.get("results")
    if not isinstance(images, list) or not images:
        raise RuntimeError("No images in the response. No retry.")
    return images


def decode(item):
    if isinstance(item, dict):
        item = item.get("b64_json") or item.get("url") or item.get("base64")
    if not isinstance(item, str):
        raise ValueError("Missing image data.")
    if item.startswith("https://"):
        # A result CDN never receives the generation API's Authorization header.
        response = requests.get(item, timeout=(15, 180), allow_redirects=False)
        if response.status_code != 200:
            raise RuntimeError(f"Image download failed with HTTP {response.status_code}.")
        return response.content
    if item.startswith("data:image/"):
        item = item.partition(",")[2]
    return base64.b64decode("".join(item.split()), validate=True)
