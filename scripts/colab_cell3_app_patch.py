# =============================================================================
# m4n Factory × Agent OS v3 — Colab Cell 3 Drop-in Patch for Agent Valley UI
# =============================================================================
# 1. Upload `m4n-agent-valley-anatomical.html` to:
#    /content/drive/MyDrive/colab_agent_workspace/factory/web/valley.html
# 2. Run this cell right after Cell 3 writes `factory/web/app.py` (or paste
#    into Cell 3 before launching `app.py`) so `GET /` serves Agent Valley UI
#    while keeping every `/api/*` endpoint intact!
# =============================================================================
import pathlib

COLD = pathlib.Path("/content/drive/MyDrive/colab_agent_workspace")
APP_PY = COLD / "factory/web/app.py"
VALLEY_HTML = COLD / "factory/web/valley.html"

assert APP_PY.exists(), f"Missing {APP_PY} — run Cell 3 first to generate app.py."
assert VALLEY_HTML.exists(), f"Upload m4n-agent-valley-anatomical.html to {VALLEY_HTML} first."

src = APP_PY.read_text(encoding="utf-8")
SNIPPET = """
        if path == "/" or path == "/index.html":
            valley_file = pathlib.Path(__file__).with_name("valley.html")
            if valley_file.exists():
                body = valley_file.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
"""

if "valley.html" not in src:
    target = 'if path == "/":'
    if target in src:
        src = src.replace(target, SNIPPET.lstrip("\n") + "        " + target, 1)
        if "import pathlib" not in src:
            src = "import pathlib\n" + src
        APP_PY.write_text(src, encoding="utf-8")
        print(f"Patched {APP_PY} to serve {VALLEY_HTML} on GET /")
    else:
        print("Could not find `if path == \"/\":` in app.py — please inspect do_GET manually.")
else:
    print("app.py is already patched to serve valley.html.")
