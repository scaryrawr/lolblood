# lolblood profiling reference

## Prerequisites and artifacts

- Required for the primary workflow: `blood`, `samply`, and Python 3 for the bundled helpers.
- Optional for static SVG output: a folded-stack renderer such as `inferno-flamegraph` or Brendan Gregg's `flamegraph.pl`. The interactive samply workflow does not need either renderer.
- Keep generated profiles, receipts, folded stacks, SVGs, and binaries in `.blood/perf/` unless a caller supplies an outputs directory; use that directory and report its path. The repository ignores `.blood/`.
- Check tool help when versions change: `blood profile -h`, `blood bench -h`, `samply record --help`, and the two helper `--help` commands.

## Repeatable workloads and the stdio boundary

The skill's `workload.py` emits deterministic ANSI screen updates. It can be launched directly or by lolblood command mode:

```sh
python3 .agents/skills/lolblood-perf/scripts/workload.py --frames 200
```

Use the same frames, terminal dimensions, options, input, and environment for every measurement. A short `--help` or `--version` run is useful for command validation, but it is not a useful CPU profile.

`pty_bench.py` runs a lolblood binary in a real PTY, captures its output, checks that the alternate screen was entered and restored, and prints JSON containing individual runs and their median:

```sh
python3 .agents/skills/lolblood-perf/scripts/pty_bench.py ./lolblood --frames 200 --runs 6 --warmup 1
```

Use this helper for end-to-end wall-time comparisons. It uses the same deterministic workload on every run; wall time still needs repeated or interleaved measurements because the host is noisy. These are whole-process measurements, including startup and lolblood's drain animation, so use focused benchmarks or native profiles to isolate a small hot-loop change. `output_bytes` is diagnostic only: animated output can differ with scheduling, so use the repository tests for behavioral correctness rather than requiring byte-identical animation output.

**Blood profile captures the target's stdio.** Non-TTY stdout selects lolblood's passthrough path, and command mode requires a terminal on stdin and stdout. Consequently, do not use `blood profile ... -- -- COMMAND` as an end-to-end lolblood TUI benchmark: it can fail with `command mode needs a terminal on stdin and stdout` even when the outer command is under a PTY. Use direct samply for CPU profiles and `pty_bench.py` for wall time. Blood native profiles are appropriate for non-TTY targets and focused/pure-function measurements.

## Build and record a samply flame graph

Build a binary with symbols and record from a real terminal or PTY. The absolute paths are intentional: a relative `./lolblood` path can leave samply unable to find the binary when it serves symbols later.

```sh
blood build --release --symbols -o ./lolblood
# macOS: retain debug symbols for samply
dsymutil ./lolblood -o ./lolblood.dSYM
samply record --save-only --unstable-presymbolicate \
  -o .blood/perf/render.samply.json.gz \
  -- "$PWD/lolblood" -- python3 "$PWD/.agents/skills/lolblood-perf/scripts/workload.py" --frames 200
samply load .blood/perf/render.samply.json.gz
```

The direct samply command preserves the PTY for lolblood command mode. `--save-only` writes the profile without opening a browser immediately; `samply load` opens Firefox Profiler. On macOS, `dsymutil` may report that the executable has no debug symbols if it was rebuilt without `--symbols`; rebuild with symbols first. `--unstable-presymbolicate` writes a `.syms.json` sidecar next to the profile. Before reporting artifacts, parse the profile and verify that the sidecar exists. Keep the profile, sidecar, matching binary, and dSYM together only when the dSYM was actually generated. If `dsymutil` fails, including because of a sandbox cache permission error, report the failure and rely on the verified presymbolication sidecar; do not claim a matching dSYM exists. On other platforms, use the equivalent matching debug-symbol setup.

Use **Firefox or Chrome** for local Firefox Profiler imports. Safari can display an error saying that it cannot import local profiles. Use `samply load --no-open .blood/perf/render.samply.json.gz` when a browser should not be opened automatically.

Select the `lolblood` thread/process rather than the separate Python workload, then choose **Flame Graph** and inspect:

1. Thread CPU time, not just wall-time occupancy.
2. Inclusive stacks to identify the owning subsystem.
3. Leaf/self frames to find the actual tight loop.
4. Callers of a hot leaf to distinguish repeated work from one expensive call.

If frames are addresses, verify the binary UUID/code ID and symbols before interpreting names. Do not make code-level claims from an unsymbolicated chart.

### Waiting stacks versus active work

macOS captures can contain substantial off-CPU time. Large `kevent64`, `__semwait_signal`, `Poll.Live.wait`, `darwin_wait`, and `Clock.Live.sleep` stacks often describe pacing, event waits, or drain behavior rather than a CPU hotspot. Separate those from active branches such as:

- `Engine.tick` and `Engine.paint` for frame production and painting.
- `sample_frame`, `vt.screen_style`, and `vt.screen_cell` for screen sampling.
- `Renderer.render`, `Liquid.splash`, and `Liquid.shade` for rendering and liquid work.
- `std.f64.tanh` and `std.f64.exp` for math in shading or splash calculations.
- `write` and `read` for terminal output and child input.

Use the thread timeline and self/inclusive samples to distinguish these regions. Do not add inclusive widths across stack levels, and do not infer an optimization target from the widest wait stack alone.

For an interactive Blood-managed recording, omit `--save` and run this from a TTY:

```sh
blood profile lolblood.main --samply -- -- python3 "$PWD/.agents/skills/lolblood-perf/scripts/workload.py" --frames 200
```

This lets samply open the UI immediately. Do not add `--save` when the target needs command-mode stdio: Blood's saved path captures stdio and can refuse the run. Without `--save`, non-TTY output defaults to `blood-profile.json.gz`.

`--samply` is a separate mode. Do not combine it with execution/comparison flags such as `--against`, `--compare`, `--runs`, `--warmup`, `--alloc`, `--fn`, or `--limit`; use the native modes below for those measurements.

## Optional folded stacks and static SVG

For a non-TTY Blood target, Blood can export folded stacks from its native sampler:

```sh
blood profile ENTRY --release --sample --folded .blood/perf/stacks.folded -- ARGS
```

Then render with an installed folded-stack tool, for example:

```sh
inferno-flamegraph < .blood/perf/stacks.folded > .blood/perf/flame.svg
# Or, with Brendan Gregg's tools:
flamegraph.pl .blood/perf/stacks.folded > .blood/perf/flame.svg
```

Replace `ENTRY` and `ARGS` with a finite non-TTY target. The sampler must be available on the host: macOS uses `/usr/bin/sample` by default, while Linux commonly uses `perf` and may require permission changes or another sampler. Do not use this native folded-stack command for lolblood command mode; use samply for that rendering workload. Do not confuse the `flamegraph` command with `flamegraph.pl`: the former is a workload/perf wrapper, not a folded-stack file renderer.

## End-to-end A/B wall-time measurements

Build and retain old and new binaries, then alternate identical PTY benchmark invocations:

```sh
python3 .agents/skills/lolblood-perf/scripts/pty_bench.py ./lolblood-old --frames 200 --runs 6 --warmup 1
python3 .agents/skills/lolblood-perf/scripts/pty_bench.py ./lolblood-new --frames 200 --runs 6 --warmup 1
```

Repeat the old/new pair several times and compare medians, not one run. Keep the workload, terminal size, environment, and build settings identical apart from the intended change. The JSON output includes `runs`, `median_seconds`, `output_bytes`, `exit_codes`, and `alternate_screen` for auditing.

For non-TTY binaries, Blood's native `--against` mode interleaves paired runs and requires an even `--runs` value of at least 6:

```sh
blood profile --bin ./program-new --against ./program-old --runs 6 --warmup 2 -- ARGS
```

Blood checks stdout across runs and baselines; do not disable that check unless the workload intentionally has variable output. Add `--json` before the target `--` when a machine-readable report is useful.

## Native allocation, heap, and code inspection

For a non-TTY target, allocation instrumentation changes the measurement regime, so do not compare its PMU numbers with an uninstrumented timing run:

```sh
blood profile ENTRY --release --alloc --runs 1 --warmup 2 -- ARGS
blood profile ENTRY --release --heap-live --runs 1 --warmup 2 -- ARGS
```

Use `--alloc` for allocation sites and callers, and `--heap-live` for live heap at exit where the runtime supports it. For static code findings and assembly:

```sh
blood profile lolblood.main --static
blood profile lolblood.main --fn paint --asm
blood profile lolblood.main --prove
```

Compiler-stage profiling is separate from profiling the application:

```sh
blood check --self-profile-json
blood build --self-profile-trace .blood/perf/blood-trace.json
```

## Focused benchmarks

`blood bench` runs public `bench_*` functions with the signature `mut b: std.perf.Bencher -> u64`. The repository currently has no project `bench_*` functions; use the end-to-end PTY profile first. Add a focused benchmark only when a pure hot function benefits from repeatable iteration:

```blood
pub fn bench_example(mut b: std.perf.Bencher) -> u64 {
    let acc: u64 = 0u64
    while b.step() {
        acc = acc.wrapping_add(1u64)
    }
    acc
}
```

Then use:

```sh
blood bench -k example --samples 20 --save .blood/perf/bench-baseline.json
blood bench -k example --samples 20 --compare .blood/perf/bench-baseline.json
```

Benchmarks declaring `needs` are refused; keep the benchmark harness free of service requirements and type parameters.

## Turning a profile into one deterministic change

1. Record the baseline command, commit, binary, workload, and the first hot stacks.
2. Form one hypothesis from the evidence. For lolblood, likely areas to inspect are VT feeding in `engine.blood`, wave updates in `liquid.blood`, glyph/lighting work in `render.blood`, and terminal writes in `main.blood`; let the profile choose among them.
3. Make one scoped change. Do not tune several algorithms or build flags in the same A/B run.
4. For hot-path counters, warm up and compare deltas of `std.perf.heap_allocs()`, `std.perf.heap_bytes()`, and `std.perf.buffer_copies()`. These are cumulative per-thread counters, not live RSS. Use `std.perf.now_ns()` for local timings and `black_box()` to keep a result alive.
5. Put `@budget(max_steps: .., max_heap_allocs: .., max_buffer_copies: ..)` on a private test wrapper when a regression budget is useful. Budgets stop inlining, so do not put them on the hot function itself.
6. Re-run the same samply profile and alternate the PTY benchmarks. Use native Blood comparisons only for non-TTY or focused workloads, and verify behavior with the repository tests rather than requiring byte-identical animation output.
7. Build first when a binary is required (`blood build`), then run `blood test` and `python3 -m unittest discover -s tests -v`; the Python PTY tests use `./lolblood`. At the finish, run `blood check` and `blood lint`.

Report confirmed facts separately from hypotheses. Include the exact commands, before/after metrics, profile paths, artifact verification, tests run, and any checks skipped or failed. A single faster wall-time run is not enough evidence for an optimization claim.
