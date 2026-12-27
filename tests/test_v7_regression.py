"""v7.0 unit & regression tests: SkinManager, Block Atlas, EventBus SSE, TTS splitter, Partial Reply, Journal, HUD telemetry."""

from __future__ import annotations

import base64
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from agy_brain import extract_partial_reply
from audio_tts import split_tts_sentences
from hud import render_status_capsule
from mc_icons import McIconProvider
from memory_store import MemoryStore
from panel_server import EventBus
from skin_manager import SkinManager, validate_skin_png


class TestV7SkinManager(unittest.TestCase):
    def test_builtin_skins_exist_and_are_valid_64x64(self) -> None:
        mgr = SkinManager()
        skins = mgr.list_skins()
        ids = {s["id"] for s in skins}
        self.assertTrue({"mint_3d", "sakura_3d", "starry_3d"}.issubset(ids))
        for fname in ("xiaoyi_slim.png", "xiaoyi_sakura_slim.png", "xiaoyi_starry_slim.png"):
            p = ROOT_DIR / "assets" / "skins" / fname
            self.assertTrue(p.is_file(), f"Missing {p}")
            with Image.open(p) as im:
                self.assertEqual(im.size, (64, 64))

    def test_upload_and_delete_custom_skin_and_reject_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mgr = SkinManager(custom_dir=Path(td))
            im = Image.new("RGBA", (64, 64), (100, 180, 220, 255))
            buf = io.BytesIO()
            im.save(buf, format="PNG")
            b64 = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
            info = mgr.save_uploaded_skin("My Test Skin!", b64, model="slim")
            self.assertTrue(info["id"].startswith("custom:"))
            self.assertTrue(mgr.is_valid_variant(info["id"]))
            self.assertIsNone(mgr.get_custom_png("../secret.png"))
            self.assertIsNotNone(mgr.get_custom_png(info["url"].split("/")[-1]))
            self.assertTrue(mgr.delete_custom_skin(info["id"]))
            self.assertFalse(mgr.is_valid_variant(info["id"]))

    def test_validate_rejects_bad_dimensions(self) -> None:
        im = Image.new("RGBA", (128, 128), (0, 0, 0, 255))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        with self.assertRaises(ValueError):
            validate_skin_png(buf.getvalue())


class TestV7AtlasAndStreaming(unittest.TestCase):
    def test_block_atlas_procedural_fallback_and_real_jar(self) -> None:
        from unittest.mock import patch
        # Procedural fallback when no jar is found
        with patch("mc_icons.find_mc_client_jar", return_value=None):
            prov_fb = McIconProvider(jar_path=Path("Z:/nonexistent_mc.jar"))
            png_bytes, manifest = prov_fb.get_block_atlas()
            self.assertGreater(len(png_bytes), 500)
            self.assertEqual(manifest["grid"], 16)
            self.assertEqual(manifest["source"], "procedural")
            self.assertIn("grass_block", manifest["blocks"])
            with Image.open(io.BytesIO(png_bytes)) as im:
                self.assertEqual(im.size, (256, 256))
        # Real JAR auto-discovery (when present on host)
        prov_real = McIconProvider()
        png_r, man_r = prov_real.get_block_atlas()
        self.assertGreater(len(png_r), 500)
        self.assertIn("grass_block", man_r["blocks"])

    def test_event_bus_pub_sub_and_drop_oldest(self) -> None:
        bus = EventBus(max_queue=2)
        q = bus.subscribe()
        self.assertEqual(bus.subscriber_count(), 1)
        bus.publish("chat_delta", {"text": "1"})
        bus.publish("chat_delta", {"text": "2"})
        bus.publish("chat_delta", {"text": "3"})
        ev1 = q.get_nowait()
        ev2 = q.get_nowait()
        self.assertEqual(ev1[1]["text"], "2")
        self.assertEqual(ev2[1]["text"], "3")
        bus.unsubscribe(q)
        self.assertEqual(bus.subscriber_count(), 0)

    def test_extract_partial_reply_and_tts_splitter(self) -> None:
        self.assertEqual(extract_partial_reply('{"reply": "你好呀，我正准备'), "你好呀，我正准备")
        self.assertEqual(extract_partial_reply('```json\n{"reply":"走起！\\n挖矿去'), "走起！ 挖矿去")
        self.assertEqual(extract_partial_reply('{"other": 1'), "")

        parts = split_tts_sentences("太棒啦！我们已经找到铁矿了。现在回家做盾牌吧？")
        self.assertGreaterEqual(len(parts), 2)
        self.assertTrue(all(len(p) >= 4 for p in parts))


class TestV7JournalAndHud(unittest.TestCase):
    def test_adventure_journal_persists_and_injects_into_prompt(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "mem.json"
            ms = MemoryStore(p)
            ms.add_journal("build", "建成樱花凉亭", "共放置 148 个方块", pos={"x": 10, "y": 64, "z": -5})
            ms2 = MemoryStore(p)
            items = ms2.list_journal(10)
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["title"], "建成樱花凉亭")
            prompt_block = ms2.format_for_prompt("凉亭")
            self.assertIn("[ADVENTURE_JOURNAL]", prompt_block)
            self.assertIn("建成樱花凉亭", prompt_block)

    def test_hud_status_capsule_with_waveform_and_companion_line(self) -> None:
        im = render_status_capsule(
            "收音中", "20s", "Helium Med", "listening", "#34D399", 1.2,
            audio_level=0.72, companion_line="♥19/20 · 2.4m · 跟随中",
        )
        self.assertGreater(im.height, 45)
        self.assertGreater(im.width, 160)


if __name__ == "__main__":
    unittest.main()
