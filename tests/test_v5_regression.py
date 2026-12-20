"""v5.0 regression tests: auto context compaction, persistent eco worker, scene presets,
0ms fast commands, Bilibili WBI signing/diagnostics/cookie masking & cover vision.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import bilibili_blueprint as bili
from agy_brain import AgyBrain
from bot_bridge import match_fast_bot_command
from config import CompanionConfig, SCENE_PRESETS, config_to_public_dict, load_config, save_config
from fallback_brain import extract_memory_add


class FakeStdin:
    def __init__(self) -> None:
        self.written: list[str] = []
        self.closed = False

    def write(self, s: str) -> int:
        self.written.append(s)
        return len(s)

    def flush(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True


class FakeProc:
    def __init__(self) -> None:
        self.stdin = FakeStdin()
        self.terminated = False

    def poll(self):
        return 0 if self.terminated else None

    def terminate(self) -> None:
        self.terminated = True

    def wait(self, timeout=None) -> int:
        return 0

    def kill(self) -> None:
        self.terminated = True


class TestV5ContextCompaction(unittest.TestCase):
    def test_auto_compaction_handoff_and_manual_compact(self) -> None:
        brain = AgyBrain(workspace_dir=REPO, model="gemini-helium", effort="medium", max_turns_before_recycle=12)
        brain._recent_turns = [
            ("[USER] 今天去挖钻石吧", "好呀，带好铁镐和火把！"),
            ("[USER] 记得把家设在樱花谷", "记下啦，樱花谷基地！"),
        ]
        res = brain.compact_conversation(use_model=False)
        self.assertTrue(res["ok"])
        self.assertEqual(res["compaction_count"], 1)
        self.assertIn("樱花谷", res["summary"])
        self.assertTrue(brain._pending_handoff)

        # Next ask() should prepend [CONVERSATION_HANDOFF_SUMMARY] exactly once!
        fake_proc = FakeProc()
        import queue
        q: queue.Queue[str | None] = queue.Queue()
        q.put(json.dumps({"event": "init", "conversation_id": "cid-new"}))
        q.put(json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": '{"reply":"走起挖钻石"}'}}))

        def _fake_start(resume_id=None):
            brain._proc = fake_proc  # type: ignore[assignment]
            brain._stdout_q = q

        with patch.object(brain, "_start_locked", side_effect=_fake_start):
            reply, _ctrl, meta = brain.ask("[USER] 出发了吗")
        self.assertEqual(meta["status"], "SUCCESS")
        self.assertEqual(reply, "走起挖钻石")
        self.assertFalse(brain._pending_handoff)
        sent_payload = json.loads(fake_proc.stdin.written[0])
        self.assertIn("[CONVERSATION_HANDOFF_SUMMARY]", sent_payload["message"]["content"])
        self.assertIn("樱花谷", sent_payload["message"]["content"])

        stats = brain.get_context_stats()
        self.assertEqual(stats["compaction_count"], 1)
        self.assertEqual(stats["turn_count"], 1)

    def test_persistent_eco_worker_reuses_process(self) -> None:
        brain = AgyBrain(workspace_dir=REPO, model="gemini-helium", effort="medium")
        brain.compacted_summary = "当前正在建造铁轨"
        start_calls = []
        fake_proc = FakeProc()
        import queue
        q: queue.Queue[str | None] = queue.Queue()

        def _fake_start_eco(model, effort, resume_id=None):
            start_calls.append((model, effort, resume_id))
            brain._eco_proc = fake_proc  # type: ignore[assignment]
            brain._eco_stdout_q = q

        with patch.object(brain, "_start_eco_locked", side_effect=_fake_start_eco):
            q.put(json.dumps({"event": "init", "conversation_id": "eco-1"}))
            q.put(json.dumps({"event": "result", "result": {"status": "SUCCESS", "conversation_id": "eco-1", "response": '{"reply":"第一句"}'}}))
            out1 = brain.ask_eco("[PROACTIVE_CHECK] 1")

            q.put(json.dumps({"event": "result", "result": {"status": "SUCCESS", "conversation_id": "eco-1", "response": '{"reply":"第二句"}'}}))
            out2 = brain.ask_eco("[PROACTIVE_CHECK] 2")

        self.assertIn("第一句", out1)
        self.assertIn("第二句", out2)
        self.assertEqual(len(start_calls), 1, "Persistent eco worker MUST reuse process across turns!")
        first_msg = json.loads(fake_proc.stdin.written[0])["message"]["content"]
        self.assertIn("[MAIN_CONTEXT_BRIEF]", first_msg)
        self.assertIn("铁轨", first_msg)
        self.assertEqual(brain.get_context_stats()["eco_turns"], 2)


class TestV5PresetsAndConfig(unittest.TestCase):
    def test_scene_presets_and_cookie_masking(self) -> None:
        self.assertEqual(set(SCENE_PRESETS.keys()), {"co_op", "quota_eco", "architect", "cave_miner"})
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.json"
            cfg = CompanionConfig(bilibili_cookie="SESSDATA=supersecretcookievalue12345; bili_jct=abc")
            save_config(cfg, path=cfg_path)
            loaded = load_config(path=cfg_path)
            self.assertEqual(loaded.bilibili_cookie, cfg.bilibili_cookie)
            pub = config_to_public_dict(loaded)
            self.assertEqual(pub["bilibili_cookie"], "")
            self.assertTrue(pub["has_bilibili_cookie"])
            self.assertNotIn("supersecretcookievalue12345", pub["bilibili_cookie_masked"])

    def test_v5_fast_commands(self) -> None:
        self.assertEqual(match_fast_bot_command("切换省额模式")[0], {"action": "apply_preset", "preset": "quota_eco"})
        self.assertEqual(match_fast_bot_command("日常开黑")[0], {"action": "apply_preset", "preset": "co_op"})
        self.assertEqual(match_fast_bot_command("生电建造")[0], {"action": "apply_preset", "preset": "architect"})
        self.assertEqual(match_fast_bot_command("矿洞探险")[0], {"action": "apply_preset", "preset": "cave_miner"})
        self.assertEqual(match_fast_bot_command("查村民交易")[0], {"action": "scan_villagers"})
        self.assertEqual(match_fast_bot_command("找经验修补")[0], {"action": "scan_villagers", "query": "mending"})

    def test_extract_memory_add(self) -> None:
        raw = '```json\n{"reply":"记好啦","control":{},"bot_action":{},"emote":"","memory_add":[{"text":"家在樱花谷东侧","tag":"基地"}]}\n```'
        notes = extract_memory_add(raw)
        self.assertEqual(notes, [{"text": "家在樱花谷东侧", "tag": "基地"}])
        self.assertEqual(extract_memory_add('{"reply":"普通聊天"}'), [])


class TestV5BilibiliWbi(unittest.TestCase):
    def test_wbi_mixin_and_sign_deterministic(self) -> None:
        img = "7cd084941338484aae1ad9425b84077c"
        sub = "4932caff0ff746eab6f01bf08b70ac45"
        mixin = bili.get_mixin_key(img + sub)
        self.assertEqual(len(mixin), 32)
        s1 = bili.sign_wbi_params({"foo": "114", "bar": "514", "baz": "a!b*c()"}, img, sub, wts=1700000000)
        s2 = bili.sign_wbi_params({"baz": "abc", "bar": "514", "foo": "114"}, img, sub, wts=1700000000)
        self.assertEqual(s1["w_rid"], s2["w_rid"])
        self.assertEqual(s1["wts"], "1700000000")
        self.assertEqual(len(s1["w_rid"]), 32)

    def test_diagnostics_surface_windrisk_and_cover_image(self) -> None:
        def _fake_get(url, timeout=8.0, cookie=""):
            if "view?" in url:
                return {
                    "code": 0,
                    "data": {
                        "aid": 123,
                        "cid": 456,
                        "title": "简单刷铁机教程",
                        "desc": "无投影测试视频",
                        "owner": {"name": "TestUP"},
                        "pic": "http://i0.hdslb.com/bfs/archive/test.jpg",
                        "pages": [],
                    },
                }
            if "/nav" in url:
                return {
                    "code": 0,
                    "data": {"wbi_img": {"img_url": "https://i0.hdslb.com/a/7cd084941338484aae1ad9425b84077c.png", "sub_url": "https://i0.hdslb.com/b/4932caff0ff746eab6f01bf08b70ac45.png"}},
                }
            if "reply" in url:
                return {"code": -352, "message": "风控拦截"}
            if "player" in url:
                return {"code": -403, "message": "无权访问"}
            return {"code": 0}

        captured_prompts: list[str] = []

        def _fake_arch(prompt: str) -> str:
            captured_prompts.append(prompt)
            return json.dumps({
                "name": "测试草图",
                "size": [3, 3, 3],
                "ops": [{"op": "fill", "block": "oak_planks", "from": [0, 0, 0], "to": [2, 0, 2]}],
            })

        with tempfile.TemporaryDirectory() as td:
            fake_cover = Path(td) / "cover.jpg"
            fake_cover.write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 32)
            with patch.object(bili, "_http_get_json", side_effect=_fake_get), \
                 patch.object(bili, "download_cover_image", return_value=fake_cover):
                res = bili.resolve_bilibili_blueprint("BV1xx411c7mD", ask_architect_fn=_fake_arch, cookie="SESSDATA=x")

        self.assertTrue(res["ok"])
        self.assertEqual(res["channel"], "ai_draft")
        self.assertTrue(res["cover_used"])
        self.assertTrue(any("-352" in d for d in res["diagnostics"]))
        self.assertTrue(any("-403" in d for d in res["diagnostics"]))
        self.assertIn("[REFERENCE_IMAGE: runtime/bilibili_cover.jpg]", captured_prompts[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
