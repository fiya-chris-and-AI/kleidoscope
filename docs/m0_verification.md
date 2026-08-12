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
