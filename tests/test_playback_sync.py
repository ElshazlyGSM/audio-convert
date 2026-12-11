import unittest
from types import SimpleNamespace
from unittest.mock import patch

from ui_modules.playhead_engine import PlayheadSyncEngine
from ui_modules.playback_sync import PlaybackSyncMixin
from video_studio.timeline_engine import NLEProjectState


def clip(start=0, end=10, tl=0, speed=1, **extra):
    duration = (end - start) / speed
    return dict(src_start=start, src_end=end, tl_start=tl, tl_end=tl + duration,
                tl_dur=duration, speed=speed, **extra)


class PreviewPlayer:
    def __init__(self):
        self.equalizer = None

    def get_rate(self):
        return 1.0

    def set_rate(self, _rate):
        pass

    def set_equalizer(self, equalizer):
        self.equalizer = equalizer

    def audio_set_mute(self, _muted):
        pass

    def audio_set_volume(self, _volume):
        pass

    def audio_set_delay(self, _delay):
        pass


class PreviewApp(PlaybackSyncMixin):
    def __init__(self):
        self.media_player = PreviewPlayer()
        self.nle_project = SimpleNamespace(track_enabled={"A1": True}, clips=[])
        self.active_playback_clip_idx = 0
        self.volume_var = SimpleNamespace(get=lambda: 100)
        self.boost_gain_var = SimpleNamespace(get=lambda: 0.0)
        self.enhancement_key = "Podcast voice"
        self.enhancement_var = SimpleNamespace(get=lambda: "صوت بودكاست")

    def selected_playback_speed(self):
        return 1.0

    def selected_enhancement(self):
        return self.enhancement_key

    def _is_a1_shifted(self):
        return False


class AudioPreviewTests(unittest.TestCase):
    def test_arabic_preset_uses_canonical_equalizer_mapping(self):
        class Equalizer:
            def __init__(self):
                self.bands = {}

            def set_preamp(self, _value):
                pass

            def set_amp_at_index(self, index, value):
                self.bands[index] = value

        app = PreviewApp()
        with patch("ui_modules.playback_sync.vlc", SimpleNamespace(AudioEqualizer=Equalizer)):
            app._apply_active_clip_playback_fx()

        self.assertEqual(app.media_player.equalizer.bands, {0: -2.0, 4: 3.0, 5: 5.0, 6: 4.0})


class ClockTests(unittest.TestCase):
    def setUp(self):
        self.engine = PlayheadSyncEngine()
        self.project = SimpleNamespace(clips=[clip()], total_duration=10)

    def tick(self, ms, tl=0, ready=True, playing=True, speed=1):
        return self.engine.tick(ms, playing, speed, self.project,
                                self.project.total_duration, tl, ready)

    def test_buffering_never_times_out_into_motion(self):
        self.engine.prepare_seek(4, 4, True, 1000)
        with patch('ui_modules.playhead_engine.time.monotonic', return_value=1e10):
            for ms in (-1, 0, 1000, 3990, 4000, 4500):
                result = self.tick(ms, 4, ready=False)
                self.assertEqual((result.action, result.tl_sec), ('SEEK_WAIT', 4))

    def test_no_prediction_ahead_of_output(self):
        for _ in range(100):
            self.assertEqual(self.tick(1234, 1.234).tl_sec, 1.234)

    def test_zero_is_a_valid_ready_frame(self):
        self.engine.prepare_seek(0, 0, True, -1)
        self.assertEqual(self.tick(0).action, 'ADVANCE')

    def test_stall_freezes_instead_of_extrapolating(self):
        self.tick(2000, 2)
        self.assertEqual(self.tick(-1, 2, ready=False).tl_sec, 2)
        self.assertEqual(self.tick(2400, 2, playing=False).tl_sec, 2)

    def test_distinct_millisecond_seek_is_not_deduplicated(self):
        self.engine.prepare_seek(5, 5, True, 0)
        self.assertTrue(self.engine.prepare_seek(5.001, 5.001, True, 0)[0])
        self.assertEqual(self.engine.seek_target_ms, 5001)

    def test_only_identical_pending_request_is_deduplicated(self):
        self.engine.prepare_seek(5, 5, True, 0)
        self.assertFalse(self.engine.prepare_seek(5, 5, True, 0)[0])
        self.assertTrue(self.engine.prepare_seek(6, 5, True, 0)[0])

    def test_legacy_stale_time_cannot_ack_seek(self):
        self.engine.prepare_seek(5, 5, True, 5000)
        for _ in range(5):
            self.assertEqual(self.tick(5000, 5, ready=None).action, 'SEEK_WAIT')

    def test_clip_speed_mapping(self):
        self.project.clips = [clip(10, 20, 3, 2)]
        self.assertEqual(self.tick(14000, 4, speed=3).tl_sec, 5)

    def test_cut_does_not_happen_40ms_early(self):
        self.project.clips = [clip(0, 1), clip(5, 6, 1)]
        self.assertEqual(self.tick(970, .97).action, 'ADVANCE')
        result = self.tick(1000, .99)
        self.assertEqual((result.action, result.tl_sec, result.target_seek_ms), ('CLIP_SEAM', 1, 5000))

    def test_adjacent_timeline_cut_skips_removed_source_range(self):
        self.project.clips = [clip(10, 11, 0), clip(15, 16, 1)]
        result = self.tick(11000, .99)
        self.assertEqual(result.action, "CLIP_SEAM")
        self.assertEqual(result.target_seek_ms, 15000)
        self.assertEqual(result.tl_sec, 1)
        self.assertEqual(self.engine.active_clip_idx, 1)

    def test_removed_source_range_inside_timeline_gap_stays_silent(self):
        self.project.clips = [clip(10, 11, 0), clip(15, 16, 2)]
        result = self.tick(11000, .99)
        self.assertEqual(result.action, "GAP_ENTER")
        self.assertTrue(self.engine.in_gap)
        self.assertEqual(result.tl_sec, 1)

    def test_contiguous_cut_does_not_flush_audio(self):
        self.project.clips = [clip(0, 1), clip(1, 2, 1)]
        result = self.tick(1017, .99)
        self.assertIsNone(result.target_seek_ms)
        self.assertEqual(result.tl_sec, 1.017)

    def test_gap_exit_never_skips_clip_start_on_slow_ui(self):
        self.project.clips = [clip(0, 1), clip(3, 4, 2)]
        self.engine.enter_gap(1, 1)
        self.engine.gap_last_wall_ts = 10
        with patch('ui_modules.playhead_engine.time.monotonic', return_value=12):
            result = self.tick(1000, 1)
        self.assertEqual((result.action, result.tl_sec, result.src_sec), ('GAP_EXIT', 2, 3))

    def test_gap_pause_resets_wall_clock(self):
        self.engine.enter_gap(1, 0)
        self.engine.on_pause(1, 1)
        self.assertFalse(self.engine.in_gap)

    def test_merged_clip_subsegments(self):
        parent = clip(0, 7)
        parent['sub_clips'] = [clip(0, 1), clip(5, 7, speed=2)]
        self.project.clips = [parent]
        result = self.tick(1000, .99)
        self.assertEqual(result.target_seek_ms, 5000)
        self.assertEqual(self.tick(6000, 1).tl_sec, 1.5)

    def test_repeated_source_clip_uses_active_occurrence(self):
        self.project.clips = [clip(0, 2), clip(0, 2, 2)]
        self.engine.active_clip_idx = 1
        self.assertEqual(self.tick(1000, 3).tl_sec, 3)

    def test_half_open_boundaries_preserve_short_gaps(self):
        project = NLEProjectState()
        project.clips = [clip(0, 1), clip(2, 3, 1.003)]
        self.assertIsNotNone(project.timeline_to_source(.999)[1])
        self.assertIsNone(project.timeline_to_source(1.001)[1])
        self.assertEqual(project.timeline_to_source(1.003)[2], 2)

    def test_prepare_seek_force_seek_bypasses_same_request(self):
        self.engine.prepare_seek(10.0, 30.0, True, 10000, clip_idx=1)
        need_seek, target = self.engine.prepare_seek(10.0, 30.0, True, 10000, force_seek=False, clip_idx=1)
        self.assertFalse(need_seek)
        need_seek_forced, target_forced = self.engine.prepare_seek(10.0, 30.0, True, 10000, force_seek=True, clip_idx=1)
        self.assertTrue(need_seek_forced)
        self.assertEqual(target_forced, 30000)

    def test_different_files_never_treated_as_contiguous(self):
        self.project.clips = [clip(0, 10, 0, file_path='a.mp4'), clip(10, 20, 10, file_path='b.mp4')]
        result = self.tick(10010, 9.99)
        self.assertEqual(result.action, "CLIP_SEAM")
        self.assertEqual(result.target_seek_ms, 10000)


if __name__ == '__main__':
    unittest.main()
