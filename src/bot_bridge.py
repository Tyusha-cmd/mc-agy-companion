"""Python manager for ViaProxy 26.2 bridge + Mineflayer companion bot HTTP API (v4.0)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from config import CompanionConfig
from viaproxy_mgr import ViaProxyManager, wait_for_tcp

ROOT_DIR = Path(__file__).resolve().parent.parent
BOT_DIR = ROOT_DIR / "bot"
BOT_ENTRY = BOT_DIR / "src" / "index.js"
BUILD_CHECKPOINT_PATH = ROOT_DIR / "runtime" / "build_job.json"
_CHECKPOINT_LOCK = threading.Lock()


# 0ms fast-command router for short direct voice/chat orders (skips LLM latency & quota!)
FAST_BOT_PATTERNS: list[tuple[re.Pattern[str], dict[str, Any], str]] = [
    (re.compile(r"^(?:停下|别动|原地停下|站住|等一下|停止)$"), {"action": "stop"}, "好嘞，我原地停住啦！"),
    (re.compile(r"^(?:跟我来|跟着我|跟上|陪我走|走吧)$"), {"action": "follow"}, "好耶，我跟着你！"),
    (re.compile(r"^(?:过来|跑过来|到我这来|来我身边)$"), {"action": "come"}, "这就跑过来～"),
    (re.compile(r"^(?:传过来|传到身边|tp过来|瞬移过来)$", re.IGNORECASE), {"action": "tp"}, "咻！我传送过来啦！"),
    (re.compile(r"^(?:开护卫|开启护卫|保护我|打怪模式)$"), {"action": "guard", "enabled": True}, "护卫模式已开，怪交给我！"),
    (re.compile(r"^(?:关护卫|关闭护卫|别打了|停止护卫)$"), {"action": "guard", "enabled": False}, "好，我先把护卫收起来～"),
    (re.compile(r"^(?:插火把|放火把|点个火把|太黑了插火把)$"), {"action": "torch"}, "我插支火把亮亮！"),
    (re.compile(r"^(?:去睡觉|睡觉吧|晚安睡觉)$"), {"action": "sleep"}, "我去找床睡觉啦，晚安～"),
    (re.compile(r"^(?:去钓鱼|钓鱼吧)$"), {"action": "fish", "count": 2}, "我这就去水边甩竿～"),
    (re.compile(r"^(?:存箱子|存共享箱|东西放箱子)$"), {"action": "chest"}, "我去把多余材料放箱子里！"),
    (re.compile(r"^(?:设家|记住这里|这里设家|把这设为基地)$"), {"action": "set_home"}, "记下啦，这里就是咱们的基地！"),
    (re.compile(r"^(?:回家|回基地|回老家)$"), {"action": "go_home"}, "收到，我这就回基地～"),
    (re.compile(r"^(?:扫箱子|扫描箱子|查箱子|整理箱子索引)$"), {"action": "scan_chests", "maxDist": 16}, "我这就去扫一圈附近箱子库存！"),
    (re.compile(r"^(?:穿装备|换装备|自动穿甲|穿最好的甲)$"), {"action": "equip_best"}, "好嘞，我换上最好的装备和盾牌！"),
    (re.compile(r"^(?:收菜|收割庄稼|收麦子|收农作物)$"), {"action": "farm", "count": 16}, "我去收成熟的庄稼顺便补种～"),
    (re.compile(r"^(?:切森语|森语模式|切换森语|开森语)$"), {"action": "set_voice_sfx", "mode": "animalese"}, "哔哔嘟嘟～已切到森语气泡音效！"),
    (re.compile(r"^(?:招手|挥挥手|打招呼)$"), {"action": "emote", "target": "wave"}, "嗨嗨！"),
    (re.compile(r"^(?:卖萌|比心|开心一下|笑一个)$"), {"action": "emote", "target": "happy"}, "嘿嘿，超开心～"),
    (re.compile(r"^(?:害羞|脸红)$"), {"action": "emote", "target": "shy"}, "呜，别老夸我啦……"),
    (re.compile(r"^(?:抱抱|求抱抱)$"), {"action": "emote", "target": "hug"}, "抱抱！"),
    (re.compile(r"^(?:摸摸|摸摸头)$"), {"action": "emote", "target": "pet"}, "蹭蹭～"),
    (re.compile(r"^(?:气鼓鼓|生气)$"), {"action": "emote", "target": "angry"}, "哼！气鼓鼓！"),
    (re.compile(r"^(?:暂停建造|先别建了|停工)$"), {"action": "build_pause"}, "好，建造先暂停保存进度啦！"),
    (re.compile(r"^(?:继续建造|接着建|继续施工)$"), {"action": "build_resume"}, "收到，继续施工！"),
    (re.compile(r"^(?:取消建造|不建了)$"), {"action": "build_cancel"}, "已取消当前建造任务。"),
    # v4.2: 0ms PvE combat fast commands
    (re.compile(r"^(?:清怪|清理怪物|周围清怪|帮忙清怪|帮我打怪)$"), {"action": "clear_mobs", "range": 18}, "战神模式启动！周围怪物交给我！"),
    (re.compile(r"^(?:切弓|远程打|用弓箭|远程模式|切远程)$"), {"action": "combat_style", "target": "ranged"}, "好嘞，切换到远程弹道弓箭优先！"),
    (re.compile(r"^(?:近战|贴脸打|近战模式|切近战)$"), {"action": "combat_style", "target": "melee"}, "收到，切换到纯近战跳劈！"),
    (re.compile(r"^(?:自动战斗|战神模式|全能战斗)$"), {"action": "combat_style", "target": "auto"}, "已切回全能战神分怪专精策略！"),
    (re.compile(r"^(?:撤退|快跑|别打了快跑|拉扯)$"), {"action": "retreat"}, "收到，立刻脱离战斗往你这边撤！"),
    # v5.0: Scene presets & villager trading 0ms fast commands
    (re.compile(r"^(?:切换开黑模式|日常开黑|开黑模式)$"), {"action": "apply_preset", "preset": "co_op"}, "已切换到「日常开黑」预设！"),
    (re.compile(r"^(?:切换省额模式|极致省额|省额模式|省流模式)$"), {"action": "apply_preset", "preset": "quota_eco"}, "已切换到「极致省额」预设（不看屏 + 持久轻量副脑）！"),
    (re.compile(r"^(?:切换生电模式|生电建造|建筑模式)$"), {"action": "apply_preset", "preset": "architect"}, "已切换到「生电建造」预设！"),
    (re.compile(r"^(?:切换矿洞模式|矿洞探险|探险模式)$"), {"action": "apply_preset", "preset": "cave_miner"}, "已切换到「矿洞探险」预设！"),
    (re.compile(r"^(?:查村民交易|扫描村民|看看村民卖什么|查村民)$"), {"action": "scan_villagers"}, "我这就去附近扫一圈村民交易单！"),
    (re.compile(r"^(?:找经验修补|找修补书|找经验修补书)$"), {"action": "scan_villagers", "query": "mending"}, "我去附近村民里找找有没有经验修补～"),
    # v6.0: Storage sort, animal breeding, corpse run, alchemy & elytra
    (re.compile(r"^(?:分类理箱|整理箱子|自动理箱|归类箱子)$"), {"action": "sort_chests", "maxDist": 16}, "收到！我去把东西按矿石/木头/红石/农产分类归入箱子！"),
    (re.compile(r"^(?:喂动物|繁殖动物|喂养动物|喂牛羊)$"), {"action": "breed_animals", "maxDist": 18}, "我这就拿着口粮去喂附近的小动物～"),
    (re.compile(r"^(?:种田喂动物|打理农场|农场一条龙)$"), {"action": "farm_and_breed"}, "好嘞，收菜补种加喂动物一条龙！"),
    (re.compile(r"^(?:去捡包|跑尸|捡装备|捡掉落物|回去捡东西)$"), {"action": "recover_items"}, "收到！我往上次死亡坐标冲去捡装备！"),
    (re.compile(r"^(?:去附魔|帮我附魔|自动附魔)$"), {"action": "enchant_item", "tier": 2}, "我去附近附魔台看看能不能附个好词条～"),
    (re.compile(r"^(?:去酿药|酿火抗|酿药水|自动酿药)$"), {"action": "brew_potion", "potion": "fire_resistance"}, "我去酿造台看看材料够不够酿火抗药水！"),
    (re.compile(r"^(?:开鞘翅跟飞|鞘翅跟飞|飞过来|滑翔过来)$"), {"action": "elytra_follow"}, "检查鞘翅和天空，准备起飞跟上你！"),
]

_CRAFT_RE = re.compile(r"^(?:合成|做个|做一个|帮我做)\s*([^\s，。！？!?,]{1,12})$")
_SMELT_RE = re.compile(r"^(?:烧|熔炼|烤)\s*(\d{1,2})?\s*(?:个|块)?\s*([^\s，。！？!?,]{1,10})$")
_LUMBER_RE = re.compile(
    r"^(?:自动)?(?:帮我)?(?:去(?:森林|树林|林子))?(?:砍|伐)(?:点|几棵|几根)?\s*(\d{1,2})?\s*(?:棵|颗|株)?\s*(橡木|橡树|白桦|桦木|云杉|丛林|金合欢|深色橡木|黑橡木|樱花木|樱花|苍白橡木|红树)?\s*(?:树|木头|木)?(?:顺便|并|再)?(?:自动)?(?:捡树苗|拿树苗|收树苗)?(?:补种|种树|栽树)?$"
)
_ZH_WOOD_FAST: dict[str, str] = {
    "橡木": "oak",
    "橡树": "oak",
    "白桦": "birch",
    "桦木": "birch",
    "云杉": "spruce",
    "丛林": "jungle",
    "金合欢": "acacia",
    "深色橡木": "dark_oak",
    "黑橡木": "dark_oak",
    "樱花": "cherry",
    "樱花木": "cherry",
    "苍白橡木": "pale_oak",
    "红树": "mangrove",
}
_ZH_ITEM_FAST: dict[str, str] = {
    "火把": "torch",
    "盾牌": "shield",
    "铁镐": "iron_pickaxe",
    "铁斧": "iron_axe",
    "铁剑": "iron_sword",
    "铁桶": "bucket",
    "桶": "bucket",
    "铁锭": "iron_ingot",
    "铁": "iron_ingot",
    "铁矿": "iron_ingot",
    "金锭": "gold_ingot",
    "金": "gold_ingot",
    "金矿": "gold_ingot",
    "铜锭": "copper_ingot",
    "玻璃": "glass",
    "工作台": "crafting_table",
    "熔炉": "furnace",
    "箱子": "chest",
    "木棍": "stick",
    "收纳袋": "bundle",
    "牛肉": "cooked_beef",
    "猪排": "cooked_porkchop",
    "土豆": "baked_potato",
}


def match_fast_bot_command(text: str) -> tuple[dict[str, Any], str] | None:
    """Match crisp direct commands so they execute in 0ms without burning LLM quota."""
    clean = re.sub(r"[，。！？!?,.\s]+$", "", (text or "").strip())
    if not clean or len(clean) > 22:
        return None
    for pat, action, ack in FAST_BOT_PATTERNS:
        if pat.match(clean):
            return dict(action), ack

    lm = _LUMBER_RE.match(clean)
    if lm and any(k in clean for k in ("砍树", "伐树", "树", "森林", "树林", "种树", "树苗")):
        cnt = max(1, min(12, int(lm.group(1) or 4)))
        raw_wood = (lm.group(2) or "").strip()
        wood_id = _ZH_WOOD_FAST.get(raw_wood, "")
        label = raw_wood if raw_wood else ""
        return (
            {"action": "lumber", "count": cnt, "target": wood_id, "seek_forest": True},
            f"好嘞，我去森林连砍 {cnt} 棵{label}树（高树会自己爬/螺旋砍），砍完再回头捡树苗补种！",
        )

    cm = _CRAFT_RE.match(clean)
    if cm:
        raw_item = cm.group(1).strip()
        iid = _ZH_ITEM_FAST.get(raw_item, raw_item.lower())
        if re.match(r"^[a-z0-9_]+$", iid):
            return {"action": "recursive_craft", "target": iid, "count": 1}, f"好嘞，我去看看能不能合成 {raw_item}！"

    sm = _SMELT_RE.match(clean)
    if sm:
        cnt = max(1, min(32, int(sm.group(1) or 4)))
        raw_item = sm.group(2).strip()
        iid = _ZH_ITEM_FAST.get(raw_item, raw_item.lower())
        if re.match(r"^[a-z0-9_]+$", iid):
            return {"action": "smelt", "target": iid, "count": cnt}, f"收到，我去烧 {cnt} 个 {raw_item}！"
    return None


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False)
    fd, tmp_name = tempfile.mkstemp(prefix=".bp_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


class BotBridge:
    def __init__(self, logger: Callable[[str], None] | None = None) -> None:
        self._log = logger or (lambda _m: None)
        self._lock = threading.RLock()
        self._connect_lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self.viaproxy = ViaProxyManager(logger=self._log)
        self.api_port: int = 8781
        self._last_event_id: int = 0
        self._cached_state: dict[str, Any] = {"connected": False}
        self._last_state_fetch: float = 0.0
        self._last_prompt_state: dict[str, Any] = {}
        self.delta_chars_saved: int = 0
        self.last_error: str = ""
        self.starting: bool = False

    def reset_prompt_state(self) -> None:
        with self._lock:
            self._last_prompt_state = {}

    @staticmethod
    def env_status() -> dict[str, object]:
        node = shutil.which("node") or shutil.which("node.exe") or ""
        modules_ok = (BOT_DIR / "node_modules" / "mineflayer").exists()
        return {
            "node_path": node,
            "deps_installed": modules_ok,
            "viaproxy": ViaProxyManager.status(),
            "ready": bool(node and modules_ok),
        }

    def is_process_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def is_connected(self) -> bool:
        st = self.get_state(max_age_sec=1.0)
        return bool(st.get("connected"))

    def _http_json(self, method: str, path: str, payload: dict[str, Any] | None = None, timeout: float = 2.0) -> tuple[int, dict[str, Any]]:
        with self._lock:
            port = self.api_port
        url = f"http://127.0.0.1:{port}{path}"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return resp.status, json.loads(raw)
        except urllib.error.HTTPError as e:
            try:
                raw = e.read().decode("utf-8", errors="replace")
                return e.code, json.loads(raw)
            except Exception:
                return e.code, {"ok": False, "error": str(e)}
        except Exception as e:
            return 0, {"ok": False, "error": str(e)}

    def connect(self, cfg: CompanionConfig, detected_player: str = "") -> tuple[bool, str]:
        if not self._connect_lock.acquire(blocking=False):
            return False, "正在连接中，请稍候不要重复点击"
        try:
            with self._lock:
                self.starting = True
                self.last_error = ""
                self.api_port = int(cfg.bot_api_port or 8781)

            node = shutil.which("node") or shutil.which("node.exe")
            if not node:
                self.last_error = "未检测到 Node.js（需要 Node 18+）"
                return False, self.last_error
            if not (BOT_DIR / "node_modules" / "mineflayer").exists():
                self.last_error = "bot 依赖尚未安装，请在 bot 目录运行 npm install"
                return False, self.last_error

            self.disconnect()

            connect_host = str(cfg.bot_host or "127.0.0.1").strip()
            connect_port = int(cfg.bot_port or 25565)
            mc_proto_ver = "26.1"

            if cfg.bot_bridge_mode == "viaproxy":
                ok, vp_msg = self.viaproxy.start(
                    backend_host=connect_host,
                    backend_port=connect_port,
                    bind_port=int(cfg.bot_bridge_port or 25566),
                    backend_version=str(cfg.bot_target_version or "26.2"),
                )
                if not ok:
                    self.last_error = vp_msg
                    return False, vp_msg
                connect_host = "127.0.0.1"
                connect_port = int(cfg.bot_bridge_port or 25566)
                mc_proto_ver = "26.1"
            else:
                mc_proto_ver = str(cfg.bot_target_version or "26.1")

            owner = (cfg.bot_owner or detected_player or "").strip()
            env = dict(os.environ)
            env.update({
                "BOT_API_PORT": str(self.api_port),
                "BOT_HOST": connect_host,
                "BOT_PORT": str(connect_port),
                "BOT_USERNAME": str(cfg.bot_username or "Xiaoyi").strip(),
                "BOT_MC_VERSION": mc_proto_ver,
                "BOT_OWNER": owner,
                "BOT_GUARD": "1" if cfg.bot_guard_enabled else "0",
                "BOT_AUTO_TORCH": "1" if cfg.bot_auto_torch else "0",
                "BOT_AUTO_SLEEP": "1" if cfg.bot_auto_sleep else "0",
                "BOT_AUTO_EAT": "1" if cfg.bot_auto_eat else "0",
                "BOT_SURVIVAL_REFLEXES": "1" if cfg.survival_reflexes else "0",
                "BOT_COMPANION_MODE": str(cfg.companion_mode or "follow"),
                "BOT_SKIN_VARIANT": str(cfg.skin_variant or "mint_3d"),
                "BOT_CPM_EMOTES": "1" if cfg.cpm_emotes_enabled else "0",
            })

            creationflags = 0x08000000 if os.name == "nt" else 0
            proc = subprocess.Popen(
                [node, str(BOT_ENTRY)],
                cwd=str(BOT_DIR),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=creationflags,
            )
            with self._lock:
                self._proc = proc
                self._last_event_id = 0

            def _drain() -> None:
                try:
                    if not proc.stdout:
                        return
                    for line in proc.stdout:
                        s = line.strip()
                        if s:
                            self._log(f"[Bot] {s[:200]}")
                finally:
                    try:
                        if proc.stdout:
                            proc.stdout.close()
                    except Exception:
                        pass

            threading.Thread(target=_drain, name="bot-stdout", daemon=True).start()

            if not wait_for_tcp("127.0.0.1", self.api_port, timeout_sec=8.0, is_alive=lambda: proc.poll() is None):
                self.last_error = "实体伙伴本地 API 启动超时"
                self.disconnect()
                return False, self.last_error

            return True, f"正在以 {cfg.bot_username} 接入 {cfg.bot_host}:{cfg.bot_port}…"
        finally:
            with self._lock:
                self.starting = False
            self._connect_lock.release()

    def disconnect(self) -> None:
        with self._lock:
            proc = self._proc
            self._proc = None
        if proc is not None and proc.poll() is None:
            try:
                self._http_json("POST", "/disconnect", {}, timeout=1.0)
            except Exception:
                pass
            try:
                proc.terminate()
                proc.wait(timeout=2.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        self.viaproxy.stop()
        with self._lock:
            self._cached_state = {"connected": False}
            self._last_state_fetch = 0.0

    def push_config(self, cfg: CompanionConfig) -> None:
        if not self.is_process_running():
            return
        self._http_json(
            "POST",
            "/config",
            {
                "owner": cfg.bot_owner,
                "guardEnabled": cfg.bot_guard_enabled,
                "autoTorch": cfg.bot_auto_torch,
                "autoSleep": cfg.bot_auto_sleep,
                "autoEat": cfg.bot_auto_eat,
                "survivalReflexes": cfg.survival_reflexes,
                "autonomousLife": cfg.autonomous_life,
                "companionMode": cfg.companion_mode,
                "skinVariant": cfg.skin_variant,
                "cpmEmotesEnabled": cfg.cpm_emotes_enabled,
                "autoCorpseRun": cfg.auto_corpse_run,
            },
            timeout=1.5,
        )

    def send_action(self, action_payload: dict[str, Any]) -> dict[str, Any]:
        act = str(action_payload.get("action") or "").lower()
        if act == "build_pause":
            return self.pause_build()
        if act == "build_resume":
            return self.resume_build()
        if act == "build_cancel":
            return self.cancel_build()
        if not self.is_process_running():
            return {"ok": False, "error": "实体伙伴未连接"}
        code, data = self._http_json("POST", "/action", action_payload, timeout=10.0)
        if code == 0:
            return {"ok": False, "error": data.get("error") or "连接实体伙伴失败"}
        return data

    def start_build(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.is_process_running():
            return {"ok": False, "error": "实体伙伴尚未连接进游戏"}
        code, data = self._http_json("POST", "/build/start", payload, timeout=20.0)
        if code == 0:
            return {"ok": False, "error": data.get("error") or "发送蓝图到实体伙伴失败"}
        # Save checkpoint ONLY after HTTP /build/start succeeds!
        if code == 200 and data.get("ok"):
            with _CHECKPOINT_LOCK:
                try:
                    _atomic_write_json(BUILD_CHECKPOINT_PATH, payload)
                except Exception:
                    pass
        return data

    def pause_build(self) -> dict[str, Any]:
        code, data = self._http_json("POST", "/build/pause", {}, timeout=4.0)
        if code == 200:
            self._update_checkpoint_status(data.get("status") or {})
        return data if code != 0 else {"ok": False, "error": "实体伙伴未连接"}

    def resume_build(self) -> dict[str, Any]:
        code, data = self._http_json("POST", "/build/resume", {}, timeout=4.0)
        return data if code != 0 else {"ok": False, "error": "实体伙伴未连接"}

    def cancel_build(self) -> dict[str, Any]:
        code, data = self._http_json("POST", "/build/cancel", {}, timeout=4.0)
        self.clear_checkpoint()
        return data if code != 0 else {"ok": True, "message": "已清理建造记录"}

    def _update_checkpoint_status(self, st: dict[str, Any]) -> None:
        if not st:
            return
        with _CHECKPOINT_LOCK:
            if not BUILD_CHECKPOINT_PATH.exists():
                return
            try:
                cur = json.loads(BUILD_CHECKPOINT_PATH.read_text(encoding="utf-8"))
                if cur.get("jobId") != st.get("jobId"):
                    return
                if st.get("status") in ("done", "cancelled"):
                    BUILD_CHECKPOINT_PATH.unlink(missing_ok=True)
                    return
                cur["startIndex"] = int(st.get("currentIndex") or 0)
                cur["placedBlocks"] = int(st.get("placedBlocks") or 0)
                cur["skippedBlocks"] = int(st.get("skippedBlocks") or 0)
                _atomic_write_json(BUILD_CHECKPOINT_PATH, cur)
            except Exception:
                pass

    @staticmethod
    def get_checkpoint_summary() -> dict[str, Any] | None:
        with _CHECKPOINT_LOCK:
            if not BUILD_CHECKPOINT_PATH.exists():
                return None
            try:
                cur = json.loads(BUILD_CHECKPOINT_PATH.read_text(encoding="utf-8"))
                total = len(cur.get("blocks") or [])
                idx = int(cur.get("startIndex") or 0)
                if total <= 0 or idx >= total:
                    return None
                return {
                    "jobId": cur.get("jobId"),
                    "name": cur.get("name"),
                    "mode": cur.get("mode", "precise"),
                    "startIndex": idx,
                    "totalBlocks": total,
                    "origin": cur.get("origin"),
                    "rotation": cur.get("rotation", 0),
                }
            except Exception:
                return None

    def resume_checkpoint(self) -> dict[str, Any]:
        with _CHECKPOINT_LOCK:
            if not BUILD_CHECKPOINT_PATH.exists():
                return {"ok": False, "error": "没有未完成的建造断点"}
            try:
                payload = json.loads(BUILD_CHECKPOINT_PATH.read_text(encoding="utf-8"))
            except Exception as e:
                return {"ok": False, "error": f"读取断点失败: {e}"}
        return self.start_build(payload)

    @staticmethod
    def clear_checkpoint() -> None:
        with _CHECKPOINT_LOCK:
            try:
                BUILD_CHECKPOINT_PATH.unlink(missing_ok=True)
            except Exception:
                pass

    def get_state(self, max_age_sec: float = 0.6) -> dict[str, Any]:
        now = time.monotonic()
        if not self.is_process_running():
            with self._lock:
                return {
                    "connected": False,
                    "running": False,
                    "starting": self.starting,
                    "lastError": self.last_error,
                    "viaproxyRunning": self.viaproxy.is_running(),
                }
        with self._lock:
            if now - self._last_state_fetch < max_age_sec:
                return dict(self._cached_state)
        code, data = self._http_json("GET", "/state", None, timeout=1.2)
        if code == 200 and isinstance(data, dict):
            with self._lock:
                data["running"] = True
                data["starting"] = self.starting
                data["viaproxyRunning"] = self.viaproxy.is_running()
                if data.get("lastError"):
                    self.last_error = str(data["lastError"])
                self._cached_state = data
                self._last_state_fetch = now
            bs = data.get("buildStatus") or {}
            if bs.get("status") in ("building", "paused", "missing_materials") and bs.get("currentIndex", 0) > 0:
                if int(bs["currentIndex"]) % 25 == 0 or bs.get("status") != "building":
                    self._update_checkpoint_status(bs)
            elif bs.get("status") in ("done", "cancelled"):
                self.clear_checkpoint()
            return dict(data)
        with self._lock:
            return dict(self._cached_state)

    def get_pov(self) -> dict[str, Any]:
        if not self.is_process_running():
            return {"ok": False, "error": "实体伙伴未连接"}
        code, data = self._http_json("GET", "/pov", None, timeout=1.0)
        if code == 200 and isinstance(data, dict):
            return data
        return {"ok": False, "error": "获取视角快照失败"}

    def poll_events(self) -> list[dict[str, Any]]:
        if not self.is_process_running():
            return []
        with self._lock:
            since = self._last_event_id
        code, data = self._http_json("GET", f"/events?since={since}", None, timeout=1.0)
        if code != 200:
            return []
        evs = data.get("events") or []
        with self._lock:
            for ev in evs:
                eid = int(ev.get("id") or 0)
                if eid > self._last_event_id:
                    self._last_event_id = eid
        return evs

    def format_state_for_prompt(self, *, use_delta: bool = True) -> str:
        st = self.get_state(max_age_sec=0.8)
        if not st.get("connected"):
            return ""
        pos = st.get("pos") or {}
        inv_items = [f"{it['name']}x{it['count']}" for it in (st.get("inventory") or []) if it]
        mobs = [f"{m['name']}({m['dist']}m)" for m in (st.get("nearbyMobs") or [])[:5]]
        task = st.get("activeTask") or {}
        mood = st.get("mood") or {}
        rstats = st.get("reflex_stats") or {}
        cstats = st.get("combat_stats") or {}

        snap = {
            "mode": st.get("mode") or st.get("companionMode") or "follow",
            "hp": st.get("hp"),
            "food": st.get("food"),
            "px": round(float(pos.get("x") or 0), 0),
            "py": round(float(pos.get("y") or 0), 0),
            "pz": round(float(pos.get("z") or 0), 0),
            "dim": st.get("dimension"),
            "ownerDist": st.get("ownerDist"),
            "isNight": st.get("isNight"),
            "isRaining": st.get("isRaining"),
            "guard": bool(st.get("guardEnabled")),
            "inDeepDark": bool(st.get("inDeepDark")),
            "mood": mood.get("mood", "cheerful"),
            "task": task.get("detail") or task.get("name") or "",
            "mobs": ", ".join(mobs),
            "inv": ", ".join(inv_items[:14]),
            "lastReflex": rstats.get("lastReflex") or "",
            "target": cstats.get("targetName") or "",
        }

        lines = [
            f"[BOT_STATE] 你正以实体伙伴「{st.get('username')}」的身份在 MC 26.2 世界里陪他玩！模式={snap['mode']}",
            f"HP={snap['hp']}/20, 饱食={snap['food']}/20, 坐标=({pos.get('x')},{pos.get('y')},{pos.get('z')}), 维度={snap['dim']}",
            f"主人={st.get('ownerName') or '未知'}, 距离={snap['ownerDist']}格, 夜晚={snap['isNight']}, 下雨={snap['isRaining']}, 护卫={'开' if snap['guard'] else '关'}",
        ]
        if mood:
            lines.append(f"[MOOD: {mood.get('mood', 'cheerful')} energy={mood.get('energy', 85)}]")
        if snap["lastReflex"]:
            lines.append(f"最近避险: {snap['lastReflex']}")
        if snap["inDeepDark"]:
            lines.append("⚠ 正处于/临近深暗之域(已潜行避险，切勿大声行动或硬打监守者)")
        if snap["target"]:
            lines.append(f"交战目标: {snap['target']} ({cstats.get('activeTactic') or ''})")
        if snap["task"]:
            lines.append(f"当前任务: {snap['task']}")
        if mobs:
            lines.append("附近生物: " + snap["mobs"])
        if inv_items:
            lines.append("随身背包: " + snap["inv"])
        full_text = "\n".join(lines)

        with self._lock:
            prev = self._last_prompt_state
            if not use_delta or not prev:
                self._last_prompt_state = snap
                return full_text

            deltas: list[str] = []
            if snap["mode"] != prev.get("mode"):
                deltas.append(f"模式={snap['mode']}")
            if snap["hp"] != prev.get("hp") or snap["food"] != prev.get("food"):
                deltas.append(f"HP={snap['hp']}/20,饱食={snap['food']}/20")
            moved = abs(snap["px"] - float(prev.get("px", 0))) + abs(snap["py"] - float(prev.get("py", 0))) + abs(snap["pz"] - float(prev.get("pz", 0)))
            if moved > 3 or snap["dim"] != prev.get("dim"):
                deltas.append(f"坐标=({pos.get('x')},{pos.get('y')},{pos.get('z')})[{snap['dim']}]")
            if snap["isNight"] != prev.get("isNight") or snap["isRaining"] != prev.get("isRaining"):
                deltas.append(f"夜晚={snap['isNight']},下雨={snap['isRaining']}")
            if snap["guard"] != prev.get("guard"):
                deltas.append(f"护卫={'开' if snap['guard'] else '关'}")
            if snap["inDeepDark"] != prev.get("inDeepDark") or snap["inDeepDark"]:
                deltas.append("⚠深暗之域潜行中" if snap["inDeepDark"] else "已脱离深暗之域")
            if snap["target"] != prev.get("target"):
                deltas.append(f"交战={snap['target'] or '无'}")
            if snap["task"] != prev.get("task"):
                deltas.append(f"任务={snap['task'] or '空闲'}")
            if snap["mobs"] != prev.get("mobs"):
                deltas.append(f"附近生物={snap['mobs'] or '无'}")
            if snap["inv"] != prev.get("inv"):
                deltas.append(f"背包变动={snap['inv'][:120] or '空'}")
            if snap["lastReflex"] != prev.get("lastReflex") and snap["lastReflex"]:
                deltas.append(f"避险={snap['lastReflex']}")

            self._last_prompt_state = snap
            delta_text = "[BOT_DELTA] " + (" | ".join(deltas) if deltas else "状态无显著变化")
            saved = max(0, len(full_text) - len(delta_text))
            self.delta_chars_saved += saved
            return delta_text
