# Colab L4 User Guide (Including Cross-Account `Majorana-1.gguf`)

This guide walks through running `notebooks/Majorana-1Fact.ipynb` on Google Colab L4 when your **`Majorana-1.gguf`** weights live on a **different Google Drive account** from the account running Colab.

---

## 1. Prerequisites
- A Google Colab runtime set to **L4 GPU** (`Runtime → Change runtime type → L4 GPU`).
- This folder (`majoranawp`) placed in `My Drive/majoranawp/` on your Colab Google account containing:
  - `Majorana-1Fact.ipynb`
  - `valley.html`

---

## 2. Linking `Majorana-1.gguf` from Your Other Google Drive Account

Choose **Option A** (fastest, zero duplicate Drive storage) or **Option B** (quick share-link download to Colab's local SSD).

### Option A: Zero-Copy Google Drive Shortcut (Recommended)
1. Sign into the **other Google Drive account** that holds `Majorana-1.gguf`.
2. Right-click `Majorana-1.gguf` → **Share** → add your **Colab Google account** email as **Viewer** (or **Editor**).
3. Switch to your **Colab Google account** in Google Drive and open **Shared with me**.
4. Right-click `Majorana-1.gguf` → **Organize → Add shortcut**.
5. Choose **My Drive → `majoranawp`** and click **Add**.
6. When you run **Cell 0B**, the notebook automatically detects `/content/drive/MyDrive/majoranawp/Majorana-1.gguf`, symlinks it into `colab_agent_workspace/models/Majorana-1.gguf`, and copies it to fast local SSD (`/content/hot/models/`) when Cell 2A starts `llama-server`.

### Option B: Direct Share Link via `gdown` (No Shortcut Needed)
1. In your **other Google Drive account**, right-click `Majorana-1.gguf` → **Share** → set General Access to **Anyone with the link** (Viewer) and copy the link.
2. Open **Cell 0B** in `Majorana-1Fact.ipynb` and paste the URL into:
   ```bash
   OTHER_DRIVE_SHARE_URL="https://drive.google.com/file/d/YOUR_FILE_ID/view?usp=sharing"
   ```
3. Run **Cell 0B**. It downloads `Majorana-1.gguf` straight onto Colab's local SSD (`/content/hot/models/Majorana-1.gguf`) so it does not consume Drive quota on your Colab account.

---

## 3. Running the Notebook Step by Step

| Cell | Purpose | Run Frequency |
| --- | --- | --- |
| **Cell 0** | Mounts Google Drive + verifies L4 GPU (`sm_89`), CUDA version, and Node.js | Every new Colab session |
| **Cell 0B** | Stages `Majorana-1.gguf` (from shortcut or `gdown`) and copies `valley.html` to `factory/web/` | Every new Colab session |
| **Cell 1A** | Writes `models.json` and `repos.json` (edit your GitHub repo URLs here) | Once, or when adding repos/models |
| **Cell 1B** | Bootstraps `/content/hot/` SSD workspace, `pnpm` store, and `sync_repo.sh` | Every new Colab session |
| **Cell 1C** | Installs global Agent OS v3 profiles (`vite-react`, `static-web`, `godot-csharp`) + holdout eval | Once |
| **Cell 2A** | Restores/builds CUDA-matched `llama-mach` / `llama-stock` / `vllm` and launches LLM on `:11434` | Every new Colab session |
| **Cell 2B** | Installs Proof-Packet quality gates (`vite_react_gate.sh`, `static_web_gate.sh`, `godot_gate.sh`) | Once |
| **Cell 2C** | Writes `foreman.py` deterministic state machine | Once |
| **Cell 2E** | Writes `evolve.py` offline failure reflection engine | Once |
| **Cell 3** | Writes `factory/web/app.py`, starts port `8765`, and opens the Kintsugi Agent Valley UI | Every new Colab session |

---

## 4. Using the Kintsugi Agent Valley Dashboard

1. **Top HUD Bar:**
   - **Connection Pill:** Shows `LIVE :8765` (green) when connected to Colab SSE, or `DRY-RUN` (gold) when opened offline.
   - **Model Hot-Swap:** Switch between `majorana-1`, `custom-gguf-template`, and `qwen-coder-7b-awq` on `:11434` via `Swap`.
   - **L4 Watchdog (`L4 15:00`):** Displays the 15-minute idle countdown; click it anytime to ping `/api/watchdog/ping` and reset the timer.
   - **Evolve:** Runs `evolve.py` to synthesize `AGENTS_LEARNED.md` guardrails from recent failures.
2. **Build Tab:** Pick your target repository and Agent OS profile, optionally shape a new spec (`POST /api/agent-os/shape`), select standards to inject, and click **Dispatch to Foreman**.
3. **Runs & Gate Tab:** Watch live `events.jsonl` telemetry stream in real time. When a run passes the Quality Gate and LLM Inspector, the **Mandatory Merge Gate (HITL)** card opens with the Proof Packet JSON and `git diff`. Click **Approve & Merge** (runs `sync_repo.sh push` to Cold Drive) or **Reject**.
4. **Agent OS Tab:** Edit `index.yml`, `mission.md`, `tech-stack.md`, or active spec `plan.md` directly and save to Cold Drive, or review and apply pending `evolve.py` proposals.

---

## 5. Troubleshooting

- **UI shows `DRY-RUN` instead of `LIVE :8765`:** Make sure you opened the page via Colab's port `8765` proxy link from Cell 3 rather than opening `valley.html` as a local `file://` page.
- **`Majorana-1.gguf` not found in Cell 2A:** Confirm the shortcut filename in `My Drive/majoranawp/` is exactly `Majorana-1.gguf`, or re-run Cell 0B with `OTHER_DRIVE_SHARE_URL` set.
- **LLM Server fails to start:** Inspect `/content/llm_server.log` (`!tail -n 50 /content/llm_server.log`). If switching CUDA versions on a new Colab image, Cell 2A automatically detects `libcudart` mismatches and rebuilds the engine bundle.
