"""Comprehensive automated regression & v4.0 feature test suite (stdlib unittest)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import numpy as np

from audio_tts import ANIMALESE_MAX_SEC, SAMPLE_RATE, synthesize_animalese_pcm
from bilibili_blueprint import download_direct_schematic, extract_bvid, extract_schematic_links
from blueprint_presets import get_preset, list_presets
from bot_bridge import BotBridge, match_fast_bot_command
from config import CompanionConfig, load_config, save_config
from craft_planner import plan_craft
from fallback_brain import _is_local_endpoint, _is_valid_http_url, parse_full_envelope
from log_watcher import LogWatcher
from main import compute_material_diff
from memory_store import MemoryStore
from nl_architect import compile_ops_spec, extract_json_object
from panel_server import PanelServer
from plan_runner import PlanRunner
from schematic_parser import (
    _rotate_props_cw90,
    compute_materials,
    is_fragile_block,
    load_schematic_by_id,
    order_blocks_for_build,
)


class TestPanelServerHardening(unittest.TestCase):
    def setUp(self) -> None:
        self.ps = PanelServer(
            {
                "get_state": lambda: {"ok": True},
                "get_logs": lambda lim: [f"line-{i}" for i in range(max(1, min(10, lim)))],
                "memory": lambda b: {"ok": True, "echo": b},
            },
            port=0,
        )
        self.port = self.ps.start()

    def tearDown(self) -> None:
        self.ps.stop()

    def _req(self, path: str, *, method: str = "GET", data: bytes | None = None, headers: dict[str, str] | None = None) -> tuple[int, str]:
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=data,
            headers=headers or {},
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                return resp.status, resp.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8")

    def test_malformed_limit_returns_400(self) -> None:
        code, body = self._req("/api/logs?limit=abc")
        self.assertEqual(code, 400, body)

    def test_bad_json_returns_400(self) -> None:
        code, body = self._req("/api/memory", method="POST", data=b"{not-json", headers={"Content-Type": "application/json"})
        self.assertEqual(code, 400, body)

    def test_non_object_json_returns_400(self) -> None:
        code, body = self._req("/api/memory", method="POST", data=b"[1,2,3]", headers={"Content-Type": "application/json"})
        self.assertEqual(code, 400, body)

    def test_non_numeric_content_length_returns_400(self) -> None:
        import http.client

        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3.0)
        try:
            conn.putrequest("POST", "/api/memory")
            conn.putheader("Content-Length", "notanumber")
            conn.endheaders()
            resp = conn.getresponse()
            resp.read()
            self.assertEqual(resp.status, 400)
        finally:
            conn.close()

    def test_csrf_foreign_origin_blocked(self) -> None:
        code, _ = self._req(
            "/api/memory",
            method="POST",
            data=b'{"op":"add","text":"x"}',
            headers={"Content-Type": "application/json", "Origin": "https://evil.example"},
        )
        self.assertEqual(code, 403)

    def test_csrf_localhost_and_empty_origin_allowed(self) -> None:
        code1, _ = self._req(
            "/api/memory",
            method="POST",
            data=b'{"op":"add","text":"hi"}',
            headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{self.port}"},
        )
        code2, _ = self._req(
            "/api/memory",
            method="POST",
            data=b'{"op":"add","text":"hi2"}',
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(code1, 200)
        self.assertEqual(code2, 200)

    def test_null_origin_blocked(self) -> None:
        code, _ = self._req(
            "/api/memory",
            method="POST",
            data=b'{"op":"add","text":"x"}',
            headers={"Content-Type": "application/json", "Origin": "null"},
        )
        self.assertEqual(code, 403)


class TestSchematicAndPresets(unittest.TestCase):
    def test_empty_id_rejected(self) -> None:
        with self.assertRaises(ValueError):
            load_schematic_by_id("")
        with self.assertRaises(ValueError):
            load_schematic_by_id("   ")

    def test_fragile_classification_and_ordering(self) -> None:
        self.assertFalse(is_fragile_block("grass_block"))
        self.assertFalse(is_fragile_block("bedrock"))
        self.assertFalse(is_fragile_block("snow_block"))
        self.assertTrue(is_fragile_block("wall_torch"))
        self.assertTrue(is_fragile_block("redstone_wire"))
        self.assertTrue(is_fragile_block("short_grass"))

        ordered = order_blocks_for_build([
            {"x": 0, "y": 0, "z": 0, "id": "torch"},
            {"x": 0, "y": 0, "z": 0, "id": "grass_block"},
            {"x": 1, "y": 0, "z": 0, "id": "bedrock"},
        ])
        self.assertEqual(ordered[-1]["id"], "torch")

    def test_rail_rotation_cw90(self) -> None:
        self.assertEqual(_rotate_props_cw90({"shape": "north_south"})["shape"], "east_west")
        self.assertEqual(_rotate_props_cw90({"shape": "east_west"})["shape"], "north_south")
        self.assertEqual(_rotate_props_cw90({"shape": "ascending_north"})["shape"], "ascending_east")
        self.assertEqual(_rotate_props_cw90({"shape": "north_east"})["shape"], "south_east")

    def test_double_plant_and_fluid_material_counts(self) -> None:
        mats = compute_materials([
            {"x": 0, "y": 0, "z": 0, "id": "tall_grass", "props": {"half": "lower"}},
            {"x": 0, "y": 1, "z": 0, "id": "tall_grass", "props": {"half": "upper"}},
            {"x": 1, "y": 0, "z": 0, "id": "water", "props": {"level": "0"}},
            {"x": 2, "y": 0, "z": 0, "id": "water", "props": {"level": "1"}},
            {"x": 3, "y": 0, "z": 0, "id": "oak_slab", "props": {"type": "double"}},
        ])
        by_id = {m["id"]: m["count"] for m in mats}
        self.assertEqual(by_id.get("tall_grass"), 1)
        self.assertEqual(by_id.get("water_bucket"), 1)
        self.assertEqual(by_id.get("oak_slab"), 2)

    def test_all_six_presets_and_structural_fixes(self) -> None:
        presets = list_presets()
        self.assertEqual(len(presets), 6)
        for p in presets:
            bp = get_preset(p["id"])
            self.assertGreater(bp["total_blocks"], 10)
            # Zero duplicate coordinates inside any preset
            coords = [(b["x"], b["y"], b["z"]) for b in bp["blocks"]]
            self.assertEqual(len(coords), len(set(coords)), f"Duplicate coords in {p['id']}")

        cabin = get_preset("cozy_oak_cabin")
        cabin_map = {(b["x"], b["y"], b["z"]): b for b in cabin["blocks"]}
        self.assertEqual(cabin_map[(3, 2, 8)]["id"], "oak_planks")
        self.assertEqual(cabin_map[(5, 2, 8)]["id"], "oak_planks")
        self.assertEqual(cabin_map[(3, 2, 9)]["id"], "wall_torch")
        self.assertEqual(cabin_map[(5, 2, 9)]["id"], "wall_torch")

        sorter = get_preset("item_sorter_slice")
        s_map = {(b["x"], b["y"], b["z"]): b for b in sorter["blocks"]}
        # Filter hopper (1,3,3) read on same Y=3 by comparator (1,3,2) facing north
        self.assertEqual(s_map[(1, 3, 3)]["id"], "hopper")
        self.assertEqual(s_map[(1, 3, 2)]["id"], "comparator")
        self.assertEqual(s_map[(1, 3, 2)]["props"]["facing"], "north")
        # Repeater (1,1,1)[south] powers solid block (1,1,2) carrying wall torch (1,1,3)[south] directly below output hopper (1,2,3)
        self.assertEqual(s_map[(1, 1, 1)]["id"], "repeater")
        self.assertEqual(s_map[(1, 1, 1)]["props"]["facing"], "south")
        self.assertEqual(s_map[(1, 1, 2)]["id"], "smooth_stone")
        self.assertEqual(s_map[(1, 1, 3)]["id"], "redstone_wall_torch")
        self.assertEqual(s_map[(1, 2, 3)]["id"], "hopper")

        cane = get_preset("sugarcane_farm")
        c_map = {(b["x"], b["y"], b["z"]): b for b in cane["blocks"]}
        self.assertEqual(c_map[(0, 1, 3)]["id"], "chest")
        self.assertEqual(c_map[(1, 1, 3)]["id"], "hopper")
        self.assertEqual(c_map[(1, 1, 4)]["id"], "glass")
        self.assertEqual(c_map[(1, 1, 1)]["id"], "water")

        cobble = get_preset("cobble_generator")
        cb_map = {(b["x"], b["y"], b["z"]): b for b in cobble["blocks"]}
        self.assertEqual(cb_map[(3, 2, 2)]["id"], "cobblestone")
        self.assertEqual(cb_map[(3, 1, 2)]["id"], "hopper")
        self.assertEqual(cb_map[(3, 1, 4)]["id"], "chest")


class TestNLArchitect(unittest.TestCase):
    def test_roof_gable_uses_y1(self) -> None:
        bp = compile_ops_spec({
            "name": "GableTest",
            "ops": [{"op": "roof_gable", "x1": 0, "x2": 4, "z1": 0, "z2": 4, "y1": 7, "block": "oak_stairs", "cap": "oak_slab"}],
        })
        ys = sorted({b["y"] for b in bp["blocks"]})
        # Normalized starts at 0, total span should be 3 layers (base y1=7,8,9)
        self.assertEqual(bp["size"]["y"], 3)
        self.assertEqual(ys, [0, 1, 2])
        # Verify y1=7 was actually respected relative to floor at y=0
        bp2 = compile_ops_spec({
            "name": "GableHeight",
            "ops": [
                {"op": "set", "x": 0, "y": 0, "z": 0, "block": "stone"},
                {"op": "roof_gable", "x1": 0, "x2": 2, "z1": 0, "z2": 0, "y1": 6, "block": "oak_stairs", "cap": "oak_slab"},
            ],
        })
        ys2 = sorted({b["y"] for b in bp2["blocks"]})
        self.assertIn(6, ys2)

    def test_cylinder_invalid_r_does_not_crash(self) -> None:
        bp = compile_ops_spec({
            "name": "CylTest",
            "ops": [{"op": "cylinder", "cx": 4, "cz": 4, "r": "bad", "y1": 0, "y2": 1, "block": "stone_bricks"}],
        })
        self.assertGreater(bp["total_blocks"], 0)

    def test_block_id_injection_rejected(self) -> None:
        bp = compile_ops_spec({
            "name": "InjTest",
            "ops": [
                {"op": "set", "x": 0, "y": 0, "z": 0, "block": "stone; /op evil", "props": {"bad-key": "x"}},
                {"op": "set", "x": 1, "y": 0, "z": 0, "block": "oak_planks", "props": {"facing": "north", "evil=1": "2"}},
            ],
        })
        self.assertEqual(bp["total_blocks"], 1)
        self.assertEqual(bp["blocks"][0]["id"], "oak_planks")
        self.assertEqual(bp["blocks"][0]["props"], {"facing": "north"})

    def test_multi_fence_json_extraction(self) -> None:
        raw = "先看一段说明：\n```json\n{bad json}\n```\n再来正确的：\n```json\n{\"name\":\"屋\",\"ops\":[{\"op\":\"set\",\"x\":0,\"y\":0,\"z\":0,\"block\":\"stone\"}]}\n```"
        obj = extract_json_object(raw)
        self.assertEqual(obj["name"], "屋")
        self.assertEqual(len(obj["ops"]), 1)


class TestLogWatcher(unittest.TestCase):
    def test_self_echo_with_prefix_and_not_secure_and_utf8_split_and_bad_port(self) -> None:
        with tempfile.NamedTemporaryFile("wb", suffix=".log", delete=False) as tf:
            p = Path(tf.name)
        try:
            lw = LogWatcher(p, chat_prefix="@ai", ignore_senders={"Xiaoyi"})
            # Split multi-byte UTF-8 Chinese line across two polls
            line1 = "[10:00:00] [Render thread/INFO]: [System] [CHAT] <Xiaoyi> @ai 自己说话\n".encode("utf-8")
            line2 = "[10:00:01] [Render thread/INFO]: [System] [CHAT] [Not Secure] <PlayerOne> 我被吓了一跳\n".encode("utf-8")
            line3 = "[10:00:02] [Server thread/INFO]: Started serving on 99999\n".encode("utf-8")
            line4_part1 = "[10:00:03] [Render thread/INFO]: [System] [CHAT] [Not Secure] <PlayerOne> @ai 你".encode("utf-8")
            line4_full = "[10:00:03] [Render thread/INFO]: [System] [CHAT] [Not Secure] <PlayerOne> @ai 你好呀\n".encode("utf-8")
            split_at = len(line4_part1) + 1  # mid UTF-8 byte sequence of '好'

            with open(p, "ab") as f:
                f.write(line1 + line2 + line3 + line4_full[:split_at])
            evs1 = lw.poll()
            self.assertEqual(evs1, [], f"Expected no events on ignored/tag/badport/incomplete line, got {evs1}")
            self.assertIsNone(lw.last_lan_port)

            with open(p, "ab") as f:
                f.write(line4_full[split_at:])
            evs2 = lw.poll()
            self.assertEqual(len(evs2), 1)
            self.assertEqual(evs2[0].kind, "chat")
            self.assertEqual(evs2[0].text, "你好呀")
        finally:
            p.unlink(missing_ok=True)


class TestConfigPersistence(unittest.TestCase):
    def test_atomic_save_validation_and_corrupt_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.json"
            cfg = CompanionConfig(
                model="gemini-4-carbon",
                effort="xhigh",  # invalid for Carbon -> should clamp to high
                panel_port=99999,  # invalid -> should clamp to 8780
                companion_mode="miner",
                voice_sfx_mode="animalese",
                survival_reflexes=False,
            )
            save_config(cfg, path=cfg_path)
            loaded = load_config(path=cfg_path)
            self.assertEqual(loaded.effort, "high")
            self.assertEqual(loaded.panel_port, 8780)
            self.assertEqual(loaded.companion_mode, "miner")
            self.assertEqual(loaded.voice_sfx_mode, "animalese")
            self.assertFalse(loaded.survival_reflexes)

            # Non-dict JSON recovery
            cfg_path.write_text("[1, 2, 3]", encoding="utf-8")
            recovered = load_config(path=cfg_path)
            self.assertEqual(recovered.companion_mode, "follow")
            self.assertTrue((Path(td) / "config.corrupt.bak").exists())


class TestMemoryStoreAndPlanner(unittest.TestCase):
    def test_notes_waypoints_double_chest_prompt_and_suggestions(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ms = MemoryStore(path=Path(td) / "mem.json")
            n1 = ms.add_note("基地旁边有大型铁矿洞穴", tag="矿点", importance=5)
            ms.add_note("村民交易书修补只要 12 绿宝石", tag="交易", importance=4)
            self.assertEqual(len(ms.list_notes()), 2)
            self.assertTrue(ms.delete_note(n1["id"]))
            self.assertEqual(len(ms.list_notes()), 1)
            ms.add_note("钻石矿脉在负五十八层", tag="钻石", importance=5)

            ms.set_waypoint("home", 12, 64, -30, "minecraft:overworld", tag="基地")
            ms.set_waypoint("nether_hub", 4, 70, 8, "minecraft:the_nether", tag="下界")
            self.assertEqual(ms.get_waypoint("home")["x"], 12.0)

            ms.upsert_chest(10, 64, 10, "minecraft:overworld", [{"name": "iron_ingot", "count": 12}], pair_x=11, pair_z=10)
            ms.upsert_chest(11, 64, 10, "minecraft:overworld", [{"name": "oak_planks", "count": 16}, {"name": "iron_ingot", "count": 5}], pair_x=10, pair_z=10)
            self.assertEqual(len(ms.list_chests()), 1)
            self.assertEqual(ms.total_item_counts()["iron_ingot"], 5)

            prompt_blk = ms.format_for_prompt(query="钻石在哪")
            self.assertIn("钻石", prompt_blk)
            self.assertIn("home", prompt_blk)

            sug = ms.compute_craft_suggestions(bot_inv=[{"name": "iron_ingot", "count": 4}, {"name": "oak_planks", "count": 8}])
            ids = [s["id"] for s in sug]
            self.assertTrue(any(s["can_craft"] for s in sug), f"Expected craftable suggestion, got {sug}")
            self.assertIn("shield", ids)

            # Reload from disk
            ms2 = MemoryStore(path=Path(td) / "mem.json")
            self.assertEqual(len(ms2.list_waypoints()), 2)
            self.assertEqual(len(ms2.list_notes()), 2)

    def test_recursive_craft_planner_and_cycle_guard(self) -> None:
        res = plan_craft("iron_pickaxe", 1, bot_inv={"iron_ingot": 3, "oak_log": 1})
        self.assertTrue(res["ok"], res)
        step_items = [(s["kind"], s["item"]) for s in res["steps"]]
        self.assertIn(("craft", "iron_pickaxe"), step_items)
        self.assertIn(("craft", "stick"), step_items)

        # Missing raw material returns ok=False cleanly
        miss = plan_craft("enchanting_table", 1, bot_inv={"stick": 4})
        self.assertFalse(miss["ok"])
        self.assertTrue(len(miss["missing"]) > 0)

        # Synthetic cycle in custom recipe list must terminate safely
        cyc = [
            {"id": "a", "type": "crafting_shapeless", "result": "minecraft:item_a", "count": 1, "ingredients": ["minecraft:item_b"]},
            {"id": "b", "type": "crafting_shapeless", "result": "minecraft:item_b", "count": 1, "ingredients": ["minecraft:item_a"]},
        ]
        res_cyc = plan_craft("item_a", 1, bot_inv={}, recipes=cyc, max_depth=6)
        self.assertFalse(res_cyc["ok"])


class TestAnimaleseAndMaterialDiffAndFastRouter(unittest.TestCase):
    def test_animalese_synth_finite_and_capped(self) -> None:
        pcm = synthesize_animalese_pcm("你好呀！这是一段很长的测试语音，看看会不会超过时长限制？嘿嘿！", persona="lively", mood="cheerful")
        self.assertEqual(pcm.dtype, np.float32)
        self.assertGreater(pcm.size, 0)
        self.assertLessEqual(pcm.size, int(SAMPLE_RATE * ANIMALESE_MAX_SEC))
        self.assertTrue(np.all(np.isfinite(pcm)))

    def test_material_diff_statuses(self) -> None:
        diff = compute_material_diff(
            materials=[
                {"id": "oak_planks", "zh": "橡木木板", "count": 10},
                {"id": "iron_ingot", "zh": "铁锭", "count": 5},
                {"id": "diamond", "zh": "钻石", "count": 2},
            ],
            bot_inv=[{"name": "oak_planks", "count": 6}, {"name": "iron_ingot", "count": 2}],
            chest_totals={"oak_planks": 4},
        )
        by_id = {d["id"]: d for d in diff}
        self.assertEqual(by_id["oak_planks"]["status"], "ok")
        self.assertEqual(by_id["iron_ingot"]["status"], "partial")
        self.assertEqual(by_id["diamond"]["status"], "missing")

    def test_fast_router_and_plan_aliases_and_fallback_url_guard(self) -> None:
        self.assertEqual(match_fast_bot_command("设家")[0]["action"], "set_home")
        self.assertEqual(match_fast_bot_command("回家")[0]["action"], "go_home")
        self.assertEqual(match_fast_bot_command("扫箱子")[0]["action"], "scan_chests")
        self.assertEqual(match_fast_bot_command("合成盾牌")[0]["action"], "recursive_craft")
        self.assertEqual(match_fast_bot_command("烧6铁")[0]["action"], "smelt")
        self.assertEqual(match_fast_bot_command("穿装备")[0]["action"], "equip_best")
        self.assertEqual(match_fast_bot_command("收菜")[0]["action"], "farm")
        self.assertEqual(match_fast_bot_command("切森语")[0]["mode"], "animalese")
        # v4.1 forest lumberjack fast commands
        cmd_f = match_fast_bot_command("去森林砍树")
        self.assertIsNotNone(cmd_f)
        self.assertEqual((cmd_f[0]["action"], cmd_f[0]["seek_forest"]), ("lumber", True))
        cmd_sp = match_fast_bot_command("帮我砍5棵云杉树")
        self.assertIsNotNone(cmd_sp)
        self.assertEqual((cmd_sp[0]["action"], cmd_sp[0]["count"], cmd_sp[0]["target"]), ("lumber", 5, "spruce"))
        cmd_rp = match_fast_bot_command("自动砍树捡树苗种树")
        self.assertIsNotNone(cmd_rp)
        self.assertEqual(cmd_rp[0]["action"], "lumber")
        # v4.2 combat fast commands
        self.assertEqual(match_fast_bot_command("清怪")[0]["action"], "clear_mobs")
        self.assertEqual(match_fast_bot_command("切弓")[0]["target"], "ranged")
        self.assertEqual(match_fast_bot_command("战神模式")[0]["target"], "auto")
        self.assertEqual(match_fast_bot_command("撤退")[0]["action"], "retreat")

        pr = PlanRunner()
        for macro_id in ("iron_tools", "forest_lumber", "lumber_forest", "sort_chests", "rest_home", "gear_up_iron", "tidy_base", "night_prep"):
            snap = pr.load_macro(macro_id)
            self.assertGreater(len(snap["steps"]), 0)

        self.assertTrue(_is_local_endpoint("http://127.0.0.1:11434/v1"))
        self.assertTrue(_is_local_endpoint("http://[::1]:11434/v1"))
        self.assertFalse(_is_local_endpoint("https://evil.example/?localhost"))
        self.assertFalse(_is_valid_http_url("file:///etc/passwd"))
        r, _c, ba, em = parse_full_envelope('好的 {"reply":"走","control":{},"bot_action":{"action":"follow"},"emote":"wave"}')
        self.assertEqual((r, ba.get("action"), em), ("走", "follow", "wave"))


class TestV42CombatBilibiliQuota(unittest.TestCase):
    def test_bilibili_bvid_links_and_ssrf_guard(self) -> None:
        self.assertEqual(extract_bvid("https://www.bilibili.com/video/BV1uv411q7Mv/?p=1"), "BV1uv411q7Mv")
        self.assertEqual(extract_bvid("BV1uv411q7Mv"), "BV1uv411q7Mv")
        self.assertIsNone(extract_bvid("https://example.com/not-bili"))

        sample = (
            "投影直链 https://example.org/pack/house.litematic "
            "网盘备份 https://pan.baidu.com/s/1AbCdEfG 提取码: k9x2 "
            "夸克 https://pan.quark.cn/s/98765432 密码：ab12"
        )
        parsed = extract_schematic_links(sample)
        self.assertEqual(parsed["direct_files"], ["https://example.org/pack/house.litematic"])
        self.assertEqual(len(parsed["cloud_links"]), 2)
        self.assertEqual(parsed["cloud_links"][0]["code"], "k9x2")
        self.assertEqual(parsed["cloud_links"][1]["code"], "ab12")

        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ValueError):
                download_direct_schematic("http://example.org/a.litematic", dest_dir=Path(td))
            with self.assertRaises(ValueError):
                download_direct_schematic("https://127.0.0.1/a.litematic", dest_dir=Path(td))
            with self.assertRaises(ValueError):
                download_direct_schematic("https://localhost:8080/a.schem", dest_dir=Path(td))

    def test_delta_state_prompting_saves_chars(self) -> None:
        bridge = BotBridge()
        base_state = {
            "connected": True,
            "username": "Xiaoyi",
            "mode": "follow",
            "hp": 20,
            "food": 20,
            "pos": {"x": 100, "y": 64, "z": -40},
            "dimension": "minecraft:overworld",
            "ownerName": "Player",
            "ownerDist": 2.5,
            "isNight": False,
            "isRaining": False,
            "guardEnabled": True,
            "inDeepDark": False,
            "mood": {"mood": "cheerful", "energy": 88},
            "nearbyMobs": [{"name": "zombie", "dist": 6}],
            "inventory": [{"name": "diamond_pickaxe", "count": 1}, {"name": "torch", "count": 32}],
            "activeTask": {"detail": "挖铁矿"},
            "reflex_stats": {"lastReflex": ""},
            "combat_stats": {"targetName": ""},
        }
        bridge.get_state = lambda max_age_sec=0.8: dict(base_state)  # type: ignore[method-assign]
        p1 = bridge.format_state_for_prompt(use_delta=True)
        self.assertTrue(p1.startswith("[BOT_STATE]"))

        p2 = bridge.format_state_for_prompt(use_delta=True)
        self.assertTrue(p2.startswith("[BOT_DELTA]"))
        self.assertLess(len(p2), len(p1) * 0.35)
        self.assertGreater(bridge.delta_chars_saved, 0)

        changed = dict(base_state, hp=14)
        bridge.get_state = lambda max_age_sec=0.8: changed  # type: ignore[method-assign]
        p3 = bridge.format_state_for_prompt(use_delta=True)
        self.assertIn("HP=14/20", p3)

    def test_quota_saver_config_validation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "cfg.json"
            c = CompanionConfig(quota_saver_mode="eco")
            save_config(c, path=p)
            self.assertEqual(load_config(path=p).quota_saver_mode, "eco")
            p.write_text(json.dumps({"quota_saver_mode": "invalid_mode"}), encoding="utf-8")
            self.assertEqual(load_config(path=p).quota_saver_mode, "balanced")


if __name__ == "__main__":
    unittest.main(verbosity=2)
