"""Tail Minecraft latest.log for @ai chat triggers, advancements, deaths, and context."""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass
from pathlib import Path

CHAT_TRIGGER_RE = re.compile(
    r"\[CHAT\]\s*(?:<[^>]+>\s*|\[[^\]]+\]\s*)?@ai\b[\s:：,]*(.+)$",
    re.IGNORECASE,
)
SERVER_CHAT_TRIGGER_RE = re.compile(
    r"\[Server thread/INFO\]:\s*<[^>]+>\s*@ai\b[\s:：,]*(.+)$",
    re.IGNORECASE,
)
PLAYER_CHAT_CLIENT_RE = re.compile(
    r"\[CHAT\]\s*(?:\[[^\]]+\]\s*)?<([^>]+)>\s+(.+)$"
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
    "was slain by",
    "was shot by",
    "was blown up by",
    "fell from a high place",
    "hit the ground too hard",
    "tried to swim in lava",
    "burned to death",
    "drowned",
    "suffocated in a wall",
    "starved to death",
    "fell out of the world",
    "was killed by",
    "went up in flames",
    "experienced kinetic energy",
    "froze to death",
    "was squashed by",
    "被",
    "掉出了这个世界",
    "摔死了",
    "淹死了",
    "试图在熔岩中游泳",
    "活活烧死了",
    "窒息了",
    "饿死了",
    "冻死了",
    "感受到了动能",
    "从高处摔了下来",
    "刺穿了",
    "抹除了",
    "震死了",
    "毒死了",
    "凋零了",
    "劈死了",
    "坠落",
    "溺死",
    "燃烧",
)


@dataclass
class LogEvent:
    kind: str  # "chat" | "advancement" | "death" | "lan_opened" | "player_joined"
    text: str
    raw: str


class LogWatcher:
    def __init__(self, log_path: Path, chat_prefix: str = "", ignore_senders: set[str] | None = None) -> None:
        self.log_path = log_path
        self.chat_prefix = chat_prefix
        self._ignore_senders: set[str] = {s.strip().lower() for s in (ignore_senders or set()) if s and s.strip()}
        self._offset = 0
        self._recent: deque[str] = deque(maxlen=12)
        self._seen_recent: deque[str] = deque(maxlen=20)
        self.last_lan_port: int | None = None
        self.detected_player: str = ""
        self._scan_existing_hints()
        self.seek_to_end()

    def set_ignore_senders(self, names: set[str] | list[str]) -> None:
        self._ignore_senders = {str(n).strip().lower() for n in names if str(n).strip()}

    def _scan_existing_hints(self) -> None:
        """Read tail of existing latest.log to discover active LAN port and player name."""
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
                        self.last_lan_port = int(m.group(1))
                for r in PLAYER_LOGIN_RES:
                    m = r.search(line)
                    if m:
                        self.detected_player = m.group(1)
        except OSError:
            pass

    def seek_to_end(self) -> None:
        if self.log_path.exists():
            self._offset = self.log_path.stat().st_size
        else:
            self._offset = 0

    def recent_lines(self) -> list[str]:
        return list(self._recent)

    def poll(self) -> list[LogEvent]:
        if not self.log_path.exists():
            self._offset = 0
            return []
        try:
            size = self.log_path.stat().st_size
        except OSError:
            return []
        if size < self._offset:
            # Log rotated / restarted
            self._offset = 0
        if size == self._offset:
            return []

        events: list[LogEvent] = []
        try:
            with open(self.log_path, "rb") as f:
                f.seek(self._offset)
                chunk = f.read()
                self._offset = f.tell()
        except OSError:
            return []

        text = chunk.decode("utf-8", errors="replace")
        for line in text.splitlines():
            clean = line.strip()
            if not clean:
                continue
            if "[CHAT]" in clean or "logged in" in clean or "left the game" in clean or "Server thread/INFO" in clean:
                if "Can't keep up" not in clean and "Loaded" not in clean:
                    self._recent.append(clean[-180:])

            # Detect LAN open port (EN / ZH)
            for lr in LAN_PORT_RES:
                lm = lr.search(clean)
                if lm:
                    port_num = int(lm.group(1))
                    self.last_lan_port = port_num
                    events.append(LogEvent(kind="lan_opened", text=str(port_num), raw=clean))
                    break

            # Detect player login name
            for pr in PLAYER_LOGIN_RES:
                pm = pr.search(clean)
                if pm:
                    pname = pm.group(1)
                    if not self.detected_player:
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

            # Skip player-spoken chatter unless it's @ai
            msg = self._match_chat_trigger(clean)
            if msg:
                # Deduplicate if both Server thread and [CHAT] log the same line
                dedup_key = f"chat:{msg}"
                if dedup_key not in self._seen_recent:
                    self._seen_recent.append(dedup_key)
                    events.append(LogEvent(kind="chat", text=msg, raw=clean))
                continue

            if "[CHAT]" not in clean:
                continue

            # Ignore normal player chat lines (`[CHAT] <Name> ...`) for event detection
            after_chat = clean.split("[CHAT]", 1)[1].strip()
            if after_chat.startswith("<"):
                continue

            if any(k in after_chat for k in ADVANCEMENT_KEYWORDS):
                dedup_key = f"adv:{after_chat}"
                if dedup_key not in self._seen_recent:
                    self._seen_recent.append(dedup_key)
                    events.append(LogEvent(kind="advancement", text=after_chat, raw=clean))
                continue

            if any(p in after_chat for p in DEATH_PATTERNS):
                # Avoid false match on Chinese system notices that contain "被"
                if "被" in after_chat and not any(
                    w in after_chat
                    for w in (
                        "杀", "炸", "射", "挤", "压", "砸", "咬", "烧", "打", "撞", "吸", "戳",
                        "刺", "抹除", "震", "摔", "毒", "凋零", "雷", "落", "溺", "燃",
                    )
                ):
                    continue
                dedup_key = f"death:{after_chat}"
                if dedup_key not in self._seen_recent:
                    self._seen_recent.append(dedup_key)
                    events.append(LogEvent(kind="death", text=after_chat, raw=clean))

        return events

    def _match_chat_trigger(self, line: str) -> str | None:
        raw_prefix = (self.chat_prefix or "").strip()
        if not raw_prefix:
            # Empty prefix: every non-bot player chat message triggers the companion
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
            pat = re.compile(rf"(?:\[CHAT\]|\[Server thread/INFO\]:)\s*(?:<([^>]+)>\s*|\[[^\]]+\]\s*)?{prefix}\s*(.+)$", re.IGNORECASE)
            m = pat.search(line)
            if not m:
                return None
            sender = (m.group(1) or "").strip()
            if sender and sender.lower() in self._ignore_senders:
                return None
            return m.group(2).strip()
        for r in (CHAT_TRIGGER_RE, SERVER_CHAT_TRIGGER_RE):
            m = r.search(line)
            if m:
                return m.group(1).strip()
        return None
