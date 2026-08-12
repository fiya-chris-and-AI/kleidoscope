# Kleidoscope

A measurement instrument for on-device AI on Arm. It answers three questions
about any inference workload that today nobody can answer without grepping
logs: **which Arm ISA path did it actually take? What did that cost in
milliseconds and joules per token? What's sitting there unused?**

KleidiAI's promise is "no code changes required" — SME2 microkernels get
dispatched automatically at runtime. That's exactly why nobody has a way to
check whether it happened. The officially documented verification path is a
`grep` for `CPU_KLEIDIAI` in a startup log. That's not an instrument, that's
a rumor with a line number.

```
$ python3 kleidoscope run --preset llama-cpp -- llama-cli -m your-model.gguf -p "..."
```

## Two minutes to your first fingerprint

No installation beyond what your platform already has. Python 3.9+ standard
library only — no pip packages, no Rust, no npm.

```bash
git clone https://github.com/fiya-chris-and-AI/kleidoscope.git
cd kleidoscope
python3 -m kleidoscope probe                              # ISA fingerprint only, ~1 second
python3 -m kleidoscope run --preset llama-cpp -- \
    llama-cli -m your-model.gguf -p "your prompt"          # full A/B measurement, see timing note below
```

**Timing, measured honestly (Prinzip 1 applies to this README too):**
`probe` alone is near-instant. A full `run` against a real multi-GB GGUF
model is NOT a two-minute operation — `llama-cli` has no persistent server
mode, so it reloads the entire model from disk on every single invocation,
and the default `run` triggers 8 of them (1 discarded warmup + 3 measured
runs, × 2 env variants). Measured on this project's own Apple M4 build
machine: ~25s of pure model-load time per invocation against the demo's
1.9GB model, before any generation happens — a structural floor of several
minutes for the full default matrix, not seconds. `python3 -m kleidoscope
run --preset llama-cpp --runs 1 -- ...` roughly halves the invocation count
if you want a faster (still real, still warmup-discarded) result. The
checked-in [reference reports](#reference-results) exist precisely so you
don't have to wait for a live run to see real numbers.

Two artifacts land in your working directory: `kleidoscope-report.md`
(readable, pastes straight into a GitHub issue or PR) and
`kleidoscope-report.json` (the same data, machine-readable).

### Platform setup

**macOS** — nothing extra required for the fingerprint or A/B timing. Energy
sampling needs `powermetrics`, which needs root:
```bash
sudo -v   # cache credentials once per session before running kleidoscope
```
Without cached sudo, energy fields read `nicht verfuegbar (kein sudo)` —
Kleidoscope degrades visibly, it never invents a number.

**Linux / Arm64** — nothing extra required. ISA features are read via
`getauxval(AT_HWCAP/AT_HWCAP2)`; on kernels where that's unavailable,
Kleidoscope falls back to parsing `/proc/cpuinfo`'s `Features` line.

**Android** — install `adb` (`brew install android-platform-tools` or your
distro's equivalent), enable USB debugging on the device, connect it, then
add `--device android` to either subcommand:
```bash
python3 -m kleidoscope probe --device android
python3 -m kleidoscope run --device android -- <command to run on-device>
```
Energy sampling reads `current_now`/`voltage_now` from
`/sys/class/power_supply/battery/` over `adb shell` and refuses to measure
while the device is charging (a charging current isn't an inference cost —
see Methodik below).

## How to read the Verdikt

Kleidoscope's core question — "did the optimized path actually run?" — gets
answered from three independent pieces of evidence, not one:

1. **Binary scan** — does the executable contain a KleidiAI string marker at all?
2. **Log signature** — did the run itself print `CPU_KLEIDIAI` (the
   documented but thin verification path)?
3. **A/B plausibility** — did toggling `GGML_KLEIDIAI_SME=0/1` change decode
   throughput by more than measurement noise?

The verdict line is one of:

| Verdikt | Meaning |
|---|---|
| `genutzt` | The path is in the binary and confirmed active (log signature, or a corroborated A/B difference). |
| `verfuegbar, aber ungenutzt` | The hardware supports the feature (per the ISA fingerprint), but the binary doesn't contain the optimized path. This is llama.cpp built without `-DGGML_CPU_KLEIDIAI=ON` on SME2 hardware — the exact gap this tool exists to close. |
| `nicht verfuegbar` | Neither the hardware nor the binary support the path. |
| `nicht pruefbar` | The binary couldn't be read, or the hardware's feature status is itself unmeasurable — Kleidoscope says so instead of guessing. |

When the three evidence sources disagree, the disagreement is printed under
**Widersprueche** verbatim — never resolved by picking the majority or
averaging it away. A tool whose entire purpose is trustworthy numbers loses
that trust the first time it smooths over a contradiction.

## Report fields

- **ISA-Fingerabdruck** — SME, SME2, I8MM, DotProd, BF16, FP16, each `ja` /
  `nein` / `nicht messbar`. `nicht messbar` means the platform couldn't
  answer the question (e.g. an old kernel) — it is never silently treated
  as `nein`.
- **Verdikt** + **Widersprueche** — see above.
- **A/B-Messung** — one row per environment variant (`GGML_KLEIDIAI_SME=0`
  vs `=1`), each averaged over the configured number of runs (default 3,
  first run per variant always discarded as warmup). Prefill and decode are
  reported **separately** — they have very different cost profiles per
  token, and collapsing them into one number is the exact mistake this
  project's own methodology contract forbids (see Methodik).
- **Sanity-Row** — planned vs. measured run count, and Kleidoscope's own
  counted token total vs. the token total the runtime itself reported. Any
  mismatch is shown, not hidden.

## Methodik (offengelegt)

- **Warmup:** the first run of every environment variant is discarded
  before any averaging. This absorbs cold-cache/JIT-style effects the model
  loader itself has.
- **Runs:** 3 by default (`--runs N` to change), median/average taken over
  the kept runs.
- **What's counted:** prefill tokens and decode tokens come from
  llama.cpp's own `slot print_timing` log line (`prompt eval time` /
  `eval time`), not from counting Kleidoscope's own guess at tokenization —
  the Sanity-Row cross-checks Kleidoscope's sum against the runtime's own
  reported total.
- **Energy is a whole-run number, not phase-split.** Kleidoscope samples
  system power (`powermetrics` on macOS, sysfs current/voltage on Android)
  concurrently with the whole subprocess call and integrates it over
  wall-clock time. It cannot currently attribute that energy to the prefill
  phase vs. the decode phase separately without guessing a timestamp
  boundary inside the subprocess — and guessing is exactly what this tool's
  first principle forbids. Every energy field in the report is labeled
  "gesamt" (combined) for this reason. Splitting it properly (e.g. via a
  server-mode client that can time-stamp phase boundaries itself) is the
  most useful next increment — see Roadmap.
- **Android energy refuses to measure while charging** — `current_now`
  during charge reflects charging current, not inference draw. Kleidoscope
  reports `nicht verfuegbar` rather than a misleading number.
- **CPU path is forced.** The `llama-cpp` preset always adds `-ngl 0`: this
  machine's `llama-cli` lists a Metal device and offloads to GPU by default,
  which would make the whole CPU-dispatch question moot. See
  `docs/m0_verification.md` for how this was found.

## Reference results

Checked-in reports from real devices — every number in this table traces
back to a committed report file, not a claim. All runs use the demo model
(`Llama-3.2-3B-Instruct-Q4_0.gguf`) and the fixed demo prompt.

| Device | ISA highlight | Verdikt | Decode ms/Tok (ohne / mit KleidiAI-Umschalter) | Report |
|---|---|---|---|---|
| Apple M4 (macOS) | `FEAT_SME2=1`, SVL=64B | verfuegbar, aber ungenutzt | 87.906 / 80.806 | [results/apple-m4.md](results/apple-m4.md) · [.json](results/apple-m4.json) |
| Android (ohne SME2) | pending — needs a connected device | | | |
| Neoverse N1 (Hetzner CAX, optional) | pending — nice-to-have, not v1 | | | |

The Apple M4 run above shows **no contradiction** between the three
dispatch-verification evidence sources — the binary-scan result
(no KleidiAI marker) and the A/B decode-time difference (both variants
land within measurement noise of each other, ~8%) agree with each other.
This is a materially cleaner result than the parser's own validation runs
against a 260K-parameter test model, where multi-millisecond timings were
dominated by noise large enough to trigger a flagged contradiction — worth
knowing if you see one on a very small/fast model: it's expected, not a bug.

## Architecture

```
kleidoscope/
  probe/     ISA fingerprint per platform (macOS sysctl, Linux getauxval, Android adb)
  runner/    A/B env-matrix execution, llama.cpp perf-line parser, presets, session orchestration
  energy/    Power sampler per platform behind a shared available()/measure_energy_j() interface
  verdict/   Three-evidence dispatch verification
  report/    Markdown + JSON rendering from one canonical data structure
```

Each platform is a swappable module behind a shared interface — that's also
the roadmap: adding a platform means adding one probe module, one energy
module (or an honest "not implemented" reason), and nothing else.

## Dealbreakers (what this tool will never do)

- No invented, estimated, or rounded-up-for-looks measurement. A missing
  measurement reads `nicht verfuegbar` with a reason, always.
- No percentage without the absolute numbers behind it.
- No pip dependencies, no GUI, no web dashboard.
- No model downloads — Kleidoscope measures, it doesn't fetch.

## License

Apache-2.0 — see [LICENSE](LICENSE).
