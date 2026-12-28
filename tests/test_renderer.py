"""Run with python -m unittest discover -s tests -p test_renderer.py -v."""

from copy import deepcopy
from importlib.util import find_spec
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

BASE = Path(__file__).resolve().parents[1]
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

# Keep the schema-only checks available when a host runs without the render stack.
if find_spec("PIL") and find_spec("numpy"):
    import renderer
else:
    renderer = None


def job_sample():
    return {
        "title": "画面怎么切换？",
        "category": "娱乐",
        "scenes": [
            {"headline": "看这里", "highlight": "先看", "text": "先看画面。"},
            {"headline": "听这里", "highlight": "再听", "text": "再听声音。"},
        ],
    }


class ExampleStructure(unittest.TestCase):
    def test_three_original_jobs(self):
        for filename, category in (
            ("tech", "科技"),
            ("sports", "体育"),
            ("arts", "娱乐"),
        ):
            with self.subTest(filename=filename):
                path = BASE / "examples" / (filename + ".json")
                data = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(data["category"], category)
                for key in ("title", "evidence", "rights"):
                    self.assertIsInstance(data[key], str)
                    self.assertTrue(data[key].strip())
                self.assertIsInstance(data["references"], list)
                self.assertIn(data["source"], data["references"])
                for link in data["references"]:
                    self.assertEqual(urlsplit(link).scheme, "https")
                    self.assertTrue(urlsplit(link).hostname)
                self.assertEqual(len(data["scenes"]), 5)
                for scene in data["scenes"]:
                    for key in ("headline", "highlight", "text", "visual"):
                        self.assertTrue(scene[key].strip())
                self.assertEqual(len({sc["visual"] for sc in data["scenes"]}), 5)
                if renderer:
                    renderer.validate_job(data)


@unittest.skipUnless(renderer, "Requires Pillow and numpy")
class RenderInput(unittest.TestCase):
    def test_reject_bad_input_before_audio_or_encoder(self):
        source = job_sample()
        invalid = [
            None,
            [],
            {},
            {**source, "scenes": []},
            {**source, "title": " "},
            {**source, "scenes": [None]},
            {**source, "scenes": source["scenes"] * 13},
        ]
        for key, value in (
            ("text", 1),
            ("text", ""),
            ("text", "？。！"),
            ("text", "我" * 251),
            ("headline", "题" * 41),
            ("visual", []),
        ):
            bad = deepcopy(source)
            bad["scenes"][0][key] = value
            invalid.append(bad)
        with (
            tempfile.TemporaryDirectory() as temp,
            patch.object(renderer, "get_ffmpeg") as encoder,
        ):
            folder = Path(temp)
            job = folder / "job.json"
            for i, data in enumerate(invalid):
                job.write_text(json.dumps(data), encoding="utf-8")
                with self.subTest(index=i), self.assertRaises(ValueError):
                    renderer.render(job, folder / "out")
            encoder.assert_not_called()
            self.assertFalse((folder / "out").exists())

    def test_empty_file_is_not_success(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "video.mp4").touch()
            with self.assertRaises(ValueError):
                renderer.verify(temp)

    def test_reject_overlapping_captions(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "captions.srt"
            path.write_text(
                "1\n00:00:00,000 --> 00:00:01,000\n甲\n\n"
                "2\n00:00:00,840 --> 00:00:02,000\n乙\n",
                encoding="utf-8",
            )
            pcm = renderer.np.full(32000, 500, dtype=renderer.np.int16)
            with self.assertRaisesRegex(ValueError, "字幕"):
                renderer._check_captions(path, 2.0, pcm)


@unittest.skipUnless(
    renderer and sys.platform == "win32", "Requires Windows, Pillow and numpy"
)
class LocalMovie(unittest.TestCase):
    def test_short_movie_and_tamper_detection(self):
        try:
            import win32com.client

            speaker = win32com.client.Dispatch("SAPI.SpVoice")
            languages = {
                k.strip().lstrip("0")
                for v in speaker.GetVoices()
                for k in v.GetAttribute("Language").split(";")
            }
        except Exception as error:
            self.skipTest(f"Local SAPI unavailable: {error}")
        if "804" not in languages:
            self.skipTest("No zh-CN desktop SAPI voice")
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            job = folder / "input.json"
            job.write_text(
                json.dumps(job_sample(), ensure_ascii=False), encoding="utf-8"
            )
            out = folder / "试播"
            result = renderer.render(job, out)
            for filename in ("video.mp4", "cover.jpg", "captions.srt"):
                self.assertGreater((out / filename).stat().st_size, 0)
            verified = renderer.verify(out)
            self.assertTrue(verified["ok"])
            self.assertEqual(verified, result["verification"])
            self.assertGreater(verified["frames"], 1)
            self.assertEqual(verified["cues"], 2)
            self.assertLess(
                abs(verified["audio_duration"] - verified["duration"]), 0.16
            )
            self.assertGreater(verified["audio_rms_db"], -60)
            path = out / "captions.srt"
            original = path.read_text(encoding="utf-8")
            self.assertIn("先看画面", original)
            path.write_text(
                original.replace("00:00:00,000", "00:00:00,500", 1), encoding="utf-8"
            )
            with self.assertRaisesRegex(ValueError, "字幕"):
                renderer.verify(out)
            path.write_text(original, encoding="utf-8")
            movie = out / "video.mp4"
            movie.write_bytes(movie.read_bytes()[:1000])
            with self.assertRaisesRegex(ValueError, "解码"):
                renderer.verify(out)


if __name__ == "__main__":
    unittest.main()
