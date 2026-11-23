"""Opt-in full Tk application + WASAPI/Direct3D integration.

Set CLIPCRAFT_WINDOWS_TESTS=1 to run. Set CLIPCRAFT_TEST_CURRENT_SESSION=1
to read the existing session as a test fixture. User settings/session/history
are never written; the fixture is copied into an isolated application instance.
"""
import copy
import os
from pathlib import Path
import time
import unittest
from unittest.mock import patch


@unittest.skipUnless(os.name == 'nt' and os.environ.get('CLIPCRAFT_WINDOWS_TESTS') == '1',
                     'opt-in Windows output and GUI integration')
class WindowsPlaybackTests(unittest.TestCase):
    def test_real_outputs_scrub_pause_cut_and_reparent(self):
        import av
        import tkinter as tk
        import gui
        from video_studio.session_manager import load_session_state
        from test_native_playback import MEDIA, NativeTests

        fixture = copy.deepcopy(load_session_state()) if os.environ.get('CLIPCRAFT_TEST_CURRENT_SESSION') == '1' else None
        if fixture:
            source = Path(fixture['media_path'])
        else:
            NativeTests.setUpClass()
            source = MEDIA
        with av.open(str(source)) as container:
            duration = container.duration / av.time_base
            stream = container.streams.video[0]
            width, height = stream.width, stream.height

        class TestApp(gui.SongCoverApp):
            def _load_settings(self): return {'theme': 'dark', 'language': 'English'}
            def _save_settings(self): pass
            def trigger_step_autosave(self): pass
            def _check_and_prompt_crash_recovery(self): pass
            def _check_and_enforce_license(self): pass
            def _startup_update_check(self): pass
            def report_callback_exception(self, kind, error, trace):
                self.test_errors.append(error)

        app = TestApp()
        app.withdraw()
        app.test_errors = []
        app.input_path = source
        app.media_files = [source]
        app.media_duration = duration
        app.media_width, app.media_height = width, height
        app.nle_project.reset_for_media(source, duration)
        if fixture:
            app.nle_project.restore_snapshot(fixture['nle_project'])
        app.timeline_scale.configure(to=app._edited_total_duration())
        app.notebook.select(app.tab_player)
        app.volume_var.set(0)  # Real audio device clock; no audible test tone.

        def pump(timeout, condition):
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                app.update()
                if condition(): return True
                time.sleep(.003)
            return False

        try:
            target = min(100.123, duration / 3)
            app.seek_timeline_to(target)
            app.play_source_file()
            self.assertTrue(pump(15, lambda: not app._transport_waiting))
            self.assertTrue(pump(5, lambda: app.nle_playhead_sec > target + .3))
            self.assertEqual(app.media_player._get('current-ao'), 'wasapi')
            self.assertIn(app.media_player._get('current-vo'), ('gpu-next', 'gpu', 'direct3d'))
            self.assertLess(abs(app.media_player.snapshot().av_sync), .08)

            # Holding a drag freezes every output. Only release submits a seek.
            with patch.object(app.media_player, 'set_time', wraps=app.media_player.set_time) as seeks:
                for target in (1.123, 3.456, 2.789):
                    app._on_nle_timeline_scrub(target, False)
                self.assertFalse(app.media_player.is_playing())
                self.assertEqual(seeks.call_count, 0)
                app._on_nle_timeline_scrub(2.789, True)
                self.assertEqual(seeks.call_count, 1)
            self.assertTrue(pump(15, lambda: not app._transport_waiting))
            self.assertTrue(pump(5, lambda: app.nle_playhead_sec > 2.85))

            # Changing the video parent must retain the same native input/clock.
            other = tk.Frame(app, width=320, height=180)
            other.place(x=0, y=0, width=320, height=180)
            app.update_idletasks()
            old = app.media_player.snapshot().seconds
            app.media_player.set_hwnd(other.winfo_id())
            app.media_player.set_hwnd(app.video_surface.winfo_id())
            self.assertFalse(app.media_player.snapshot().seeking)
            self.assertGreaterEqual(app.media_player.snapshot().seconds, old)
            other.destroy()

            # Pause reads the frozen native position; markers preserve decimals.
            app.pause_playback()
            snap = app.media_player.snapshot()
            _, _, mapped_source = app._map_timeline(app.nle_playhead_sec)
            self.assertAlmostEqual(snap.seconds, mapped_source, delta=.002)
            app.mark_trim_start()
            self.assertAlmostEqual(float(app.trim_start_var.get()), mapped_source, delta=.001)
            count = len(app.nle_project.clips)
            cut_time = app.nle_playhead_sec
            app.davinci_timeline.selected_ref = ('clip', 0)
            app.davinci_timeline.split_at_playhead()
            self.assertEqual(len(app.nle_project.clips), count + 1)
            self.assertAlmostEqual(app.nle_project.clips[0]['tl_end'], cut_time, delta=.002)
            self.assertFalse(app._is_playing())
            self.assertFalse(app.test_errors, app.test_errors)
        finally:
            app.stop_playback()
            if app.vlc_instance: app.vlc_instance.release()
            pump(2, lambda: not getattr(app, '_preview_decode_busy', False))
            app.fast_preview.close()
            app.destroy()


if __name__ == '__main__': unittest.main()
