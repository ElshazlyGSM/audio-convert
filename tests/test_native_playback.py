"""Opt-in integration tests against the real decoder (no user media required).

CLIPCRAFT_NATIVE_TESTS=1 py -3.12 -m unittest discover -s tests -v
Null outputs test clock/decoder/transport behaviour, not speaker/display latency.
"""
import os
from pathlib import Path
import subprocess
import time
import unittest

from convert import boost_audio_filters
from video_studio import media_backend as backend
from video_studio.timeline_engine import NLEProjectState, FastVideoPreviewProvider
from ui_modules.playback_sync import PlaybackSyncMixin
from test_playback_sync import clip

ROOT = Path(__file__).resolve().parents[1]
MEDIA = ROOT / 'scratch' / 'sync-test-60fps.mp4'


class Var:
    def __init__(self, value): self.value = value
    def get(self): return self.value
    def set(self, value): self.value = value


class Harness(PlaybackSyncMixin):
    def __init__(self):
        self.input_path = MEDIA
        self.loaded_media_path = None
        self.vlc_instance = backend.Instance()
        self.vlc_instance.media_player_new = self.new_player
        self.media_player = self.new_player()
        self.nle_project = NLEProjectState()
        self.nle_project.clips = [clip(0, 12)]
        self.nle_project.source_path_str = str(MEDIA)
        self.nle_playhead_sec = 0
        self.playback_tick = None
        self.media_duration = 12
        self.timeline_var = Var(0)
        self.speed_var = Var('1.00x')
        self.volume_var = Var(80)
        self.boost_gain_var = Var(0)
        self.enhancement_var = Var('Off')
        self.callbacks = {}
        self.next_callback = 0

    def new_player(self):
        p = backend.MediaPlayer(audio_output='null', video_output='null')
        self.vlc_instance.players.append(p)
        return p

    def after(self, ms, callback):
        self.next_callback += 1
        self.callbacks[self.next_callback] = callback
        return self.next_callback

    def after_cancel(self, token): self.callbacks.pop(token, None)
    def _ensure_vlc_player(self): pass
    def _edited_total_duration(self): return max(c['tl_end'] for c in self.nle_project.clips)
    def _current_timeline_seconds(self): return self.nle_playhead_sec
    def _refresh_timeline_text(self, **kw): pass
    def _update_run_state(self): pass
    def _show_studio_canvas(self): pass
    def _show_vlc_surface(self): pass
    def _render_player_studio_canvas(self): pass
    def _request_fast_preview_frame(self, *a, **kw): pass
    def apply_video_aspect_ratio(self): pass
    def apply_video_color_adjustments(self): pass
    def _attach_vlc_subtitles_if_available(self): pass
    def _sync_transform_sliders_from_state(self): pass
    def text(self, key): return key

    def pump(self, seconds=.2, until=None):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self._schedule_playback_tick()
            if until and until():
                return True
            time.sleep(.008)
        return False

    def close(self): self.vlc_instance.release()


@unittest.skipUnless(os.environ.get('CLIPCRAFT_NATIVE_TESTS') == '1', 'opt-in native integration')
class NativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not MEDIA.exists():
            MEDIA.parent.mkdir(exist_ok=True)
            ffmpeg = next((ROOT / 'tools').rglob('ffmpeg.exe'))
            subprocess.run([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i',
                            'testsrc2=size=320x180:rate=60:duration=12', '-f', 'lavfi',
                            '-i', 'sine=frequency=880:sample_rate=48000:duration=12',
                            '-c:v', 'libx264', '-preset', 'ultrafast', '-g', '600',
                            '-keyint_min', '600', '-sc_threshold', '0', '-c:a', 'aac',
                            str(MEDIA)], check=True)

    def setUp(self): self.app = Harness()
    def tearDown(self): self.app.close()

    def start(self, target=0):
        self.app._seek_transport(target, resume=True)
        self.assertTrue(self.app.pump(5, lambda: not self.app._transport_waiting))
        self.assertTrue(self.app.pump(2, lambda: self.app.nle_playhead_sec > target + .03))

    def test_cold_start_and_pause_do_not_run_early(self):
        self.app._seek_transport(7.123, resume=True)
        while self.app._transport_waiting:
            self.assertEqual(self.app.nle_playhead_sec, 7.123)
            if self.app.pump(5, lambda: not self.app._transport_waiting): break
            self.fail('decoder did not prepare')
        self.app.pump(.3)
        self.app.pause_playback()
        paused = self.app.nle_playhead_sec
        time.sleep(.05)
        self.assertAlmostEqual(self.app.media_player.snapshot().seconds, paused, delta=.002)
        self.assertEqual(len(self.app.callbacks), 0)

    def test_repeated_pause_resume_and_exact_seek(self):
        for target in (1.123, 9.456, .137, 4.001, 4.017, 4.018, 8.777):
            self.start(target)
            self.assertAlmostEqual(self.app.nle_playhead_sec, target + .05, delta=.08)
            self.app.pause_playback()
            self.app.play_source_file()
            self.assertTrue(self.app.pump(5, lambda: not self.app._transport_waiting))
            self.app.pause_playback()

    def test_latest_rapid_seek_wins(self):
        for target in (10.3, .4, 8.1, 1.2, 9.7, 3.141):
            self.app._seek_transport(target, resume=True)
            self.assertLessEqual(len(self.app.callbacks), 1)
        self.assertTrue(self.app.pump(5, lambda: not self.app._transport_waiting))
        self.app.pump(.1)
        self.assertAlmostEqual(self.app.nle_playhead_sec, 3.241, delta=.08)

    def test_paused_native_seek_is_within_one_frame(self):
        for target in (9.877, 1.001, 1.017, 7.999):
            self.app._seek_transport(target, resume=False)
            deadline = time.monotonic() + 5
            while not self.app.media_player.snapshot().ready and time.monotonic() < deadline:
                time.sleep(.005)
            snap = self.app.media_player.snapshot()
            self.assertTrue(snap.ready)
            self.assertLessEqual(abs(snap.seconds - target), 1/60 + .001)

    def test_media_clock_matches_ui_at_different_rates(self):
        for speed in (.5, 1, 2):
            self.app.speed_var.set(f'{speed}x')
            self.start(2)
            errors = []
            for _ in range(30):
                self.app.pump(.01)
                snap = self.app.media_player.snapshot()
                errors.append(abs(snap.seconds - self.app.nle_playhead_sec))
                self.assertLess(abs(snap.av_sync), .06)
            # Tk is single-threaded and can be delayed by other widgets; the
            # playhead must catch the authoritative decoder clock on next tick.
            self.assertLess(max(errors), .06)
            self.app.pause_playback()

    def test_auxiliary_audio_is_prepared_before_master_starts(self):
        self.app.nle_project.audio_items = [dict(start_sec=0, end_sec=12, audio_path=str(MEDIA))]
        self.app._seek_transport(6, resume=True)
        self.assertTrue(self.app._transport_waiting)
        self.assertFalse(self.app.media_player.snapshot().playing)
        self.assertTrue(self.app.pump(5, lambda: not self.app._transport_waiting))
        self.app.pump(.3)
        a = self.app.aux_audio_player.snapshot()
        m = self.app.media_player.snapshot()
        self.assertLess(abs(a.seconds - m.seconds), .06)
        self.app.pause_playback()
        self.assertFalse(self.app.aux_audio_player.is_playing())

    def test_seek_from_gap_resumes_video(self):
        self.app.nle_project.clips = [clip(0, 1), clip(5, 7, 2)]
        self.app._seek_transport(1.2, resume=True)
        self.app.pump(.1)
        self.assertTrue(self.app.playhead_engine.in_gap)
        self.app._seek_transport(2.1)
        self.assertTrue(self.app.pump(5, lambda: not self.app._transport_waiting))
        self.app.pump(.1)
        self.assertFalse(self.app.playhead_engine.in_gap)
        self.assertGreater(self.app.nle_playhead_sec, 2.1)

    def test_adjacent_cut_skips_removed_media_while_playing(self):
        self.app.nle_project.clips = [clip(0, .5, 0), clip(5, 7, .5)]
        self.app.nle_project.clips[-1]["tl_end"] = 2.5
        self.app._seek_transport(.35, resume=True)
        self.assertTrue(self.app.pump(5, lambda: not self.app._transport_waiting))
        # Wait through the edit. The source clock must jump from .5 s to 5 s;
        # timeline playback continues smoothly at the half-second cut.
        self.assertTrue(self.app.pump(5, lambda: self.app.nle_playhead_sec > .65))
        snap = self.app.media_player.snapshot()
        self.assertGreaterEqual(snap.seconds, 5)
        self.assertGreater(self.app.nle_playhead_sec, .65)
        self.assertLess(self.app.nle_playhead_sec, .85)
        self.app.pause_playback()

    def test_stop_during_seek_cannot_restart_later(self):
        self.app._seek_transport(9.345, resume=True)
        self.app.stop_playback()
        self.app.pump(.2)
        self.assertFalse(self.app._is_playing())
        self.assertEqual(self.app.nle_playhead_sec, 0)
        self.assertEqual(len(self.app.callbacks), 0)

    def test_mastering_gain_and_limiter_update_during_playback(self):
        player = backend.AudioMasteringPlayer(audio_output="null")
        media = backend.Media(MEDIA)
        media.audio_only = True

        def wait_for_peak(low, high, after=0.0):
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                snap = player.snapshot()
                self.assertIsNone(snap.error)
                peak = player.peak_db()
                if snap.playing and snap.seconds > after and low < peak < high:
                    return snap.seconds
                time.sleep(.02)
            self.fail(f"Peak did not reach ({low}, {high}) dBFS while playing")

        try:
            player.set_media(media)
            player.set_filters(boost_audio_filters(0, False, "Off", 0, 0, 12))
            player.play()
            original = wait_for_peak(-20, -16)
            player.set_filters(boost_audio_filters(25, False, "Off", 0, 0, 12))
            boosted = wait_for_peak(4, 10, after=original)
            player.set_time(4000)
            boosted = wait_for_peak(4, 10, after=max(3.9, boosted))
            player.set_filters(boost_audio_filters(25, True, "Off", 0, 0, 12))
            wait_for_peak(-.4, 0, after=boosted)
        finally:
            player.release()

    def test_long_gop_paused_preview_reaches_requested_frame(self):
        provider = FastVideoPreviewProvider()
        try:
            for target in (9.877, 1.001, 1.017, 7.999):
                image = provider.get_frame(MEDIA, target, fast_mode=False)
                self.assertIsNotNone(image)
                self.assertGreaterEqual(provider._last_decoded_sec + 1e-7, target)
                self.assertLess(provider._last_decoded_sec - target, 1/60 + .001)
        finally:
            provider.close()


if __name__ == '__main__': unittest.main()
