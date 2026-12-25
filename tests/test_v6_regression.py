"""v6.0 regression tests: local MC 26.2 JAR icons, Helium closed-loop AgentLoopController,
wake-word/PTT voice trigger filtering, PanelServer vendor/icon/POV endpoints, and v6 fast commands.
"""

from __future__ import annotations

import json
import sys
import unittest
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from agent_loop import AgentLoopController, parse_goal_continue, validate_custom_plan_steps
from audio_stt import PTT_VK_MAP, filter_wake_word, parse_wake_words
from bot_bridge import match_fast_bot_command
from config import CompanionConfig, _validate_merged_dict
from mc_icons import McIconProvider, find_mc_client_jar, normalize_icon_name
from panel_server import PanelServer


class TestV6McIcons(unittest.TestCase):
    def test_normalize_rejects_traversal(self) -> None:
        self.assertEqual(normalize_icon_name("minecraft:diamond_sword.png"), "diamond_sword")
        self.assertEqual(normalize_icon_name("../etc/passwd"), "")
        self.assertEqual(normalize_icon_name("item/oak_log"), "")
        self.assertEqual(normalize_icon_name("bad name!"), "")

    def test_local_mc262_jar_extraction(self) -> None:
        jar = find_mc_client_jar()
        if jar is None:
            self.skipTest("No local MC client jar installed")
        prov = McIconProvider(jar_path=jar)
        sword = prov.get_icon_png("diamond_sword")
        self.assertIsNotNone(sword)
        self.assertTrue(sword.startswith(b"\x89PNG\r\n\x1a\n"))  # type: ignore[union-attr]
        oak = prov.get_icon_png("minecraft:oak_log")
        self.assertIsNotNone(oak)
        self.assertIsNone(prov.get_icon_png("../../secret"))
        st = prov.stats()
        self.assertTrue(st["ready"])
        self.assertGreater(st["item_count"], 500)


class TestV6AgentLoop(unittest.TestCase):
    def test_should_continue_policy(self) -> None:
        # 1-shot success stops immediately (0 wasted turns)
        self.assertFalse(AgentLoopController.should_continue({"action": "mine"}, {"ok": True}, False, 0, 3))
        # Failure triggers self-correction loop
        self.assertTrue(AgentLoopController.should_continue({"action": "mine"}, {"ok": False, "error": "no pickaxe"}, False, 0, 3))
        # Explicit goal_continue=true chains next step
        self.assertTrue(AgentLoopController.should_continue({"action": "chop"}, {"ok": True}, True, 0, 3))
        # Async builder launched cleanly MUST NOT loop
        self.assertFalse(AgentLoopController.should_continue({"action": "build_preset"}, {"ok": True}, True, 0, 3))
        # Hard cap enforced
        self.assertFalse(AgentLoopController.should_continue({"action": "mine"}, {"ok": False}, True, 3, 3))

    def test_feedback_prompt_and_goal_continue_parse(self) -> None:
        fb = AgentLoopController.build_feedback_prompt(
            1, 3, {"action": "enchant_item"}, {"ok": False, "error": "缺少青金石", "missing": [{"zh": "青金石", "need": 3}]}, "[BOT_STATE] hp=20"
        )
        self.assertIn("[ACTION_FEEDBACK step=1/3]", fb)
        self.assertIn("青金石×3", fb)
        self.assertTrue(parse_goal_continue({}, '{"reply":"先砍树","goal_continue":true}'))
        self.assertFalse(parse_goal_continue({}, '{"reply":"搞定"}'))
        self.assertTrue(parse_goal_continue({"structured_output": {"goal_continue": True}}, ""))

    def test_validate_custom_plan_filters_unsafe_actions(self) -> None:
        steps = validate_custom_plan_steps([
            {"action": "chop", "count": 3, "title": "砍木头"},
            {"action": "exec_shell", "cmd": "rm -rf /"},
            {"action": "sort_chests", "maxDist": 16},
        ])
        self.assertEqual([s["action"] for s in steps], ["chop", "sort_chests"])


class TestV6VoiceTriggers(unittest.TestCase):
    def test_wake_word_matching_and_window(self) -> None:
        words = parse_wake_words("晓伊,小伊,xiaoyi")
        self.assertEqual(words, ["晓伊", "小伊", "xiaoyi"])
        # No wake word & cold window -> reject
        ok, txt, matched = filter_wake_word("今天天气真不错", words, now_mono=100.0, last_awake_mono=0.0, window_sec=15.0)
        self.assertFalse(ok)
        self.assertFalse(matched)
        # Wake word present -> accept & strip prefix
        ok, txt, matched = filter_wake_word("晓伊，帮我挖点铁", words, now_mono=100.0, last_awake_mono=0.0, window_sec=15.0)
        self.assertTrue(ok)
        self.assertTrue(matched)
        self.assertEqual(txt, "帮我挖点铁")
        # Follow-up within 15s window -> accept without repeating wake word
        ok, txt, matched = filter_wake_word("顺便多挖几个", words, now_mono=110.0, last_awake_mono=100.0, window_sec=15.0)
        self.assertTrue(ok)
        self.assertFalse(matched)
        self.assertEqual(txt, "顺便多挖几个")
        # Expired window -> reject
        ok, _txt, _matched = filter_wake_word("跟朋友开黑呢", words, now_mono=120.0, last_awake_mono=100.0, window_sec=15.0)
        self.assertFalse(ok)

    def test_ptt_keys_and_config_validation(self) -> None:
        for k in ("ralt", "f8", "caps", "xbutton1"):
            self.assertIn(k, PTT_VK_MAP)
        cleaned = _validate_merged_dict({
            "agent_loop_max_steps": 99,
            "voice_trigger_mode": "invalid",
            "ptt_key": "bogus",
            "panel_theme": "unknown",
        })
        self.assertEqual(cleaned["agent_loop_max_steps"], 5)
        self.assertEqual(cleaned["voice_trigger_mode"], "continuous")
        self.assertEqual(cleaned["ptt_key"], "ralt")
        self.assertEqual(cleaned["panel_theme"], "slate")


class TestV6FastCommandsAndPanelRoutes(unittest.TestCase):
    def test_v6_fast_commands(self) -> None:
        self.assertEqual(match_fast_bot_command("分类理箱")[0]["action"], "sort_chests")
        self.assertEqual(match_fast_bot_command("喂动物")[0]["action"], "breed_animals")
        self.assertEqual(match_fast_bot_command("种田喂动物")[0]["action"], "farm_and_breed")
        self.assertEqual(match_fast_bot_command("跑尸")[0]["action"], "recover_items")
        self.assertEqual(match_fast_bot_command("去附魔")[0]["action"], "enchant_item")
        self.assertEqual(match_fast_bot_command("去酿药")[0]["action"], "brew_potion")
        self.assertEqual(match_fast_bot_command("开鞘翅跟飞")[0]["action"], "elytra_follow")

    def test_panel_serves_vendor_icon_and_pov(self) -> None:
        fake_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
        ps = PanelServer(
            {
                "get_mc_icon": lambda name: fake_png if name == "diamond_sword" else None,
                "get_bot_pov": lambda: {"ok": True, "connected": True, "pov": {"blocks": [], "entities": []}},
            },
            port=0,
        )
        port = ps.start()
        try:
            # Vendored skinview3d offline bundle
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/vendor/skinview3d.bundle.js", timeout=3.0) as r:
                body = r.read()
                self.assertEqual(r.status, 200)
                self.assertIn(b"skinview3d", body[:300])
            # Path traversal rejected
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/vendor/..%2fapp.js", timeout=3.0)
            self.assertEqual(ctx.exception.code, 404)
            # Local icon endpoint
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/mc-icon/diamond_sword.png", timeout=3.0) as r:
                self.assertEqual(r.read(), fake_png)
            # POV endpoint
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/bot/pov", timeout=3.0) as r:
                data = json.loads(r.read().decode("utf-8"))
                self.assertTrue(data["ok"])
                self.assertTrue(data["connected"])
        finally:
            ps.stop()


if __name__ == "__main__":
    unittest.main()
