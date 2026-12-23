# lolblood

lolcat for motion: pipe any terminal tool through `lolblood` and watch
blood pool, smear and drip over whatever moves.

```sh
sl | lolblood
cmatrix | lolblood
```

The source tool's glyphs, foreground colors, attributes and cursor modes pass
through exactly — only backgrounds are touched. Every frame `lolblood` watches
the piped stream for motion, measures how fast things move, and splatters
blood at it: soaking stains that spread and linger, satellite droplets
flicked to the sides, smears stretched along the direction of motion, and
drips that fall under gravity. Blood paints whitespace outright and tints
content cells underneath (blended when the cell carries its own background),
so text stays readable while the stain sweeps over it. Fast motion (a passing
train, a falling matrix column) splatters stronger blood; still output stays
quiet.

## How it works

1. **VT emulation** — the byte stream is parsed with [`pkg/vt`](https://github.com)
   (full terminal emulator), so CUP/SGR/alt-screen/sync-marker streams all work.
2. **Frame boundaries** — DEC synchronized-update markers (`?2026h`/`?2026l`,
   what `sl` emits) give exact frames; marker-less sources (`cmatrix`) flush
   once per read chunk.
3. **Motion detection** — frames are diffed cell-by-cell; per-row and per-column
   best-shift matching (±4 cells) yields the local velocity, and 8-connected
   change clusters become splatter sites.
4. **Blood field** — up to 32 pieces live at once: main stains soak and linger,
   satellite droplets are quickly absorbed, drips accelerate downward and are
   culled off-screen. Splats smear along the axis that actually moved, so a
   moving source paints a streak instead of a row of dots; the vertical axis is
   scaled so stains look round on 2:1 terminal cells.
5. **Diff rendering** — each frame is emitted as a minimal cursor-addressed
   diff wrapped in sync markers. Intensities snap to discrete bands so runs
   coalesce; a deep crimson ramp (clotted maroon → blood red) paints
   whitespace outright and tints content cells, verified frame-by-frame
   against a reference VT replay.

## Build & run

```sh
blood build          # -> ./lolblood
./lolblood < stream  # or: sl | ./lolblood
```

Geometry: the terminal size of stdout (ioctl), falling back to `$COLUMNS` /
`$LINES`, else 80×24.

## Limitations (v1)

- No terminal-resize handling: the grid is fixed at startup.
- ASCII-centric: wide/CJK glyphs pass through as cells but blood shaping
  assumes single-width glyphs.
- SGR attribute pass-through covers bold, dim, italic, underline, blink,
  reverse, strike and 24-bit/indexed colors; exotic modes (e.g. font selection)
  are dropped.
- Downstream close (EPIPE) is handled gracefully: the tool exits quietly.

## Tests

```sh
blood test   # 36 tests: field, motion, render, engine + replay invariants
```