# /// script
# requires-python = ">=3.10"
# dependencies = ["pyte", "pillow"]
# ///
"""Regenerate the README GIFs: run each demo through ./lolblood on a pseudo
terminal (typing into it, or dragging its size, where the demo needs it),
redraw the recording with Pillow, and encode it with ffmpeg and gifsicle.

    blood build && uv run docs/make-gifs.py [sl] [cmatrix] [vim] [resize]

Needs sl, cmatrix, vim, ffmpeg, gifsicle and fontconfig (with Source Code Pro)
on PATH.
"""
import codecs
import fcntl
import os
import pty
import random
import select
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import time
from dataclasses import dataclass, field
from pathlib import Path

import pyte
from PIL import Image, ImageDraw, ImageFont

DOCS = Path(__file__).resolve().parent
LOLBLOOD = DOCS.parent / "lolblood"
COLS, ROWS = 80, 24
FPS = 12.5  # a GIF frame lasts 8 centiseconds
PAD = 12
FONT_PX = 14
BG, FG = (12, 12, 12), (204, 204, 204)
DESK, EDGE = (38, 38, 42), (90, 90, 96)  # around a window dragged smaller
OPEN = "\x1b[?1049h"  # lolblood takes over the screen
BEGIN, END = "\x1b[?2026h", "\x1b[?2026l"
ESC = "\x1b"


@dataclass
class Clip:
    command: str
    seconds: float  # shown, counted from when lolblood opens its screen
    lead: float = 0.0  # skipped after it opens
    # what happens on the pty, each after a pause (counted from the open):
    # a str is typed, a (cols, rows) pair resizes the window
    script: list = field(default_factory=list)
    copy: tuple = ()  # repository files the command needs beside it


def drag(cols0, rows0, cols1, rows1, steps=12, every=0.033):
    """A window edge dragged from one size to another, one small step a frame."""
    return [(every, (round(cols0 + (cols1 - cols0) * k / steps), round(rows0 + (rows1 - rows0) * k / steps)))
            for k in range(1, steps + 1)]


CLIPS = {
    "sl": Clip("sl -a", 10.4),  # ends before lolblood drains the pool
    "cmatrix": Clip("cmatrix", 9.0, lead=0.1),
    "vim": Clip("vim --clean grimoire.txt", 17.2, lead=0.15, script=[
        (0.55, "i"),
        (0.3, "Something red is rising through the floor.\r"),
        (0.2, "It ripples every time I type.\r\r"),
        (0.2, "Don't look down."),
        (0.4, ESC),
        (0.6, "gg"), (0.3, "yG"), (0.4, "6p"),  # a flood of pasted lines
        (1.6, "gg"), (0.3, "dG"),  # and all of it gone
        (1.6, "u"),
        (1.6, ":q!\r"),
    ]),
    "resize": Clip("vim --clean -R README.md", 7.5, lead=0.15, copy=("README.md",), script=[
        (1.4, ""), *drag(80, 24, 56, 16),
        (2.2, ""), *drag(56, 16, 80, 24),
        (3.4, ":q!\r"),  # just after the clip ends
    ]),
}


def timeline(script):
    """(seconds after the open, bytes or (cols, rows)): text is typed a
    character at a time at a human-ish rate (seeded, so every run types the
    same way)."""
    rng = random.Random(7)
    at, out = 0.0, []
    for pause, action in script:
        at += pause
        if isinstance(action, tuple) or action.startswith(ESC):
            out.append((at, action if isinstance(action, tuple) else action.encode()))
            continue
        for ch in action:
            out.append((at, ch.encode()))
            at += 0.045 + rng.random() * 0.05 + (0.08 if ch in " ,." else 0.0)
    return out


def set_size(fd, cols, rows):
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


def record(clip, cwd):
    """Run the clip's command piped into lolblood on a COLSxROWS pty; return
    (seconds when lolblood opened, [(seconds, text or (cols, rows))])."""
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(cwd)
        os.environ.update(TERM="xterm-256color", COLORTERM="truecolor")
        os.execvp("sh", ["sh", "-c", f"{clip.command} | {shlex.quote(str(LOLBLOOD))}"])
    set_size(fd, COLS, ROWS)
    decode = codecs.getincrementaldecoder("utf-8")("replace")
    plan, sent = timeline(clip.script), 0
    start, opened, events, tail, stopping = time.monotonic(), None, [], "", False
    while True:
        ready, _, _ = select.select([fd], [], [], 0.01)
        now = time.monotonic() - start
        if ready:
            try:
                data = os.read(fd, 65536)
            except OSError:  # the pty closed: everything has exited
                break
            if not data:
                break
            text = decode.decode(data)
            events.append((now, text))
            if opened is None and OPEN in tail + text:
                opened = now
            tail = text[-len(OPEN):]
        if opened is not None:
            while sent < len(plan) and now >= opened + plan[sent][0]:
                action = plan[sent][1]
                if isinstance(action, tuple):
                    set_size(fd, *action)  # the kernel signals the programs on it
                    events.append((now, action))
                elif action:
                    os.write(fd, action)
                sent += 1
            if not stopping and now > opened + clip.lead + clip.seconds + 0.5:
                os.killpg(pid, signal.SIGINT)  # lolblood gives the screen back at once
                stopping = True
        if now > 120:
            os.killpg(pid, signal.SIGKILL)
            raise SystemExit(f"{clip.command}: still running after two minutes")
    os.close(fd)
    os.waitpid(pid, 0)
    if opened is None:
        raise SystemExit(f"{clip.command}: lolblood never opened its screen")
    if sent < len(plan):
        raise SystemExit(f"{clip.command}: exited before its script was done")
    return opened, events


def rgb(color, default):
    try:
        return tuple(int(color[i:i + 2], 16) for i in (0, 2, 4)) if len(color) == 6 else default
    except ValueError:
        return default


class Painter:
    def __init__(self):
        def font(pattern):
            path = subprocess.check_output(["fc-match", "-f", "%{file}", pattern], text=True)
            return ImageFont.truetype(path, FONT_PX)

        self.font, self.bold = font("Source Code Pro:medium"), font("Source Code Pro:bold")
        self.cw, self.ch = round(self.font.getlength("M")), int(FONT_PX * 1.3)

    def paint(self, screen):
        cw, ch = self.cw, self.ch
        img = Image.new("RGB", (COLS * cw + 2 * PAD, ROWS * ch + 2 * PAD), BG)
        d = ImageDraw.Draw(img)
        cols, rows = screen.columns, screen.lines
        if (cols, rows) != (COLS, ROWS):  # a smaller window: the desk shows around it
            d.rectangle([PAD + cols * cw, 0, img.width, img.height], fill=DESK)
            d.rectangle([0, PAD + rows * ch, img.width, img.height], fill=DESK)
            d.rectangle([PAD - 1, PAD - 1, PAD + cols * cw, PAD + rows * ch], outline=EDGE)
        for y in range(rows):
            for x in range(cols):
                c = screen.buffer[y][x]
                fg, bg = rgb(c.fg, FG), rgb(c.bg, BG)
                if c.reverse:
                    fg, bg = bg, fg
                x0, y0 = PAD + x * cw, PAD + y * ch
                d.rectangle([x0, y0, x0 + cw - 1, y0 + ch - 1], fill=bg)
                if c.data == "\u2580":  # liquid: the top pixel is the foreground
                    d.rectangle([x0, y0, x0 + cw - 1, y0 + ch // 2 - 1], fill=fg)
                elif c.data.strip():
                    d.text((x0, y0), c.data, font=self.bold if c.bold else self.font, fill=fg)
        return img


def frames(events, start, seconds):
    """The screen every 1/FPS seconds from `start`, sampled only between
    complete frames (one frame can span several reads)."""
    screen = pyte.Screen(COLS, ROWS)
    stream = pyte.Stream(screen)
    painter = Painter()
    total, shown, in_frame, tail = round(seconds * FPS), 0, False, ""
    for t, data in events:
        if isinstance(data, tuple):
            screen.resize(columns=data[0], lines=data[1])
            continue
        stream.feed(data)
        probe, tail = tail + data, data[-len(BEGIN):]
        opened, closed = probe.rfind(BEGIN), probe.rfind(END)
        if opened != closed:
            in_frame = opened > closed
        while shown < total and t >= start + shown / FPS and not in_frame:
            yield painter.paint(screen)
            shown += 1
        if shown == total:
            return
    raise SystemExit("the recording ended before the clip did")


def encode(images, out, work):
    shots = work / "frames"
    shots.mkdir()
    for i, img in enumerate(images):
        img.save(shots / f"{i:04d}.png", compress_level=1)
    src = ["-v", "error", "-y", "-framerate", str(FPS), "-i", str(shots / "%04d.png")]
    palette, raw = str(work / "palette.png"), str(work / "raw.gif")
    subprocess.run(["ffmpeg", *src, "-vf", "palettegen=stats_mode=full", palette], check=True)
    subprocess.run(["ffmpeg", *src, "-i", palette, "-lavfi", "paletteuse=dither=none:diff_mode=rectangle",
                    "-loop", "0", raw], check=True)
    subprocess.run(["gifsicle", "-O3", "--lossy=80", raw, "-o", str(out)], check=True)


def main():
    if not LOLBLOOD.exists():
        raise SystemExit("build it first: blood build")
    names = sys.argv[1:] or list(CLIPS)
    unknown = [n for n in names if n not in CLIPS]
    if unknown:
        raise SystemExit(f"unknown clip {', '.join(unknown)}; pick from {', '.join(CLIPS)}")
    for name in names:
        clip = CLIPS[name]
        out = DOCS / f"{name}.gif"
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            cwd = work / "cwd"  # sl labels its cars with the files it finds here
            cwd.mkdir()
            for car in ("blood.txt", "ichor.txt"):
                (cwd / car).touch()
            for path in clip.copy:
                shutil.copy(DOCS.parent / path, cwd / path)
            opened, events = record(clip, cwd)
            encode(frames(events, opened + clip.lead, clip.seconds), out, work)
        print(f"{out.relative_to(DOCS.parent)}: {out.stat().st_size // 1024} KiB")


if __name__ == "__main__":
    main()
