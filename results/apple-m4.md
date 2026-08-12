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

### Widersprueche (nicht geglaettet)

- A/B-Lauf zeigt einen Unterschied bei Decode ms/Tok (-10.4%, Streuungen ueberlappen NICHT, n=3/3), obwohl der Pfad laut Binary-Scan fehlt — Ursache ungeklaert, nicht geglaettet.

### Bestaetigungen (A/B-Ergebnis konsistent mit dem Verdikt)

- Prefill ms/Tok: kein messbarer Unterschied zwischen den Varianten (Streuungen ueberlappen, n=3/3) — der Umschalter ist bei dieser Metrik nachweislich wirkungslos.

**Behebung:** llama.cpp mit `-DGGML_CPU_KLEIDIAI=ON` neu bauen (cmake) oder eine Distribution installieren, die KleidiAI-Microkernel einkompiliert.

## A/B-Messung

> Werte sind Median (Min–Max, n=Laeufe) je Zelle — ein Einzelwert ohne Streuung ist bei einem Messwerkzeug nicht vertretbar. Energie ist eine Gesamtlauf-Zahl (Prefill+Decode kombiniert) — siehe README Methodik.

| Variante | Prefill ms/Tok | Decode ms/Tok | Decode Tok/s | J/Lauf (gesamt) | J/Tok (gesamt) |
|---|---|---|---|---|---|
| ohne KleidiAI-Umschalter (GGML_KLEIDIAI_SME=0) | 31.217 (31.129–43.949, n=3) | 106.704 (99.736–146.747, n=3) | 9.4 (6.8–10.0, n=3) | nicht verfuegbar | nicht verfuegbar |
| mit KleidiAI-Umschalter (GGML_KLEIDIAI_SME=1) | 31.915 (30.002–39.912, n=3) | 95.604 (95.170–97.348, n=3) | 10.5 (10.3–10.5, n=3) | nicht verfuegbar | nicht verfuegbar |

- **ohne KleidiAI-Umschalter (GGML_KLEIDIAI_SME=0):** Energie nicht verfuegbar (nicht verfuegbar (kein sudo — vorher `sudo -v` ausfuehren))
- **mit KleidiAI-Umschalter (GGML_KLEIDIAI_SME=1):** Energie nicht verfuegbar (nicht verfuegbar (kein sudo — vorher `sudo -v` ausfuehren))

## Sanity-Row

- Geplante Laeufe: 6 | Gemessene Laeufe: 6 | OK
- Gezaehlte Token (Kleidoscope, Prefill+Decode): 925 | Runtime-gemeldete Token: 925 | OK

