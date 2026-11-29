"""
Studio Canvas Controller Mixin
Handles interactive player canvas rendering, pan/zoom transformations,
overlay manipulation (gizmo, handles, dragging), HUD drawing, and fullscreen/theater mode.
"""

import math
import sys
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from PIL import Image, ImageTk

from video_studio.aspect_ratios import (
    ASPECT_RATIOS,
    TRANSFORM_CHANNEL_COLORS,
    clamp_pan_for_transform,
    render_transformed_pil_frame,
    normalize_transform_keyframes,
    interpolate_transform_keyframes,
    interpolate_transform_keyframes_full,
    slice_keyframes_for_clip,
)
from video_studio.color_grading import apply_color_to_image, is_color_neutral, extract_video_sample_frame
from video_studio.branding import (
    render_text_card_pil,
    apply_opacity_and_rotation,
)
from video_studio.arabic_support import prepare_arabic_for_rendering
from video_studio.icons_library import ICON_PRESETS, render_media_overlay_pil
from ui_dialogs.icon_picker_dialog import IconPickerDialog
import convert


def evaluate_item_animation(item: dict, current_tl_sec: float, ref_box_w: int = 1080, ref_box_h: int = 1920) -> tuple:
    """
    Evaluates in/out animation for an overlay item (Image, Icon, Text, Logo) at timeline time.
    Returns (opacity_mult, offset_x_px, offset_y_px, scale_mult, rotation_deg).
    Supports 18 entrance presets and 12 exit presets with smooth cubic easing and spring dynamics.
    """
    anim_in = str(item.get("anim_in", "none") or "none").lower()
    anim_out = str(item.get("anim_out", "none") or "none").lower()
    base_dur = float(item.get("anim_dur", 0.5) or 0.5)
    dur_in_val = float(item.get("anim_dur_in", base_dur) or base_dur)
    dur_out_val = float(item.get("anim_dur_out", base_dur) or base_dur)

    if item.get("full_duration", False):
        return (1.0, 0, 0, 1.0, 0.0)

    s = float(item.get("start_sec", 0.0) or 0.0)
    e = float(item.get("end_sec", s + 5.0) or (s + 5.0))
    t = float(current_tl_sec)

    if t < s or t > e:
        return (0.0, 0, 0, 1.0, 0.0)

    opacity = 1.0
    off_x = 0
    off_y = 0
    scale = 1.0
    rot = 0.0

    # Total duration clamp for animation duration
    dur_in = min(max(0.08, min(3.0, dur_in_val)), max(0.05, (e - s) * 0.49))
    dur_out = min(max(0.08, min(3.0, dur_out_val)), max(0.05, (e - s) * 0.49))

    # ---------------- 1. In-Animation (Entrance) ----------------
    if anim_in != "none" and s <= t < s + dur_in:
        p = max(0.0, min(1.0, (t - s) / dur_in))
        ease_out = 1.0 - ((1.0 - p) ** 3)
        ease_in_out = p * p * (3.0 - 2.0 * p)

        if anim_in == "fade":
            opacity *= ease_in_out

        elif anim_in == "tilt_slide_up":
            # Diagonal tilt slide-in (matches reference video entrance)
            off_y += int((1.0 - ease_out) * (ref_box_h * 0.22))
            off_x -= int((1.0 - ease_out) * (ref_box_w * 0.04))
            rot += -12.0 * (1.0 - ease_out)
            opacity *= ease_out

        elif anim_in == "tilt_slide_down":
            off_y -= int((1.0 - ease_out) * (ref_box_h * 0.22))
            off_x -= int((1.0 - ease_out) * (ref_box_w * 0.04))
            rot += 12.0 * (1.0 - ease_out)
            opacity *= ease_out

        elif anim_in in ("slide_up", "slide_bottom"):
            off_y += int((1.0 - ease_out) * (ref_box_h * 0.22))
            opacity *= ease_out

        elif anim_in in ("slide_down", "slide_top"):
            off_y -= int((1.0 - ease_out) * (ref_box_h * 0.22))
            opacity *= ease_out

        elif anim_in in ("slide_left",):
            off_x += int((1.0 - ease_out) * (ref_box_w * 0.30))
            opacity *= ease_out

        elif anim_in in ("slide_right",):
            off_x -= int((1.0 - ease_out) * (ref_box_w * 0.30))
            opacity *= ease_out

        elif anim_in == "float_in":
            off_y += int((1.0 - ease_in_out) * (ref_box_h * 0.08))
            opacity *= ease_in_out

        elif anim_in == "bounce":
            bounce_w = math.sin(p * math.pi * 2.5) * (1.0 - p) * 0.25
            off_y += int((1.0 - ease_out) * (ref_box_h * 0.20) - bounce_w * (ref_box_h * 0.15))
            scale *= max(0.1, (0.5 + 0.5 * ease_out) + bounce_w)
            opacity *= min(1.0, p * 2.5)

        elif anim_in in ("pop", "snap"):
            if p < 0.70:
                scale *= max(0.05, 0.10 + 0.98 * (p / 0.70))
            else:
                scale *= (1.08 - 0.08 * ((p - 0.70) / 0.30))
            opacity *= min(1.0, p * 2.5)

        elif anim_in in ("zoom_in", "zoom"):
            scale *= max(0.05, 0.05 + 0.95 * ease_out)
            opacity *= ease_out

        elif anim_in == "zoom_out":
            scale *= max(0.2, 1.80 - 0.80 * ease_out)
            opacity *= ease_out

        elif anim_in == "dramatic_zoom":
            scale *= max(0.2, 3.2 - 2.2 * (p ** 0.5))
            opacity *= min(1.0, p * 2.2)

        elif anim_in == "spin_in":
            rot -= 360.0 * (1.0 - ease_out)
            scale *= max(0.1, 0.20 + 0.80 * ease_out)
            opacity *= ease_out

        elif anim_in == "drop_in":
            drop_curve = (1.0 - p) * (1.0 - p)
            rebound = (math.sin((p - 0.80) / 0.20 * math.pi) * 16) if p > 0.80 else 0
            off_y -= int(drop_curve * (ref_box_h * 0.45) - rebound)
            opacity *= min(1.0, p * 2.5)

        elif anim_in == "flash":
            if p < 0.25:
                opacity *= 1.0 if int(p * 40) % 2 == 0 else 0.2
            else:
                opacity *= 1.0

        elif anim_in == "glitch":
            jitter = (1.0 - p)
            off_x += int(math.sin(p * 50.0) * jitter * 24)
            off_y += int(math.cos(p * 40.0) * jitter * 12)
            opacity *= min(1.0, p * 2.5)

    # ---------------- 2. Out-Animation (Exit) ----------------
    if anim_out != "none" and e - dur_out < t <= e:
        p = max(0.0, min(1.0, (e - t) / dur_out))
        q = 1.0 - p
        q2 = q * q

        if anim_out == "fade":
            opacity *= (p * p * (3.0 - 2.0 * p))

        elif anim_out in ("slide_down", "slide_bottom"):
            # Smooth slide down off-screen (matches reference video exit)
            off_y += int(q2 * (ref_box_h * 0.35))
            opacity *= max(0.0, p * 1.4 - 0.4)

        elif anim_out in ("slide_up", "slide_top"):
            off_y -= int(q2 * (ref_box_h * 0.35))
            opacity *= max(0.0, p * 1.4 - 0.4)

        elif anim_out in ("slide_left",):
            off_x -= int(q2 * (ref_box_w * 0.40))
            opacity *= max(0.0, p * 1.4 - 0.4)

        elif anim_out in ("slide_right",):
            off_x += int(q2 * (ref_box_w * 0.40))
            opacity *= max(0.0, p * 1.4 - 0.4)

        elif anim_out == "tilt_slide_down":
            off_y += int(q2 * (ref_box_h * 0.35))
            rot += 12.0 * q
            opacity *= max(0.0, p)

        elif anim_out in ("shrink",):
            scale *= max(0.05, 0.10 + 0.90 * p)
            opacity *= p

        elif anim_out in ("zoom_out", "zoom"):
            scale *= (1.0 + q * 1.5)
            opacity *= max(0.0, p)

        elif anim_out == "spin_out":
            rot += 360.0 * q
            scale *= max(0.05, p)
            opacity *= p

        elif anim_out == "drop_out":
            off_y += int((q ** 3) * (ref_box_h * 0.50))
            opacity *= p

        elif anim_out == "flash":
            if q > 0.70:
                opacity *= 0.0 if int(q * 40) % 2 == 0 else 0.8
            else:
                opacity *= 1.0

    return (max(0.0, min(1.0, opacity)), off_x, off_y, max(0.05, scale), rot)


class StudioCanvasMixin:
    """Provides interactive Studio Canvas and Video Transform methods for MediaAudioStudioApp."""

    # -------------------------------------------------------------------------
    # -------------------------------------------------------------------------
    # Surface & Fullscreen Management
    # -------------------------------------------------------------------------
    def _get_player_video_box_metrics(self, cw: int, ch: int):
        """Calculates precise pixel geometry for the video frame inside the viewer."""
        ratio_key = self.trim_aspect_var.get() if hasattr(self, "trim_aspect_var") else "original"
        has_frame = self._cached_player_frame is not None
        if has_frame:
            orig_w, orig_h = self._cached_player_frame.size
            src_aspect = orig_w / max(1, orig_h)
        elif getattr(self, "media_width", 0) and getattr(self, "media_height", 0):
            src_aspect = float(self.media_width) / max(1.0, float(self.media_height))
        else:
            src_aspect = 16.0 / 9.0

        aspect_Lookup = {
            "9:16": 9.0 / 16.0,
            "1:1": 1.0,
            "4:5": 4.0 / 5.0,
            "4:3": 4.0 / 3.0,
            "16:9": 16.0 / 9.0,
        }
        target_aspect = aspect_Lookup.get(ratio_key, src_aspect)

        pad_y = 16
        pad_x = 16
        avail_h = max(40, ch - (pad_y * 2) - 14)
        avail_w = max(40, cw - (pad_x * 2))
        box_h = avail_h
        box_w = max(24, int(round(box_h * target_aspect)))
        if box_w > avail_w:
            box_w = avail_w
            box_h = max(24, int(round(box_w / target_aspect)))

        vx0 = max(pad_x, (cw - box_w) // 2)
        vy0 = max(pad_y, (ch - 16 - box_h) // 2)
        return vx0, vy0, box_w, box_h, target_aspect, ratio_key

    def _ensure_playback_overlay(self):
        """Creates or returns the transparent top-level overlay canvas for live VLC playback rendering."""
        ov = getattr(self, "_playback_overlay_window", None)
        if ov is not None and ov.winfo_exists():
            return ov

        ov = tk.Toplevel(self)
        ov.overrideredirect(True)
        try:
            ov.attributes("-transparentcolor", "#000001")
        except Exception:
            pass
        ov.config(bg="#000001")

        canv = tk.Canvas(ov, bg="#000001", highlightthickness=0, takefocus=0)
        canv.pack(fill="both", expand=True)

        canv.bind("<Button-1>", self._on_playback_overlay_click)
        canv.bind("<Double-Button-1>", lambda _e: self.toggle_video_size())
        canv.bind("<MouseWheel>", lambda e: self._on_player_canvas_mousewheel(e) if hasattr(self, "_on_player_canvas_mousewheel") else None)
        canv.bind("<Button-3>", lambda e: self._show_player_canvas_context_menu(e) if hasattr(self, "_show_player_canvas_context_menu") else None)
        canv.bind("<space>", lambda _e: self.toggle_play_pause())

        self._playback_overlay_window = ov
        self._playback_overlay_canvas = canv
        self._playback_overlay_photo_refs = []
        ov.withdraw()
        return ov

    def _sync_playback_overlay_geometry(self):
        """Positions the live playback overlay exactly over the player panel."""
        ov = getattr(self, "_playback_overlay_window", None)
        if ov is None or not ov.winfo_exists():
            return
        if not hasattr(self, "player_studio_canvas") or not self.player_studio_canvas.winfo_ismapped():
            return
        try:
            x = self.player_studio_canvas.winfo_rootx()
            y = self.player_studio_canvas.winfo_rooty()
            w = self.player_studio_canvas.winfo_width()
            h = self.player_studio_canvas.winfo_height()
            if w > 20 and h > 20:
                cur_geo = getattr(self, "_last_playback_overlay_geo", None)
                new_geo = (w, h, x, y)
                if cur_geo != new_geo:
                    self._last_playback_overlay_geo = new_geo
                    ov.geometry(f"{w}x{h}+{x}+{y}")
        except Exception:
            pass

    def _show_playback_overlay(self):
        """Displays and lifts the live overlay window above the VLC video surface."""
        ov = self._ensure_playback_overlay()
        self._sync_playback_overlay_geometry()
        try:
            ov.deiconify()
            ov.lift()
        except Exception:
            pass

    def _hide_playback_overlay(self):
        """Hides the live overlay window."""
        ov = getattr(self, "_playback_overlay_window", None)
        if ov is not None and ov.winfo_exists():
            try:
                ov.withdraw()
            except Exception:
                pass

    def _hit_test_player_canvas(self, mx: int, my: int):
        """Hit-tests canvas elements registered in element boxes, returning the top-most element reference."""
        boxes = getattr(self, "player_canvas_element_boxes", {})
        for elem_ref, box in reversed(list(boxes.items())):
            x0, y0, x1, y1 = box.get("rect", (0, 0, 0, 0))
            if x0 <= mx <= x1 and y0 <= my <= y1:
                return elem_ref
        return None

    def _on_playback_overlay_click(self, event):
        """Handles user clicking directly on the live player canvas during playback."""
        self.pause_playback()
        hit = self._hit_test_player_canvas(event.x, event.y)
        if hit:
            self.player_canvas_selected = hit
            if hasattr(self, "_show_inspector_context"):
                self._show_inspector_context("overlay")
            if hasattr(self, "_update_inspector_properties"):
                self._update_inspector_properties()
            if hasattr(self, "davinci_timeline"):
                self.davinci_timeline.selected_ref = hit
                self.davinci_timeline.redraw()
            if hasattr(self, "_render_player_studio_canvas"):
                self._render_player_studio_canvas()

    def _show_vlc_surface(self, preserve_mode: bool = False):
        if not preserve_mode:
            self.studio_live_preview_mode = False
        if hasattr(self, "video_surface") and hasattr(self, "player_studio_canvas"):
            cw = max(40, self.player_studio_canvas.winfo_width())
            ch = max(40, self.player_studio_canvas.winfo_height())
            vx0, vy0, box_w, box_h, _aspect, _ratio_key = self._get_player_video_box_metrics(cw, ch)
            self.video_surface.place(in_=self.player_studio_canvas, x=vx0, y=vy0, width=box_w, height=box_h)
            try:
                tk.Misc.tkraise(self.video_surface)
            except Exception:
                try:
                    self.video_surface.tk.call("raise", self.video_surface._w)
                except Exception:
                    pass
        if hasattr(self, "studio_toggle_btn"):
            is_ar = self.language_var.get() == "العربية"
            self.studio_toggle_btn.configure(text="🎨 استوديو المونتاج" if is_ar else "🎨 Studio Preview")
        if getattr(self, "media_player", None) and hasattr(self, "_attach_video_surface"):
            self._attach_video_surface()
            self.apply_video_aspect_ratio()
            self.apply_video_color_adjustments()

    def _show_studio_canvas(self, preserve_mode: bool = False):
        if not preserve_mode:
            self.studio_live_preview_mode = True
        self._hide_playback_overlay()
        if hasattr(self, "video_surface"):
            try:
                self.video_surface.place_forget()
                self.video_surface.place(x=-9999, y=-9999, width=1, height=1)
                self.video_surface.lower()
            except Exception:
                pass
        if hasattr(self, "player_studio_canvas"):
            try:
                tk.Misc.tkraise(self.player_studio_canvas)
            except Exception:
                try:
                    self.player_studio_canvas.tk.call("raise", self.player_studio_canvas._w)
                except Exception:
                    pass
            self._render_player_studio_canvas()
        if hasattr(self, "studio_toggle_btn"):
            is_ar = self.language_var.get() == "العربية"
            if getattr(self, "studio_live_preview_mode", False):
                self.studio_toggle_btn.configure(text="📺 المعاينة المباشرة" if is_ar else "📺 Direct Preview")
            else:
                self.studio_toggle_btn.configure(text="🎨 استوديو المونتاج" if is_ar else "🎨 Studio Preview")

    def toggle_studio_view(self):
        if getattr(self, "studio_live_preview_mode", False) and hasattr(self, "player_studio_canvas") and self.player_studio_canvas.winfo_ismapped():
            self.studio_live_preview_mode = False
            self._show_vlc_surface()
        else:
            self.studio_live_preview_mode = True
            self._show_studio_canvas()
            tl_sec = self._current_timeline_seconds()
            _idx, _c, src_sec = self.nle_project.timeline_to_source(tl_sec) if hasattr(self, "nle_project") else (0, None, tl_sec)
            self._request_fast_preview_frame(src_sec, force=not self._is_playing())

    def toggle_video_size(self):
        th_dlg = getattr(self, "_theater_dialog", None)
        if getattr(self, "video_expanded", False) or (th_dlg is not None and th_dlg.winfo_exists()):
            self._exit_video_fullscreen()
        else:
            self._enter_video_fullscreen()

    def _enter_video_fullscreen(self):
        th_dlg = getattr(self, "_theater_dialog", None)
        if th_dlg is not None and th_dlg.winfo_exists():
            th_dlg.lift()
            th_dlg.focus_set()
            return

        from ui_dialogs.video_theater_dialog import VideoTheaterDialog
        self._theater_dialog = VideoTheaterDialog(self)
        self.video_expanded = True
        is_ar = (self.language_var.get() == "العربية") if hasattr(self, "language_var") else True
        if hasattr(self, "expand_video_button"):
            self.expand_video_button.configure(text="✕ تصغير" if is_ar else "✕ Exit Full")

    def _exit_video_fullscreen(self):
        th_dlg = getattr(self, "_theater_dialog", None)
        if th_dlg is not None and th_dlg.winfo_exists():
            try:
                th_dlg.close()
            except Exception:
                pass
        self._theater_dialog = None
        self.video_expanded = False
        is_ar = (self.language_var.get() == "العربية") if hasattr(self, "language_var") else True
        if hasattr(self, "expand_video_button"):
            self.expand_video_button.configure(text="⛶ تكبير" if is_ar else "⛶ Fullscreen")
        if getattr(self, "studio_live_preview_mode", False):
            self._show_studio_canvas()
        else:
            self._show_vlc_surface()
            self._attach_video_surface()
            self.apply_video_aspect_ratio()
            self.apply_video_color_adjustments()
        if hasattr(self, "_reapply_dark_titlebar"):
            self._reapply_dark_titlebar()
        self.after(50, self._sync_live_video_overlay)

    # -------------------------------------------------------------------------
    # Frame Extraction & Off-Thread Composition
    # -------------------------------------------------------------------------
    def _present_studio_frame_fast(self):
        self._studio_paint_pending = False
        if self._is_playing() and not getattr(self, "studio_live_preview_mode", False):
            return
        try:
            self._render_player_studio_canvas()
            th_dlg = getattr(self, "_theater_dialog", None)
            if th_dlg is not None and th_dlg.winfo_exists():
                th_dlg.refresh_preview()
        except Exception:
            pass

    def _request_fast_preview_frame(self, src_timestamp_sec: float, force: bool = False):
        if not self.input_path or not self.input_path.is_file():
            self._cached_player_frame = None
            self._ready_composed_video = None
            self._render_player_studio_canvas()
            return
        if self.input_path.suffix.lower() not in convert.VIDEO_EXTS:
            self._cached_player_frame = None
            self._ready_composed_video = None
            self._render_player_studio_canvas()
            return

        ts = max(0.0, float(src_timestamp_sec or 0.0))
        if (
            not force
            and self._cached_player_frame_path == self.input_path
            and abs(self._cached_player_frame_ts - ts) < 0.022
            and self._cached_player_frame is not None
        ):
            self._render_player_studio_canvas()
            return

        req_tl_sec = float(getattr(self, "nle_playhead_sec", 0.0))
        req_c_idx = getattr(self, "active_playback_clip_idx", 0)
        self._preview_request_id = getattr(self, "_preview_request_id", 0) + 1
        self._pending_preview_ts = (ts, force, self._preview_request_id, req_tl_sec, req_c_idx)
        if getattr(self, "_preview_decode_busy", False):
            return
        self._preview_decode_busy = True

        def _decode_loop():
            try:
                while True:
                    req = getattr(self, "_pending_preview_ts", None)
                    if req is None:
                        break
                    self._pending_preview_ts = None
                    req_ts, _req_force, request_id, tl_sec_snap, c_idx_snap = req
                    vpath = self.input_path
                    if not vpath or not vpath.is_file():
                        break
                    is_playing = bool(hasattr(self, "_is_playing") and self._is_playing())
                    preview_dim = 640 if is_playing else (1280 if _req_force else 854)
                    if is_playing and getattr(self, "studio_live_preview_mode", False):
                        cancelled = lambda: (
                            vpath != self.input_path
                            or not getattr(self, "studio_live_preview_mode", False)
                        )
                    else:
                        cancelled = lambda: (
                            request_id != self._preview_request_id
                            or vpath != self.input_path
                            or (self._is_playing() and not getattr(self, "studio_live_preview_mode", False))
                        )
                    frame = self.fast_preview.get_frame(vpath, req_ts, max_dim=preview_dim, fast_mode=False, is_cancelled=cancelled)
                    if cancelled():
                        # Newer scrub/seek position arrived; drop stale frame immediately without heavy composition
                        continue
                    if frame is not None and vpath == self.input_path:
                        self._cached_player_frame = frame
                        self._cached_player_frame_ts = req_ts
                        self._cached_player_frame_path = vpath

                        try:
                            vx0, vy0, vx1, vy1 = getattr(self, "_player_canvas_video_box", (0, 0, 0, 0))
                            bw = max(24, int(vx1 - vx0))
                            bh = max(24, int(vy1 - vy0))
                            if bw >= 40 and bh >= 40:
                                fit_m = self.video_branding_config.get("fit_mode", "crop")
                                xf = self._get_effective_video_transform(c_idx_snap, tl_sec=tl_sec_snap)
                                color_cfg = (
                                    self._get_effective_color_config(c_idx_snap)
                                    if hasattr(self, "_get_effective_color_config")
                                    else self.video_branding_config.get("color_config", {})
                                )
                                color_on = bool(
                                    isinstance(color_cfg, dict)
                                    and color_cfg.get("enabled", True)
                                    and not is_color_neutral(color_cfg)
                                )
                                work_im = apply_color_to_image(frame, color_cfg) if color_on else frame
                                comp_im = render_transformed_pil_frame(
                                    work_im,
                                    bw,
                                    bh,
                                    fit_mode=fit_m,
                                    zoom=xf["zoom"],
                                    pan_x=xf["pan_x"],
                                    pan_y=xf["pan_y"],
                                    flip_h=xf["flip_h"],
                                    clamp_edges=xf["clamp_edges"],
                                    rotation=xf.get("rotation", 0.0),
                                )
                                comp_key = (
                                    id(frame), bw, bh, fit_m,
                                    round(xf["zoom"], 3), round(xf["pan_x"], 4), round(xf["pan_y"], 4),
                                    round(float(xf.get("rotation", 0.0)), 2),
                                    bool(xf["flip_h"]), bool(xf["clamp_edges"]),
                                    color_on,
                                    round(float(color_cfg.get("brightness", 0.0)), 3) if color_on else 0.0,
                                    round(float(color_cfg.get("contrast", 1.0)), 3) if color_on else 1.0,
                                    round(float(color_cfg.get("saturation", 1.0)), 3) if color_on else 1.0,
                                    round(float(color_cfg.get("temperature", 0.0)), 3) if color_on else 0.0,
                                    round(float(color_cfg.get("gamma", 1.0)), 3) if color_on else 1.0,
                                    round(float(color_cfg.get("red", 0.0)), 3) if color_on else 0.0,
                                    round(float(color_cfg.get("green", 0.0)), 3) if color_on else 0.0,
                                    round(float(color_cfg.get("blue", 0.0)), 3) if color_on else 0.0,
                                )
                                self._ready_composed_video = (comp_key, comp_im)
                        except Exception:
                            pass

                        if not getattr(self, "_studio_paint_pending", False):
                            self._studio_paint_pending = True
                            self.after(0, self._present_studio_frame_fast)
            except Exception:
                pass
            finally:
                self._preview_decode_busy = False

        threading.Thread(target=_decode_loop, daemon=True).start()

    def _async_extract_studio_frame(self, timestamp=None, force=False):
        if timestamp is None:
            tl_sec = self._current_timeline_seconds()
            _idx, _c, ts = self.nle_project.timeline_to_source(tl_sec) if hasattr(self, "nle_project") else (0, None, tl_sec)
        else:
            ts = float(timestamp)
        self._request_fast_preview_frame(ts, force=force)

    # -------------------------------------------------------------------------
    # Video Transform Engine (Pan X / Pan Y / Zoom / Flip)
    # -------------------------------------------------------------------------
    def _get_selected_or_active_clip_idx(self) -> int:
        if not hasattr(self, "nle_project") or not self.nle_project.clips:
            return 0
        c_idx, cur_clip, _src = self.nle_project.timeline_to_source(getattr(self, "nle_playhead_sec", 0.0))
        if cur_clip is not None:
            return max(0, min(len(self.nle_project.clips) - 1, c_idx))
        sel = getattr(self, "player_canvas_selected", None)
        if isinstance(sel, tuple) and sel[0] in ("clip", "V1_clip", "A1_clip") and 0 <= sel[1] < len(self.nle_project.clips):
            return sel[1]
        return max(0, min(len(self.nle_project.clips) - 1, c_idx))

    def _get_active_keyframes_ctx(self, clip_idx=None, tl_sec=None):
        if clip_idx is None:
            clip_idx = self._get_selected_or_active_clip_idx()
        clip = None
        if hasattr(self, "nle_project") and 0 <= clip_idx < len(self.nle_project.clips):
            clip = self.nle_project.clips[clip_idx]
        t_now = float(tl_sec if tl_sec is not None else getattr(self, "nle_playhead_sec", 0.0))
        if clip and clip.get("custom_transform", False):
            local_t = max(0.0, t_now - float(clip.get("tl_start", 0.0)))
            return clip, "keyframes", local_t, True
        return self.video_branding_config, "video_keyframes", max(0.0, t_now), False

    def _get_effective_video_transform(self, clip_idx=None, tl_sec=None) -> dict:
        if clip_idx is None:
            clip_idx = self._get_selected_or_active_clip_idx()
        clip = None
        if hasattr(self, "nle_project") and 0 <= clip_idx < len(self.nle_project.clips):
            clip = self.nle_project.clips[clip_idx]
        clamp_edges = bool(self.video_branding_config.get("video_clamp_edges", True))
        t_now = float(tl_sec if tl_sec is not None else getattr(self, "nle_playhead_sec", 0.0))
        if clip and clip.get("custom_transform", False):
            base_z = float(clip.get("zoom", 1.0))
            base_px = float(clip.get("pan_x", 0.0))
            base_py = float(clip.get("pan_y", 0.0))
            base_rot = float(clip.get("rotation", 0.0))
            kfs = normalize_transform_keyframes(clip.get("keyframes"))
            if kfs:
                local_t = max(0.0, t_now - float(clip.get("tl_start", 0.0)))
                base_z, base_px, base_py, base_rot = interpolate_transform_keyframes_full(
                    kfs, local_t, base_z, base_px, base_py, base_rot
                )
            return {
                "zoom": base_z,
                "pan_x": base_px,
                "pan_y": base_py,
                "rotation": base_rot,
                "flip_h": bool(clip.get("flip_h", False)),
                "clamp_edges": clamp_edges,
            }
        base_z = float(self.video_branding_config.get("video_zoom", 1.0))
        base_px = float(self.video_branding_config.get("video_pan_x", 0.0))
        base_py = float(self.video_branding_config.get("video_pan_y", 0.0))
        base_rot = float(self.video_branding_config.get("video_rotation", 0.0))
        kfs = normalize_transform_keyframes(self.video_branding_config.get("video_keyframes"))
        if kfs:
            base_z, base_px, base_py, base_rot = interpolate_transform_keyframes_full(
                kfs, max(0.0, t_now), base_z, base_px, base_py, base_rot
            )
        return {
            "zoom": base_z,
            "pan_x": base_px,
            "pan_y": base_py,
            "rotation": base_rot,
            "flip_h": bool(self.video_branding_config.get("video_flip_h", False)),
            "clamp_edges": clamp_edges,
        }

    def _get_source_and_canvas_dims_for_clamp(self):
        if self._cached_player_frame is not None:
            in_w, in_h = self._cached_player_frame.size
        elif getattr(self, "media_width", 0) and getattr(self, "media_height", 0):
            in_w, in_h = int(self.media_width), int(self.media_height)
        else:
            in_w, in_h = 1920, 1080
        ratio_key = self.trim_aspect_var.get() if hasattr(self, "trim_aspect_var") else "original"
        preset = ASPECT_RATIOS.get(ratio_key)
        if preset and preset.get("w") and preset.get("h"):
            cw, ch = preset["w"], preset["h"]
        else:
            cw, ch = in_w, in_h
        return in_w, in_h, cw, ch

    def _upsert_transform_keyframe(
        self,
        container: dict,
        key_name: str,
        local_t: float,
        zoom: float = None,
        pan_x: float = None,
        pan_y: float = None,
        rotation: float = None,
        channels=None,
    ):
        all_chs = ("zoom", "pan_x", "pan_y", "rotation")
        kfs = normalize_transform_keyframes(container.get(key_name))
        ease_mode = self.video_branding_config.get("video_kf_ease", "smooth")
        t_round = round(max(0.0, float(local_t)), 3)
        if channels is None:
            chs = [c for c, v in (("zoom", zoom), ("pan_x", pan_x), ("pan_y", pan_y), ("rotation", rotation)) if v is not None]
            if not chs:
                chs = list(all_chs)
        else:
            chs = list(channels)

        replaced = False
        for kf in kfs:
            if abs(kf["time"] - t_round) < 0.08:
                kf["time"] = t_round
                existing_chs = set(kf.get("channels") or all_chs)
                if zoom is not None and "zoom" in chs:
                    kf["zoom"] = round(zoom, 3)
                if pan_x is not None and "pan_x" in chs:
                    kf["pan_x"] = round(pan_x, 4)
                if pan_y is not None and "pan_y" in chs:
                    kf["pan_y"] = round(pan_y, 4)
                if rotation is not None and "rotation" in chs:
                    kf["rotation"] = round(rotation, 2)
                kf["channels"] = [c for c in all_chs if c in (existing_chs | set(chs))]
                replaced = True
                break
        if not replaced:
            kfs.append({
                "time": t_round,
                "zoom": round(zoom if zoom is not None else 1.0, 3),
                "pan_x": round(pan_x if pan_x is not None else 0.0, 4),
                "pan_y": round(pan_y if pan_y is not None else 0.0, 4),
                "rotation": round(rotation if rotation is not None else 0.0, 2),
                "ease": ease_mode,
                "channels": [c for c in all_chs if c in chs],
            })
        container[key_name] = normalize_transform_keyframes(kfs)

    def _channel_has_keyframes(self, kfs: list, channel: str) -> bool:
        return any(channel in (k.get("channels") or ("zoom", "pan_x", "pan_y", "rotation")) for k in kfs)

    def _set_effective_video_transform(self, zoom=None, pan_x=None, pan_y=None, rotation=None, flip_h=None, clamp_edges=None, update_keyframe=True):
        c_idx = self._get_selected_or_active_clip_idx()
        clip = self.nle_project.clips[c_idx] if (hasattr(self, "nle_project") and 0 <= c_idx < len(self.nle_project.clips)) else None
        cur = self._get_effective_video_transform(c_idx)

        new_z = max(0.25, min(4.0, float(zoom if zoom is not None else cur["zoom"])))
        raw_px = float(pan_x if pan_x is not None else cur["pan_x"])
        raw_py = float(pan_y if pan_y is not None else cur["pan_y"])
        new_rot = max(-360.0, min(360.0, float(rotation if rotation is not None else cur.get("rotation", 0.0))))
        new_flip = bool(flip_h if flip_h is not None else cur["flip_h"])
        new_clamp = bool(clamp_edges if clamp_edges is not None else cur["clamp_edges"])
        self.video_branding_config["video_clamp_edges"] = new_clamp

        in_w, in_h, cw, ch = self._get_source_and_canvas_dims_for_clamp()
        fit_mode = self.video_branding_config.get("fit_mode", "crop")
        clamped_px, clamped_py = clamp_pan_for_transform(
            in_w, in_h, cw, ch, fit_mode, new_z, raw_px, raw_py, clamp_edges=new_clamp
        )

        if clip and clip.get("custom_transform", False):
            kfs = normalize_transform_keyframes(clip.get("keyframes"))
            has_kf_map = {c: (bool(update_keyframe and kfs and self._channel_has_keyframes(kfs, c))) for c in ("zoom", "pan_x", "pan_y", "rotation")}
            if not has_kf_map["zoom"]:
                clip["zoom"] = round(new_z, 3)
            if not has_kf_map["pan_x"]:
                clip["pan_x"] = round(clamped_px, 4)
            if not has_kf_map["pan_y"]:
                clip["pan_y"] = round(clamped_py, 4)
            if not has_kf_map["rotation"]:
                clip["rotation"] = round(new_rot, 2)
            clip["flip_h"] = new_flip
            if update_keyframe and kfs:
                chs = [
                    c for c, v in (("zoom", zoom), ("pan_x", pan_x), ("pan_y", pan_y), ("rotation", rotation))
                    if v is not None and has_kf_map[c]
                ]
                if chs:
                    t_now = float(getattr(self, "nle_playhead_sec", 0.0))
                    local_t = max(0.0, t_now - float(clip.get("tl_start", 0.0)))
                    self._upsert_transform_keyframe(
                        clip, "keyframes", local_t,
                        zoom=new_z if "zoom" in chs else None,
                        pan_x=clamped_px if "pan_x" in chs else None,
                        pan_y=clamped_py if "pan_y" in chs else None,
                        rotation=new_rot if "rotation" in chs else None,
                        channels=chs,
                    )
        else:
            kfs = normalize_transform_keyframes(self.video_branding_config.get("video_keyframes"))
            has_kf_map = {c: (bool(update_keyframe and kfs and self._channel_has_keyframes(kfs, c))) for c in ("zoom", "pan_x", "pan_y", "rotation")}
            if not has_kf_map["zoom"]:
                self.video_branding_config["video_zoom"] = round(new_z, 3)
            if not has_kf_map["pan_x"]:
                self.video_branding_config["video_pan_x"] = round(clamped_px, 4)
            if not has_kf_map["pan_y"]:
                self.video_branding_config["video_pan_y"] = round(clamped_py, 4)
            if not has_kf_map["rotation"]:
                self.video_branding_config["video_rotation"] = round(new_rot, 2)
            self.video_branding_config["video_flip_h"] = new_flip
            if update_keyframe and kfs:
                chs = [
                    c for c, v in (("zoom", zoom), ("pan_x", pan_x), ("pan_y", pan_y), ("rotation", rotation))
                    if v is not None and has_kf_map[c]
                ]
                if chs:
                    t_now = max(0.0, float(getattr(self, "nle_playhead_sec", 0.0)))
                    self._upsert_transform_keyframe(
                        self.video_branding_config, "video_keyframes", t_now,
                        zoom=new_z if "zoom" in chs else None,
                        pan_x=clamped_px if "pan_x" in chs else None,
                        pan_y=clamped_py if "pan_y" in chs else None,
                        rotation=new_rot if "rotation" in chs else None,
                        channels=chs,
                    )

    def _ensure_clip_custom_transform(self, clip: dict):
        """Enable per-clip transform on `clip` and migrate any overlapping global keyframes into clip-local time."""
        if not isinstance(clip, dict) or clip.get("custom_transform", False):
            return
        clip["custom_transform"] = True
        clip["zoom"] = float(self.video_branding_config.get("video_zoom", 1.0))
        clip["pan_x"] = float(self.video_branding_config.get("video_pan_x", 0.0))
        clip["pan_y"] = float(self.video_branding_config.get("video_pan_y", 0.0))
        clip["rotation"] = float(self.video_branding_config.get("video_rotation", 0.0))
        clip["flip_h"] = bool(self.video_branding_config.get("video_flip_h", False))
        global_kfs = normalize_transform_keyframes(self.video_branding_config.get("video_keyframes"))
        if global_kfs and not clip.get("keyframes"):
            c_tl = float(clip.get("tl_start", 0.0))
            c_dur = float(clip.get("tl_dur", 0.0))
            if c_dur > 0.0:
                clip["keyframes"] = slice_keyframes_for_clip(
                    global_kfs,
                    clip_tl_start=c_tl,
                    clip_tl_dur=c_dur,
                    speed=1.0,
                )

    def _toggle_transform_keyframe(self, channel: str = None):
        all_chs = ("zoom", "pan_x", "pan_y", "rotation")
        t_now = float(getattr(self, "nle_playhead_sec", 0.0))
        if hasattr(self, "nle_project") and getattr(self.nle_project, "clips", None):
            c_idx, cur_clip, _ = self.nle_project.timeline_to_source(t_now)
            if cur_clip is None:
                return
            self.push_app_undo("تعديل نقاط الحركة (Keyframes)", "Toggle Transform Keyframe")
            self._ensure_clip_custom_transform(cur_clip)
        else:
            self.push_app_undo("تعديل نقاط الحركة (Keyframes)", "Toggle Transform Keyframe")
            c_idx = self._get_selected_or_active_clip_idx()
        container, key_name, local_t, _is_clip = self._get_active_keyframes_ctx(c_idx, tl_sec=t_now)
        kfs = normalize_transform_keyframes(container.get(key_name))
        target_chs = [channel] if channel in all_chs else list(all_chs)
        hit_idx = None
        for i, kf in enumerate(kfs):
            if abs(kf["time"] - local_t) < 0.08:
                kf_chs = set(kf.get("channels") or all_chs)
                if any(c in kf_chs for c in target_chs):
                    hit_idx = i
                break

        if hit_idx is not None:
            kf = kfs[hit_idx]
            rem_chs = [c for c in (kf.get("channels") or all_chs) if c not in target_chs]
            if rem_chs:
                kf["channels"] = rem_chs
            else:
                kfs.pop(hit_idx)
            container[key_name] = kfs
        else:
            xf = self._get_effective_video_transform(c_idx)
            self._upsert_transform_keyframe(
                container, key_name, local_t,
                zoom=xf["zoom"] if "zoom" in target_chs else None,
                pan_x=xf["pan_x"] if "pan_x" in target_chs else None,
                pan_y=xf["pan_y"] if "pan_y" in target_chs else None,
                rotation=xf.get("rotation", 0.0) if "rotation" in target_chs else None,
                channels=target_chs,
            )

        self._ready_composed_video = None
        self._sync_transform_sliders_from_state()
        if hasattr(self, "davinci_timeline"):
            self.davinci_timeline.redraw()
        self._save_settings()
        self._refresh_master_export_summary()
        self._render_player_studio_canvas()

    def _jump_transform_keyframe(self, direction: int):
        c_idx = self._get_selected_or_active_clip_idx()
        container, key_name, local_t, is_clip = self._get_active_keyframes_ctx(c_idx)
        kfs = normalize_transform_keyframes(container.get(key_name))
        if not kfs:
            return
        target_local = None
        if direction < 0:
            for kf in reversed(kfs):
                if kf["time"] < local_t - 0.03:
                    target_local = kf["time"]
                    break
        else:
            for kf in kfs:
                if kf["time"] > local_t + 0.03:
                    target_local = kf["time"]
                    break
        if target_local is None:
            return

        if is_clip and hasattr(self, "nle_project") and 0 <= c_idx < len(self.nle_project.clips):
            tl_target = float(self.nle_project.clips[c_idx].get("tl_start", 0.0)) + target_local
        else:
            tl_target = target_local

        if hasattr(self, "davinci_timeline") and hasattr(self.davinci_timeline, "set_playhead"):
            self.davinci_timeline.set_playhead(tl_target, auto_follow=True, notify=True)
        elif hasattr(self, "_on_nle_timeline_seek"):
            self._on_nle_timeline_seek(tl_target)
        self._sync_transform_sliders_from_state()

    def _clear_transform_keyframes(self):
        has_global_kfs = bool(self.video_branding_config.get("video_keyframes"))
        clips = getattr(getattr(self, "nle_project", None), "clips", []) or []
        has_clip_kfs = any(
            bool(cl.get("keyframes")) or any(bool(sc.get("keyframes")) for sc in (cl.get("sub_clips") or []))
            for cl in clips
        )
        if not has_global_kfs and not has_clip_kfs:
            return
        self.push_app_undo("مسح جميع نقاط الحركة", "Clear All Transform Keyframes")
        self.video_branding_config["video_keyframes"] = []
        for cl in clips:
            if "keyframes" in cl:
                cl["keyframes"] = []
            for sc in (cl.get("sub_clips") or []):
                if "keyframes" in sc:
                    sc["keyframes"] = []
        self._ready_composed_video = None
        self._sync_transform_sliders_from_state()
        if hasattr(self, "davinci_timeline"):
            self.davinci_timeline.redraw()
        self._save_settings()
        self._refresh_master_export_summary()
        self._render_player_studio_canvas()

    def _toggle_keyframe_ease(self):
        if hasattr(self, "push_app_undo"):
            self.push_app_undo("تغيير نعومة نقاط الحركة", "Toggle Keyframe Easing")
        cur_ease = self.video_branding_config.get("video_kf_ease", "smooth")
        new_ease = "linear" if cur_ease == "smooth" else "smooth"
        self.video_branding_config["video_kf_ease"] = new_ease
        c_idx = self._get_selected_or_active_clip_idx()
        container, key_name, _local_t, _is_clip = self._get_active_keyframes_ctx(c_idx)
        kfs = normalize_transform_keyframes(container.get(key_name))
        if kfs:
            for kf in kfs:
                kf["ease"] = new_ease
            container[key_name] = kfs
        self._ready_composed_video = None
        self._sync_transform_sliders_from_state()
        self._save_settings()
        self._render_player_studio_canvas()

    def _sync_transform_sliders_from_state(self):
        if not hasattr(self, "vid_zoom_var"):
            return
        self._updating_xf_ui = True
        try:
            c_idx = self._get_selected_or_active_clip_idx()
            clip = self.nle_project.clips[c_idx] if (hasattr(self, "nle_project") and 0 <= c_idx < len(self.nle_project.clips)) else None
            is_custom = bool(clip and clip.get("custom_transform", False))
            self.clip_override_var.set(is_custom)

            xf = self._get_effective_video_transform(c_idx)
            z = float(xf["zoom"])
            px = float(xf["pan_x"])
            py = float(xf["pan_y"])
            rot = float(xf.get("rotation", 0.0))
            self.vid_zoom_var.set(z)
            self.vid_panx_var.set(px)
            self.vid_pany_var.set(py)
            if hasattr(self, "vid_rot_var"):
                self.vid_rot_var.set(max(-180.0, min(180.0, rot)))
            self.vid_flip_var.set(bool(xf["flip_h"]))
            self.vid_clamp_var.set(bool(xf["clamp_edges"]))

            z_pct = int(round(z * 100))
            px_pct = int(round(px * 100))
            py_pct = int(round(py * 100))
            rot_deg = int(round(rot))
            if hasattr(self, "vid_zoom_spin_var"):
                self.vid_zoom_spin_var.set(f"{z_pct}")
            if hasattr(self, "vid_panx_spin_var"):
                self.vid_panx_spin_var.set(f"{px_pct}")
            if hasattr(self, "vid_pany_spin_var"):
                self.vid_pany_spin_var.set(f"{py_pct}")
            if hasattr(self, "vid_rot_spin_var"):
                self.vid_rot_spin_var.set(f"{rot_deg}")

            if hasattr(self, "vid_zoom_val_lbl"):
                self.vid_zoom_val_lbl.configure(text=f"{z:.2f}x")
            if hasattr(self, "vid_panx_val_lbl"):
                self.vid_panx_val_lbl.configure(text=f"{px_pct:+d}%" if px_pct != 0 else "0%")
            if hasattr(self, "vid_pany_val_lbl"):
                self.vid_pany_val_lbl.configure(text=f"{py_pct:+d}%" if py_pct != 0 else "0%")

            container, key_name, local_t, _is_clip = self._get_active_keyframes_ctx(c_idx)
            kfs = normalize_transform_keyframes(container.get(key_name))
            has_prev = any(k["time"] < local_t - 0.03 for k in kfs)
            has_next = any(k["time"] > local_t + 0.03 for k in kfs)
            is_ar = (self.language_var.get() == "العربية") if hasattr(self, "language_var") else True

            for ch, btn_attr in (
                ("zoom", "btn_xf_kf_zoom"),
                ("pan_x", "btn_xf_kf_panx"),
                ("pan_y", "btn_xf_kf_pany"),
                ("rotation", "btn_xf_kf_rot"),
            ):
                btn = getattr(self, btn_attr, None)
                if not btn:
                    continue
                ch_kfs = [k for k in kfs if ch in (k.get("channels") or ("zoom", "pan_x", "pan_y", "rotation"))]
                on_kf = any(abs(k["time"] - local_t) < 0.08 for k in ch_kfs)
                ch_col = TRANSFORM_CHANNEL_COLORS.get(ch, "#ff4d4f")
                if on_kf:
                    btn.configure(text="◆", bg=ch_col, fg="#ffffff")
                elif ch_kfs:
                    btn.configure(text="◇", bg="#21262d", fg=ch_col)
                else:
                    btn.configure(text="◇", bg="#21262d", fg=ch_col)

            if hasattr(self, "btn_xf_kf_prev"):
                self.btn_xf_kf_prev.configure(state="normal" if has_prev else "disabled")
            if hasattr(self, "btn_xf_kf_next"):
                self.btn_xf_kf_next.configure(state="normal" if has_next else "disabled")
            if hasattr(self, "btn_xf_kf_clear"):
                self.btn_xf_kf_clear.configure(state="normal" if kfs else "disabled")
            if hasattr(self, "btn_xf_kf_ease"):
                ease_mode = (kfs[0].get("ease") if kfs else self.video_branding_config.get("video_kf_ease", "smooth"))
                self.btn_xf_kf_ease.configure(
                    text=("🌊 ناعم" if is_ar else "🌊 Smooth") if ease_mode == "smooth" else ("📏 خطي" if is_ar else "📏 Linear")
                )
            if hasattr(self, "lbl_xf_kf_info"):
                kf_word = "نقطة" if is_ar else "KF"
                self.lbl_xf_kf_info.configure(text=f"{len(kfs)} {kf_word}")

            if hasattr(self, "_sync_studio_color_controls") and not getattr(self, "_updating_col_ui", False):
                self._sync_studio_color_controls()

            if clip is not None:
                spd = float(clip.get("speed", 1.0))
                vol_pct = int(round(float(clip.get("volume", 1.0)) * 100))
                muted = bool(clip.get("muted", False))
                if hasattr(self, "clip_tl_pos_var"):
                    self.clip_tl_pos_var.set(f"{float(clip.get('tl_start', 0.0)):.2f}")
                if hasattr(self, "clip_in_var"):
                    self.clip_in_var.set(f"{float(clip.get('src_start', 0.0)):.2f}")
                if hasattr(self, "clip_out_var"):
                    self.clip_out_var.set(f"{float(clip.get('src_end', 0.0)):.2f}")
                if hasattr(self, "clip_speed_combo_var"):
                    self.clip_speed_combo_var.set(f"{spd:.2f}")
                if hasattr(self, "clip_vol_var"):
                    self.clip_vol_var.set(float(vol_pct))
                if hasattr(self, "clip_vol_spin_var"):
                    self.clip_vol_spin_var.set(f"{vol_pct}")
                if hasattr(self, "clip_mute_var"):
                    self.clip_mute_var.set(muted)
                if hasattr(self, "clip_vol_lbl"):
                    self.clip_vol_lbl.configure(text="MUTE" if muted else f"{vol_pct}%")
                if hasattr(self, "clip_fade_in_var"):
                    self.clip_fade_in_var.set(f"{float(clip.get('audio_fade_in', 0.0) or 0.0):.2f}")
                if hasattr(self, "clip_fade_out_var"):
                    self.clip_fade_out_var.set(f"{float(clip.get('audio_fade_out', 0.0) or 0.0):.2f}")
                if hasattr(self, "clip_denoise_var"):
                    self.clip_denoise_var.set(bool(clip.get("audio_denoise", False)))
        finally:
            self._updating_xf_ui = False

    def _quick_set_aspect_ratio(self, ratio_key: str):
        if ratio_key not in ASPECT_RATIOS:
            ratio_key = "original"
        prev_ratio = self.video_branding_config.get("aspect_ratio", "original")
        if ratio_key != prev_ratio:
            self.push_app_undo(f"تغيير أبعاد الفيديو إلى {ratio_key}", f"Change Aspect Ratio to {ratio_key}")
        self.trim_aspect_var.set(ratio_key)
        self.video_branding_config["aspect_ratio"] = ratio_key
        if hasattr(self, "export_opt_framing_var"):
            self.export_opt_framing_var.set(True)
        if hasattr(self, "trim_aspect_combo_var") and hasattr(self, "trim_aspect_rev"):
            disp = self.trim_aspect_rev.get(ratio_key)
            if disp:
                self.trim_aspect_combo_var.set(disp)

        if ratio_key in ("9:16", "4:5", "1:1") and self.video_branding_config.get("fit_mode") == "pad":
            self.video_branding_config["fit_mode"] = "crop"
            if hasattr(self, "fit_mode_combo_var") and hasattr(self, "fit_mode_rev"):
                f_disp = self.fit_mode_rev.get("crop")
                if f_disp:
                    self.fit_mode_combo_var.set(f_disp)

        self._ready_composed_video = None
        self._set_effective_video_transform()
        self._sync_transform_sliders_from_state()
        self._save_settings()
        self._refresh_master_export_summary()
        self._show_studio_canvas()

    def _toggle_safe_grid(self):
        cur = bool(self.video_branding_config.get("show_safe_grid", False))
        self.video_branding_config["show_safe_grid"] = not cur
        self._save_settings()
        self._render_player_studio_canvas()

    def _toggle_video_rotation_frame(self):
        self._render_player_studio_canvas()

    def _reset_video_transform(self):
        c_idx = self._get_selected_or_active_clip_idx()
        clip = self.nle_project.clips[c_idx] if (hasattr(self, "nle_project") and 0 <= c_idx < len(self.nle_project.clips)) else None
        if clip and clip.get("custom_transform"):
            self.push_app_undo("إعادة تعيين أبعاد وموضع الفيديو", "Reset Video Transform")
            self.nle_project.push_undo()
        self._ready_composed_video = None
        self._set_effective_video_transform(zoom=1.0, pan_x=0.0, pan_y=0.0, rotation=0.0, flip_h=False)
        self._sync_transform_sliders_from_state()
        if hasattr(self, "davinci_timeline"):
            self.davinci_timeline.redraw()
        self._save_settings()
        self._refresh_master_export_summary()
        self._render_player_studio_canvas()

    def _on_fit_mode_combo_changed(self, _e=None):
        disp = self.fit_mode_combo_var.get()
        fkey = self.fit_mode_map.get(disp, "crop")
        if fkey != self.video_branding_config.get("fit_mode"):
            self.push_app_undo(f"تغيير نمط الإطار إلى {disp}", f"Change Fit Mode to {disp}")
        self.video_branding_config["fit_mode"] = fkey
        if hasattr(self, "export_opt_framing_var"):
            self.export_opt_framing_var.set(True)
        self._ready_composed_video = None
        self._set_effective_video_transform()
        self._sync_transform_sliders_from_state()
        self._save_settings()
        self._refresh_master_export_summary()
        self._render_player_studio_canvas()

    def _on_clip_override_toggled(self):
        if getattr(self, "_updating_xf_ui", False):
            return
        c_idx = self._get_selected_or_active_clip_idx()
        if not hasattr(self, "nle_project") or not (0 <= c_idx < len(self.nle_project.clips)):
            return
        self.nle_project.push_undo()
        clip = self.nle_project.clips[c_idx]
        en = bool(self.clip_override_var.get())
        clip["custom_transform"] = en
        if en:
            clip["zoom"] = float(self.video_branding_config.get("video_zoom", 1.0))
            clip["pan_x"] = float(self.video_branding_config.get("video_pan_x", 0.0))
            clip["pan_y"] = float(self.video_branding_config.get("video_pan_y", 0.0))
            clip["rotation"] = float(self.video_branding_config.get("video_rotation", 0.0))
            clip["flip_h"] = bool(self.video_branding_config.get("video_flip_h", False))
        self._ready_composed_video = None
        self._sync_transform_sliders_from_state()
        if hasattr(self, "davinci_timeline"):
            self.davinci_timeline.redraw()
        self._refresh_master_export_summary()
        self._render_player_studio_canvas()

    def _push_transform_undo_debounced(self, key: tuple, action_ar: str, action_en: str, delay_ms: int = 900):
        if not hasattr(self, "push_app_undo"):
            return
        cur_key = getattr(self, "_xf_undo_debounce_key", None)
        if cur_key == key:
            after_id = getattr(self, "_xf_undo_debounce_after_id", None)
            if after_id and hasattr(self, "after_cancel"):
                try:
                    self.after_cancel(after_id)
                except Exception:
                    pass
        else:
            self.push_app_undo(action_ar, action_en)
            self._xf_undo_debounce_key = key
        if hasattr(self, "after"):
            self._xf_undo_debounce_after_id = self.after(delay_ms, self._reset_transform_undo_debounce)

    def _reset_transform_undo_debounce(self, _event=None):
        after_id = getattr(self, "_xf_undo_debounce_after_id", None)
        if after_id and hasattr(self, "after_cancel"):
            try:
                self.after_cancel(after_id)
            except Exception:
                pass
        self._xf_undo_debounce_after_id = None
        self._xf_undo_debounce_key = None

    def _on_vid_transform_slider(self, _val=None, channel=None):
        if getattr(self, "_updating_xf_ui", False):
            return
        t_now = float(getattr(self, "nle_playhead_sec", 0.0))
        self._push_transform_undo_debounced(
            ("slider", channel, round(t_now, 2)),
            "تعديل أبعاد وحركة الفيديو",
            "Adjust Video Transform",
        )
        z = float(self.vid_zoom_var.get()) if channel in (None, "zoom") else None
        px = float(self.vid_panx_var.get()) if channel in (None, "pan_x") else None
        py = float(self.vid_pany_var.get()) if channel in (None, "pan_y") else None
        rot = float(self.vid_rot_var.get()) if (channel in (None, "rotation") and hasattr(self, "vid_rot_var")) else None
        self._ready_composed_video = None
        self._set_effective_video_transform(zoom=z, pan_x=px, pan_y=py, rotation=rot)
        xf = self._get_effective_video_transform()
        self._updating_xf_ui = True
        try:
            if hasattr(self, "vid_zoom_spin_var"):
                self.vid_zoom_spin_var.set(f"{int(round(xf['zoom'] * 100))}")
            if hasattr(self, "vid_panx_spin_var"):
                self.vid_panx_spin_var.set(f"{int(round(xf['pan_x'] * 100))}")
            if hasattr(self, "vid_pany_spin_var"):
                self.vid_pany_spin_var.set(f"{int(round(xf['pan_y'] * 100))}")
            if hasattr(self, "vid_rot_spin_var"):
                self.vid_rot_spin_var.set(f"{int(round(xf.get('rotation', 0.0)))}")
        finally:
            self._updating_xf_ui = False
        if hasattr(self, "export_opt_framing_var"):
            self.export_opt_framing_var.set(True)
        self._show_studio_canvas()
        self._render_player_studio_canvas()

    def _on_vid_transform_spin(self, _e=None, channel=None):
        if getattr(self, "_updating_xf_ui", False):
            return
        try:
            z = max(0.25, min(4.00, float(self.vid_zoom_spin_var.get().replace("%", "").strip()) / 100.0)) if channel in (None, "zoom") else None
            px = max(-1.00, min(1.00, float(self.vid_panx_spin_var.get().replace("%", "").strip()) / 100.0)) if channel in (None, "pan_x") else None
            py = max(-1.00, min(1.00, float(self.vid_pany_spin_var.get().replace("%", "").strip()) / 100.0)) if channel in (None, "pan_y") else None
            rot = max(-360.0, min(360.0, float(self.vid_rot_spin_var.get().replace("°", "").strip()))) if (channel in (None, "rotation") and hasattr(self, "vid_rot_spin_var")) else None
        except ValueError:
            self._sync_transform_sliders_from_state()
            return
        cur = self._get_effective_video_transform()
        changed = (
            (z is not None and abs(z - float(cur.get("zoom", 1.0))) > 1e-4)
            or (px is not None and abs(px - float(cur.get("pan_x", 0.0))) > 1e-4)
            or (py is not None and abs(py - float(cur.get("pan_y", 0.0))) > 1e-4)
            or (rot is not None and abs(rot - float(cur.get("rotation", 0.0))) > 1e-3)
        )
        if changed and hasattr(self, "push_app_undo"):
            self.push_app_undo("تعديل أبعاد وحركة الفيديو", "Adjust Video Transform")
        if hasattr(self, "export_opt_framing_var"):
            self.export_opt_framing_var.set(True)
        self._ready_composed_video = None
        self._set_effective_video_transform(zoom=z, pan_x=px, pan_y=py, rotation=rot)
        self._sync_transform_sliders_from_state()
        if hasattr(self, "davinci_timeline"):
            self.davinci_timeline.redraw()
        self._save_settings()
        self._refresh_master_export_summary()
        self._show_studio_canvas()
        self._render_player_studio_canvas()

    def _nudge_transform(self, zoom=None, pan_x=None, pan_y=None, rotation=None):
        if hasattr(self, "push_app_undo"):
            self.push_app_undo("إعادة تعيين أبعاد/حركة الفيديو", "Reset Video Transform")
        self._ready_composed_video = None
        self._set_effective_video_transform(zoom=zoom, pan_x=pan_x, pan_y=pan_y, rotation=rotation)
        self._sync_transform_sliders_from_state()
        if hasattr(self, "davinci_timeline"):
            self.davinci_timeline.redraw()
        self._save_settings()
        self._refresh_master_export_summary()
        self._render_player_studio_canvas()

    def _on_flip_toggled(self):
        if getattr(self, "_updating_xf_ui", False):
            return
        if hasattr(self, "push_app_undo"):
            self.push_app_undo("تعديل خيارات إطار الفيديو", "Toggle Video Transform Option")
        self._ready_composed_video = None
        self._set_effective_video_transform(
            flip_h=bool(self.vid_flip_var.get()),
            clamp_edges=bool(self.vid_clamp_var.get()),
        )
        self._sync_transform_sliders_from_state()
        if hasattr(self, "davinci_timeline"):
            self.davinci_timeline.redraw()
        self._save_settings()
        self._refresh_master_export_summary()
        self._render_player_studio_canvas()

    # -------------------------------------------------------------------------
    # Canvas Paint Engine
    # -------------------------------------------------------------------------
    def _retry_render_studio_canvas(self):
        self._studio_retry_pending = False
        self._render_player_studio_canvas()

    def _render_live_playback_overlays(self, tl_now: float):
        """Paints real-time animated overlays (Text cards, Images, Logos, Subtitles) over the live VLC player surface."""
        if not self._is_playing():
            self._hide_playback_overlay()
            return

        has_items = False
        if hasattr(self, "nle_project"):
            if self.nle_project.media_items or self.nle_project.text_items or self.nle_project.logo_items:
                has_items = True
        if hasattr(self, "trim_burn_subs_var") and self.trim_burn_subs_var.get():
            has_items = True

        if not has_items:
            self._hide_playback_overlay()
            return

        self._show_playback_overlay()
        if not hasattr(self, "_playback_overlay_canvas"):
            return

        cw = max(40, self.player_studio_canvas.winfo_width()) if hasattr(self, "player_studio_canvas") else 640
        ch = max(40, self.player_studio_canvas.winfo_height()) if hasattr(self, "player_studio_canvas") else 360
        vx0, vy0, box_w, box_h, _aspect, _ratio_key = self._get_player_video_box_metrics(cw, ch)

        self._playback_overlay_canvas.delete("all")
        if not hasattr(self, "_playback_overlay_photo_refs"):
            self._playback_overlay_photo_refs = []

        self._render_overlay_layers(
            canvas=self._playback_overlay_canvas,
            tl_now=tl_now,
            cw=cw,
            ch=ch,
            box_w=box_w,
            box_h=box_h,
            vx0=vx0,
            vy0=vy0,
            is_interactive=False,
            photo_refs=self._playback_overlay_photo_refs,
        )

    def _render_overlay_layers(
        self,
        canvas: tk.Canvas,
        tl_now: float,
        cw: int,
        ch: int,
        box_w: int,
        box_h: int,
        vx0: int,
        vy0: int,
        is_interactive: bool = False,
        photo_refs: list = None,
    ):
        """Unified renderer for Track V2 (Media), Track V3 (Text), Track V4 (Logos), and Subtitles with full animation support."""
        if photo_refs is None:
            photo_refs = []
        photo_refs.clear()

        is_ar = (self.language_var.get() == "العربية") if hasattr(self, "language_var") else True
        vx1 = vx0 + box_w
        vy1 = vy0 + box_h

        # Track V2: Icons, Social Badges & Custom Images
        if hasattr(self, "nle_project") and self.nle_project.track_enabled.get("V2", True):
            for idx, m_item in enumerate(self.nle_project.media_items):
                if not self.nle_project.is_item_visible_at("V2", m_item, tl_now):
                    continue
                v2_ck = (
                    "V2", idx, m_item.get("type"), m_item.get("icon_key"), m_item.get("text"),
                    str(m_item.get("path")), box_w, box_h,
                    round(float(m_item.get("scale", 0.2)), 3),
                    round(float(m_item.get("opacity", 1.0)), 2),
                    round(float(m_item.get("rotation", 0.0)), 1),
                )
                ov_im = self._overlay_pil_cache.get(v2_ck)
                if ov_im is None:
                    ov_im = render_media_overlay_pil(m_item, box_w, box_h, is_ar=is_ar)
                    if ov_im is not None:
                        if len(self._overlay_pil_cache) > 64:
                            self._overlay_pil_cache.clear()
                        self._overlay_pil_cache[v2_ck] = ov_im
                if ov_im is None:
                    continue
                _op_m, off_x, off_y, _sc_m, _rot_m = evaluate_item_animation(m_item, tl_now, box_w, box_h)
                if is_interactive:
                    _op_m = max(0.35, _op_m)
                if _op_m < 0.01:
                    continue
                anim_ov = ov_im
                if abs(_sc_m - 1.0) > 0.02:
                    nw = max(10, int(round(anim_ov.width * _sc_m)))
                    nh = max(10, int(round(anim_ov.height * _sc_m)))
                    anim_ov = anim_ov.resize((nw, nh), Image.Resampling.BILINEAR)
                if _op_m < 0.99 or abs(_rot_m) > 0.2:
                    anim_ov = apply_opacity_and_rotation(anim_ov, opacity=_op_m, rotation_deg=_rot_m)

                photo = ImageTk.PhotoImage(anim_ov)
                photo_refs.append(photo)
                cx = vx0 + int(round(box_w * float(m_item.get("x", 0.5)))) + off_x
                cy = vy0 + int(round(box_h * float(m_item.get("y", 0.5)))) + off_y
                iw, ih = anim_ov.size
                ix0, iy0 = cx - iw // 2, cy - ih // 2
                ix1, iy1 = ix0 + iw, iy0 + ih
                canvas.create_image(ix0, iy0, anchor="nw", image=photo)
                if is_interactive:
                    self.player_canvas_element_boxes[("V2", idx)] = {
                        "rect": (ix0, iy0, ix1, iy1),
                        "center": (cx, cy),
                        "handles": {
                            "tl": (ix0, iy0),
                            "tr": (ix1, iy0),
                            "bl": (ix0, iy1),
                            "br": (ix1, iy1),
                            "rot": ((ix0 + ix1) // 2, max(vy0 + 4, iy0 - 18)),
                        },
                    }

        # Track V3: Text+ Cards
        if hasattr(self, "nle_project") and self.nle_project.track_enabled.get("V3", True) and (not hasattr(self, "trim_title_var") or self.trim_title_var.get()):
            for idx, t_item in enumerate(self.nle_project.text_items):
                if not self.nle_project.is_item_visible_at("V3", t_item, tl_now):
                    continue
                raw_text = str(t_item.get("text", "")).strip() or ("نص تجريبي" if is_ar else "Sample Text")
                v3_ck = (
                    "V3", idx, raw_text, t_item.get("bg_color"), t_item.get("text_color"),
                    int(t_item.get("font_size", 38)), t_item.get("font_name"), box_w, box_h,
                    round(float(t_item.get("opacity", 1.0)), 2),
                    round(float(t_item.get("rotation", 0.0)), 1),
                    float(t_item.get("line_spacing", 1.0)),
                    float(t_item.get("word_spacing", 0.0)),
                    str(t_item.get("align", "center")),
                    int(t_item.get("stroke_width", 0)),
                    str(t_item.get("stroke_color", "#000000")),
                    int(t_item.get("shadow_offset", 0)),
                    str(t_item.get("shadow_color", "#000000")),
                )
                card_im = self._overlay_pil_cache.get(v3_ck)
                if card_im is None:
                    card_im = render_text_card_pil(
                        text=raw_text,
                        bg_color_key=t_item.get("bg_color", "transparent"),
                        text_color_key=t_item.get("text_color", "white"),
                        font_size=int(t_item.get("font_size", 38)),
                        font_name=t_item.get("font_name", "Cairo"),
                        video_w=box_w,
                        video_h=box_h,
                        opacity=float(t_item.get("opacity", 1.0)),
                        rotation=float(t_item.get("rotation", 0.0)),
                        line_spacing=float(t_item.get("line_spacing", 1.0)),
                        word_spacing=float(t_item.get("word_spacing", 0.0)),
                        align=str(t_item.get("align", "center")),
                        stroke_width=int(t_item.get("stroke_width", 0)),
                        stroke_color=str(t_item.get("stroke_color", "#000000")),
                        shadow_offset=int(t_item.get("shadow_offset", 0)),
                        shadow_color=str(t_item.get("shadow_color", "#000000")),
                    )
                    if card_im is not None:
                        if len(self._overlay_pil_cache) > 64:
                            self._overlay_pil_cache.clear()
                        self._overlay_pil_cache[v3_ck] = card_im
                if card_im is None:
                    continue
                _op_m, off_x, off_y, _sc_m, _rot_m = evaluate_item_animation(t_item, tl_now, box_w, box_h)
                if is_interactive:
                    _op_m = max(0.35, _op_m)
                if _op_m < 0.01:
                    continue
                anim_card = card_im
                if abs(_sc_m - 1.0) > 0.02:
                    nw = max(10, int(round(anim_card.width * _sc_m)))
                    nh = max(10, int(round(anim_card.height * _sc_m)))
                    anim_card = anim_card.resize((nw, nh), Image.Resampling.BILINEAR)
                if _op_m < 0.99 or abs(_rot_m) > 0.2:
                    anim_card = apply_opacity_and_rotation(anim_card, opacity=_op_m, rotation_deg=_rot_m)

                photo = ImageTk.PhotoImage(anim_card)
                photo_refs.append(photo)
                cx = vx0 + int(round(box_w * float(t_item.get("x", 0.5)))) + off_x
                cy = vy0 + int(round(box_h * float(t_item.get("y", 0.12)))) + off_y
                tw, th = anim_card.size
                tx0, ty0 = cx - tw // 2, cy - th // 2
                tx1, ty1 = tx0 + tw, ty0 + th
                canvas.create_image(tx0, ty0, anchor="nw", image=photo)
                if is_interactive:
                    self.player_canvas_element_boxes[("V3", idx)] = {
                        "rect": (tx0, ty0, tx1, ty1),
                        "center": (cx, cy),
                        "handles": {
                            "tl": (tx0, ty0),
                            "tr": (tx1, ty0),
                            "bl": (tx0, ty1),
                            "br": (tx1, ty1),
                            "rot": ((tx0 + tx1) // 2, max(vy0 + 4, ty0 - 18)),
                        },
                    }

        # Track V4: Logo Watermarks
        if hasattr(self, "nle_project") and self.nle_project.track_enabled.get("V4", True) and (not hasattr(self, "trim_logo_var") or self.trim_logo_var.get()):
            for idx, l_item in enumerate(self.nle_project.logo_items):
                if not self.nle_project.is_item_visible_at("V4", l_item, tl_now):
                    continue
                logo_p = str(l_item.get("path", "")).strip()
                l_scale = max(0.04, min(0.85, float(l_item.get("scale", 0.16))))
                lw = max(24, int(round(box_w * l_scale)))
                lx_pct = float(l_item.get("x", 0.80))
                ly_pct = float(l_item.get("y", 0.04))
                anchor_mode = l_item.get("anchor", "nw")

                v4_ck = (
                    "V4", idx, logo_p, lw,
                    round(float(l_item.get("opacity", 0.85)), 2),
                    round(float(l_item.get("rotation", 0.0)), 1),
                )
                l_im_final = self._overlay_pil_cache.get(v4_ck)
                if l_im_final is None and logo_p and Path(logo_p).is_file():
                    try:
                        with Image.open(logo_p) as lim:
                            ow, oh = lim.size
                            lh = max(14, int(round(lw * (oh / max(1, ow)))))
                            l_rgba = lim.convert("RGBA").resize((lw, lh), Image.Resampling.LANCZOS)
                        l_im_final = apply_opacity_and_rotation(
                            l_rgba,
                            opacity=float(l_item.get("opacity", 0.85)),
                            rotation_deg=float(l_item.get("rotation", 0.0)),
                        )
                        if l_im_final is not None:
                            if len(self._overlay_pil_cache) > 64:
                                self._overlay_pil_cache.clear()
                            self._overlay_pil_cache[v4_ck] = l_im_final
                    except Exception:
                        l_im_final = None

                if l_im_final is not None:
                    _op_m, off_x, off_y, _sc_m, _rot_m = evaluate_item_animation(l_item, tl_now, box_w, box_h)
                    if is_interactive:
                        _op_m = max(0.35, _op_m)
                    if _op_m < 0.01:
                        continue
                    anim_logo = l_im_final
                    if abs(_sc_m - 1.0) > 0.02:
                        nw = max(10, int(round(anim_logo.width * _sc_m)))
                        nh = max(10, int(round(anim_logo.height * _sc_m)))
                        anim_logo = anim_logo.resize((nw, nh), Image.Resampling.BILINEAR)
                    if _op_m < 0.99 or abs(_rot_m) > 0.2:
                        anim_logo = apply_opacity_and_rotation(anim_logo, opacity=_op_m, rotation_deg=_rot_m)

                    photo = ImageTk.PhotoImage(anim_logo)
                    photo_refs.append(photo)
                    fw, fh = anim_logo.size
                    if anchor_mode == "center":
                        lx0 = vx0 + int(round(box_w * lx_pct)) - fw // 2 + off_x
                        ly0 = vy0 + int(round(box_h * ly_pct)) - fh // 2 + off_y
                    else:
                        lx0 = vx0 + int(round(box_w * lx_pct)) + off_x
                        ly0 = vy0 + int(round(box_h * ly_pct)) + off_y
                    canvas.create_image(lx0, ly0, anchor="nw", image=photo)
                    lx1, ly1 = lx0 + fw, ly0 + fh
                else:
                    fw, fh = lw, max(20, int(lw * 0.5))
                    _op_m, off_x, off_y, _sc_m, _rot_m = evaluate_item_animation(l_item, tl_now, box_w, box_h)
                    lx0 = vx0 + int(round(box_w * lx_pct)) + off_x
                    ly0 = vy0 + int(round(box_h * ly_pct)) + off_y
                    lx1, ly1 = lx0 + fw, ly0 + fh
                    canvas.create_rectangle(lx0, ly0, lx1, ly1, fill="#e5534b", outline="#ffffff", width=1)
                    canvas.create_text((lx0 + lx1) // 2, (ly0 + ly1) // 2, text="LOGO", fill="#ffffff", font=("Segoe UI", 8, "bold"))

                if is_interactive:
                    self.player_canvas_element_boxes[("V4", idx)] = {
                        "rect": (lx0, ly0, lx1, ly1),
                        "center": ((lx0 + lx1) // 2, (ly0 + ly1) // 2),
                        "handles": {
                            "tl": (lx0, ly0),
                            "tr": (lx1, ly0),
                            "bl": (lx0, ly1),
                            "br": (lx1, ly1),
                            "rot": ((lx0 + lx1) // 2, max(vy0 + 4, ly0 - 18)),
                        },
                    }

        # Live Subtitle Preview at Playhead
        if hasattr(self, "trim_burn_subs_var") and self.trim_burn_subs_var.get():
            live_sub = self._get_live_subtitle_at(tl_now) if hasattr(self, "_get_live_subtitle_at") else ""
            sub_txt = live_sub or (self.text("branding_subs_sample") if not self._is_playing() else "")
            if sub_txt:
                sub_y = vy1 - max(18, int(box_h * 0.065))
                sub_col_key = getattr(self, "subtitle_style", {}).get("text_color", "yellow")
                col_hex = "#FFE600" if sub_col_key == "yellow" else "#FFFFFF"
                shaped_sub = sub_txt
                f_sz = max(8, min(14, box_w // 34))
                stw = min(box_w - 12, max(60, len(shaped_sub) * (f_sz - 2) + 20))
                canvas.create_rectangle(
                    (vx0 + vx1) // 2 - stw // 2, sub_y - f_sz - 3,
                    (vx0 + vx1) // 2 + stw // 2, sub_y + f_sz + 3,
                    fill="#0d1117", outline="#30363d", width=1,
                )
                canvas.create_text(
                    (vx0 + vx1) // 2, sub_y,
                    text=shaped_sub, fill=col_hex, font=("Segoe UI", f_sz, "bold"),
                )

    def _render_player_studio_canvas(self):
        if not hasattr(self, "player_studio_canvas"):
            return

        cw = self.player_studio_canvas.winfo_width()
        ch = self.player_studio_canvas.winfo_height()
        if cw < 40 or ch < 40:
            if not getattr(self, "_studio_retry_pending", False):
                self._studio_retry_pending = True
                self.after(50, self._retry_render_studio_canvas)
            return

        is_ar = self.language_var.get() == "العربية"
        self.player_studio_canvas.delete("all")
        self.player_canvas_element_boxes.clear()
        self._overlay_photo_refs.clear()

        # 1. Cinema Dark Surrounding Stage
        self.player_studio_canvas.create_rectangle(0, 0, cw, ch, fill="#07090d", outline="")

        # 2. Target Aspect Ratio & Active Box Calculations
        vx0, vy0, box_w, box_h, target_aspect, ratio_key = self._get_player_video_box_metrics(cw, ch)
        vx1 = vx0 + box_w
        vy1 = vy0 + box_h
        self._player_canvas_video_box = (vx0, vy0, vx1, vy1)
        has_frame = self._cached_player_frame is not None

        # 3. Outer Matte Surround
        if vx0 > 0:
            self.player_studio_canvas.create_rectangle(0, 0, vx0, ch, fill="#05070b", outline="")
        if vx1 < cw:
            self.player_studio_canvas.create_rectangle(vx1, 0, cw, ch, fill="#05070b", outline="")
        if vy0 > 0:
            self.player_studio_canvas.create_rectangle(vx0, 0, vx1, vy0, fill="#05070b", outline="")
        if vy1 < ch:
            self.player_studio_canvas.create_rectangle(vx0, vy1, vx1, ch, fill="#05070b", outline="")

        # 4. Render Video Frame with Pan / Zoom / Fit / Color Grading (Track V1)
        fit_mode = self.video_branding_config.get("fit_mode", "crop")
        tl_now = float(getattr(self, "nle_playhead_sec", 0.0))
        c_idx, cur_clip, _src_now = self.nle_project.timeline_to_source(tl_now) if hasattr(self, "nle_project") else (0, None, tl_now)
        xf = self._get_effective_video_transform(c_idx)
        v1_enabled = self.nle_project.track_enabled.get("V1", True) if hasattr(self, "nle_project") else True
        in_gap = bool(hasattr(self, "nle_project") and self.nle_project.clips and cur_clip is None)

        if in_gap:
            self.player_studio_canvas.create_rectangle(vx0, vy0, vx1, vy1, fill="#000000", outline="")
            if not self._is_playing():
                gap_badge = "↔ فجوة صامتة" if is_ar else "↔ Timeline Gap"
                self.player_studio_canvas.create_text(
                    (vx0 + vx1) // 2, (vy0 + vy1) // 2,
                    text=gap_badge, fill="#388bfd", font=("Segoe UI", max(9, min(14, box_w // 24)), "bold")
                )
        elif has_frame and v1_enabled:
            try:
                final_im = None
                color_cfg = (
                    self._get_effective_color_config(c_idx)
                    if hasattr(self, "_get_effective_color_config")
                    else self.video_branding_config.get("color_config", {})
                )
                color_on = isinstance(color_cfg, dict) and color_cfg.get("enabled", True) and not is_color_neutral(color_cfg)
                cur_comp_key = (
                    id(self._cached_player_frame), box_w, box_h, fit_mode,
                    round(xf["zoom"], 3), round(xf["pan_x"], 4), round(xf["pan_y"], 4),
                    round(float(xf.get("rotation", 0.0)), 2),
                    bool(xf["flip_h"]), bool(xf["clamp_edges"]),
                    color_on,
                    round(float(color_cfg.get("brightness", 0.0)), 3) if color_on else 0.0,
                    round(float(color_cfg.get("contrast", 1.0)), 3) if color_on else 1.0,
                    round(float(color_cfg.get("saturation", 1.0)), 3) if color_on else 1.0,
                    round(float(color_cfg.get("temperature", 0.0)), 3) if color_on else 0.0,
                    round(float(color_cfg.get("gamma", 1.0)), 3) if color_on else 1.0,
                    round(float(color_cfg.get("red", 0.0)), 3) if color_on else 0.0,
                    round(float(color_cfg.get("green", 0.0)), 3) if color_on else 0.0,
                    round(float(color_cfg.get("blue", 0.0)), 3) if color_on else 0.0,
                )
                comp_item = getattr(self, "_ready_composed_video", None)
                if comp_item is not None:
                    c_key, c_im = comp_item
                    if c_key == cur_comp_key:
                        final_im = c_im

                if final_im is None:
                    frame_to_draw = self._cached_player_frame
                    if color_on:
                        frame_to_draw = apply_color_to_image(frame_to_draw, color_cfg)

                    final_im = render_transformed_pil_frame(
                        frame_to_draw,
                        box_w,
                        box_h,
                        fit_mode=fit_mode,
                        zoom=xf["zoom"],
                        pan_x=xf["pan_x"],
                        pan_y=xf["pan_y"],
                        flip_h=xf["flip_h"],
                        clamp_edges=xf["clamp_edges"],
                        rotation=xf.get("rotation", 0.0),
                    )
                self._player_rendered_frame_im = final_im
                self._player_photo_image = ImageTk.PhotoImage(final_im)
                self.player_studio_canvas.create_image(vx0, vy0, anchor="nw", image=self._player_photo_image)
            except Exception:
                self.player_studio_canvas.create_rectangle(vx0, vy0, vx1, vy1, fill="#141922", outline="")
        elif has_frame and not v1_enabled:
            self.player_studio_canvas.create_rectangle(vx0, vy0, vx1, vy1, fill="#000000", outline="")
        else:
            self.player_studio_canvas.create_rectangle(vx0, vy0, vx1, vy1, fill="#121721", outline="")
            if getattr(self, "input_path", None) and self.input_path.is_file() and self.input_path.suffix.lower() in convert.VIDEO_EXTS:
                msg = "⏳ جاري تجهيز معاينة الفيديو..." if is_ar else "⏳ Loading video preview..."
                if not getattr(self, "_preview_decode_busy", False) and self._cached_player_frame is None:
                    self.after(20, lambda: self._request_fast_preview_frame(0.0, force=True))
            else:
                msg = "🎬 اختر فيديو للبدء في المونتاج الاحترافي" if is_ar else "🎬 Load a video to start DaVinci editing"
            self.player_studio_canvas.create_text(
                (vx0 + vx1) // 2, (vy0 + vy1) // 2,
                text=msg, fill="#8b949e", font=("Segoe UI", max(9, min(12, box_w // 26)), "bold")
            )

        # 5. Rule-of-Thirds Safe Grid + Drag Snap Guides
        if self.video_branding_config.get("show_safe_grid", False):
            for frac in (1.0 / 3.0, 2.0 / 3.0):
                gx = vx0 + int(box_w * frac)
                gy = vy0 + int(box_h * frac)
                self.player_studio_canvas.create_line(gx, vy0, gx, vy1, fill="#484f58", dash=(3, 3))
                self.player_studio_canvas.create_line(vx0, gy, vx1, gy, fill="#484f58", dash=(3, 3))
            self.player_studio_canvas.create_line((vx0 + vx1) // 2 - 10, (vy0 + vy1) // 2, (vx0 + vx1) // 2 + 10, (vy0 + vy1) // 2, fill="#58a6ff")
            self.player_studio_canvas.create_line((vx0 + vx1) // 2, (vy0 + vy1) // 2 - 10, (vx0 + vx1) // 2, (vy0 + vy1) // 2 + 10, fill="#58a6ff")

        if getattr(self, "_snap_guide_x", False):
            self.player_studio_canvas.create_line((vx0 + vx1) // 2, vy0, (vx0 + vx1) // 2, vy1, fill="#00e5ff", width=1, dash=(4, 2))
        if getattr(self, "_snap_guide_y", False):
            self.player_studio_canvas.create_line(vx0, (vy0 + vy1) // 2, vx1, (vy0 + vy1) // 2, fill="#00e5ff", width=1, dash=(4, 2))

        # 6. Render Overlays (Track V2 Icons/Media, Track V3 Text+, Track V4 Logos, Subtitles)
        self._render_overlay_layers(
            canvas=self.player_studio_canvas,
            tl_now=tl_now,
            cw=cw,
            ch=ch,
            box_w=box_w,
            box_h=box_h,
            vx0=vx0,
            vy0=vy0,
            is_interactive=True,
            photo_refs=self._overlay_photo_refs,
        )

        # 7. Sync video_surface placement and overlay geometry if video is currently playing
        if hasattr(self, "video_surface"):
            if (
                self._is_playing()
                and not in_gap
                and not getattr(self, "_transport_waiting", False)
                and not getattr(self, "studio_live_preview_mode", False)
            ):
                self.video_surface.place(in_=self.player_studio_canvas, x=vx0, y=vy0, width=box_w, height=box_h)
                try:
                    tk.Misc.tkraise(self.video_surface)
                except Exception:
                    pass
                self._sync_playback_overlay_geometry()
            else:
                try:
                    self.video_surface.place_forget()
                    self.video_surface.place(x=-9999, y=-9999, width=1, height=1)
                    self.video_surface.lower()
                except Exception:
                    pass

        # 8. Framing Border & Margins
        border_col = "#30363d" if ratio_key in ("9:16", "1:1", "4:5") else "#161b22"
        self.player_studio_canvas.create_rectangle(vx0, vy0, vx1, vy1, outline=border_col, width=1)

        # 8b. Interactive Video Rotation Frame & Handle
        self._video_rot_handle_pos = None
        self._video_rot_frame_pts = None
        if getattr(self, "vid_rot_frame_var", None) and self.vid_rot_frame_var.get():
            vcx = (vx0 + vx1) / 2.0
            vcy = (vy0 + vy1) / 2.0
            rot_deg = float(xf.get("rotation", 0.0))
            rad = math.radians(rot_deg)
            cos_r = math.cos(rad)
            sin_r = math.sin(rad)
            fw = max(20.0, (vx1 - vx0) / 2.0 - 12.0)
            fh = max(20.0, (vy1 - vy0) / 2.0 - 12.0)
            pts = []
            corners = []
            for sx, sy in ((-fw, -fh), (fw, -fh), (fw, fh), (-fw, fh)):
                px_r = vcx + sx * cos_r - sy * sin_r
                py_r = vcy + sx * sin_r + sy * cos_r
                pts.extend([px_r, py_r])
                corners.append((px_r, py_r))
            rot_col = TRANSFORM_CHANNEL_COLORS.get("rotation", "#f43f5e")
            self.player_studio_canvas.create_polygon(pts, outline=rot_col, fill="", width=2, dash=(6, 3))
            # Corner dots on the rotation frame
            for cx_p, cy_p in corners:
                self.player_studio_canvas.create_oval(cx_p - 4, cy_p - 4, cx_p + 4, cy_p + 4, fill=rot_col, outline="#ffffff", width=1)
            # Top-center of rotated frame & handle sticking outward (or clamped inside canvas)
            tcx = vcx + 0.0 * cos_r - (-fh) * sin_r
            tcy = vcy + 0.0 * sin_r + (-fh) * cos_r
            handle_dist = fh + 18.0
            hx = max(14.0, min(cw - 14.0, vcx + 0.0 * cos_r - (-handle_dist) * sin_r))
            hy = max(14.0, min(ch - 18.0, vcy + 0.0 * sin_r + (-handle_dist) * cos_r))
            self.player_studio_canvas.create_line(tcx, tcy, hx, hy, fill=rot_col, width=2)
            self.player_studio_canvas.create_oval(hx - 8, hy - 8, hx + 8, hy + 8, fill=rot_col, outline="#ffffff", width=2)
            self.player_studio_canvas.create_oval(vcx - 3, vcy - 3, vcx + 3, vcy + 3, fill=rot_col, outline="#ffffff", width=1)
            self.player_studio_canvas.create_text(
                vcx, vcy - 14, text=f"{rot_deg:+.1f}°", fill="#ffffff", font=("Consolas", 9, "bold")
            )
            self._video_rot_handle_pos = (hx, hy)
            self._video_rot_frame_pts = corners
            self._video_rot_center = (vcx, vcy)

        hud_parts = [ratio_key.upper() if ratio_key != "original" else ("الأصلي" if is_ar else "ORIG")]
        if abs(xf["zoom"] - 1.0) > 0.01 or abs(xf["pan_x"]) > 0.005 or abs(xf["pan_y"]) > 0.005 or abs(xf.get("rotation", 0.0)) > 0.1:
            hud_parts.append(
                f"🔍{xf['zoom']:.2f}x  X:{int(round(xf['pan_x']*100)):+d}% Y:{int(round(xf['pan_y']*100)):+d}% 🔄{xf.get('rotation', 0.0):+.0f}°"
            )
        if len(self.nle_project.clips) > 1:
            hud_parts.append(f"Clip {c_idx + 1}/{len(self.nle_project.clips)}")
        hud_txt = " | ".join(hud_parts)
        if vy0 >= 20:
            self.player_studio_canvas.create_text((vx0 + vx1) // 2, vy0 - 10, text=hud_txt, fill="#6e7681", font=("Segoe UI", 8))

        # 11. Selection Gizmo
        sel_norm = self._normalize_selection_ref(self.player_canvas_selected)
        if sel_norm in self.player_canvas_element_boxes:
            box = self.player_canvas_element_boxes[sel_norm]
            rx0, ry0, rx1, ry1 = box["rect"]
            self.player_studio_canvas.create_rectangle(
                rx0 - 2, ry0 - 2, rx1 + 2, ry1 + 2,
                outline="#FFFFFF", width=2, dash=(5, 3),
            )
            rot_hx, rot_hy = box["handles"]["rot"]
            self.player_studio_canvas.create_line((rx0 + rx1) // 2, ry0 - 2, rot_hx, rot_hy, fill="#3fb950", width=2)
            self.player_studio_canvas.create_oval(rot_hx - 5, rot_hy - 5, rot_hx + 5, rot_hy + 5, fill="#3fb950", outline="#ffffff", width=1.5)
            hs = 5
            for h_key in ("tl", "tr", "bl", "br"):
                hx, hy = box["handles"][h_key]
                self.player_studio_canvas.create_rectangle(
                    hx - hs, hy - hs, hx + hs, hy + hs,
                    fill="#FFFFFF", outline="#0d1117", width=1.5,
                )

        # 12. Bottom Hint Bar
        hint_text = (
            "🖱️ اسحب داخل الفيديو لتحريك الكادر | عجلة الماوس للزوم | انقر على أي عنصر لتحريكه وتكبيره وتدويره"
            if is_ar
            else "🖱️ Drag video to Pan X/Y | Scroll Wheel to Zoom | Click any overlay to Move, Resize, or Rotate"
        )
        self.player_studio_canvas.create_text(cw // 2, ch - 7, text=hint_text, fill="#6e7681", font=("Segoe UI", 8))

    # -------------------------------------------------------------------------
    # Mouse & Interactive Events
    # -------------------------------------------------------------------------
    def _normalize_selection_ref(self, sel):
        if sel == "logo":
            return ("V4", 0) if (hasattr(self, "nle_project") and self.nle_project.logo_items) else None
        if isinstance(sel, str) and sel.startswith("text_"):
            try:
                return ("V3", int(sel.split("_")[1]))
            except ValueError:
                return None
        if isinstance(sel, tuple) and len(sel) == 2:
            return sel
        if isinstance(sel, tuple) and len(sel) == 3 and sel[0] in ("anim_in", "anim_out"):
            return sel
        return None

    def _on_player_canvas_press(self, event):
        mx, my = event.x, event.y
        try:
            if hasattr(self, "focus_get") and self.focus_get() != self.player_studio_canvas:
                self.player_studio_canvas.focus_set()
        except Exception:
            pass
        self.player_canvas_drag_start = (mx, my)
        self._drag_undo_recorded = False

        # 0. Video Rotation Frame Handle or Border (when enabled)
        rot_hp = getattr(self, "_video_rot_handle_pos", None)
        if rot_hp is not None and getattr(self, "vid_rot_frame_var", None) and self.vid_rot_frame_var.get():
            hx, hy = rot_hp
            hit_rot = math.hypot(mx - hx, my - hy) <= 18.0
            if not hit_rot:
                corners = getattr(self, "_video_rot_frame_pts", None) or []
                for ci in range(len(corners)):
                    ax, ay = corners[ci]
                    bx, by = corners[(ci + 1) % len(corners)]
                    abx, aby = bx - ax, by - ay
                    ab2 = abx * abx + aby * aby
                    t_proj = max(0.0, min(1.0, ((mx - ax) * abx + (my - ay) * aby) / ab2)) if ab2 > 1e-6 else 0.0
                    px_c, py_c = ax + t_proj * abx, ay + t_proj * aby
                    if math.hypot(mx - px_c, my - py_c) <= 14.0:
                        hit_rot = True
                        break
            if hit_rot:
                vcx, vcy = getattr(self, "_video_rot_center", ((self._player_canvas_video_box[0] + self._player_canvas_video_box[2]) / 2.0, (self._player_canvas_video_box[1] + self._player_canvas_video_box[3]) / 2.0))
                c_idx = self._get_selected_or_active_clip_idx()
                xf = self._get_effective_video_transform(c_idx)
                self.player_canvas_drag_mode = "rotate_video"
                self.player_canvas_drag_orig_rot = float(xf.get("rotation", 0.0))
                self._video_rot_start_angle = math.degrees(math.atan2(my - vcy, mx - vcx))
                self.player_studio_canvas.configure(cursor="exchange")
                return

        sel_norm = self._normalize_selection_ref(self.player_canvas_selected)
        parent_sel = (sel_norm[1], sel_norm[2]) if (sel_norm and len(sel_norm) == 3) else sel_norm

        # 1. Check Handles of Selected Overlay
        if parent_sel in self.player_canvas_element_boxes:
            box = self.player_canvas_element_boxes[parent_sel]
            for h_name, (hx, hy) in box["handles"].items():
                if abs(mx - hx) <= 8 and abs(my - hy) <= 8:
                    self.player_canvas_drag_mode = h_name
                    tkey, idx = parent_sel
                    tlist = self.nle_project.get_track_list(tkey)
                    if 0 <= idx < len(tlist):
                        it = tlist[idx]
                        self.player_canvas_drag_orig_scale = float(it.get("font_size", 34) if tkey == "V3" else it.get("scale", 0.20))
                        self.player_canvas_drag_orig_rot = float(it.get("rotation", 0.0))
                    return

        # 2. Hit-test Overlays
        clicked_elem = None
        for elem_ref, box in reversed(list(self.player_canvas_element_boxes.items())):
            x0, y0, x1, y1 = box["rect"]
            if x0 <= mx <= x1 and y0 <= my <= y1:
                clicked_elem = elem_ref
                break

        if clicked_elem is not None:
            prev_sel = self._normalize_selection_ref(self.player_canvas_selected)
            curr_ctx = getattr(self, "active_inspector_context", None)
            selection_changed = (prev_sel != clicked_elem) or (curr_ctx != "overlay")

            self.player_canvas_selected = clicked_elem
            self.player_canvas_drag_mode = "move"
            tkey, idx = clicked_elem
            tlist = self.nle_project.get_track_list(tkey)
            if 0 <= idx < len(tlist):
                it = tlist[idx]
                self.player_canvas_drag_orig_pos = (float(it.get("x", 0.5)), float(it.get("y", 0.5)))

            if hasattr(self, "davinci_timeline"):
                if getattr(self.davinci_timeline, "selected_ref", None) != clicked_elem:
                    self.davinci_timeline.selected_ref = clicked_elem
                    self.davinci_timeline.selected_items = {clicked_elem}
                    self.davinci_timeline.redraw()

            if selection_changed:
                if hasattr(self, "_show_inspector_context"):
                    self._show_inspector_context("overlay")
                else:
                    self._update_inspector_properties()

            self._render_player_studio_canvas()
            return

        # 3. Direct Video Pan Drag
        vx0, vy0, vx1, vy1 = self._player_canvas_video_box
        c_idx = self._get_selected_or_active_clip_idx()
        prev_sel = self._normalize_selection_ref(self.player_canvas_selected)
        curr_ctx = getattr(self, "active_inspector_context", None)
        clip_ref = ("clip", c_idx)
        clip_changed = (prev_sel != clip_ref) or (curr_ctx != "video")

        self.player_canvas_selected = clip_ref
        if hasattr(self, "davinci_timeline"):
            if getattr(self.davinci_timeline, "selected_ref", None) != clip_ref:
                self.davinci_timeline.selected_ref = clip_ref
                self.davinci_timeline.selected_items = {clip_ref}
                self.davinci_timeline.redraw()

        if vx0 <= mx <= vx1 and vy0 <= my <= vy1:
            self.player_canvas_drag_mode = "pan_video"
            xf = self._get_effective_video_transform(c_idx)
            self.player_canvas_drag_orig_pos = (xf["pan_x"], xf["pan_y"])
            self.player_studio_canvas.configure(cursor="arrow")
        else:
            self.player_canvas_drag_mode = None

        self._sync_transform_sliders_from_state()
        self._render_player_studio_canvas()
        if clip_changed:
            self._update_inspector_properties()

    def _on_player_canvas_drag(self, event):
        if not self.player_canvas_drag_mode:
            return

        vx0, vy0, vx1, vy1 = self._player_canvas_video_box
        vw = max(1.0, float(vx1 - vx0))
        vh = max(1.0, float(vy1 - vy0))
        dx = event.x - self.player_canvas_drag_start[0]
        dy = event.y - self.player_canvas_drag_start[1]

        if self.player_canvas_drag_mode == "pan_video":
            if not getattr(self, "_drag_undo_recorded", False) and (abs(dx) > 2 or abs(dy) > 2):
                if hasattr(self, "push_app_undo"):
                    self.push_app_undo("تحريك الفيديو على الشاشة", "Pan Video on Canvas")
                self._drag_undo_recorded = True
            orig_px, orig_py = self.player_canvas_drag_orig_pos
            new_px = orig_px + (dx / vw)
            new_py = orig_py + (dy / vh)
            self._set_effective_video_transform(pan_x=new_px, pan_y=new_py)
            self._sync_transform_sliders_from_state()
            self._render_player_studio_canvas()
            return

        if self.player_canvas_drag_mode == "rotate_video":
            vcx, vcy = getattr(self, "_video_rot_center", ((vx0 + vx1) / 2.0, (vy0 + vy1) / 2.0))
            cur_angle = math.degrees(math.atan2(event.y - vcy, event.x - vcx))
            delta = cur_angle - getattr(self, "_video_rot_start_angle", cur_angle)
            while delta > 180.0:
                delta -= 360.0
            while delta < -180.0:
                delta += 360.0
            if not getattr(self, "_drag_undo_recorded", False) and abs(delta) > 0.2:
                if hasattr(self, "push_app_undo"):
                    self.push_app_undo("تدوير الفيديو على الشاشة", "Rotate Video on Canvas")
                self._drag_undo_recorded = True
            new_rot = self.player_canvas_drag_orig_rot + delta
            while new_rot > 180.0:
                new_rot -= 360.0
            while new_rot < -180.0:
                new_rot += 360.0
            for snap_a in (-180.0, -90.0, -45.0, 0.0, 45.0, 90.0, 180.0):
                if abs(new_rot - snap_a) < 2.5:
                    new_rot = snap_a
                    break
            self._set_effective_video_transform(rotation=round(new_rot, 1))
            self._sync_transform_sliders_from_state()
            self._render_player_studio_canvas()
            return

        sel_norm = self._normalize_selection_ref(self.player_canvas_selected)
        if not sel_norm or sel_norm[0] not in ("V2", "V3", "V4"):
            return
        tkey, idx = sel_norm
        tlist = self.nle_project.get_track_list(tkey)
        if not (0 <= idx < len(tlist)):
            return
        if not getattr(self, "_drag_undo_recorded", False) and (abs(dx) > 2 or abs(dy) > 2):
            self.nle_project.push_undo()
            self._drag_undo_recorded = True
        item = tlist[idx]

        if self.player_canvas_drag_mode == "move":
            self._cancel_snap_guide_clear()
            orig_x, orig_y = self.player_canvas_drag_orig_pos
            nx = max(0.0, min(0.98, orig_x + dx / vw))
            ny = max(0.0, min(0.98, orig_y + dy / vh))

            self._snap_guide_x = False
            self._snap_guide_y = False
            if tkey in ("V2", "V3") or item.get("anchor") == "center":
                if abs(nx - 0.50) < 0.022:
                    nx = 0.50
                    self._snap_guide_x = True
                if abs(ny - 0.50) < 0.022:
                    ny = 0.50
                    self._snap_guide_y = True

            item["x"] = round(nx, 4)
            item["y"] = round(ny, 4)
            if tkey == "V4" and idx == 0:
                self.video_branding_config["logo_x"] = item["x"]
                self.video_branding_config["logo_y"] = item["y"]
            now = time.monotonic()
            if hasattr(self, "_overlay_xy_vars") and self._overlay_xy_vars:
                if (now - getattr(self, "_last_drag_xy_update", 0.0)) > 0.06:
                    self._last_drag_xy_update = now
                    try:
                        self._overlay_xy_vars[0].set(f"{nx * 100.0:.1f}")
                        self._overlay_xy_vars[1].set(f"{ny * 100.0:.1f}")
                    except Exception:
                        pass
            self._render_player_studio_canvas()

        elif self.player_canvas_drag_mode == "rot":
            box = self.player_canvas_element_boxes.get(sel_norm)
            if box:
                cx, cy = box["center"]
                angle_deg = math.degrees(math.atan2(event.y - cy, event.x - cx)) + 90.0
                while angle_deg > 180.0:
                    angle_deg -= 360.0
                while angle_deg < -180.0:
                    angle_deg += 360.0
                for snap_a in (-180.0, -90.0, -45.0, 0.0, 45.0, 90.0, 180.0):
                    if abs(angle_deg - snap_a) < 3.5:
                        angle_deg = snap_a
                        break
                item["rotation"] = round(angle_deg, 1)
                self._render_player_studio_canvas()

        elif self.player_canvas_drag_mode in ("tl", "tr", "bl", "br"):
            dist_delta = (dx + dy) / 2.0
            if self.player_canvas_drag_mode in ("tl", "bl"):
                dist_delta = (-dx + dy) / 2.0 if self.player_canvas_drag_mode == "bl" else (-dx - dy) / 2.0
            elif self.player_canvas_drag_mode == "tr":
                dist_delta = (dx - dy) / 2.0

            if tkey == "V3":
                new_fs = max(14, min(160, int(round(self.player_canvas_drag_orig_scale + dist_delta * 0.35))))
                item["font_size"] = new_fs
            else:
                max_sc = 3.0 if tkey == "V2" else (2.0 if tkey == "V4" else 1.5)
                new_sc = max(0.05, min(max_sc, self.player_canvas_drag_orig_scale + (dist_delta / vw)))
                item["scale"] = round(new_sc, 3)
                if tkey == "V4" and idx == 0:
                    self.video_branding_config["logo_scale"] = item["scale"]
            self._render_player_studio_canvas()

    def _on_player_canvas_release(self, _e):
        self._cancel_snap_guide_clear()
        self._snap_guide_x = False
        self._snap_guide_y = False
        drag_mode = self.player_canvas_drag_mode
        self.player_canvas_drag_mode = None
        self.player_studio_canvas.configure(cursor="arrow")
        if drag_mode:
            if hasattr(self, "davinci_timeline"):
                self.davinci_timeline.redraw()
            self._save_settings()
            self._refresh_master_export_summary()
            self._render_player_studio_canvas()
            sel_norm = self._normalize_selection_ref(self.player_canvas_selected)
            if drag_mode == "move" and hasattr(self, "_overlay_xy_vars") and self._overlay_xy_vars and sel_norm:
                tkey = sel_norm[1] if (len(sel_norm) == 3 and sel_norm[0] in ("anim_in", "anim_out")) else sel_norm[0]
                idx = sel_norm[2] if (len(sel_norm) == 3 and sel_norm[0] in ("anim_in", "anim_out")) else sel_norm[1]
                tlist = self.nle_project.get_track_list(tkey)
                if 0 <= idx < len(tlist):
                    item = tlist[idx]
                    try:
                        self._overlay_xy_vars[0].set(f"{float(item.get('x', 0.5)) * 100.0:.1f}")
                        self._overlay_xy_vars[1].set(f"{float(item.get('y', 0.5)) * 100.0:.1f}")
                    except Exception:
                        pass
            else:
                self._update_inspector_properties()

    def _cancel_snap_guide_clear(self):
        aid = getattr(self, "_snap_guide_clear_after_id", None)
        if aid is not None:
            try:
                self.after_cancel(aid)
            except Exception:
                pass
            self._snap_guide_clear_after_id = None

    def _schedule_snap_guide_clear(self, delay_ms: int = 900):
        self._cancel_snap_guide_clear()
        if hasattr(self, "after"):
            def _clear():
                self._snap_guide_clear_after_id = None
                if getattr(self, "_snap_guide_x", False) or getattr(self, "_snap_guide_y", False):
                    self._snap_guide_x = False
                    self._snap_guide_y = False
                    self._render_player_studio_canvas()
            try:
                self._snap_guide_clear_after_id = self.after(delay_ms, _clear)
            except Exception:
                self._snap_guide_clear_after_id = None

    @staticmethod
    def _snap_nudge_axis(cur_val: float, raw_val: float, step: float, can_snap: bool):
        """Snap an arrow-key nudge to 0.50 when crossing or entering center, without trapping at 0.50."""
        if not can_snap:
            return raw_val, False
        if step == 0.0:
            if abs(cur_val - 0.50) <= 1e-6:
                return 0.50, True
            return raw_val, False
        if abs(cur_val - 0.50) <= 1e-6:
            # Already centered: let the user step away from 0.50 without snapping back.
            return raw_val, False
        crossed = (cur_val < 0.50 <= raw_val) or (cur_val > 0.50 >= raw_val)
        snap_thresh = min(0.022, max(0.004, abs(step) * 3.0))
        moving_toward = abs(raw_val - 0.50) < abs(cur_val - 0.50)
        if crossed or (moving_toward and abs(raw_val - 0.50) < snap_thresh):
            return 0.50, True
        return raw_val, False

    def _nudge_selected_element(self, dx_step: float, dy_step: float) -> bool:
        """
        Nudges the currently selected overlay element (V3 Text, V4 Logo, V2 Icon/Media)
        in normalized coordinates (0.0 to 1.0) using arrow keys.
        Returns True if an element was moved, False otherwise.
        """
        if not hasattr(self, "nle_project"):
            return False
        sel_norm = self._normalize_selection_ref(getattr(self, "player_canvas_selected", None))
        if not sel_norm or sel_norm[0] not in ("V2", "V3", "V4"):
            return False

        tkey = sel_norm[1] if (len(sel_norm) == 3 and sel_norm[0] in ("anim_in", "anim_out")) else sel_norm[0]
        idx = sel_norm[2] if (len(sel_norm) == 3 and sel_norm[0] in ("anim_in", "anim_out")) else sel_norm[1]

        tlist = self.nle_project.get_track_list(tkey)
        if not (0 <= idx < len(tlist)):
            return False

        # Debounced undo recording: push undo once every 1.5s burst of arrow taps
        now = time.monotonic()
        last_u = getattr(self, "_last_nudge_undo_time", 0.0)
        if (now - last_u) > 1.5:
            self.nle_project.push_undo()
            self._last_nudge_undo_time = now

        item = tlist[idx]
        cur_x = float(item.get("x", 0.5))
        cur_y = float(item.get("y", 0.5))

        raw_x = max(0.0, min(0.99, round(cur_x + dx_step, 4)))
        raw_y = max(0.0, min(0.99, round(cur_y + dy_step, 4)))

        can_snap = (tkey in ("V2", "V3")) or (item.get("anchor") == "center")
        new_x, snap_x = self._snap_nudge_axis(cur_x, raw_x, dx_step, can_snap)
        new_y, snap_y = self._snap_nudge_axis(cur_y, raw_y, dy_step, can_snap)

        self._snap_guide_x = snap_x
        self._snap_guide_y = snap_y
        if snap_x or snap_y:
            self._schedule_snap_guide_clear()
        else:
            self._cancel_snap_guide_clear()

        item["x"] = new_x
        item["y"] = new_y

        if tkey == "V4" and idx == 0 and hasattr(self, "video_branding_config"):
            self.video_branding_config["logo_x"] = new_x
            self.video_branding_config["logo_y"] = new_y

        # Update inspector spinbox display variables in real time if present
        if hasattr(self, "_overlay_xy_vars") and self._overlay_xy_vars:
            try:
                self._overlay_xy_vars[0].set(f"{new_x * 100.0:.1f}")
                self._overlay_xy_vars[1].set(f"{new_y * 100.0:.1f}")
            except Exception:
                pass

        if hasattr(self, "_overlay_pil_cache"):
            self._overlay_pil_cache.clear()

        self._render_player_studio_canvas()
        self._save_settings()
        return True

    def _on_player_canvas_mousewheel(self, event):
        """MouseWheel on Viewer zooms video frame smoothly (or scales overlay with Shift)."""
        step = 1 if event.delta > 0 else -1
        shift_held = bool(event.state & 0x0001)
        sel_norm = self._normalize_selection_ref(self.player_canvas_selected)

        if shift_held and sel_norm and sel_norm[0] in ("V2", "V3", "V4"):
            tkey, idx = sel_norm
            tlist = self.nle_project.get_track_list(tkey)
            if 0 <= idx < len(tlist):
                it = tlist[idx]
                if tkey == "V3":
                    it["font_size"] = max(14, min(160, int(it.get("font_size", 34)) + step * 3))
                else:
                    max_sc = 3.0 if tkey == "V2" else (2.0 if tkey == "V4" else 1.5)
                    it["scale"] = round(max(0.05, min(max_sc, float(it.get("scale", 0.2)) + step * 0.02)), 3)
                self._update_inspector_properties()
                self._render_player_studio_canvas()
            return

        xf = self._get_effective_video_transform()
        t_now = float(getattr(self, "nle_playhead_sec", 0.0))
        self._push_transform_undo_debounced(
            ("wheel_zoom", round(t_now, 2)),
            "تكبير/تصغير الفيديو بعجلة الماوس",
            "Zoom Video with Mouse Wheel",
            delay_ms=700,
        )
        factor = 1.08 if step > 0 else (1.0 / 1.08)
        new_z = max(0.25, min(4.0, xf["zoom"] * factor))
        if abs(new_z - 1.0) < 0.03:
            new_z = 1.0
        self._ready_composed_video = None
        self._set_effective_video_transform(zoom=new_z)
        self._sync_transform_sliders_from_state()
        if hasattr(self, "davinci_timeline"):
            self.davinci_timeline.redraw()
        if hasattr(self, "export_opt_framing_var"):
            self.export_opt_framing_var.set(True)
        self._save_settings()
        self._show_studio_canvas()
        self._render_player_studio_canvas()

    def _on_player_canvas_hover(self, event):
        self.player_studio_canvas.configure(cursor="arrow")

    def _on_player_canvas_double_click(self, event):
        mx, my = event.x, event.y
        for elem_ref, box in reversed(list(self.player_canvas_element_boxes.items())):
            x0, y0, x1, y1 = box["rect"]
            if x0 <= mx <= x1 and y0 <= my <= y1:
                self.player_canvas_selected = elem_ref
                self._update_inspector_properties()
                if elem_ref[0] == "V2" and self.nle_project.media_items[elem_ref[1]].get("type") != "image":
                    it = self.nle_project.media_items[elem_ref[1]]
                    dlg = IconPickerDialog(self, initial_key=it.get("icon_key", "subscribe_ar"), initial_text=it.get("text", ""))
                    self.wait_window(dlg)
                    if dlg.result:
                        it["icon_key"] = dlg.result["icon_key"]
                        it["text"] = dlg.result.get("text", "")
                        self._render_player_studio_canvas()
                        self._update_inspector_properties()
                return
        # Safely deselect active item and refresh properties without triggering fullscreen
        self.player_canvas_selected = None
        self._sync_transform_sliders_from_state()
        self._update_inspector_properties()
        self._render_player_studio_canvas()

    def _show_player_canvas_context_menu(self, event):
        menu = tk.Menu(self, tearoff=0)
        is_ar = self.language_var.get() == "العربية"
        menu.add_command(
            label="📝 " + ("إضافة نص جديد هنا" if is_ar else "Add New Text+ Here"),
            command=lambda: self._quick_add_text_at(event.x, event.y),
        )
        menu.add_command(
            label="⭐ " + ("إضافة أيقونة أو شارة احترافية..." if is_ar else "Add Pro Icon / Badge..."),
            command=lambda: self._nle_add_element("icon", self.nle_playhead_sec),
        )
        menu.add_command(
            label="🖼️ " + ("إضافة صورة فوق الفيديو..." if is_ar else "Add Image Overlay..."),
            command=lambda: self._nle_add_element("image", self.nle_playhead_sec),
        )
        menu.add_command(
            label="🛡️ " + ("إضافة / تغيير اللوجو..." if is_ar else "Add / Change Logo..."),
            command=lambda: self._nle_add_element("logo", self.nle_playhead_sec),
        )
        sel_norm = self._normalize_selection_ref(self.player_canvas_selected)
        if sel_norm and (sel_norm[0] in ("V2", "V3", "V4") or (len(sel_norm) == 3 and sel_norm[0] in ("anim_in", "anim_out"))):
            tkey = sel_norm[1] if len(sel_norm) == 3 else sel_norm[0]
            o_idx = sel_norm[2] if len(sel_norm) == 3 else sel_norm[1]
            tlist = self.nle_project.get_track_list(tkey) if hasattr(self, "nle_project") else []
            if 0 <= o_idx < len(tlist):
                ov_item = tlist[o_idx]
                menu.add_separator()

                # 1. In-Animation Submenu
                menu_in = tk.Menu(menu, tearoff=0)
                in_presets = [
                    ("tilt_slide_up", "📐 انزلاق مائل لأعلى (مثل العينة)" if is_ar else "📐 Tilted Slide Up"),
                    ("tilt_slide_down", "📐 انزلاق مائل لأسفل" if is_ar else "📐 Tilted Slide Down"),
                    ("slide_up", "⬆ انزلاق لأعلى" if is_ar else "⬆ Slide Up"),
                    ("slide_down", "⬇ انزلاق لأسفل" if is_ar else "⬇ Slide Down"),
                    ("slide_left", "⬅ انزلاق يسار" if is_ar else "⬅ Slide Left"),
                    ("slide_right", "➡ انزلاق يمين" if is_ar else "➡ Slide Right"),
                    ("float_in", "🎈 طفو ناعم" if is_ar else "🎈 Float In"),
                    ("fade", "💫 تلاشي Fade" if is_ar else "💫 Fade"),
                    ("bounce", "🏀 قفز مطاطي Bounce" if is_ar else "🏀 Elastic Bounce"),
                    ("pop", "💥 وثب سريع Pop" if is_ar else "💥 Pop / Snap"),
                    ("zoom_in", "🔍 تكبير من الصفر" if is_ar else "🔍 Zoom In"),
                    ("zoom_out", "🔎 هبوط من كبير" if is_ar else "🔎 Zoom In Large"),
                    ("dramatic_zoom", "🎬 زوم سينمائي" if is_ar else "🎬 Dramatic Zoom"),
                    ("spin_in", "🌪 دوران Spin 360°" if is_ar else "🌪 Spin In"),
                    ("drop_in", "🪂 سقوط جاذبية" if is_ar else "🪂 Gravity Drop"),
                    ("flash", "⚡ وميض فلاش" if is_ar else "⚡ Flash"),
                    ("glitch", "📺 اهتزاز جليتش" if is_ar else "📺 Glitch Shake"),
                    ("none", "🚫 بدون حركة دخول" if is_ar else "🚫 None"),
                ]

                def _set_canvas_in(pk):
                    self.nle_project.push_undo()
                    ov_item["anim_in"] = pk
                    ov_item["full_duration"] = False
                    self._save_settings()
                    self._render_player_studio_canvas()
                    self._update_inspector_properties()
                    if hasattr(self, "davinci_timeline"):
                        self.davinci_timeline.redraw()

                cur_in = str(ov_item.get("anim_in", "none"))
                for pk, pl in in_presets:
                    chk = "✓ " if cur_in == pk else "   "
                    menu_in.add_command(label=f"{chk}{pl}", command=lambda k=pk: _set_canvas_in(k))
                menu.add_cascade(label="✨ " + ("تأثير حركة الدخول (In-Animation)" if is_ar else "Entrance Animation"), menu=menu_in)

                # 2. Out-Animation Submenu
                menu_out = tk.Menu(menu, tearoff=0)
                out_presets = [
                    ("slide_down", "⬇ انزلاق لأسفل (مثل العينة)" if is_ar else "⬇ Slide Down"),
                    ("slide_up", "⬆ انزلاق لأعلى" if is_ar else "⬆ Slide Up"),
                    ("slide_left", "⬅ انزلاق يسار" if is_ar else "⬅ Slide Left"),
                    ("slide_right", "➡ انزلاق يمين" if is_ar else "➡ Slide Right"),
                    ("tilt_slide_down", "📐 خروج مائل لأسفل" if is_ar else "📐 Tilted Slide Down"),
                    ("fade", "💫 تلاشي Fade" if is_ar else "💫 Fade"),
                    ("shrink", "🤏 انكماش Shrink" if is_ar else "🤏 Shrink Out"),
                    ("zoom_out", "🔍 زوم واختفاء" if is_ar else "🔍 Zoom Out"),
                    ("spin_out", "🌪 دوران Spin 360°" if is_ar else "🌪 Spin Out"),
                    ("drop_out", "🪂 سقوط لأسفل" if is_ar else "🪂 Gravity Drop"),
                    ("flash", "⚡ وميض فلاش" if is_ar else "⚡ Flash Out"),
                    ("none", "🚫 بدون حركة خروج" if is_ar else "🚫 None"),
                ]

                def _set_canvas_out(pk):
                    self.nle_project.push_undo()
                    ov_item["anim_out"] = pk
                    ov_item["full_duration"] = False
                    self._save_settings()
                    self._render_player_studio_canvas()
                    self._update_inspector_properties()
                    if hasattr(self, "davinci_timeline"):
                        self.davinci_timeline.redraw()

                cur_out = str(ov_item.get("anim_out", "none"))
                for pk, pl in out_presets:
                    chk = "✓ " if cur_out == pk else "   "
                    menu_out.add_command(label=f"{chk}{pl}", command=lambda k=pk: _set_canvas_out(k))
                menu.add_cascade(label="✨ " + ("تأثير حركة الخروج (Out-Animation)" if is_ar else "Exit Animation"), menu=menu_out)

                # 3. Quick Preview
                def _canvas_quick_preview():
                    s_v = float(ov_item.get("start_sec", 0.0) or 0.0)
                    self.nle_playhead_sec = max(0.0, s_v - 0.05)
                    if hasattr(self, "_sync_vlc_to_nle_playhead"):
                        self._sync_vlc_to_nle_playhead()
                    self._render_player_studio_canvas()
                    if hasattr(self, "play_playback"):
                        self.play_playback()
                        self.after(1400, lambda: getattr(self, "pause_playback", lambda: None)())

                menu.add_command(label="▶ " + ("معاينة الحركة فوراً" if is_ar else "Preview Animation Now"), command=_canvas_quick_preview)

            menu.add_separator()
            menu.add_command(
                label="🗑️ " + ("حذف العنصر المحدد" if is_ar else "Delete Selected Overlay"),
                command=self._quick_delete_selected_text,
            )
        menu.add_separator()
        menu.add_command(
            label="📱 " + ("تحويل لريلز 9:16 (ملء الشاشة)" if is_ar else "Set 9:16 Reels (Smart Fill)"),
            command=lambda: self._quick_set_aspect_ratio("9:16"),
        )
        menu.add_command(
            label="↺ " + ("إعادة توسيط الكادر والزوم (1.0x)" if is_ar else "Reset Video Pan & Zoom (1.0x)"),
            command=self._reset_video_transform,
        )
        # Overlay Templates Submenu
        tpl_menu = tk.Menu(menu, tearoff=0)
        sel_refs = None
        if hasattr(self, "davinci_timeline") and getattr(self.davinci_timeline, "selected_items", None):
            all_s = self.davinci_timeline.selected_items
            sel_refs = {it for it in all_s if isinstance(it, tuple) and len(it) == 2 and it[0] in ("V2", "V3", "V4", "A2")}
        if not sel_refs and sel_norm and sel_norm[0] in ("V2", "V3", "V4"):
            sel_refs = {(sel_norm[0], sel_norm[1])}

        if sel_refs:
            tpl_menu.add_command(
                label="⭐ " + (f"حفظ العناصر المحددة كقالب جديد ({len(sel_refs)})..." if is_ar else f"Save Selected as Template ({len(sel_refs)})..."),
                command=lambda: self.open_overlay_templates_dialog(selected_refs=sel_refs) if hasattr(self, "open_overlay_templates_dialog") else None,
            )
        tpl_menu.add_command(
            label="💾 " + ("حفظ جميع عناصر التايم لاين كقالب..." if is_ar else "Save All Timeline Overlays as Template..."),
            command=lambda: self.open_overlay_templates_dialog() if hasattr(self, "open_overlay_templates_dialog") else None,
        )
        tpl_menu.add_command(
            label="📋 " + ("إدارة وتصفح مكتبة القوالب الجاهزة..." if is_ar else "Manage & Browse Saved Templates..."),
            command=lambda: self.open_overlay_templates_dialog() if hasattr(self, "open_overlay_templates_dialog") else None,
        )

        saved_tpls = self.get_saved_overlay_templates() if hasattr(self, "get_saved_overlay_templates") else {}
        if saved_tpls:
            tpl_menu.add_separator()
            for t_name in list(saved_tpls.keys())[:20]:
                tpl_menu.add_command(
                    label=f"✨ {t_name}",
                    command=lambda tn=t_name: self.apply_overlay_template(tn, replace_existing=True, notify=True) if hasattr(self, "apply_overlay_template") else None,
                )

        menu.add_cascade(
            label="⭐ " + ("قوالب العناصر الجاهزة (Presets)..." if is_ar else "Overlay Templates (Presets)..."),
            menu=tpl_menu,
        )
        menu.add_separator()
        menu.add_command(
            label="🎨 " + ("تصحيح وتدرج الألوان..." if is_ar else "Color Grading Dialog..."),
            command=self.open_video_color_dialog,
        )
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _quick_add_text_at(self, mx, my):
        vx0, vy0, vx1, vy1 = self._player_canvas_video_box
        vw = max(1, vx1 - vx0)
        vh = max(1, vy1 - vy0)
        nx = max(0.08, min(0.92, (mx - vx0) / vw))
        ny = max(0.05, min(0.95, (my - vy0) / vh))

        is_ar = self.language_var.get() == "العربية"
        self.nle_project.push_undo()
        tot = max(5.0, self._edited_total_duration() or 60.0)
        s_sec = getattr(self, "nle_playhead_sec", 0.0)
        e_sec = min(tot, s_sec + 5.0)

        new_item = {
            "id": self.nle_project.next_id("v3"),
            "text": "نص جديد" if is_ar else "New Text+",
            "x": round(nx, 4),
            "y": round(ny, 4),
            "font_size": 34,
            "font_name": "Segoe UI",
            "bg_color": "black",
            "text_color": "white",
            "opacity": 1.0,
            "rotation": 0.0,
            "full_duration": False,
            "start_sec": s_sec,
            "end_sec": e_sec,
            "enabled": True,
        }
        self.nle_project.text_items.append(new_item)
        self.nle_project.track_enabled["V3"] = True
        self.trim_title_var.set(True)
        if hasattr(self, "export_opt_overlays_var"):
            self.export_opt_overlays_var.set(True)
        self._overlay_pil_cache.clear()
        self.player_canvas_selected = ("V3", len(self.nle_project.text_items) - 1)
        if hasattr(self, "davinci_timeline"):
            self.davinci_timeline.selected_ref = self.player_canvas_selected
            self.davinci_timeline.redraw()
        self._save_settings()
        self._refresh_master_export_summary()
        self._show_inspector_context("overlay")
        self._render_player_studio_canvas()

    def compose_full_res_snapshot_frame(self, target_w: int = None, target_h: int = None) -> Image.Image:
        """
        Renders a full-resolution composite cover snapshot (including transformed video frame,
        aspect ratio crop/letterbox, color grading, V2 media/icons, V3 text+ cards, V4 logo watermarks,
        and in/out animation states at the current playhead).
        """
        if not getattr(self, "input_path", None) or not Path(self.input_path).is_file():
            return None

        # 1. Determine target resolution
        ratio_key = self.trim_aspect_var.get() if hasattr(self, "trim_aspect_var") else "original"
        aspect_lookup = {
            "9:16": (1080, 1920),
            "1:1": (1080, 1080),
            "4:5": (1080, 1350),
            "4:3": (1440, 1080),
            "16:9": (1920, 1080),
        }

        if target_w and target_h:
            box_w, box_h = int(target_w), int(target_h)
        elif ratio_key in aspect_lookup:
            box_w, box_h = aspect_lookup[ratio_key]
        elif getattr(self, "media_width", 0) and getattr(self, "media_height", 0):
            box_w = int(self.media_width)
            box_h = int(self.media_height)
        else:
            box_w, box_h = (1920, 1080)

        tl_now = float(getattr(self, "nle_playhead_sec", 0.0))
        c_idx, cur_clip, src_now = self.nle_project.timeline_to_source(tl_now) if hasattr(self, "nle_project") else (0, None, tl_now)

        # 2. Extract or use cached high-res frame
        raw_frame = None
        try:
            raw_frame = extract_video_sample_frame(self.input_path, src_now, max_w=max(box_w, 1920))
        except Exception:
            pass
        if raw_frame is None:
            raw_frame = getattr(self, "_cached_player_frame", None)
        if raw_frame is None:
            raw_frame = Image.new("RGBA", (box_w, box_h), (10, 14, 20, 255))

        # 3. Apply color grading
        color_cfg = (
            self._get_effective_color_config(c_idx)
            if hasattr(self, "_get_effective_color_config")
            else self.video_branding_config.get("color_config", {})
        )
        color_on = isinstance(color_cfg, dict) and color_cfg.get("enabled", True) and not is_color_neutral(color_cfg)
        if color_on:
            raw_frame = apply_color_to_image(raw_frame, color_cfg)

        # 4. Transform / Crop / Fit to target aspect ratio
        xf = self._get_effective_video_transform(c_idx)
        fit_mode = self.video_branding_config.get("fit_mode", "crop")
        v1_enabled = self.nle_project.track_enabled.get("V1", True) if hasattr(self, "nle_project") else True

        if v1_enabled:
            comp_base = render_transformed_pil_frame(
                raw_frame,
                box_w,
                box_h,
                fit_mode=fit_mode,
                zoom=xf["zoom"],
                pan_x=xf["pan_x"],
                pan_y=xf["pan_y"],
                flip_h=xf["flip_h"],
                clamp_edges=xf["clamp_edges"],
                rotation=xf.get("rotation", 0.0),
            )
        else:
            comp_base = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 255))

        if comp_base.mode != "RGBA":
            comp_base = comp_base.convert("RGBA")

        is_ar = (self.language_var.get() == "العربية") if hasattr(self, "language_var") else True

        # 5. Track V2: Icons, Badges & Custom Images
        if hasattr(self, "nle_project") and self.nle_project.track_enabled.get("V2", True):
            for idx, m_item in enumerate(self.nle_project.media_items):
                if not self.nle_project.is_item_visible_at("V2", m_item, tl_now):
                    continue
                ov_im = render_media_overlay_pil(m_item, box_w, box_h, is_ar=is_ar)
                if ov_im is None:
                    continue
                op_mult, off_x, off_y, sc_mult, rot_deg = evaluate_item_animation(m_item, tl_now, box_w, box_h)
                if op_mult < 0.01:
                    continue
                if abs(sc_mult - 1.0) > 0.02:
                    nw = max(10, int(round(ov_im.width * sc_mult)))
                    nh = max(10, int(round(ov_im.height * sc_mult)))
                    ov_im = ov_im.resize((nw, nh), Image.Resampling.LANCZOS)
                if op_mult < 0.99 or abs(rot_deg) > 0.2:
                    ov_im = apply_opacity_and_rotation(ov_im, opacity=op_mult, rotation_deg=rot_deg)

                cx = int(round(box_w * float(m_item.get("x", 0.5)))) + off_x
                cy = int(round(box_h * float(m_item.get("y", 0.5)))) + off_y
                ix0 = cx - ov_im.width // 2
                iy0 = cy - ov_im.height // 2
                comp_base.alpha_composite(ov_im, (ix0, iy0))

        # 6. Track V3: Text+ Cards
        if hasattr(self, "nle_project") and self.nle_project.track_enabled.get("V3", True) and (not hasattr(self, "trim_title_var") or self.trim_title_var.get()):
            for idx, t_item in enumerate(self.nle_project.text_items):
                if not self.nle_project.is_item_visible_at("V3", t_item, tl_now):
                    continue
                raw_text = str(t_item.get("text", "")).strip() or ("نص تجريبي" if is_ar else "Sample Text")
                card_im = render_text_card_pil(
                    text=raw_text,
                    bg_color_key=t_item.get("bg_color", "transparent"),
                    text_color_key=t_item.get("text_color", "white"),
                    font_size=int(t_item.get("font_size", 38)),
                    font_name=t_item.get("font_name", "Cairo"),
                    video_w=box_w,
                    video_h=box_h,
                    opacity=float(t_item.get("opacity", 1.0)),
                    rotation=float(t_item.get("rotation", 0.0)),
                    line_spacing=float(t_item.get("line_spacing", 1.0)),
                    word_spacing=float(t_item.get("word_spacing", 0.0)),
                    align=str(t_item.get("align", "center")),
                    stroke_width=int(t_item.get("stroke_width", 0)),
                    stroke_color=str(t_item.get("stroke_color", "#000000")),
                    shadow_offset=int(t_item.get("shadow_offset", 0)),
                    shadow_color=str(t_item.get("shadow_color", "#000000")),
                )
                if card_im is None:
                    continue
                op_mult, off_x, off_y, sc_mult, rot_deg = evaluate_item_animation(t_item, tl_now, box_w, box_h)
                if op_mult < 0.01:
                    continue
                if abs(sc_mult - 1.0) > 0.02:
                    nw = max(10, int(round(card_im.width * sc_mult)))
                    nh = max(10, int(round(card_im.height * sc_mult)))
                    card_im = card_im.resize((nw, nh), Image.Resampling.LANCZOS)
                if op_mult < 0.99 or abs(rot_deg) > 0.2:
                    card_im = apply_opacity_and_rotation(card_im, opacity=op_mult, rotation_deg=rot_deg)

                cx = int(round(box_w * float(t_item.get("x", 0.5)))) + off_x
                cy = int(round(box_h * float(t_item.get("y", 0.12)))) + off_y
                tx0 = cx - card_im.width // 2
                ty0 = cy - card_im.height // 2
                comp_base.alpha_composite(card_im, (tx0, ty0))

        # 7. Track V4: Logo Watermarks
        if hasattr(self, "nle_project") and self.nle_project.track_enabled.get("V4", True) and (not hasattr(self, "trim_logo_var") or self.trim_logo_var.get()):
            for idx, l_item in enumerate(self.nle_project.logo_items):
                if not self.nle_project.is_item_visible_at("V4", l_item, tl_now):
                    continue
                logo_p = str(l_item.get("path", "")).strip()
                if not logo_p or not Path(logo_p).is_file():
                    continue
                l_scale = max(0.04, min(0.85, float(l_item.get("scale", 0.16))))
                lw = max(32, int(round(box_w * l_scale)))
                try:
                    with Image.open(logo_p) as lim:
                        ow, oh = lim.size
                        lh = max(14, int(round(lw * (oh / max(1, ow)))))
                        l_rgba = lim.convert("RGBA").resize((lw, lh), Image.Resampling.LANCZOS)
                    l_final = apply_opacity_and_rotation(
                        l_rgba,
                        opacity=float(l_item.get("opacity", 0.85)),
                        rotation_deg=float(l_item.get("rotation", 0.0)),
                    )
                    _op_m, off_x, off_y, _sc_m, _rot_m = evaluate_item_animation(l_item, tl_now, box_w, box_h)
                    if is_interactive:
                        _op_m = max(0.35, _op_m)
                    if _op_m < 0.01:
                        continue
                    if abs(_sc_m - 1.0) > 0.02:
                        nw = max(10, int(round(l_final.width * _sc_m)))
                        nh = max(10, int(round(l_final.height * _sc_m)))
                        l_final = l_final.resize((nw, nh), Image.Resampling.LANCZOS)
                    if _op_m < 0.99 or abs(_rot_m) > 0.2:
                        l_final = apply_opacity_and_rotation(l_final, opacity=_op_m, rotation_deg=_rot_m)

                    cx = int(round(box_w * float(l_item.get("x", 0.80)))) + off_x
                    cy = int(round(box_h * float(l_item.get("y", 0.04)))) + off_y
                    comp_base.alpha_composite(l_final, (cx, cy))
                except Exception:
                    pass

        return comp_base

