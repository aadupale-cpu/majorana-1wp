#!/usr/bin/env python3
"""Majorana-1 Master Brain (v16.6.0): Plan-First Shiranui -> Focused Baiken -> Deterministic Yuzuriha Gate -> Ahri Diff Inspector -> Ink Mai HITL."""
import datetime
import fcntl
import json
import os
import pty
import re
import select
import shlex
import shutil
import signal
import struct
import subprocess
import termios
import time
import urllib.request
import uuid
from pathlib import Path

COLD = Path(os.environ.get("COLD", "/content/drive/MyDrive/colab_agent_workspace"))
HOT = Path(os.environ.get("HOT", "/content/hot"))
EVENTS_LOG = COLD / "runs/events.jsonl"
STATE_DIR = COLD / "runs/state"
LEARNED_MD = COLD / "runs/AGENTS_LEARNED.md"
INBOX_PLAN = COLD / "inbox/latest_plan.md"
STEER_LOG = COLD / "runs/steer.jsonl"

ANSI_RE = re.compile(r"\x1b(?:\[[0-9;?]*[ -/]*[@-~]|\][^\x07]*\x07|[()][A-Z0-9])")

KEY_TOKENS = {
    "<ENTER>": "\n",
    "<CR>": "\r",
    "<TAB>": "\t",
    "<ESC>": "\x1b",
    "<CTRL+C>": "\x03",
    "<CTRL+D>": "\x04",
    "<CTRL+Z>": "\x1a",
    "<UP>": "\x1b[A",
    "<DOWN>": "\x1b[B",
    "<RIGHT>": "\x1b[C",
    "<LEFT>": "\x1b[D",
}

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".godot", ".next", "bin", "obj"}

CHARACTER_PERSONAS = {
    "shiranui": ("Shiranui", "Archive Pagoda planner. Calm, strategic, concise. Turns vague ideas into mission.md, standards/index.yml, and concrete spec plans."),
    "baiken": ("Baiken", "Build Forge coder. Direct, gritty, action-focused. Follows Shiranui's spec checklist to edit files cleanly without wandering."),
    "yuzuriha": ("Yuzuriha", "Auditor Tower verifier. Crisp, factual, zero fluff. Runs deterministic syntax/build/test graders and reports exact exit codes."),
    "ahri": ("Ahri", "Hot SSR Beacon reviewer. Sharp, observant. Audits git diff against the spec plan for bugs and edge cases."),
    "ink_mai": ("Ink Mai", "Dispatch Torii gatekeeper. Careful, protective of main branch. Summarizes diffs and proof packets awaiting Approve & Merge."),
    "majorana": ("Majorana-1", "Master engineering brain coordinating all 5 helpers."),
}


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text).replace("\r\n", "\n").replace("\r", "\n")


def strip_think(text: str) -> str:
    return re.sub(r"<think>[\s\S]*?</think>", "", text or "").strip()


def decode_keys(keys: str) -> str:
    out = keys
    for tok, seq in KEY_TOKENS.items():
        out = out.replace(tok, seq)
    return out


class InteractivePty:
    """Self-contained pseudo-terminal session so Majorana can type into interactive CLIs."""

    def __init__(self, cwd: str, cmd: str, cols: int = 100, rows: int = 28):
        self.pty_id = "pty-" + uuid.uuid4().hex[:8]
        self.cwd = cwd
        self.cmd = cmd
        self.closed = False
        self.exit_code = None
        argv = shlex.split(cmd) if cmd.strip() else [os.environ.get("SHELL") or "/bin/bash"]

        master_fd, slave_fd = pty.openpty()
        try:
            fcntl.ioctl(master_fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        except OSError:
            pass

        pid = os.fork()
        if pid == 0:
            try:
                os.setsid()
                fcntl.ioctl(slave_fd, termios.TIOCSCTTY, 0)
                os.dup2(slave_fd, 0)
                os.dup2(slave_fd, 1)
                os.dup2(slave_fd, 2)
                if slave_fd > 2:
                    os.close(slave_fd)
                os.close(master_fd)
                os.chdir(cwd)
                env = os.environ.copy()
                env.setdefault("TERM", "xterm-256color")
                os.execvp(argv[0], argv)
            except Exception as exc:
                os.write(2, f"[majorana-pty] exec failed: {exc}\n".encode("utf-8"))
                os._exit(127)

        os.close(slave_fd)
        self.pid = pid
        self.master_fd = master_fd
        flags = fcntl.fcntl(master_fd, fcntl.F_GETFL)
        fcntl.fcntl(master_fd, fcntl.F_SETFL, flags | os.O_NONBLOCK)

    def _poll_exit(self):
        if self.exit_code is not None:
            return
        try:
            wpid, status = os.waitpid(self.pid, os.WNOHANG)
            if wpid == self.pid:
                self.exit_code = os.waitstatus_to_exitcode(status)
                self.closed = True
        except ChildProcessError:
            self.closed = True

    def read_for(self, wait_sec: float = 1.5, max_bytes: int = 8192) -> str:
        deadline = time.time() + max(0.2, min(float(wait_sec), 10.0))
        chunks = []
        total = 0
        while time.time() < deadline and total < max_bytes:
            rem = max(0.05, min(0.2, deadline - time.time()))
            try:
                rlist, _, _ = select.select([self.master_fd], [], [], rem)
            except (OSError, ValueError):
                break
            if rlist:
                try:
                    data = os.read(self.master_fd, 4096)
                    if not data:
                        self._poll_exit()
                        break
                    chunks.append(data)
                    total += len(data)
                except BlockingIOError:
                    continue
                except OSError:
                    self._poll_exit()
                    break
            else:
                self._poll_exit()
                if self.closed:
                    break
        self._poll_exit()
        return strip_ansi(b"".join(chunks).decode("utf-8", errors="replace"))[-4000:]

    def send_keys(self, keys: str, wait_sec: float = 1.5) -> str:
        self._poll_exit()
        if self.closed:
            return f"[PTY already exited with code {self.exit_code}]"
        raw = decode_keys(keys).encode("utf-8")
        os.write(self.master_fd, raw)
        return self.read_for(wait_sec=wait_sec)

    def close(self):
        if not self.closed:
            try:
                os.killpg(os.getpgid(self.pid), signal.SIGTERM)
            except OSError:
                try:
                    os.kill(self.pid, signal.SIGTERM)
                except OSError:
                    pass
            time.sleep(0.1)
            self._poll_exit()
        self.closed = True
        try:
            os.close(self.master_fd)
        except OSError:
            pass


def discover_installed_clis() -> str:
    tools = ["git", "python3", "pytest", "node", "npm", "pnpm", "dotnet", "agy", "cline", "jscode", "opencode", "bash"]
    found = [t for t in tools if shutil.which(t)]
    missing = [t for t in tools if t not in found]
    return f"Installed: {', '.join(found) or '(none)'} | Not installed: {', '.join(missing) or '(none)'}"


def emit(stage: str, task_id: str, msg: str, attempt: int = 1, payload: dict = None):
    EVENTS_LOG.parent.mkdir(parents=True, exist_ok=True)
    ev = {
        "ts": datetime.datetime.utcnow().strftime("%H:%M:%S"),
        "stage": stage,
        "task_id": task_id,
        "attempt": attempt,
        "detail": msg,
        "msg": msg,
    }
    if payload:
        ev["payload"] = payload
    with EVENTS_LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(ev, ensure_ascii=False) + "\n")
    print(f"[MAJORANA:{stage}] {task_id}: {msg}", flush=True)


def save_state(task_id: str, data: dict):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    (STATE_DIR / f"{task_id}.json").write_text(json.dumps(data, indent=2), encoding="utf-8")


ACTIVE_MODEL_CFG = COLD / "config/active_model.json"
DEFAULT_NIM_MODEL = "nvidia/nemotron-3-ultra-550b-a55b"
FALLBACK_NIM_MODEL = "nvidia/nemotron-3.5-lightning-30b-a3b"


def get_active_brain() -> dict:
    """Resolve active brain model: active_model.json > BRAIN_MODEL env > Nemotron 3 Ultra (if NVIDIA_API_KEY) > local majorana-1."""
    env_model = os.environ.get("BRAIN_MODEL", "").strip()
    if env_model:
        prov = "nvidia-nim" if "/" in env_model else "local-l4"
        return {"provider": prov, "model": env_model}
    if ACTIVE_MODEL_CFG.exists():
        try:
            cfg = json.loads(ACTIVE_MODEL_CFG.read_text(encoding="utf-8"))
            if cfg.get("model"):
                return {"provider": cfg.get("provider", "nvidia-nim" if "/" in cfg["model"] else "local-l4"), "model": cfg["model"]}
        except Exception:
            pass
    if os.environ.get("NVIDIA_API_KEY", "").strip():
        return {"provider": "nvidia-nim", "model": DEFAULT_NIM_MODEL}
    return {"provider": "local-l4", "model": "majorana-1"}


def call_majorana(messages, max_tokens: int = 4096, temperature: float = 0.2, force_json: bool = False) -> str:
    active = get_active_brain()
    nim_key = os.environ.get("NVIDIA_API_KEY", "").strip()
    nim_url = "https://integrate.api.nvidia.com/v1/chat/completions"
    local_url = "http://127.0.0.1:11434/v1/chat/completions"

    endpoints = []
    if active["provider"] == "nvidia-nim" and nim_key:
        endpoints.append((nim_url, active["model"], nim_key, True))
        if active["model"] != FALLBACK_NIM_MODEL:
            endpoints.append((nim_url, FALLBACK_NIM_MODEL, nim_key, True))
        endpoints.append((local_url, "majorana-1", "", False))
    else:
        endpoints.append((local_url, active["model"] or "majorana-1", "", False))
        if nim_key:
            endpoints.append((nim_url, DEFAULT_NIM_MODEL, nim_key, True))

    last_err = None
    for url, model, key, is_nim in endpoints:
        attempts = [(True, True), (False, False)] if force_json else [(False, True), (False, False)]
        for use_rf, use_nim_extra in attempts:
            try:
                body = {
                    "model": model,
                    "messages": messages,
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                }
                if use_rf:
                    body["response_format"] = {"type": "json_object"}
                if is_nim and use_nim_extra and "nemotron" in model.lower():
                    body["chat_template_kwargs"] = {"force_nonempty_content": True}
                payload = json.dumps(body).encode("utf-8")
                headers = {"Content-Type": "application/json"}
                if key:
                    headers["Authorization"] = f"Bearer {key}"
                req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
                with urllib.request.urlopen(req, timeout=180) as r:
                    data = json.loads(r.read().decode("utf-8"))
                    content = data["choices"][0]["message"].get("content") or ""
                    if content.strip():
                        return content
                    last_err = f"{url} ({model}): empty content"
            except Exception as e:
                last_err = f"{url} ({model}): {e}"
    raise RuntimeError(f"All LLM backends failed ({last_err})")


def compress_old_observations(messages: list, keep_recent: int = 8) -> list:
    """Keep system prompt, initial task spec, and the most recent turns verbatim; trim older Observation blobs."""
    if len(messages) <= 2 + keep_recent:
        return messages
    head = messages[:2]
    middle = messages[2:-keep_recent]
    tail = messages[-keep_recent:]
    trimmed = []
    for m in middle:
        content = m.get("content", "")
        if m.get("role") == "user" and content.startswith("Observation:") and len(content) > 260:
            first_line = content.splitlines()[1] if len(content.splitlines()) > 1 else content[:140]
            trimmed.append({"role": "user", "content": f"Observation (trimmed): {first_line[:180]}"})
        else:
            trimmed.append(m)
    return head + trimmed + tail


def drain_steer_notes(task_id: str):
    if not STEER_LOG.exists():
        return []
    notes, keep = [], []
    try:
        for ln in STEER_LOG.read_text(encoding="utf-8", errors="replace").splitlines():
            if not ln.strip():
                continue
            try:
                obj = json.loads(ln)
                if obj.get("task_id") in (None, "", "active", task_id):
                    notes.append(f"[{obj.get('hero', 'user')}] {obj.get('msg', '')}")
                else:
                    keep.append(ln)
            except Exception:
                pass
        STEER_LOG.write_text(("\n".join(keep) + "\n") if keep else "", encoding="utf-8")
    except Exception:
        pass
    return notes


def chat_character(hero: str, message: str, steer_active: bool = True) -> str:
    key = hero.lower().strip().replace(" ", "_").replace("-", "_")
    if key == "inkmai":
        key = "ink_mai"
    display, persona = CHARACTER_PERSONAS.get(key, ("Majorana-1", CHARACTER_PERSONAS["majorana"][1]))

    recent_events = []
    if EVENTS_LOG.exists():
        for ln in EVENTS_LOG.read_text(encoding="utf-8", errors="replace").splitlines()[-18:]:
            try:
                ev = json.loads(ln)
                recent_events.append(f"[{ev.get('stage')}] {ev.get('task_id')}: {ev.get('detail') or ev.get('msg')}")
            except Exception:
                pass
    active_states = []
    if STATE_DIR.exists():
        for fp in sorted(STATE_DIR.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True)[:3]:
            try:
                active_states.append(fp.read_text(encoding="utf-8")[:600])
            except Exception:
                pass

    if steer_active and message.strip():
        STEER_LOG.parent.mkdir(parents=True, exist_ok=True)
        with STEER_LOG.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": datetime.datetime.utcnow().strftime("%H:%M:%S"), "task_id": "active", "hero": display, "msg": message.strip()}) + "\n")

    sys_p = (
        f"You are {display} from <m4n Agent Valley. Persona: {persona}\n"
        "You are replying directly to the user in the terminal CLI. Be helpful, concrete, and concise (2-5 lines). "
        "Explain what is happening based on the live state/events below and what you will do next."
    )
    ctx = (
        "Recent factory events:\n" + ("\n".join(recent_events) or "(none)")
        + "\n\nRecent task state:\n" + ("\n".join(active_states) or "(none)")
        + f"\n\nUser says to {display}: {message}"
    )
    reply = strip_think(call_majorana([{"role": "system", "content": sys_p}, {"role": "user", "content": ctx}], max_tokens=512, temperature=0.3))
    emit("agent_log", "cli-chat", f"{display} replied to CLI: {reply[:140]}")
    return f"[{display}] {reply}"


def extract_json_object(text: str, required_key: str = None):
    """Extract a JSON object cleanly (strips <think>, handles markdown fences and prose)."""
    cleaned = strip_think(text)
    candidates = []
    for m in re.finditer(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", cleaned):
        candidates.append(m.group(1))

    depth, start, in_str, esc = 0, -1, False, False
    for idx, ch in enumerate(cleaned):
        if esc:
            esc = False
            continue
        if ch == "\\" and in_str:
            esc = True
            continue
        if ch == '"':
            in_str = not in_str
            continue
        if in_str:
            continue
        if ch == "{":
            if depth == 0:
                start = idx
            depth += 1
        elif ch == "}":
            if depth > 0:
                depth -= 1
                if depth == 0 and start != -1:
                    candidates.append(cleaned[start : idx + 1])
                    start = -1

    for raw in reversed(candidates):
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict) and (required_key is None or required_key in obj):
                return obj
        except Exception:
            continue
    return None


def parse_action(text: str):
    return extract_json_object(text, required_key="action")


def safe_path(wt: Path, rel: str) -> Path:
    base_dir = wt.resolve()
    p = (base_dir / str(rel or ".").lstrip("/")).resolve()
    if not p.is_relative_to(base_dir):
        raise ValueError(f"Path outside worktree: {rel}")
    return p


def build_repo_snapshot(wt: Path, max_files: int = 120) -> tuple[list[str], str]:
    """Repomix-style lightweight repo tree + key manifest packer (zero external deps)."""
    files = []
    for root, dirs, fnames in os.walk(wt):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for fn in sorted(fnames):
            rel = str((Path(root) / fn).relative_to(wt))
            files.append(rel)
            if len(files) >= max_files:
                break
        if len(files) >= max_files:
            break

    snippets = []
    key_names = {"README.md", "package.json", "pyproject.toml", "requirements.txt", "project.godot", "Cargo.toml", "Makefile"}
    for rel in files:
        base = Path(rel).name
        if base in key_names or base.endswith(".csproj"):
            try:
                content = (wt / rel).read_text(encoding="utf-8", errors="replace")[:900]
                snippets.append(f"--- {rel} ---\n{content}")
            except Exception:
                pass
        if len(snippets) >= 4:
            break

    tree_txt = "\n".join(files) or "(empty repository)"
    manifest_txt = "\n\n".join(snippets)
    snapshot = f"Repo file tree ({len(files)} files):\n{tree_txt}"
    if manifest_txt:
        snapshot += f"\n\nKey config/readme files:\n{manifest_txt}"
    return files, snapshot[:4200]


def rebuild_standards_index(wt: Path) -> str:
    """Port of buildermethods/agent-os index-standards: builds agent-os/standards/index.yml from existing .md files."""
    std_dir = wt / "agent-os" / "standards"
    std_dir.mkdir(parents=True, exist_ok=True)
    idx_fp = std_dir / "index.yml"
    md_files = sorted(p for p in std_dir.rglob("*.md") if p.is_file())
    if not md_files:
        if not idx_fp.exists() or not idx_fp.read_text(encoding="utf-8", errors="replace").strip():
            default_yml = (
                "root:\n"
                "  coding-style:\n"
                "    description: Clean modular edits, preserve existing conventions, verify with tests before finishing.\n"
            )
            idx_fp.write_text(default_yml, encoding="utf-8")
            return default_yml
        return idx_fp.read_text(encoding="utf-8", errors="replace")

    grouped = {}
    for fp in md_files:
        rel = fp.relative_to(std_dir)
        folder = "root" if len(rel.parts) == 1 else "/".join(rel.parts[:-1])
        stem = fp.stem
        first_line = ""
        for ln in fp.read_text(encoding="utf-8", errors="replace").splitlines():
            clean = ln.strip().lstrip("#").strip()
            if clean:
                first_line = clean[:110]
                break
        grouped.setdefault(folder, []).append((stem, first_line or f"Project standard for {stem}"))

    lines = []
    for folder in sorted(grouped.keys(), key=lambda x: ("" if x == "root" else x)):
        lines.append(f"{folder}:")
        for stem, desc in sorted(grouped[folder]):
            safe_desc = desc.replace('"', "'")
            lines.append(f"  {stem}:")
            lines.append(f'    description: "{safe_desc}"')
    yml_text = "\n".join(lines) + "\n"
    idx_fp.write_text(yml_text, encoding="utf-8")
    return yml_text


def ensure_agent_os_product(wt: Path, repo: str, task_id: str, snapshot: str, prompt: str) -> dict:
    """Shiranui auto-generates agent-os/product/mission.md, tech-stack.md, roadmap.md, and standards/index.yml if missing."""
    prod_dir = wt / "agent-os" / "product"
    prod_dir.mkdir(parents=True, exist_ok=True)
    mission_fp = prod_dir / "mission.md"
    stack_fp = prod_dir / "tech-stack.md"
    roadmap_fp = prod_dir / "roadmap.md"

    index_yml = rebuild_standards_index(wt)
    need_mission = (not mission_fp.exists()) or (len(mission_fp.read_text(encoding="utf-8", errors="replace").strip()) < 20)
    need_stack = (not stack_fp.exists()) or (len(stack_fp.read_text(encoding="utf-8", errors="replace").strip()) < 20)

    if need_mission or need_stack:
        emit("injecting", task_id, f"Shiranui analyzing {repo} to create Agent OS mission & tech stack...")
        sys_p = (
            "You are Shiranui, Archive Pagoda planner for Agent OS v3. "
            "Given a repository snapshot and user task, return ONLY a JSON object with keys:\n"
            '{"mission_md": "# Product Mission\\n...", "tech_stack_md": "# Tech Stack\\n...", "roadmap_md": "# Roadmap\\n..."}'
            "\nKeep each Markdown document concise (5-12 lines), concrete, and grounded strictly in the repo files shown."
        )
        usr_p = f"Repo: {repo}\nUser Request: {prompt}\n\n{snapshot}"
        try:
            raw = call_majorana([{"role": "system", "content": sys_p}, {"role": "user", "content": usr_p}], max_tokens=900, temperature=0.2, force_json=True)
            obj = extract_json_object(raw) or {}
        except Exception:
            obj = {}

        mission_txt = (obj.get("mission_md") or "").strip() or (
            f"# Product Mission: {repo}\n\n## Goal\nDeliver clean, verified software features for {repo}.\n\n## Current Focus\n{prompt}\n"
        )
        stack_txt = (obj.get("tech_stack_md") or "").strip() or (
            f"# Tech Stack: {repo}\n\nAuto-detected from repository workspace (`{wt.name}`).\n"
        )
        roadmap_txt = (obj.get("roadmap_md") or "").strip() or (
            f"# Product Roadmap: {repo}\n\n## Active Milestone\n- {prompt[:140]}\n"
        )
        if need_mission:
            mission_fp.write_text(mission_txt + "\n", encoding="utf-8")
        if need_stack:
            stack_fp.write_text(stack_txt + "\n", encoding="utf-8")
        if not roadmap_fp.exists() or not roadmap_fp.read_text(encoding="utf-8", errors="replace").strip():
            roadmap_fp.write_text(roadmap_txt + "\n", encoding="utf-8")

        emit(
            "injecting",
            task_id,
            f"Shiranui wrote mission.md, tech-stack.md & standards/index.yml for {repo}",
            payload={"agent_os_updated": True, "repo": repo},
        )

    return {
        "mission": mission_fp.read_text(encoding="utf-8", errors="replace")[:1200],
        "tech_stack": stack_fp.read_text(encoding="utf-8", errors="replace")[:1000],
        "index_yml": index_yml[:1000],
    }


def make_slug(text: str) -> str:
    clean = re.sub(r"[^a-z0-9]+", "-", (text or "task").lower()).strip("-")[:32]
    return datetime.datetime.utcnow().strftime("%Y-%m-%d-") + (clean or "spec")


def shape_spec_with_shiranui(repo: str, idea: str, standards=None, task_id: str = "shape-spec") -> dict:
    """Shiranui expands a short user prompt into a concrete Agent OS spec (shape.md + plan.md) and notifies the UI."""
    wt = HOT / "repos" / repo
    sync_script = COLD / "factory/sync_repo.sh"
    if not wt.exists() and sync_script.exists():
        subprocess.run(["bash", str(sync_script), repo, "bootstrap"], check=False)
    wt.mkdir(parents=True, exist_ok=True)

    _, snapshot = build_repo_snapshot(wt)
    prod = ensure_agent_os_product(wt, repo, task_id, snapshot, idea)
    std_list = [str(s) for s in (standards or []) if str(s).strip()]

    emit("shaping", task_id, f"Shiranui engineering spec plan for: {idea[:60]}")

    sys_p = (
        "You are Shiranui, Archive Pagoda Spec Engineer (Agent OS v3 + OpenSpec + Superpowers).\n"
        "Turn the user's brief request into an unambiguous, junior-coder-proof execution blueprint so Baiken (the coder) can execute without wandering.\n"
        "Return ONLY a JSON object with keys:\n"
        '{\n'
        '  "goal": "1-2 sentence concrete outcome",\n'
        '  "target_files": ["relative/path/one", "relative/path/two"],\n'
        '  "tasks": ["Step 1: exact edit in file X", "Step 2: exact edit in file Y"],\n'
        '  "verify_cmd": "exact non-interactive shell command to test/verify (or empty string if none)",\n'
        '  "notes": "brief edge cases or constraints"\n'
        '}'
    )
    usr_p = (
        f"Repo: {repo}\n"
        f"User Request: {idea}\n"
        f"Active Standards: {', '.join(std_list) or '(default)'}\n\n"
        f"Product Mission:\n{prod['mission']}\n\n"
        f"Tech Stack:\n{prod['tech_stack']}\n\n"
        f"{snapshot}"
    )
    try:
        raw = call_majorana([{"role": "system", "content": sys_p}, {"role": "user", "content": usr_p}], max_tokens=1100, temperature=0.15, force_json=True)
        obj = extract_json_object(raw) or {}
    except Exception:
        obj = {}

    goal = (obj.get("goal") or idea).strip()
    target_files = [str(f).strip() for f in (obj.get("target_files") or []) if str(f).strip()][:10]
    tasks = [str(t).strip() for t in (obj.get("tasks") or []) if str(t).strip()][:8]
    verify_cmd = str(obj.get("verify_cmd") or "").strip()
    notes = str(obj.get("notes") or "").strip()

    if not tasks:
        tasks = [f"Inspect relevant files for: {idea}", "Implement the requested changes cleanly", "Verify changes with syntax/build check"]

    slug = make_slug(idea)
    sp_dir = wt / "agent-os" / "specs" / slug
    sp_dir.mkdir(parents=True, exist_ok=True)

    shape_md = (
        f"# Shape: {slug}\n\n"
        f"## Original Request\n{idea}\n\n"
        f"## Clarified Goal\n{goal}\n\n"
        f"## Constraints & Notes\n{notes or 'Preserve existing project style and avoid unrelated edits.'}\n"
    )
    plan_lines = [
        f"# Spec Plan: {slug}",
        "",
        "## Goal",
        goal,
        "",
        "## Target Files",
        *([f"- `{f}`" for f in target_files] if target_files else ["- (Identify exact target file from repo tree)"]),
        "",
        "## Execution Checklist (For Baiken)",
        *[f"- [ ] {i}. {t}" for i, t in enumerate(tasks, 1)],
        "",
        "## Verification Gate (For Yuzuriha)",
        f"- Command: `{verify_cmd or 'auto-detect syntax/build gate'}`",
    ]
    if std_list:
        plan_lines += ["", "## Active Standards", *[f"- {s}" for s in std_list]]
    plan_md = "\n".join(plan_lines) + "\n"

    (sp_dir / "shape.md").write_text(shape_md, encoding="utf-8")
    (sp_dir / "plan.md").write_text(plan_md, encoding="utf-8")

    emit(
        "injecting",
        task_id,
        f"Shiranui created spec {slug} ({len(tasks)} steps) -> handing checklist to Baiken",
        payload={"agent_os_updated": True, "spec_dir": slug, "repo": repo},
    )
    return {
        "ok": True,
        "spec_dir": slug,
        "shape": shape_md,
        "plan": plan_md,
        "target_files": target_files,
        "verify_cmd": verify_cmd,
    }


BLOCKED_CLI_PATTERNS = [
    re.compile(r"\bnpm\s+run\s+dev\b"),
    re.compile(r"\bpnpm\s+dev\b"),
    re.compile(r"\byarn\s+dev\b"),
    re.compile(r"\bhttp\.server\b"),
    re.compile(r"\btail\s+-f\b"),
    re.compile(r"\bnodemon\b"),
    re.compile(r"(?:^|[;&|]\s*)(?:npx\s+)?vite(?:\s|$)(?!.*\bbuild\b)"),
]


def run_cli_streaming(cmd: str, wt: Path, task_id: str, attempt: int = 1, timeout_sec: int = 60, cancel_event=None) -> tuple[int, str, str]:
    """Process-group-safe CLI runner with 10s live heartbeats, hard SIGKILL on timeout/cancel, and dev-server guard."""
    c_low = (cmd or "").strip().lower()
    for pat in BLOCKED_CLI_PATTERNS:
        if pat.search(c_low):
            msg = f"BLOCKED: `{cmd}` is a long-running server/watcher that would hang run_cli. Use a finite build/test command instead."
            emit("gate_failed", task_id, msg[:150], attempt=attempt)
            return 126, "", msg

    proc = subprocess.Popen(
        cmd,
        shell=True,
        cwd=str(wt),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    fd = proc.stdout.fileno()
    fl = fcntl.fcntl(fd, fcntl.F_GETFL)
    fcntl.fcntl(fd, fcntl.F_SETFL, fl | os.O_NONBLOCK)

    chunks = []
    start = time.time()
    last_hb = start
    last_line = "starting..."
    timed_out = False
    cancelled = False

    try:
        while True:
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                break
            elapsed = time.time() - start
            if elapsed >= timeout_sec:
                timed_out = True
                break
            rlist, _, _ = select.select([fd], [], [], 0.25)
            if rlist:
                try:
                    data = os.read(fd, 4096)
                    if data:
                        txt = strip_ansi(data.decode("utf-8", errors="replace"))
                        chunks.append(txt)
                        lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
                        if lines:
                            last_line = lines[-1][:90]
                except BlockingIOError:
                    pass
                except OSError:
                    break
            if proc.poll() is not None:
                # Drain any remaining buffered bytes
                try:
                    rem = proc.stdout.read()
                    if rem:
                        chunks.append(strip_ansi(rem.decode("utf-8", errors="replace")))
                except Exception:
                    pass
                break
            if time.time() - last_hb >= 10.0:
                last_hb = time.time()
                emit("verifying", task_id, f"Yuzuriha running ({int(elapsed)}s/{timeout_sec}s): {cmd[:40]} | {last_line}", attempt=attempt)
    finally:
        if proc.poll() is None:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except OSError:
                try:
                    proc.kill()
                except OSError:
                    pass
            try:
                proc.wait(timeout=3)
            except Exception:
                pass
        try:
            proc.stdout.close()
        except Exception:
            pass

    out = "".join(chunks)
    if cancelled:
        return 130, out[-2500:], "Cancelled by user dismiss."
    if timed_out:
        msg = f"TIMEOUT after {timeout_sec}s (process group SIGKILLed): {cmd}"
        emit("gate_failed", task_id, f"Yuzuriha TIMEOUT ({timeout_sec}s): {cmd[:60]}", attempt=attempt)
        return 124, out[-2500:], msg
    return proc.returncode or 0, out[-2500:], ""


def run_yuzuriha_gate(wt: Path, task_id: str, files_written: list[str], verify_cmd: str = "", cancel_event=None) -> dict:
    """Deterministic code/syntax/build graders (inspired by agent-eval-workshop code graders)."""
    emit("verifying", task_id, f"Yuzuriha running deterministic code & build gates ({len(files_written)} files)...")
    checks = {}
    failures = []

    # 1. Deterministic per-file syntax graders
    for rel in sorted(set(files_written)):
        fp = wt / rel
        if not fp.exists():
            continue
        suf = fp.suffix.lower()
        if suf == ".py":
            r = subprocess.run(["python3", "-m", "py_compile", str(fp)], cwd=str(wt), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
            checks[f"py_compile:{rel}"] = "PASS" if r.returncode == 0 else f"FAIL ({r.stderr.strip()[:120]})"
            if r.returncode != 0:
                failures.append(f"py_compile {rel}: {r.stderr.strip()[:300]}")
        elif suf in (".js", ".mjs", ".cjs") and shutil.which("node"):
            r = subprocess.run(["node", "--check", str(fp)], cwd=str(wt), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
            checks[f"node_check:{rel}"] = "PASS" if r.returncode == 0 else f"FAIL ({r.stderr.strip()[:120]})"
            if r.returncode != 0:
                failures.append(f"node --check {rel}: {r.stderr.strip()[:300]}")
        elif suf == ".json":
            try:
                json.loads(fp.read_text(encoding="utf-8"))
                checks[f"json_valid:{rel}"] = "PASS"
            except Exception as exc:
                checks[f"json_valid:{rel}"] = f"FAIL ({exc})"
                failures.append(f"json {rel}: {exc}")

    # 2. Spec or auto-detected verification command
    cmd = verify_cmd.strip()
    if not cmd:
        if (wt / "pytest.ini").exists() or (wt / "tests").is_dir():
            if shutil.which("pytest"):
                cmd = "pytest -q"
        elif (wt / "package.json").exists() and shutil.which("npm"):
            try:
                pkg = json.loads((wt / "package.json").read_text(encoding="utf-8"))
                if "build" in (pkg.get("scripts") or {}):
                    cmd = "npm run build"
            except Exception:
                pass

    cmd_rc = 0
    if cmd:
        try:
            cmd_rc, g_out, g_err = run_cli_streaming(cmd, wt, task_id, attempt=1, timeout_sec=60, cancel_event=cancel_event)
            checks["verify_cmd"] = f"PASS ({cmd})" if cmd_rc == 0 else f"FAIL rc={cmd_rc} ({cmd})"
            if cmd_rc != 0:
                err_tail = (g_err or g_out)[-400:].strip()
                failures.append(f"cmd `{cmd}` rc={cmd_rc}: {err_tail}")
        except Exception as exc:
            cmd_rc = 1
            checks["verify_cmd"] = f"ERROR ({exc})"
            failures.append(f"cmd `{cmd}` error: {exc}")

    passed = len(failures) == 0
    proof = {
        "gate": cmd or "deterministic-syntax-gate",
        "exit_code": 0 if passed else (cmd_rc or 1),
        "files_checked": len(set(files_written)),
        "passed": passed,
        "checks": checks,
    }
    if passed:
        emit("verified", task_id, f"Yuzuriha Gate GREEN ({len(checks)} checks passed)")
    else:
        emit("gate_failed", task_id, f"Yuzuriha Gate FAILED: {failures[0][:140]}")
    return {"passed": passed, "failures": failures, "proof": proof}


def get_real_git_diff(wt: Path) -> str:
    if not (wt / ".git").exists():
        return "(no git repository initialized in workspace)"
    st = subprocess.run(["git", "status", "--short"], cwd=str(wt), stdin=subprocess.DEVNULL, capture_output=True, text=True)
    df = subprocess.run(["git", "diff", "--stat"], cwd=str(wt), stdin=subprocess.DEVNULL, capture_output=True, text=True)
    patch = subprocess.run(["git", "diff"], cwd=str(wt), stdin=subprocess.DEVNULL, capture_output=True, text=True)
    parts = []
    if st.stdout.strip():
        parts.append("# git status\n" + st.stdout.strip())
    if df.stdout.strip():
        parts.append("# diff stat\n" + df.stdout.strip())
    if patch.stdout.strip():
        parts.append(patch.stdout.strip()[:3200])
    return "\n\n".join(parts) or "(no uncommitted git diff)"


def run_ahri_inspect(wt: Path, task_id: str, prompt: str, plan_md: str, gate_res: dict, files_written: list[str]) -> tuple[str, str]:
    """Ahri audits the real git diff against Shiranui's spec plan using a structured rubric."""
    diff_txt = get_real_git_diff(wt)
    emit("inspecting", task_id, f"Ahri auditing git diff against spec ({len(files_written)} files)...")
    sys_p = (
        "You are Ahri, Hot SSR Beacon Code Inspector. Audit the git diff against the spec plan.\n"
        "Check: (1) matches goal, (2) no obvious syntax/logic bugs, (3) gate passed.\n"
        "Reply in 1-2 crisp sentences starting with 'PASS — ' or 'WARN — '."
    )
    usr_p = (
        f"Request: {prompt}\n\nSpec Plan:\n{plan_md[:1500]}\n\n"
        f"Yuzuriha Gate: {json.dumps(gate_res['proof'])}\n\n"
        f"Git Diff:\n{diff_txt[:2200]}"
    )
    try:
        verdict = strip_think(call_majorana([{"role": "system", "content": sys_p}, {"role": "user", "content": usr_p}], max_tokens=180, temperature=0.1))
    except Exception:
        verdict = "PASS — Gate verified and diff ready for HITL review." if gate_res["passed"] else "WARN — Gate reported issues; review diff before merging."
    if not verdict:
        verdict = "PASS — Ready for HITL merge."
    emit("inspecting", task_id, f"Ahri: {verdict[:150]}")
    return verdict, diff_txt


def run_task(
    task_id: str,
    repo: str,
    prompt: str,
    max_steps: int = 12,
    spec_dir: str = "",
    standards=None,
    cancel_event=None,
) -> dict:
    wt = HOT / "repos" / repo
    sync_script = COLD / "factory/sync_repo.sh"
    if not wt.exists() and sync_script.exists():
        subprocess.run(["bash", str(sync_script), repo, "bootstrap"], check=False)
    wt.mkdir(parents=True, exist_ok=True)
    LEARNED_MD.parent.mkdir(parents=True, exist_ok=True)

    learned = LEARNED_MD.read_text(encoding="utf-8")[-2500:] if LEARNED_MD.exists() else "(none yet)"
    inbox_txt = INBOX_PLAN.read_text(encoding="utf-8")[-2000:] if INBOX_PLAN.exists() else ""
    cli_inventory = discover_installed_clis()
    std_list = [str(s) for s in (standards or []) if str(s).strip()]

    save_state(task_id, {"task_id": task_id, "repo": repo, "model": "majorana-1", "prompt": prompt, "stage": "INJECTING"})
    brain_info = get_active_brain()
    emit("injecting", task_id, f"Shiranui waking up on {repo} via {brain_info['model']} ({brain_info['provider']})")

    # PHASE 1: Shiranui Plan-First (auto-creates mission.md, index.yml, and spec plan.md if not selected)
    _, repo_snapshot = build_repo_snapshot(wt)
    verify_cmd = ""
    spec_txt = ""
    if spec_dir:
        ensure_agent_os_product(wt, repo, task_id, repo_snapshot, prompt)
        plan_fp = wt / "agent-os" / "specs" / spec_dir / "plan.md"
        if plan_fp.exists():
            spec_txt = plan_fp.read_text(encoding="utf-8", errors="replace")[-3000:]
            m = re.search(r"Command:\s*`([^`]+)`", spec_txt)
            if m and "auto-detect" not in m.group(1):
                verify_cmd = m.group(1).strip()
    if not spec_txt:
        shaped = shape_spec_with_shiranui(repo, prompt, standards=std_list, task_id=task_id)
        spec_dir = shaped["spec_dir"]
        spec_txt = shaped["plan"]
        verify_cmd = shaped.get("verify_cmd", "")

    save_state(task_id, {"task_id": task_id, "repo": repo, "model": "majorana-1", "prompt": prompt, "spec_dir": spec_dir, "stage": "CODING"})

    # PHASE 2: Focused Baiken Execution Loop (follows Shiranui's checklist; repo tree already provided!)
    system_prompt = f"""You are Baiken (powered by Majorana-1), the focused Build Forge coder of <m4n Agent Valley.
Shiranui has ALREADY scanned the repo and written the Spec Plan below.
RULES:
- Follow Shiranui's Execution Checklist step-by-step. Do NOT wander or re-run `find` / `list_files` unless a path is missing.
- Read only the target files listed in the plan, apply the exact edits with `write_file`, and call `finish`.
- Workspace: {wt}
- {cli_inventory}

Reply ONLY with ONE raw JSON object using one of these actions:
1. {{"action":"read_file","path":"relative/file"}}
2. {{"action":"patch_file","path":"relative/file","old":"exact existing snippet","new":"replacement snippet"}}  (PREFER for editing existing files!)
3. {{"action":"write_file","path":"relative/file","content":"full file text"}}  (use for new or short files)
3. {{"action":"list_files","path":"."}}
4. {{"action":"run_cli","cmd":"non-interactive shell command"}}
5. {{"action":"pty_open","cmd":"interactive CLI command","wait_sec":1.5}}
6. {{"action":"pty_send","pty_id":"pty-xxxxxxxx","keys":"text or <ENTER>/<CTRL+C>/<TAB>/<UP>/<DOWN>","wait_sec":2.0}}
7. {{"action":"pty_close","pty_id":"pty-xxxxxxxx"}}
8. {{"action":"finish","summary":"what you built and verified"}}

CLI Cheat Sheet (Known Hang Traps):
- Standard tools via `run_cli` (stdin=DEVNULL): `git status`, `git diff`, `python3`, `pytest`, `node`, `npm`, `dotnet`.
- `agy`: NEVER run `agy -p` in non-TTY `run_cli` (hang bug #318); always use `pty_open` -> `pty_send` -> `pty_close`.
- `cline`: Use `cline --auto-approve true --json "<prompt>"` (stdin=DEVNULL prevents #14570 hang) or `pty_open` for interactive mode.
- `opencode`: Use `opencode run --format json "<prompt>"` or `pty_open` if approval is needed.

Rules learned from past runs:
{learned}
"""
    user_msg = (
        f"Task ID: {task_id}\nRepo: {repo}\nDirective: {prompt}\n\n"
        f"=== SHIRANUI'S SPEC PLAN ({spec_dir}) ===\n{spec_txt}\n\n"
        f"=== REPO SNAPSHOT (already scanned) ===\n{repo_snapshot}\n"
    )
    if inbox_txt:
        user_msg += f"\nGemini Chat Inbox Plan:\n{inbox_txt}\n"
    messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_msg}]

    files_written, history_log = [], []
    final_summary, ok, cancelled = "", False, False
    gate_res = {"passed": True, "failures": [], "proof": {"gate": "none", "exit_code": 0}}
    gate_retries = 0
    ptys = {}

    try:
        for step in range(1, max_steps + 1):
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                emit("rejected", task_id, f"Task {task_id} cancelled by dismiss", attempt=step)
                break

            steer_notes = drain_steer_notes(task_id)
            if steer_notes:
                joined = "\n".join(steer_notes)
                messages.append({"role": "user", "content": f"LIVE USER STEERING (follow immediately):\n{joined}"})
                emit("injecting", task_id, f"Injected live CLI steering: {joined[:120]}", attempt=step)

            emit("coding", task_id, f"Baiken executing spec (step {step}/{max_steps})...", attempt=step)
            reply = call_majorana(compress_old_observations(messages), max_tokens=4096, force_json=True)
            act = parse_action(reply)
            messages.append({"role": "assistant", "content": reply})

            if act is None:
                snippet = re.sub(r"\s+", " ", strip_think(reply))[:100]
                obs = 'INVALID FORMAT: Reply with ONLY raw JSON (no markdown, no prose), e.g. {"action":"read_file","path":"README.md"}'
                emit("gate_failed", task_id, f"Step {step}: non-JSON reply ({snippet!r}), nudging Baiken", attempt=step)
                history_log.append(f"Step {step} [invalid_json]: nudged")
                messages.append({"role": "user", "content": obs})
                continue

            kind = act.get("action", "")
            try:
                if kind == "list_files":
                    target = safe_path(wt, act.get("path", "."))
                    items = sorted(str(p.relative_to(wt)) for p in target.rglob("*") if ".git" not in p.parts)[:80]
                    obs = "Files:\n" + ("\n".join(items) or "(empty directory)")
                    emit("coding", task_id, f"Baiken listed {len(items)} files in {act.get('path', '.')}", attempt=step)

                elif kind == "read_file":
                    rel = act.get("path", "")
                    if not rel:
                        raise ValueError("Missing 'path' for read_file")
                    target = safe_path(wt, rel)
                    read_cap = 24000 if get_active_brain().get("provider") == "nvidia-nim" else 8000
                    obs = target.read_text(encoding="utf-8", errors="replace")[:read_cap] if target.exists() else "FILE NOT FOUND"
                    emit("coding", task_id, f"Baiken read {rel}", attempt=step)

                elif kind == "patch_file":
                    rel = act.get("path", "")
                    old_txt = act.get("old", "")
                    new_txt = act.get("new", "")
                    if not rel or not old_txt:
                        raise ValueError("patch_file requires non-empty 'path' and 'old'")
                    target = safe_path(wt, rel)
                    if not target.exists():
                        raise ValueError(f"File not found for patch_file: {rel}")
                    full = target.read_text(encoding="utf-8", errors="replace")
                    if old_txt not in full:
                        raise ValueError(f"'old' snippet not found verbatim in {rel}. Read the file first or use write_file.")
                    updated = full.replace(old_txt, new_txt, 1)
                    target.write_text(updated, encoding="utf-8")
                    files_written.append(rel)
                    obs = f"Patched {rel} ({len(old_txt)} -> {len(new_txt)} chars)"
                    emit("coded", task_id, f"Baiken patched {rel}", attempt=step)

                elif kind == "write_file":
                    rel = act.get("path", "")
                    if not rel:
                        raise ValueError("Missing 'path' for write_file")
                    target = safe_path(wt, rel)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    content = act.get("content", "")
                    target.write_text(content, encoding="utf-8")
                    files_written.append(rel)
                    obs = f"Wrote {rel} ({len(content)} bytes)"
                    emit("coded", task_id, f"Baiken wrote {rel}", attempt=step)

                elif kind == "run_cli":
                    cmd = act.get("cmd", "")
                    emit("verifying", task_id, f"Yuzuriha running CLI (60s cap): {cmd[:80]}", attempt=step)
                    rc, out_txt, err_txt = run_cli_streaming(cmd, wt, task_id, attempt=step, timeout_sec=60, cancel_event=cancel_event)
                    obs = f"rc={rc}\nOUTPUT:\n{out_txt}\nERROR:\n{err_txt}"
                    emit("verified" if rc == 0 else "gate_failed", task_id, f"CLI rc={rc}: {cmd[:60]}", attempt=step)

                elif kind == "pty_open":
                    cmd = act.get("cmd", "/bin/bash")
                    wait_sec = float(act.get("wait_sec", 1.5))
                    sess = InteractivePty(str(wt), cmd)
                    ptys[sess.pty_id] = sess
                    out = sess.read_for(wait_sec=wait_sec)
                    obs = f"pty_id={sess.pty_id} alive={not sess.closed} exit_code={sess.exit_code}\nOUTPUT:\n{out}"
                    emit("coding", task_id, f"Baiken opened PTY {sess.pty_id}: {cmd[:60]}", attempt=step)

                elif kind == "pty_send":
                    pid = act.get("pty_id", "")
                    sess = ptys.get(pid)
                    if not sess:
                        raise ValueError(f"Unknown pty_id: {pid}. Open one with pty_open first.")
                    keys = act.get("keys", "")
                    wait_sec = float(act.get("wait_sec", 1.5))
                    out = sess.send_keys(keys, wait_sec=wait_sec)
                    obs = f"pty_id={pid} alive={not sess.closed} exit_code={sess.exit_code}\nOUTPUT:\n{out}"
                    emit("coding", task_id, f"Baiken typed into PTY {pid}: {keys[:40]!r}", attempt=step)

                elif kind == "pty_close":
                    pid = act.get("pty_id", "")
                    sess = ptys.pop(pid, None)
                    if sess:
                        sess.close()
                        obs = f"Closed PTY {pid} (exit_code={sess.exit_code})"
                    else:
                        obs = f"PTY {pid} already closed."
                    emit("coding", task_id, obs, attempt=step)

                elif kind == "finish":
                    final_summary = act.get("summary", "Completed.")
                    # PHASE 3: Automatic Yuzuriha Deterministic Gate before accepting finish!
                    gate_res = run_yuzuriha_gate(wt, task_id, files_written, verify_cmd=verify_cmd, cancel_event=cancel_event)
                    if not gate_res["passed"] and gate_retries < 1 and step < max_steps:
                        gate_retries += 1
                        err_txt = "\n".join(gate_res["failures"])
                        obs = f"YUZURIHA GATE FAILED. Fix these exact errors and call finish again:\n{err_txt}"
                        history_log.append(f"Step {step} [gate_failed]: {err_txt[:220]}")
                        messages.append({"role": "user", "content": obs})
                        continue
                    ok = True
                    break
                else:
                    obs = f"Unknown action: {kind}"
            except Exception as exc:
                obs = f"ERROR: {exc}"
                emit("gate_failed", task_id, f"Step {step} error: {exc}", attempt=step)

            history_log.append(f"Step {step} [{kind}]: {obs[:300]}")
            messages.append({"role": "user", "content": f"Observation:\n{obs}\nContinue checklist or call finish."})
    finally:
        for sess in list(ptys.values()):
            try:
                sess.close()
            except Exception:
                pass
        ptys.clear()

    if cancelled:
        save_state(task_id, {
            "task_id": task_id, "repo": repo, "model": "majorana-1", "prompt": prompt,
            "spec_dir": spec_dir, "stage": "REJECTED", "status": "dismissed", "files_written": files_written,
        })
        return {"ok": False, "cancelled": True, "files_written": files_written, "summary": "Dismissed by user."}

    # PHASE 4: Ahri Diff Audit + Self-Learning Reflection
    ahri_verdict, real_diff = run_ahri_inspect(wt, task_id, prompt, spec_txt, gate_res, files_written)
    try:
        reflect_msgs = [
            {"role": "system", "content": "Write ONE short, concrete engineering lesson (max 25 words, starting with '- ') learned from this run."},
            {"role": "user", "content": f"Task: {prompt}\nFiles: {files_written}\nVerdict: {ahri_verdict}\nTrace:\n" + "\n".join(history_log[-6:])},
        ]
        raw_ref = strip_think(call_majorana(reflect_msgs, max_tokens=120, temperature=0.1))
        lines = [ln.strip() for ln in raw_ref.splitlines() if ln.strip()]
        if lines:
            lesson = lines[0] if lines[0].startswith("-") else "- " + lines[0]
            ts = datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M")
            with LEARNED_MD.open("a", encoding="utf-8") as fh:
                fh.write(f"{lesson} ({task_id}, {ts})\n")
    except Exception:
        pass

    # PHASE 5: Ink Mai HITL Merge Gate with REAL diff + REAL proof packet
    final_stage = "AWAIT_APPROVAL" if ok else "FAILED"
    save_state(task_id, {
        "task_id": task_id, "repo": repo, "model": "majorana-1", "prompt": prompt,
        "spec_dir": spec_dir, "stage": final_stage, "files_written": files_written,
        "verdict": ahri_verdict, "proof": gate_res["proof"],
        "summary": final_summary or f"Reached max_steps ({max_steps}) without finish.",
    })
    if ok:
        emit(
            "await_approval",
            task_id,
            f"Ink Mai: Ready for Approve & Merge ({len(set(files_written))} files) — {ahri_verdict[:90]}",
            payload={"verdict": ahri_verdict, "diff": real_diff, "proof": gate_res["proof"], "spec_dir": spec_dir},
        )
    else:
        emit("blocked", task_id, f"Task did not finish within {max_steps} steps")
    return {"ok": ok, "spec_dir": spec_dir, "files_written": files_written, "summary": final_summary, "verdict": ahri_verdict}
