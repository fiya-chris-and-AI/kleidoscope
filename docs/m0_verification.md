# M0 — Hypothesis Verification

**Date:** 2026-08-12 (build machine: Apple M4, macOS, `Darwin 25.4.0`)

## Result: Hypothesis CONFIRMED

`brew install llama.cpp` (version 10360, build `48d22e295`, built with AppleClang) produces a
`llama-cli` binary with **no `kleidi` string anywhere** in the binary or its shared library
(`strings llama-cli | grep -i kleidi` → empty; same for `libllama-cli-impl.dylib`).

This means: the Homebrew build was **not** compiled with `-DGGML_CPU_KLEIDIAI=ON`. On a machine
that reports `FEAT_SME2=1` (this M4 does — see below), the optimized SME2 microkernel path is
categorically absent from the binary, not merely unused at runtime. Beat 3 of the demo script
("SME2 verfügbar — nicht genutzt") is therefore a true statement about this exact binary, not a
staged one.

**Consequence:** No narrative swap needed. Demo proceeds as scripted (Beat 3 = the reveal).

## Side finding: Metal is available as a device

`llama-cli --list-devices` reports:
```
BLAS: Accelerate (0 MiB, 0 MiB free)
MTL0: Apple M4 (12124 MiB, 12123 MiB free)
```

By default, llama.cpp offloads layers to Metal (GPU) when available. For the CPU-dispatch
question (SME2/i8mm/dotprod) to be meaningful at all, runs MUST force CPU-only execution via
`-ngl 0` (zero GPU layers offloaded). Kleidoscope's `llama-cpp` preset (F7) sets this
automatically and documents why.

## Raw fingerprint data (this machine)

```
hw.optional.arm.FEAT_DotProd: 1
hw.optional.arm.FEAT_BF16: 1
hw.optional.arm.FEAT_I8MM: 1
hw.optional.arm.FEAT_FP16: 1
hw.optional.arm.FEAT_SME: 1
hw.optional.arm.FEAT_SME2: 1
hw.optional.arm.FEAT_SME2p1: 0
hw.optional.arm.sme_max_svl_b: 64
machdep.cpu.brand_string: Apple M4
```

## Energy sampler: why `powermetrics -n 0` (kill-on-stop) doesn't work

**Date:** 2026-08-13 (same build machine)

The obvious way to sample power for the duration of an arbitrary measured
call is one `powermetrics -n 0` (run-until-killed) process, started before
the call and killed right after. Measured against real `sudo`, that design
produces **zero usable samples on every run** — confirmed across four
different ways of ending the process, all byte-identical:

| Invocation | How it was ended | Output |
|---|---|---|
| `powermetrics --samplers cpu_power -i 200 -n 5 -o F` | exits on its own (`-n 5`, not killed) | **18,559 B, 5× `CPU Power:`, 5× `Combined Power`** |
| `powermetrics --samplers cpu_power -i 200 -n 0 -o F` | SIGTERM to `sudo` | 97 B, 0 matches |
| same | SIGINT to `sudo` | 97 B, 0 matches |
| same | SIGINT to the `powermetrics` child directly (via `pgrep`) | 97 B, 0 matches |
| same, no `-o`, stdout piped | SIGTERM | 97 B, 0 matches |

Four different termination methods, identical result: termination method is
not the variable. The variable is `-n 0` itself — it buffers all sample
output internally and only writes it out on a clean, self-initiated exit.
Killing it at any point, by any signal, to either process in the `sudo`
chain, discards everything it had already sampled.

**Fix:** run finite, self-terminating chunks (`-n N`, N>0) back to back on a
background thread instead of one long-running process. Each chunk exits on
its own and flushes its output; the regexes then run once over every
completed chunk's concatenated text. The chunk in flight when the measured
call ends is discarded rather than killed — killing it would reproduce the
exact data loss shown above.

## Energy sampler: chunk-length trade-off (design math, not yet re-measured)

Every completed chunk costs a fixed process-start overhead before its first
real sample — measured live during the first working run of the chunked
sampler at **~0.8s per chunk** (6 runs of a ~17.4s llama-cli invocation
each, 1s chunks, 57.0s of samples flushed against 104.1s of total wall
time → 45% of wall time uncovered). The chunk in flight at stop time is
discarded whole, so a longer chunk also means a larger average loss at the
end of the run. Neither cost can be eliminated within the "always let a
chunk finish naturally" constraint established above; a fixed chunk length
only trades one cost for the other.

Modeling total loss for a fixed chunk length `T` over a run of length `L`,
with per-chunk overhead `c` ≈ 0.8s: `loss(T) ≈ L·c/(T+c) + (T+c)/2`. This is
minimized at `T+c ≈ √(2·L·c)`, which for `L ≈ 17.4s` gives `T ≈ 4.5s` and a
theoretical floor of **~30% loss** — an improvement over the measured 45%,
but only for runs in roughly that length range; a fixed 4.5s chunk would
make a 5-second run report `UNAVAILABLE_NO_SAMPLES` outright (its first
chunk alone wouldn't finish before the run does).

The shipped fix (`energy/macos.py`, `_next_chunk_samples`) instead doubles
chunk length each round — 1s, 2s, 4s, 5s, capped at 5s — so short runs keep
the same ~1s-chunk behavior that was already measured working (no
regression), while runs that keep going amortize the per-chunk overhead
down as chunks grow. Worked example at `L=17.4s`, `c=0.8s`: chunks of
1/2/4/5s complete (12.0s sampled, 15.2s wall spent), the next 5s chunk is
in flight when the run ends and is discarded (2.2s lost) →
**modeled ≈69% coverage (31% gap)**, versus the measured 55% coverage
(45% gap) of the fixed 1s-chunk version it replaces.

**Not yet re-measured against real `sudo`.** The modeled figure above is
arithmetic, not a live sample, and this tool doesn't get to call a number
verified until it's actually been measured — that standard applies to this
document as much as to the tool itself. Nicht live verifiziert — der
Wiederholungslauf fiel dem Scope-Cut zum Opfer, der eingecheckte Report
(`results/apple-m4-kleidiai-on-vs-off.md`) stammt von der Vorgaengerversion
des Samplers (fixe 1s-Haeppchen, gemessene 45% Luecke), nicht vom
Doubling-Backoff oben.
