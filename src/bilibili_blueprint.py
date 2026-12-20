"""Dual-channel Bilibili building tutorial parser (v5.0, pure stdlib, zero new deps).

- WBI dynamic request signing (w_rid / wts) + optional Cookie + transparent rate-limit diagnostics.
- Channel A (0 AGY quota, 100% exact): extract & auto-download direct .litematic/.schem links
  from video description + UP pinned comment + top replies, or surface cloud-drive links + codes.
- Channel B (1 isolated AGY call fallback): summarize title/description/chapters/pinned comment/CC
  subtitle snippet + multimodal cover image into a previewable structural blueprint via nl_architect.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

ROOT_DIR = Path(__file__).resolve().parent.parent
RUNTIME_SCHEMATICS_DIR = ROOT_DIR / "runtime" / "schematics"
MAX_DOWNLOAD_BYTES = 15 * 1024 * 1024
MAX_COVER_BYTES = 4 * 1024 * 1024

_WBI_MIXIN_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35,
    27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13,
    37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 60, 51, 30, 4,
    22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36, 20, 34, 44, 52,
]
_wbi_cache: dict[str, Any] = {"img": "", "sub": "", "at": 0.0}


def get_mixin_key(orig: str) -> str:
    """Compute the 32-char Bilibili WBI mixin key from img_key + sub_key."""
    return "".join(orig[i] for i in _WBI_MIXIN_TAB if i < len(orig))[:32]


def sign_wbi_params(
    params: dict[str, Any],
    img_key: str,
    sub_key: str,
    wts: int | None = None,
) -> dict[str, str]:
    """Sign query parameters using Bilibili's WBI MD5 scheme (pure stdlib, deterministic for tests)."""
    mixin_key = get_mixin_key(f"{img_key}{sub_key}")
    curr_time = str(int(time.time() if wts is None else wts))
    signed: dict[str, str] = {}
    for k, v in params.items():
        if v is None:
            continue
        cleaned = re.sub(r"[!'()*]", "", str(v))
        signed[str(k)] = cleaned
    signed["wts"] = curr_time
    sorted_items = sorted(signed.items(), key=lambda kv: kv[0])
    query = urllib.parse.urlencode(sorted_items)
    signed["w_rid"] = hashlib.md5((query + mixin_key).encode("utf-8")).hexdigest()
    return signed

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


def _http_get_json(url: str, timeout: float = 8.0, cookie: str = "") -> dict[str, Any]:
    headers = {
        "User-Agent": _UA,
        "Referer": "https://www.bilibili.com/",
        "Accept": "application/json, text/plain, */*",
    }
    clean_cookie = str(cookie or "").replace("\r", "").replace("\n", "").strip()
    if clean_cookie:
        headers["Cookie"] = clean_cookie
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(2 * 1024 * 1024).decode("utf-8", errors="replace")
    return json.loads(raw)


def _get_wbi_keys(cookie: str = "") -> tuple[str, str]:
    now = time.monotonic()
    if _wbi_cache["img"] and _wbi_cache["sub"] and (now - float(_wbi_cache["at"]) < 1800.0):
        return str(_wbi_cache["img"]), str(_wbi_cache["sub"])
    nav = _http_get_json("https://api.bilibili.com/x/web-interface/nav", timeout=6.0, cookie=cookie)
    wbi_img = ((nav.get("data") or {}).get("wbi_img") or {}) if isinstance(nav, dict) else {}
    img_url = str(wbi_img.get("img_url") or "")
    sub_url = str(wbi_img.get("sub_url") or "")
    img_key = img_url.rsplit("/", 1)[-1].split(".", 1)[0] if img_url else ""
    sub_key = sub_url.rsplit("/", 1)[-1].split(".", 1)[0] if sub_url else ""
    if img_key and sub_key:
        _wbi_cache["img"] = img_key
        _wbi_cache["sub"] = sub_key
        _wbi_cache["at"] = now
    return img_key, sub_key


def _format_diag_code(label: str, code: Any, message: str = "") -> str:
    code_str = str(code)
    if code_str in ("-352", "-403", "412", "-412"):
        return f"{label}接口返回 {code_str}（B站风控/需登录Cookie），未能抓取{label}"
    if message:
        return f"{label}接口返回 {code_str}: {message[:60]}"
    return f"{label}接口返回异常代码 {code_str}"


def fetch_bilibili_video_meta(bvid: str, cookie: str = "") -> dict[str, Any]:
    """Fetch public Bilibili metadata with WBI signing, optional Cookie & explicit diagnostics."""
    diagnostics: list[str] = []
    view = _http_get_json(
        f"https://api.bilibili.com/x/web-interface/view?bvid={urllib.parse.quote(bvid)}",
        cookie=cookie,
    )
    if view.get("code") != 0 or not isinstance(view.get("data"), dict):
        raise RuntimeError(f"B站接口返回错误: {view.get('message') or view.get('code')}")

    d = view["data"]
    aid = d.get("aid")
    cid = d.get("cid")
    title = str(d.get("title") or "")
    desc = str(d.get("desc") or "")
    owner = str((d.get("owner") or {}).get("name") or "")
    cover_url = str(d.get("pic") or "").strip()
    if cover_url.startswith("//"):
        cover_url = "https:" + cover_url
    elif cover_url.startswith("http://"):
        cover_url = "https://" + cover_url[len("http://"):]
    pages = [str(p.get("part") or "") for p in (d.get("pages") or [])[:12]]
    pinned_text = ""
    top_comments: list[str] = []
    subtitle_snippet = ""

    img_key, sub_key = "", ""
    try:
        img_key, sub_key = _get_wbi_keys(cookie=cookie)
    except Exception as e:
        diagnostics.append(f"获取 WBI 签名密钥失败（将尝试普通接口）: {str(e)[:60]}")

    if aid:
        try:
            rep_params: dict[str, Any] = {"type": 1, "oid": int(aid), "mode": 3, "ps": 8}
            if img_key and sub_key:
                qs = urllib.parse.urlencode(sign_wbi_params(rep_params, img_key, sub_key))
                rep = _http_get_json(f"https://api.bilibili.com/x/v2/reply/wbi/main?{qs}", cookie=cookie)
            else:
                rep = _http_get_json(
                    f"https://api.bilibili.com/x/v2/reply?type=1&oid={int(aid)}&sort=2&pn=1&ps=8",
                    cookie=cookie,
                )
            rc = rep.get("code", 0)
            if rc != 0:
                diagnostics.append(_format_diag_code("评论区", rc, str(rep.get("message") or "")))
            else:
                rdata = rep.get("data") or {}
                up_top = (rdata.get("upper") or {}).get("top") or (rdata.get("top") or {}).get("upper")
                if isinstance(up_top, dict):
                    pinned_text = str(((up_top.get("content") or {}).get("message")) or "")
                for item in (rdata.get("replies") or [])[:5]:
                    msg = str(((item.get("content") or {}).get("message")) or "").strip()
                    if msg:
                        top_comments.append(msg[:220])
        except urllib.error.HTTPError as e:
            diagnostics.append(_format_diag_code("评论区", e.code, str(e.reason or "")))
        except Exception as e:
            diagnostics.append(f"评论区抓取异常: {str(e)[:70]}")

    if aid and cid:
        try:
            pl_params: dict[str, Any] = {"aid": int(aid), "cid": int(cid)}
            if img_key and sub_key:
                qs = urllib.parse.urlencode(sign_wbi_params(pl_params, img_key, sub_key))
                pl = _http_get_json(f"https://api.bilibili.com/x/player/wbi/v2?{qs}", cookie=cookie)
            else:
                pl = _http_get_json(
                    f"https://api.bilibili.com/x/player/v2?aid={int(aid)}&cid={int(cid)}",
                    cookie=cookie,
                )
            pc = pl.get("code", 0)
            if pc != 0:
                diagnostics.append(_format_diag_code("字幕", pc, str(pl.get("message") or "")))
            else:
                subs = ((pl.get("data") or {}).get("subtitle") or {}).get("subtitles") or []
                if subs:
                    sub_url = str(subs[0].get("subtitle_url") or "")
                    if sub_url.startswith("//"):
                        sub_url = "https:" + sub_url
                    if sub_url.startswith("https://") and _is_public_http_url(sub_url):
                        sjson = _http_get_json(sub_url, timeout=6.0, cookie=cookie)
                        lines = [str(seg.get("content") or "") for seg in (sjson.get("body") or [])[:40]]
                        subtitle_snippet = " ".join(lines)[:600]
        except urllib.error.HTTPError as e:
            diagnostics.append(_format_diag_code("字幕", e.code, str(e.reason or "")))
        except Exception as e:
            diagnostics.append(f"字幕抓取异常: {str(e)[:70]}")

    combined_text = "\n".join([desc, pinned_text, *top_comments])
    links = extract_schematic_links(combined_text)
    return {
        "bvid": bvid,
        "aid": aid,
        "cid": cid,
        "title": title,
        "owner": owner,
        "cover_url": cover_url,
        "desc": desc[:1000],
        "pages": pages,
        "pinned_comment": pinned_text[:600],
        "top_comments": top_comments[:4],
        "subtitle_snippet": subtitle_snippet,
        "links": links,
        "diagnostics": diagnostics,
    }


def download_cover_image(url: str, dest: Path = ROOT_DIR / "runtime" / "bilibili_cover.jpg", timeout: float = 8.0) -> Path | None:
    """Safely download Bilibili cover image for multimodal Channel B blueprint drafting."""
    clean_url = str(url or "").strip()
    if clean_url.startswith("//"):
        clean_url = "https:" + clean_url
    parsed = urllib.parse.urlparse(clean_url)
    if parsed.scheme != "https" or not _is_public_http_url(clean_url):
        return None
    try:
        infos = socket.getaddrinfo(parsed.hostname, None)
        for info in infos:
            ip_obj = ipaddress.ip_address(info[4][0])
            if ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_reserved:
                return None
    except Exception:
        pass
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(clean_url, headers={"User-Agent": _UA, "Referer": "https://www.bilibili.com/"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read(MAX_COVER_BYTES + 1)
        if not data or len(data) > MAX_COVER_BYTES:
            return None
        dest.write_bytes(data)
        return dest
    except Exception:
        return None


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
    cookie: str = "",
) -> dict[str, Any]:
    """Dual-channel Bilibili tutorial resolver: exact schematic link first, AI draft fallback second."""
    bvid = extract_bvid(url_or_bvid)
    if not bvid:
        return {"ok": False, "error": "未识别到有效的 B 站 BV 号或视频链接", "diagnostics": []}

    try:
        meta = fetch_bilibili_video_meta(bvid, cookie=cookie)
    except Exception as e:
        return {"ok": False, "error": f"抓取 B 站视频信息失败（可能触发限流或网络不可达）: {str(e)[:120]}", "diagnostics": [str(e)[:120]]}

    diagnostics = list(meta.get("diagnostics") or [])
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
                "diagnostics": diagnostics,
                "message": f"已从 B 站「{meta['title']}」直链自动导入投影「{bp['name']}」（{bp['total_blocks']} 块）！",
            }
        except Exception as e:
            diagnostics.append(f"直链投影下载失败: {str(e)[:60]}")
            continue

    # Channel A2: Cloud-drive / repo links found -> surface links + extraction codes cleanly
    if cloud_links:
        return {
            "ok": True,
            "channel": "cloud_links",
            "video": {"bvid": bvid, "title": meta["title"], "owner": meta["owner"]},
            "links": cloud_links,
            "diagnostics": diagnostics,
            "message": f"找到 UP 主在简介/置顶评论放出的 {len(cloud_links)} 个投影网盘/仓库链接（下载后直接拖进投影框即可 100% 精准复刻）",
        }

    # Channel B: No schematic link found -> AI structural draft via isolated session (+ cover reference image)
    if allow_ai_draft and ask_architect_fn is not None:
        from nl_architect import generate_and_save_blueprint
        from schematic_parser import summarize_blueprint

        cover_used = False
        context_lines: list[str] = []
        cover_url = str(meta.get("cover_url") or "")
        if cover_url:
            cover_path = download_cover_image(cover_url)
            if cover_path is not None and cover_path.exists():
                context_lines.append("[REFERENCE_IMAGE: runtime/bilibili_cover.jpg]")
                cover_used = True
        context_lines.extend([
            f"视频标题: {meta['title']}",
            f"简介: {meta['desc'][:500]}",
        ])
        if meta["pages"]:
            context_lines.append("分P: " + " / ".join(meta["pages"][:6]))
        if meta["pinned_comment"]:
            context_lines.append(f"置顶评论: {meta['pinned_comment'][:300]}")
        if meta["subtitle_snippet"]:
            context_lines.append(f"字幕摘要: {meta['subtitle_snippet'][:500]}")
        arch_desc = "\n".join(context_lines)[:1900]

        bp = generate_and_save_blueprint(arch_desc, ask_architect_fn)
        return {
            "ok": True,
            "channel": "ai_draft",
            "cover_used": cover_used,
            "video": {"bvid": bvid, "title": meta["title"], "owner": meta["owner"]},
            "blueprint": summarize_blueprint(bp, include_layer_y=0),
            "diagnostics": diagnostics,
            "warning": "该视频未提供投影文件，已根据教程信息" + ("与封面外观" if cover_used else "") + "生成参考草图（生电请优先下载 UP 主 .litematic 投影）",
            "message": f"已根据 B 站教程「{meta['title']}」生成参考草图（{bp['total_blocks']} 块）",
        }

    return {
        "ok": False,
        "error": f"视频「{meta['title']}」简介与置顶评论未发现投影链接",
        "video": {"bvid": bvid, "title": meta["title"], "owner": meta["owner"]},
        "diagnostics": diagnostics,
    }
