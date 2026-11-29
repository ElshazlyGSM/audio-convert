import unittest
from pathlib import Path
from video_studio.timeline_engine import NLEProjectState
from ui_modules.studio_canvas import StudioCanvasMixin


class _DummyVar:
    def __init__(self, val=""):
        self._val = val

    def get(self):
        return self._val

    def set(self, val):
        self._val = val


class _DummyStudioForKF(StudioCanvasMixin):
    def __init__(self):
        self.nle_project = NLEProjectState()
        self.nle_project.reset_for_media(Path("dummy.mp4"), 30.0)
        # Create two clips with a gap between them: [0..10] and [15..25]
        self.nle_project.clips = [
            {
                "id": "c1",
                "name": "Clip 1",
                "src_start": 0.0,
                "src_end": 10.0,
                "tl_start": 0.0,
                "speed": 1.0,
                "custom_transform": False,
                "zoom": 1.0,
                "pan_x": 0.0,
                "pan_y": 0.0,
                "rotation": 0.0,
                "flip_h": False,
            },
            {
                "id": "c2",
                "name": "Clip 2",
                "src_start": 10.0,
                "src_end": 20.0,
                "tl_start": 15.0,
                "speed": 1.0,
                "custom_transform": False,
                "zoom": 1.0,
                "pan_x": 0.0,
                "pan_y": 0.0,
                "rotation": 0.0,
                "flip_h": False,
            },
        ]
        self.nle_project.recompute_timeline(pack_gaps=False)
        self.video_branding_config = {
            "video_zoom": 1.0,
            "video_pan_x": 0.0,
            "video_pan_y": 0.0,
            "video_rotation": 0.0,
            "video_flip_h": False,
            "video_clamp_edges": True,
            "video_keyframes": [],
        }
        self.nle_playhead_sec = 0.0
        self.player_canvas_selected = ("clip", 1)
        self._cached_player_frame = None
        self.media_width = 1920
        self.media_height = 1080
        self.trim_aspect_var = _DummyVar("original")
        self._ready_composed_video = None

    def push_app_undo(self, *_args, **_kwargs):
        pass

    def _sync_transform_sliders_from_state(self):
        pass

    def _save_settings(self):
        pass

    def _refresh_master_export_summary(self):
        pass

    def _render_player_studio_canvas(self):
        pass


class TestClipKeyframesFollow(unittest.TestCase):
    def test_keyframe_links_to_clip_and_moves_with_it(self):
        st = _DummyStudioForKF()
        # Stand at 18.0s (3.0s inside Clip 2 which starts at 15.0s)
        st.nle_playhead_sec = 18.0
        st._toggle_transform_keyframe("zoom")

        c2 = st.nle_project.clips[1]
        self.assertTrue(c2["custom_transform"])
        self.assertEqual(len(c2["keyframes"]), 1)
        self.assertAlmostEqual(c2["keyframes"][0]["time"], 3.0, places=3)
        self.assertEqual(st.video_branding_config["video_keyframes"], [])

        # Move Clip 2 from 15.0s to 22.0s; local keyframe stays 3.0s -> timeline time becomes 25.0s
        st.nle_project.move_clip_to_time(1, 22.0)
        moved_c2 = st.nle_project.clips[1]
        self.assertAlmostEqual(moved_c2["tl_start"], 22.0, places=3)
        self.assertAlmostEqual(moved_c2["keyframes"][0]["time"], 3.0, places=3)
        self.assertAlmostEqual(moved_c2["tl_start"] + moved_c2["keyframes"][0]["time"], 25.0, places=3)

    def test_no_keyframe_added_in_empty_gap(self):
        st = _DummyStudioForKF()
        st.nle_playhead_sec = 12.5  # inside gap [10..15]
        st._toggle_transform_keyframe("zoom")
        self.assertEqual(st.video_branding_config["video_keyframes"], [])
        self.assertFalse(st.nle_project.clips[0]["custom_transform"])
        self.assertFalse(st.nle_project.clips[1]["custom_transform"])

    def test_split_clip_slices_and_shifts_keyframes(self):
        proj = NLEProjectState()
        proj.reset_for_media(Path("dummy.mp4"), 20.0)
        proj.clips[0]["custom_transform"] = True
        proj.clips[0]["keyframes"] = [
            {"time": 2.0, "zoom": 1.2, "channels": ["zoom"]},
            {"time": 8.0, "zoom": 1.6, "channels": ["zoom"]},
        ]
        right_idx = proj.split_clip_at(5.0)
        self.assertEqual(right_idx, 1)
        left_kfs = proj.clips[0]["keyframes"]
        right_kfs = proj.clips[1]["keyframes"]
        self.assertTrue(any(abs(k["time"] - 2.0) < 1e-3 for k in left_kfs))
        self.assertFalse(any(k["time"] > 5.01 for k in left_kfs))
        self.assertTrue(any(abs(k["time"] - 3.0) < 1e-3 for k in right_kfs))


if __name__ == "__main__":
    unittest.main()
