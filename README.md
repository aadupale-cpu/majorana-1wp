# m4n Factory × Agent OS v3 — Kintsugi Agent Valley

A deterministic coding-agent factory for **Google Colab L4** paired with a 2.5D Washi-Paper & Sumi-e **Kintsugi Agent Valley** live dashboard (`web/valley.html`). Every backend state-machine stage (`foreman.py`), quality gate, HITL merge gate, model hot-swap, watchdog timer, and `evolve.py` reflection rule maps 1-to-1 to a sanctuary landmark and specialist agent.

## Repository Layout

```text
majoranawp/
├── README.md                          # Project overview & quickstart
├── LICENSE                            # MIT License
├── .gitignore                         # Ignores local models, caches & temp artifacts
├── notebooks/
│   └── Majorana-1Fact.ipynb           # Ready-to-run Colab L4 notebook (Cells 0–3)
├── web/
│   └── valley.html                    # Kintsugi Agent Valley UI (Desktop + Mobile + Dry-Run)
├── scripts/
│   └── colab_cell3_app_patch.py       # Drop-in patch for upgrading an existing app.py
└── docs/
    ├── COLAB_GUIDE.md                 # Step-by-step Colab L4 & cross-account Majorana-1 guide
    └── ARCHITECTURE.md                # State machine, HTTP/SSE API contract & UI choreography
```

## Quickstart

### 1. Preview Locally (Standalone Dry-Run Mode)
Open `web/valley.html` directly in any desktop or mobile browser. When `/api/config` is unreachable, the UI automatically enters **DRY-RUN** mode so you can test the entire 6-stage `foreman.py` pipeline, simulated gate-failure retry loop, Proof Packet/diff viewer, HITL Merge Gate, and Evolve reflection without a GPU.

### 2. Run Live on Google Colab L4
1. Upload `notebooks/Majorana-1Fact.ipynb` and `web/valley.html` to your Google Drive folder `My Drive/majoranawp/`.
2. Link **`Majorana-1.gguf`** from your other Google Drive account using either a **Drive Shortcut** (zero-copy) or a **share link** in Cell 0B — see [`docs/COLAB_GUIDE.md`](docs/COLAB_GUIDE.md).
3. Open `Majorana-1Fact.ipynb` in Google Colab with an **L4 GPU** runtime and run Cells `0` through `3` in order.
4. Click the Colab port `8765` link printed at the end of Cell 3 to open your live **Kintsugi Agent Valley** dashboard.

### 3. Push This Repository to GitHub
This folder is pre-initialized as a Git repository on `main`:

```bash
git remote add origin https://github.com/<YOUR_USER>/<YOUR_REPO>.git
git push -u origin main
```

## Documentation
- **[Colab L4 & Cross-Account Majorana-1 Guide](docs/COLAB_GUIDE.md)** — Setup, linking `Majorana-1.gguf` across Google Drive accounts, daily workflow, and troubleshooting.
- **[System Architecture & API Contract](docs/ARCHITECTURE.md)** — `foreman.py` state machine, `events.jsonl` schema, all 16 `app.py` endpoints, Proof-Packet gates, and 2.5D Agent Valley choreography.
