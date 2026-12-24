# lolblood

lolcat for motion: pipe any terminal tool through `lolblood` and the terminal
fills with a pool of blood that ripples wherever the output moves.

```sh
sl -a | lolblood
cmatrix | lolblood
vim | lolblood
nvim | lolblood
cat some-huge-file | lolblood
```

![sl -a | lolblood](docs/sl.gif)

![cmatrix | lolblood](docs/cmatrix.gif)

![vim | lolblood](docs/vim.gif)

![dragging the window smaller and back](docs/resize.gif)

## What you see

The program draws what it always draws; behind it lies a thick, dark red
liquid that every glyph disturbs. Glyphs that arrive or leave push the
surface, so a train throws a bow wave and drags a wake, falling matrix
columns hang as curtains of swell, and scrolling text rolls the pool. The
blood is heavy: waves crawl, ring for a second or two and die away, and a
faint rain and the odd drip keep a still pool from going dead. The light comes
from the top left, so crests catch a wet glint and the edges go dark.

Text stays readable: default-colored text becomes bone white, dark colors are
lifted so they do not sink into the blood, and every glyph sits on a slightly
darker patch of pool. Colors, attributes, wide glyphs and emoji carry through.

## Usage

```
COMMAND | lolblood [options]

  --fps N      frames per second, 5-120 (default 30)
  --speed N    bulk text scrolls at about N lines per second (default 90) and
               speeds up while a backlog lasts
  --thickness N
               liquid thickness multiplier (0.25-4, default 1)
  --splashiness N
               glyph/resize splash strength multiplier (0-4, default 1)
  --drips N    ambient rain/drip rate multiplier (0-4, default 1; 0 is off)
  --no-pace    do not slow bulk text down
  --flat       one color per cell instead of two half-block pixels
  -h, --help
  -V, --version
```

- **Full-screen programs** (`sl`, `cmatrix`, anything that uses the alternate
  screen) are shown live and never slowed down. When the program ends (the train
  leaves, you press `q` in cmatrix) the surface settles, the pool drains and
  your terminal comes back as it was.
- **Interactive programs** work too: your keys still go to the program, and
  every keystroke ripples the pool. vim warns `Output is not to a terminal`,
  waits a second and carries on. Neovim works with the same pipe syntax:
  lolblood supplies raw keyboard mode when a full-screen program leaves the
  terminal line-buffered, and restores it when the program leaves or exits.
  Programs that already manage raw mode (like vim) keep ownership of it.
  For Neovim's dimensions and live resizing, lolblood relays in-band resize
  negotiation (`?2048`) to your terminal; the terminal's size reports go
  directly to Neovim's keyboard input.
- **Plain text** (`cat`, `git log`, build output) is paced so it scrolls where
  you can watch it: a backlog is spread over about eight seconds, never slower
  than `--speed`, and a screenful or less appears at once. After the show the
  text is written to your terminal as the program wrote it (the last 8 MiB of
  it at most), so it ends up in the scrollback as usual.
- **Resizing** the window sloshes the pool: each edge that moves shoves the
  liquid beside it, a wave rolls across and bounces back, and the program's
  screen is redrawn at the new size.
- **Tune the pool** with `--thickness`, `--splashiness`, and `--drips`. All default
  to `1`. Higher thickness increases viscosity and damping; higher splashiness
  strengthens glyph and resize impulses. `--drips` controls how often faint rain
  and visible drips arrive: `0` disables them, and higher values make them more
  frequent. Use `--splashiness 0 --drips 0` for a still pool; existing waves still
  settle naturally.
- **Ctrl+C** (or Ctrl+\\) gives the terminal back immediately and drops the
  rest of the stream.
- When stdout is not a terminal the stream is copied through untouched, so
  `cmd | lolblood > file` and `cmd | lolblood | less` behave like `cat`.
- It needs a truecolor terminal: it draws with 24-bit color and the half-block
  character `▀`. Terminals that support synchronized updates (`?2026`) show
  each frame atomically; the others ignore the markers.

## How it works

1. **The emulator is the source of truth.** The piped bytes are parsed by a
   full VT emulator (`pkg/vt`), so cursor addressing, colors, the alternate
   screen and synchronized-update frames (`?2026`, which `sl` emits) all work.
   A frame the program is still drawing is waited for, never shown half-done.
2. **Motion is a change in occupancy.** Every tick the screen is sampled and
   each cell that gained or lost a glyph pushes the pool with a soft Gaussian
   bump. The busier the screen, the weaker each cell's push, so matrix rain
   churns the pool without drowning it.
3. **The pool is a damped wave equation** on a height field at half-block
   resolution (two square pixels per terminal row, so ripples are round on
   screen). Viscosity keeps the swells thick and rounded, and the walls
   reflect. On a resize the surface both sizes share carries over, and each
   wall that moved pushes a crest and its trough into the pool, so a wave
   leaves the wall but the level never shifts.
4. **The surface is lit and tinted.** Slope and height give a tone (light from
   the top left, a wet glint on crests, a vignette toward the corners) that
   is quantized to a 64-step blood palette: black, clotted maroon, the resting
   pool, arterial red, a pinkish sheen at the very top. A pixel keeps its step
   until the tone is clearly past the boundary, so edges do not flicker.
5. **Drawing is a budgeted diff.** Open water is `▀` with one pool pixel as
   the foreground (top half) and one as the background (bottom half). Glyph
   changes are always written; liquid drift is ranked by how far a cell is
   from what the terminal shows, and only the worst quarter of the screen is
   redrawn per frame, so a calm pool costs nothing and a storm stays bounded.

## Install

Build the release and install it as `~/.local/bin/lolblood`:

```sh
./install.sh
```

Use `PREFIX` or `--prefix` to install somewhere else. The binary is written to
`<prefix>/bin/lolblood`; the command-line option takes precedence over the
environment variable.

```sh
PREFIX="$HOME/.local" ./install.sh
./install.sh --prefix /opt/lolblood
```

Make sure the resulting `bin` directory is on your `PATH`.

## Build, run and test

```sh
blood build                        # -> ./lolblood
sl -a | ./lolblood
cmatrix | blood run -- --fps 20    # or straight from source
blood test
python3 -m unittest discover -s tests -v  # PTY regressions; nvim/vim if installed
```

## Limitations

- Truecolor only: there is no 256- or 16-color fallback.
- A busy full-screen program on a very large terminal makes lolblood write a
  lot: cmatrix on a 255x52 terminal is about 2 MB/s at the default 30 fps and
  roughly half that at `--fps 15`.
- Input must come through a pipe; a terminal on stdin is refused.
- Neovim and the host terminal must both support in-band resize reports for
  automatic dimensions through a pipe. Older combinations may fall back to
  80×24: stdout is a pipe, so Neovim cannot query its terminal size with ioctl.

## Regenerating the GIFs

```sh
blood build && uv run docs/make-gifs.py    # or: ... docs/make-gifs.py vim
```

Runs each demo (`sl -a`, `cmatrix`, `vim` with scripted typing, and a window
drag over `vim`) through `./lolblood` on an 80x24 pseudo terminal, redraws the
recording with Pillow and encodes it with ffmpeg and gifsicle. It needs `sl`,
`cmatrix`, `vim`, ffmpeg, gifsicle and fontconfig on the machine (it prefers
Source Code Pro and takes whatever fontconfig falls back to).

## License

MIT, see [LICENSE](LICENSE).
