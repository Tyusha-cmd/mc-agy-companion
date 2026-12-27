"""Zero-CDN local HTTP server + Edge `--app=` desktop window launcher for the Control Panel (v4.0)."""

from __future__ import annotations

import json
import mimetypes
import os
import queue
import subprocess
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

ROOT_DIR = Path(__file__).resolve().parent.parent
PANEL_DIR = ROOT_DIR / "panel"
VENDOR_DIR = PANEL_DIR / "vendor"
ASSETS_DIR = ROOT_DIR / "assets"
KB_ITEMS_PATH = ROOT_DIR / "kb" / "items_zh.json"
MAX_BODY_BYTES = 16 * 1024 * 1024
LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_ALLOWED_VENDOR_EXTS = frozenset({".js", ".css", ".txt", ".json"})


def _safe_vendor_path(name: str) -> tuple[Path | None, str]:
    clean = str(name or "").strip()
    if not clean or "/" in clean or "\\" in clean or ".." in clean or clean.startswith("."):
        return None, ""
    fp = (VENDOR_DIR / clean).resolve()
    try:
        fp.relative_to(VENDOR_DIR.resolve())
    except ValueError:
        return None, ""
    if fp.suffix.lower() not in _ALLOWED_VENDOR_EXTS or not fp.is_file():
        return None, ""
    ct_map = {
        ".js": "application/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".txt": "text/plain; charset=utf-8",
        ".json": "application/json; charset=utf-8",
    }
    return fp, ct_map.get(fp.suffix.lower(), "application/octet-stream")


def _is_allowed_host(host_header: str) -> bool:
    if not host_header:
        return True
    h = host_header.strip().lower()
    if h.startswith("["):
        end = h.find("]")
        hostname = h[1:end] if end > 0 else h
    else:
        hostname = h.split(":", 1)[0]
    return hostname in LOCAL_HOSTS


def _is_allowed_origin(origin_header: str) -> bool:
    """Allow empty Origin (local scripts/curl) or localhost/127.0.0.1 origins; block foreign CSRF origins."""
    if not origin_header or origin_header.strip().lower() == "null":
        return not origin_header  # Reject explicit `Origin: null` cross-origin sandbox requests
    try:
        parsed = urlparse(origin_header.strip())
        if parsed.scheme not in ("http", "https"):
            return False
        return (parsed.hostname or "").lower() in LOCAL_HOSTS
    except Exception:
        return False


def find_app_browser() -> str | None:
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
                    "--window-size=1360,920",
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


class EventBus:
    """Thread-safe zero-dependency SSE broadcast hub with bounded per-client queues."""

    def __init__(self, max_queue: int = 64) -> None:
        self._lock = threading.Lock()
        self._subs: list[queue.Queue[tuple[str, dict[str, Any]]]] = []
        self._max_queue = max_queue

    def subscribe(self) -> queue.Queue[tuple[str, dict[str, Any]]]:
        q: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue(maxsize=self._max_queue)
        with self._lock:
            self._subs.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[tuple[str, dict[str, Any]]]) -> None:
        with self._lock:
            try:
                self._subs.remove(q)
            except ValueError:
                pass

    def publish(self, event: str, data: dict[str, Any]) -> None:
        with self._lock:
            subs = list(self._subs)
        for q in subs:
            try:
                q.put_nowait((event, data))
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait((event, data))
                except Exception:
                    pass

    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subs)


def _safe_asset_path(name: str) -> tuple[Path | None, str, str]:
    table = {
        "avatar.png": (ASSETS_DIR / "avatar.png", "image/png", ""),
        "icon.png": (ASSETS_DIR / "icon.png", "image/png", ""),
        "xiaoyi_slim.png": (ASSETS_DIR / "skins" / "xiaoyi_slim.png", "image/png", ""),
        "xiaoyi_sakura_slim.png": (ASSETS_DIR / "skins" / "xiaoyi_sakura_slim.png", "image/png", ""),
        "xiaoyi_starry_slim.png": (ASSETS_DIR / "skins" / "xiaoyi_starry_slim.png", "image/png", ""),
        "xiaoyi_preview.png": (ASSETS_DIR / "skins" / "xiaoyi_preview.png", "image/png", ""),
        "xiaoyi_sakura_preview.png": (ASSETS_DIR / "skins" / "xiaoyi_sakura_preview.png", "image/png", ""),
        "xiaoyi_starry_preview.png": (ASSETS_DIR / "skins" / "xiaoyi_starry_preview.png", "image/png", ""),
        "xiaoyi_mint_3d.cpmproject": (ASSETS_DIR / "cpm" / "xiaoyi_mint_3d.cpmproject", "application/octet-stream", "xiaoyi_mint_3d.cpmproject"),
        "xiaoyi_sakura_3d.cpmproject": (ASSETS_DIR / "cpm" / "xiaoyi_sakura_3d.cpmproject", "application/octet-stream", "xiaoyi_sakura_3d.cpmproject"),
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
            out: dict[str, str] = {}
            for k, v in raw.items():
                key = str(k).lower()
                for prefix in (
                    "item.minecraft.",
                    "block.minecraft.",
                    "entity.minecraft.",
                    "biome.minecraft.",
                    "enchantment.minecraft.",
                    "effect.minecraft.",
                    "minecraft.",
                ):
                    if key.startswith(prefix):
                        key = key[len(prefix):]
                        break
                if isinstance(v, str) and key not in out:
                    out[key] = v
                elif isinstance(v, dict) and v.get("zh") and key not in out:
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
        self.events = EventBus()
        self._stop_flag = threading.Event()

    def start(self) -> int:
        self._stop_flag.clear()
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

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

            def _read_json(self) -> tuple[bool, int, dict[str, Any] | str]:
                raw_len = self.headers.get("Content-Length")
                if raw_len is None or str(raw_len).strip() == "":
                    length = 0
                else:
                    try:
                        length = int(raw_len)
                    except ValueError:
                        return False, 400, "非法 Content-Length 请求头"
                if length < 0:
                    return False, 400, "Content-Length 不能为负数"
                if length > MAX_BODY_BYTES:
                    return False, 413, "请求体过大（超过 16MB 限制）"
                if length == 0:
                    return True, 200, {}
                raw_body = self.rfile.read(length)
                try:
                    parsed = json.loads(raw_body.decode("utf-8"))
                except Exception:
                    return False, 400, "非法 JSON 请求体"
                if not isinstance(parsed, dict):
                    return False, 400, "请求 JSON 必须为对象"
                return True, 200, parsed

            def do_GET(self) -> None:
                try:
                    if not _is_allowed_host(self.headers.get("Host", "")):
                        return self._send_json(403, {"ok": False, "error": "forbidden host"})
                    parsed = urlparse(self.path)
                    p = parsed.path

                    if p == "/" or p == "/index.html":
                        f = PANEL_DIR / "index.html"
                        if f.is_file():
                            return self._send_bytes(200, f.read_bytes(), "text/html; charset=utf-8")
                        return self._send_json(404, {"error": "panel/index.html missing"})

                    if p in ("/styles.css", "/app.js", "/pov3d.js"):
                        f = PANEL_DIR / p.lstrip("/")
                        if f.is_file():
                            ct = "text/css; charset=utf-8" if p.endswith(".css") else "application/javascript; charset=utf-8"
                            return self._send_bytes(200, f.read_bytes(), ct)
                        return self._send_json(404, {"error": "missing"})

                    if p == "/api/events":
                        self.send_response(200)
                        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                        self.send_header("Cache-Control", "no-cache")
                        self.send_header("Connection", "keep-alive")
                        self.send_header("X-Accel-Buffering", "no")
                        self.end_headers()
                        sub_q = parent.events.subscribe()
                        try:
                            self.wfile.write(b": connected\n\n")
                            self.wfile.flush()
                            last_ping = time.monotonic()
                            while not parent._stop_flag.is_set():
                                try:
                                    ev_name, ev_data = sub_q.get(timeout=0.8)
                                    payload = f"event: {ev_name}\ndata: {json.dumps(ev_data, ensure_ascii=False)}\n\n".encode("utf-8")
                                    self.wfile.write(payload)
                                    self.wfile.flush()
                                    last_ping = time.monotonic()
                                except queue.Empty:
                                    if time.monotonic() - last_ping >= 12.0:
                                        self.wfile.write(b": keepalive\n\n")
                                        self.wfile.flush()
                                        last_ping = time.monotonic()
                        except Exception:
                            pass
                        finally:
                            parent.events.unsubscribe(sub_q)
                        return

                    if p == "/api/mc-atlas.png":
                        fn = parent.handlers.get("get_mc_atlas_png")
                        data = fn() if fn else None
                        if not data:
                            return self._send_json(404, {"ok": False, "error": "atlas unavailable"})
                        self.send_response(200)
                        self.send_header("Content-Type", "image/png")
                        self.send_header("Content-Length", str(len(data)))
                        self.send_header("Cache-Control", "public, max-age=86400")
                        self.end_headers()
                        self.wfile.write(data)
                        return

                    if p == "/api/mc-atlas.json":
                        fn = parent.handlers.get("get_mc_atlas_manifest")
                        return self._send_json(200, fn() if fn else {"grid": 16, "tilePx": 16, "blocks": {}, "defaultTile": 0})

                    if p == "/api/skin/list":
                        fn = parent.handlers.get("skin_list")
                        return self._send_json(200, {"ok": True, "skins": fn() if fn else []})

                    if p.startswith("/api/skin/custom/"):
                        fname = p[len("/api/skin/custom/"):]
                        fn = parent.handlers.get("skin_custom_png")
                        data = fn(fname) if fn else None
                        if not data:
                            return self._send_json(404, {"ok": False, "error": "skin not found"})
                        return self._send_bytes(200, data, "image/png")

                    if p == "/api/journal":
                        fn = parent.handlers.get("get_journal")
                        return self._send_json(200, {"ok": True, "entries": fn() if fn else []})

                    if p.startswith("/vendor/"):
                        name = p[len("/vendor/"):]
                        fp, ct = _safe_vendor_path(name)
                        if fp is None:
                            return self._send_json(404, {"error": "vendor asset not found"})
                        return self._send_bytes(200, fp.read_bytes(), ct)

                    if p.startswith("/api/mc-icon/") and p.endswith(".png"):
                        name = p[len("/api/mc-icon/") : -4]
                        fn = parent.handlers.get("get_mc_icon")
                        data = fn(name) if fn else None
                        if not data:
                            return self._send_json(404, {"ok": False, "error": "icon not found"})
                        self.send_response(200)
                        self.send_header("Content-Type", "image/png")
                        self.send_header("Content-Length", str(len(data)))
                        self.send_header("Cache-Control", "public, max-age=86400")
                        self.end_headers()
                        self.wfile.write(data)
                        return

                    if p == "/api/bot/pov":
                        fn = parent.handlers.get("get_bot_pov")
                        return self._send_json(200, fn() if fn else {"ok": False, "connected": False, "pov": None})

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
                        raw_limit = (qs.get("limit") or ["120"])[0]
                        try:
                            limit = int(raw_limit)
                        except ValueError:
                            return self._send_json(400, {"ok": False, "error": "limit 必须为整数"})
                        return self._send_json(200, {"lines": fn(limit) if fn else []})

                    if p == "/api/schematics":
                        fn = parent.handlers.get("list_schematics")
                        return self._send_json(200, fn() if fn else {"files": [], "presets": []})

                    return self._send_json(404, {"error": "not found"})
                except Exception as e:
                    return self._send_json(500, {"ok": False, "error": str(e)[:220]})

            def do_POST(self) -> None:
                if not _is_allowed_host(self.headers.get("Host", "")):
                    return self._send_json(403, {"ok": False, "error": "forbidden host"})
                if not _is_allowed_origin(self.headers.get("Origin", "")):
                    return self._send_json(403, {"ok": False, "error": "cross-origin request blocked"})

                parsed = urlparse(self.path)
                p = parsed.path

                ok, err_code, payload = self._read_json()
                if not ok:
                    return self._send_json(err_code, {"ok": False, "error": payload})
                assert isinstance(payload, dict)

                route_map = {
                    "/api/config": "update_config",
                    "/api/command": "command",
                    "/api/preset": "apply_preset",
                    "/api/memory": "memory",
                    "/api/waypoints": "waypoints",
                    "/api/bot/connect": "bot_connect",
                    "/api/bot/disconnect": "bot_disconnect",
                    "/api/bot/action": "bot_action",
                    "/api/skin/switch": "skin_switch",
                    "/api/skin/upload": "skin_upload",
                    "/api/skin/fetch": "skin_fetch",
                    "/api/skin/delete": "skin_delete",
                    "/api/setup/cpm": "setup_cpm",
                    "/api/setup/viaproxy": "setup_viaproxy",
                    "/api/fallback/test": "fallback_test",
                    "/api/schematics/inspect": "schematic_inspect",
                    "/api/schematics/layer": "schematic_layer",
                    "/api/schematics/material_diff": "schematic_material_diff",
                    "/api/schematics/upload": "schematic_upload",
                    "/api/schematics/generate": "schematic_generate",
                    "/api/schematics/bilibili": "schematic_bilibili",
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
                    out = parent.handlers[key](payload)
                    code = 200 if (not isinstance(out, dict) or out.get("ok", True)) else 400
                    return self._send_json(code, out if isinstance(out, dict) else {"ok": True, "result": out})
                except ValueError as e:
                    return self._send_json(400, {"ok": False, "error": str(e)[:220]})
                except Exception as e:
                    return self._send_json(500, {"ok": False, "error": str(e)[:220]})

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
        self._stop_flag.set()
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None
