# Kleidoscope Report — Apple M4

- **Plattform:** macos
- **Fingerprint-Quelle:** sysctl
- **Kommando:** `llama-cli -m .models/Llama-3.2-3B-Instruct-Q4_0.gguf -p Explain in a few sentences what makes Arm's CPU architecture different from x86. -n 200 -ngl 0 --no-warmup --single-turn --simple-io --perf -lv 3`

## ISA-Fingerabdruck

| Feature | Verfuegbar |
|---|---|
| SME | ja |
| SME2 | ja |
| SME2p1 | nein |
| I8MM | ja |
| DotProd | ja |
| BF16 | ja |
| FP16 | ja |
| SVL | 64 Byte |

## Verdikt

**verfuegbar, aber ungenutzt**

**Behebung:** llama.cpp mit `-DGGML_CPU_KLEIDIAI=ON` neu bauen (cmake) oder eine Distribution installieren, die KleidiAI-Microkernel einkompiliert.

## A/B-Messung

> Energie ist eine Gesamtlauf-Zahl (Prefill+Decode kombiniert) — siehe README Methodik.

| Variante | Prefill ms/Tok | Decode ms/Tok | Decode Tok/s | J/Lauf (gesamt) | J/Tok (gesamt) |
|---|---|---|---|---|---|
| ohne KleidiAI-Umschalter (GGML_KLEIDIAI_SME=0) | 30.777 | 87.906 | 11.4 | nicht verfuegbar | nicht verfuegbar |
| mit KleidiAI-Umschalter (GGML_KLEIDIAI_SME=1) | 24.097 | 80.806 | 12.4 | nicht verfuegbar | nicht verfuegbar |

- **ohne KleidiAI-Umschalter (GGML_KLEIDIAI_SME=0):** Energie nicht verfuegbar (nicht verfuegbar (kein sudo — vorher `sudo -v` ausfuehren))
- **mit KleidiAI-Umschalter (GGML_KLEIDIAI_SME=1):** Energie nicht verfuegbar (nicht verfuegbar (kein sudo — vorher `sudo -v` ausfuehren))

## Sanity-Row

- Geplante Laeufe: 6 | Gemessene Laeufe: 6 | OK
- Gezaehlte Token (Kleidoscope, Prefill+Decode): 932 | Runtime-gemeldete Token: 932 | OK

