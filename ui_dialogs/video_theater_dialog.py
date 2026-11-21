"""
Video Theater Fullscreen Cinema Dialog
Provides an immersive edge-to-edge fullscreen cinema preview player displaying
all active video edits in real-time WYSIWYG fidelity (Color Grading, DaVinci Pan/Zoom/Transform,
Aspect Ratio framing, Text+ cards, Logo watermarks, Icons/Images, and Subtitles).
Features an interactive bottom scrubber, playback transport, auto-hiding controls,
and zero-lag keyboard/mouse controls.

Developer: ahmed elshazly | Elshazly.gsm@gmail.com
"""

import math
import time
from pathlib import Path
import tkinter as tk
from tkinter import ttk
from typing import Optional

from PIL import Image, ImageTk

from video_studio.aspect_ratios import (
    render_transformed_pil_frame,
)
from video_studio.color_grading import apply_color_to_image, is_color_neutral
from video_studio.branding import (
    render_text_card_pil,
    apply_opacity_and_rotation,
)
from video_studio.arabic_support import prepare_arabic_for_rendering
from video_studio.icons_library import render_media_overlay_pil


class VideoTheaterDialog(tk.Toplevel):
    """
    True Fullscreen Cinema Video Player Dialog.
    Displays 100% pure video across the entire display with floating, auto-hiding controls.
    """

    def __init__(self, parent):
        super().__init__(parent)
        self.app = parent
        self.is_ar = getattr(self.app, "language_var", tk.StringVar(value="English")).get() == "العربية"

        # Configure Fullscreen Window
        self.title("🎬 شاشة السينما الكاملة - معاينة المونتاج" if self.is_ar else "🎬 Cinema Fullscreen Preview")
        self.configure(bg="#000000")
        self.attributes("-fullscreen", True)

        self._is_scrubbing = False
        self._hide_timer = None
        self._last_mouse_move = time.monotonic()
        self._cached_photo = None
        self._overlay_photos = []
        self._box_coords = (0, 0, 0, 0)
        self._last_rendered_ts = -999.0

        # Build Floating Bottom Control Bar FIRST
        self._build_floating_controls()

        # Create Cinema Video Containers (Hardware VLC + Studio Canvas)
        self.video_surface = tk.Frame(self, bg="#000000")
        self.canvas = tk.Canvas(self, bg="#000000", highlightthickness=0, cursor="arrow")

        # Bind Key and Mouse Events
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _e: self.close())
        self.bind("<F11>", lambda _e: self.close())
        self.bind("<space>", lambda _e: self._toggle_play())
        self.bind("<Left>", lambda _e: self._seek_relative(-5))
        self.bind("<Right>", lambda _e: self._seek_relative(5))
        self.bind("<Home>", lambda _e: self._seek_to(0.0))
        self.bind("<End>", lambda _e: self._seek_to(self._total_duration()))
        self.bind("f", lambda _e: self.close())
        self.bind("F", lambda _e: self.close())

        def _on_theater_key(event):
            k = (event.keysym or "").lower()
            kc = getattr(event, "keycode", 0)
            is_ctrl = bool(event.state & 0x0004)
            if is_ctrl and (kc == 70 or k in ("f", "arabic_beh", "beh", "\u0628")):
                self.close()
                return "break"
            if not is_ctrl:
                if (kc == 65) or (k in ("a", "arabic_sheen", "sheen", "\u0634")):
                    if hasattr(self.app, "adjust_playback_speed_step"):
                        self.app.adjust_playback_speed_step(-1)
                    return "break"
                elif (kc == 83) or (k in ("s", "arabic_seen", "seen", "\u0633")):
                    self._toggle_play()
                    return "break"
                elif (kc == 68) or (k in ("d", "arabic_yeh", "yeh", "\u064a")):
                    if hasattr(self.app, "adjust_playback_speed_step"):
                        self.app.adjust_playback_speed_step(1)
                    return "break"

        self.bind("<KeyPress>", _on_theater_key)

        self.video_surface.bind("<Double-Button-1>", lambda _e: self.close())
        self.video_surface.bind("<Button-1>", lambda _e: self._toggle_play())
        self.video_surface.bind("<Motion>", self._on_user_activity)

        self.canvas.bind("<Double-Button-1>", lambda _e: self.close())
        self.canvas.bind("<Button-1>", lambda _e: self._toggle_play())
        self.canvas.bind("<Motion>", self._on_user_activity)
        self.bar.bind("<Motion>", self._on_user_activity)

        self.canvas.bind("<Configure>", self._on_canvas_configure)

        self._is_closing = False
        self._auto_hide_timer = None

        # Notify app
        self.app._theater_dialog = self
        self.app.video_expanded = True
        if hasattr(self.app, "expand_video_button"):
            self.app.expand_video_button.configure(text="✕ تصغير" if self.is_ar else "✕ Exit Full")

        # Initial View Setup (Hardware VLC or Studio Canvas)
        if getattr(self.app, "studio_live_preview_mode", False):
            self._show_theater_canvas()
        else:
            self._show_theater_vlc()

        self._schedule_auto_hide_check()

    def _show_theater_vlc(self):
        if hasattr(self, "canvas") and self.canvas.winfo_ismapped():
            self.canvas.pack_forget()
        if hasattr(self, "video_surface") and not self.video_surface.winfo_ismapped():
            self.video_surface.pack(side="top", fill="both", expand=True)
        if getattr(self.app, "media_player", None):
            try:
                self.update()
            except Exception:
                self.update_idletasks()
            hwnd = self.video_surface.winfo_id()
            import sys
            try:
                was_playing = self.app._is_playing()
                cur_ms = self.app.media_player.get_time()
                self.app.media_player.stop()
                if sys.platform.startswith("win"):
                    self.app.media_player.set_hwnd(hwnd)
                elif sys.platform == "darwin":
                    self.app.media_player.set_nsobject(hwnd)
                else:
                    self.app.media_player.set_xwindow(hwnd)
                self.app.apply_video_aspect_ratio()
                self.app.apply_video_color_adjustments()
                self.app.media_player.play()

                def _restore_theater_time():
                    try:
                        if cur_ms >= 0 and self.app.media_player:
                            self.app.media_player.set_time(cur_ms)
                        if not was_playing:
                            if self.app.media_player:
                                self.app.media_player.pause()
                        else:
                            if hasattr(self.app, "_schedule_playback_tick"):
                                self.app._schedule_playback_tick()
                    except Exception:
                        pass
                self.after(40, _restore_theater_time)
            except Exception:
                pass

        tl_sec = self._current_timeline_seconds()
        tot_dur = max(0.1, self._total_duration())
        self._draw_scrubber(tl_sec, tot_dur)
        self._update_timecode_text(tl_sec, tot_dur)
        self.btn_play.configure(text="⏸ S" if self.app._is_playing() else "▶ S")
        self.lbl_badges.configure(text=self._get_active_effects_badge_text())
        if hasattr(self, "btn_toggle_mode"):
            self.btn_toggle_mode.configure(text="🎨 المؤثرات والألوان" if self.is_ar else "🎨 Studio Effects")

    def _ensure_theater_overlay(self):
        ov = getattr(self, "_theater_overlay_window", None)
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

        canv.bind("<Button-1>", lambda _e: self._toggle_play())
        canv.bind("<Double-Button-1>", lambda _e: self.close())
        canv.bind("<Motion>", self._on_user_activity)
        canv.bind("<space>", lambda _e: self._toggle_play())

        self._theater_overlay_window = ov
        self._theater_overlay_canvas = canv
        self._theater_overlay_photos = []
        ov.withdraw()
        return ov

    def _sync_theater_overlay_geometry(self):
        ov = getattr(self, "_theater_overlay_window", None)
        if ov is None or not ov.winfo_exists():
            return
        if not hasattr(self, "video_surface") or not self.video_surface.winfo_ismapped():
            return
        try:
            x = self.video_surface.winfo_rootx()
            y = self.video_surface.winfo_rooty()
            w = self.video_surface.winfo_width()
            h = self.video_surface.winfo_height()
            if w > 20 and h > 20:
                cur_geo = getattr(self, "_last_theater_overlay_geo", None)
                new_geo = (w, h, x, y)
                if cur_geo != new_geo:
                    self._last_theater_overlay_geo = new_geo
                    ov.geometry(f"{w}x{h}+{x}+{y}")
        except Exception:
            pass

    def _show_theater_overlay(self):
        ov = self._ensure_theater_overlay()
        self._sync_theater_overlay_geometry()
        try:
            ov.deiconify()
            ov.lift()
        except Exception:
            pass

    def _hide_theater_overlay(self):
        ov = getattr(self, "_theater_overlay_window", None)
        if ov is not None and ov.winfo_exists():
            try:
                ov.withdraw()
            except Exception:
                pass

    def _render_theater_playback_overlays(self, tl_sec: float):
        if not self.app._is_playing() or not (hasattr(self, "video_surface") and self.video_surface.winfo_ismapped()):
            self._hide_theater_overlay()
            return

        has_items = False
        if hasattr(self.app, "nle_project"):
            if self.app.nle_project.media_items or self.app.nle_project.text_items or self.app.nle_project.logo_items:
                has_items = True
        if getattr(self.app, "trim_burn_subs_var", None) and self.app.trim_burn_subs_var.get():
            has_items = True

        if not has_items:
            self._hide_theater_overlay()
            return

        self._show_theater_overlay()
        if not hasattr(self, "_theater_overlay_canvas"):
            return

        cw = max(100, self.video_surface.winfo_width())
        ch = max(100, self.video_surface.winfo_height())

        ratio_key = getattr(self.app, "trim_aspect_var", tk.StringVar(value="original")).get()
        aspect_Lookup = {
            "9:16": 9.0 / 16.0,
            "1:1": 1.0,
            "4:5": 4.0 / 5.0,
            "4:3": 4.0 / 3.0,
            "16:9": 16.0 / 9.0,
        }
        src_aspect = float(self.app.media_width) / max(1.0, float(self.app.media_height)) if getattr(self.app, "media_width", 0) and getattr(self.app, "media_height", 0) else 16.0 / 9.0
        target_aspect = aspect_Lookup.get(ratio_key, src_aspect)

        box_h = ch
        box_w = max(24, int(round(box_h * target_aspect)))
        if box_w > cw:
            box_w = cw
            box_h = max(24, int(round(box_w / target_aspect)))

        vx0 = (cw - box_w) // 2
        vy0 = (ch - box_h) // 2
        vx1 = vx0 + box_w
        vy1 = vy0 + box_h

        self._theater_overlay_canvas.delete("all")
        if not hasattr(self, "_theater_overlay_photos"):
            self._theater_overlay_photos = []

        self._render_theater_overlays_to_canvas(
            canvas=self._theater_overlay_canvas,
            tl_sec=tl_sec,
            box_w=box_w,
            box_h=box_h,
            vx0=vx0,
            vy0=vy0,
            vx1=vx1,
            vy1=vy1,
            photo_list=self._theater_overlay_photos,
        )

    def _show_theater_canvas(self):
        self._hide_theater_overlay()
        if hasattr(self, "video_surface") and self.video_surface.winfo_ismapped():
            self.video_surface.pack_forget()
        if hasattr(self, "canvas") and not self.canvas.winfo_ismapped():
            self.canvas.pack(side="top", fill="both", expand=True)
        self.refresh_preview()
        if hasattr(self, "btn_toggle_mode"):
            self.btn_toggle_mode.configure(text="📺 المعاينة المباشرة" if self.is_ar else "📺 Direct Preview")

    # -------------------------------------------------------------------------
    # Floating Controls UI
    # -------------------------------------------------------------------------
    def _build_floating_controls(self):
        # Translucent/Dark floating pill bar
        self.bar = tk.Frame(
            self,
            bg="#0d1117",
            highlightbackground="#30363d",
            highlightthickness=1,
            padx=14,
            pady=8,
        )
        self.bar.pack(side="bottom", fill="x")

        # 1. Interactive Timeline Scrubber (Top Row)
        self.scrub_canvas = tk.Canvas(
            self.bar,
            bg="#161b22",
            height=12,
            highlightthickness=0,
            cursor="hand2",
        )
        self.scrub_canvas.pack(fill="x", pady=(0, 6))
        self.scrub_canvas.bind("<ButtonPress-1>", self._on_scrub_start)
        self.scrub_canvas.bind("<B1-Motion>", self._on_scrub_drag)
        self.scrub_canvas.bind("<ButtonRelease-1>", self._on_scrub_end)
        self.scrub_canvas.bind("<Motion>", self._on_scrub_hover)
        self.scrub_canvas.bind("<Leave>", self._on_scrub_leave)

        # 2. Control Buttons & Status Row
        btn_row = tk.Frame(self.bar, bg="#0d1117")
        btn_row.pack(fill="x", expand=True)

        # Transport Buttons (Speed Down A, Play/Pause S, Speed Up D, Rewind, Forward)
        self.btn_speed_down = tk.Button(
            btn_row,
            text="⏪ A",
            command=lambda: self.app.adjust_playback_speed_step(-1),
            bg="#21262d",
            fg="#c9d1d9",
            activebackground="#30363d",
            activeforeground="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=6,
            cursor="hand2",
        )
        self.btn_speed_down.pack(side="left", padx=(0, 4))

        self.btn_play = tk.Button(
            btn_row,
            text="⏸ S" if self.app._is_playing() else "▶ S",
            command=self._toggle_play,
            bg="#238636",
            fg="#ffffff",
            activebackground="#2ea043",
            activeforeground="#ffffff",
            font=("Segoe UI", 11, "bold"),
            relief="flat",
            width=4,
            cursor="hand2",
        )
        self.btn_play.pack(side="left", padx=(0, 4))

        self.btn_speed_up = tk.Button(
            btn_row,
            text="⏩ D",
            command=lambda: self.app.adjust_playback_speed_step(1),
            bg="#21262d",
            fg="#c9d1d9",
            activebackground="#30363d",
            activeforeground="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=6,
            cursor="hand2",
        )
        self.btn_speed_up.pack(side="left", padx=(0, 6))

        self.btn_rewind = tk.Button(
            btn_row,
            text="⏪ 5s",
            command=lambda: self._seek_relative(-5),
            bg="#21262d",
            fg="#c9d1d9",
            activebackground="#30363d",
            activeforeground="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=6,
            cursor="hand2",
        )
        self.btn_rewind.pack(side="left", padx=(0, 4))

        self.btn_forward = tk.Button(
            btn_row,
            text="⏩ 5s",
            command=lambda: self._seek_relative(5),
            bg="#21262d",
            fg="#c9d1d9",
            activebackground="#30363d",
            activeforeground="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=6,
            cursor="hand2",
        )
        self.btn_forward.pack(side="left", padx=(0, 8))

        # Timecode Label
        self.lbl_timecode = tk.Label(
            btn_row,
            text="00:00:00 / 00:00:00",
            bg="#0d1117",
            fg="#58a6ff",
            font=("Consolas", 11, "bold"),
        )
        self.lbl_timecode.pack(side="left", padx=(4, 12))

        # Active Effects Badge Row (Center)
        self.lbl_badges = tk.Label(
            btn_row,
            text=self._get_active_effects_badge_text(),
            bg="#0d1117",
            fg="#7ee787",
            font=("Segoe UI", 9, "bold"),
        )
        self.lbl_badges.pack(side="left", expand=True)

        # Right-side Buttons: Mute/Volume, Mode Toggle & Exit Fullscreen
        self.btn_exit = tk.Button(
            btn_row,
            text="✕ خروج (Esc)" if self.is_ar else "✕ Exit (Esc)",
            command=self.close,
            bg="#b62324",
            fg="#ffffff",
            activebackground="#cf222e",
            activeforeground="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=10,
            cursor="hand2",
        )
        self.btn_exit.pack(side="right", padx=(6, 0))

        mode_text = "🎨 المؤثرات والألوان" if not getattr(self.app, "studio_live_preview_mode", False) else "📺 المعاينة المباشرة"
        self.btn_toggle_mode = tk.Button(
            btn_row,
            text=mode_text,
            command=self._toggle_theater_mode,
            bg="#1f6feb",
            fg="#ffffff",
            activebackground="#388bfd",
            activeforeground="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=8,
            cursor="hand2",
        )
        self.btn_toggle_mode.pack(side="right", padx=(0, 6))

        vol_text = "🔊" if float(getattr(self.app, "volume_var", tk.StringVar(value="80")).get() or 80) > 0 else "🔇"
        self.btn_mute = tk.Button(
            btn_row,
            text=vol_text,
            command=self._toggle_mute,
            bg="#21262d",
            fg="#c9d1d9",
            activebackground="#30363d",
            font=("Segoe UI", 10),
            relief="flat",
            padx=6,
            cursor="hand2",
        )
        self.btn_mute.pack(side="right", padx=(0, 6))

    # -------------------------------------------------------------------------
    # Active Effects Badges
    # -------------------------------------------------------------------------
    def _get_active_effects_badge_text(self) -> str:
        parts = []
        is_ar = self.is_ar

        # Aspect Ratio
        ratio = getattr(self.app, "trim_aspect_var", tk.StringVar(value="original")).get()
        if ratio != "original":
            parts.append(f"📐 {ratio}")

        # Color Grading
        cfg = getattr(self.app, "video_branding_config", {}).get("color_config", {})
        if isinstance(cfg, dict) and cfg.get("enabled", True) and not is_color_neutral(cfg):
            parts.append("🎨 " + ("ألوان حية" if is_ar else "Color Grading"))

        # Logo
        if hasattr(self.app, "nle_project") and self.app.nle_project.logo_items:
            parts.append("🏷️ " + ("لوجو" if is_ar else "Logo"))
        elif getattr(self.app, "video_branding_config", {}).get("logo_enabled"):
            parts.append("🏷️ " + ("لوجو" if is_ar else "Logo"))

        # Text+ Cards
        if hasattr(self.app, "nle_project") and self.app.nle_project.text_items:
            parts.append("📝 " + ("نصوص" if is_ar else "Titles"))

        # Icons / Badges
        if hasattr(self.app, "nle_project") and self.app.nle_project.media_items:
            parts.append("🖼️ " + ("أيقونات" if is_ar else "Overlays"))

        # Subtitles
        if getattr(self.app, "trim_burn_subs_var", tk.BooleanVar(value=False)).get():
            parts.append("💬 " + ("ترجمة" if is_ar else "Subtitles"))

        # Clips
        if hasattr(self.app, "nle_project") and len(self.app.nle_project.clips) > 1:
            parts.append(f"✂️ {len(self.app.nle_project.clips)} " + ("مقاطع" if is_ar else "Clips"))

        if not parts:
            return "🎬 " + ("معاينة سينمائية مطابقة 100% للتصدير" if is_ar else "100% WYSIWYG Final Export Preview")
        return " | ".join(parts)

    # -------------------------------------------------------------------------
    # Auto-Hide Behavior
    # -------------------------------------------------------------------------
    def _on_user_activity(self, _event=None):
        self._last_mouse_move = time.monotonic()
        if hasattr(self, "bar") and not self.bar.winfo_ismapped():
            self.bar.pack(side="bottom", fill="x")
            self.configure(cursor="arrow")

    def _schedule_auto_hide_check(self):
        if getattr(self, "_is_closing", False):
            return
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        now = time.monotonic()
        try:
            if (
                self.app._is_playing()
                and not self._is_scrubbing
                and now - self._last_mouse_move >= 2.5
                and hasattr(self, "bar")
                and self.bar.winfo_ismapped()
            ):
                self.bar.pack_forget()
                self.configure(cursor="none")
        except Exception:
            pass
        if not getattr(self, "_is_closing", False):
            try:
                self._auto_hide_timer = self.after(300, self._schedule_auto_hide_check)
            except Exception:
                pass

    # -------------------------------------------------------------------------
    # Canvas Geometry & Drawing
    # -------------------------------------------------------------------------
    def _on_canvas_configure(self, _event=None):
        if not getattr(self, "_is_closing", False):
            self.refresh_preview()

    def _current_timeline_seconds(self) -> float:
        return float(getattr(self.app, "nle_playhead_sec", 0.0) or 0.0)

    def _total_duration(self) -> float:
        if hasattr(self.app, "_edited_total_duration"):
            tot = self.app._edited_total_duration()
            if tot and tot > 0:
                return float(tot)
        if getattr(self.app, "media_duration", 0) > 0:
            return float(self.app.media_duration)
        return 1.0

    def update_playback_transport(self, tl_sec: float, tot_dur: float):
        if getattr(self, "_is_closing", False):
            return
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        try:
            self._draw_scrubber(tl_sec, tot_dur)
            self._update_timecode_text(tl_sec, tot_dur)
            self.btn_play.configure(text="⏸ S" if self.app._is_playing() else "▶ S")
            self.lbl_badges.configure(text=self._get_active_effects_badge_text())
            if hasattr(self, "_render_theater_playback_overlays") and self.app._is_playing():
                self._render_theater_playback_overlays(tl_sec)
        except Exception:
            pass

    def refresh_preview(self):
        """Paints the current composite video frame onto the theater canvas."""
        if getattr(self, "_is_closing", False):
            return
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return

        cw = max(100, self.canvas.winfo_width())
        ch = max(100, self.canvas.winfo_height())
        tl_sec = self._current_timeline_seconds()
        tot_dur = max(0.1, self._total_duration())

        # Update Scrubber & Timecode
        self._draw_scrubber(tl_sec, tot_dur)
        self._update_timecode_text(tl_sec, tot_dur)
        self.btn_play.configure(text="⏸ S" if self.app._is_playing() else "▶ S")
        self.lbl_badges.configure(text=self._get_active_effects_badge_text())

        # If VLC is active in hardware mode, VLC renders directly to self.video_surface
        if not getattr(self.app, "studio_live_preview_mode", False):
            return

        # Fetch decoded source frame
        vpath = getattr(self.app, "input_path", None)
        if not vpath or not Path(vpath).is_file():
            self.canvas.delete("all")
            self.canvas.create_text(
                cw // 2, ch // 2,
                text="🎬 لا يوجد فيديو محمل حالياً" if self.is_ar else "🎬 No video loaded",
                fill="#6e7681", font=("Segoe UI", 16, "bold"),
            )
            return

        # Determine target aspect ratio
        ratio_key = getattr(self.app, "trim_aspect_var", tk.StringVar(value="original")).get()
        aspect_Lookup = {
            "9:16": 9.0 / 16.0,
            "1:1": 1.0,
            "4:5": 4.0 / 5.0,
            "4:3": 4.0 / 3.0,
            "16:9": 16.0 / 9.0,
        }

        # Source frame extraction (use cached frame during playback to prevent main thread stalls)
        c_idx, cur_clip, src_sec = (
            self.app.nle_project.timeline_to_source(tl_sec)
            if hasattr(self.app, "nle_project")
            else (0, None, tl_sec)
        )
        frame = getattr(self.app, "_cached_player_frame", None)
        if frame is None and hasattr(self.app, "_request_fast_preview_frame"):
            self.app._request_fast_preview_frame(src_sec)

        if frame is not None:
            src_aspect = frame.width / max(1, frame.height)
        elif getattr(self.app, "media_width", 0) and getattr(self.app, "media_height", 0):
            src_aspect = float(self.app.media_width) / max(1.0, float(self.app.media_height))
        else:
            src_aspect = 16.0 / 9.0

        target_aspect = aspect_Lookup.get(ratio_key, src_aspect)

        # Calculate bounding box (fill screen preserving aspect ratio)
        box_h = ch
        box_w = max(24, int(round(box_h * target_aspect)))
        if box_w > cw:
            box_w = cw
            box_h = max(24, int(round(box_w / target_aspect)))

        vx0 = (cw - box_w) // 2
        vy0 = (ch - box_h) // 2
        vx1 = vx0 + box_w
        vy1 = vy0 + box_h
        self._box_coords = (vx0, vy0, vx1, vy1)

        self.canvas.delete("all")
        self._overlay_photos.clear()

        # Cinema black background
        self.canvas.create_rectangle(0, 0, cw, ch, fill="#000000", outline="")

        in_gap = bool(hasattr(self.app, "nle_project") and self.app.nle_project.clips and cur_clip is None)
        if in_gap:
            self.canvas.create_rectangle(vx0, vy0, vx1, vy1, fill="#05070a", outline="")
            self.canvas.create_text(
                (vx0 + vx1) // 2, (vy0 + vy1) // 2,
                text="↔ فجوة صامتة" if self.is_ar else "↔ Timeline Gap",
                fill="#388bfd", font=("Segoe UI", 18, "bold"),
            )
            return

        if frame is None:
            self.canvas.create_rectangle(vx0, vy0, vx1, vy1, fill="#0a0e17", outline="")
            self.canvas.create_text(
                (vx0 + vx1) // 2, (vy0 + vy1) // 2,
                text="⏳ جاري تحميل الإطار بالدقة الكاملة..." if self.is_ar else "⏳ Loading full resolution frame...",
                fill="#8b949e", font=("Segoe UI", 14),
            )
            return

        # 1. Video Frame with Color Grading & Pan/Zoom/Transform
        fit_mode = self.app.video_branding_config.get("fit_mode", "crop")
        xf = self.app._get_effective_video_transform(c_idx) if hasattr(self.app, "_get_effective_video_transform") else {
            "zoom": 1.0, "pan_x": 0.0, "pan_y": 0.0, "flip_h": False, "clamp_edges": True
        }
        color_cfg = self.app.video_branding_config.get("color_config", {})
        color_on = bool(
            isinstance(color_cfg, dict)
            and color_cfg.get("enabled", True)
            and not is_color_neutral(color_cfg)
        )

        work_im = apply_color_to_image(frame, color_cfg) if color_on else frame
        comp_im = render_transformed_pil_frame(
            work_im,
            box_w,
            box_h,
            fit_mode=fit_mode,
            zoom=xf["zoom"],
            pan_x=xf["pan_x"],
            pan_y=xf["pan_y"],
            flip_h=xf["flip_h"],
            clamp_edges=xf["clamp_edges"],
        )

        self._cached_photo = ImageTk.PhotoImage(comp_im)
        self.canvas.create_image(vx0, vy0, anchor="nw", image=self._cached_photo)

        self._render_theater_overlays_to_canvas(
            canvas=self.canvas,
            tl_sec=tl_sec,
            box_w=box_w,
            box_h=box_h,
            vx0=vx0,
            vy0=vy0,
            vx1=vx1,
            vy1=vy1,
            photo_list=self._overlay_photos,
        )

    def _render_theater_overlays_to_canvas(self, canvas, tl_sec, box_w, box_h, vx0, vy0, vx1, vy1, photo_list):
        from ui_modules.studio_canvas import evaluate_item_animation
        # 2. Track V2: Icons & Custom Images
        if hasattr(self.app, "nle_project") and self.app.nle_project.track_enabled.get("V2", True):
            for idx, m_item in enumerate(self.app.nle_project.media_items):
                if not self.app.nle_project.is_item_visible_at("V2", m_item, tl_sec):
                    continue
                try:
                    ov_im = render_media_overlay_pil(m_item, box_w, box_h, is_ar=self.is_ar)
                    if ov_im is not None:
                        _op_m, off_x, off_y, _sc_m, _rot_m = evaluate_item_animation(m_item, tl_sec, box_w, box_h)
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
                        photo_list.append(photo)
                        cx = vx0 + int(round(box_w * float(m_item.get("x", 0.5)))) + off_x
                        cy = vy0 + int(round(box_h * float(m_item.get("y", 0.5)))) + off_y
                        iw, ih = anim_ov.size
                        canvas.create_image(cx - iw // 2, cy - ih // 2, anchor="nw", image=photo)
                except Exception:
                    pass

        # 3. Track V3: Text+ Cards & Titles
        if hasattr(self.app, "nle_project") and self.app.nle_project.track_enabled.get("V3", True):
            for idx, t_item in enumerate(self.app.nle_project.text_items):
                if not self.app.nle_project.is_item_visible_at("V3", t_item, tl_sec):
                    continue
                raw_text = str(t_item.get("text", "")).strip()
                if not raw_text:
                    continue
                try:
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
                        _op_m, off_x, off_y, _sc_m, _rot_m = evaluate_item_animation(t_item, tl_sec, box_w, box_h)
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
                        photo_list.append(photo)
                        cx = vx0 + int(round(box_w * float(t_item.get("x", 0.5)))) + off_x
                        cy = vy0 + int(round(box_h * float(t_item.get("y", 0.12)))) + off_y
                        tw, th = anim_card.size
                        canvas.create_image(cx - tw // 2, cy - th // 2, anchor="nw", image=photo)
                except Exception:
                    pass

        # 4. Track V4: Logo Watermarks
        if hasattr(self.app, "nle_project") and self.app.nle_project.track_enabled.get("V4", True):
            for idx, l_item in enumerate(self.app.nle_project.logo_items):
                if not self.app.nle_project.is_item_visible_at("V4", l_item, tl_sec):
                    continue
                logo_p = str(l_item.get("path", "")).strip()
                if not logo_p or not Path(logo_p).is_file():
                    continue
                try:
                    l_scale = max(0.04, min(0.85, float(l_item.get("scale", 0.16))))
                    lw = max(32, int(round(box_w * l_scale)))
                    with Image.open(logo_p) as lim:
                        ow, oh = lim.size
                        lh = max(18, int(round(lw * (oh / max(1, ow)))))
                        l_rgba = lim.convert("RGBA").resize((lw, lh), Image.Resampling.LANCZOS)
                    l_im_final = apply_opacity_and_rotation(
                        l_rgba,
                        opacity=float(l_item.get("opacity", 0.85)),
                        rotation_deg=float(l_item.get("rotation", 0.0)),
                    )
                    if l_im_final is not None:
                        photo = ImageTk.PhotoImage(l_im_final)
                        photo_list.append(photo)
                        fw, fh = l_im_final.size
                        anchor_mode = l_item.get("anchor", "nw")
                        lx_pct = float(l_item.get("x", 0.80))
                        ly_pct = float(l_item.get("y", 0.04))
                        if anchor_mode == "center":
                            lx0 = vx0 + int(round(box_w * lx_pct)) - fw // 2
                            ly0 = vy0 + int(round(box_h * ly_pct)) - fh // 2
                        else:
                            lx0 = vx0 + int(round(box_w * lx_pct))
                            ly0 = vy0 + int(round(box_h * ly_pct))
                        canvas.create_image(lx0, ly0, anchor="nw", image=photo)
                except Exception:
                    pass

        # 5. Live Burned Subtitles
        if getattr(self.app, "trim_burn_subs_var", tk.BooleanVar(value=False)).get() and hasattr(self.app, "_get_live_subtitle_at"):
            sub_txt = self.app._get_live_subtitle_at(tl_sec)
            if sub_txt:
                try:
                    sub_y = vy1 - max(28, int(box_h * 0.075))
                    sub_col_key = getattr(self.app, "subtitle_style", {}).get("text_color", "yellow")
                    col_hex = "#FFE600" if sub_col_key == "yellow" else "#FFFFFF"
                    shaped_sub = sub_txt
                    f_sz = max(14, min(28, box_w // 40))
                    stw = min(box_w - 24, max(80, len(shaped_sub) * (f_sz - 2) + 24))
                    canvas.create_rectangle(
                        (vx0 + vx1) // 2 - stw // 2, sub_y - f_sz - 4,
                        (vx0 + vx1) // 2 + stw // 2, sub_y + f_sz + 4,
                        fill="#0d1117", outline="#30363d", width=1,
                    )
                    canvas.create_text(
                        (vx0 + vx1) // 2, sub_y,
                        text=shaped_sub, fill=col_hex, font=("Segoe UI", f_sz, "bold"),
                    )
                except Exception:
                    pass

    # -------------------------------------------------------------------------
    # Scrubber Bar Drawing & Dragging
    # -------------------------------------------------------------------------
    def _draw_scrubber(self, cur_sec: float, tot_sec: float):
        w = max(10, self.scrub_canvas.winfo_width())
        h = max(6, self.scrub_canvas.winfo_height())
        self.scrub_canvas.delete("all")

        # Track background
        track_y = h // 2
        self.scrub_canvas.create_line(0, track_y, w, track_y, fill="#21262d", width=5)

        # Progress fill
        pct = max(0.0, min(1.0, cur_sec / max(0.1, tot_sec)))
        px = int(round(w * pct))
        if px > 0:
            self.scrub_canvas.create_line(0, track_y, px, track_y, fill="#238636", width=5)

        # Scrubber Head
        r = 6
        self.scrub_canvas.create_oval(px - r, track_y - r, px + r, track_y + r, fill="#58a6ff", outline="#ffffff", width=1.5)

    def _on_scrub_start(self, event):
        self._is_scrubbing = True
        self._on_user_activity()
        self._seek_from_mouse_x(event.x)

    def _on_scrub_drag(self, event):
        if self._is_scrubbing:
            self._on_user_activity()
            self._seek_from_mouse_x(event.x)

    def _on_scrub_end(self, event):
        if self._is_scrubbing:
            self._is_scrubbing = False
            self._on_user_activity()
            self._seek_from_mouse_x(event.x)

    def _on_scrub_hover(self, event):
        w = max(10, self.scrub_canvas.winfo_width())
        pct = max(0.0, min(1.0, event.x / float(w)))
        hover_sec = pct * self._total_duration()
        self.scrub_canvas.delete("hover_pip")
        self.scrub_canvas.create_oval(event.x - 3, 3, event.x + 3, 9, fill="#f0883e", outline="", tags="hover_pip")

    def _on_scrub_leave(self, _event=None):
        self.scrub_canvas.delete("hover_pip")

    def _seek_from_mouse_x(self, mx: int):
        w = max(10, self.scrub_canvas.winfo_width())
        pct = max(0.0, min(1.0, float(mx) / float(w)))
        target_s = pct * self._total_duration()
        self._seek_to(target_s)

    # -------------------------------------------------------------------------
    # Playback Controls & Timeline Sync
    # -------------------------------------------------------------------------
    def _toggle_play(self):
        self._on_user_activity()
        if hasattr(self.app, "toggle_play_pause"):
            self.app.toggle_play_pause()
        self.btn_play.configure(text="⏸ S" if self.app._is_playing() else "▶ S")
        self.refresh_preview()

    def _seek_relative(self, delta_s: float):
        self._on_user_activity()
        cur = self._current_timeline_seconds()
        self._seek_to(cur + delta_s)

    def _seek_to(self, target_sec: float):
        tot = self._total_duration()
        target_sec = max(0.0, min(tot, float(target_sec)))
        if hasattr(self.app, "seek_timeline_to"):
            self.app.seek_timeline_to(target_sec)
        else:
            self.app.nle_playhead_sec = target_sec
            if hasattr(self.app, "timeline_var"):
                self.app.timeline_var.set(target_sec)
            if hasattr(self.app, "davinci_timeline"):
                self.app.davinci_timeline.set_playhead(target_sec, auto_follow=True)
            if hasattr(self.app, "_request_fast_preview_frame"):
                c_idx, _c, src_s = (
                    self.app.nle_project.timeline_to_source(target_sec)
                    if hasattr(self.app, "nle_project")
                    else (0, None, target_sec)
                )
                self.app._request_fast_preview_frame(src_s, force=True)

        self.refresh_preview()

    def _toggle_mute(self):
        self._on_user_activity()
        cur_vol = float(getattr(self.app, "volume_var", tk.StringVar(value="80")).get() or 80)
        if cur_vol > 0:
            self._prev_vol = cur_vol
            self.app.volume_var.set("0")
            self.btn_mute.configure(text="🔇")
        else:
            prev = getattr(self, "_prev_vol", 80)
            self.app.volume_var.set(str(int(prev)))
            self.btn_mute.configure(text="🔊")
        if hasattr(self.app, "_apply_active_clip_playback_fx"):
            self.app._apply_active_clip_playback_fx()

    def _update_timecode_text(self, cur_s: float, tot_s: float):
        def _fmt(s):
            s = max(0.0, float(s))
            h = int(s // 3600)
            m = int((s % 3600) // 60)
            sec = int(s % 60)
            if h > 0:
                return f"{h:02d}:{m:02d}:{sec:02d}"
            return f"{m:02d}:{sec:02d}"

        self.lbl_timecode.configure(text=f"{_fmt(cur_s)} / {_fmt(tot_s)}")

    def _toggle_theater_mode(self):
        self._on_user_activity()
        is_studio = not getattr(self.app, "studio_live_preview_mode", False)
        self.app.studio_live_preview_mode = is_studio
        if is_studio:
            self._show_theater_canvas()
        else:
            self._show_theater_vlc()

    # -------------------------------------------------------------------------
    # Close & Return to Editor
    # -------------------------------------------------------------------------
    def close(self):
        """Exits fullscreen cleanly, safely, and restores main editor UI without hanging or crashing."""
        if getattr(self, "_is_closing", False):
            return
        self._is_closing = True
        self._hide_theater_overlay()

        # Cancel auto-hide timers
        if getattr(self, "_auto_hide_timer", None):
            try:
                self.after_cancel(self._auto_hide_timer)
            except Exception:
                pass
            self._auto_hide_timer = None

        # Detach dialog reference from app immediately
        if getattr(self.app, "_theater_dialog", None) is self:
            self.app._theater_dialog = None
        self.app.video_expanded = False

        is_ar = self.is_ar
        if hasattr(self.app, "expand_video_button"):
            try:
                self.app.expand_video_button.configure(text="⛶ تكبير" if is_ar else "⛶ Fullscreen")
            except Exception:
                pass

        # Unbind window events immediately so no further callbacks fire on this window
        for seq in ("<Escape>", "<F11>", "<space>", "<Left>", "<Right>", "<Home>", "<End>", "f", "F"):
            try:
                self.unbind(seq)
            except Exception:
                pass

        # Determine if VLC was directly rendering onto self.video_surface
        vlc_was_on_theater = (
            hasattr(self, "video_surface")
            and self.video_surface.winfo_exists()
            and self.video_surface.winfo_ismapped()
            and not getattr(self.app, "studio_live_preview_mode", False)
        )

        if vlc_was_on_theater and getattr(self.app, "media_player", None) and hasattr(self.app, "video_surface"):
            import sys
            try:
                was_playing = self.app._is_playing()
                cur_ms = self.app.media_player.get_time()
                # 1. Bring main VLC surface back FIRST before destroying theater window
                if hasattr(self.app, "_show_vlc_surface"):
                    self.app._show_vlc_surface()
                self.app.update_idletasks()

                main_hwnd = self.app.video_surface.winfo_id()
                if sys.platform.startswith("win"):
                    self.app.media_player.set_hwnd(main_hwnd)
                elif sys.platform == "darwin":
                    self.app.media_player.set_nsobject(main_hwnd)
                else:
                    self.app.media_player.set_xwindow(main_hwnd)

                if cur_ms >= 0:
                    self.app.media_player.set_time(cur_ms)
                if was_playing:
                    self.app.media_player.play()
            except Exception:
                pass
        else:
            # In Studio Canvas mode, VLC was never bound to theater HWND.
            # Just ensure main studio view is cleanly shown.
            try:
                if getattr(self.app, "studio_live_preview_mode", False):
                    if hasattr(self.app, "_show_studio_canvas"):
                        self.app._show_studio_canvas()
                else:
                    if hasattr(self.app, "_show_vlc_surface"):
                        self.app._show_vlc_surface()
            except Exception:
                pass

        # Safely destroy the toplevel window
        try:
            self.destroy()
        except Exception:
            pass

        # Reapply dark titlebar to main window
        if hasattr(self.app, "_reapply_dark_titlebar"):
            try:
                self.app._reapply_dark_titlebar()
            except Exception:
                pass

        if hasattr(self.app, "_sync_live_video_overlay"):
            try:
                self.app.after(50, self.app._sync_live_video_overlay)
            except Exception:
                pass
