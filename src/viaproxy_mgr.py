"""Managed ViaProxy subprocess bridging MC 26.2 worlds to Mineflayer (26.1)."""

from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable

ROOT_DIR = Path(__file__).resolve().parent.parent
VIAPROXY_JAR = ROOT_DIR / "runtime" / "viaproxy" / "ViaProxy-3.5.1.jar"


def find_java_executable() -> str | None:
    on_path = shutil.which("java") or shutil.which("java.exe")
    if on_path:
        return on_path
    cf_runtime = Path.home() / "curseforge" / "minecraft" / "Install" / "runtime"
    if cf_runtime.exists():
        candidates = sorted(
            cf_runtime.rglob("java.exe"),
            key=lambda p: (
                0 if "epsilon" in str(p).lower() else 1 if "delta" in str(p).lower() else 2,
                str(p),
            ),
        )
        if candidates:
            return str(candidates[0])
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        mc_rt = Path(appdata) / ".minecraft" / "runtime"
        if mc_rt.exists():
            found = list(mc_rt.rglob("java.exe"))
            if found:
                return str(found[0])
    return None


def _is_port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.25):
            return True
    except OSError:
        return False


def wait_for_tcp(
    host: str,
    port: int,
    timeout_sec: float = 12.0,
    is_alive: Callable[[], bool] | None = None,
) -> bool:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        if is_alive is not None and not is_alive():
            return False
        if _is_port_open(host, port):
            return True
        time.sleep(0.25)
    return False


class ViaProxyManager:
    def __init__(self, logger: Callable[[str], None] | None = None) -> None:
        self._log = logger or (lambda _m: None)
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._recent: deque[str] = deque(maxlen=40)
        self.bind_port: int | None = None
        self.target: str = ""
        self.last_error: str = ""

    @staticmethod
    def status() -> dict[str, object]:
        java_exe = find_java_executable()
        jar_ok = VIAPROXY_JAR.exists() and VIAPROXY_JAR.stat().st_size > 1_000_000
        return {
            "jar_installed": jar_ok,
            "jar_path": str(VIAPROXY_JAR),
            "java_path": java_exe or "",
            "ready": bool(jar_ok and java_exe),
        }

    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def start(
        self,
        backend_host: str,
        backend_port: int,
        bind_port: int = 25566,
        backend_version: str = "26.2",
        timeout_sec: float = 18.0,
    ) -> tuple[bool, str]:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                if self.bind_port == bind_port and self.target == f"{backend_host}:{backend_port}":
                    return True, f"127.0.0.1:{bind_port}"
                self._stop_locked()

            if _is_port_open("127.0.0.1", bind_port):
                self.last_error = f"ViaProxy 桥接端口 {bind_port} 已被其他程序占用"
                return False, self.last_error

            java_exe = find_java_executable()
            if not java_exe:
                self.last_error = "未检测到 Java 运行时（需要 Java 21+）"
                return False, self.last_error
            if not VIAPROXY_JAR.exists():
                self.last_error = "未安装 ViaProxy-3.5.1.jar，请在控制面板点击下载"
                return False, self.last_error

            vp_cwd = VIAPROXY_JAR.parent
            vp_cwd.mkdir(parents=True, exist_ok=True)
            ver_clean = str(backend_version or "26.2").strip().strip("'\"")
            # ViaProxy 3.5.1's optconfig parses bare values like `26.2` as YAML Double -> ClassCastException!
            # Wrapping dotted numeric versions in single quotes forces String deserialization.
            ver_arg = f"'{ver_clean}'" if re.fullmatch(r"\d+\.\d+", ver_clean) else ver_clean
            cmd = [
                java_exe,
                "-Xmx512m",
                "-jar",
                str(VIAPROXY_JAR),
                "cli",
                "--bind-address",
                f"127.0.0.1:{bind_port}",
                "--backend-address",
                f"{backend_host}:{backend_port}",
                "--backend-version",
                ver_arg,
                "--auth-method",
                "NONE",
                "--frontend-online-mode",
                "false",
                "--chat-signing",
                "false",
                "--ignore-protocol-translation-errors",
                "true",
            ]
            self._log(f"Starting ViaProxy: {' '.join(cmd)}")
            creationflags = 0x08000000 if os.name == "nt" else 0
            try:
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(vp_cwd),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    creationflags=creationflags,
                )
            except Exception as e:
                self.last_error = f"启动 ViaProxy 失败: {e}"
                return False, self.last_error

            self._proc = proc
            self.bind_port = bind_port
            self.target = f"{backend_host}:{backend_port}"
            self.last_error = ""

            def _drain() -> None:
                try:
                    if not proc.stdout:
                        return
                    for line in proc.stdout:
                        s = line.strip()
                        if s:
                            self._recent.append(s[-220:])
                            if "ERROR" in s or "Exception" in s:
                                self.last_error = s[-180:]
                                self._log(f"[ViaProxy] {s[:200]}")
                finally:
                    try:
                        if proc.stdout:
                            proc.stdout.close()
                    except Exception:
                        pass

            threading.Thread(target=_drain, name="viaproxy-stdout", daemon=True).start()

        if wait_for_tcp("127.0.0.1", bind_port, timeout_sec=timeout_sec, is_alive=lambda: proc.poll() is None):
            self._log(f"ViaProxy ready on 127.0.0.1:{bind_port} -> {backend_host}:{backend_port} ({backend_version})")
            return True, f"127.0.0.1:{bind_port}"

        with self._lock:
            alive = self._proc is not None and self._proc.poll() is None
            if not alive:
                tail = " | ".join(list(self._recent)[-3:])
                self.last_error = tail or "ViaProxy 进程意外退出"
            else:
                self.last_error = f"等待 ViaProxy 端口 {bind_port} 就绪超时"
            self._stop_locked()
            return False, self.last_error

    def _stop_locked(self) -> None:
        if self._proc is None:
            return
        proc = self._proc
        self._proc = None
        try:
            proc.terminate()
            proc.wait(timeout=3.0)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        try:
            if proc.stdout:
                proc.stdout.close()
        except Exception:
            pass

    def stop(self) -> None:
        with self._lock:
            self._stop_locked()
