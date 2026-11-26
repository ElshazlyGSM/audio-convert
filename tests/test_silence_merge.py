import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from video_studio.timeline_engine import NLEProjectState
from ui_modules.playback_sync import PlaybackSyncMixin


class SilenceMergeTests(unittest.TestCase):
    def setUp(self):
        self.nle = NLEProjectState()
        self.nle.reset_for_media(Path("video.mp4"), 60.0)

    def test_silence_removal_with_merge_into_single_clip(self):
        # 3 speech segments: 0-5s, 10-20s, 25-35s (silences cut out: 5-10s, 20-25s)
        keep_intervals = [(0.0, 5.0), (10.0, 20.0), (25.0, 35.0)]
        count = self.nle.apply_silence_cuts_to_timeline(
            keep_intervals,
            remove_silences=True,
            merge_result=True,
            is_ar=True,
        )
        # Should be merged into exactly 1 clip without cuts on the timeline
        self.assertEqual(count, 1)
        self.assertEqual(len(self.nle.clips), 1)

        merged_clip = self.nle.clips[0]
        self.assertTrue(merged_clip.get("is_compound"))
        self.assertEqual(len(merged_clip["sub_clips"]), 3)
        self.assertEqual(round(self.nle.total_duration, 1), 25.0)

        # Verify timeline to source mapping across the compound clip
        # At timeline 2.0s -> source 2.0s (in 1st sub-clip)
        _, sc, src_t = self.nle.timeline_to_source(2.0)
        self.assertAlmostEqual(src_t, 2.0, places=2)

        # At timeline 7.0s (5.0s + 2.0s into 2nd subclip) -> source 12.0s
        _, sc, src_t = self.nle.timeline_to_source(7.0)
        self.assertAlmostEqual(src_t, 12.0, places=2)

        # At timeline 17.0s (5.0s + 10.0s + 2.0s into 3rd subclip) -> source 27.0s
        _, sc, src_t = self.nle.timeline_to_source(17.0)
        self.assertAlmostEqual(src_t, 27.0, places=2)

        # Verify source to timeline mapping
        _, tl_t = self.nle.source_to_timeline(12.0)
        self.assertAlmostEqual(tl_t, 7.0, places=2)

    def test_silence_removal_without_merge(self):
        # When merge_result=False, should retain 3 separate clips
        keep_intervals = [(0.0, 5.0), (10.0, 20.0), (25.0, 35.0)]
        count = self.nle.apply_silence_cuts_to_timeline(
            keep_intervals,
            remove_silences=True,
            merge_result=False,
            is_ar=True,
        )
        self.assertEqual(count, 3)
        self.assertEqual(len(self.nle.clips), 3)
        self.assertFalse(self.nle.clips[0].get("is_compound", False))

    def test_join_all_clips_unifies_timeline(self):
        # Create fragmented timeline with 3 separate clips
        keep_intervals = [(0.0, 5.0), (10.0, 20.0), (25.0, 35.0)]
        self.nle.apply_silence_cuts_to_timeline(keep_intervals, remove_silences=True, merge_result=False)
        self.assertEqual(len(self.nle.clips), 3)

        # Merge all clips
        res_idx = self.nle.join_clips(list(range(len(self.nle.clips))))
        self.assertEqual(res_idx, 0)
        self.assertEqual(len(self.nle.clips), 1)
        self.assertTrue(self.nle.clips[0].get("is_compound"))
        self.assertEqual(len(self.nle.clips[0]["sub_clips"]), 3)

    def test_repeated_silence_cut_does_not_explode_subclips(self):
        # Simulate pressing "Cut Silences" 5 times in a row with 100 intervals on a 600s video
        self.nle.reset_for_media(Path("long.mp4"), 600.0)
        keep_intervals = [(i * 6.0, i * 6.0 + 4.0) for i in range(100)]
        for _ in range(5):
            count = self.nle.apply_silence_cuts_to_timeline(
                keep_intervals,
                remove_silences=True,
                merge_result=True,
                is_ar=True,
            )
            self.assertEqual(count, 1)
            self.assertEqual(len(self.nle.clips), 1)
            sub_clips = self.nle.clips[0]["sub_clips"]
            self.assertEqual(len(sub_clips), 100)
            self.assertTrue(all("sub_clips" not in sc for sc in sub_clips))
            self.assertAlmostEqual(self.nle.total_duration, 400.0, places=1)

    def test_split_compound_clip_inside_subclip_and_at_seam(self):
        # 3 segments: 0-5 (dur 5), 10-20 (dur 10), 25-35 (dur 10) => total 25s
        keep_intervals = [(0.0, 5.0), (10.0, 20.0), (25.0, 35.0)]
        self.nle.apply_silence_cuts_to_timeline(keep_intervals, remove_silences=True, merge_result=True)
        self.assertEqual(len(self.nle.clips), 1)

        # 1. Split at tl=7.0s (inside 2nd sub-clip 10-20s, at src=12.0s)
        res = self.nle.split_clip_at(7.0)
        self.assertEqual(res, 1)
        self.assertEqual(len(self.nle.clips), 2)
        self.assertAlmostEqual(self.nle.clips[0]["tl_dur"], 7.0, places=2)
        self.assertAlmostEqual(self.nle.clips[1]["tl_dur"], 18.0, places=2)
        self.assertAlmostEqual(self.nle.total_duration, 25.0, places=2)
        self.assertEqual(len(self.nle.clips[0]["sub_clips"]), 2)
        self.assertEqual(len(self.nle.clips[1]["sub_clips"]), 2)
        self.assertAlmostEqual(self.nle.clips[0]["sub_clips"][1]["src_end"], 12.0, places=2)
        self.assertAlmostEqual(self.nle.clips[1]["sub_clips"][0]["src_start"], 12.0, places=2)

        # 2. Split the left compound clip right at its seam boundary tl=5.02s
        res2 = self.nle.split_clip_at(5.02)
        self.assertEqual(res2, 1)
        self.assertEqual(len(self.nle.clips), 3)
        self.assertFalse(self.nle.clips[0].get("is_compound", False))
        self.assertAlmostEqual(self.nle.clips[0]["tl_dur"], 5.0, places=2)
        self.assertAlmostEqual(self.nle.total_duration, 25.0, places=2)

    def test_recompute_timeline_heals_stale_subclip_tl_dur(self):
        from ui_modules.playhead_engine import PlayheadSyncEngine

        self.nle.apply_silence_cuts_to_timeline([(0.0, 5.0), (10.0, 20.0), (25.0, 35.0)], remove_silences=True, merge_result=True)
        # Corrupt sub_clips[0]["tl_dur"] as happened in older split/saved sessions
        self.nle.clips[0]["sub_clips"][0]["tl_dur"] = 5.904
        self.nle.recompute_timeline()
        # recompute_timeline must heal sub_clips[0]["tl_dur"] to 5.0 so timeline_to_source & segments match
        self.assertAlmostEqual(self.nle.clips[0]["sub_clips"][0]["tl_dur"], 5.0, places=3)
        idx, _c, src = self.nle.timeline_to_source(7.0)
        segs = PlayheadSyncEngine.segments(self.nle)
        slot = next(i for i, (ix, c) in enumerate(segs) if ix == idx and c["tl_start"] <= 7.0 < c["tl_end"])
        self.assertAlmostEqual(segs[slot][1]["tl_start"] + (src - segs[slot][1]["src_start"]), 7.0, places=2)


class SeamlessPlaybackTests(unittest.TestCase):
    def test_seamless_seam_jump_does_not_pause_or_blank(self):
        class DummyApp(PlaybackSyncMixin):
            def __init__(self):
                self.nle_project = NLEProjectState()
                self.nle_project.reset_for_media(Path("test.mp4"), 60.0)
                self.media_player = MagicMock()
                self.media_player.get_state.return_value = 3  # Playing
                self.media_player.get_time.return_value = 5000
                self._preview_media_path = Path("test.mp4")
                self.input_path = Path("test.mp4")
                self.active_playback_clip_idx = 0
                self.vlc_instance = MagicMock()
                self._playhead_engine_inst = MagicMock()
                self._playhead_engine_inst.prepare_seek.return_value = (True, 10000)
                self._transport_waiting = False
                self._transport_running = False
                self._is_user_paused = False

            def _is_playing(self):
                return True

            def _edited_total_duration(self):
                return 60.0

            def _publish_position(self, tl):
                pass

            def _apply_active_clip_playback_fx(self, clip):
                pass

            def _prime_audio_tracks(self, tl, force=False):
                return True

            def apply_video_aspect_ratio(self):
                pass

            def apply_video_color_adjustments(self):
                pass

            def _refresh_play_button(self):
                pass

            def _update_run_state(self):
                pass

            def _schedule_playback_tick(self):
                pass

            def _pause_outputs(self):
                self._outputs_paused = True

            def _show_studio_canvas(self):
                self._canvas_shown = True

        app = DummyApp()
        app._outputs_paused = False
        app._canvas_shown = False

        # Simulate seam jump
        target_clip = {"file_path": "test.mp4", "src_start": 10.0, "src_end": 20.0, "tl_start": 5.0, "tl_end": 15.0}
        app._seek_transport(5.0, resume=True, force_seek=True, target_clip=target_clip, target_src=10.0, seamless=True)

        # In seamless mode, player MUST NOT be paused, canvas MUST NOT be blanked, and MUST NOT wait
        self.assertFalse(app._outputs_paused, "Seamless jump should not pause outputs")
        self.assertFalse(app._canvas_shown, "Seamless jump should not flash/show studio canvas")
        self.assertFalse(app._transport_waiting, "Seamless jump should not enter transport waiting state")
        # In-flight seek called directly
        app.media_player.set_time.assert_called_with(10000)

    def test_seek_does_not_jump_backward_on_stale_or_preroll_clock(self):
        from ui_modules.playhead_engine import PlayheadSyncEngine

        engine = PlayheadSyncEngine()
        nle = NLEProjectState()
        nle.reset_for_media(Path("video.mp4"), 60.0)
        # User seeks to tl=20.0s (src=20.0s)
        engine.prepare_seek(20.0, 20.0, True, 5000, force_seek=True, clip_idx=0)
        # First tick: player reports ready=True but stale/preroll clock at 19.0s (1s behind!)
        res = engine.tick(19000, True, 1.0, nle, 60.0, 20.0, presentation_ready=True)
        self.assertEqual(res.action, "SEEK_WAIT")
        self.assertAlmostEqual(res.tl_sec, 20.0, places=2)
        # Next tick: player reaches 20.02s -> advances smoothly from 20.02s
        res2 = engine.tick(20020, True, 1.0, nle, 60.0, 20.0, presentation_ready=True)
        self.assertEqual(res2.action, "ADVANCE")
        self.assertAlmostEqual(res2.tl_sec, 20.02, places=2)


class WaveformCompoundTests(unittest.TestCase):
    def test_compound_clip_waveform_skips_removed_silence(self):
        import tkinter as tk
        from ui_dialogs.nle_timeline_widget import DaVinciTimelinePanel

        root = tk.Tk()
        root.withdraw()
        try:
            nle = NLEProjectState()
            nle.reset_for_media(Path("video.mp4"), 30.0)
            # Keep 0-10s and 20-30s (silence 10-20s removed & merged)
            nle.apply_silence_cuts_to_timeline([(0.0, 10.0), (20.0, 30.0)], remove_silences=True, merge_result=True)

            panel = DaVinciTimelinePanel(
                root,
                nle,
                lambda: True,
                lambda t, r: None,
                lambda ref: None,
                lambda: None,
                lambda kind, t: None,
            )
            panel.pack(fill="both", expand=True)
            root.geometry("800x400")
            root.update_idletasks()

            # 300 peaks over 30s (10 peaks/sec): 0-10s = 1.0, 10-20s = 0.0 (silence!), 20-30s = 1.0
            peaks = [1.0] * 100 + [0.0] * 100 + [1.0] * 100
            panel.waveform_peaks = peaks
            panel.waveform_duration = 30.0

            # Capture polygon coordinates drawn on canvas
            drawn_polys = []
            orig_create_polygon = panel.canvas.create_polygon

            def spy_polygon(*args, **kwargs):
                if kwargs.get("fill") in ("#e2faeb", "#56695e"):
                    drawn_polys.append(args)
                return orig_create_polygon(*args, **kwargs)

            panel.canvas.create_polygon = spy_polygon
            panel.redraw()

            self.assertTrue(len(drawn_polys) >= 1, "Expected A1 waveform polygon to be drawn")
            pts = drawn_polys[-1][0] if len(drawn_polys[-1]) == 1 and isinstance(drawn_polys[-1][0], (list, tuple)) else drawn_polys[-1]
            self.assertTrue(len(pts) >= 8, f"Expected polygon points, got {len(pts)}")
            # pts is flat [x0, y0, x1, y1, ...] where first half is top_pts, second half is reversed bot_pts
            n_half = len(pts) // 4
            top_ys = [pts[i * 2 + 1] for i in range(n_half)]
            bot_ys = [pts[(len(pts) // 2) + i * 2 + 1] for i in range(n_half)]
            heights = [abs(b - t) for t, b in zip(reversed(bot_ys), top_ys)]
            # Every column should have non-zero height (> 1.5px) because the 10-20s silent region was cut out!
            self.assertTrue(len(heights) > 10 and all(h > 1.5 for h in heights), f"Found silent dip in merged waveform: min={min(heights) if heights else None}")
        finally:
            root.destroy()

    def test_zoomed_out_compound_waveform_spans_across_subclip_seams(self):
        import tkinter as tk
        from ui_dialogs.nle_timeline_widget import DaVinciTimelinePanel

        root = tk.Tk()
        root.withdraw()
        try:
            nle = NLEProjectState()
            nle.reset_for_media(Path("video.mp4"), 30.0)
            # Keep 0-5s and 10-15s (merged = 10s total)
            nle.apply_silence_cuts_to_timeline([(0.0, 5.0), (10.0, 15.0)], remove_silences=True, merge_result=True)

            panel = DaVinciTimelinePanel(
                root,
                nle,
                lambda: True,
                lambda t, r: None,
                lambda ref: None,
                lambda: None,
                lambda kind, t: None,
            )
            panel.pack(fill="both", expand=True)
            root.geometry("300x300")
            root.update_idletasks()

            # 300 peaks (10 peaks/sec over 30s):
            # 0.0-4.9s = 1.0, 4.9-5.0s (quiet padding tail) = 0.0, 5.0-10.0s (cut) = 0.0, 10.0-15.0s = 1.0
            peaks = [1.0] * 49 + [0.0] * 51 + [1.0] * 50 + [0.0] * 150
            panel.waveform_peaks = peaks
            panel.waveform_duration = 30.0

            drawn_polys = []
            orig_create_polygon = panel.canvas.create_polygon

            def spy_polygon(*args, **kwargs):
                if kwargs.get("fill") in ("#e2faeb", "#56695e"):
                    drawn_polys.append(args)
                return orig_create_polygon(*args, **kwargs)

            panel.canvas.create_polygon = spy_polygon
            panel.redraw()

            self.assertTrue(len(drawn_polys) >= 1)
            pts = drawn_polys[-1][0] if len(drawn_polys[-1]) == 1 and isinstance(drawn_polys[-1][0], (list, tuple)) else drawn_polys[-1]
            n_half = len(pts) // 4
            top_ys = [pts[i * 2 + 1] for i in range(n_half)]
            bot_ys = [pts[(len(pts) // 2) + i * 2 + 1] for i in range(n_half)]
            heights = [abs(b - t) for t, b in zip(reversed(bot_ys), top_ys)]
            zero_cols = sum(1 for h in heights if h <= 1.5)
            self.assertLessEqual(zero_cols, 2, f"Too many silent-looking columns at seam when zoomed out: {zero_cols}")
        finally:
            root.destroy()

    def test_snap_ignores_internal_compound_seams(self):
        import tkinter as tk
        from ui_dialogs.nle_timeline_widget import DaVinciTimelinePanel

        root = tk.Tk()
        root.withdraw()
        try:
            nle = NLEProjectState()
            nle.reset_for_media(Path("video.mp4"), 30.0)
            # 2 merged segments: 0-5s and 10-15s -> internal seam at tl=5.0s, total=10.0s
            nle.apply_silence_cuts_to_timeline([(0.0, 5.0), (10.0, 15.0)], remove_silences=True, merge_result=True)

            panel = DaVinciTimelinePanel(
                root,
                nle,
                lambda: True,
                lambda t, r: None,
                lambda ref: None,
                lambda: None,
                lambda kind, t: None,
            )
            panel.pack(fill="both", expand=True)
            root.geometry("800x400")
            root.update_idletasks()
            panel.snap_enabled = True

            # Dragging near tl=5.03s (right next to internal seam 5.0s) should NOT snap to 5.0s!
            snapped, guide = panel._snap_time(5.03, ignore_ref="playhead")
            self.assertIsNone(guide)
            self.assertAlmostEqual(snapped, 5.03, places=3)

            # Dragging near real end tl=9.98s SHOULD snap to 10.0s
            snapped_end, guide_end = panel._snap_time(9.98, ignore_ref="playhead")
            self.assertAlmostEqual(guide_end, 10.0, places=2)
            self.assertAlmostEqual(snapped_end, 10.0, places=2)
        finally:
            root.destroy()

    def test_zoom_out_compresses_timeline_below_viewport_width(self):
        import tkinter as tk
        from ui_dialogs.nle_timeline_widget import DaVinciTimelinePanel

        root = tk.Tk()
        root.withdraw()
        try:
            nle = NLEProjectState()
            nle.reset_for_media(Path("video.mp4"), 120.0)
            panel = DaVinciTimelinePanel(
                root,
                nle,
                lambda: True,
                lambda t, r: None,
                lambda ref: None,
                lambda: None,
                lambda kind, t: None,
            )
            panel.pack(fill="both", expand=True)
            root.geometry("800x400")
            root.update()

            vw_fit, tot_px_fit = panel._viewport_metrics()
            self.assertAlmostEqual(tot_px_fit, vw_fit, places=1)

            # Zoom out with wheel / step_zoom down to 0.25x
            for _ in range(10):
                panel.step_zoom(1.0 / 1.25)
            self.assertAlmostEqual(panel.zoom_factor, 0.25, places=2)
            vw_out, tot_px_out = panel._viewport_metrics()
            self.assertLess(tot_px_out, vw_out * 0.5)
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
