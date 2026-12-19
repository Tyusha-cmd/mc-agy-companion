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
    kind: str  # "chat" | "advancement" | "death"
    text: str
    raw: str


class LogWatcher:
    def __init__(self, log_path: Path, chat_prefix: str = "") -> None:
        self.log_path = log_path
        self.chat_prefix = chat_prefix
        self._offset = 0
        self._recent: deque[str] = deque(maxlen=12)
        self._seen_recent: deque[str] = deque(maxlen=20)
        self.seek_to_end()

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
            # Empty prefix: every player chat message triggers the companion
            for r in (PLAYER_CHAT_CLIENT_RE, PLAYER_CHAT_SERVER_RE):
                m = r.search(line)
                if m:
                    msg = m.group(2).strip()
                    if not msg or msg.startswith("/"):
                        return None
                    return msg
            return None
        prefix = re.escape(raw_prefix)
        if raw_prefix.lower() != "@ai":
            pat = re.compile(rf"(?:\[CHAT\]|\[Server thread/INFO\]:)\s*(?:<[^>]+>\s*|\[[^\]]+\]\s*)?{prefix}\s*(.+)$", re.IGNORECASE)
            m = pat.search(line)
            return m.group(1).strip() if m else None
        for r in (CHAT_TRIGGER_RE, SERVER_CHAT_TRIGGER_RE):
            m = r.search(line)
            if m:
                return m.group(1).strip()
        return None
