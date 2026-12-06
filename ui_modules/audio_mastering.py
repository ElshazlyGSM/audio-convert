"""
Audio Mastering & Volume Booster Mixin
Handles audio analysis, peak normalization, gain adjustment, and batch volume mastering.
"""

import math
import sys
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox

import convert
from video_studio.media_backend import AudioMasteringPlayer, Media
from video_studio.tooltip import add_tooltip


class AudioMasteringMixin:
    """Provides volume boost, normalization, and audio mastering controls."""

    def _build_tab_volume(self, parent):
        parent.columnconfigure(0, weight=1)

        # Top Card: Audio Analysis
        analysis_box = ttk.LabelFrame(parent, padding=10)
        analysis_box.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        analysis_box.columnconfigure(0, weight=1)
        self.i18n_widgets["volume_analysis_group"] = analysis_box

        self.boost_stats_label = ttk.Label(
            analysis_box, textvariable=self.boost_stats_var, font=("Segoe UI", 10, "bold"), foreground="#0055aa"
        )
        self.boost_stats_label.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))

        btn_row = ttk.Frame(analysis_box)
        btn_row.grid(row=1, column=0, columnspan=2, sticky="w")

        self.detect_volume_button = ttk.Button(
            btn_row, text=self.text("detect_volume"), command=self.start_detect_volume, style="Player.TButton"
        )
        self.detect_volume_button.pack(side="left", padx=(0, 10))

        self.auto_peak_button = ttk.Button(
            btn_row, text=self.text("volume_normalize_peak"), command=self.start_auto_peak_boost, style="Player.TButton"
        )
        self.auto_peak_button.pack(side="left")

        self._build_mastering_preview(parent)

        boost_box = ttk.LabelFrame(parent, padding=12)
        boost_box.grid(row=2, column=0, sticky="nsew")
        boost_box.columnconfigure(1, weight=1)
        self.i18n_widgets["volume_group"] = boost_box

        # Gain Slider Row
        self.i18n_widgets["volume_gain_label"] = ttk.Label(boost_box, font=("Segoe UI", 10, "bold"))
        self.i18n_widgets["volume_gain_label"].grid(row=0, column=0, sticky="w", pady=(0, 10))

        self.boost_gain_scale = ttk.Scale(
            boost_box,
            from_=-12.0,
            to=30.0,
            variable=self.boost_gain_var,
            orient="horizontal",
            command=self._boost_gain_changed,
        )
        self.boost_gain_scale.grid(row=0, column=1, sticky="ew", padx=(10, 14), pady=(0, 10))

        self.boost_gain_display = ttk.Label(
            boost_box, textvariable=self.boost_gain_label_var, font=("Segoe UI", 11, "bold"), foreground="#cc3300", width=18
        )
        self.boost_gain_display.grid(row=0, column=2, sticky="w", pady=(0, 10))

        # Quick Presets Row
        preset_box = ttk.Frame(boost_box)
        preset_box.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(0, 10))

        presets_label = ttk.Label(preset_box, font=("Segoe UI", 9, "bold"))
        presets_label.pack(side="left", padx=(0, 10))
        self.i18n_widgets["volume_presets"] = presets_label
        self.preset_btn_1 = ttk.Button(
            preset_box, text=self.text("volume_preset_light"), command=lambda: self.set_boost_preset(3.0), style="Player.TButton"
        )
        self.preset_btn_1.pack(side="left", padx=(0, 6))

        self.preset_btn_2 = ttk.Button(
            preset_box, text=self.text("volume_preset_double"), command=lambda: self.set_boost_preset(6.0), style="Player.TButton"
        )
        self.preset_btn_2.pack(side="left", padx=(0, 6))

        self.preset_btn_3 = ttk.Button(
            preset_box, text=self.text("volume_preset_high"), command=lambda: self.set_boost_preset(10.0), style="Player.TButton"
        )
        self.preset_btn_3.pack(side="left", padx=(0, 6))

        self.preset_btn_4 = ttk.Button(
            preset_box, text=self.text("volume_preset_extreme"), command=lambda: self.set_boost_preset(15.0), style="Player.TButton"
        )
        self.preset_btn_4.pack(side="left")

        # Anti-Clipping Limiter Checkbox
        self.boost_anti_clip_check = ttk.Checkbutton(
            boost_box, text=self.text("volume_anti_clipping"), variable=self.boost_anti_clip_var
        )
        self.boost_anti_clip_check.grid(row=2, column=0, columnspan=3, sticky="w", pady=(0, 10))

        # Consolidated Audio Mastering Row: Output Format + Enhancement Filter + Fade In/Out
        fmt_row = ttk.Frame(boost_box)
        fmt_row.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(0, 14))
        fmt_row.columnconfigure(1, weight=1)
        fmt_row.columnconfigure(3, weight=1)

        self.i18n_widgets["boost_fmt_label"] = ttk.Label(fmt_row)
        self.i18n_widgets["boost_fmt_label"].grid(row=0, column=0, sticky="w", pady=(0, 6))
        self.boost_output_format_combo = ttk.Combobox(
            fmt_row,
            textvariable=self.boost_output_format_var,
            state="readonly",
            width=18,
            values=["auto", ".mp3", ".m4a", ".wav", ".flac"],
        )
        self.boost_output_format_combo.grid(row=0, column=1, sticky="ew", padx=(6, 16), pady=(0, 6))
        self._refresh_boost_format_options()

        self.i18n_widgets["boost_enhance_label"] = ttk.Label(fmt_row, text=self.text("enhance"))
        self.i18n_widgets["boost_enhance_label"].grid(row=0, column=2, sticky="w", pady=(0, 6))
        self.boost_enhancement_combo = ttk.Combobox(
            fmt_row,
            textvariable=self.enhancement_var,
            state="readonly",
            width=18,
        )
        self.boost_enhancement_combo.grid(row=0, column=3, sticky="ew", padx=(6, 0), pady=(0, 6))
        self.boost_enhancement_combo.bind("<<ComboboxSelected>>", lambda _event: self._remember_enhancement_key())

        fade_frame = ttk.Frame(fmt_row)
        fade_frame.grid(row=1, column=0, columnspan=4, sticky="w", pady=(2, 0))

        self.i18n_widgets["fade_in_label"] = ttk.Label(fade_frame, text=self.text("fade_in_label"))
        self.i18n_widgets["fade_in_label"].pack(side="left", padx=(0, 6))
        self.boost_fade_in_combo = ttk.Combobox(
            fade_frame,
            textvariable=self.boost_fade_in_var,
            values=["0.0", "0.5", "1.0", "2.0", "3.0"],
            width=6,
        )
        self.boost_fade_in_combo.pack(side="left", padx=(0, 20))

        self.i18n_widgets["fade_out_label"] = ttk.Label(fade_frame, text=self.text("fade_out_label"))
        self.i18n_widgets["fade_out_label"].pack(side="left", padx=(0, 6))
        self.boost_fade_out_combo = ttk.Combobox(
            fade_frame,
            textvariable=self.boost_fade_out_var,
            values=["0.0", "0.5", "1.0", "2.0", "3.0"],
            width=6,
        )
        self.boost_fade_out_combo.pack(side="left")

        # Action Button
        self.boost_button = ttk.Button(
            boost_box,
            command=self.start_boost_volume,
            style="Action.TButton",
        )
        self.boost_button.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(8, 0))

    def _build_mastering_preview(self, parent):
        self._mastering_player = None
        self._mastering_poll_job = None
        self._mastering_playing = False
        self._mastering_dragging = False
        self._mastering_at_end = False
        self._mastering_duration = 0.0
        self._mastering_position = tk.DoubleVar(value=0.0)
        self._mastering_original = tk.BooleanVar(value=False)
        self._mastering_time = tk.StringVar(value="00:00 / 00:00")
        self._mastering_level = tk.StringVar(value="— dBFS")
        self._mastering_clip_until = 0.0
        self._mastering_db = float("-inf")
        self._mastering_meter_render = None
        self._mastering_analysis_id = 0

        box = ttk.LabelFrame(parent, padding=10)
        box.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        box.columnconfigure(0, weight=1)
        self.i18n_widgets["mastering_preview"] = box

        transport = ttk.Frame(box)
        transport.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        transport.columnconfigure(0, weight=1)
        self._mastering_file = ttk.Combobox(transport, state="disabled", width=24)
        self._mastering_file.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self._mastering_file.bind("<<ComboboxSelected>>", self._mastering_file_changed)

        self._mastering_play = ttk.Button(transport, command=self._toggle_mastering_preview, style="PrimaryPlayer.TButton")
        self._mastering_play.grid(row=0, column=1, padx=(0, 6))
        self._mastering_stop = ttk.Button(transport, command=self._stop_mastering_preview, style="Player.TButton")
        self._mastering_stop.grid(row=0, column=2, padx=(0, 8))
        self.i18n_widgets["mastering_stop"] = self._mastering_stop
        self._mastering_seek_buttons = []
        for column, (label, width, command, ar, en) in enumerate((
            ("|◀", 3, lambda: self._seek_mastering_preview(0), "الانتقال للبداية (Home)", "Seek to Start (Home)"),
            ("-5s", 4, lambda: self._seek_mastering_relative(-5), "رجوع 5 ثوانٍ", "Seek 5s Backward"),
            ("+5s", 4, lambda: self._seek_mastering_relative(5), "تقديم 5 ثوانٍ", "Seek 5s Forward"),
            ("▶|", 3, lambda: self._seek_mastering_preview(self._mastering_duration), "الانتقال للنهاية (End)", "Seek to End (End)"),
        ), start=3):
            button = ttk.Button(transport, text=label, width=width, command=command, style="Player.TButton")
            button.grid(row=0, column=column, padx=(0, 2))
            add_tooltip(button, ar, en, app=self)
            self._mastering_seek_buttons.append(button)
        original = ttk.Checkbutton(transport, variable=self._mastering_original)
        original.grid(row=0, column=7, sticky="w", padx=(6, 0))
        self.i18n_widgets["mastering_original"] = original

        timeline = ttk.Frame(box)
        timeline.grid(row=1, column=0, sticky="ew", pady=(0, 7))
        timeline.columnconfigure(1, weight=1)
        self._mastering_timeline_label = ttk.Label(timeline)
        self._mastering_timeline_label.grid(row=0, column=0, sticky="w", padx=(0, 6))
        self._mastering_seek = ttk.Scale(
            timeline, from_=0, to=1, variable=self._mastering_position, command=self._seek_mastering_preview,
        )
        self._mastering_seek.grid(row=0, column=1, sticky="ew", padx=(0, 10))
        self._mastering_seek.bind("<ButtonPress-1>", self._mastering_scrub)
        self._mastering_seek.bind("<B1-Motion>", self._mastering_scrub)
        self._mastering_seek.bind("<ButtonRelease-1>", self._finish_mastering_scrub)
        self._mastering_seek.bind("<KeyPress>", self._handle_mastering_seek_key)
        ttk.Label(timeline, textvariable=self._mastering_time, width=19, anchor="e",
                  font=("Consolas", 9, "bold")).grid(row=0, column=2)

        meter_row = ttk.Frame(box)
        meter_row.grid(row=2, column=0, sticky="ew")
        meter_row.columnconfigure(1, weight=1)
        meter_label = ttk.Label(meter_row)
        meter_label.grid(row=0, column=0, padx=(0, 10), sticky="w")
        self.i18n_widgets["mastering_peak"] = meter_label
        self._mastering_meter = tk.Canvas(meter_row, height=34, width=160, highlightthickness=0)
        self._mastering_meter.grid(row=0, column=1, sticky="ew")
        self._mastering_meter.bind("<Configure>", lambda _event: self._draw_mastering_meter())
        readout = ttk.Frame(meter_row)
        readout.grid(row=0, column=2, sticky="e", padx=(8, 0))
        self._mastering_readout = ttk.Label(readout, textvariable=self._mastering_level, width=14, anchor="e")
        self._mastering_readout.pack()
        self._mastering_clip_label = ttk.Label(readout, foreground="#ef4358", width=14, anchor="e")
        self._mastering_clip_label.pack()
        self._refresh_mastering_files()

    def _refresh_mastering_language(self):
        for key in ("mastering_preview", "mastering_stop", "mastering_original", "mastering_peak", "volume_presets"):
            self.i18n_widgets[key].configure(text=self.text(key))
        self._mastering_timeline_label.configure(text=self.text("timeline"))
        if not self.media_files:
            self._mastering_file.set(self.text("mastering_select_file"))
        self._refresh_mastering_transport()
        self._draw_mastering_meter()

    def _mastering_target(self):
        index = self._mastering_file.current()
        return self.media_files[index] if 0 <= index < len(self.media_files) else None

    def _refresh_mastering_files(self):
        self._mastering_file.configure(
            values=[str(path.relative_to(self.input_path)) if self.input_path.is_dir() else path.name
                    for path in self.media_files],
            state="readonly" if len(self.media_files) > 1 else "disabled",
        )
        if self.media_files:
            self._mastering_file.current(0)
        else:
            self._mastering_file.set(self.text("mastering_select_file"))
        self._mastering_file_changed()

    def _mastering_file_changed(self, _event=None):
        self._mastering_duration = 0.0
        self._stop_mastering_preview()
        self._mastering_analysis_id += 1
        self.boost_stats_var.set(self.text("volume_idle"))
        target = self._mastering_target()
        if target is None:
            return

        def load_duration():
            try:
                duration = convert.get_media_duration(target)
            except (OSError, ValueError):
                return

            def apply_duration():
                if duration and self._mastering_target() == target and not self._mastering_duration:
                    self._mastering_duration = duration
                    self._show_mastering_position(self._mastering_position.get())
                    self._refresh_mastering_transport()

            self.run_on_main_thread(apply_duration)

        threading.Thread(target=load_duration, daemon=True).start()

    def _refresh_mastering_transport(self):
        self._mastering_play.configure(
            text=self.text("mastering_pause" if self._mastering_playing else "mastering_play"),
            state="normal" if self._mastering_target() is not None else "disabled",
        )
        self._mastering_stop.configure(state="normal" if self._mastering_player else "disabled")
        seek_state = "normal" if self._mastering_duration else "disabled"
        self._mastering_seek.configure(to=max(self._mastering_duration, 0.001), state=seek_state)
        for button in self._mastering_seek_buttons:
            button.configure(state=seek_state)

    def _toggle_mastering_preview(self):
        target = self._mastering_target()
        if target is None:
            return
        try:
            if self._mastering_player is None:
                self.stop_playback(reset_position=False)
                self._mastering_player = AudioMasteringPlayer()
                media = Media(target.resolve())
                media.audio_only = True
                media.start = 0.0 if self._mastering_at_end else self._mastering_position.get()
                self._mastering_at_end = False
                self._show_mastering_position(media.start)
                self._mastering_player.set_media(media)
                self._apply_mastering_preview_filters()
                self._mastering_player.play()
                self._mastering_playing = True
                self._poll_mastering_preview()
            else:
                if self._mastering_at_end:
                    self._seek_mastering_preview(0)
                    if self._mastering_player is None:
                        return
                self._mastering_playing = not self._mastering_playing
                self._mastering_player.set_pause(not self._mastering_playing)
            self._refresh_mastering_transport()
        except (OSError, RuntimeError) as exc:
            self._mastering_preview_error(exc)

    def _stop_mastering_preview(self):
        if self._mastering_poll_job is not None:
            self.after_cancel(self._mastering_poll_job)
            self._mastering_poll_job = None
        if self._mastering_player is not None:
            self._mastering_player.release()
            self._mastering_player = None
        self._mastering_playing = False
        self._mastering_dragging = False
        self._mastering_at_end = False
        self._show_mastering_position(0)
        self._mastering_db = float("-inf")
        self._mastering_clip_until = 0.0
        self._refresh_mastering_transport()
        self._draw_mastering_meter()

    def _mastering_preview_error(self, exc):
        self._stop_mastering_preview()
        self._append_log(f"\nAudio mastering preview: {exc}\n")
        messagebox.showerror(self.text("app_title"), self.text("mastering_preview_error"), parent=self)

    def _show_mastering_position(self, seconds):
        self._mastering_position.set(seconds)
        self._mastering_time.set(f"{self._format_time(seconds)} / {self._format_time(self._mastering_duration)}")

    def _mastering_scrub(self, event):
        if not self._mastering_duration:
            return "break"
        if not self._mastering_dragging:
            self._mastering_dragging = True
            self._mastering_seek.focus_set()
            if self._mastering_player and self._mastering_playing:
                try:
                    self._mastering_player.set_pause(True)
                except RuntimeError as exc:
                    self._mastering_preview_error(exc)
                    return "break"
        fraction = max(0, min(1, event.x / max(1, self._mastering_seek.winfo_width() - 1)))
        self._show_mastering_position(fraction * self._mastering_duration)
        return "break"

    def _finish_mastering_scrub(self, event):
        if self._mastering_dragging:
            self._mastering_scrub(event)
            self._mastering_dragging = False
            self._seek_mastering_preview(self._mastering_position.get())
        return "break"

    def _seek_mastering_relative(self, offset):
        self._seek_mastering_preview(self._mastering_position.get() + offset)

    def _handle_mastering_seek_key(self, event):
        key = event.keysym.lower()
        if key in ("left", "right"):
            step = 5 if event.state & 0x1 else 0.1 if event.state & 0x4 else 1
            self._seek_mastering_relative(-step if key == "left" else step)
        elif key in ("home", "end"):
            self._seek_mastering_preview(0 if key == "home" else self._mastering_duration)
        else:
            return None
        return "break"

    def _seek_mastering_preview(self, seconds):
        if not self._mastering_duration:
            return
        seconds = max(0, min(float(seconds), self._mastering_duration))
        self._mastering_at_end = seconds == self._mastering_duration
        self._show_mastering_position(seconds)
        player = self._mastering_player
        if player is None:
            return
        try:
            if self._mastering_at_end:
                player.set_pause(True)
                self._mastering_playing = False
                self._mastering_db = float("-inf")
                self._mastering_clip_until = 0.0
                self._refresh_mastering_transport()
            else:
                player.set_time(round(seconds * 1000))
                player.set_pause(not self._mastering_playing)
        except RuntimeError as exc:
            self._mastering_preview_error(exc)

    def _apply_mastering_preview_filters(self):
        settings = (0.0, False, "Off", 0.0, 0.0) if self._mastering_original.get() else self._mastering_settings()
        self._mastering_player.set_filters(convert.boost_audio_filters(*settings, self._mastering_duration))

    def _poll_mastering_preview(self):
        self._mastering_poll_job = None
        player = self._mastering_player
        try:
            snapshot = player.snapshot()
            if snapshot.error is not None or not player.has_audio():
                raise RuntimeError("No playable audio" if snapshot.error is None else snapshot.error)
            duration = player.get_length() / 1000.0
            if duration > 0 and duration != self._mastering_duration:
                self._mastering_duration = duration
                self._show_mastering_position(duration if self._mastering_at_end else self._mastering_position.get())
                self._refresh_mastering_transport()
            self._apply_mastering_preview_filters()
            if not self._mastering_dragging and not self._mastering_at_end:
                if snapshot.ended and not snapshot.seeking and self._mastering_duration:
                    self._seek_mastering_preview(self._mastering_duration)
                    if self._mastering_player is None:
                        return
                elif snapshot.ready:
                    self._show_mastering_position(max(0.0, min(snapshot.seconds, self._mastering_duration)))
            if snapshot.playing and not self._mastering_at_end:
                self._mastering_db = player.peak_db()
                if self._mastering_db >= 0:
                    self._mastering_clip_until = time.monotonic() + 1.5
            self._draw_mastering_meter()
        except RuntimeError as exc:
            self._mastering_preview_error(exc)
            return
        self._mastering_poll_job = self.after(35, self._poll_mastering_preview)

    def _draw_mastering_meter(self):
        canvas = self._mastering_meter
        width = max(1, canvas.winfo_width())
        db = self._mastering_db
        clipping = time.monotonic() < self._mastering_clip_until
        style = ttk.Style(self)
        background = style.lookup("TFrame", "background") or "#1e293b"
        foreground = style.lookup("TLabel", "foreground") or "#526075"
        count = 40
        lit_segments = int(max(0, min(db + 60, 60)) * count / 60) if math.isfinite(db) else 0
        render = (width, lit_segments, background, foreground)
        if render != self._mastering_meter_render:
            self._mastering_meter_render = render
            canvas.configure(background=background)
            canvas.delete("all")
            for index in range(count):
                threshold = -60 + 60 * (index + 1) / count
                color = "#23c77a" if threshold < -12 else "#efb444" if threshold < -3 else "#ff5466"
                x1, x2 = width * index / count, width * (index + 1) / count
                canvas.create_rectangle(x1, 2, max(x1, x2 - 2), 17, width=0,
                                        fill=color if index < lit_segments else "#394554")
            for value, anchor in ((-60, "w"), (-36, "center"), (-12, "center"), (0, "e")):
                canvas.create_text(width * (value + 60) / 60, 26, text=str(value), anchor=anchor,
                                   font=("Consolas", 8), fill=foreground)
        label = f"{db:+.1f} dBFS" if math.isfinite(db) else "— dBFS"
        color = "#ef4358" if db >= -3 else foreground
        if self._mastering_level.get() != label:
            self._mastering_level.set(label)
        if self._mastering_readout.cget("foreground") != color:
            self._mastering_readout.configure(foreground=color)
        warning = self.text("mastering_clipping") if clipping else ""
        if self._mastering_clip_label.cget("text") != warning:
            self._mastering_clip_label.configure(text=warning)

    def _mastering_settings(self):
        def fade_seconds(variable):
            try:
                value = float(variable.get())
            except ValueError:
                return 0.0
            return round(max(0.0, value), 2) if math.isfinite(value) else 0.0

        return (
            round(self.boost_gain_var.get(), 1), self.boost_anti_clip_var.get(),
            self.selected_enhancement(), fade_seconds(self.boost_fade_in_var),
            fade_seconds(self.boost_fade_out_var),
        )

    def _boost_gain_changed(self, _val=None):
        db = round(self.boost_gain_var.get(), 1)
        ratio = 10.0 ** (db / 20.0)
        pct = int(ratio * 100)
        sign = "+" if db > 0 else ""
        self.boost_gain_label_var.set(f"{sign}{db:.1f} dB ({pct}%)")
        self._apply_active_clip_playback_fx()

    def set_boost_preset(self, db_val):
        self.boost_gain_var.set(db_val)
        self._boost_gain_changed()

    def start_detect_volume(self):
        self._analyze_mastering_source(apply_gain=False)

    def start_auto_peak_boost(self):
        self._analyze_mastering_source(apply_gain=True)

    def _analyze_mastering_source(self, *, apply_gain):
        target_file = self._mastering_target()
        if target_file is None:
            messagebox.showwarning(self.text("app_title"), self.text("choose_single_trim"))
            return
        self._mastering_analysis_id += 1
        request_id = self._mastering_analysis_id
        self.boost_stats_var.set(self.text("detecting_volume"))

        def finish(stats):
            if request_id != self._mastering_analysis_id:
                return
            if not stats:
                self.boost_stats_var.set(self.text("error_check_log"))
                return
            peak = stats["max_volume"]
            suggested = round(max(0.0, min(30.0, -peak - 0.5)), 1)
            self.boost_stats_var.set(
                self.text("volume_current_level", mean=stats["mean_volume"], max=peak)
                + " | " + self.text("volume_suggested", gain=suggested)
            )
            if apply_gain:
                self._mastering_original.set(False)
                self.set_boost_preset(suggested)

        def worker():
            try:
                stats = convert.detect_audio_volume(target_file, sample_seconds=0)
            except (OSError, ValueError):
                stats = None
            try:
                self.after(0, finish, stats)
            except (RuntimeError, tk.TclError):
                pass

        threading.Thread(target=worker, daemon=True).start()

    def start_boost_volume(self):
        if self.worker and self.worker.is_alive():
            return
        if not self.input_path or not self.media_files:
            messagebox.showwarning(self.text("app_title"), self.text("no_media"))
            return

        gain_db, anti_clip, enhancement, fade_in, fade_out = self._mastering_settings()

        out_fmt = self.boost_output_format_var.get()
        if out_fmt.startswith("auto") or out_fmt.startswith("Same") or out_fmt.startswith("نفس"):
            out_fmt = None
        else:
            out_fmt = out_fmt.split(" ", 1)[0]

        self._clear_log()
        self._begin_operation("boost", self.boost_button)
        self._append_log(self.text("boosting_volume") + f" (Gain: {gain_db} dB, Enhance: {enhancement})\n")
        self.status_var.set(self.text("boosting_volume"))
        self._set_busy(True)
        self.progress.configure(mode="determinate", maximum=max(len(self.media_files), 1) * 100, value=0)

        def worker():
            old_stdout = sys.stdout
            old_stderr = sys.stderr
            try:
                def prog_cb(curr, tot, path, pct=100, msg=""):
                    fname = path.name if hasattr(path, "name") else str(path)
                    self.messages.put(("progress", curr, tot, fname, pct))

                results = convert.batch_boost_volume(
                    self.media_files,
                    output_dir=self.output_dir,
                    gain_db=gain_db,
                    anti_clipping=anti_clip,
                    output_ext=out_fmt,
                    enhancement=enhancement,
                    fade_in_sec=fade_in,
                    fade_out_sec=fade_out,
                    progress_callback=prog_cb,
                    cancel_callback=self._operation_canceled,
                )
                if results:
                    self._last_exported_file = Path(results[0])
                    self._last_exported_dir = self.output_dir
                    self._last_batch_count = len(results)
                self.messages.put(f"\nMastering & Boost completed! Saved {len(results)} files in {self.output_dir}\n")
                self.messages.put("\n__DONE__")
            except Exception as exc:
                self.messages.put(f"\nError boosting volume: {exc}\n")
                self.messages.put("\n__FAILED__")
            finally:
                sys.stdout = old_stdout
                sys.stderr = old_stderr

        self.worker = threading.Thread(target=worker, daemon=True)
        self.worker.start()

    def _refresh_boost_format_options(self):
        is_ar = self.language_var.get() == "العربية"
        auto_label = "نفس الصيغة الأصلية" if is_ar else "Same as input (Auto)"
        self.boost_output_format_combo.configure(
            values=[auto_label, ".mp3 - MP3", ".m4a - AAC / M4A", ".wav - WAV", ".flac - FLAC"]
        )
        cur = self.boost_output_format_var.get()
        if not cur or cur.startswith("auto") or cur.startswith("Same") or cur.startswith("نفس"):
            self.boost_output_format_var.set(auto_label)
