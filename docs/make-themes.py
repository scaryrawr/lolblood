# /// script
# requires-python = ">=3.10"
# dependencies = ["pyte", "pillow"]
# ///
"""Capture actual terminal output: blood build && uv run docs/make-themes.py.

Uses the README GIF painter and PTY regression harness. No synthetic palette
swatches: each panel is a complete frame emitted by the compiled binary.
"""
import importlib.util
from pathlib import Path
import shlex
import sys

import pyte
from PIL import Image, ImageDraw

DOCS = Path(__file__).resolve().parent
sys.path.insert(0, str(DOCS.parent / "tests"))
from test_interactive import Pipeline, FRAME_END

spec = importlib.util.spec_from_file_location("make_gifs", DOCS / "make-gifs.py")
gifs = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = gifs
spec.loader.exec_module(gifs)

PRODUCER = r'''
import sys, time
print("\x1b[?1049h\x1b[2J", end="", flush=True)
for t in range(90):
    print("\x1b[2;4HLIQUID COLOR MODELS\x1b[4;4HSame ripples. Different vibes.", end="")
    print("\x1b[6;4HDefault ink stays readable on bright water.", end="")
    for k in range(6):
        row = 9 + k * 2
        col = 4 + (t * 2 + k * 11) % 62
        print(f"\x1b[{row};1H\x1b[2K\x1b[{row};{col}H~ ripple ~", end="")
    sys.stdout.flush()
    time.sleep(0.06)
'''


def capture(theme):
    command = (f"{shlex.quote(sys.executable)} -u -c {shlex.quote(PRODUCER)} | "
               f"{shlex.quote(str(gifs.LOLBLOOD))} --theme {shlex.quote(theme)} --drips 2")
    pipe = Pipeline(command, DOCS.parent)
    try:
        pipe.until(lambda: pipe.output.count(FRAME_END) >= 65,
                   f"{theme}: no animated surface", timeout=12)
        data = bytes(pipe.output)
        # Drop any incomplete frame so the image matches an atomic update.
        data = data[:data.rfind(FRAME_END) + len(FRAME_END)]
        screen = pyte.Screen(gifs.COLS, gifs.ROWS)
        pyte.Stream(screen).feed(data.decode("utf-8"))
        image = gifs.Painter().paint(screen)
        colors = {cell.bg for row in screen.buffer.values() for cell in row.values()}
        assert len(colors) > 8, (theme, colors)
        print(f"{theme}: {data.count(FRAME_END)} complete frames, {len(colors)} background colors")
        return image
    finally:
        pipe.close()


def main():
    themes = ["blood", "blue", "purple", "white", "black", "#40c9ff"]
    images = [capture(theme) for theme in themes]
    w, h = images[0].size
    sheet = Image.new("RGB", (w * 3, (h + 32) * 2), (18, 18, 22))
    draw = ImageDraw.Draw(sheet)
    for i, (theme, image) in enumerate(zip(themes, images)):
        x, y = (i % 3) * w, (i // 3) * (h + 32)
        draw.text((x + 12, y + 8), f"--theme {theme}", fill="white")
        sheet.paste(image, (x, y + 32))
    path = DOCS / "themes.png"
    sheet.save(path, optimize=True)
    print(f"{path.relative_to(DOCS.parent)}: {sheet.width}x{sheet.height}, {path.stat().st_size // 1024} KiB")


if __name__ == "__main__":
    main()
