import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from video_studio.timeline_engine import NLEProjectState
from video_studio.color_grading import DEFAULT_COLOR_CONFIG


class TestPerClipColor(unittest.TestCase):
    def test_nle_clip_custom_color_lifecycle(self):
        proj = NLEProjectState()
        proj.reset_for_media(Path("sample.mp4"), 20.0)
        self.assertEqual(len(proj.clips), 1)
        self.assertFalse(proj.clips[0].get("custom_color", False))
        self.assertFalse(proj.has_timeline_cuts_or_clip_fx())

        proj.clips[0]["custom_color"] = True
        proj.clips[0]["color_config"] = {
            **DEFAULT_COLOR_CONFIG,
            "enabled": True,
            "brightness": 0.12,
            "contrast": 1.25,
            "preset": "custom",
        }
        self.assertTrue(proj.has_timeline_cuts_or_clip_fx())

        # Split preserves custom_color & deep-copies color_config
        right_idx = proj.split_clip_at(10.0)
        self.assertEqual(right_idx, 1)
        self.assertEqual(len(proj.clips), 2)
        self.assertTrue(proj.clips[0]["custom_color"])
        self.assertTrue(proj.clips[1]["custom_color"])
        self.assertAlmostEqual(proj.clips[1]["color_config"]["brightness"], 0.12)

        # Mutating clip 1 does not mutate clip 0
        proj.clips[1]["color_config"]["brightness"] = -0.2
        self.assertAlmostEqual(proj.clips[0]["color_config"]["brightness"], 0.12)

        # Duplicate preserves custom_color & deep-copies color_config
        dup_idx = proj.duplicate_clip(0)
        self.assertEqual(dup_idx, 1)
        self.assertTrue(proj.clips[1]["custom_color"])
        proj.clips[1]["color_config"]["contrast"] = 1.8
        self.assertAlmostEqual(proj.clips[0]["color_config"]["contrast"], 1.25)

    def test_filter_compositor_per_clip_color_chain(self):
        import io
        import tempfile
        from video_studio.filter_compositor import export_styled_video

        captured_cmds = []

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_p = Path(tmpdir)
            in_path = tmp_p / "in.mp4"
            out_path = tmp_p / "out.mp4"
            in_path.write_bytes(b"fake")

            class _FakeProc:
                def __init__(self, cmd, **_kw):
                    captured_cmds.append(cmd)
                    out_path.write_bytes(b"fake_out")
                    self.stdout = io.StringIO("out_time_us=1000000\nprogress=end\n")
                    self.stderr = MagicMock()
                    self.stderr.read.return_value = ""
                    self.returncode = 0

                def poll(self):
                    return self.returncode

                def wait(self):
                    return 0

            clips = [
                {
                    "id": "c1",
                    "src_start": 0.0,
                    "src_end": 5.0,
                    "tl_start": 0.0,
                    "speed": 1.0,
                    "volume": 1.0,
                    "muted": False,
                    "custom_color": True,
                    "color_config": {
                        **DEFAULT_COLOR_CONFIG,
                        "enabled": True,
                        "brightness": 0.15,
                        "contrast": 1.2,
                    },
                },
                {
                    "id": "c2",
                    "src_start": 5.0,
                    "src_end": 10.0,
                    "tl_start": 5.0,
                    "speed": 1.0,
                    "volume": 1.0,
                    "muted": False,
                    "custom_color": False,
                },
            ]

            global_color = {
                **DEFAULT_COLOR_CONFIG,
                "enabled": True,
                "saturation": 1.4,
            }

            with patch("video_studio.filter_compositor.subprocess.run", side_effect=OSError("no ffprobe")), \
                 patch("video_studio.filter_compositor.subprocess.Popen", side_effect=_FakeProc):
                out = export_styled_video(
                    video_path=in_path,
                    output_path=out_path,
                    color_config=global_color,
                    nle_clips=clips,
                    ffmpeg_exe="ffmpeg",
                )

            self.assertIsNotNone(out)
            self.assertEqual(len(captured_cmds), 1)
            cmd = captured_cmds[0]
            fc_idx = cmd.index("-filter_complex")
            fc = cmd[fc_idx + 1]
            # Both clips get their own [v_col_X] filter; global is NOT applied post-concat
            self.assertIn("[v_col_0]", fc)
            self.assertIn("[v_col_1]", fc)
            self.assertEqual(fc.count("[v_col_"), 4)  # 2 outputs + 2 inputs in filtergraph


if __name__ == "__main__":
    unittest.main()
