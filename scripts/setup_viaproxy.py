#!/usr/bin/env python3
"""Download and verify official ViaProxy release JAR into runtime/viaproxy/."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT_DIR / "runtime" / "viaproxy"
UA = "mc-agy-companion/2.0 (https://github.com/Tyusha-cmd/mc-agy-companion)"
PINNED_VERSION = "v3.5.1"
PINNED_JAR = "ViaProxy-3.5.1.jar"
PINNED_URL = f"https://github.com/ViaVersion/ViaProxy/releases/download/{PINNED_VERSION}/{PINNED_JAR}"


def is_valid_jar(path: Path) -> bool:
    if not path.is_file() or path.stat().st_size < 1_000_000:
        return False
    try:
        with zipfile.ZipFile(path, "r") as zf:
            return "META-INF/MANIFEST.MF" in zf.namelist()
    except Exception:
        return False


def download_viaproxy(force: bool = False) -> dict[str, object]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    dest = OUT_DIR / PINNED_JAR
    if dest.exists() and not force and is_valid_jar(dest):
        return {"ok": True, "version": PINNED_VERSION, "path": str(dest), "size": dest.stat().st_size, "status": "already_installed"}

    fd, tmp_name = tempfile.mkstemp(prefix=".vp_", suffix=".jar", dir=str(OUT_DIR))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        req = urllib.request.Request(PINNED_URL, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=180) as resp, tmp_path.open("wb") as f:
            shutil.copyfileobj(resp, f)
        if not is_valid_jar(tmp_path):
            raise RuntimeError("ViaProxy JAR 校验失败")
        tmp_path.replace(dest)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)

    return {"ok": True, "version": PINNED_VERSION, "path": str(dest), "size": dest.stat().st_size, "status": "installed"}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    res = download_viaproxy(force=args.force)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
