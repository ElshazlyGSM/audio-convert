"""
Playback Synchronization Controller Mixin
Handles VLC media player instance, hardware audio equalizer, volume boost,
real-time timeline synchronization, gap playback, and playhead auto-follow.
"""

import sys
import time
from pathlib import Path
import tkinter as tk
from tkinter import messagebox

try:
    import vlc
except Exception:
    vlc = None

import convert


class PlaybackSyncMixin:
    """Provides VLC playback and timeline synchronization methods for MediaAudioStudioApp."""

    def _is_playing(self):
        if getattr(self, "_is_user_paused", False):
            return False
        return bool(getattr(self, "_in_gap_playback", False) or (self.media_player and self.media_player.is_playing()))

    def _refresh_play_button(self):
        if not hasattr(self, "play_button"):
            return
        self.play_button.configure(text="⏸ S" if self._is_playing() else "▶ S")

    def _ensure_vlc_player(self):
        if vlc is None:
            return
        if self.vlc_instance is None:
            try:
                self.vlc_instance = vlc.Instance(
                    "--no-video-title-show",
                    "--no-plugins-cache",
                    "--quiet",
                    "--no-stats",
                    "--no-mouse-events",
                    "--no-keyboard-events",
                    "--avcodec-hw=any",
                    "--avcodec-threads=0",
                    "--no-input-fast-seek",
                    "--file-caching=100",
                    "--network-caching=150",
                    "--disc-caching=100",
                    "--live-caching=100",
                )
            except Exception:
                self.vlc_instance = None
                return
        if self.media_player is None and self.vlc_instance:
            try:
                self.media_player = self.vlc_instance.media_player_new()
            except Exception:
                self.media_player = None
                return
        self._attach_video_surface()

    def _attach_video_surface(self):
        if not self.media_player:
            return
        surface = getattr(self, "video_surface", None)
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

    def play_source_file(self):
        if not self.input_path or not self.input_path.is_file():
            messagebox.showwarning(self.text("app_title"), self.text("choose_single_trim"))
            return
        if vlc is None:
            messagebox.showwarning(self.text("app_title"), self.text("vlc_missing"))
            return

        tot_tl = self._edited_total_duration()
        tl_sec = self._current_timeline_seconds()
        if tot_tl > 0 and tl_sec >= tot_tl - 0.25:
            tl_sec = 0.0
            self.nle_playhead_sec = 0.0
            self.timeline_var.set(0.0)
            if hasattr(self, "davinci_timeline"):
                self.davinci_timeline.set_playhead(0.0)

        c_idx, clip, src_sec = self.nle_project.timeline_to_source(tl_sec) if hasattr(self, "nle_project") else (0, None, tl_sec)
        self.active_playback_clip_idx = c_idx
        self._is_user_paused = False

        if self.media_player and self.loaded_media_path == self.input_path:
            state = self.media_player.get_state()
            if self._is_playing():
                self._refresh_play_button()
                return
            if state not in {vlc.State.Ended, vlc.State.Error}:
                if clip is None:
                    self._show_studio_canvas()
                    self._in_gap_playback = True
                    self._gap_last_wall_ts = time.monotonic()
                else:
                    self._in_gap_playback = False
                    self._seek_sync_target_sec = src_sec
                    self._seek_sync_timestamp = time.monotonic()
                    self._playback_start_src_sec = src_sec
                    self._playback_start_wall_ts = time.monotonic()
                    target_ms = int(max(0.0, src_sec) * 1000)
                    last_set_ms = getattr(self, "_vlc_last_set_time_ms", None)
                    cur_vlc_ms = self.media_player.get_time() if self.media_player else -1

                    # If VLC is ALREADY parked at target_ms (e.g. paused at this frame), DO NOT call set_time!
                    # Calling set_time flushes VLC pipeline & introduces 200-500ms audio/video freeze!
                    if last_set_ms is not None and abs(last_set_ms - target_ms) <= 40:
                        need_seek = False
                    elif cur_vlc_ms > 0 and abs(cur_vlc_ms - target_ms) <= 40:
                        need_seek = False
                    else:
                        need_seek = True

                    self._playback_start_src_sec = src_sec
                    self._playback_start_wall_ts = time.monotonic()
                    self._vlc_last_perf = time.perf_counter()
                    self._vlc_last_ms = cur_vlc_ms
                    self._vlc_clock_base_sec = src_sec
                    self._vlc_clock_base_perf = time.perf_counter()
                    self._vlc_smooth_sec = src_sec

                    # ALWAYS gate playhead progression until VLC audio/video clock actually starts advancing:
                    self._playback_seek_pending = True
                    self._playback_seek_target_ms = target_ms
                    self._playback_seek_target_tl = tl_sec
                    self._playback_seek_start_ts = time.monotonic()
                    self._playback_seek_initial_ms = cur_vlc_ms
                    self._playback_seek_first_seen_ms = None
                    self._playback_audio_started = True
                    self._vlc_initial_ms = target_ms
                    self._vlc_seek_landed_ms = target_ms
                    self._vlc_last_set_time_ms = target_ms

                    if need_seek:
                        self.media_player.set_time(target_ms)

                    # Immediately restore visible VLC surface
                    self._show_vlc_surface()

                    try:
                        self.media_player.set_pause(0)
                    except Exception:
                        pass
                    self.media_player.play()
                    self._apply_active_clip_playback_fx(clip)
                    self.after(50, lambda c=clip: self._apply_active_clip_playback_fx(c))
                    self.after(160, lambda c=clip: self._apply_active_clip_playback_fx(c))
                self.apply_video_aspect_ratio()
                self.apply_video_color_adjustments()
                self._attach_vlc_subtitles_if_available()
                self._schedule_playback_tick()
                self._update_run_state()
                self._refresh_play_button()
                return

        self._start_media_from(tl_sec, is_timeline_time=True)

    def _start_media_from(self, start_seconds=0, is_timeline_time=False):
        self.stop_playback(reset_position=False)
        self._ensure_vlc_player()
        if not self.vlc_instance or not self.media_player:
            return
        self._is_user_paused = False

        if is_timeline_time and hasattr(self, "nle_project") and self.nle_project.clips:
            c_idx, clip, src_sec = self.nle_project.timeline_to_source(start_seconds)
            self.active_playback_clip_idx = c_idx
            self.nle_playhead_sec = float(start_seconds)
        else:
            src_sec = max(0.0, float(start_seconds))
            if hasattr(self, "nle_project") and self.nle_project.clips:
                c_idx, tl_mapped = self.nle_project.source_to_timeline(src_sec)
                self.active_playback_clip_idx = c_idx
                self.nle_playhead_sec = tl_mapped
                clip = self.nle_project.clips[c_idx]
            else:
                clip = None
                self.nle_playhead_sec = src_sec

        self._attach_video_surface()
        self._show_vlc_surface()

        media = self.vlc_instance.media_new(str(self.input_path))
        media.add_option(":no-input-fast-seek")
        if src_sec > 0.05:
            media.add_option(f":start-time={src_sec:.3f}")
        self.media_player.set_media(media)
        self.loaded_media_path = self.input_path

        if clip is None and is_timeline_time and hasattr(self, "nle_project") and self.nle_project.clips:
            self._in_gap_playback = True
            self._gap_last_wall_ts = time.monotonic()
        else:
            self._in_gap_playback = False
            self._seek_sync_target_sec = src_sec
            self._seek_sync_timestamp = time.monotonic()
            target_ms = int(max(0.0, src_sec) * 1000)
            self._playback_start_src_sec = src_sec
            self._playback_start_wall_ts = time.monotonic()
            self._vlc_last_perf = time.perf_counter()
            self._vlc_last_ms = -1
            self._vlc_clock_base_sec = src_sec
            self._vlc_clock_base_perf = time.perf_counter()
            self._vlc_smooth_sec = src_sec
            self._playback_audio_started = True
            self._playback_seek_pending = True
            self._playback_seek_start_ts = time.monotonic()
            self._playback_seek_target_ms = target_ms
            self._playback_seek_target_tl = self.nle_playhead_sec
            self._playback_seek_initial_ms = -1
            self._playback_seek_first_seen_ms = None
            self._vlc_initial_ms = target_ms
            self._vlc_seek_landed_ms = target_ms
            self._vlc_last_set_time_ms = target_ms
            try:
                self.media_player.set_pause(0)
            except Exception:
                pass
            self.media_player.play()
            self._apply_active_clip_playback_fx(clip)
            self.after(50, lambda c=clip: self._apply_active_clip_playback_fx(c))
            self.after(160, lambda c=clip: self._apply_active_clip_playback_fx(c))

        self.play_started_at = time.monotonic()
        self.apply_video_aspect_ratio()
        self.apply_video_color_adjustments()
        self._attach_vlc_subtitles_if_available()
        self._update_run_state()
        self._schedule_playback_tick()
        self._sync_live_video_overlay()
        self._refresh_play_button()

    def _seek_loaded_player(self, target_ms):
        if self.media_player and self.loaded_media_path == self.input_path and target_ms >= 0:
            self._vlc_last_set_time_ms = int(target_ms)
            self.media_player.set_time(int(target_ms))

    def pause_playback(self):
        self._is_user_paused = True
        self._in_gap_playback = False
        self._vlc_last_ms = None
        self._vlc_last_perf = None
        self._vlc_smooth_sec = None
        self._playback_audio_started = False
        self._playback_seek_pending = False
        cur_tl = self._current_timeline_seconds() if hasattr(self, "_current_timeline_seconds") else 0.0
        c_idx, clip, cur_src = self.nle_project.timeline_to_source(cur_tl) if hasattr(self, "nle_project") else (0, None, cur_tl)
        target_ms = int(max(0.0, cur_src) * 1000)
        self._playback_start_src_sec = cur_src
        self._playback_start_wall_ts = time.monotonic()
        self._vlc_last_set_time_ms = target_ms
        self._cancel_playback_tick()
        if self.media_player:
            try:
                self.media_player.set_pause(1)
            except Exception:
                try:
                    if self.media_player.is_playing():
                        self.media_player.pause()
                except Exception:
                    pass
        if getattr(self, "a1_audio_player", None):
            try:
                self.a1_audio_player.pause()
            except Exception:
                pass
        if getattr(self, "aux_audio_player", None):
            try:
                self.aux_audio_player.pause()
            except Exception:
                pass
        self._cancel_playback_tick()
        self._update_run_state()
        self._refresh_play_button()
        self._sync_live_video_overlay()
        self._show_studio_canvas()
        if clip is None:
            self._render_player_studio_canvas()
        else:
            self._request_fast_preview_frame(cur_src, force=True)

    def stop_playback(self, reset_position=True):
        self._is_user_paused = True
        self._in_gap_playback = False
        self._vlc_last_ms = None
        self._vlc_last_perf = None
        self._vlc_smooth_sec = None
        self._playback_audio_started = False
        self._playback_seek_pending = False
        self._vlc_initial_ms = None
        self._vlc_seek_landed_ms = None
        self._vlc_last_set_time_ms = None
        self._playback_start_src_sec = 0.0
        self._playback_start_wall_ts = time.monotonic()
        self._cancel_playback_tick()
        if self.media_player:
            self.media_player.stop()
        if getattr(self, "a1_audio_player", None):
            try:
                self.a1_audio_player.stop()
                self._a1_loaded_path = None
            except Exception:
                pass
        if getattr(self, "aux_audio_player", None):
            try:
                self.aux_audio_player.stop()
                self._aux_loaded_path = None
            except Exception:
                pass
        if reset_position:
            self.nle_playhead_sec = 0.0
            self.timeline_var.set(0.0)
            if hasattr(self, "davinci_timeline"):
                self.davinci_timeline.set_playhead(0.0)
            self._refresh_timeline_text()
        self._update_run_state()
        self._refresh_play_button()
        if hasattr(self, "input_path") and self.input_path and self.input_path.is_file() and self.input_path.suffix.lower() in convert.VIDEO_EXTS:
            self._show_studio_canvas()
            tl_sec = self._current_timeline_seconds()
            _idx, _c, src_sec = self.nle_project.timeline_to_source(tl_sec) if hasattr(self, "nle_project") else (0, None, tl_sec)
            self._request_fast_preview_frame(src_sec, force=True)

    def _cancel_playback_tick(self):
        if self.playback_tick:
            self.after_cancel(self.playback_tick)
            self.playback_tick = None

    def _schedule_playback_tick(self):
        if not self.media_player:
            return

        # 1. Seamless Gap Playback Handling
        if getattr(self, "_in_gap_playback", False):
            now = time.monotonic()
            dt = (now - getattr(self, "_gap_last_wall_ts", now)) * self.selected_playback_speed()
            self._gap_last_wall_ts = now
            new_tl = self.nle_playhead_sec + dt
            tot_tl = self._edited_total_duration() or 0.0

            c_idx, next_clip, src_sec = (
                self.nle_project.timeline_to_source(new_tl)
                if hasattr(self, "nle_project")
                else (0, None, new_tl)
            )
            if next_clip is not None:
                self._in_gap_playback = False
                self.active_playback_clip_idx = c_idx
                self.nle_playhead_sec = new_tl
                self.timeline_var.set(new_tl)
                if hasattr(self, "davinci_timeline"):
                    self.davinci_timeline.set_playhead(new_tl, auto_follow=True)
                target_clip_ms = int(max(0.0, src_sec) * 1000)
                self.media_player.set_time(target_clip_ms)
                self._playback_start_src_sec = src_sec
                self._playback_start_wall_ts = time.monotonic()
                self._vlc_last_perf = time.perf_counter()
                self._vlc_smooth_sec = src_sec
                self._vlc_last_ms = target_clip_ms
                self._vlc_last_set_time_ms = target_clip_ms
                self._playback_seek_pending = True
                self._playback_seek_start_ts = time.monotonic()
                self._playback_seek_target_ms = target_clip_ms
                self._playback_seek_target_tl = new_tl
                self._playback_seek_initial_ms = self.media_player.get_time() if self.media_player else -1
                self._playback_audio_started = True
                self.media_player.play()
                self._apply_active_clip_playback_fx(next_clip)
                self._sync_aux_audio_playback(new_tl, True)
                self._sync_a1_audio_playback(new_tl, True)
                self._show_vlc_surface()
                self._refresh_timeline_text()
                self.playback_tick = self.after(33, self._schedule_playback_tick)
                return
            elif new_tl >= tot_tl and tot_tl > 0:
                self._in_gap_playback = False
                self.nle_playhead_sec = tot_tl
                self.timeline_var.set(tot_tl)
                if hasattr(self, "davinci_timeline"):
                    self.davinci_timeline.set_playhead(tot_tl)
                self.pause_playback()
                return
            else:
                self.nle_playhead_sec = new_tl
                self.timeline_var.set(new_tl)
                if hasattr(self, "davinci_timeline"):
                    self.davinci_timeline.set_playhead(new_tl, auto_follow=True)
                self._sync_aux_audio_playback(new_tl, True)
                self._sync_a1_audio_playback(new_tl, True)
                self._show_studio_canvas()
                self._render_player_studio_canvas()
                self._refresh_timeline_text()
                self.playback_tick = self.after(33, self._schedule_playback_tick)
                return

        state = self.media_player.get_state()
        if state in {vlc.State.Ended, vlc.State.Error, vlc.State.Stopped}:
            if state == vlc.State.Stopped and self.play_started_at and time.monotonic() - self.play_started_at < 5:
                self.playback_tick = self.after(120, self._schedule_playback_tick)
                return
            if state == vlc.State.Ended:
                tot = self._edited_total_duration()
                if tot > 0:
                    self.nle_playhead_sec = tot
                    self.timeline_var.set(tot)
                    if hasattr(self, "davinci_timeline"):
                        self.davinci_timeline.set_playhead(tot)
                    self._refresh_timeline_text()
            self._update_run_state()
            self._refresh_play_button()
            self._sync_live_video_overlay()
            return

        duration_ms = self.media_player.get_length()
        if duration_ms > 0 and self.media_duration <= 0:
            self.media_duration = duration_ms / 1000.0
            if hasattr(self, "nle_project") and not self.nle_project.clips:
                try:
                    if hasattr(self.nle_project, "init_from_source"):
                        self.nle_project.init_from_source(self.media_duration, filename=self.input_path.name if self.input_path else "")
                    elif hasattr(self.nle_project, "reset_for_media"):
                        self.nle_project.reset_for_media(self.input_path, self.media_duration)
                    self._refresh_modular_export_combos()
                except Exception:
                    pass
            self.timeline_scale.configure(to=self._edited_total_duration() or self.media_duration)

        current_ms = self.media_player.get_time()
        now_perf = time.perf_counter()
        now_m = time.monotonic()

        spd = self.selected_playback_speed() if hasattr(self, "selected_playback_speed") else 1.0

        if getattr(self, "_playback_seek_pending", False):
            seek_target_ms = getattr(self, "_playback_seek_target_ms", 0)
            target_tl = getattr(self, "_playback_seek_target_tl", self.nle_playhead_sec)
            seek_start_ts = getattr(self, "_playback_seek_start_ts", now_m)
            seek_elapsed = now_m - seek_start_ts
            initial_ms = getattr(self, "_playback_seek_initial_ms", -1)

            first_seen = getattr(self, "_playback_seek_first_seen_ms", None)
            if current_ms > 0 and first_seen is None:
                # In VLC, after set_time(), it may return 0 or old stale time before decoding.
                # Only accept first_seen when current_ms is close to or past seek_target_ms:
                if seek_target_ms <= 50 or current_ms >= (seek_target_ms - 250):
                    self._playback_seek_first_seen_ms = current_ms
                    first_seen = current_ms

            # True monotonic advancement check:
            # VLC has legitimately started presentation ONLY when:
            # 1. media_player is actually playing, AND
            # 2. current_ms has advanced past the start threshold (not just stagnant clock jitter)
            is_playing = bool(self.media_player.is_playing()) if self.media_player else False
            has_started = False
            if is_playing and current_ms > 0:
                if seek_target_ms <= 50:
                    if current_ms >= 30:
                        has_started = True
                else:
                    if first_seen is not None and current_ms >= first_seen + 25:
                        has_started = True
                    elif current_ms >= seek_target_ms + 35:
                        has_started = True
                    elif initial_ms > 0 and abs(initial_ms - seek_target_ms) <= 50 and current_ms >= initial_ms + 25:
                        has_started = True

            # Hard timeout fallback after 4.0s to prevent lockup on corrupted streams
            timed_out = seek_elapsed > 4.0
            has_landed = has_started or timed_out

            if not has_landed:
                self.nle_playhead_sec = target_tl
                self.timeline_var.set(target_tl)
                if hasattr(self, "davinci_timeline"):
                    self.davinci_timeline.set_playhead(target_tl, auto_follow=True)
                self._vlc_last_perf = now_perf
                self._refresh_timeline_text(playhead_only=True)
                if hasattr(self, "_render_live_playback_overlays") and self._is_playing():
                    self._render_live_playback_overlays(target_tl)
                self.playback_tick = self.after(16, self._schedule_playback_tick)
                return
            else:
                self._playback_seek_pending = False
                self._playback_seek_first_seen_ms = None
                self._show_vlc_surface()
                vlc_s = (current_ms / 1000.0) if current_ms > 0 else (seek_target_ms / 1000.0)
                self._vlc_smooth_sec = vlc_s
                self._vlc_last_perf = now_perf
                self._vlc_last_ms = current_ms
                self._vlc_last_set_time_ms = current_ms

        last_perf = getattr(self, "_vlc_last_perf", now_perf)
        self._vlc_last_perf = now_perf
        dt = max(0.0, min(0.08, (now_perf - last_perf) * spd))

        cur_smooth = getattr(self, "_vlc_smooth_sec", (current_ms / 1000.0) if current_ms > 0 else 0.0)
        candidate = cur_smooth + dt

        # High-resolution presentation lock against VLC presentation clock:
        # HARD CLAMP: Candidate can NEVER lead VLC presentation by more than 40ms!
        # If VLC drops frames, buffers WASAPI, or hardware decoder lags, candidate immediately clamps!
        if current_ms > 0:
            vlc_s = current_ms / 1000.0
            if candidate > vlc_s + 0.040:
                candidate = vlc_s + 0.040
            elif candidate < vlc_s - 0.040:
                candidate = vlc_s - 0.040

        self._vlc_smooth_sec = candidate
        src_now = candidate

        if hasattr(self, "nle_project") and self.nle_project.clips:
            c_idx = getattr(self, "active_playback_clip_idx", 0)
            if not (0 <= c_idx < len(self.nle_project.clips)):
                c_idx = 0
                self.active_playback_clip_idx = 0
            cur_c = self.nle_project.clips[c_idx]

            if src_now >= cur_c["src_end"] - 0.04:
                if c_idx + 1 < len(self.nle_project.clips):
                    nxt_c = self.nle_project.clips[c_idx + 1]
                    gap = nxt_c["tl_start"] - cur_c["tl_end"]
                    if gap >= 0.04:
                        self.active_playback_clip_idx = c_idx + 1
                        self._in_gap_playback = True
                        self._gap_last_wall_ts = time.monotonic()
                        self.nle_playhead_sec = cur_c["tl_end"]
                        self.timeline_var.set(self.nle_playhead_sec)
                        if hasattr(self, "davinci_timeline"):
                            self.davinci_timeline.set_playhead(self.nle_playhead_sec, auto_follow=True)
                        try:
                            self.media_player.set_pause(1)
                        except Exception:
                            self.media_player.pause()
                        self._show_studio_canvas()
                        self._render_player_studio_canvas()
                        self._refresh_timeline_text()
                        self.playback_tick = self.after(33, self._schedule_playback_tick)
                        return
                    else:
                        self.active_playback_clip_idx = c_idx + 1
                        target_cut_ms = int(nxt_c["src_start"] * 1000)
                        if abs(nxt_c["src_start"] - src_now) > 0.04:
                            # Jump across cut seam frame-accurately:
                            self.media_player.set_time(target_cut_ms)
                            self._playback_seek_pending = True
                            self._playback_seek_start_ts = time.monotonic()
                            self._playback_seek_target_ms = target_cut_ms
                            self._playback_seek_target_tl = nxt_c["tl_start"]
                            self._playback_seek_initial_ms = self.media_player.get_time() if self.media_player else -1
                            self._playback_seek_first_seen_ms = None
                            self._vlc_clock_base_sec = nxt_c["src_start"]
                            self._vlc_clock_base_perf = time.perf_counter()
                            self._vlc_last_ms = target_cut_ms
                            self._vlc_last_set_time_ms = target_cut_ms
                        self._apply_active_clip_playback_fx(nxt_c)
                        self._sync_transform_sliders_from_state()
                        src_now = nxt_c["src_start"]
                        tl_now = nxt_c["tl_start"]
                else:
                    tot_tl = self.nle_project.total_duration
                    self.nle_playhead_sec = tot_tl
                    self.timeline_var.set(tot_tl)
                    if hasattr(self, "davinci_timeline"):
                        self.davinci_timeline.set_playhead(tot_tl)
                    self.pause_playback()
                    return
            else:
                clip_spd = max(0.25, float(cur_c.get("speed", 1.0)))
                tl_now = min(cur_c["tl_end"], cur_c["tl_start"] + max(0.0, src_now - cur_c["src_start"]) / clip_spd)
        else:
            tl_now = src_now

        self.nle_playhead_sec = tl_now
        self.timeline_var.set(tl_now)
        if hasattr(self, "davinci_timeline"):
            self.davinci_timeline.set_playhead(tl_now, auto_follow=True)

        if hasattr(self, "_render_live_playback_overlays") and self._is_playing():
            self._render_live_playback_overlays(tl_now)

        now_aux_m = time.monotonic()
        if now_aux_m - getattr(self, "_last_aux_audio_sync_ts", 0.0) > 0.08:
            self._last_aux_audio_sync_ts = now_aux_m
            self._sync_aux_audio_playback(tl_now, True)
            self._sync_a1_audio_playback(tl_now, True)

        th_dlg = getattr(self, "_theater_dialog", None)
        if th_dlg is not None and th_dlg.winfo_exists():
            tot_d = self._edited_total_duration() or getattr(self, "media_duration", 0) or 1.0
            th_dlg.update_playback_transport(tl_now, tot_d)

        if not self._is_playing() and getattr(self, "studio_live_preview_mode", False) and hasattr(self, "player_studio_canvas") and self.player_studio_canvas.winfo_ismapped():
            self._request_fast_preview_frame(src_now)

        self._refresh_timeline_text(playhead_only=True)
        self._refresh_play_button()
        th_dlg = getattr(self, "_theater_dialog", None)
        is_th_open = (th_dlg is not None and th_dlg.winfo_exists())
        if not is_th_open and getattr(self, "video_expanded", False):
            self.video_expanded = False
            if hasattr(self, "expand_video_button"):
                is_ar = (self.language_var.get() == "العربية") if hasattr(self, "language_var") else True
                self.expand_video_button.configure(text="⛶ تكبير" if is_ar else "⛶ Fullscreen")
        tick_ms = 20 if (self.media_player and self.media_player.is_playing()) else 40
        self.playback_tick = self.after(tick_ms, self._schedule_playback_tick)

    def _sync_aux_audio_playback(self, tl_sec: float, is_playing: bool):
        if not vlc or not getattr(self, "vlc_instance", None):
            return
        if not hasattr(self, "aux_audio_player") or self.aux_audio_player is None:
            try:
                self.aux_audio_player = self.vlc_instance.media_player_new()
                self._aux_loaded_path = None
            except Exception:
                self.aux_audio_player = None
                return

        if not is_playing or not hasattr(self, "nle_project"):
            if self.aux_audio_player and self.aux_audio_player.is_playing():
                try:
                    self.aux_audio_player.pause()
                except Exception:
                    pass
            return

        a2_on = self.nle_project.track_enabled.get("A2", True)
        audio_items = getattr(self.nle_project, "audio_items", [])
        if not a2_on or not audio_items:
            if self.aux_audio_player and self.aux_audio_player.is_playing():
                try:
                    self.aux_audio_player.pause()
                except Exception:
                    pass
            return

        # Find active audio item at tl_sec
        active_item = None
        for it in audio_items:
            if not it.get("enabled", True) or it.get("muted", False):
                continue
            s = float(it.get("start_sec", 0.0))
            e = float(it.get("end_sec", s + 10.0))
            if s <= tl_sec < e:
                active_item = it
                break

        if not active_item:
            if self.aux_audio_player and self.aux_audio_player.is_playing():
                try:
                    self.aux_audio_player.pause()
                except Exception:
                    pass
            return

        p = str(active_item.get("audio_path", "")).strip()
        if not p or not Path(p).is_file():
            if self.aux_audio_player and self.aux_audio_player.is_playing():
                try:
                    self.aux_audio_player.pause()
                except Exception:
                    pass
            return

        s_sec = float(active_item.get("start_sec", 0.0))
        offset_ms = int(max(0.0, tl_sec - s_sec) * 1000)
        base_v = float(self.volume_var.get()) if hasattr(self, "volume_var") else 100.0
        item_v = float(active_item.get("volume", 1.0))
        vol_pct = max(0, min(200, int(round(base_v * item_v))))

        try:
            if getattr(self, "_aux_loaded_path", None) != p:
                media = self.vlc_instance.media_new(p)
                self.aux_audio_player.set_media(media)
                self._aux_loaded_path = p
                self.aux_audio_player.play()
                self.aux_audio_player.set_time(offset_ms)
            else:
                cur_t = self.aux_audio_player.get_time()
                if abs(cur_t - offset_ms) > 300:
                    self.aux_audio_player.set_time(offset_ms)
                if not self.aux_audio_player.is_playing():
                    self.aux_audio_player.play()
            self.aux_audio_player.audio_set_volume(vol_pct)
        except Exception:
            pass

    def _is_a1_shifted(self) -> bool:
        if not hasattr(self, "nle_project") or not self.nle_project.clips:
            return False
        for c in self.nle_project.clips:
            if c.get("audio_tl_start") is not None:
                v_s = float(c.get("tl_start", 0.0))
                a_s = float(c["audio_tl_start"])
                if abs(a_s - v_s) > 0.04:
                    return True
        return False

    def _sync_a1_audio_playback(self, tl_sec: float, is_playing: bool):
        if not vlc or not getattr(self, "vlc_instance", None):
            return
        if not self._is_a1_shifted():
            if getattr(self, "a1_audio_player", None) and self.a1_audio_player.is_playing():
                try:
                    self.a1_audio_player.pause()
                except Exception:
                    pass
            # If media_player was muted because of previously shifted audio, unmute it now
            if getattr(self, "media_player", None) and self.media_player.audio_get_mute():
                self._apply_active_clip_playback_fx()
            return

        if not hasattr(self, "a1_audio_player") or self.a1_audio_player is None:
            try:
                self.a1_audio_player = self.vlc_instance.media_player_new()
                self._a1_loaded_path = None
            except Exception:
                self.a1_audio_player = None
                return

        a1_on = self.nle_project.track_enabled.get("A1", True) if hasattr(self, "nle_project") else True
        if not a1_on or not hasattr(self, "nle_project") or not self.nle_project.clips:
            if self.a1_audio_player and self.a1_audio_player.is_playing():
                try:
                    self.a1_audio_player.pause()
                except Exception:
                    pass
            return

        active_c = None
        for c in self.nle_project.clips:
            a_s = float(c.get("audio_tl_start", c.get("tl_start", 0.0)))
            a_dur = float(c.get("audio_tl_dur", float(c.get("tl_dur", 1.0))))
            a_e = a_s + a_dur
            if a_s <= tl_sec < a_e:
                active_c = c
                break

        if not active_c or bool(active_c.get("muted", False)):
            if self.a1_audio_player and self.a1_audio_player.is_playing():
                try:
                    self.a1_audio_player.pause()
                except Exception:
                    pass
            return

        p = str(active_c.get("file_path") or getattr(self.nle_project, "source_path_str", "") or getattr(self, "input_path", "")).strip()
        if not p or not Path(p).is_file():
            if self.a1_audio_player and self.a1_audio_player.is_playing():
                try:
                    self.a1_audio_player.pause()
                except Exception:
                    pass
            return

        a_s = float(active_c.get("audio_tl_start", active_c.get("tl_start", 0.0)))
        clip_spd = max(0.25, float(active_c.get("speed", 1.0)))
        base_spd = self.selected_playback_speed() if hasattr(self, "selected_playback_speed") else 1.0
        eff_spd = max(0.25, min(4.0, base_spd * clip_spd))

        a_src_offset = max(0.0, tl_sec - a_s) * clip_spd
        a_src_start = float(active_c.get("audio_src_start", active_c["src_start"]))
        target_ms = int(max(0.0, a_src_start + a_src_offset) * 1000)

        base_v = float(self.volume_var.get()) if hasattr(self, "volume_var") else 100.0
        clip_v = float(active_c.get("volume", 1.0))
        gain_db = 0.0
        try:
            gain_db = float(self.boost_gain_var.get())
        except Exception:
            gain_db = 0.0
        gain_mult = min(2.5, max(0.1, 10.0 ** (gain_db / 20.0))) if abs(gain_db) > 0.1 else 1.0
        scale_factor = gain_mult if gain_mult < 1.0 else (1.0 + (gain_mult - 1.0) * 0.4)
        vol_pct = max(0, min(200, int(round(base_v * clip_v * scale_factor))))

        if not is_playing:
            if self.a1_audio_player:
                try:
                    if self.a1_audio_player.is_playing():
                        self.a1_audio_player.pause()
                    if getattr(self, "_a1_loaded_path", None) == p:
                        self.a1_audio_player.set_time(target_ms)
                except Exception:
                    pass
            return

        try:
            if getattr(self, "_a1_loaded_path", None) != p:
                media = self.vlc_instance.media_new(p)
                media.add_option(":no-video")
                self.a1_audio_player.set_media(media)
                self.a1_audio_player.video_set_track(-1)
                self._a1_loaded_path = p
                self.a1_audio_player.play()
                self.a1_audio_player.set_time(target_ms)
            else:
                cur_t = self.a1_audio_player.get_time()
                if abs(cur_t - target_ms) > 280:
                    self.a1_audio_player.set_time(target_ms)
                if not self.a1_audio_player.is_playing():
                    self.a1_audio_player.play()
            self.a1_audio_player.set_rate(eff_spd)
            self.a1_audio_player.audio_set_volume(vol_pct)
        except Exception:
            pass
