"""Custom & built-in Minecraft skin manager (Zero-Git-Leakage, PNG validation, Mojang fetch)."""

from __future__ import annotations

import base64
import io
import json
import os
import re
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CUSTOM_DIR = ROOT_DIR / "runtime" / "custom_skins"
MAX_SKIN_BYTES = 512 * 1024
SAFE_ID_RE = re.compile(r"^[a-z0-9_-]{1,40}$")
SAFE_FILE_RE = re.compile(r"^[a-z0-9_-]{1,40}\.png$")
SAFE_MC_NAME_RE = re.compile(r"^[A-Za-z0-9_]{3,16}$")

BUILTIN_SKINS: list[dict[str, Any]] = [
    {
        "id": "mint_3d",
        "label": "青柠学院",
        "subtitle": "柔雾薄荷渐变 · 奶白水手裙",
        "model": "slim",
        "url": "/api/assets/xiaoyi_slim.png",
        "builtin": True,
        "accent": "#6ec6b2",
    },
    {
        "id": "sakura_3d",
        "label": "樱猫卫衣",
        "subtitle": "奶茶粉金 · 猫耳针织卫衣",
        "model": "slim",
        "url": "/api/assets/xiaoyi_sakura_slim.png",
        "builtin": True,
        "accent": "#e894ac",
    },
    {
        "id": "starry_3d",
        "label": "星穹魔女",
        "subtitle": "午夜星辰 · 鎏金披肩礼裙",
        "model": "slim",
        "url": "/api/assets/xiaoyi_starry_slim.png",
        "builtin": True,
        "accent": "#7aa2f0",
    },
]


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".skin_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def sanitize_skin_id(raw: str) -> str:
    s = re.sub(r"[^a-z0-9_-]+", "_", str(raw or "").strip().lower()).strip("_-")
    if not s:
        s = "skin"
    return s[:40]


def validate_skin_png(raw_bytes: bytes) -> tuple[bytes, int, int]:
    """Ensure bytes represent a valid 64x64 or 64x32 PNG skin under 512 KB."""
    if not raw_bytes or len(raw_bytes) > MAX_SKIN_BYTES:
        raise ValueError("皮肤文件大小必须在 1B–512KB 之间")
    try:
        with Image.open(io.BytesIO(raw_bytes)) as im:
            im.load()
            w, h = im.size
            if (w, h) not in ((64, 64), (64, 32)):
                raise ValueError(f"皮肤尺寸必须是 64×64 或 64×32（当前 {w}×{h}）")
            rgba = im.convert("RGBA")
            buf = io.BytesIO()
            rgba.save(buf, format="PNG")
            return buf.getvalue(), w, h
    except ValueError:
        raise
    except Exception as e:
        raise ValueError(f"无法解析 PNG 皮肤文件：{e}") from e


def _decode_b64_or_bytes(data: bytes | str) -> bytes:
    if isinstance(data, bytes):
        return data
    txt = str(data or "").strip()
    if "," in txt and txt.startswith("data:"):
        txt = txt.split(",", 1)[1]
    if not txt:
        raise ValueError("皮肤数据为空")
    try:
        return base64.b64decode(txt, validate=False)
    except Exception as e:
        raise ValueError("Base64 皮肤解码失败") from e


class SkinManager:
    def __init__(self, custom_dir: Path | None = None) -> None:
        self.custom_dir = Path(custom_dir) if custom_dir is not None else DEFAULT_CUSTOM_DIR

    def _meta_path(self, skin_id: str) -> Path:
        return self.custom_dir / f"{skin_id}.json"

    def _png_path(self, skin_id: str) -> Path:
        return self.custom_dir / f"{skin_id}.png"

    def list_skins(self) -> list[dict[str, Any]]:
        items = [dict(s) for s in BUILTIN_SKINS]
        if not self.custom_dir.is_dir():
            return items
        for png in sorted(self.custom_dir.glob("*.png"), key=lambda p: p.stat().st_mtime, reverse=True):
            if not SAFE_FILE_RE.match(png.name):
                continue
            sid = png.stem
            label = sid
            subtitle = "本地自定义皮肤"
            model = "slim"
            mp = self._meta_path(sid)
            if mp.is_file():
                try:
                    meta = json.loads(mp.read_text(encoding="utf-8", errors="replace"))
                    label = str(meta.get("label") or sid)[:24]
                    subtitle = str(meta.get("subtitle") or subtitle)[:40]
                    model = "default" if meta.get("model") == "default" else "slim"
                except Exception:
                    pass
            items.append({
                "id": f"custom:{sid}",
                "label": label,
                "subtitle": subtitle,
                "model": model,
                "url": f"/api/skin/custom/{png.name}",
                "builtin": False,
                "accent": "#94a3b8",
            })
        return items

    def get_custom_png(self, filename: str) -> bytes | None:
        clean = str(filename or "").strip()
        if not SAFE_FILE_RE.match(clean):
            return None
        fp = (self.custom_dir / clean).resolve()
        try:
            fp.relative_to(self.custom_dir.resolve())
        except ValueError:
            return None
        return fp.read_bytes() if fp.is_file() else None

    def save_uploaded_skin(
        self,
        name: str,
        data_b64_or_bytes: bytes | str,
        model: str = "slim",
        subtitle: str = "本地上传 PNG",
    ) -> dict[str, Any]:
        raw = _decode_b64_or_bytes(data_b64_or_bytes)
        clean_png, w, h = validate_skin_png(raw)
        sid = sanitize_skin_id(name)
        mdl = "default" if str(model).lower() in ("default", "classic", "steve") else "slim"
        _atomic_write_bytes(self._png_path(sid), clean_png)
        meta = {
            "id": sid,
            "label": str(name or sid).strip()[:24] or sid,
            "subtitle": f"{subtitle} ({w}×{h})",
            "model": mdl,
        }
        _atomic_write_bytes(self._meta_path(sid), json.dumps(meta, ensure_ascii=False, indent=2).encode("utf-8"))
        return {
            "id": f"custom:{sid}",
            "label": meta["label"],
            "subtitle": meta["subtitle"],
            "model": mdl,
            "url": f"/api/skin/custom/{sid}.png",
            "builtin": False,
            "accent": "#94a3b8",
        }

    def fetch_mojang_skin(self, username: str) -> dict[str, Any]:
        uname = str(username or "").strip()
        if not SAFE_MC_NAME_RE.match(uname):
            raise ValueError("请输入合法的 MC 正版用户名（3–16 位字母/数字/下划线）")
        url = f"https://api.ashcon.app/mojang/v2/user/{uname}"
        req = urllib.request.Request(url, headers={"User-Agent": "mc-agy-companion/7.0"})
        skin_url = ""
        model = "slim"
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            tex = (data.get("textures") or {}).get("skin") or {}
            skin_url = str(tex.get("url") or "")
            if tex.get("slim") is False:
                model = "default"
        except Exception:
            skin_url = ""

        # Fallback: official Mojang UUID -> sessionserver profile
        if not skin_url:
            try:
                u_req = urllib.request.Request(
                    f"https://api.mojang.com/users/profiles/minecraft/{uname}",
                    headers={"User-Agent": "mc-agy-companion/7.0"},
                )
                with urllib.request.urlopen(u_req, timeout=10) as resp:
                    profile = json.loads(resp.read().decode("utf-8", errors="replace"))
                uuid_str = str(profile.get("id") or "")
                if not uuid_str:
                    raise ValueError("未找到该正版用户名")
                p_req = urllib.request.Request(
                    f"https://sessionserver.mojang.com/session/minecraft/profile/{uuid_str}",
                    headers={"User-Agent": "mc-agy-companion/7.0"},
                )
                with urllib.request.urlopen(p_req, timeout=10) as resp:
                    p_data = json.loads(resp.read().decode("utf-8", errors="replace"))
                for prop in p_data.get("properties") or []:
                    if prop.get("name") == "textures" and prop.get("value"):
                        tex_json = json.loads(base64.b64decode(prop["value"]).decode("utf-8"))
                        s_obj = (tex_json.get("textures") or {}).get("SKIN") or {}
                        skin_url = str(s_obj.get("url") or "")
                        meta_obj = s_obj.get("metadata") or {}
                        model = "slim" if meta_obj.get("model") == "slim" else "default"
                        break
            except ValueError:
                raise
            except Exception as e:
                raise ValueError(f"拉取正版皮肤失败（请检查网络或用户名）：{e}") from e

        if not skin_url or not skin_url.startswith("http"):
            raise ValueError("未能解析到皮肤纹理地址")
        img_req = urllib.request.Request(skin_url, headers={"User-Agent": "mc-agy-companion/7.0"})
        with urllib.request.urlopen(img_req, timeout=12) as resp:
            raw_png = resp.read(MAX_SKIN_BYTES + 1)
        sid = f"mc_{uname.lower()}"
        return self.save_uploaded_skin(sid, raw_png, model=model, subtitle=f"正版玩家 {uname}")

    def delete_custom_skin(self, skin_id: str) -> bool:
        raw = str(skin_id or "").strip()
        if raw.startswith("custom:"):
            raw = raw[7:]
        if not SAFE_ID_RE.match(raw):
            return False
        removed = False
        for fp in (self._png_path(raw), self._meta_path(raw)):
            try:
                resolved = fp.resolve()
                resolved.relative_to(self.custom_dir.resolve())
                if resolved.is_file():
                    resolved.unlink()
                    removed = True
            except Exception:
                continue
        return removed

    def is_valid_variant(self, variant: str) -> bool:
        v = str(variant or "").strip()
        if v in ("mint_3d", "sakura_3d", "starry_3d", "vanilla_2d"):
            return True
        if v.startswith("custom:"):
            sid = v[7:]
            return bool(SAFE_ID_RE.match(sid) and self._png_path(sid).is_file())
        return False
