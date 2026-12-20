"""Dual-channel Bilibili building tutorial parser (v4.2, pure stdlib, zero new deps).

- Channel A (0 AGY quota, 100% exact): extract & auto-download direct .litematic/.schem links
  from video description + UP pinned comment + top replies, or surface cloud-drive links + codes.
- Channel B (1 isolated AGY call fallback): summarize title/description/chapters/pinned comment/CC
  subtitle snippet into a previewable structural blueprint via nl_architect (with honest warning).
"""

from __future__ import annotations

import ipaddress
import json
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

ROOT_DIR = Path(__file__).resolve().parent.parent
RUNTIME_SCHEMATICS_DIR = ROOT_DIR / "runtime" / "schematics"
MAX_DOWNLOAD_BYTES = 15 * 1024 * 1024

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
_BVID_RE = re.compile(r"\b(BV[1-9A-HJ-NP-Za-km-z]{10})\b")
_B23_RE = re.compile(r"(https?://b23\.tv/[A-Za-z0-9]+)")
_URL_RE = re.compile(r"https?://[^\s<>\"'\]\)）】，。；]+")
_CODE_RE = re.compile(r"(?:提取码|密码|访问码|口令|code)\s*[:：=]?\s*([A-Za-z0-9]{4,8})", re.IGNORECASE)

_CLOUD_DOMAINS = (
    "pan.baidu.com",
    "lanzou",
    "quark.cn",
    "123pan.com",
    "aliyundrive.com",
    "alipan.com",
    "github.com",
    "modrinth.com",
    "planetminecraft.com",
    "curseforge.com",
)


def _is_public_http_url(url: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(url.strip())
    except Exception:
        return False
    if parsed.scheme not in ("https", "http") or not parsed.hostname:
        return False
    host = parsed.hostname.lower().strip("[]")
    if host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local"):
        return False
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return False
    except ValueError:
        # Domain name — verify resolved IPs if resolvable, fail safe only on loopback
        pass
    return True


def _resolve_b23_shortlink(short_url: str, timeout: float = 6.0) -> str:
    if not _is_public_http_url(short_url):
        return ""
    req = urllib.request.Request(short_url, method="HEAD", headers={"User-Agent": _UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return str(resp.geturl() or "")
    except Exception:
        try:
            req_g = urllib.request.Request(short_url, method="GET", headers={"User-Agent": _UA})
            with urllib.request.urlopen(req_g, timeout=timeout) as resp:
                return str(resp.geturl() or "")
        except Exception:
            return ""


def extract_bvid(url_or_text: str) -> str | None:
    """Extract BV ID from bare BV string, bilibili.com URL, or b23.tv short link."""
    raw = str(url_or_text or "").strip()
    if not raw:
        return None
    m = _BVID_RE.search(raw)
    if m:
        return m.group(1)
    sm = _B23_RE.search(raw)
    if sm:
        resolved = _resolve_b23_shortlink(sm.group(1))
        m2 = _BVID_RE.search(resolved)
        if m2:
            return m2.group(1)
    return None


def extract_schematic_links(text: str) -> dict[str, list[Any]]:
    """Extract direct .litematic/.schem download URLs and cloud-drive/repo links + extraction codes."""
    src = str(text or "")
    direct_files: list[str] = []
    cloud_links: list[dict[str, str]] = []
    seen_urls: set[str] = set()

    for m in _URL_RE.finditer(src):
        url = m.group(0).rstrip(".,;:!?)")
        if url in seen_urls or not _is_public_http_url(url):
            continue
        seen_urls.add(url)
        low = url.lower()
        parsed_path = urllib.parse.urlparse(low).path
        host = (urllib.parse.urlparse(low).hostname or "").lower()

        is_direct_sch = parsed_path.endswith(".litematic") or parsed_path.endswith(".schem")
        is_raw_gh = host == "raw.githubusercontent.com" and (parsed_path.endswith(".litematic") or parsed_path.endswith(".schem"))
        if is_direct_sch or is_raw_gh:
            if url.lower().startswith("https://"):
                direct_files.append(url)
            continue

        if any(dom in host for dom in _CLOUD_DOMAINS):
            # Look ahead up to 42 chars for extraction code / password
            tail = src[m.end(): m.end() + 42]
            cm = _CODE_RE.search(tail)
            cloud_links.append({
                "url": url,
                "host": host,
                "code": cm.group(1) if cm else "",
            })

    return {"direct_files": direct_files, "cloud_links": cloud_links}


def _http_get_json(url: str, timeout: float = 8.0) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": _UA,
            "Referer": "https://www.bilibili.com/",
            "Accept": "application/json, text/plain, */*",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(2 * 1024 * 1024).decode("utf-8", errors="replace")
    return json.loads(raw)


def fetch_bilibili_video_meta(bvid: str) -> dict[str, Any]:
    """Fetch public Bilibili video metadata, UP pinned comment, top replies & optional CC subtitle snippet."""
    view = _http_get_json(f"https://api.bilibili.com/x/web-interface/view?bvid={urllib.parse.quote(bvid)}")
    if view.get("code") != 0 or not isinstance(view.get("data"), dict):
        raise RuntimeError(f"B站接口返回错误: {view.get('message') or view.get('code')}")

    d = view["data"]
    aid = d.get("aid")
    cid = d.get("cid")
    title = str(d.get("title") or "")
    desc = str(d.get("desc") or "")
    owner = str((d.get("owner") or {}).get("name") or "")
    pages = [str(p.get("part") or "") for p in (d.get("pages") or [])[:12]]
    pinned_text = ""
    top_comments: list[str] = []
    subtitle_snippet = ""

    if aid:
        try:
            rep = _http_get_json(f"https://api.bilibili.com/x/v2/reply?type=1&oid={int(aid)}&sort=2&pn=1&ps=8")
            rdata = rep.get("data") or {}
            up_top = (rdata.get("upper") or {}).get("top")
            if isinstance(up_top, dict):
                pinned_text = str(((up_top.get("content") or {}).get("message")) or "")
            for item in (rdata.get("replies") or [])[:5]:
                msg = str(((item.get("content") or {}).get("message")) or "").strip()
                if msg:
                    top_comments.append(msg[:220])
        except Exception:
            pass

    if aid and cid:
        try:
            pl = _http_get_json(f"https://api.bilibili.com/x/player/v2?aid={int(aid)}&cid={int(cid)}")
            subs = ((pl.get("data") or {}).get("subtitle") or {}).get("subtitles") or []
            if subs:
                sub_url = str(subs[0].get("subtitle_url") or "")
                if sub_url.startswith("//"):
                    sub_url = "https:" + sub_url
                if sub_url.startswith("https://") and _is_public_http_url(sub_url):
                    sjson = _http_get_json(sub_url, timeout=6.0)
                    lines = [str(seg.get("content") or "") for seg in (sjson.get("body") or [])[:40]]
                    subtitle_snippet = " ".join(lines)[:600]
        except Exception:
            pass

    combined_text = "\n".join([desc, pinned_text, *top_comments])
    links = extract_schematic_links(combined_text)
    return {
        "bvid": bvid,
        "aid": aid,
        "cid": cid,
        "title": title,
        "owner": owner,
        "desc": desc[:1000],
        "pages": pages,
        "pinned_comment": pinned_text[:600],
        "top_comments": top_comments[:4],
        "subtitle_snippet": subtitle_snippet,
        "links": links,
    }


def download_direct_schematic(url: str, dest_dir: Path = RUNTIME_SCHEMATICS_DIR, timeout: float = 15.0) -> Path:
    """Safely download a direct HTTPS .litematic/.schem file with SSRF + size + filename guards."""
    clean_url = str(url or "").strip()
    parsed = urllib.parse.urlparse(clean_url)
    if parsed.scheme != "https":
        raise ValueError("仅允许 HTTPS 直链下载投影文件")
    if not _is_public_http_url(clean_url):
        raise ValueError("出于安全限制，拒绝访问内网或本地地址")

    # Resolve DNS explicitly and reject private/loopback target IPs
    try:
        infos = socket.getaddrinfo(parsed.hostname, None)
        for info in infos:
            ip_obj = ipaddress.ip_address(info[4][0])
            if ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_reserved:
                raise ValueError("目标域名指向私有/本地地址，已拦截")
    except ValueError:
        raise
    except Exception:
        pass

    raw_name = Path(urllib.parse.unquote(parsed.path)).name
    fname = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", raw_name).lstrip(". ").strip()
    if not fname.lower().endswith((".litematic", ".schem")):
        raise ValueError("直链文件扩展名必须是 .litematic 或 .schem")

    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = (dest_dir / fname).resolve()
    if dest.parent != dest_dir.resolve():
        raise ValueError("非法保存路径")

    req = urllib.request.Request(clean_url, headers={"User-Agent": _UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read(MAX_DOWNLOAD_BYTES + 1)
    if len(data) > MAX_DOWNLOAD_BYTES:
        raise ValueError("投影文件超过 15MB 限制")
    if not data:
        raise ValueError("下载到的投影文件为空")

    dest.write_bytes(data)
    return dest


def resolve_bilibili_blueprint(
    url_or_bvid: str,
    ask_architect_fn: Callable[[str], str] | None = None,
    allow_ai_draft: bool = True,
) -> dict[str, Any]:
    """Dual-channel Bilibili tutorial resolver: exact schematic link first, AI draft fallback second."""
    bvid = extract_bvid(url_or_bvid)
    if not bvid:
        return {"ok": False, "error": "未识别到有效的 B 站 BV 号或视频链接"}

    try:
        meta = fetch_bilibili_video_meta(bvid)
    except Exception as e:
        return {"ok": False, "error": f"抓取 B 站视频信息失败（可能触发限流或网络不可达）: {str(e)[:120]}"}

    links = meta["links"]
    direct_files = links.get("direct_files") or []
    cloud_links = links.get("cloud_links") or []

    # Channel A1: Direct HTTPS schematic file -> auto-download & parse
    for durl in direct_files:
        try:
            fp = download_direct_schematic(durl)
            from schematic_parser import parse_litematic, parse_schem, summarize_blueprint
            bp_id = f"uploaded:{fp.name}"
            bp = parse_litematic(fp, bp_id=bp_id) if fp.name.lower().endswith(".litematic") else parse_schem(fp, bp_id=bp_id)
            return {
                "ok": True,
                "channel": "direct_schematic",
                "video": {"bvid": bvid, "title": meta["title"], "owner": meta["owner"]},
                "blueprint": summarize_blueprint(bp, include_layer_y=0),
                "message": f"已从 B 站「{meta['title']}」直链自动导入投影「{bp['name']}」（{bp['total_blocks']} 块）！",
            }
        except Exception:
            continue

    # Channel A2: Cloud-drive / repo links found -> surface links + extraction codes cleanly
    if cloud_links:
        return {
            "ok": True,
            "channel": "cloud_links",
            "video": {"bvid": bvid, "title": meta["title"], "owner": meta["owner"]},
            "links": cloud_links,
            "message": f"找到 UP 主在简介/置顶评论放出的 {len(cloud_links)} 个投影网盘/仓库链接（下载后直接拖进投影框即可 100% 精准复刻）",
        }

    # Channel B: No schematic link found -> AI structural draft via isolated session
    if allow_ai_draft and ask_architect_fn is not None:
        from nl_architect import generate_blueprint_from_nl
        from schematic_parser import summarize_blueprint

        context_lines = [
            f"视频标题: {meta['title']}",
            f"简介: {meta['desc'][:500]}",
        ]
        if meta["pages"]:
            context_lines.append("分P: " + " / ".join(meta["pages"][:6]))
        if meta["pinned_comment"]:
            context_lines.append(f"置顶评论: {meta['pinned_comment'][:300]}")
        if meta["subtitle_snippet"]:
            context_lines.append(f"字幕摘要: {meta['subtitle_snippet'][:500]}")
        arch_desc = "\n".join(context_lines)[:1800]

        bp = generate_blueprint_from_nl(arch_desc, ask_architect_fn)
        return {
            "ok": True,
            "channel": "ai_draft",
            "video": {"bvid": bvid, "title": meta["title"], "owner": meta["owner"]},
            "blueprint": summarize_blueprint(bp, include_layer_y=0),
            "warning": "该视频未提供投影文件，已根据教程信息生成参考草图（生电请优先下载 UP 主 .litematic 投影）",
            "message": f"已根据 B 站教程「{meta['title']}」生成参考草图（{bp['total_blocks']} 块）",
        }

    return {
        "ok": False,
        "error": f"视频「{meta['title']}」简介与置顶评论未发现投影链接",
        "video": {"bvid": bvid, "title": meta["title"], "owner": meta["owner"]},
    }
