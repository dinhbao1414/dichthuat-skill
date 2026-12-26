"""python -X utf8 -m unittest scripts/test_make_series.py"""

import argparse
import contextlib
import io
import json
from pathlib import Path
from itertools import count
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ingest_source
import make_series as ms
from PIL import Image

SERIES = {"name": "テスト", "mapping": {"北京": "東京"}, "places": {"room": "indoors in a Tokyo flat, daytime"}, "chars": {
    "mio": {"name": "Todo Mio", "label": "藤堂 みお", "voice": "冥鳴ひまり:14:1.12", "look": "a young Japanese woman",
            "outfits": {"coat": "beige coat", "doctor": "white coat"}},
    "ren": {"name": "Jinguji Ren", "label": "神宮寺 れん", "voice": "青山龍星:13", "look": "a Japanese man",
            "outfits": {"suit": "black suit"}}}}
SHOTS = [f"{i * 3} room {'mio.doctor' if i % 2 else 'mio,ren'}|Close-up number {i} of {{mio}} speaking." for i in range(10)]
TAP = "\n".join(["[lines]", "#1-2 mio|こんにちは。|Xin chào.|こんにちは。", "5-6 ren|はい。|Vâng.", "[shots]", *SHOTS,
                 "[music]", "0 longing", "#3 comedy"])
CUES = [{"id": 1, "a": 1, "b": 2, "zh": "你"}, {"id": 2, "a": 2, "b": 3, "zh": "好"}, {"id": 3, "a": 5, "b": 6, "zh": "是"}]


SHADE = count(1)                                            # every stand-in picture gets its own colour


class MakeSeries(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        ms.write(self.work / "series.json", SERIES)
        ms.write(self.work / "Tap01" / "cues.json", {"seconds": 30, "cues": CUES})
        self.tap(TAP)
        self.calls = []

    def tap(self, text):
        ms.write(self.work / "tap01.txt", text)

    def build(self):
        with contextlib.redirect_stdout(io.StringIO()):
            return ms.build(ms.Series(self.work), [1])

    def images(self, redo=None, bad=()):
        """Run the image step with a stand-in generator; returns the scenes it drew per call."""
        episodes, self.calls = self.build(), []
        r = ms.Runner(ms.Series(self.work), episodes, argparse.Namespace(proxies=None, redo=redo))
        bad = list(bad)

        def script(log, name, *args, check=True):
            if name != "muse2api_images":
                return ""
            args = [str(a) for a in args]
            only = [b for a, b in zip(args, args[1:]) if a == "--scene"]
            for plan in (Path(a) for a in args if a.endswith("dg-veo3-plan.json")):
                for s in ms.read(plan)["scenes"]:
                    if only and s["id"] not in only:
                        continue
                    self.calls.append(f"{plan.parent.name[:8]}/{s['id']}")
                    n = next(SHADE)
                    out = plan.parent / "illustrations-dg" / f"scene-{s['id']}.png"
                    out.parent.mkdir(exist_ok=True)
                    if s["id"] in bad and plan.parent.name == "Tap01":
                        bad.remove(s["id"])
                        out.write_bytes((plan.parent / s["references"][0]["path"]).read_bytes())
                    else:
                        Image.new("RGB", (1280, 720), (n % 256, n // 256, 0)).save(out, compress_level=1)
            return ""
        r.script = script
        with contextlib.redirect_stdout(io.StringIO()):
            r.images()
        return self.calls

    def test_build(self):
        ep = self.build()[0]
        out = ms.read(self.work / "Tap01" / "episode.json")
        self.assertEqual(out["lines"][0]["zh"], "你好")
        self.assertEqual(out["voices"]["mio"], {"name": "冥鳴ひまり", "style": 14, "speed": 1.12, "pitch": 0})
        self.assertIn("Todo Mio (a young Japanese woman, white coat)", ep["shots"][1]["prompt"])
        self.assertIn("Setting: indoors in a Tokyo flat", ep["shots"][1]["prompt"])
        self.assertEqual(ep["music"], [(0.0, "longing"), (5.0, "comedy")])

    def test_errors_name_the_line(self):
        self.tap(TAP.replace("5-6 ren", "5-6 bob").replace("3 room mio.doctor", "3 roof mio.doctor", 1).replace("comedy", "funny"))
        with self.assertRaises(ms.Problem) as e:
            self.build()
        for part in ("tap01.txt:3: unknown speaker 'bob'", "unknown place 'roof'", "unknown mood 'funny'"):
            self.assertIn(part, str(e.exception))

    def test_source_names_are_rejected(self):
        self.tap(TAP.replace("はい。", "北京です。"))
        with self.assertRaises(ms.Problem):
            self.build()

    def test_images_resume_and_redraw_only_changes(self):
        first = self.images()
        self.assertEqual(len([c for c in first if c.startswith("Tap01")]), 10)
        self.assertEqual(len(first), 13)                       # plus three character sheets
        self.assertEqual(self.images(), [])
        self.tap(TAP.replace("number 4", "number four"))
        self.assertEqual(self.images(), ["Tap01/05"])
        self.assertEqual(self.images(redo=["1:7"]), ["Tap01/07"])
        self.assertEqual(len(list((self.work / "Tap01" / "old").glob("*.png"))), 2)

    def test_reference_copies_are_redrawn(self):
        calls = self.images(bad=["03"])
        self.assertEqual(calls.count("Tap01/03"), 2)

    def test_overview_shows_every_scene(self):
        self.images()
        r = ms.Runner(ms.Series(self.work), self.build(), argparse.Namespace(proxies=None, redo=None))
        sheets = r.overview()
        self.assertEqual([p.name for p in sheets], ["overview-1.jpg"])
        with Image.open(sheets[0]) as im:
            self.assertEqual(im.size, (1980, 111))             # ten scenes, one row

    def test_cues(self):
        frame = lambda t, text: {"t": t, "items": [{"text": text, "y": 670}, {"text": "水印水印", "y": 50}]}
        ocr = [frame(i / 2, "你好吗" if i < 4 else "我很好" if i < 8 else "再见了") for i in range(12)]
        asr = [{"a": 0, "b": 2, "text": "你好嘛"}, {"a": 9, "b": 10, "text": "等一下"}]
        cues = ingest_source.build_cues(ocr, asr, 1000)
        self.assertEqual([c["zh"] for c in cues], ["你好吗", "我很好", "再见了", "等一下"])
        self.assertTrue(cues[3]["asr"])
        self.assertEqual(ingest_source.number_list("1-3,5"), [1, 2, 3, 5])


if __name__ == "__main__":
    unittest.main()
