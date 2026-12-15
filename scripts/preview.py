"""Offline contact sheet for image variants, animation frames and transparent cutouts."""
import argparse
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps


def preview(paths, out, columns, edge):
    frames = []
    for number, path in enumerate(paths, 1):
        with Image.open(path) as source:
            count = getattr(source, "n_frames", 1)
            # Evenly sample long animations, including the first and last frames.
            for i in range(min(count, 16)):
                frame = round(i * (count - 1) / min(count - 1, 15)) if count > 1 else 0
                source.seek(frame)
                im = ImageOps.exif_transpose(source).convert("RGBA")
                label = f"{number:02}   {im.width} x {im.height}"
                if count > 1:
                    label += f"   #{frame + 1}   {source.info.get('duration', '?')} ms"
                im.thumbnail((edge - 8, edge - 8), Image.Resampling.LANCZOS)
                frames.append((im, label))
    columns = min(columns or math.ceil(math.sqrt(len(frames))), len(frames))
    sheet = Image.new("RGB", (columns * edge, math.ceil(len(frames) / columns) * (edge + 24)), "#f3f3ef")
    draw = ImageDraw.Draw(sheet)
    for pos, (im, label) in enumerate(frames):
        x = (pos % columns) * edge
        y = (pos // columns) * (edge + 24)
        left, top = x + (edge - im.width) // 2, y + (edge - im.height) // 2
        if im.getchannel("A").getextrema()[0] < 255:
            for row in range(0, im.height, 12):
                for col in range(0, im.width, 12):
                    color = "#acb8c4" if (row // 12 + col // 12) % 2 else "#e2e7eb"
                    draw.rectangle((left + col, top + row, left + min(im.width, col + 12) - 1,
                                    top + min(im.height, row + 12) - 1), color)
        sheet.paste(im, (left, top), im)
        draw.text((x + 6, y + edge), label, fill="#143a59")
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("xb") as file:
        sheet.save(file, "PNG")
    print(out.absolute())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path, help="Image files in desired order")
    parser.add_argument("--out", type=Path, required=True, help="New PNG file")
    parser.add_argument("--columns", type=int)
    parser.add_argument("--edge", type=int, default=320)
    args = parser.parse_args()
    if args.out.suffix.lower() != ".png" or not 180 <= args.edge <= 1024 or (
        args.columns is not None and args.columns <= 0
    ):
        parser.error("Use a new .png output, positive columns and edge 180 to 1024.")
    try:
        preview(args.paths, args.out, args.columns, args.edge)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
