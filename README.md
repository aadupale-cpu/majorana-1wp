# m4n Factory × Agent OS v3 — Kintsugi Agent Valley (v16.6)

A deterministic coding-agent factory for **Google Colab (Free CPU or L4 GPU)** paired with a 2.5D Washi-Paper & Sumi-e **Kintsugi Agent Valley** live dashboard (`web/valley.html`). Every backend stage (`Shiranui INJECT → Baiken CODE → Yuzuriha GATE → Ahri INSPECT → Ink Mai HITL → Auto-GitHub MERGE`) maps 1-to-1 to a sanctuary landmark, live speech bubble, and specialist agent.

> **New in v16.6:** Read the illustrated **[m4n Agent Valley Kid's Picture Guide — 3rd Edition (with Appendix A Brain-Switching Cheat Sheet)](./m4n_Factory_v16_6_Kids_Guide_3rd_Edition_with_Appendix.pdf)** right in the root of `main`.

## What's New in v16.6
- **1M-Context NVIDIA NIM Nemotron Brain (Free CPU Mode):** Switch with one click in the top-left model dropdown between `nvidia/nemotron-3-ultra-550b-a55b` (1M context), `nvidia/nemotron-3.5-super-vl-120b-a12b`, `nvidia/nemotron-3.5-lightning-30b-a3b`, and local Colab L4 `majorana-1`. Runs on a **free CPU Colab runtime** with zero GPU credits when using NIM.
- **6-Phase Spec-First Assembly Line:** Shiranui writes `mission.md`, `standards/index.yml`, and `plan.md` first; Baiken edits cleanly with `patch_file` (`4096` max tokens, `24k` `read_file`); Yuzuriha runs deterministic syntax/test gates; Ahri audits the real `git diff` and logs lessons to `AGENTS_LEARNED.md`; Ink Mai pauses at the Torii gate for human-in-the-loop (HITL) merge approval.
- **`+ New` Project Creator & Secret-Safe Auto-GitHub Push:** Scaffold fresh `HTML / Vanilla JS`, `Python CLI`, `Vite + React`, `Godot 4 Mono`, or `Blank` repos (persisted in `repos.json`), default to **Private**, and auto-push via an in-memory `GITHUB_TOKEN` header (never saved to `.git/config` or Drive).
- **`Files` Explorer & Sandboxed Live HTML Preview:** Browse project trees, make quick inline edits (`Save File`), push manually (`Push GitHub`), and preview any `.html` file live inside `/preview/<repo>/<path>` or a full-screen New Tab.
- **Live Radar & 60-Second Anti-Hang Shield:** Bottom-left step/thinking progress bar with red `LOOP DETECTED` trigger, live 25-event Character Inspector stream backfill, instant dev-server blocklist (`npm run dev`, `http.server`), and 60s SIGKILL command guard with 10s heartbeats.

## Repository Layout

```text
majorana-1wp/
├── README.md                                                 # v16.6 overview, quickstart & daily routines
├── m4n_Factory_v16_6_Kids_Guide_3rd_Edition_with_Appendix.pdf # Illustrated 6-page Kid's Guide + Appendix A
├── LICENSE                                                   # MIT License
├── .gitignore                                                # Ignores local models, caches & temp artifacts
├── notebooks/
│   ├── Majorana-1Fact_v16_Clean.ipynb                        # Clean v16.6 Colab launcher (L4 or Free CPU)
│   └── Pull_Ajad_Vibes_and_Push_Majorana_v16_6.ipynb              # One-click Drive repo pull & GitHub push helper
├── factory/
│   ├── majorana_brain.py                                     # v16.6 multi-agent brain (NIM 1M + local L4 + patch_file)
│   └── web/
│       ├── app_v16.py                                        # v16.6 HTTP/SSE server, +New, Files, /preview & GitHub push
│       └── valley_v16.html                                   # v16.6 Kintsugi Agent Valley dashboard
├── web/
│   └── valley.html                                           # Standalone mirror of the v16.6 dashboard (Dry-Run capable)
└── docs/
    ├── COLAB_GUIDE.md                                        # Colab L4 & cross-account Majorana-1 setup guide
    └── ARCHITECTURE.md                                       # State machine, HTTP/SSE API contract & UI choreography
```

## Day-to-Day Colab Quickstart (`Majorana-1Fact_v16_Clean.ipynb`)

Add `NVIDIA_API_KEY` and `GITHUB_TOKEN` in **Colab Secrets** (left sidebar key icon). You never need to run **Cell 2** after first-time setup.

| Mode | Colab Runtime | Cells to Run | Top-Left Model Dropdown |
| :--- | :--- | :--- | :--- |
| **Cloud Nemotron 1M (Zero GPU Cost)** | **CPU (Free)** | **Cell 1 → Cell 4** *(skip Cell 2 & Cell 3)* | `Nemotron 3 Ultra 550B (NIM 1M)` |
| **Local Majorana-1 (Offline GPU)** | **L4 GPU** | **Cell 1 → Cell 3 → Cell 4** *(skip Cell 2)* | `majorana-1 (Local L4 GGUF)` |

- **Switching mid-session (L4 → Nemotron):** No restart needed—just change the top-left model dropdown inside Agent Valley.
- **Switching mid-session (CPU → Majorana-1):** Change Colab runtime to **L4 GPU** and run **Cells 1 → 3 → 4** (all repos, proofs, and `AGENTS_LEARNED.md` stay safely on Cold Google Drive).

## Documentation
- **[Kid's Picture Guide — 3rd Edition (PDF)](./m4n_Factory_v16_6_Kids_Guide_3rd_Edition_with_Appendix.pdf)** — Plain-language illustrated walkthrough of v16.6 + Appendix A day-to-day brain switching.
- **[Colab L4 & Cross-Account Majorana-1 Guide](docs/COLAB_GUIDE.md)** — Linking `Majorana-1.gguf` across Google Drive accounts and troubleshooting.
- **[System Architecture & API Contract](docs/ARCHITECTURE.md)** — State machine, `events.jsonl` schema, HTTP/SSE endpoints, and 2.5D Agent Valley choreography.
