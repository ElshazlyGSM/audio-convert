"""
Playback Synchronization Controller Mixin
Handles the mpv preview player, audio equalizer, volume boost,
real-time timeline synchronization, gap playback, and playhead auto-follow.
"""

import sys
import time
from pathlib import Path
import tkinter as tk
from tkinter import messagebox

try:
    from video_studio import media_backend as vlc
except Exception:
    vlc = None

import convert
from ui_modules.playhead_engine import PlayheadSyncEngine, SyncTickResult


class PlaybackSyncMixin:
    """Provides output-clock playback and timeline transport methods."""

    @property
    def playhead_engine(self) -> PlayheadSyncEngine:
        if not hasattr(self, "_playhead_engine_inst") or self._playhead_engine_inst is None:
            self._playhead_engine_inst = PlayheadSyncEngine()
        return self._playhead_engine_inst

    # Backwards-compatible properties delegating directly to playhead_engine
    @property
    def _playback_seek_pending(self):
        return self.playhead_engine.seek_pending

    @_playback_seek_pending.setter
    def _playback_seek_pending(self, val):
        self.playhead_engine.seek_pending = bool(val)

    @property
    def _playback_seek_target_ms(self):
        return self.playhead_engine.seek_target_ms

    @_playback_seek_target_ms.setter
    def _playback_seek_target_ms(self, val):
        self.playhead_engine.seek_target_ms = int(val)

    @property
    def _playback_seek_target_tl(self):
        return self.playhead_engine.seek_target_tl

    @_playback_seek_target_tl.setter
    def _playback_seek_target_tl(self, val):
        self.playhead_engine.seek_target_tl = float(val)

    @property
    def _playback_seek_start_ts(self):
        return self.playhead_engine.seek_start_ts

    @_playback_seek_start_ts.setter
    def _playback_seek_start_ts(self, val):
        self.playhead_engine.seek_start_ts = float(val)

    @property
    def _playback_seek_initial_ms(self):
        return self.playhead_engine.seek_initial_ms

    @_playback_seek_initial_ms.setter
    def _playback_seek_initial_ms(self, val):
        self.playhead_engine.seek_initial_ms = int(val)

    @property
    def _playback_seek_first_seen_ms(self):
        return self.playhead_engine.seek_first_seen_ms

    @_playback_seek_first_seen_ms.setter
    def _playback_seek_first_seen_ms(self, val):
        self.playhead_engine.seek_first_seen_ms = val

    @property
    def _vlc_smooth_sec(self):
        return self.playhead_engine.vlc_smooth_sec

    @_vlc_smooth_sec.setter
    def _vlc_smooth_sec(self, val):
        self.playhead_engine.vlc_smooth_sec = val

    @property
    def _vlc_last_perf(self):
        return self.playhead_engine.vlc_last_perf

    @_vlc_last_perf.setter
    def _vlc_last_perf(self, val):
        self.playhead_engine.vlc_last_perf = val

    @property
    def _vlc_last_ms(self):
        return self.playhead_engine.vlc_last_ms

    @_vlc_last_ms.setter
    def _vlc_last_ms(self, val):
        self.playhead_engine.vlc_last_ms = val

    @property
    def _vlc_last_set_time_ms(self):
        return self.playhead_engine.vlc_last_set_time_ms

    @_vlc_last_set_time_ms.setter
    def _vlc_last_set_time_ms(self, val):
        self.playhead_engine.vlc_last_set_time_ms = val

    @property
    def _in_gap_playback(self):
        return self.playhead_engine.in_gap

    @_in_gap_playback.setter
    def _in_gap_playback(self, val):
        self.playhead_engine.in_gap = bool(val)

    @property
    def active_playback_clip_idx(self):
        return self.playhead_engine.active_clip_idx

    @active_playback_clip_idx.setter
    def active_playback_clip_idx(self, val):
        self.playhead_engine.active_clip_idx = int(val)

    def _is_playing(self):
        return bool(getattr(self, "_transport_running", False)
                    and not getattr(self, "_is_user_paused", True))

    def _refresh_play_button(self):
        if not hasattr(self, "play_button"):
            return
        self.play_button.configure(text="⏸ S" if self._is_playing() else "▶ S")

    def _ensure_vlc_player(self):
        try:
            if self.vlc_instance is None:
                self.vlc_instance = vlc.Instance()
            if self.media_player is None:
                self.media_player = self.vlc_instance.media_player_new()
            self._attach_video_surface()
        except Exception as exc:
            self._preview_backend_error = str(exc)

    def _attach_video_surface(self):
        if not self.media_player:
            return
        surface = getattr(self, "video_surface", None)
        theater = getattr(self, "_theater_dialog", None)
        if theater is not None and theater.winfo_exists():
            theater_surface = getattr(theater, "video_surface", None)
            if theater_surface is not None and theater_surface.winfo_ismapped():
                surface = theater_surface
        if not surface:
            return
        try:
            target_hwnd = surface.winfo_id()
        except Exception:
            return
        if getattr(self, "_vlc_attached_hwnd", None) != target_hwnd:
            self.update_idletasks()
            self._vlc_attached_hwnd = target_hwnd
            try:
                if sys.platform.startswith("win"):
                    self.media_player.set_hwnd(target_hwnd)
                elif sys.platform == "darwin":
                    self.media_player.set_nsobject(target_hwnd)
                else:
                    self.media_player.set_xwindow(target_hwnd)
            except Exception:
                pass

    def selected_playback_speed(self):
        try:
            return float(self.speed_var.get().replace("x", ""))
        except ValueError:
            return 1.0

    def toggle_play_pause(self):
        if self.loaded_media_path == self.input_path and self._is_playing():
            self.pause_playback()
            return
        self.play_source_file()

    PLAYBACK_SPEED_STEPS = [
        "0.25x", "0.50x", "0.75x", "1.00x", "1.25x", "1.50x", "1.75x", "2.00x", "2.50x", "3.00x"
    ]

    def adjust_playback_speed_step(self, direction: int = 1):
        """
        Adjusts playback speed by stepping up (direction=+1) or down (direction=-1).
        Updates speed_var, combobox, VLC player rate live, and shows a HUD toast.
        """
        steps = self.PLAYBACK_SPEED_STEPS
        cur_str = str(self.speed_var.get()).strip() if hasattr(self, "speed_var") else "1.00x"
        try:
            cur_val = float(cur_str.replace("x", ""))
        except ValueError:
            cur_val = 1.0

        step_vals = [float(s.replace("x", "")) for s in steps]
        closest_idx = 3
        min_diff = 999.0
        for i, sv in enumerate(step_vals):
            diff = abs(sv - cur_val)
            if diff < min_diff:
                min_diff = diff
                closest_idx = i

        new_idx = max(0, min(len(steps) - 1, closest_idx + direction))
        new_speed_str = steps[new_idx]

        if hasattr(self, "speed_var"):
            self.speed_var.set(new_speed_str)
        if hasattr(self, "speed_combo"):
            try:
                self.speed_combo.set(new_speed_str)
            except Exception:
                pass

        if hasattr(self, "apply_playback_speed"):
            self.apply_playback_speed()
        elif hasattr(self, "_apply_active_clip_playback_fx"):
            self._apply_active_clip_playback_fx()

        if hasattr(self, "_save_settings"):
            self._save_settings()

        is_ar = getattr(self, "language_var", None) and self.language_var.get() == "العربية"
        msg = f"⚡ سرعة التشغيل: {new_speed_str}" if is_ar else f"⚡ Playback Speed: {new_speed_str}"
        if hasattr(self, "davinci_timeline") and hasattr(self.davinci_timeline, "show_hud_toast"):
            self.davinci_timeline.show_hud_toast(msg)

        # Start playback if currently paused/stopped when speed button is pressed
        try:
            already_playing = bool(self.loaded_media_path == self.input_path and self._is_playing())
        except Exception:
            already_playing = False
        if not already_playing and getattr(self, "input_path", None):
            if hasattr(self, "play_source_file"):
                self.play_source_file()

    def _apply_active_clip_playback_fx(self, clip=None):
        if not self.media_player:
            return
        if clip is None and hasattr(self, "nle_project") and 0 <= getattr(self, "active_playback_clip_idx", 0) < len(self.nle_project.clips):
            clip = self.nle_project.clips[self.active_playback_clip_idx]
        base_spd = self.selected_playback_speed()
        clip_spd = float(clip.get("speed", 1.0)) if clip else 1.0
        eff_spd = max(0.25, min(4.0, base_spd * clip_spd))
        try:
            cur_r = self.media_player.get_rate()
            if abs(cur_r - eff_spd) > 0.01:
                self.media_player.set_rate(eff_spd)
        except Exception:
            pass

        a1_on = self.nle_project.track_enabled.get("A1", True) if hasattr(self, "nle_project") else True
        clip_muted = bool(clip and clip.get("muted", False))
        base_vol = float(self.volume_var.get())
        clip_vol = float(clip.get("volume", 1.0)) if clip else 1.0
        is_muted = (not a1_on) or clip_muted or (clip_vol <= 0.01)

        gain_db = 0.0
        try:
            gain_db = float(self.boost_gain_var.get())
        except Exception:
            gain_db = 0.0

        # Real-time hardware Equalizer & Preamp in VLC (only updated if preset or gain changed)
        enh_name = str(self.enhancement_var.get() if hasattr(self, "enhancement_var") else "Off").lower()
        last_enh = getattr(self, "_vlc_last_eq_enh", None)
        last_gain = getattr(self, "_vlc_last_eq_gain", None)
        if last_enh != enh_name or last_gain != gain_db:
            self._vlc_last_eq_enh = enh_name
            self._vlc_last_eq_gain = gain_db
            try:
                if vlc is not None and hasattr(vlc, "AudioEqualizer"):
                    eq = vlc.AudioEqualizer()
                    preamp = max(-20.0, min(20.0, gain_db))
                    eq.set_preamp(preamp)

                    if "clearer" in enh_name or "louder" in enh_name or "podcast" in enh_name or "وضوح" in enh_name:
                        eq.set_amp_at_index(0, -2.0)
                        eq.set_amp_at_index(4, 3.0)
                        eq.set_amp_at_index(5, 5.0)
                        eq.set_amp_at_index(6, 4.0)
                    elif "bass" in enh_name or "ضخام" in enh_name:
                        eq.set_amp_at_index(0, 6.0)
                        eq.set_amp_at_index(1, 5.0)
                    elif "noise" in enh_name or "clean" in enh_name or "ضوضاء" in enh_name or "تنقية" in enh_name:
                        eq.set_amp_at_index(0, -4.0)
                        eq.set_amp_at_index(9, -7.0)
                    elif "echo" in enh_name or "صدى" in enh_name:
                        eq.set_amp_at_index(0, -5.0)
                        eq.set_amp_at_index(2, -3.0)

                    self.media_player.set_equalizer(eq)
            except Exception:
                pass

        # If A1 audio track is shifted from video on timeline, media_player video output is unmuted for video,
        # but its audio is muted so a1_audio_player handles the shifted audio cleanly.
        is_a1_shifted = self._is_a1_shifted()
        if is_a1_shifted:
            try:
                self.media_player.audio_set_mute(True)
            except Exception:
                pass
        else:
            if is_muted:
                eff_vol = 0
                try:
                    self.media_player.audio_set_mute(True)
                except Exception:
                    pass
            else:
                try:
                    self.media_player.audio_set_mute(False)
                except Exception:
                    pass
                gain_mult = min(2.5, max(0.1, 10.0 ** (gain_db / 20.0))) if abs(gain_db) > 0.1 else 1.0
                scale_factor = gain_mult if gain_mult < 1.0 else (1.0 + (gain_mult - 1.0) * 0.4)
                eff_vol = int(max(0, min(200, round(base_vol * clip_vol * scale_factor))))

            last_vol = getattr(self, "_vlc_last_applied_vol", None)
            if last_vol != eff_vol:
                self._vlc_last_applied_vol = eff_vol
                try:
                    self.media_player.audio_set_volume(eff_vol)
                except Exception:
                    pass

        try:
            self.media_player.audio_set_delay(0)
        except Exception:
            pass

    def _publish_position(self, seconds, auto_follow=True):
        self.nle_playhead_sec = float(seconds)
        self.timeline_var.set(seconds)
        if hasattr(self, "davinci_timeline"):
            self.davinci_timeline.set_playhead(seconds, auto_follow=auto_follow)
        self._refresh_timeline_text(playhead_only=True)

    def _pause_outputs(self):
        for player in (self.media_player, getattr(self, "a1_audio_player", None),
                       getattr(self, "aux_audio_player", None)):
            if player:
                player.set_pause(1)

    def _map_timeline(self, seconds):
        project = getattr(self, "nle_project", None)
        if project and project.clips:
            return project.timeline_to_source(seconds)
        return 0, None, seconds

    def play_source_file(self):
        if not self.input_path or not self.input_path.is_file():
            messagebox.showwarning(self.text("app_title"), self.text("choose_single_trim"))
            return
        if self._is_playing():
            return
        tl = self._current_timeline_seconds()
        total = self._edited_total_duration()
        if total > 0 and tl >= total - 0.001:
            tl = 0.0
        self._seek_transport(tl, resume=True)

    def _start_media_from(self, start_seconds=0, is_timeline_time=False):
        tl = start_seconds
        if not is_timeline_time and getattr(self, "nle_project", None):
            _, tl = self.nle_project.source_to_timeline(start_seconds)
        self._seek_transport(tl, resume=True)

    def _seek_transport(self, tl_sec, resume=None, gap_override=None,
                        force_seek=False, target_clip=None, target_src=None,
                        seamless=False):
        """The single seek transaction used by clicks, scrubs and shortcuts."""
        if resume is None:
            resume = self._is_playing()
        total = self._edited_total_duration()
        tl = max(0.0, min(float(tl_sec), total)) if total > 0 else max(0.0, float(tl_sec))
        if target_clip is not None:
            clip = target_clip
            idx = self.active_playback_clip_idx
            src = target_src if target_src is not None else float(target_clip.get("src_start", 0.0))
        else:
            idx, clip, src = self._map_timeline(tl)

        is_gap = clip is None and bool(getattr(self.nle_project, "clips", []))
        if gap_override is not None:
            is_gap = gap_override
        path = Path(clip.get("file_path") or self.input_path) if clip else self.input_path
        player_path = getattr(self, "_preview_media_path", None)
        new_media = player_path != path or (self.media_player and self.media_player.get_state() in {
            vlc.State.Stopped, vlc.State.Error})

        # In-flight seamless seam jump: when playback crosses a cut seam within the same media
        # file, do NOT pause or blank the video surface. Seek the running player in-flight!
        if seamless and resume and not is_gap and not new_media and self.media_player:
            self._transport_running = True
            self._is_user_paused = False
            self._transport_waiting = False
            self._publish_position(tl)
            self.active_playback_clip_idx = idx
            current_ms = self.media_player.get_time()
            need_seek, target_ms = self.playhead_engine.prepare_seek(
                tl, src, resume, current_ms, force_seek=force_seek, clip_idx=idx)
            if need_seek or target_ms is not None:
                self.media_player.set_time(target_ms if target_ms is not None else round(src * 1000))
            self._apply_active_clip_playback_fx(clip)
            self._prime_audio_tracks(tl, force=True)
            self._transport_gap_target = False
            self.play_started_at = time.monotonic()
            self.apply_video_aspect_ratio()
            self.apply_video_color_adjustments()
            if hasattr(self, "_sync_transform_sliders_from_state"):
                self._sync_transform_sliders_from_state()
            self._refresh_play_button()
            self._update_run_state()
            self._schedule_playback_tick()
            return

        self._cancel_playback_tick()
        self._pause_outputs()
        self._transport_running = bool(resume)
        self._is_user_paused = not resume
        self._transport_waiting = False
        self._publish_position(tl)
        self.active_playback_clip_idx = idx
        self._ensure_vlc_player()
        if not self.media_player:
            self._transport_running = False
            self._is_user_paused = True
            messagebox.showerror(self.text("app_title"),
                                 getattr(self, "_preview_backend_error", "Preview runtime missing. Run: py -3.12 scripts/setup_mpv.py"))
            return
        self._pause_outputs()
        current_ms = -1 if new_media else self.media_player.get_time()
        need_seek, target_ms = self.playhead_engine.prepare_seek(
            tl, src, resume, current_ms, force_seek=force_seek, clip_idx=idx)
        if new_media:
            media = self.vlc_instance.media_new(str(path))
            media.add_option(f":start-time={src:.6f}")
            self.media_player.set_media(media)
            self._preview_media_path = path
            self.loaded_media_path = self.input_path
            self._vlc_last_eq_enh = None
            self._vlc_last_applied_vol = None
        elif need_seek:
            self.media_player.set_time(target_ms)
        self._apply_active_clip_playback_fx(clip)
        self.media_player.prepare()
        self._prime_audio_tracks(tl, force=True)
        self._transport_gap_target = is_gap
        self._transport_waiting = bool(resume)
        self.play_started_at = time.monotonic()
        self._show_studio_canvas(preserve_mode=True)
        if is_gap:
            self._render_player_studio_canvas()
        elif not resume:
            self._request_fast_preview_frame(src, force=True)
        self.apply_video_aspect_ratio()
        self.apply_video_color_adjustments()
        if hasattr(self, "_sync_transform_sliders_from_state"):
            self._sync_transform_sliders_from_state()
        self._refresh_play_button()
        self._update_run_state()
        if resume:
            self._schedule_playback_tick()

    def _seek_loaded_player(self, target_ms):
        _, tl = self.nle_project.source_to_timeline(target_ms / 1000,
                                                    self.active_playback_clip_idx)
        self._seek_transport(tl)

    def pause_playback(self):
        # Freeze native outputs first, then sample their final clock. Sampling the
        # previous GUI tick made both pause and the next split land on old time.
        was_waiting = getattr(self, "_transport_waiting", False)
        was_gap = self.playhead_engine.in_gap
        self._pause_outputs()
        self._cancel_playback_tick()
        tl = self._current_timeline_seconds()
        if self.media_player and not was_waiting and not was_gap:
            snap = self.media_player.snapshot()
            if snap.ready:
                result = self.playhead_engine.tick(round(snap.seconds * 1000), True,
                    self.selected_playback_speed(), self.nle_project,
                    self._edited_total_duration(), tl, presentation_ready=True)
                if result.action == "ADVANCE":
                    tl = result.tl_sec
        self._transport_running = False
        self._transport_waiting = False
        self._is_user_paused = True
        _, clip, src = self._map_timeline(tl)
        self.playhead_engine.on_pause(tl, src)
        self._publish_position(tl)
        self._refresh_play_button()
        self._update_run_state()
        self._show_studio_canvas(preserve_mode=True)
        if clip is None:
            self._render_player_studio_canvas()
        else:
            self._request_fast_preview_frame(src, force=True)

    def stop_playback(self, reset_position=True):
        self._cancel_playback_tick()
        self._transport_running = False
        self._transport_waiting = False
        self._is_user_paused = True
        self.playhead_engine.on_stop(reset_position)
        for player in (self.media_player, getattr(self, "a1_audio_player", None),
                       getattr(self, "aux_audio_player", None)):
            if player:
                player.stop()
        self._preview_media_path = None
        self._audio_track_keys = {}
        self._active_audio_players = []
        if reset_position:
            self._publish_position(0.0)
        self._refresh_play_button()
        self._update_run_state()
        self._show_studio_canvas(preserve_mode=True)

    def _cancel_playback_tick(self):
        tick = getattr(self, "playback_tick", None)
        if tick is not None:
            self.after_cancel(tick)
        self.playback_tick = None

    def _schedule_playback_tick(self):
        # Idempotent: there is exactly one pending Tk callback, even after rapid
        # seeks, play presses, fullscreen switches and clip boundaries.
        self._cancel_playback_tick()
        if getattr(self, "_inside_playback_tick", False):
            return
        if not self._is_playing() or not self.media_player:
            return
        self._inside_playback_tick = True
        tick_start = time.perf_counter()
        try:
            self._playback_tick_once()
        finally:
            self._inside_playback_tick = False
        if self._is_playing():
            delay = max(1, 16 - int((time.perf_counter() - tick_start) * 1000))
            self.playback_tick = self.after(delay, self._schedule_playback_tick)

    def _playback_tick_once(self):
        snap = self.media_player.snapshot()
        if snap.error is not None or any(p.snapshot().error is not None for p in getattr(self, "_active_audio_players", [])):
            self.pause_playback()
            messagebox.showerror(self.text("app_title"), "Unable to decode preview media.")
            return
        if getattr(self, "_transport_waiting", False):
            gap = getattr(self, "_transport_gap_target", False)
            ready = gap or snap.ready
            ready = ready and all(p.snapshot().ready for p in getattr(self, "_active_audio_players", []))
            if not ready:
                return  # No timeout is permitted to start the clock.
            self._transport_waiting = False
            if gap:
                self._show_studio_canvas(preserve_mode=True)
                self.playhead_engine.enter_gap(self.nle_playhead_sec, self.active_playback_clip_idx)
            elif getattr(self, "studio_live_preview_mode", False):
                self._show_studio_canvas(preserve_mode=True)
            else:
                self._show_vlc_surface(preserve_mode=True)
                self._attach_vlc_subtitles_if_available()
            for player in getattr(self, "_active_audio_players", []):
                player.set_pause(0)
            if not gap:
                self.media_player.set_pause(0)
            return

        ms = round(snap.seconds * 1000)
        if snap.ended and not self.playhead_engine.in_gap:
            # EOF of one source is not EOF of the edited project.
            _, clip, _ = self._map_timeline(self.nle_playhead_sec)
            if clip:
                ms = round(float(clip["src_end"]) * 1000)
        result = self.playhead_engine.tick(ms, snap.playing or snap.ended,
            self.selected_playback_speed(), self.nle_project,
            self._edited_total_duration(), self.nle_playhead_sec,
            presentation_ready=snap.ready)
        self.active_playback_clip_idx = result.active_clip_idx
        self._publish_position(result.tl_sec)
        if result.action in {"GAP_EXIT", "GAP_ENTER"} or (
                result.action == "CLIP_SEAM" and result.target_seek_ms is not None):
            # Defer the transaction so this tick never re-enters itself.
            self._seek_transport(result.tl_sec, resume=True,
                                 gap_override=result.action == "GAP_ENTER",
                                 force_seek=True,
                                 target_clip=result.next_clip,
                                 target_src=result.src_sec,
                                 seamless=(result.action == "CLIP_SEAM"))
            return
        if result.action == "CLIP_SEAM":
            self._apply_active_clip_playback_fx(result.next_clip)
            self._sync_transform_sliders_from_state()
        if result.action == "ENDED":
            self.pause_playback()
            self._publish_position(result.tl_sec)
            return
        if result.action == "SEEK_WAIT":
            self._pause_aux_outputs()
            return
        if result.is_gap:
            self._render_player_studio_canvas()
        elif getattr(self, "studio_live_preview_mode", False):
            _, _, src_now = self._map_timeline(result.tl_sec)
            self._request_fast_preview_frame(src_now, force=False)
        elif hasattr(self, "_render_live_playback_overlays"):
            self._render_live_playback_overlays(result.tl_sec)
        if not self._prime_audio_tracks(result.tl_sec):
            # A newly activated audio item must be ready before the master moves.
            self._pause_outputs()
            self._transport_waiting = True
            self._transport_gap_target = result.is_gap
        theater = getattr(self, "_theater_dialog", None)
        if theater is not None and theater.winfo_exists():
            theater.update_playback_transport(result.tl_sec, self._edited_total_duration())

    def _is_a1_shifted(self):
        return any(c.get("audio_tl_start") is not None and
                   abs(float(c["audio_tl_start"]) - float(c.get("tl_start", 0))) > 0.001
                   for c in getattr(getattr(self, "nle_project", None), "clips", []))

    def _audio_specs(self, tl):
        project = getattr(self, "nle_project", None)
        if not project:
            return []
        specs = []
        base_speed = self.selected_playback_speed()
        base_volume = float(self.volume_var.get())
        if project.track_enabled.get("A2", True):
            for index, item in enumerate(project.audio_items):
                start = float(item.get("start_sec", 0))
                if (item.get("enabled", True) and not item.get("muted", False)
                        and start <= tl < float(item.get("end_sec", start + 10))):
                    src = float(item.get("src_start", 0)) + tl - start
                    specs.append(("aux_audio_player", (index, start), item.get("audio_path", ""),
                                  src, base_speed, base_volume * float(item.get("volume", 1))))
                    break
        if self._is_a1_shifted() and project.track_enabled.get("A1", True):
            for index, clip in enumerate(project.clips):
                start = clip.get("audio_tl_start")
                start = float(clip["tl_start"] if start is None else start)
                duration = float(clip.get("audio_tl_dur", clip["tl_dur"]))
                if start <= tl < start + duration and not clip.get("muted", False):
                    rate = max(0.25, float(clip.get("speed", 1)))
                    src = float(clip.get("audio_src_start", clip["src_start"])) + (tl - start) * rate
                    path = clip.get("file_path") or project.source_path_str or str(self.input_path)
                    specs.append(("a1_audio_player", (index, start), path, src,
                                  base_speed * rate, base_volume * float(clip.get("volume", 1))))
                    break
        return specs

    def _pause_aux_outputs(self):
        for player in getattr(self, "_active_audio_players", []):
            player.set_pause(1)

    def _prime_audio_tracks(self, tl, force=False):
        specs = self._audio_specs(tl)
        keys = getattr(self, "_audio_track_keys", {})
        active = []
        ready = True
        for name, identity, path, src, rate, volume in specs:
            if not path or not Path(path).is_file():
                continue
            player = getattr(self, name, None)
            if player is None:
                player = self.vlc_instance.media_player_new()
                setattr(self, name, player)
            key = (str(path), identity)
            changed = keys.get(name) != key
            if changed:
                player.set_pause(1)
                media = self.vlc_instance.media_new(str(path))
                media.add_option(":no-video")
                media.add_option(f":start-time={src:.6f}")
                player.set_media(media)
                keys[name] = key
            elif force:
                player.set_pause(1)
                player.set_time(round(src * 1000))
            player.set_rate(max(0.25, min(4, rate)))
            player.audio_set_volume(max(0, min(200, volume)))
            player.prepare()
            snap = player.snapshot()
            if snap.ready and not force and not changed:
                delta = src - snap.seconds
                if abs(delta) > 0.15:
                    player.set_pause(1)
                    player.set_time(round(src * 1000))
                    ready = False
                else:
                    # Small drift is corrected without flushing/restarting audio.
                    correction = max(-0.02, min(0.02, delta * 0.1))
                    player.set_rate(max(0.25, min(4, rate * (1 + correction))))
                    if self._is_playing():
                        player.set_pause(0)
            else:
                ready = False
            active.append(player)
        names = {spec[0] for spec in specs}
        for name in ("aux_audio_player", "a1_audio_player"):
            player = getattr(self, name, None)
            if name not in names and player:
                player.set_pause(1)
                keys.pop(name, None)
        self._audio_track_keys = keys
        self._active_audio_players = active
        return ready

    def _sync_aux_audio_playback(self, tl_sec, is_playing):
        if is_playing:
            self._prime_audio_tracks(tl_sec)
        else:
            self._pause_aux_outputs()

    def _sync_a1_audio_playback(self, tl_sec, is_playing):
        self._sync_aux_audio_playback(tl_sec, is_playing)
