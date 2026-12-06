"""Core tests.  Run:  python -m unittest discover -s tests -v"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import captions, highlights, media, render, roman  # noqa: E402
from src.pipeline import sanitize_options  # noqa: E402


def _words(text: str, start: float = 0.0, step: float = 0.4):
    out, t = [], start
    for w in text.split():
        out.append({"start": round(t, 2), "end": round(t + step * 0.8, 2), "word": w})
        t += step
    return out


class CaptionTests(unittest.TestCase):
    def test_ass_color(self):
        self.assertEqual(captions.ass_color("#FFE500"), "&H0000E5FF")
        self.assertEqual(captions.ass_color("#000000", 0x80), "&H80000000")

    def test_chunking_breaks_on_pauses_and_sentences(self):
        words = _words("one two three four. five") + [{"start": 10, "end": 10.3, "word": "later"}]
        chunks = captions.chunk_words(words, 3)
        self.assertEqual([len(c) for c in chunks], [3, 1, 1, 1])

    def test_every_style_builds(self):
        words = _words("no way bro that was actually insane!", start=5)
        for key in captions.STYLES:
            ass = captions.build_ass(words, 4.0, 10.0, 1080, 1920, key)
            self.assertIn("[Events]", ass, key)
            self.assertIn("Dialogue:", ass, key)
            self.assertNotIn("{\\pos", ass.split("[Events]")[0])

    def test_words_outside_clip_are_dropped_and_shifted(self):
        words = _words("aaa bbb ccc ddd", start=0, step=2)
        ass = captions.build_ass(words, 3.9, 6.5, 1080, 1920, "minimal", uppercase=False)
        self.assertIn("ccc", ass)
        self.assertNotIn("aaa", ass)
        self.assertIn("0:00:00.10", ass)  # ccc starts at 4.0 -> 0.1 s into the clip

    def test_anchor_position_for_split(self):
        ass = captions.build_ass(_words("hello there"), 0, 2, 1080, 1920, "bold", anchor_y=768)
        self.assertIn("\\pos(540,768)", ass)


class RomanTests(unittest.TestCase):
    def test_common_sentence(self):
        text = "यार क्या हो रहा है भाई ये तो कमाल हो गया।"
        out = " ".join(roman.romanize_word(w) for w in text.split())
        self.assertEqual(out, "yaar kya ho raha hai bhai ye to kamaal ho gaya.")

    def test_schwa_deletion_and_spelling(self):
        cases = {"समझना": "samajhna", "करना": "karna", "रहना": "rehna", "कमल": "kamal",
                 "दोस्त": "dost", "ख़बर": "khabar", "क़िस्मत": "qismat", "हँसना": "hansna",
                 "लड़की": "larki", "जल्दी": "jaldi", "ज़रूर": "zaroor", "वक़्त": "waqt"}
        for dev, expected in cases.items():
            self.assertEqual(roman.romanize_word(dev), expected, dev)

    def test_leaves_other_scripts_alone(self):
        self.assertEqual(roman.romanize_word("Hello!"), "Hello!")
        self.assertEqual(roman.romanize_word("یار"), "یار")
        self.assertEqual(roman.romanize_word("(नहीं?)"), "(nahi?)")

    def test_script_detection(self):
        self.assertTrue(roman.has_devanagari([{"word": "यार"}]))
        self.assertTrue(roman.has_arabic_script([{"word": "یار"}]))
        self.assertFalse(roman.has_arabic_script([{"word": "yaar"}]))


class HighlightTests(unittest.TestCase):
    def test_picks_loud_moment(self):
        dur = 300
        loud = np.full(dur, -30.0, dtype=np.float32)
        loud[200:205] = -5.0
        clips = highlights.find_highlights(dur, loud, np.zeros(1), [], num_clips=2, target_len=20)
        self.assertEqual(len(clips), 2)
        best = clips[0]
        self.assertLessEqual(best["start"], 200)
        self.assertGreaterEqual(best["end"], 204)

    def test_no_overlap_and_lengths(self):
        dur = 600
        rng = np.random.default_rng(1)
        loud = rng.normal(-25, 3, dur).astype(np.float32)
        words = _words(" ".join(["word"] * 1200), start=1, step=0.45)
        clips = highlights.find_highlights(dur, loud, rng.random(dur), words, num_clips=5, target_len=30)
        self.assertEqual(len(clips), 5)
        spans = sorted((c["start"], c["end"]) for c in clips)
        for (a1, b1), (a2, _) in zip(spans, spans[1:]):
            self.assertLessEqual(b1, a2)
        for a, b in spans:
            self.assertTrue(15 <= b - a <= 42, (a, b))

    def test_hype_words_score(self):
        f = highlights.per_second_features(10, np.zeros(10), np.zeros(10),
                                           [{"start": 5.1, "end": 5.4, "word": "insane!"}])
        self.assertGreater(f["hype"][5], f["hype"][0])

    def test_short_video(self):
        clips = highlights.find_highlights(12.0, np.zeros(12), np.zeros(12), [], 3, 30)
        self.assertEqual(len(clips), 1)
        self.assertEqual((clips[0]["start"], clips[0]["end"]), (0.0, 12.0))


class LayoutTests(unittest.TestCase):
    def test_fit_box_stays_inside(self):
        for box in ({"x": 0.9, "y": 0.9, "w": 0.1, "h": 0.1}, {"x": 0, "y": 0, "w": 1, "h": 1},
                    {"x": 0.4, "y": 0.0, "w": 0.05, "h": 0.6}):
            w, h, x, y = render._fit_box(box, 1920, 1080, 1080 / 768)
            self.assertTrue(0 <= x and x + w <= 1920 and 0 <= y and y + h <= 1080, (w, h, x, y))
            self.assertAlmostEqual(w / h, 1080 / 768, delta=0.02)

    def test_build_filter_all_layouts(self):
        for layout in ("original", "crop", "blur", "split"):
            graph, w, h, anchor = render.build_filter(layout, 3840, 2160, {"split_ratio": 0.4})
            self.assertTrue(graph.endswith("[v]"))
            self.assertEqual((w, h), (1920, 1080) if layout == "original" else (1080, 1920))
            self.assertEqual(anchor is not None, layout == "split")

    def test_sanitize_options(self):
        o = sanitize_options({"num_clips": 99, "layout": "bogus", "language": "UR",
                              "cam_box": {"x": 0.9, "y": 0.9, "w": 0.5, "h": 0.5},
                              "captions": {"style": "neon", "highlight": "red"}})
        self.assertEqual(o["num_clips"], 20)
        self.assertEqual(o["layout"], "crop")
        self.assertEqual(o["language"], "ur")
        self.assertLessEqual(o["cam_box"]["x"] + o["cam_box"]["w"], 1.0 + 1e-9)
        self.assertEqual(o["captions"]["style"], "neon")
        self.assertIsNone(o["captions"]["highlight"])


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg not installed")
class RenderSmokeTest(unittest.TestCase):
    """Renders every layout from a synthetic letterboxed video."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.src = os.path.join(cls.tmp, "src.mp4")
        subprocess.run([
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc2=size=1280x540:rate=30:duration=6",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=6",
            "-vf", "pad=1280:720:0:90:black", "-c:v", "libx264", "-preset", "ultrafast",
            "-c:a", "aac", "-shortest", cls.src,
        ], check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_probe_and_bars(self):
        info = media.probe(self.src)
        self.assertEqual((info["width"], info["height"]), (1280, 720))
        self.assertTrue(info["has_audio"])
        crop = media.detect_bars(self.src, info["duration"], 1280, 720)
        self.assertIsNotNone(crop)
        self.assertAlmostEqual(crop["h"], 540, delta=8)

    def test_render_layouts_with_captions(self):
        crop = {"x": 0, "y": 90, "w": 1280, "h": 540}
        words = _words("this is a caption test", start=0.5)
        for layout in ("original", "crop", "blur", "split"):
            _, w, h, anchor = render.build_filter(layout, 1280, 540, {})
            ass = os.path.join(self.tmp, f"{layout}.ass")
            with open(ass, "w", encoding="utf-8") as f:
                f.write(captions.build_ass(words, 1.0, 4.0, w, h, "bold", anchor_y=anchor))
            out = os.path.join(self.tmp, f"{layout}.mp4")
            render.render_clip(self.src, 1.0, 4.0, out, layout, 1280, 540,
                               {"cam_box": {"x": 0.1, "y": 0.1, "w": 0.3, "h": 0.3}}, ass, True, crop)
            info = media.probe(out)
            self.assertEqual((info["width"], info["height"]), (w, h), layout)
            self.assertAlmostEqual(info["duration"], 3.0, delta=0.25)

    def test_urdu_script_captions_with_bundled_font(self):
        from src.pipeline import FONTS_DIR, URDU_FONT
        words = [{"start": 0.2 + i * 0.4, "end": 0.5 + i * 0.4, "word": w} for i, w in enumerate("یار یہ تو کمال ہے".split())]
        ass = os.path.join(self.tmp, "urdu.ass")
        with open(ass, "w", encoding="utf-8") as f:
            f.write(captions.build_ass(words, 0, 3, 1080, 1920, "bold", font=URDU_FONT))
        out = os.path.join(self.tmp, "urdu.mp4")
        render.render_clip(self.src, 0, 3, out, "crop", 1280, 720, {}, ass, True, None, FONTS_DIR)
        self.assertEqual(media.probe(out)["height"], 1920)


if __name__ == "__main__":
    unittest.main()
