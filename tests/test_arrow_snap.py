import unittest
from ui_modules.studio_canvas import StudioCanvasMixin


class _DummyProject:
    def __init__(self, tracks):
        self._tracks = tracks
        self.undo_calls = 0

    def get_track_list(self, tkey):
        return self._tracks.get(tkey, [])

    def push_undo(self):
        self.undo_calls += 1


class _DummyStudio(StudioCanvasMixin):
    def __init__(self, tracks, selected=("V3", 0)):
        self.nle_project = _DummyProject(tracks)
        self.player_canvas_selected = selected
        self._snap_guide_x = False
        self._snap_guide_y = False
        self._snap_guide_clear_after_id = None
        self.render_calls = 0
        self.save_calls = 0
        self.scheduled = {}
        self._next_after_id = 1

    def _normalize_selection_ref(self, ref):
        return ref

    def _render_player_studio_canvas(self):
        self.render_calls += 1

    def _save_settings(self):
        self.save_calls += 1

    def after(self, delay_ms, callback):
        aid = f"after-{self._next_after_id}"
        self._next_after_id += 1
        self.scheduled[aid] = (delay_ms, callback)
        return aid

    def after_cancel(self, aid):
        self.scheduled.pop(aid, None)


class TestArrowSnap(unittest.TestCase):
    def test_snaps_to_center_when_approaching_and_sets_guide(self):
        studio = _DummyStudio({"V3": [{"x": 0.488, "y": 0.30}]})
        moved = studio._nudge_selected_element(0.005, 0.0)
        self.assertTrue(moved)
        item = studio.nle_project.get_track_list("V3")[0]
        self.assertEqual(item["x"], 0.50)
        self.assertEqual(item["y"], 0.30)
        self.assertTrue(studio._snap_guide_x)
        self.assertFalse(studio._snap_guide_y)
        self.assertIsNotNone(studio._snap_guide_clear_after_id)

    def test_can_leave_center_without_getting_stuck(self):
        studio = _DummyStudio({"V3": [{"x": 0.50, "y": 0.50}]})
        moved = studio._nudge_selected_element(0.005, 0.0)
        self.assertTrue(moved)
        item = studio.nle_project.get_track_list("V3")[0]
        self.assertEqual(item["x"], 0.505)
        self.assertEqual(item["y"], 0.50)
        self.assertFalse(studio._snap_guide_x)
        self.assertTrue(studio._snap_guide_y)

        # Continuing away from center should not snap back
        moved2 = studio._nudge_selected_element(0.005, 0.0)
        self.assertTrue(moved2)
        self.assertEqual(item["x"], 0.51)
        self.assertFalse(studio._snap_guide_x)

    def test_snaps_when_crossing_center_with_large_step(self):
        studio = _DummyStudio({"V3": [{"x": 0.48, "y": 0.52}]})
        studio._nudge_selected_element(0.05, -0.05)
        item = studio.nle_project.get_track_list("V3")[0]
        self.assertEqual(item["x"], 0.50)
        self.assertEqual(item["y"], 0.50)
        self.assertTrue(studio._snap_guide_x)
        self.assertTrue(studio._snap_guide_y)

    def test_guide_auto_clears_when_timer_fires(self):
        studio = _DummyStudio({"V3": [{"x": 0.495, "y": 0.25}]})
        studio._nudge_selected_element(0.005, 0.0)
        self.assertTrue(studio._snap_guide_x)
        aid = studio._snap_guide_clear_after_id
        self.assertIn(aid, studio.scheduled)
        renders_before = studio.render_calls
        _, cb = studio.scheduled[aid]
        cb()
        self.assertFalse(studio._snap_guide_x)
        self.assertFalse(studio._snap_guide_y)
        self.assertEqual(studio.render_calls, renders_before + 1)


if __name__ == "__main__":
    unittest.main()
