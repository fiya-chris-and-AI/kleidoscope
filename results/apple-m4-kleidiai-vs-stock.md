# Kleidoscope Report — Apple M4

- **Plattform:** macos
- **Fingerprint-Quelle:** sysctl
- **Kommando:** `Stock: llama-cli -m /Users/chris/Projekte/hackathons/Arm-Create/kleidoscope/.models/Llama-3.2-3B-Instruct-Q4_0.gguf -p Explain in a few sentences what makes Arm's CPU architecture different from x86. -n 200 -ngl 0 --no-warmup --single-turn --simple-io --perf -lv 3 | KleidiAI: /Users/chris/Projekte/hackathons/Arm-Create/kleidoscope/.build/llama.cpp/build/bin/llama-cli -m /Users/chris/Projekte/hackathons/Arm-Create/kleidoscope/.models/Llama-3.2-3B-Instruct-Q4_0.gguf -p Explain in a few sentences what makes Arm's CPU architecture different from x86. -n 200 -ngl 0 --no-warmup --single-turn --simple-io --perf -lv 3`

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

**KleidiAI-Binary zeigt einen echten Unterschied**

### Bestaetigungen (A/B-Ergebnis konsistent mit dem Verdikt)

- Prefill ms/Tok: echter Unterschied gemessen — KleidiAI-Binary schneller (-9.4%, Streuungen ueberlappen NICHT, n=3/3).
- Decode ms/Tok: echter Unterschied gemessen — KleidiAI-Binary schneller (-11.5%, Streuungen ueberlappen NICHT, n=3/3).

## A/B-Messung

> Werte sind Median (Min–Max, n=Laeufe) je Zelle — ein Einzelwert ohne Streuung ist bei einem Messwerkzeug nicht vertretbar. Energie ist eine Gesamtlauf-Zahl (Prefill+Decode kombiniert) — siehe README Methodik.

| Variante | Prefill ms/Tok | Decode ms/Tok | Decode Tok/s | J/Lauf (gesamt) | J/Tok (gesamt) |
|---|---|---|---|---|---|
| Stock-Binary (kein KleidiAI kompiliert) | 20.831 (19.943–31.318, n=3) | 67.739 (61.483–91.359, n=3) | 14.8 (10.9–16.3, n=3) | nicht verfuegbar | nicht verfuegbar |
| KleidiAI-Binary (-DGGML_CPU_KLEIDIAI=ON) | 18.873 (17.370–19.454, n=3) | 59.963 (56.598–60.281, n=3) | 16.7 (16.6–17.7, n=3) | nicht verfuegbar | nicht verfuegbar |

- **Stock-Binary (kein KleidiAI kompiliert):** Energie nicht verfuegbar (powermetrics lieferte keine auswertbaren Power-Samples)
- **KleidiAI-Binary (-DGGML_CPU_KLEIDIAI=ON):** Energie nicht verfuegbar (powermetrics lieferte keine auswertbaren Power-Samples)

## Sanity-Row

- Geplante Laeufe: 6 | Gemessene Laeufe: 6 | OK
- Gezaehlte Token (Kleidoscope, Prefill+Decode): 908 | Runtime-gemeldete Token: 908 | OK

