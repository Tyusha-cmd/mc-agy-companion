"""Zero-CDN local HTTP server + Edge `--app=` desktop window launcher for the Control Panel."""

from __future__ import annotations

import json
import mimetypes
import os
import subprocess
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

ROOT_DIR = Path(__file__).resolve().parent.parent
PANEL_DIR = ROOT_DIR / "panel"
ASSETS_DIR = ROOT_DIR / "assets"
KB_ITEMS_PATH = ROOT_DIR / "kb" / "items_zh.json"


def find_app_browser() -> str | None:
    """Locate Edge or Chrome for frameless `--app=` desktop window mode."""
    candidates = [
        os.path.join(os.environ.get("ProgramFiles(x86)", ""), "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(os.environ.get("ProgramFiles", ""), "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(os.environ.get("ProgramFiles", ""), "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(os.environ.get("ProgramFiles(x86)", ""), "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google", "Chrome", "Application", "chrome.exe"),
    ]
    for p in candidates:
        if p and os.path.isfile(p):
            return p
    return None


def launch_panel_window(port: int, logger: Callable[[str], None] | None = None) -> bool:
    url = f"http://127.0.0.1:{port}"
    log = logger or (lambda _m: None)
    browser = find_app_browser()
    if browser:
        profile_dir = ROOT_DIR / "runtime" / "panel_profile"
        profile_dir.mkdir(parents=True, exist_ok=True)
        try:
            subprocess.Popen(
                [
                    browser,
                    f"--app={url}",
                    f"--user-data-dir={profile_dir}",
                    "--window-size=1320,860",
                    "--no-first-run",
                    "--no-default-browser-check",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            log(f"Opened desktop panel window via {Path(browser).name} -> {url}")
            return True
        except Exception as e:
            log(f"Failed launching app window ({e}), falling back to default browser.")
    try:
        webbrowser.open(url)
        return True
    except Exception:
        return False


def _safe_asset_path(name: str) -> tuple[Path | None, str, str]:
    """Allow-listed static assets for avatar, skins, CPM previews & .cpmproject downloads."""
    table = {
        "avatar.png": (ASSETS_DIR / "avatar.png", "image/png", ""),
        "icon.png": (ASSETS_DIR / "icon.png", "image/png", ""),
        "xiaoyi_slim.png": (ASSETS_DIR / "skins" / "xiaoyi_slim.png", "image/png", ""),
        "xiaoyi_starry_slim.png": (ASSETS_DIR / "skins" / "xiaoyi_starry_slim.png", "image/png", ""),
        "xiaoyi_preview.png": (ASSETS_DIR / "skins" / "xiaoyi_preview.png", "image/png", ""),
        "xiaoyi_starry_preview.png": (ASSETS_DIR / "skins" / "xiaoyi_starry_preview.png", "image/png", ""),
        "xiaoyi_mint_3d.cpmproject": (ASSETS_DIR / "cpm" / "xiaoyi_mint_3d.cpmproject", "application/octet-stream", "xiaoyi_mint_3d.cpmproject"),
        "xiaoyi_starry_3d.cpmproject": (ASSETS_DIR / "cpm" / "xiaoyi_starry_3d.cpmproject", "application/octet-stream", "xiaoyi_starry_3d.cpmproject"),
    }
    item = table.get(name)
    if not item:
        return None, "", ""
    path, ctype, dl = item
    return (path if path.is_file() else None), ctype, dl


def load_item_zh_map() -> dict[str, str]:
    if not KB_ITEMS_PATH.exists():
        return {}
    try:
        raw = json.loads(KB_ITEMS_PATH.read_text(encoding="utf-8", errors="replace"))
        if isinstance(raw, dict):
            # Support both {"minecraft:iron_ingot": "铁锭"} and list forms
            out: dict[str, str] = {}
            for k, v in raw.items():
                key = str(k).lower()
                for prefix in ("item.minecraft.", "block.minecraft.", "minecraft."):
                    if key.startswith(prefix):
                        key = key[len(prefix):]
                        break
                if isinstance(v, str):
                    out[key] = v
                elif isinstance(v, dict) and v.get("zh"):
                    out[key] = str(v["zh"])
            return out
        if isinstance(raw, list):
            out = {}
            for it in raw:
                if isinstance(it, dict):
                    iid = str(it.get("id") or "").replace("minecraft:", "").lower()
                    name = str(it.get("zh") or it.get("name_zh") or "")
                    if iid and name:
                        out[iid] = name
            return out
    except Exception:
        pass
    return {}


class PanelServer:
    def __init__(self, handlers: dict[str, Callable[..., Any]], port: int = 8780, logger: Callable[[str], None] | None = None) -> None:
        self.handlers = handlers
        self.port = int(port)
        self._log = logger or (lambda _m: None)
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._items_zh = load_item_zh_map()

    def start(self) -> int:
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return  # Silence per-request console spam

            def _send_bytes(self, status: int, data: bytes, content_type: str, download_name: str = "") -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                if download_name:
                    self.send_header("Content-Disposition", f'attachment; filename="{download_name}"')
                self.end_headers()
                self.wfile.write(data)

            def _send_json(self, status: int, obj: Any) -> None:
                raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self._send_bytes(status, raw, "application/json; charset=utf-8")

            def _read_json(self) -> dict[str, Any]:
                length = int(self.headers.get("Content-Length") or 0)
                if length <= 0 or length > 16 * 1024 * 1024:
                    return {}
                try:
                    return json.loads(self.rfile.read(length).decode("utf-8", errors="replace"))
                except Exception:
                    return {}

            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                p = parsed.path

                if p == "/" or p == "/index.html":
                    f = PANEL_DIR / "index.html"
                    if f.is_file():
                        return self._send_bytes(200, f.read_bytes(), "text/html; charset=utf-8")
                    return self._send_json(404, {"error": "panel/index.html missing"})

                if p in ("/styles.css", "/app.js"):
                    f = PANEL_DIR / p.lstrip("/")
                    if f.is_file():
                        ct = "text/css; charset=utf-8" if p.endswith(".css") else "application/javascript; charset=utf-8"
                        return self._send_bytes(200, f.read_bytes(), ct)
                    return self._send_json(404, {"error": "missing"})

                if p.startswith("/api/assets/"):
                    name = p[len("/api/assets/"):]
                    fp, ct, dl = _safe_asset_path(name)
                    if fp is None:
                        return self._send_json(404, {"error": "asset not found"})
                    return self._send_bytes(200, fp.read_bytes(), ct or mimetypes.guess_type(str(fp))[0] or "application/octet-stream", dl)

                if p == "/api/items_zh":
                    return self._send_json(200, parent._items_zh)

                if p == "/api/state":
                    fn = parent.handlers.get("get_state")
                    return self._send_json(200, fn() if fn else {})

                if p == "/api/logs":
                    fn = parent.handlers.get("get_logs")
                    qs = parse_qs(parsed.query)
                    limit = int((qs.get("limit") or ["120"])[0])
                    return self._send_json(200, {"lines": fn(limit) if fn else []})

                if p == "/api/schematics":
                    fn = parent.handlers.get("list_schematics")
                    return self._send_json(200, fn() if fn else {"files": [], "presets": []})

                return self._send_json(404, {"error": "not found"})

            def do_POST(self) -> None:
                parsed = urlparse(self.path)
                p = parsed.path
                body = self._read_json()

                route_map = {
                    "/api/config": "update_config",
                    "/api/command": "command",
                    "/api/bot/connect": "bot_connect",
                    "/api/bot/disconnect": "bot_disconnect",
                    "/api/bot/action": "bot_action",
                    "/api/skin/switch": "skin_switch",
                    "/api/setup/cpm": "setup_cpm",
                    "/api/setup/viaproxy": "setup_viaproxy",
                    "/api/fallback/test": "fallback_test",
                    "/api/schematics/inspect": "schematic_inspect",
                    "/api/schematics/layer": "schematic_layer",
                    "/api/schematics/upload": "schematic_upload",
                    "/api/schematics/generate": "schematic_generate",
                    "/api/build/start": "build_start",
                    "/api/build/pause": "build_pause",
                    "/api/build/resume": "build_resume",
                    "/api/build/cancel": "build_cancel",
                    "/api/build/resume_checkpoint": "build_resume_checkpoint",
                }
                key = route_map.get(p)
                if not key or key not in parent.handlers:
                    return self._send_json(404, {"ok": False, "error": f"unknown endpoint: {p}"})
                try:
                    out = parent.handlers[key](body)
                    code = 200 if (not isinstance(out, dict) or out.get("ok", True)) else 400
                    return self._send_json(code, out if isinstance(out, dict) else {"ok": True, "result": out})
                except Exception as e:
                    return self._send_json(500, {"ok": False, "error": str(e)[:220]})

        # Try configured port, fall back gracefully to ephemeral if busy
        try:
            self._server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        except OSError:
            self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = int(self._server.server_address[1])

        self._thread = threading.Thread(target=self._server.serve_forever, name="mc-panel-http", daemon=True)
        self._thread.start()
        self._log(f"Control panel server listening on http://127.0.0.1:{self.port}")
        return self.port

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None
