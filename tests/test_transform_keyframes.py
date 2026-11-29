import subprocess
import unittest
from pathlib import Path

from video_studio.aspect_ratios import (
    build_aspect_ratio_filter,
    interpolate_transform_keyframes,
    interpolate_transform_keyframes_full,
    normalize_transform_keyframes,
    render_transformed_pil_frame,
    slice_keyframes_for_clip,
)


class TestTransformKeyframes(unittest.TestCase):
    def test_normalize_sorts_clamps_and_dedups(self):
        raw = [
            {"time": 3.0, "zoom": 9.0, "pan_x": 0.2, "pan_y": -0.1, "ease": "linear"},
            {"time": 1.0, "zoom": 1.0, "pan_x": 0.0, "pan_y": 0.0},
            {"time": 1.005, "zoom": 1.5, "pan_x": 0.1, "pan_y": 0.0},
        ]
        kfs = normalize_transform_keyframes(raw)
        self.assertEqual(len(kfs), 2)
        self.assertEqual(kfs[0]["time"], 1.005)
        self.assertEqual(kfs[0]["zoom"], 1.5)
        self.assertEqual(kfs[1]["time"], 3.0)
        self.assertEqual(kfs[1]["zoom"], 4.0)
        self.assertEqual(kfs[1]["ease"], "linear")

    def test_interpolate_linear_and_smooth(self):
        kfs_lin = [
            {"time": 1.0, "zoom": 1.0, "pan_x": 0.0, "pan_y": 0.0, "ease": "linear"},
            {"time": 3.0, "zoom": 2.0, "pan_x": 0.4, "pan_y": -0.2, "ease": "linear"},
        ]
        self.assertEqual(interpolate_transform_keyframes(kfs_lin, 0.0), (1.0, 0.0, 0.0))
        self.assertEqual(interpolate_transform_keyframes(kfs_lin, 5.0), (2.0, 0.4, -0.2))
        z, px, py = interpolate_transform_keyframes(kfs_lin, 2.0)
        self.assertAlmostEqual(z, 1.5, places=4)
        self.assertAlmostEqual(px, 0.2, places=4)
        self.assertAlmostEqual(py, -0.1, places=4)

        kfs_smooth = [
            {"time": 0.0, "zoom": 1.0, "pan_x": 0.0, "pan_y": 0.0, "ease": "smooth"},
            {"time": 2.0, "zoom": 2.0, "pan_x": 0.0, "pan_y": 0.0, "ease": "smooth"},
        ]
        z_quarter, _, _ = interpolate_transform_keyframes(kfs_smooth, 0.5)
        # smoothstep(0.25) = 0.15625 -> zoom = 1.15625
        self.assertAlmostEqual(z_quarter, 1.15625, places=4)

    def test_slice_keyframes_for_clip(self):
        global_kfs = [
            {"time": 5.0, "zoom": 1.0, "pan_x": 0.0, "pan_y": 0.0, "ease": "linear"},
            {"time": 7.0, "zoom": 2.0, "pan_x": 0.2, "pan_y": 0.0, "ease": "linear"},
        ]
        clip1 = slice_keyframes_for_clip(global_kfs, clip_tl_start=0.0, clip_tl_dur=6.0, speed=1.0)
        self.assertAlmostEqual(clip1[0]["zoom"], 1.0, places=3)
        self.assertAlmostEqual(clip1[-1]["zoom"], 1.5, places=3)

        clip2 = slice_keyframes_for_clip(global_kfs, clip_tl_start=6.0, clip_tl_dur=4.0, speed=1.0)
        self.assertAlmostEqual(clip2[0]["zoom"], 1.5, places=3)
        self.assertAlmostEqual(clip2[1]["time"], 1.0, places=3)
        self.assertAlmostEqual(clip2[1]["zoom"], 2.0, places=3)

    def test_ffmpeg_animated_keyframe_filter_runs(self):
        sample = Path("test_autoplay.mp4")
        if not sample.exists():
            self.skipTest("test_autoplay.mp4 not present")
        kfs = [
            {"time": 0.5, "zoom": 1.0, "pan_x": 0.0, "pan_y": 0.0, "ease": "smooth"},
            {"time": 1.5, "zoom": 2.0, "pan_x": 0.2, "pan_y": -0.1, "ease": "smooth"},
            {"time": 3.0, "zoom": 2.0, "pan_x": 0.2, "pan_y": -0.1, "ease": "smooth"},
            {"time": 4.0, "zoom": 1.0, "pan_x": 0.0, "pan_y": 0.0, "ease": "smooth"},
        ]
        for fit_mode in ("crop", "blur", "pad"):
            f_str, ow, oh = build_aspect_ratio_filter(
                target_ratio="original",
                fit_mode=fit_mode,
                in_w=320,
                in_h=240,
                input_label="0:v",
                output_label="v_out",
                video_transform={"keyframes": kfs, "clamp_edges": True, "flip_h": False},
            )
            self.assertEqual((ow, oh), (320, 240))
            res = subprocess.run(
                ["ffmpeg", "-y", "-i", str(sample), "-filter_complex", f_str, "-map", "[v_out]", "-f", "null", "-"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, msg=f"FFmpeg failed for {fit_mode}: {res.stderr[-400:]}")

    def test_multi_zoom_in_out_within_clip_and_across_clips(self):
        # Multiple zoom-in and zoom-out cycles within one clip:
        # 0.5s(1.0) -> 1.5s(1.8) -> 2.5s(1.0) -> 3.5s(2.4) -> 4.5s(1.0)
        kfs = [
            {"time": 0.5, "zoom": 1.0, "pan_x": 0.0, "pan_y": 0.0, "ease": "smooth"},
            {"time": 1.5, "zoom": 1.8, "pan_x": 0.15, "pan_y": -0.1, "ease": "smooth"},
            {"time": 2.5, "zoom": 1.0, "pan_x": 0.0, "pan_y": 0.0, "ease": "smooth"},
            {"time": 3.5, "zoom": 2.4, "pan_x": -0.2, "pan_y": 0.1, "ease": "linear"},
            {"time": 4.5, "zoom": 1.0, "pan_x": 0.0, "pan_y": 0.0, "ease": "linear"},
        ]
        # Before first keyframe -> holds 1.0
        self.assertEqual(interpolate_transform_keyframes(kfs, 0.2), (1.0, 0.0, 0.0))
        # First zoom-in peak
        z1, px1, py1 = interpolate_transform_keyframes(kfs, 1.5)
        self.assertAlmostEqual(z1, 1.8, places=4)
        self.assertAlmostEqual(px1, 0.15, places=4)
        # Back out to 1.0
        self.assertEqual(interpolate_transform_keyframes(kfs, 2.5), (1.0, 0.0, 0.0))
        # Second zoom-in peak
        z2, px2, _ = interpolate_transform_keyframes(kfs, 3.5)
        self.assertAlmostEqual(z2, 2.4, places=4)
        self.assertAlmostEqual(px2, -0.2, places=4)
        # Halfway zooming back out (linear from 2.4 -> 1.0 = 1.7)
        z_mid, _, _ = interpolate_transform_keyframes(kfs, 4.0)
        self.assertAlmostEqual(z_mid, 1.7, places=4)
        # Back out to 1.0 and held after
        self.assertEqual(interpolate_transform_keyframes(kfs, 4.5), (1.0, 0.0, 0.0))
        self.assertEqual(interpolate_transform_keyframes(kfs, 6.0), (1.0, 0.0, 0.0))

        # Test FFmpeg filter with multi-zoom in/out across multiple target ratios
        sample = Path("test_autoplay.mp4")
        if sample.exists():
            for ratio in ("16:9", "9:16"):
                f_str, ow, oh = build_aspect_ratio_filter(
                    target_ratio=ratio,
                    fit_mode="crop",
                    in_w=320,
                    in_h=240,
                    input_label="0:v",
                    output_label="v_out",
                    video_transform={"keyframes": kfs, "clamp_edges": True, "flip_h": False},
                )
                self.assertTrue(ow > 0 and oh > 0)
                res = subprocess.run(
                    ["ffmpeg", "-y", "-i", str(sample), "-filter_complex", f_str, "-map", "[v_out]", "-f", "null", "-"],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(res.returncode, 0, msg=f"FFmpeg failed for {ratio}: {res.stderr[-400:]}")

    def test_timeline_panel_redraw_with_keyframes_preserves_playhead(self):
        import tkinter as tk
        from ui_dialogs.nle_timeline_widget import DaVinciTimelinePanel
        from video_studio.timeline_engine import NLEProjectState

        nle = NLEProjectState()
        nle.clips = [
            {
                "id": "c1",
                "source": "clip1.mp4",
                "start": 0.0,
                "end": 5.0,
                "tl_start": 0.0,
                "tl_end": 5.0,
                "custom_transform": True,
                "keyframes": [
                    {"time": 0.5, "zoom": 1.0, "pan_x": 0.0, "pan_y": 0.0},
                    {"time": 2.0, "zoom": 1.8, "pan_x": 0.1, "pan_y": 0.0},
                    {"time": 4.0, "zoom": 1.0, "pan_x": 0.0, "pan_y": 0.0},
                ],
            },
            {
                "id": "c2",
                "source": "clip2.mp4",
                "start": 0.0,
                "end": 5.0,
                "tl_start": 5.0,
                "tl_end": 10.0,
                "custom_transform": True,
                "keyframes": [
                    {"time": 1.0, "zoom": 1.5, "pan_x": -0.1, "pan_y": 0.0},
                    {"time": 3.5, "zoom": 1.0, "pan_x": 0.0, "pan_y": 0.0},
                ],
            },
        ]
        nle.recompute_timeline()

        root = tk.Tk()
        root.withdraw()
        try:
            root.video_branding_config = {
                "video_keyframes": [
                    {"time": 1.0, "zoom": 1.0},
                    {"time": 2.5, "zoom": 1.4},
                    {"time": 4.5, "zoom": 1.0},
                ]
            }
            panel = DaVinciTimelinePanel(
                root,
                nle,
                lambda: True,
                lambda *a: None,
                lambda *a: None,
                lambda: None,
                lambda *a: None,
            )
            panel.set_playhead(2.25)
            panel.redraw()
            self.assertIsNotNone(panel._playhead_line_id)
            self.assertIsNotNone(panel._playhead_cap_id)
            self.assertEqual(panel.canvas.itemcget(panel._playhead_line_id, "state"), "normal")
        finally:
            root.destroy()

    def test_rotation_interpolation_pil_and_ffmpeg(self):
        from PIL import Image

        kfs = normalize_transform_keyframes([
            {"time": 0.5, "rotation": 0.0, "ease": "linear", "channels": ["rotation"]},
            {"time": 2.5, "rotation": 90.0, "ease": "linear", "channels": ["rotation"]},
            {"time": 4.0, "rotation": -45.0, "ease": "linear", "channels": ["rotation"]},
        ])
        z, px, py, rot = interpolate_transform_keyframes_full(kfs, 1.5, 1.0, 0.0, 0.0, 0.0)
        self.assertAlmostEqual(z, 1.0, places=3)
        self.assertAlmostEqual(px, 0.0, places=3)
        self.assertAlmostEqual(py, 0.0, places=3)
        self.assertAlmostEqual(rot, 45.0, places=3)

        # Slice rotation keyframes across clips
        sliced = slice_keyframes_for_clip(kfs, clip_tl_start=1.0, clip_tl_dur=2.0, speed=1.0)
        self.assertAlmostEqual(sliced[0]["rotation"], 22.5, places=2)
        self.assertAlmostEqual(sliced[-1]["rotation"], 45.0, places=2)

        # Pillow preview rendering with rotation
        img = Image.new("RGB", (320, 240), (200, 80, 40))
        out_im = render_transformed_pil_frame(img, 320, 240, fit_mode="crop", zoom=1.0, rotation=30.0)
        self.assertEqual(out_im.size, (320, 240))

        # FFmpeg static and animated rotation filters
        sample = Path("test_autoplay.mp4")
        if sample.exists():
            for vt in (
                {"zoom": 1.2, "pan_x": 0.05, "pan_y": 0.0, "rotation": 25.0, "clamp_edges": True, "flip_h": False},
                {"zoom": 1.0, "keyframes": kfs, "clamp_edges": True, "flip_h": False},
            ):
                f_str, ow, oh = build_aspect_ratio_filter(
                    target_ratio="9:16",
                    fit_mode="blur",
                    in_w=320,
                    in_h=240,
                    input_label="0:v",
                    output_label="v_out",
                    video_transform=vt,
                )
                self.assertEqual((ow, oh), (540, 960))
                res = subprocess.run(
                    ["ffmpeg", "-y", "-t", "1.0", "-i", str(sample), "-filter_complex", f_str, "-map", "[v_out]", "-f", "null", "-"],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(res.returncode, 0, msg=f"FFmpeg rotation failed: {res.stderr[-400:]}")


if __name__ == "__main__":
    unittest.main()
