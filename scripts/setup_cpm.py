#!/usr/bin/env python3
"""Download and verify Customizable Player Models (CPM) Fabric mod from Modrinth."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR / "src") not in sys.path:
    sys.path.insert(0, str(ROOT_DIR / "src"))

from config import load_config, resolve_mc_instance_from_config

UA = "mc-agy-companion/2.0 (https://github.com/Tyusha-cmd/mc-agy-companion)"


def is_valid_zip(path: Path) -> bool:
    if not path.is_file() or path.stat().st_size < 1024:
        return False
    try:
        with zipfile.ZipFile(path, "r") as zf:
            return zf.testzip() is None
    except Exception:
        return False


def detect_mc_version(instance_dir: Path, fallback: str = "26.2") -> str:
    inst_json = instance_dir / "minecraftinstance.json"
    if inst_json.exists():
        try:
            data = json.loads(inst_json.read_text(encoding="utf-8", errors="replace"))
            gv = str(data.get("gameVersion") or "").strip()
            if gv:
                return gv
        except Exception:
            pass
    return fallback


def fetch_modrinth_fabric_jar(slug: str, game_version: str) -> tuple[str, str, str, str]:
    params = urllib.parse.urlencode({
        "loaders": json.dumps(["fabric"]),
        "game_versions": json.dumps([game_version]),
    })
    url = f"https://api.modrinth.com/v2/project/{slug}/version?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as resp:
        versions = json.loads(resp.read().decode("utf-8"))
    if not versions:
        raise RuntimeError(f"Modrinth 未找到 {slug} 对应的 Fabric {game_version} 版本")
    chosen = versions[0]
    files = chosen.get("files") or []
    primary = next((f for f in files if f.get("primary")), files[0])
    sha512 = str((primary.get("hashes") or {}).get("sha512") or "")
    return str(chosen.get("version_number") or ""), str(primary["filename"]), str(primary["url"]), sha512


def download_verified(url: str, dest: Path, expected_sha512: str = "") -> None:
    import hashlib

    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".dl_", suffix=dest.suffix, dir=str(dest.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=90) as resp, tmp_path.open("wb") as f:
            shutil.copyfileobj(resp, f)
        if expected_sha512:
            h = hashlib.sha512(tmp_path.read_bytes()).hexdigest()
            if h.lower() != expected_sha512.lower():
                raise RuntimeError(f"SHA-512 校验失败: {url}")
        if not is_valid_zip(tmp_path):
            raise RuntimeError(f"ZIP 校验失败: {url}")
        tmp_path.replace(dest)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def install_mod(slug: str, mods_dir: Path, game_version: str, force: bool = False) -> dict[str, object]:
    ver, fname, url, sha512 = fetch_modrinth_fabric_jar(slug, game_version)
    dest = mods_dir / fname
    if dest.exists() and not force and is_valid_zip(dest):
        return {"slug": slug, "version": ver, "filename": fname, "path": str(dest), "status": "already_installed"}
    # Remove stale older jars for this mod before installing the new one
    patterns = ("custom-player-models", "customplayermodels") if slug == "custom-player-models" else (slug,)
    for existing in list(mods_dir.glob("*.jar")):
        low = existing.name.lower()
        if existing.name != fname and any(p in low for p in patterns):
            try:
                existing.unlink(missing_ok=True)
            except OSError:
                pass
    download_verified(url, dest, expected_sha512=sha512)
    return {"slug": slug, "version": ver, "filename": fname, "path": str(dest), "status": "installed"}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--instance", default="", help="Minecraft instance directory")
    parser.add_argument("--version", default="", help="Minecraft version (auto-detected if empty)")
    parser.add_argument("--with-skinsrestorer", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    cfg = load_config()
    inst = Path(args.instance) if args.instance else resolve_mc_instance_from_config(cfg)
    mods_dir = inst / "mods"
    if not mods_dir.exists():
        print(json.dumps({"ok": False, "error": f"mods 目录不存在: {mods_dir}"}, ensure_ascii=False))
        return 1

    gv = args.version or detect_mc_version(inst, fallback=cfg.bot_target_version or "26.2")
    results = []
    results.append(install_mod("custom-player-models", mods_dir, gv, force=args.force))
    if args.with_skinsrestorer:
        results.append(install_mod("skinsrestorer", mods_dir, gv, force=args.force))

    print(json.dumps({"ok": True, "game_version": gv, "mods_dir": str(mods_dir), "installed": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
