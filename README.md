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
$ python3 -m kleidoscope verdict -- llama-cli
$ python3 -m kleidoscope run --preset llama-cpp -- llama-cli -m your-model.gguf -p "..."
```

## Two minutes to your first result

No installation beyond what your platform already has. Python 3.9+ standard
library only — no pip packages, no Rust, no npm.

```bash
git clone https://github.com/fiya-chris-and-AI/kleidoscope.git
cd kleidoscope
python3 -m kleidoscope probe                              # ISA fingerprint only, <1 second
python3 -m kleidoscope verdict -- llama-cli                # fingerprint + binary scan -> Verdikt, <1 second, no model needed
python3 -m kleidoscope run --preset llama-cpp -- \
    llama-cli -m your-model.gguf -p "your prompt"          # full A/B measurement, see timing note below
```

**Three commands, three speeds — pick the one that answers your question:**
`probe` and `verdict` are both near-instant, because the *verdict* — did the
optimized path get compiled in at all? — depends only on the binary and the
hardware, never on which model you load. `verdict` needs `cmd[0]` (e.g.
`llama-cli`) to exist on PATH; it does not need `-m` or any model file.

**`run`, on the other hand, is measuring actual inference, and that is NOT a
two-minute operation against a real multi-GB GGUF model** (this README used
to overclaim "two minutes" for `run` as well, and got corrected once
actually measured — the same measure-don't-assume standard the tool holds
itself to applies to its own docs). `llama-cli` has no persistent
server mode, so it reloads the entire model from disk on every invocation.
Measured on this project's own Apple M4 build machine: ~25–50s of pure
model-load time per invocation against the demo's 1.9GB model, before any
generation happens. `run`'s default is `--runs 1` (1 discarded warmup + 1
measured run × 2 env variants = 4 invocations) specifically to stay close to
the two-minute target — at the cost of not being able to report a spread
(see Methodik). Pass `--full` for a dispersion-backed result (3 runs per
variant, 8 invocations, several minutes) when you want a number you can
trust the noise-floor of. The checked-in
[reference reports](#reference-results) exist precisely so you don't have to
wait for a live `--full` run to see one.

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
3. **A/B plausibility** — did toggling `GGML_KLEIDIAI_SME=0/1` change a
   metric (prefill or decode) by more than the run-to-run spread already
   shows on its own? This is a range-overlap check against each variant's
   own min–max, not a flat percentage on two averages — a 20%+ gap between
   two 3-run medians is well within noise for a timing measurement, and
   treating it as a real difference without checking dispersion first was
   an actual bug an earlier version of this tool had.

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
that trust the first time it smooths over a contradiction. When an A/B
comparison instead shows *no* real difference (the two variants' ranges
overlap), that's printed under **Bestaetigungen** — a null result that's
*consistent* with the verdict, not a contradiction of it, and is reported
as its own explicit line rather than silently absorbed into "no news."

## Report fields

- **ISA-Fingerabdruck** — SME, SME2, I8MM, DotProd, BF16, FP16, each `ja` /
  `nein` / `nicht messbar`. `nicht messbar` means the platform couldn't
  answer the question (e.g. an old kernel) — it is never silently treated
  as `nein`.
- **Verdikt** + **Widersprueche** + **Bestaetigungen** — see above.
- **A/B-Messung** — one row per environment variant (`GGML_KLEIDIAI_SME=0`
  vs `=1`). Every cell is `median (min–max, n=runs)`, never a bare number —
  at `--runs 1` (the default) there's only one sample, so the cell reads
  `n=1, Streuung nicht berechenbar` instead of pretending a single run has
  the same footing as a spread-backed one. Prefill and decode are reported
  **separately** — they have very different cost profiles per token, and
  collapsing them into one number is the exact mistake this project's own
  methodology contract forbids (see Methodik).
- **Sanity-Row** — planned vs. measured run count, and Kleidoscope's own
  counted token total vs. the token total the runtime itself reported. Any
  mismatch is shown, not hidden.

## Methodik (offengelegt)

- **Warmup:** the first run of every environment variant is discarded
  before any averaging. This absorbs cold-cache/JIT-style effects the model
  loader itself has.
- **Runs:** 1 per variant by default (target: stay under ~2 minutes)
  — at n=1 there is no spread to report, and the report says so
  explicitly rather than showing a number that looks as solid as a 3-run
  median. Pass `--full` for 3 runs per variant, or `--runs N` for any
  specific count. Every table cell is `median (min–max, n=N)`.
- **Dispersion, not just an average:** a difference between two variants is
  only called a real (if still small-n) effect when their observed ranges
  don't overlap AND the median delta clears a threshold — both conditions,
  not either alone. A 20%+ gap between two medians from 3 runs each is
  common noise for a timing measurement; only a non-overlapping range is
  treated as evidence of an actual difference. See Verdikt section above.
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

Checked-in reports from real devices — every number below traces back to a
committed report file, not a claim.

Three Apple M4 reports exist, each answering a different question — reading
them as one continuous "M4 result" would overclaim:

| Report | Compares | What it actually answers |
|---|---|---|
| [results/apple-m4.md](results/apple-m4.md) ([.json](results/apple-m4.json)) | `GGML_KLEIDIAI_SME=0/1` on a binary **without** compiled-in KleidiAI code | Nothing — the toggle can't switch a code path that isn't there. Kept as a worked example of the tool correctly reporting a null result. |
| [results/apple-m4-kleidiai-vs-stock.md](results/apple-m4-kleidiai-vs-stock.md) ([.json](results/apple-m4-kleidiai-vs-stock.json)) | Homebrew binary vs. a from-source build | Confounded: two different llama.cpp source states and two compiler patch levels differ at once. Valid as "what changes if you build it yourself" — **not** as evidence about KleidiAI specifically. |
| [results/apple-m4-kleidiai-on-vs-off.md](results/apple-m4-kleidiai-on-vs-off.md) ([.json](results/apple-m4-kleidiai-on-vs-off.json)) | OFF-build vs. ON-build, **same source tree, same compiler** | The only comparison of the three where `-DGGML_CPU_KLEIDIAI` is the sole varying axis. |

Device ladder — depth varies per device, and that's disclosed rather than
flattened into one table shape:

| Device | ISA | Verdikt | Tiefe |
|---|---|---|---|
| Apple M4 (macOS) | `FEAT_SME2=1`, SVL=64B | verfuegbar, aber ungenutzt | volle A/B-Messung inkl. J/Token |
| T Phone 3 (Android, `parrot`) | DotProd ja, SME2 nein, I8MM nein | kein SME2-Pfad vorhanden | Fingerprint only — no on-device inference run was performed within the hackathon window. |

**Methodik-Hinweis (Energie):** die J/Token-Zahlen in
`apple-m4-kleidiai-on-vs-off.md` stammen aus der Vorgaenger-Version des
Energie-Samplers (durchgehende 1s-Haeppchen, ~45% Sampling-Luecke zwischen
den Haeppchen). Der aktuelle Sampler (Doubling-Backoff, kleinere Luecke)
ist seitdem im Code, aber es wurde kein Report damit neu erzeugt — die
J/Token-Werte oben sind real gemessen, aber mit dem aelteren, luecken-
reicheren Sampler.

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
