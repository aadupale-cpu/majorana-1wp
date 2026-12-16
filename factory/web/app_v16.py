#!/usr/bin/env python3
"""
m4n Factory x Agent OS v3 — HTTP + SSE Server (Port 8765, v16.6.0)
Serves Kintsugi Agent Valley UI (`valley_v16.html`), real Shiranui Plan-First endpoints,
New Project Creator + GitHub auto-push, sandboxed File Explorer, and Live HTML Preview.
"""
import base64
import datetime
import glob
import http.server
import importlib.util
import json
import mimetypes
import os
import pathlib
import queue
import re
import shutil
import socketserver
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

COLD = os.environ.get("COLD", "/content/drive/MyDrive/colab_agent_workspace")
HOT = os.environ.get("HOT", "/content/hot")
PORT = 8765
IDLE_TIMEOUT_SEC = 900
LLM_BASE = "http://127.0.0.1:11434"
EVENTS_LOG = f"{COLD}/runs/events.jsonl"
PROPOSALS_DIR = f"{COLD}/runs/proposals"
PROFILES_DIR = f"{COLD}/profiles"
EVOLVE = f"{COLD}/factory/evolve.py"
SERVE_SCRIPT = f"{COLD}/factory/serve_model.sh"
SYNC_SCRIPT = f"{COLD}/factory/sync_repo.sh"

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".godot", ".next", "bin", "obj"}

TASK_Q: queue.Queue = queue.Queue()
CANCEL_EVENT = threading.Event()
STATE = {"task_id": None, "repo": None, "model": None, "switching_model": False}
LAST_ACTIVITY = time.time()


def load_brain_module():
    spec = importlib.util.spec_from_file_location("majorana_brain", f"{COLD}/factory/majorana_brain.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def append_event(stage: str, task_id: str, msg: str, payload: dict = None):
    os.makedirs(os.path.dirname(EVENTS_LOG), exist_ok=True)
    ev = {"ts": datetime.datetime.utcnow().strftime("%H:%M:%S"), "stage": stage, "task_id": task_id, "detail": msg, "msg": msg}
    if payload:
        ev["payload"] = payload
    with open(EVENTS_LOG, "a", encoding="utf-8") as ef:
        ef.write(json.dumps(ev, ensure_ascii=False) + "\n")


def touch_activity():
    global LAST_ACTIVITY
    LAST_ACTIVITY = time.time()


def read_json(path: str) -> dict:
    if not os.path.exists(path):
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def write_json(path: str, data: dict):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def safe_repo_name(name: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9._-]+", "-", (name or "").strip()).strip("-._")
    if not clean:
        raise ValueError("Invalid repository name")
    return clean[:64]


def safe_repo_file(repo: str, rel_path: str) -> pathlib.Path:
    base = pathlib.Path(ensure_hot_repo(repo)).resolve()
    target = (base / str(rel_path or "").lstrip("/")).resolve()
    if not target.is_relative_to(base):
        raise ValueError(f"Path escapes repo root: {rel_path}")
    return target


def get_github_token() -> str:
    for key in ("GITHUB_TOKEN", "GH_TOKEN", "GITHUB_PAT"):
        val = os.environ.get(key, "").strip()
        if val:
            return val
    return ""


def github_api(method: str, endpoint: str, token: str, body: dict = None) -> tuple[int, dict]:
    url = f"https://api.github.com{endpoint}"
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "User-Agent": "m4n-Agent-Valley/16.5",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return r.status, json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        try:
            err_body = json.loads(e.read().decode("utf-8") or "{}")
        except Exception:
            err_body = {"message": str(e)}
        return e.code, err_body


def push_repo_to_github(repo: str, private: bool = True, create_if_missing: bool = True) -> dict:
    token = get_github_token()
    if not token:
        return {"ok": False, "error": "GITHUB_TOKEN not set in Colab environment/Secrets."}

    wt = pathlib.Path(ensure_hot_repo(repo))
    if not (wt / ".git").exists():
        subprocess.run(["git", "init", "-b", "main"], cwd=str(wt), check=False)
        subprocess.run(["git", "add", "-A"], cwd=str(wt), check=False)
        subprocess.run(["git", "commit", "-m", "Initial commit from m4n Agent Valley"], cwd=str(wt), check=False)

    # Ensure git user identity exists in Colab
    subprocess.run(["git", "config", "user.name", "m4n Agent Valley"], cwd=str(wt), check=False)
    subprocess.run(["git", "config", "user.email", "agent@m4n.local"], cwd=str(wt), check=False)

    # Check existing origin remote
    rem = subprocess.run(["git", "remote", "get-url", "origin"], cwd=str(wt), capture_output=True, text=True)
    remote_url = rem.stdout.strip() if rem.returncode == 0 else ""

    html_url = ""
    if not remote_url or "github.com" not in remote_url:
        st, me = github_api("GET", "/user", token)
        if st != 200 or not me.get("login"):
            return {"ok": False, "error": f"GitHub auth failed (HTTP {st}): {me.get('message', 'check token')}"}
        owner = me["login"]
        if create_if_missing:
            cst, created = github_api(
                "POST",
                "/user/repos",
                token,
                {"name": repo, "private": bool(private), "auto_init": False, "description": f"Built in m4n Agent Valley ({repo})"},
            )
            if cst not in (201, 422):
                return {"ok": False, "error": f"GitHub create repo failed (HTTP {cst}): {created.get('message', '')}"}
        remote_url = f"https://github.com/{owner}/{repo}.git"
        html_url = f"https://github.com/{owner}/{repo}"
        if rem.returncode == 0:
            subprocess.run(["git", "remote", "set-url", "origin", remote_url], cwd=str(wt), check=False)
        else:
            subprocess.run(["git", "remote", "add", "origin", remote_url], cwd=str(wt), check=False)
    else:
        html_url = remote_url[:-4] if remote_url.endswith(".git") else remote_url

    # Token-safe push via transient http.extraHeader (token is NEVER written to .git/config)
    b64 = base64.b64encode(f"x-access-token:{token}".encode("utf-8")).decode("ascii")
    branch_res = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=str(wt), capture_output=True, text=True)
    branch = branch_res.stdout.strip() if branch_res.returncode == 0 and branch_res.stdout.strip() != "HEAD" else "main"
    push_cmd = ["git", "-c", f"http.extraHeader=Authorization: Basic {b64}", "push", "-u", "origin", branch]
    pr = subprocess.run(push_cmd, cwd=str(wt), capture_output=True, text=True, timeout=60)
    if pr.returncode != 0:
        err = (pr.stderr or pr.stdout).replace(token, "***").replace(b64, "***")
        return {"ok": False, "error": f"git push failed: {err[:280]}"}

    return {"ok": True, "repo": repo, "branch": branch, "url": html_url, "remote": remote_url}


def scaffold_new_repo(name: str, template: str = "html-vanilla", private: bool = True, push_github: bool = False) -> dict:
    repo = safe_repo_name(name)
    wt = pathlib.Path(f"{HOT}/repos/{repo}")
    wt.mkdir(parents=True, exist_ok=True)

    tpl = (template or "html-vanilla").lower().strip()
    profile_map = {
        "html-vanilla": "static-web",
        "vite-react": "vite-react",
        "python-cli": "python-cli",
        "godot-mono": "godot-csharp",
        "blank": "static-web",
    }
    profile = profile_map.get(tpl, "static-web")

    files = {}
    if tpl == "html-vanilla":
        files["index.html"] = (
            "<!doctype html>\n<html lang=\"en\">\n<head>\n  <meta charset=\"UTF-8\" />\n"
            f"  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\" />\n  <title>{repo}</title>\n"
            "  <link rel=\"stylesheet\" href=\"style.css\" />\n</head>\n<body>\n"
            f"  <main class=\"app\">\n    <h1>{repo}</h1>\n    <p id=\"status\">Ready to build in m4n Agent Valley.</p>\n"
            "    <button id=\"actionBtn\">Test Action</button>\n  </main>\n  <script src=\"app.js\"></script>\n</body>\n</html>\n"
        )
        files["style.css"] = (
            ":root { color-scheme: dark; }\nbody { margin: 0; font-family: system-ui, sans-serif; background: #0e1014; color: #f2ece1; display: grid; place-items: center; min-height: 100vh; }\n"
            ".app { padding: 28px 32px; border: 1px solid #d4a64a55; border-radius: 12px; background: #171a21; text-align: center; }\n"
            "button { margin-top: 12px; padding: 8px 16px; border: 0; border-radius: 8px; background: #d4a64a; color: #111; font-weight: 700; cursor: pointer; }\n"
        )
        files["app.js"] = (
            "document.getElementById('actionBtn')?.addEventListener('click', () => {\n"
            "  const el = document.getElementById('status');\n"
            "  if (el) el.textContent = 'Interactive JS wired at ' + new Date().toLocaleTimeString();\n"
            "});\n"
        )
    elif tpl == "python-cli":
        files["main.py"] = (
            f"#!/usr/bin/env python3\n\"\"\"{repo} CLI entrypoint.\"\"\"\n\ndef greet(name: str = 'world') -> str:\n    return f'Hello, {{name}} from {repo}!'\n\n"
            "if __name__ == '__main__':\n    print(greet())\n"
        )
        files["tests/test_main.py"] = (
            f"from main import greet\n\ndef test_greet():\n    assert '{repo}' in greet('m4n')\n"
        )
    elif tpl == "vite-react":
        files["package.json"] = json.dumps({
            "name": repo,
            "version": "0.1.0",
            "private": True,
            "scripts": {"dev": "vite", "build": "vite build"},
        }, indent=2) + "\n"
        files["index.html"] = f"<!doctype html>\n<html><head><meta charset=\"UTF-8\" /><title>{repo}</title></head><body><div id=\"root\"></div></body></html>\n"
        files["src/App.jsx"] = f"export default function App() {{\n  return <main><h1>{repo}</h1></main>;\n}}\n"
    elif tpl == "godot-mono":
        files["project.godot"] = f"; Engine configuration file.\nconfig_version=5\n\n[application]\nconfig/name=\"{repo}\"\n"

    files["README.md"] = f"# {repo}\n\nScaffolded in **m4n Agent Valley** using template `{tpl}`.\n"
    files[".gitignore"] = "__pycache__/\nnode_modules/\ndist/\n.env\n.DS_Store\n"
    files["agent-os/product/mission.md"] = f"# Product Mission: {repo}\n\n## Goal\nBuild and iterate on `{repo}` ({tpl}) with verified changes.\n"
    files["agent-os/product/tech-stack.md"] = f"# Tech Stack: {repo}\n\n- Template: `{tpl}`\n- Profile: `{profile}`\n"
    files["agent-os/standards/index.yml"] = (
        "root:\n  coding-style:\n    description: Keep edits focused, minimal, and verified before finishing.\n"
    )

    for rel, content in files.items():
        fp = wt / rel
        if not fp.exists():
            fp.parent.mkdir(parents=True, exist_ok=True)
            fp.write_text(content, encoding="utf-8")

    # Initialize git & commit
    if not (wt / ".git").exists():
        subprocess.run(["git", "init", "-b", "main"], cwd=str(wt), check=False)
    subprocess.run(["git", "config", "user.name", "m4n Agent Valley"], cwd=str(wt), check=False)
    subprocess.run(["git", "config", "user.email", "agent@m4n.local"], cwd=str(wt), check=False)
    subprocess.run(["git", "add", "-A"], cwd=str(wt), check=False)
    subprocess.run(["git", "commit", "-m", f"Initial scaffold ({tpl})"], cwd=str(wt), check=False)

    # Register permanently in COLD/config/repos.json
    repos_cfg_path = f"{COLD}/config/repos.json"
    repos_cfg = read_json(repos_cfg_path)
    repos_cfg[repo] = {
        "profile": profile,
        "template": tpl,
        "gate": "deterministic-syntax-gate",
        "created_at": datetime.datetime.utcnow().isoformat(),
    }
    write_json(repos_cfg_path, repos_cfg)

    # Mirror to Cold Drive if sync_repo.sh exists
    if os.path.exists(SYNC_SCRIPT):
        subprocess.run(["bash", SYNC_SCRIPT, repo, "push"], check=False)

    gh_res = None
    if push_github:
        gh_res = push_repo_to_github(repo, private=private, create_if_missing=True)
        if gh_res.get("ok") and gh_res.get("url"):
            repos_cfg[repo]["github_url"] = gh_res["url"]
            write_json(repos_cfg_path, repos_cfg)

    msg = f"Shiranui created new {tpl} project '{repo}'" + (f" & pushed to {gh_res['url']}" if (gh_res and gh_res.get("ok")) else "")
    append_event("injecting", "new-project", msg, payload={"agent_os_updated": True, "repo": repo})
    return {"ok": True, "repo": repo, "profile": profile, "template": tpl, "github": gh_res}


def active_model_info() -> dict:
    cfg_path = f"{COLD}/config/active_model.json"
    cfg = read_json(cfg_path)
    nim_key = os.environ.get("NVIDIA_API_KEY", "").strip()
    sel_model = os.environ.get("BRAIN_MODEL", "").strip() or cfg.get("model", "")
    sel_prov = cfg.get("provider", "nvidia-nim" if "/" in sel_model else "local-l4")
    if sel_prov == "nvidia-nim" and sel_model and nim_key:
        return {"up": True, "id": sel_model, "provider": "nvidia-nim"}
    if not sel_model and nim_key:
        return {"up": True, "id": "nvidia/nemotron-3-ultra-550b-a55b", "provider": "nvidia-nim"}
    try:
        with urllib.request.urlopen(f"{LLM_BASE}/v1/models", timeout=2) as r:
            data = json.loads(r.read().decode())
            mid = data["data"][0]["id"] if data.get("data") else "unknown"
            return {"up": True, "id": mid, "provider": "local-l4"}
    except Exception:
        if nim_key:
            return {"up": True, "id": sel_model or "nvidia/nemotron-3-ultra-550b-a55b", "provider": "nvidia-nim"}
        return {"up": False, "id": None, "provider": "none"}


def has_pending_hitl() -> bool:
    for fp in glob.glob(f"{COLD}/runs/state/*.json"):
        try:
            if read_json(fp).get("stage") == "AWAIT_APPROVAL":
                return True
        except Exception:
            pass
    return False


def worker_loop():
    while True:
        job = TASK_Q.get()
        touch_activity()
        tid = job["task_id"]
        repo = job.get("repo", "my-vite-app")
        prompt = job.get("prompt", "")
        spec_dir = job.get("spec_dir", "")
        standards = job.get("standards", [])
        decision = (job.get("hitl_decision") or "").lower().strip()
        STATE.update({"task_id": tid, "repo": repo, "model": "majorana-1"})
        try:
            state_dir = pathlib.Path(f"{COLD}/runs/state")
            state_dir.mkdir(parents=True, exist_ok=True)
            st_file = state_dir / f"{tid}.json"
            cur = read_json(str(st_file)) if st_file.exists() else {"task_id": tid, "repo": repo}

            if decision in ("approve", "approved", "merge"):
                wt = pathlib.Path(ensure_hot_repo(repo))
                pushed_drive = False
                pushed_gh = False
                gh_url = ""
                if (wt / ".git").exists():
                    subprocess.run(["git", "add", "-A"], cwd=str(wt), check=False)
                    subprocess.run(["git", "commit", "-m", f"m4n Majorana: {tid}"], cwd=str(wt), check=False)
                    if os.path.exists(SYNC_SCRIPT):
                        pr = subprocess.run(["bash", SYNC_SCRIPT, repo, "push"], check=False)
                        pushed_drive = (pr.returncode == 0)
                    # Auto-push to GitHub if GITHUB_TOKEN is available and origin points to GitHub
                    if get_github_token():
                        rem = subprocess.run(["git", "remote", "get-url", "origin"], cwd=str(wt), capture_output=True, text=True)
                        if rem.returncode == 0 and "github.com" in rem.stdout:
                            gh_r = push_repo_to_github(repo, create_if_missing=False)
                            pushed_gh = bool(gh_r.get("ok"))
                            gh_url = gh_r.get("url", "")
                cur.update({
                    "stage": "MERGED",
                    "status": "merged",
                    "pushed": pushed_drive,
                    "pushed_github": pushed_gh,
                    "github_url": gh_url,
                    "merged_at": datetime.datetime.utcnow().isoformat(),
                })
                st_file.write_text(json.dumps(cur, indent=2), encoding="utf-8")
                notes = []
                if pushed_drive:
                    notes.append("Drive")
                if pushed_gh:
                    notes.append("GitHub")
                suffix = f" (pushed to {' + '.join(notes)})" if notes else ""
                append_event("merged", tid, f"Approved & merged {tid}{suffix}")
            elif decision in ("reject", "rejected", "dismiss"):
                cur.update({"stage": "REJECTED", "status": "rejected"})
                st_file.write_text(json.dumps(cur, indent=2), encoding="utf-8")
                append_event("rejected", tid, f"Rejected {tid}")
            else:
                CANCEL_EVENT.clear()
                ensure_hot_repo(repo)
                mod = load_brain_module()
                mod.run_task(tid, repo, prompt, spec_dir=spec_dir, standards=standards, cancel_event=CANCEL_EVENT)
        except Exception as exc:
            print(f"[MAJORANA-WORKER] ERROR on {tid}: {exc}", flush=True)
            append_event("blocked", tid, f"Worker error: {exc}")
        finally:
            STATE.update({"task_id": None, "repo": None, "model": None})
            TASK_Q.task_done()


def watchdog_loop():
    while True:
        time.sleep(10)
        if STATE["task_id"] or STATE["switching_model"] or has_pending_hitl():
            touch_activity()
            continue
        if time.time() - LAST_ACTIVITY > IDLE_TIMEOUT_SEC:
            print("[WATCHDOG] 15-min idle timeout reached.", flush=True)
            touch_activity()


def ensure_hot_repo(repo_name: str) -> str:
    hot_dir = f"{HOT}/repos/{repo_name}"
    if not os.path.exists(hot_dir) and os.path.exists(SYNC_SCRIPT):
        subprocess.run(["bash", SYNC_SCRIPT, repo_name, "bootstrap"], check=False)
    os.makedirs(hot_dir, exist_ok=True)
    return hot_dir


def get_agent_os_state(repo_name: str) -> dict:
    repos = read_json(f"{COLD}/config/repos.json")
    default_prof = repos.get(repo_name, {}).get("profile", "vite-react")
    profiles = sorted([os.path.basename(p) for p in glob.glob(f"{PROFILES_DIR}/*") if os.path.isdir(p)])
    hot_dir = ensure_hot_repo(repo_name)
    os_dir = os.path.join(hot_dir, "agent-os")

    product = {}
    for fn in ("mission.md", "roadmap.md", "tech-stack.md"):
        fp = os.path.join(os_dir, "product", fn)
        product[fn] = open(fp, "r", encoding="utf-8").read() if os.path.exists(fp) else ""

    idx_fp = os.path.join(os_dir, "standards", "index.yml")
    index_yml = open(idx_fp, "r", encoding="utf-8").read() if os.path.exists(idx_fp) else ""

    standards = []
    for fp in sorted(glob.glob(os.path.join(os_dir, "standards", "*.md"))):
        name = os.path.basename(fp)
        standards.append({"path": f"standards/{name}", "name": name, "content": open(fp, "r", encoding="utf-8").read()})

    specs = []
    for sp_dir in sorted(glob.glob(os.path.join(os_dir, "specs", "*")), reverse=True):
        if os.path.isdir(sp_dir):
            slug = os.path.basename(sp_dir)
            plan_fp = os.path.join(sp_dir, "plan.md")
            shape_fp = os.path.join(sp_dir, "shape.md")
            specs.append({
                "dir": slug,
                "slug": slug,
                "plan": open(plan_fp, "r", encoding="utf-8").read() if os.path.exists(plan_fp) else "",
                "shape": open(shape_fp, "r", encoding="utf-8").read() if os.path.exists(shape_fp) else "",
            })

    return {
        "repo": repo_name,
        "default_profile": default_prof,
        "profiles": profiles,
        "product": product,
        "index_yml": index_yml,
        "standards": standards,
        "specs": specs,
    }


def list_proposals() -> list[dict]:
    out = []
    for fp in sorted(glob.glob(f"{PROPOSALS_DIR}/*.md"), reverse=True):
        out.append({"id": pathlib.Path(fp).stem, "content": open(fp, "r", encoding="utf-8").read()})
    return out


import sys as _v16_sys
from pathlib import Path as _V16Path
_V16_FACTORY_DIR = str(_V16Path(__file__).resolve().parent.parent)
if _V16_FACTORY_DIR not in _v16_sys.path:
    _v16_sys.path.insert(0, _V16_FACTORY_DIR)
from app_v16_routes import V16Routes
V16_ROUTES = V16Routes(
    cold_dir=os.environ.get("COLD", "/content/drive/MyDrive/colab_agent_workspace"),
    hot_dir=os.environ.get("HOT", "/content/hot"),
)


class FactoryHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _json(self, obj, code=200):
        raw = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if V16_ROUTES.handle_get(self):
            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path in ("/", "/index.html"):
            valley = pathlib.Path(__file__).with_name("valley_v16.html")
            if not valley.exists():
                alt = pathlib.Path("/content/drive/MyDrive/majoranawp/valley.html")
                if alt.exists():
                    shutil.copy2(alt, valley)
            if valley.exists():
                body = valley.read_bytes()
            else:
                body = b"<h1>m4n Factory Running</h1><p>Place valley_v16.html in factory/web/valley_v16.html and reload.</p>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        # Live static preview for any repo file: GET /preview/<repo>/<path>
        if path.startswith("/preview/"):
            rest = urllib.parse.unquote(path[len("/preview/"):])
            parts = rest.split("/", 1)
            repo = parts[0] if parts else ""
            rel = parts[1] if len(parts) > 1 and parts[1] else "index.html"
            try:
                fp = safe_repo_file(repo, rel)
                if fp.is_dir():
                    fp = fp / "index.html"
                if not fp.exists() or not fp.is_file():
                    self.send_response(404)
                    self.end_headers()
                    self.wfile.write(f"File not found: {rel}".encode("utf-8"))
                    return
                ctype, _ = mimetypes.guess_type(str(fp))
                body = fp.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", ctype or "application/octet-stream")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            except Exception as exc:
                self.send_response(403)
                self.end_headers()
                self.wfile.write(str(exc).encode("utf-8"))
                return

        if path == "/api/files/tree":
            repo = qs.get("repo", ["my-vite-app"])[0]
            try:
                base = pathlib.Path(ensure_hot_repo(repo)).resolve()
                files = []
                for root, dirs, fnames in os.walk(base):
                    dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
                    for fn in sorted(fnames):
                        fp = pathlib.Path(root) / fn
                        rel = str(fp.relative_to(base))
                        files.append({"path": rel, "size": fp.stat().st_size, "is_html": fp.suffix.lower() in (".html", ".htm")})
                        if len(files) >= 250:
                            break
                    if len(files) >= 250:
                        break
                return self._json({"ok": True, "repo": repo, "files": files, "has_github_token": bool(get_github_token())})
            except Exception as exc:
                return self._json({"ok": False, "error": str(exc)}, 400)

        if path == "/api/files/read":
            repo = qs.get("repo", ["my-vite-app"])[0]
            rel = qs.get("path", [""])[0]
            try:
                fp = safe_repo_file(repo, rel)
                if not fp.exists() or not fp.is_file():
                    return self._json({"ok": False, "error": "File not found"}, 404)
                content = fp.read_text(encoding="utf-8", errors="replace")[:120000]
                return self._json({"ok": True, "repo": repo, "path": rel, "content": content, "size": fp.stat().st_size})
            except Exception as exc:
                return self._json({"ok": False, "error": str(exc)}, 403)

        if path == "/api/config":
            return self._json({
                "repos": read_json(f"{COLD}/config/repos.json"),
                "models": read_json(f"{COLD}/config/models.json"),
                "has_github_token": bool(get_github_token()),
            })

        if path == "/api/agent-os":
            repo = qs.get("repo", ["my-vite-app"])[0]
            return self._json(get_agent_os_state(repo))

        if path == "/api/proposals":
            return self._json(list_proposals())

        if path == "/api/status":
            rem = max(0, int(IDLE_TIMEOUT_SEC - (time.time() - LAST_ACTIVITY)))
            return self._json({
                "llm": active_model_info(),
                "queued": TASK_Q.qsize(),
                "active": dict(STATE),
                "watchdog": {"enabled": True, "paused": bool(STATE["task_id"] or has_pending_hitl()), "remaining_sec": rem},
            })

        if path == "/api/events":
            events = []
            if os.path.exists(EVENTS_LOG):
                with open(EVENTS_LOG, "r", encoding="utf-8") as f:
                    for line in f.readlines()[-150:]:
                        try:
                            events.append(json.loads(line))
                        except Exception:
                            pass
            return self._json(events)

        if path == "/api/stream":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            pos = os.path.getsize(EVENTS_LOG) if os.path.exists(EVENTS_LOG) else 0
            try:
                while True:
                    if os.path.exists(EVENTS_LOG):
                        if os.path.getsize(EVENTS_LOG) < pos:
                            pos = 0
                        with open(EVENTS_LOG, "r", encoding="utf-8") as f:
                            f.seek(pos)
                            for line in f:
                                if line.strip():
                                    self.wfile.write(f"data: {line.strip()}\n\n".encode("utf-8"))
                                    self.wfile.flush()
                            pos = f.tell()
                    time.sleep(0.5)
            except Exception:
                return

        self._json({"error": "not found"}, 404)

    def do_POST(self):
        if V16_ROUTES.handle_post(self):
            return
        touch_activity()
        length = int(self.headers.get("Content-Length", "0") or "0")
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
        except json.JSONDecodeError as exc:
            return self._json({"ok": False, "error": f"Invalid JSON: {exc}"}, 400)
        path = urllib.parse.urlparse(self.path).path

        if path == "/api/watchdog/ping":
            return self._json({"ok": True})

        if path == "/api/repos/create":
            try:
                res = scaffold_new_repo(
                    name=body.get("name", ""),
                    template=body.get("template", "html-vanilla"),
                    private=bool(body.get("private", True)),
                    push_github=bool(body.get("push_github", False)),
                )
                return self._json(res, 201)
            except Exception as exc:
                return self._json({"ok": False, "error": str(exc)}, 400)

        if path == "/api/repos/push":
            repo = body.get("repo", "")
            if not repo:
                return self._json({"ok": False, "error": "repo is required"}, 400)
            res = push_repo_to_github(repo, private=bool(body.get("private", True)), create_if_missing=True)
            if res.get("ok"):
                append_event("merged", "github-push", f"Ink Mai pushed {repo} to GitHub ({res.get('url', '')})")
            return self._json(res, 200 if res.get("ok") else 400)

        if path == "/api/files/write":
            repo = body.get("repo", "")
            rel = body.get("path", "")
            if not repo or not rel:
                return self._json({"ok": False, "error": "repo and path are required"}, 400)
            try:
                fp = safe_repo_file(repo, rel)
                fp.parent.mkdir(parents=True, exist_ok=True)
                content = body.get("content", "")
                fp.write_text(content, encoding="utf-8")
                return self._json({"ok": True, "repo": repo, "path": rel, "bytes": len(content)})
            except Exception as exc:
                return self._json({"ok": False, "error": str(exc)}, 403)

        if path == "/api/tasks/dismiss":
            CANCEL_EVENT.set()
            while not TASK_Q.empty():
                try:
                    TASK_Q.get_nowait()
                    TASK_Q.task_done()
                except Exception:
                    break
            for fp in glob.glob(f"{COLD}/runs/state/*.json"):
                try:
                    d = read_json(fp)
                    if d.get("stage") == "AWAIT_APPROVAL":
                        d.update({"stage": "REJECTED", "status": "dismissed"})
                        pathlib.Path(fp).write_text(json.dumps(d, indent=2), encoding="utf-8")
                except Exception:
                    pass
            STATE.update({"task_id": None, "repo": None, "model": None})
            append_event("rejected", "dismiss", "Dismissed queued/pending requests & killed active CLI")
            return self._json({"ok": True, "dismissed": True})

        if path == "/api/tasks":
            if not body.get("repo") or not body.get("task_id"):
                return self._json({"ok": False, "error": "repo and task_id are required"}, 400)
            TASK_Q.put({
                "repo": body["repo"],
                "model": body.get("model", "majorana-1"),
                "task_id": body["task_id"],
                "prompt": body.get("prompt", ""),
                "spec_dir": body.get("spec_dir", ""),
                "standards": body.get("standards", []),
            })
            return self._json({"ok": True, "queued": TASK_Q.qsize()}, 202)

        if path == "/api/hitl":
            if not body.get("task_id") or not body.get("decision"):
                return self._json({"ok": False, "error": "task_id and decision are required"}, 400)
            tid = body["task_id"]
            st = read_json(f"{COLD}/runs/state/{tid}.json")
            TASK_Q.put({
                "repo": st.get("repo", "my-vite-app"),
                "model": st.get("model", "majorana-1"),
                "task_id": tid,
                "prompt": st.get("prompt", ""),
                "hitl_decision": body["decision"],
            })
            return self._json({"ok": True, "approval": body["decision"]}, 202)

        if path == "/api/model/switch":
            model = (body.get("model") or "").strip()
            if not model:
                return self._json({"ok": False, "error": "model is required"}, 400)
            is_nim = "/" in model or model.startswith("nvidia/")
            write_json(f"{COLD}/config/active_model.json", {"provider": "nvidia-nim" if is_nim else "local-l4", "model": model})
            if is_nim:
                append_event("injecting", "model-switch", f"Brain switched to NVIDIA NIM: {model} (1M context)")
                return self._json({"ok": True, "switching_to": model, "provider": "nvidia-nim"}, 200)
            def _swap():
                STATE["switching_model"] = True
                if os.path.exists(SERVE_SCRIPT):
                    subprocess.run(["bash", SERVE_SCRIPT, model], check=False)
                STATE["switching_model"] = False
            threading.Thread(target=_swap, daemon=True).start()
            append_event("injecting", "model-switch", f"Brain switching to local L4 model: {model}")
            return self._json({"ok": True, "switching_to": model, "provider": "local-l4"}, 202)

        if path == "/api/agent-os/apply-profile":
            repo, prof = body["repo"], body["profile"]
            dst = os.path.join(ensure_hot_repo(repo), "agent-os", "standards")
            os.makedirs(dst, exist_ok=True)
            src = os.path.join(PROFILES_DIR, prof)
            if os.path.isdir(src):
                for fp in glob.glob(f"{src}/*"):
                    shutil.copy2(fp, dst)
            try:
                load_brain_module().rebuild_standards_index(pathlib.Path(ensure_hot_repo(repo)))
            except Exception:
                pass
            append_event("injecting", "agent-os", f"Shiranui applied profile {prof} and rebuilt standards/index.yml", payload={"agent_os_updated": True, "repo": repo})
            return self._json({"ok": True})

        if path == "/api/agent-os/discover":
            repo = body["repo"]
            try:
                mod = load_brain_module()
                wt = pathlib.Path(ensure_hot_repo(repo))
                _, snap = mod.build_repo_snapshot(wt)
                mod.ensure_agent_os_product(wt, repo, "discover", snap, f"Discover mission, tech stack, and standards for {repo}")
            except Exception as exc:
                print(f"[AGENT-OS] discover note: {exc}", flush=True)
            return self._json({"ok": True, "state": get_agent_os_state(repo)})

        if path == "/api/agent-os/shape":
            repo, idea = body["repo"], body["idea"]
            standards = body.get("standards", [])
            try:
                mod = load_brain_module()
                res = mod.shape_spec_with_shiranui(repo, idea, standards=standards, task_id="shape-spec")
                return self._json(res)
            except Exception as exc:
                slug = datetime.datetime.utcnow().strftime("%Y-%m-%d-") + "".join(c if c.isalnum() else "-" for c in idea.lower())[:28].strip("-")
                sp_dir = os.path.join(ensure_hot_repo(repo), "agent-os", "specs", slug)
                os.makedirs(sp_dir, exist_ok=True)
                plan = f"# Plan: {slug}\n\n## Goal\n{idea}\n\n## Standards\n" + "\n".join(f"- {s}" for s in standards) + "\n"
                open(os.path.join(sp_dir, "shape.md"), "w", encoding="utf-8").write(idea + "\n")
                open(os.path.join(sp_dir, "plan.md"), "w", encoding="utf-8").write(plan)
                append_event("injecting", "shape-spec", f"Shiranui saved fallback spec {slug} ({exc})", payload={"agent_os_updated": True, "spec_dir": slug, "repo": repo})
                return self._json({"ok": True, "spec_dir": slug, "shape": idea, "plan": plan})

        if path == "/api/agent-os/save":
            repo, sec = body["repo"], body["section"]
            os_dir = os.path.join(ensure_hot_repo(repo), "agent-os")
            if sec == "standards":
                os.makedirs(f"{os_dir}/standards", exist_ok=True)
                open(f"{os_dir}/standards/index.yml", "w", encoding="utf-8").write(body.get("index_yml", ""))
            elif sec == "product":
                os.makedirs(f"{os_dir}/product", exist_ok=True)
                open(f"{os_dir}/product/mission.md", "w", encoding="utf-8").write(body.get("mission_md", ""))
                open(f"{os_dir}/product/tech-stack.md", "w", encoding="utf-8").write(body.get("stack_md", ""))
            elif sec == "spec" and body.get("spec_dir"):
                sp = f"{os_dir}/specs/{body['spec_dir']}"
                os.makedirs(sp, exist_ok=True)
                open(f"{sp}/plan.md", "w", encoding="utf-8").write(body.get("plan_md", ""))
            append_event("injecting", "agent-os", f"Shiranui saved Agent OS {sec}", payload={"agent_os_updated": True, "repo": repo})
            return self._json({"ok": True})

        if path == "/api/evolve":
            res = subprocess.run(["python3", EVOLVE], capture_output=True, text=True)
            return self._json(json.loads(res.stdout) if res.stdout.strip().startswith("{") else {"ok": False, "message": res.stderr})

        if path == "/api/evolve/apply":
            res = subprocess.run(["python3", EVOLVE, "apply", body["id"]], capture_output=True, text=True)
            return self._json(json.loads(res.stdout) if res.stdout.strip().startswith("{") else {"ok": False, "message": res.stderr})

        self._json({"error": "not found"}, 404)


if __name__ == "__main__":
    threading.Thread(target=worker_loop, daemon=True).start()
    threading.Thread(target=watchdog_loop, daemon=True).start()
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    with socketserver.ThreadingTCPServer(("0.0.0.0", PORT), FactoryHandler) as httpd:
        print(f"[WEB] m4n Factory x Agent Valley UI live on http://127.0.0.1:{PORT}", flush=True)
        httpd.serve_forever()
