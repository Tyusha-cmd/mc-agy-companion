"""Tail Minecraft latest.log for @ai chat triggers, advancements, deaths, LAN ports & player joins."""

from __future__ import annotations

import codecs
import re
from collections import deque
from dataclasses import dataclass
from pathlib import Path

CHAT_TRIGGER_RE = re.compile(
    r"\[CHAT\]\s*(?:\[[^\]]+\]\s*)*(?:<([^>]+)>\s*|\[([^:\]]+)[:\]]\s*)?@ai\b[\s:：,]*(.+)$",
    re.IGNORECASE,
)
SERVER_CHAT_TRIGGER_RE = re.compile(
    r"\[Server thread/INFO\]:\s*<([^>]+)>\s*@ai\b[\s:：,]*(.+)$",
    re.IGNORECASE,
)
PLAYER_CHAT_CLIENT_RE = re.compile(
    r"\[CHAT\]\s*(?:\[[^\]]+\]\s*)*<([^>]+)>\s+(.+)$"
)
PLAYER_CHAT_SERVER_RE = re.compile(
    r"\[Server thread/INFO\]:\s*<([^>]+)>\s+(.+)$"
)
LAN_PORT_RES = (
    re.compile(r"Local game hosted on port\s+(\d+)", re.IGNORECASE),
    re.compile(r"本地游戏已在端口\s*(\d+)\s*上开启"),
    re.compile(r"Started serving on\s+(\d+)", re.IGNORECASE),
    re.compile(r"已在端口\s*(\d+)\s*上开始提供服务"),
)
PLAYER_LOGIN_RES = (
    re.compile(r"\[Server thread/INFO\]:\s*([A-Za-z0-9_]{2,16})\[/[^\]]+\]\s*logged in"),
    re.compile(r"\[Server thread/INFO\]:\s*([A-Za-z0-9_]{2,16})\s+joined the game"),
    re.compile(r"\[CHAT\]\s*([A-Za-z0-9_]{2,16})\s*(?:加入了游戏|joined the game)"),
)

ADVANCEMENT_KEYWORDS = (
    "has made the advancement",
    "has reached the goal",
    "has completed the challenge",
    "取得了进度",
    "达成了目标",
    "完成了挑战",
)

DEATH_PATTERNS = (
    "was slain by", "was shot by", "was blown up by", "fell from a high place",
    "hit the ground too hard", "tried to swim in lava", "burned to death", "drowned",
    "suffocated in a wall", "starved to death", "fell out of the world", "was killed by",
    "went up in flames", "experienced kinetic energy", "froze to death", "was squashed by",
    "被", "掉出了这个世界", "摔死了", "淹死了", "试图在熔岩中游泳", "活活烧死了",
    "窒息了", "饿死了", "冻死了", "感受到了动能", "从高处摔了下来", "刺穿了",
    "抹除了", "震死了", "毒死了", "凋零了", "劈死了", "坠落", "溺死", "燃烧",
)


@dataclass
class LogEvent:
    kind: str  # "chat" | "advancement" | "death" | "lan_opened" | "player_joined"
    text: str
    raw: str


def _parse_valid_port(raw: str) -> int | None:
    try:
        p = int(raw)
        return p if 1 <= p <= 65535 else None
    except Exception:
        return None


def _strip_chat_tags(after_chat: str) -> str:
    """Strip leading chat tags like `[Not Secure]` or `[System]` before checking `<Player>`."""
    s = after_chat.strip()
    while s.startswith("["):
        end = s.find("]")
        if end < 0:
            break
        s = s[end + 1 :].strip()
    return s


class LogWatcher:
    def __init__(self, log_path: Path, chat_prefix: str = "", ignore_senders: set[str] | None = None) -> None:
        self.log_path = log_path
        self.chat_prefix = chat_prefix
        self._ignore_senders: set[str] = {s.strip().lower() for s in (ignore_senders or set()) if s and s.strip()}
        self._offset = 0
        self._last_ino: int | None = None
        self._last_ctime_ns: int | None = None
        self._pending_bytes = b""
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._recent: deque[str] = deque(maxlen=12)
        self._seen_recent: deque[str] = deque(maxlen=20)
        self.last_lan_port: int | None = None
        self.detected_player: str = ""
        self._scan_existing_hints()
        self.seek_to_end()

    def set_ignore_senders(self, names: set[str] | list[str]) -> None:
        self._ignore_senders = {str(n).strip().lower() for n in names if str(n).strip()}

    def _scan_existing_hints(self) -> None:
        if not self.log_path.exists():
            return
        try:
            size = self.log_path.stat().st_size
            with open(self.log_path, "rb") as f:
                if size > 65536:
                    f.seek(size - 65536)
                tail = f.read().decode("utf-8", errors="replace")
            for line in tail.splitlines():
                for r in LAN_PORT_RES:
                    m = r.search(line)
                    if m:
                        port_num = _parse_valid_port(m.group(1))
                        if port_num is not None:
                            self.last_lan_port = port_num
                for r in PLAYER_LOGIN_RES:
                    m = r.search(line)
                    if m:
                        pname = m.group(1)
                        if pname.lower() not in self._ignore_senders:
                            self.detected_player = pname
        except OSError:
            pass

    def seek_to_end(self) -> None:
        if self.log_path.exists():
            st = self.log_path.stat()
            self._offset = st.st_size
            self._last_ino = getattr(st, "st_ino", None)
            self._last_ctime_ns = getattr(st, "st_ctime_ns", None)
        else:
            self._offset = 0
            self._last_ino = None
            self._last_ctime_ns = None
        self._pending_bytes = b""
        self._decoder.reset()

    def recent_lines(self) -> list[str]:
        return list(self._recent)

    def poll(self) -> list[LogEvent]:
        if not self.log_path.exists():
            self._offset = 0
            self._last_ino = None
            self._last_ctime_ns = None
            self._pending_bytes = b""
            self._decoder.reset()
            return []
        try:
            st = self.log_path.stat()
            size = st.st_size
            ino = getattr(st, "st_ino", None)
            ctime_ns = getattr(st, "st_ctime_ns", None)
        except OSError:
            return []

        # Detect log rotation / replacement even when new file grows past old offset quickly
        rotated = (
            size < self._offset
            or (self._last_ino is not None and ino is not None and ino != self._last_ino)
            or (self._last_ctime_ns is not None and ctime_ns is not None and ctime_ns != self._last_ctime_ns)
        )
        if rotated:
            self._offset = 0
            self._pending_bytes = b""
            self._decoder.reset()
        self._last_ino = ino
        self._last_ctime_ns = ctime_ns

        if size == self._offset:
            return []

        try:
            with open(self.log_path, "rb") as f:
                f.seek(self._offset)
                chunk = f.read()
                self._offset = f.tell()
        except OSError:
            return []

        # Buffer incomplete trailing bytes/lines so split UTF-8 Chinese characters never corrupt!
        raw_buf = self._pending_bytes + chunk
        last_nl = raw_buf.rfind(b"\n")
        if last_nl < 0:
            # Wait for line terminator (unless buffer gets huge, safety valve 64KB)
            if len(raw_buf) < 65536:
                self._pending_bytes = raw_buf
                return []
            complete_bytes = raw_buf
            self._pending_bytes = b""
        else:
            complete_bytes = raw_buf[: last_nl + 1]
            self._pending_bytes = raw_buf[last_nl + 1 :]

        text = self._decoder.decode(complete_bytes, final=False)
        events: list[LogEvent] = []
        for line in text.splitlines():
            clean = line.strip()
            if not clean:
                continue
            if "[CHAT]" in clean or "logged in" in clean or "left the game" in clean or "Server thread/INFO" in clean:
                if "Can't keep up" not in clean and "Loaded" not in clean:
                    self._recent.append(clean[-180:])

            # Detect LAN open port (EN / ZH) with strict 1..65535 check
            for lr in LAN_PORT_RES:
                lm = lr.search(clean)
                if lm:
                    port_num = _parse_valid_port(lm.group(1))
                    if port_num is not None:
                        self.last_lan_port = port_num
                        events.append(LogEvent(kind="lan_opened", text=str(port_num), raw=clean))
                    break

            # Detect player login name (case-insensitive ignore bot name)
            for pr in PLAYER_LOGIN_RES:
                pm = pr.search(clean)
                if pm:
                    pname = pm.group(1)
                    if pname.lower() not in self._ignore_senders and not self.detected_player:
                        self.detected_player = pname
                    events.append(LogEvent(kind="player_joined", text=pname, raw=clean))
                    break

            # Ignore command feedback echoes from bot itself (`[BotName: Set the block ...]`)
            if "[CHAT]" in clean and self._ignore_senders:
                after_c = clean.split("[CHAT]", 1)[1].strip()
                if after_c.startswith("["):
                    sender_tag = after_c[1:].split(":", 1)[0].split("]", 1)[0].strip().lower()
                    if sender_tag in self._ignore_senders:
                        continue

            msg = self._match_chat_trigger(clean)
            if msg:
                dedup_key = f"chat:{msg}"
                if dedup_key not in self._seen_recent:
                    self._seen_recent.append(dedup_key)
                    events.append(LogEvent(kind="chat", text=msg, raw=clean))
                continue

            if "[CHAT]" not in clean:
                continue

            # Strip `[Not Secure]` / tag prefixes before ignoring normal player chat `<Name> ...`
            after_chat = clean.split("[CHAT]", 1)[1].strip()
            stripped_chat = _strip_chat_tags(after_chat)
            if stripped_chat.startswith("<"):
                continue

            if any(k in stripped_chat for k in ADVANCEMENT_KEYWORDS):
                dedup_key = f"adv:{stripped_chat}"
                if dedup_key not in self._seen_recent:
                    self._seen_recent.append(dedup_key)
                    events.append(LogEvent(kind="advancement", text=stripped_chat, raw=clean))
                continue

            if any(p in stripped_chat for p in DEATH_PATTERNS):
                if "被" in stripped_chat and not any(
                    w in stripped_chat
                    for w in (
                        "杀", "炸", "射", "挤", "压", "砸", "咬", "烧", "打", "撞", "吸", "戳",
                        "刺", "抹除", "震", "摔", "毒", "凋零", "雷", "落", "溺", "燃",
                    )
                ):
                    continue
                dedup_key = f"death:{stripped_chat}"
                if dedup_key not in self._seen_recent:
                    self._seen_recent.append(dedup_key)
                    events.append(LogEvent(kind="death", text=stripped_chat, raw=clean))

        return events

    def _match_chat_trigger(self, line: str) -> str | None:
        raw_prefix = (self.chat_prefix or "").strip()
        if not raw_prefix:
            for r in (PLAYER_CHAT_CLIENT_RE, PLAYER_CHAT_SERVER_RE):
                m = r.search(line)
                if m:
                    sender = m.group(1).strip()
                    msg = m.group(2).strip()
                    if sender.lower() in self._ignore_senders:
                        return None
                    if not self.detected_player and sender:
                        self.detected_player = sender
                    if not msg or msg.startswith("/"):
                        return None
                    return msg
            return None

        prefix = re.escape(raw_prefix)
        if raw_prefix.lower() != "@ai":
            pat = re.compile(
                rf"(?:\[CHAT\]|\[Server thread/INFO\]:)\s*(?:\[[^\]]+\]\s*)*(?:<([^>]+)>\s*|\[([^:\]]+)[:\]]\s*)?{prefix}\s*(.+)$",
                re.IGNORECASE,
            )
            m = pat.search(line)
            if not m:
                return None
            sender = (m.group(1) or m.group(2) or "").strip()
            if sender and sender.lower() in self._ignore_senders:
                return None
            return m.group(3).strip()

        for r in (CHAT_TRIGGER_RE, SERVER_CHAT_TRIGGER_RE):
            m = r.search(line)
            if m:
                if r is SERVER_CHAT_TRIGGER_RE:
                    sender = (m.group(1) or "").strip()
                    msg = m.group(2).strip()
                else:
                    sender = (m.group(1) or m.group(2) or "").strip()
                    msg = m.group(3).strip()
                if sender and sender.lower() in self._ignore_senders:
                    return None
                return msg
        return None
