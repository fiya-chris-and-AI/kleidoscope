# Kleidoscope Report — Apple M4

- **Plattform:** macos
- **Fingerprint-Quelle:** sysctl
- **Kommando:** `Stock: /Users/chris/Projekte/hackathons/Arm-Create/kleidoscope/.build/llama.cpp/build-nokleidi/bin/llama-cli -m /Users/chris/Projekte/hackathons/Arm-Create/kleidoscope/.models/Llama-3.2-3B-Instruct-Q4_0.gguf -p Explain in a few sentences what makes Arm's CPU architecture different from x86. -n 200 -ngl 0 --no-warmup --single-turn --simple-io --perf -lv 3 | KleidiAI: /Users/chris/Projekte/hackathons/Arm-Create/kleidoscope/.build/llama.cpp/build/bin/llama-cli -m /Users/chris/Projekte/hackathons/Arm-Create/kleidoscope/.models/Llama-3.2-3B-Instruct-Q4_0.gguf -p Explain in a few sentences what makes Arm's CPU architecture different from x86. -n 200 -ngl 0 --no-warmup --single-turn --simple-io --perf -lv 3`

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

**kein messbarer Unterschied trotz kompiliertem KleidiAI-Pfad**

### Bestaetigungen (A/B-Ergebnis konsistent mit dem Verdikt)

- Prefill ms/Tok: kein messbarer Unterschied (Streuungen ueberlappen, n=3/3) — der kompilierte Pfad zeigt bei dieser Metrik keine Wirkung.
- Decode ms/Tok: kein messbarer Unterschied (Streuungen ueberlappen, n=3/3) — der kompilierte Pfad zeigt bei dieser Metrik keine Wirkung.

## A/B-Messung

> Werte sind Median (Min–Max, n=Laeufe) je Zelle — ein Einzelwert ohne Streuung ist bei einem Messwerkzeug nicht vertretbar. Energie ist eine Gesamtlauf-Zahl (Prefill+Decode kombiniert) — siehe README Methodik.

| Variante | Prefill ms/Tok | Decode ms/Tok | Decode Tok/s | J/Lauf (gesamt) | J/Tok (gesamt) |
|---|---|---|---|---|---|
| Stock-Binary (kein KleidiAI kompiliert) | 16.492 (16.169–19.650, n=3) | 49.987 (48.644–50.396, n=3) | 20.0 (19.8–20.6, n=3) | 69.489 (68.090–75.188, n=3) | 0.45417 (0.43969–0.47951, n=3) |
| KleidiAI-Binary (-DGGML_CPU_KLEIDIAI=ON) | 16.877 (16.008–17.448, n=3) | 52.649 (52.096–52.865, n=3) | 19.0 (18.9–19.2, n=3) | 74.953 (72.645–80.783, n=3) | 0.53811 (0.51129–0.56356, n=3) |


## Sanity-Row

- Geplante Laeufe: 6 | Gemessene Laeufe: 6 | OK
- Gezaehlte Token (Kleidoscope, Prefill+Decode): 892 | Runtime-gemeldete Token: 892 | OK
- Energie-Sample-Abdeckung: 57.0s erfasst | 104.1s Laufzeit (45% Luecke ueber 6 Laeufe) | Abweichung

