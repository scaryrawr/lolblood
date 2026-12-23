# lolblood

lolcat for motion: pipe any terminal tool through `lolblood` and watch
blood-red ripples spread over whatever moves.

```sh
sl | lolblood
cmatrix | lolblood
```

The source tool's glyphs, foreground colors, attributes and cursor modes pass
through exactly — only backgrounds are touched. Every frame `lolblood` watches
the piped stream for motion, measures how fast things move, and spawns
expanding gaussian rings of dark maroon → blood red → hot red. Rings paint
whitespace outright and tint content cells underneath (blended when the cell
carries its own background), so text stays readable while ripples sweep over
it. Fast motion (the train, a falling matrix column) makes stronger, faster
ripples; still output stays quiet.

## How it works

1. **VT emulation** — the byte stream is parsed with [`pkg/vt`](https://github.com)
   (full terminal emulator), so CUP/SGR/alt-screen/sync-marker streams all work.
2. **Frame boundaries** — DEC synchronized-update markers (`?2026h`/`?2026l`,
   what `sl` emits) give exact frames; marker-less sources (`cmatrix`) flush
   once per read chunk.
3. **Motion detection** — frames are diffed cell-by-cell; per-row and per-column
   best-shift matching (±4 cells) yields the local velocity, and 8-connected
   change clusters become ripple spawn sites.
4. **Ripple field** — up to 12 rings grow, fade and cull per frame; amplitude
   scales with cluster size and velocity. The vertical axis is compressed so
   rings look round on 2:1 terminal cells.
5. **Diff rendering** — each frame is emitted as a minimal cursor-addressed
   diff wrapped in sync markers. Intensities snap to discrete bands so runs
   coalesce; ripple backgrounds paint whitespace outright and tint content
   cells, verified frame-by-frame against a reference VT replay.

## Build & run

```sh
blood build          # -> ./lolblood
./lolblood < stream  # or: sl | ./lolblood
```

Geometry: the terminal size of stdout (ioctl), falling back to `$COLUMNS` /
`$LINES`, else 80×24.

## Limitations (v1)

- No terminal-resize handling: the grid is fixed at startup.
- ASCII-centric: wide/CJK glyphs pass through as cells but ripple shaping
  assumes single-width glyphs.
- SGR attribute pass-through covers bold, dim, italic, underline, blink,
  reverse, strike and 24-bit/indexed colors; exotic modes (e.g. font selection)
  are dropped.
- Downstream close (EPIPE) is handled gracefully: the tool exits quietly.

## Tests

```sh
blood test   # 31 tests: field, motion, render, engine + replay invariants
```