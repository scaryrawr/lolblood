---
name: lolblood-perf
description: "lolblood terminal-UI performance only: samply flame graphs, PTY/TUI profiling, Blood allocation and heap reports, and deterministic benchmarks in this repository. Never use for other projects, general CPU optimization, Python/web servers, or Blood language questions."
---

# lolblood performance

Use this skill for performance work on lolblood itself. It is not a general profiling skill for other projects.

## Start with a comparable experiment

- Work from the repository root and record the commit, `blood --version`, platform, terminal size, workload command, and build mode.
- Use release builds with symbols. `blood profile` can build its own release binary; `blood build --release --symbols -o ./lolblood` is useful for direct samply runs.
- Use a finite workload long enough to collect samples. The bundled workload is:
  `python3 .agents/skills/lolblood-perf/scripts/workload.py --frames 200`
- Rendering only happens when stdout is a TTY. Non-TTY stdout takes lolblood's passthrough path. Run rendering profiles in a terminal or PTY and keep input, size, options, and environment fixed.
- Save artifacts under `.blood/perf/`; this directory is ignored. If a caller provides an outputs directory, use that directory instead and report its path. Do not commit profiles or binaries.

## See a flame graph

Build a symbolized binary and record from a real terminal or PTY. Use absolute paths so samply can find the binary and workload:

```sh
blood build --release --symbols -o ./lolblood
# macOS: retain debug symbols for samply
dsymutil ./lolblood -o ./lolblood.dSYM
samply record --save-only --unstable-presymbolicate \
  -o .blood/perf/render.samply.json.gz \
  -- "$PWD/lolblood" -- python3 "$PWD/.agents/skills/lolblood-perf/scripts/workload.py" --frames 200
samply load .blood/perf/render.samply.json.gz
```

Verify the profile and symbol files before reporting them; do not claim a dSYM exists if `dsymutil` failed. Keep the matching binary, dSYM, and `.syms.json` sidecar together only after verification. On other platforms, use the equivalent matching debug-symbol setup. Open the profile in **Firefox or Chrome**; Safari can refuse local Firefox Profiler imports. Select the `lolblood` thread/process and **Flame Graph**, not the separate Python workload. If frames are addresses, fix symbols before making code-level claims.

Distinguish active rendering from waiting: `kevent64`, `__semwait_signal`, `Poll.Live.wait`, `darwin_wait`, and `Clock.Live.sleep` can dominate macOS captures without being CPU hotspots. Inspect active branches such as `Engine.paint`, `Engine.tick`, `sample_frame`, `Renderer.render`, `Liquid.splash`, and `Liquid.shade` instead.

For an interactive Blood-managed recording, `blood profile lolblood.main --samply -- ...` can open the UI directly from a TTY. Saved `blood profile --samply` captures the target's stdio, so it can select passthrough or refuse lolblood command mode. Use direct samply for saved rendering profiles.

## Measure and improve

- Use `.agents/skills/lolblood-perf/scripts/pty_bench.py` for repeatable end-to-end wall time in a real PTY. It checks exit status and alternate-screen restoration and prints JSON with the median:
  `python3 .agents/skills/lolblood-perf/scripts/pty_bench.py ./lolblood --frames 200 --runs 6 --warmup 1`
- Use Blood's native profiles for non-TTY or pure-function workloads, `blood profile --alloc` and `--heap-live` for allocation investigations, and `blood bench` for focused `bench_*` functions. Blood profile captures target stdio; it is not a command-mode TUI runner.
- Make one hypothesis-driven change. Re-run the same workload, check output and tests, and alternate old/new PTY benchmarks for timing comparisons.
- `blood map --hotspots` can prioritize code reading, but it reports static call/expression density, not runtime cost.
- Build first when a binary is needed (`blood build`), then run `blood test`, `python3 -m unittest discover -s tests -v`, `blood check`, and `blood lint`; the Python PTY tests use `./lolblood`.

Detailed commands, optional folded-stack SVG export, counter rules, and the reporting template are in `references/profiling.md`.
