"""
DaVinci Resolve-Style Multi-Track NLE Timeline Widget
Provides 5 interactive tracks (V4 Logo, V3 Text+, V2 Icons/Images, V1 Video Clips, A1 Green Audio Waveform),
O(1) Zero-Lag Playhead Scrubbing/Playback, Extreme Frame/Syllable Zoom (up to 300 px/sec),
Free Clip Separation with Gaps, Live Silence Splitting, Per-Track [+] Element Creation,
Razor/Blade Split Tool, Ripple/Lift Delete, Edge Trimming, Magnetic Snapping, and Undo/Redo.
Developer: ahmed elshazly | Elshazly.gsm@gmail.com
"""

import copy
import math
import sys
import threading
from pathlib import Path
import tkinter as tk
from tkinter import ttk
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from video_studio.arabic_support import prepare_arabic_for_rendering
from video_studio.color_grading import is_color_neutral
from video_studio.icons_library import ICON_PRESETS
from video_studio.timeline_engine import extract_audio_waveform_peaks
from video_studio.transitions import DEFAULT_TRANSITIONS_CONFIG, get_transition_info
from video_studio.tooltip import add_tooltip


class _CanvasTooltipHelper:
    """Floating tooltip for canvas items based on hover coordinates with debounce."""

    def __init__(self, canvas: tk.Canvas, is_ar_fn: Callable[[], bool]):
        self.canvas = canvas
        self.is_ar_fn = is_ar_fn
        self._tip_window: Optional[tk.Toplevel] = None
        self._after_id: Optional[str] = None
        self._current_text: str = ""
        self._last_x: int = 0
        self._last_y: int = 0

    def show(self, text_ar: str, text_en: str, root_x: int, root_y: int):
        txt = text_ar if self.is_ar_fn() else (text_en or text_ar)
        if not txt:
            self.hide()
            return
        if txt == self._current_text and self._tip_window and self._tip_window.winfo_exists():
            return
        self._cancel()
        self._current_text = txt
        self._last_x = root_x
        self._last_y = root_y
        self._after_id = self.canvas.after(350, self._render_tip)

    def _cancel(self):
        if self._after_id:
            try:
                self.canvas.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None

    def _render_tip(self):
        self._after_id = None
        if not self.canvas.winfo_exists() or not self._current_text:
            return
        if self._tip_window:
            try:
                self._tip_window.destroy()
            except Exception:
                pass
            self._tip_window = None

        self._tip_window = tw = tk.Toplevel(self.canvas)
        tw.wm_overrideredirect(True)
        try:
            tw.attributes("-topmost", True)
        except Exception:
            pass

        card = tk.Frame(tw, bg="#388bfd", bd=1, relief="solid")
        card.pack(fill="both", expand=True)

        inner = tk.Frame(card, bg="#161b22", padx=8, pady=4)
        inner.pack(fill="both", expand=True)

        lbl = tk.Label(
            inner,
            text=self._current_text,
            bg="#161b22",
            fg="#f0f6fc",
            font=("Segoe UI", 9),
            justify="center",
            wraplength=340,
        )
        lbl.pack()

        tw.update_idletasks()
        req_w = tw.winfo_reqwidth()
        req_h = tw.winfo_reqheight()
        sw = self.canvas.winfo_screenwidth()
        sh = self.canvas.winfo_screenheight()

        x = self._last_x + 12
        y = self._last_y + 18
        if x + req_w > sw - 12:
            x = max(10, sw - req_w - 12)
        if y + req_h > sh - 36:
            y = max(10, self._last_y - req_h - 10)

        tw.wm_geometry(f"+{int(x)}+{int(y)}")

    def hide(self):
        self._cancel()
        self._current_text = ""
        if self._tip_window:
            try:
                self._tip_window.destroy()
            except Exception:
                pass
            self._tip_window = None


class DaVinciTimelinePanel(ttk.Frame):
    HEADER_W = 144
    RULER_H = 24
    DEFAULT_TRACK_SPECS = [
        ("V4", 30, "#1b4d6e", "#266b99", "🛡️ اللوجو", "🛡️ Logo", "+", "logo"),
        ("V3", 30, "#8f7549", "#ad8f5b", "📝 النصوص", "📝 Text+", "+", "text"),
        ("V2", 30, "#55359e", "#6d46c7", "⭐ أيقونات/صور", "⭐ Icons/Img", "+", "media"),
        ("V1", 40, "#27476e", "#356094", "🎬 الفيديو V1", "🎬 Video V1", "✂", "video"),
        ("A1", 42, "#1b5933", "#257845", "🔊 الصوت A1", "🔊 Audio A1", "⚡", "audio"),
        ("A2", 36, "#134e5e", "#1b6d85", "🎵 مسار صوت A2", "🎵 Audio Track A2", "+", "audio_item"),
    ]
    TRACK_SPECS = DEFAULT_TRACK_SPECS  # Backward-compatibility alias

    def __init__(
        self,
        parent,
        nle_state,
        is_ar_fn: Callable[[], bool],
        on_scrub: Callable[[float, bool], None],
        on_select: Callable[[Optional[Tuple[str, int]]], None],
        on_modified: Callable[[], None],
        on_add_element: Callable[[str, Optional[float]], None],
        on_split_silences: Optional[Callable[..., None]] = None,
        on_export_clip: Optional[Callable[[int], None]] = None,
        on_export_all_clips: Optional[Callable[[], None]] = None,
    ):
        super().__init__(parent)
        self.nle = nle_state
        self.is_ar_fn = is_ar_fn
        self.on_scrub = on_scrub                  # (tl_sec, is_final_release)
        self.on_select = on_select                # (("clip"|"V2"|"V3"|"V4", idx) or None)
        self.on_modified = on_modified
        self.on_add_element = on_add_element      # ("text"|"icon"|"image"|"logo", at_tl_sec)
        self.on_split_silences = on_split_silences  # (remove_silences: bool) -> None
        self.on_export_clip = on_export_clip      # (clip_idx: int) -> None
        self.on_export_all_clips = on_export_all_clips  # () -> None

        self.playhead_sec: float = 0.0
        self.tool_mode: str = "select"            # "select" or "blade"
        self.linked_selection: bool = True       # When True: V1 video and A1 audio are linked together; when False: independent
        self.zoom_factor: float = 1.0             # 1.0 = fit full timeline, up to _max_zoom() (~300 px/sec)
        self.scroll_px: float = 0.0

        # Dynamic Tracks & Height Scaling
        self.track_specs: List[List[Any]] = [list(t) for t in self.DEFAULT_TRACK_SPECS]
        self.track_height_scale: float = 1.0     # 0.55 = compact, 1.0 = normal, up to 1.8
        self.is_compact_tracks: bool = False

        # Multi-Item Selection & Geometry
        self.selected_items: set = set()          # set of (kind, idx) e.g. ("clip", 0), ("V3", 1)
        self.selected_ref: Optional[Tuple[str, int]] = None
        self.selected_clip_indices: set = set()
        self._selected_ruler_kf = None            # (kt, k_kind, k_cidx, k_lt, k_chs) or None
        self.waveform_peaks: Optional[List[float]] = None
        self.waveform_duration: float = 0.0
        self._audio_waveform_cache: Dict[str, Tuple[Optional[List[float]], float]] = {}
        self._audio_waveform_loading: set = set()
        self.silence_intervals: Optional[List[Dict[str, Any]]] = None

        # Fast O(1) canvas item IDs & cached geometry for zero-lag playback/hover
        self._playhead_line_id: Optional[int] = None
        self._playhead_cap_id: Optional[int] = None
        self._tc_text_id: Optional[int] = None
        self._blade_line_id: Optional[int] = None
        self._blade_box_id: Optional[int] = None
        self._blade_txt_id: Optional[int] = None
        self._cached_metrics: Optional[Tuple[float, float, float, int, int]] = None
        self._syncing_zoom_slider: bool = False

        # Drag / hover / rubber-band marquee state
        self._drag_action: Optional[str] = None
        self._drag_target: Optional[Tuple[str, int]] = None
        self._drag_start_x: int = 0
        self._drag_orig_s: float = 0.0
        self._drag_orig_e: float = 0.0
        self._drag_orig_tl_s: float = 0.0
        self._drag_ref_tot_dur: float = 10.0
        self._drag_ref_tot_px: float = 600.0
        self._drag_moved: bool = False
        self._undo_pushed_for_drag: bool = False
        self._marquee_start_x: int = 0
        self._marquee_start_y: int = 0
        self._drag_multi_origins: Dict[Tuple[str, int], Any] = {}
        self._hover_blade_sec: Optional[float] = None
        self._snap_guide_sec: Optional[float] = None
        self._snap_guide_line_id: Optional[int] = None
        self.snap_enabled: bool = True
        self._item_hit_boxes: List[Tuple[str, int, float, float, float, float]] = []
        self._anim_hit_boxes: List[Tuple[str, str, int, float, float, float, float, float, float]] = []
        self._drag_anim_orig_dur: float = 0.5
        self._gap_hit_boxes: List[Tuple[float, float, float, float]] = []
        self._cut_hit_boxes: List[Tuple[int, float, float, float, float, bool, str, float]] = []
        self._trans_guide_ids: List[int] = []
        self._clipboard_items: List[Dict[str, Any]] = []
        self._clipboard_base_start: float = 0.0

        # Vertical Track Scrolling State
        self.v_scroll_px: float = 0.0
        self.v_scroll: Optional[ttk.Scrollbar] = None
        self._expanded_saved_h: Optional[int] = None
        self._bar_separators: List[tk.Frame] = []

        self.is_dark: bool = True
        try:
            top = parent.winfo_toplevel()
            if hasattr(top, "theme_var"):
                self.is_dark = (top.theme_var.get() == "dark")
        except Exception:
            pass

        self._build_ui()
        self.apply_theme(self.is_dark)

    def _is_ar(self) -> bool:
        try:
            return bool(self.is_ar_fn())
        except Exception:
            return True

    def _get_track_height(self, tspec) -> int:
        base_h = tspec[1]
        scale = getattr(self, "track_height_scale", 1.0)
        return max(18, int(round(base_h * scale)))

    @property
    def total_tracks_height(self) -> int:
        return sum(self._get_track_height(t) for t in self.track_specs)

    @property
    def total_canvas_height(self) -> int:
        return self.RULER_H + self.total_tracks_height + 2

    def _track_y_bounds(self, track_key: str) -> Tuple[int, int]:
        y = self.RULER_H - int(getattr(self, "v_scroll_px", 0.0))
        for tspec in self.track_specs:
            th = self._get_track_height(tspec)
            if tspec[0] == track_key:
                return y, y + th
            y += th
        return y, y + 32

    def _y_to_track(self, y: float) -> Optional[str]:
        if y < self.RULER_H:
            return "RULER"
        cur_y = self.RULER_H - int(getattr(self, "v_scroll_px", 0.0))
        for tspec in self.track_specs:
            th = self._get_track_height(tspec)
            if cur_y <= y < cur_y + th:
                return tspec[0]
            cur_y += th
        return None

    def _build_ui(self):
        self.columnconfigure(0, weight=1)
        self.columnconfigure(1, weight=0)
        self.rowconfigure(1, weight=1)

        # ---------------- Row 0: DaVinci Resolve Edit Toolbar ----------------
        bar = tk.Frame(self, bg="#161920", padx=5, pady=3, highlightthickness=1, highlightbackground="#2b313d")
        bar.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.bar = bar

        self.btn_tool_select = tk.Button(
            bar,
            command=lambda: self.set_tool_mode("select"),
            relief="flat",
            bd=0,
            padx=7,
            pady=2,
            font=("Segoe UI", 8, "bold"),
            cursor="hand2",
        )
        self.btn_tool_select.pack(side="left", padx=(0, 2))

        self.btn_tool_blade = tk.Button(
            bar,
            command=lambda: self.set_tool_mode("blade"),
            relief="flat",
            bd=0,
            padx=7,
            pady=2,
            font=("Segoe UI", 8, "bold"),
            cursor="hand2",
        )
        self.btn_tool_blade.pack(side="left", padx=(0, 2))

        self.btn_link_toggle = tk.Button(
            bar,
            command=self.toggle_linked_selection,
            relief="flat",
            bd=0,
            padx=7,
            pady=2,
            font=("Segoe UI", 8, "bold"),
            cursor="hand2",
        )
        self.btn_link_toggle.pack(side="left", padx=(0, 2))
        self._update_link_button()

        self.btn_magnet = tk.Button(
            bar,
            command=self.toggle_snapping,
            relief="flat",
            bd=0,
            padx=7,
            pady=2,
            font=("Segoe UI", 8, "bold"),
            cursor="hand2",
        )
        self.btn_magnet.pack(side="left", padx=(0, 4))
        self._update_magnet_button()

        s1 = tk.Frame(bar, bg="#30363d", width=1, height=18)
        s1.pack(side="left", padx=3)
        self._bar_separators.append(s1)

        self.btn_split_now = self._mk_bar_btn(bar, self.split_at_playhead, fg="#ffd700")
        self.btn_delete_sel = self._mk_bar_btn(bar, self.delete_selected, fg="#ff7b72")
        self.btn_dup_sel = self._mk_bar_btn(bar, self.duplicate_selected)
        self.btn_copy = self._mk_bar_btn(bar, self.copy_selected, bg="#1a2d3b", fg="#79c0ff")
        self.btn_paste = self._mk_bar_btn(bar, self.paste_at_playhead, bg="#1b382b", fg="#7ee787")
        self.btn_close_gaps = self._mk_bar_btn(bar, self.close_all_gaps_action, bg="#1d2f42", fg="#79c0ff")
        self.btn_split_silence = self._mk_bar_btn(bar, self._show_silence_split_menu, bg="#1d3829", fg="#56d364")
        self.btn_merge_all = self._mk_bar_btn(bar, self._merge_all_clips_action, bg="#2a243a", fg="#d2a8ff")
        self.btn_undo = self._mk_bar_btn(bar, self.do_undo, bg="#1a2736", fg="#79c0ff")
        self.btn_redo = self._mk_bar_btn(bar, self.do_redo, bg="#1a2736", fg="#79c0ff")
        self.btn_shortcuts = self._mk_bar_btn(bar, self.open_shortcuts_guide, bg="#212638", fg="#a5d6ff")

        s1 = tk.Frame(bar, bg="#30363d", width=1, height=18)
        s1.pack(side="left", padx=3)
        self._bar_separators.append(s1)

        # Dynamic Tracks & Vertical Scale
        self.btn_add_track = self._mk_bar_btn(bar, self._show_add_track_menu, bg="#1d3042", fg="#79c0ff")
        self.btn_compact_tracks = self._mk_bar_btn(bar, self.toggle_compact_tracks, bg="#232834", fg="#c9d1d9")
        self.btn_preset_2tracks = self._mk_bar_btn(bar, self.toggle_two_tracks_view, bg="#202a3a", fg="#79c0ff")
        self.btn_th_minus = self._mk_small_zoom_btn(bar, "↕️-", lambda: self.step_track_height(-0.15))
        self.btn_th_minus.pack(side="left", padx=1)
        self.btn_th_plus = self._mk_small_zoom_btn(bar, "↕️+", lambda: self.step_track_height(0.15))
        self.btn_th_plus.pack(side="left", padx=1)
        self.lbl_track_h = tk.Label(bar, text="↕️ 100%", bg="#161920", fg="#8b949e", font=("Consolas", 8))
        self.lbl_track_h.pack(side="left", padx=(1, 3))

        self.ripple_var = tk.BooleanVar(value=True)
        self.chk_ripple = tk.Checkbutton(
            bar,
            variable=self.ripple_var,
            command=self._on_ripple_toggle,
            bg="#161920",
            fg="#c9d1d9",
            selectcolor="#1f6feb",
            activebackground="#161920",
            activeforeground="#ffffff",
            font=("Segoe UI", 8),
            cursor="hand2",
            takefocus=0,
        )
        self.chk_ripple.pack(side="left", padx=(3, 4))

        s1 = tk.Frame(bar, bg="#30363d", width=1, height=18)
        s1.pack(side="left", padx=3)
        self._bar_separators.append(s1)

        # Quick Insert Buttons at Playhead
        self.btn_add_txt = self._mk_bar_btn(bar, lambda: self.on_add_element("text", self.playhead_sec), bg="#3b3222", fg="#f8e3a1")
        self.btn_add_ico = self._mk_bar_btn(bar, lambda: self.on_add_element("icon", self.playhead_sec), bg="#2d224c", fg="#d2a8ff")
        self.btn_add_img = self._mk_bar_btn(bar, lambda: self.on_add_element("image", self.playhead_sec), bg="#22354c", fg="#79c0ff")
        self.btn_add_lgo = self._mk_bar_btn(bar, lambda: self.on_add_element("logo", self.playhead_sec), bg="#1d3b3a", fg="#56d364")
        self.btn_add_aud = self._mk_bar_btn(bar, lambda: self.add_audio_file_dialog(self.playhead_sec), bg="#134e5e", fg="#7ee787")
        self.btn_add_tpl = self._mk_bar_btn(bar, self._show_template_popup, bg="#2e2640", fg="#f0883e")

        self.lbl_hud_toast = tk.Label(bar, text="", bg="#161920", fg="#58a6ff", font=("Segoe UI", 8, "bold"))
        self.lbl_hud_toast.pack(side="left", padx=8)

        # Right side: Precision Zoom controls (Fit + Zoom-to-Cut + Exponential Slider up to 300 px/sec)
        self.btn_zoom_fit = tk.Button(
            bar,
            command=self.zoom_fit,
            bg="#232834",
            fg="#c9d1d9",
            activebackground="#303846",
            activeforeground="#ffffff",
            relief="flat",
            bd=0,
            padx=6,
            pady=2,
            font=("Segoe UI", 8),
            cursor="hand2",
        )
        self.btn_zoom_fit.pack(side="right", padx=(2, 0))

        self.btn_zoom_cut = tk.Button(
            bar,
            command=self.zoom_to_cut,
            bg="#2a223d",
            fg="#d2a8ff",
            activebackground="#3b2f57",
            activeforeground="#ffffff",
            relief="flat",
            bd=0,
            padx=6,
            pady=2,
            font=("Segoe UI", 8, "bold"),
            cursor="hand2",
        )
        self.btn_zoom_cut.pack(side="right", padx=2)

        # Tooltips for all toolbar buttons
        add_tooltip(self.btn_tool_select, "أداة التحديد والتحريك (مفتاح A)", "Select Tool (Key A)")
        add_tooltip(self.btn_tool_blade, "أداة شفرة المقص لتقطيع المقاطع بالفأرة (مفتاح B)", "Blade Tool (Key B)")
        add_tooltip(self.btn_link_toggle, "ربط/فصل مسارات الفيديو والصوت (تحديد مدمج أو تحكم مستقل لكل مسار)", "Link/Unlink Video & Audio Selection")
        add_tooltip(self.btn_split_now, "قص وتقسيم عند موضع المؤشر الحالي (Ctrl+B)", "Split at Playhead (Ctrl+B)")
        add_tooltip(self.btn_delete_sel, "حذف المقطع المحدد (Delete للضم / Backspace لترك فراغ)", "Delete Selected (Delete=Ripple, Backspace=Lift)")
        add_tooltip(self.btn_dup_sel, "تكرار العنصر المحدد", "Duplicate Selected")
        add_tooltip(self.btn_copy, "نسخ العنصر المحدد (Ctrl+C)", "Copy Selected (Ctrl+C)")
        add_tooltip(self.btn_paste, "لصق عند موضع المؤشر (Ctrl+V)", "Paste at Playhead (Ctrl+V)")
        add_tooltip(self.btn_close_gaps, "ضم وإغلاق جميع الفراغات بين المقاطع", "Close All Timeline Gaps")
        add_tooltip(self.btn_split_silence, "كشف وتقسيم السكتات في الصوت تلقائياً", "Auto Silence Detection & Split")
        add_tooltip(self.btn_merge_all, "دمج ولحام جميع المقاطع على التايم لاين في ملف واحد", "Merge all clips on timeline into one")
        add_tooltip(self.btn_undo, "تراجع عن آخر خطوة (Ctrl+Z)", "Undo (Ctrl+Z)")
        add_tooltip(self.btn_redo, "إعادة الخطوة السابقة (Ctrl+Y أو Ctrl+Shift+Z)", "Redo (Ctrl+Y)")
        add_tooltip(self.btn_shortcuts, "دليل اختصارات الكيبورد والتحكم", "Keyboard Shortcuts Guide")
        add_tooltip(self.btn_add_track, "إضافة مسار إضافي جديد", "Add Timeline Track")
        add_tooltip(self.btn_compact_tracks, "تبديل وضع العرض المضغوط / الموسع للطبقات", "Toggle Compact / Expanded Tracks")
        add_tooltip(self.btn_preset_2tracks, "تبديل سريع بين وضع عرض طبقتين (تكبير الفيديو) وعرض كامل الطبقات", "Toggle 2-Tracks Compact / All-Tracks View")
        add_tooltip(self.btn_th_minus, "تصغير ارتفاع المسارات عمودياً", "Compact Track Height Vertically")
        add_tooltip(self.btn_th_plus, "تكبير ارتفاع المسارات عمودياً", "Expand Track Height Vertically")
        add_tooltip(self.chk_ripple, "تفعيل/تعطيل الضم التلقائي للمقاطع عند الحذف (Ripple)", "Toggle Ripple Delete")
        add_tooltip(self.btn_add_txt, "إضافة نص جديد عند المؤشر", "Add Text at Playhead")
        add_tooltip(self.btn_add_ico, "إضافة أيقونة أو شارة عند المؤشر", "Add Icon at Playhead")
        add_tooltip(self.btn_add_img, "إضافة صورة خارجية عند المؤشر", "Add Image at Playhead")
        add_tooltip(self.btn_add_lgo, "إضافة أو تغيير اللوجو للتايم لاين", "Add Logo at Playhead")
        add_tooltip(self.btn_add_aud, "إضافة ملف صوت جديد إلى مسار A2", "Add Audio File to Track A2")
        add_tooltip(self.btn_add_tpl, "قوالب العناصر الجاهزة (حفظ وتطبيق الشعار والنصوص بضغطة واحدة)", "Overlay Templates (Save & Apply in One Click)")
        add_tooltip(self.btn_zoom_fit, "ملاءمة كامل التايم لاين لعرضه بالكامل داخل الشاشة", "Fit Entire Timeline to View")
        add_tooltip(self.btn_zoom_cut, "تكبير زوم فائق على موضع المؤشر للتدقيق", "Fine Zoom to Playhead / Cut")

        self.btn_zoom_in = self._mk_small_zoom_btn(bar, "➕", lambda: self.step_zoom(1.45))
        self.btn_zoom_in.pack(side="right", padx=1)
        add_tooltip(self.btn_zoom_in, "تكبير الخط الزمني (Zoom In)", "Zoom In Timeline")

        self.zoom_scale = ttk.Scale(
            bar,
            from_=0.0,
            to=100.0,
            value=0.0,
            orient="horizontal",
            length=92,
            command=self._on_zoom_slider,
            takefocus=0,
        )
        self.zoom_scale.pack(side="right", padx=2)
        add_tooltip(self.zoom_scale, "شريط تكبير وتصغير التايم لاين", "Timeline Zoom Slider")

        def _jump_zoom(event):
            try:
                w = float(self.zoom_scale.winfo_width())
                v_from = float(self.zoom_scale.cget("from"))
                v_to = float(self.zoom_scale.cget("to"))
                frac = max(0.0, min(1.0, float(event.x) / w)) if w > 1.0 else 0.0
                val = v_from + frac * (v_to - v_from)
                self.zoom_scale.set(val)
                return "break"
            except Exception:
                pass
        self.zoom_scale.bind("<Button-1>", _jump_zoom, add=False)
        self.zoom_scale.bind("<B1-Motion>", _jump_zoom, add=False)

        self.btn_zoom_out = self._mk_small_zoom_btn(bar, "➖", lambda: self.step_zoom(1.0 / 1.45))
        self.btn_zoom_out.pack(side="right", padx=1)
        add_tooltip(self.btn_zoom_out, "تصغير الخط الزمني (Zoom Out)", "Zoom Out Timeline")

        self.lbl_zoom = tk.Label(bar, text="🔍 1x", bg="#161920", fg="#8b949e", font=("Consolas", 8))
        self.lbl_zoom.pack(side="right", padx=(3, 2))

        # ---------------- Row 1: Multi-Track Canvas & Vertical Scrollbar ----------------
        self.canvas = tk.Canvas(
            self,
            height=self.total_canvas_height,
            bg="#11141a",
            highlightthickness=1,
            highlightbackground="#2b313d",
        )
        self.canvas.grid(row=1, column=0, sticky="nsew")
        self._canvas_tip = _CanvasTooltipHelper(self.canvas, self._is_ar)

        self.v_scroll = ttk.Scrollbar(self, orient="vertical", command=self._on_vscroll)
        self.v_scroll.grid(row=1, column=1, sticky="ns")

        # ---------------- Row 2: Horizontal Scrollbar ----------------
        self.h_scroll = ttk.Scrollbar(self, orient="horizontal", command=self._on_hscroll)
        self.h_scroll.grid(row=2, column=0, sticky="ew")

        # Bindings
        self.canvas.bind("<Configure>", lambda _e: self.redraw())
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<Motion>", self._on_hover)
        self.canvas.bind("<Leave>", self._on_leave)
        self.canvas.bind("<Button-3>", self._on_right_click)
        self.canvas.bind("<MouseWheel>", self._on_plain_mousewheel)
        self.canvas.bind("<Shift-MouseWheel>", self._on_hscroll_mousewheel)
        self.canvas.bind("<Alt-MouseWheel>", self._on_zoom_mousewheel)
        self.canvas.bind("<Control-MouseWheel>", self._on_zoom_mousewheel)
        self.canvas.bind("<Key>", self._on_canvas_key)

        # Suppress Windows native system menu loop on canvas Alt key events
        def _suppress_canvas_alt(e):
            return "break"

        for a_seq in ("<Alt_L>", "<Alt_R>", "<KeyRelease-Alt_L>", "<KeyRelease-Alt_R>"):
            try:
                self.canvas.bind(a_seq, _suppress_canvas_alt)
            except Exception:
                pass

        self.apply_language()
        self._refresh_tool_buttons()

    def _mk_bar_btn(self, parent, cmd, bg="#232834", fg="#e6edf3"):
        b = tk.Button(
            parent,
            command=cmd,
            bg=bg,
            fg=fg,
            activebackground="#343c4d",
            activeforeground="#ffffff",
            relief="flat",
            bd=0,
            padx=6,
            pady=2,
            font=("Segoe UI", 8, "bold"),
            cursor="hand2",
            takefocus=0,
        )
        b.pack(side="left", padx=1)
        return b

    def _mk_small_zoom_btn(self, parent, txt, cmd):
        return tk.Button(
            parent,
            text=txt,
            command=cmd,
            bg="#232834",
            fg="#e6edf3",
            activebackground="#343c4d",
            activeforeground="#ffffff",
            relief="flat",
            bd=0,
            padx=5,
            pady=1,
            font=("Segoe UI", 8),
            cursor="hand2",
            takefocus=0,
        )

    def toggle_linked_selection(self):
        self.linked_selection = not getattr(self, "linked_selection", True)
        self._update_link_button()
        ar = self._is_ar()
        if self.linked_selection:
            self.show_hud_toast("🔗 تم تفعيل ربط مسارات الفيديو والصوت (التحكم مدمج)" if ar else "🔗 Linked Selection ON (Video & Audio linked)")
        else:
            self.show_hud_toast("⛓️ تم فصل ارتباط الفيديو عن الصوت (تحكم مستقل لكل مسار)" if ar else "⛓️ Linked Selection OFF (Independent Video & Audio control)")
        self.redraw()

    def _update_link_button(self):
        if not hasattr(self, "btn_link_toggle"):
            return
        ar = self._is_ar()
        is_linked = getattr(self, "linked_selection", True)
        is_dark = getattr(self, "is_dark", True)
        if is_linked:
            self.btn_link_toggle.configure(
                text="🔗 " + ("مرتبط" if ar else "Linked"),
                bg="#1f3b2d" if is_dark else "#dafbe1",
                fg="#7ee787" if is_dark else "#1a7f37",
                activebackground="#294e3c" if is_dark else "#aceebb",
                activeforeground="#ffffff" if is_dark else "#000000",
            )
        else:
            self.btn_link_toggle.configure(
                text="⛓️ " + ("مفصول" if ar else "Unlinked"),
                bg="#482222" if is_dark else "#ffeef0",
                fg="#ff7b72" if is_dark else "#cf222e",
                activebackground="#602d2d" if is_dark else "#ffccd3",
                activeforeground="#ffffff" if is_dark else "#000000",
            )

    def toggle_snapping(self):
        self.snap_enabled = not getattr(self, "snap_enabled", True)
        self._update_magnet_button()
        ar = self._is_ar()
        if self.snap_enabled:
            self.show_hud_toast("🧲 تم تفعيل المغناطيس التلقائي (محاذاة العناصر والمؤشر)" if ar else "🧲 Magnetic Snapping ON")
        else:
            self.show_hud_toast("🧲 تم تعطيل المغناطيس (حركة حرة بدون محاذاة)" if ar else "🧲 Magnetic Snapping OFF")
        self.redraw()

    def _update_magnet_button(self):
        if not hasattr(self, "btn_magnet"):
            return
        ar = self._is_ar()
        is_snap = getattr(self, "snap_enabled", True)
        is_dark = getattr(self, "is_dark", True)
        if is_snap:
            self.btn_magnet.configure(
                text="🧲 " + ("مغناطيس" if ar else "Snap [N]"),
                bg="#1a3455" if is_dark else "#ddf4ff",
                fg="#58a6ff" if is_dark else "#0969da",
                activebackground="#264c7c" if is_dark else "#b6e3ff",
                activeforeground="#ffffff" if is_dark else "#000000",
            )
        else:
            self.btn_magnet.configure(
                text="🧲 " + ("معطل" if ar else "Snap Off"),
                bg="#2d2d35" if is_dark else "#f0f3f6",
                fg="#8b949e" if is_dark else "#57606a",
                activebackground="#3e3e48" if is_dark else "#eaeef2",
                activeforeground="#c9d1d9" if is_dark else "#000000",
            )

    def apply_language(self):
        ar = self._is_ar()
        self.btn_tool_select.configure(text="🖱️ تحديد (A)" if ar else "🖱️ Select (A)")
        self.btn_tool_blade.configure(text="✂️ مقص (B)" if ar else "✂️ Blade (B)")
        self._update_link_button()
        self._update_magnet_button()
        self.btn_split_now.configure(text="✂️ قص" if ar else "✂️ Split")
        self.btn_delete_sel.configure(text="🗑️ حذف" if ar else "🗑️ Delete")
        self.btn_dup_sel.configure(text="📋 تكرار" if ar else "📋 Dup")
        if hasattr(self, "btn_copy"):
            self.btn_copy.configure(text="📄 نسخ" if ar else "📄 Copy")
        if hasattr(self, "btn_paste"):
            self.btn_paste.configure(text="📌 لصق" if ar else "📌 Paste")
        self.btn_close_gaps.configure(text="🧲 ضم الفجوات" if ar else "🧲 Close Gaps")
        self.btn_split_silence.configure(text="⚡ فصل السكتات" if ar else "⚡ Split Silences")
        if hasattr(self, "btn_merge_all"):
            self.btn_merge_all.configure(text="⚡ دمج الكل" if ar else "⚡ Merge All")
        self.btn_undo.configure(text="↶ تراجع" if ar else "↶ Undo")
        self.btn_redo.configure(text="↷ إعادة" if ar else "↷ Redo")
        if hasattr(self, "btn_shortcuts"):
            self.btn_shortcuts.configure(text="💡 الاختصارات" if ar else "💡 Shortcuts")
        if hasattr(self, "btn_add_track"):
            self.btn_add_track.configure(text="➕ إضافة طبقة" if ar else "➕ Add Layer")
        if hasattr(self, "btn_compact_tracks"):
            if self.is_compact_tracks:
                self.btn_compact_tracks.configure(text="📐 تكبير الطبقات" if ar else "📐 Expand Tracks", bg="#3b2d18", fg="#ffd700")
            else:
                self.btn_compact_tracks.configure(text="📐 تصغير الطبقات" if ar else "📐 Compact Tracks", bg="#232834", fg="#c9d1d9")
        if hasattr(self, "btn_preset_2tracks"):
            cur_h = self.winfo_height()
            is_shrunk = (cur_h <= 165)
            if is_shrunk:
                self.btn_preset_2tracks.configure(text="↕️ " + ("كامل الطبقات" if ar else "All Tracks"), bg="#2e381f", fg="#7ee787")
            else:
                self.btn_preset_2tracks.configure(text="↕️ " + ("عرض طبقتين" if ar else "2-Tracks View"), bg="#202a3a", fg="#79c0ff")
        self.chk_ripple.configure(text="ضم تلقائي" if ar else "Ripple")
        self.btn_add_txt.configure(text="+ نص" if ar else "+ Text")
        self.btn_add_ico.configure(text="+ أيقونة" if ar else "+ Icon")
        self.btn_add_img.configure(text="+ صورة" if ar else "+ Image")
        self.btn_add_lgo.configure(text="+ لوجو" if ar else "+ Logo")
        if hasattr(self, "btn_add_aud"):
            self.btn_add_aud.configure(text="+ 🎵 صوت" if ar else "+ 🎵 Audio")
        if hasattr(self, "btn_add_tpl"):
            self.btn_add_tpl.configure(text="⭐ قوالب" if ar else "⭐ Presets")
        self.btn_zoom_cut.configure(text="🎯 تكبير دقيق" if ar else "🎯 Fine Zoom")
        self.btn_zoom_fit.configure(text="احتواء" if ar else "Fit")
        self.redraw()

    # ------------------------------------------------------------------
    # Dynamic Tracks Management & Vertical Height Scaling
    # ------------------------------------------------------------------
    def add_audio_file_dialog(self, at_tl_sec: Optional[float] = None):
        """Open a file dialog to select an audio file and add it to timeline track A2."""
        from tkinter import filedialog
        ar = self._is_ar()
        filetypes = [
            ("ملفات الصوت / Audio Files" if ar else "Audio Files", "*.mp3 *.wav *.aac *.m4a *.flac *.ogg *.wma *.opus"),
            ("MP3 Audio", "*.mp3"),
            ("WAV Audio", "*.wav"),
            ("M4A / AAC Audio", "*.m4a *.aac"),
            ("All files", "*.*"),
        ]
        chosen = filedialog.askopenfilename(
            title="اختيار ملف صوتي أو موسيقى خلفية" if ar else "Select Audio File / Background Music",
            filetypes=filetypes,
        )
        if not chosen:
            return
        insert_sec = self.playhead_sec if at_tl_sec is None else max(0.0, float(at_tl_sec))
        new_item = self.nle.add_audio_item(chosen, start_sec=insert_sec)
        self.on_modified()
        self.redraw()
        # Auto-select the newly added audio item
        idx = len(self.nle.audio_items) - 1
        self.selected_items.clear()
        self.selected_items.add(("A2", idx))
        self._sync_selection_refs()
        self.redraw()
        nm = Path(chosen).name
        self.show_hud_toast(f"🎵 تم إضافة الصوت '{nm}' بنجاح" if ar else f"🎵 Audio '{nm}' added successfully")

    def set_hud_toast(self, text: str):
        self.show_hud_toast(text)

    def _show_template_popup(self):
        """Shows a quick popup menu for applying saved templates or opens the management dialog."""
        app = getattr(self, "app", None)
        if not app:
            return
        templates = app.get_saved_overlay_templates() if hasattr(app, "get_saved_overlay_templates") else {}
        ar = self._is_ar()

        menu = self._create_dark_menu()

        if templates:
            menu.add_command(
                label="⚡ " + ("قوالب محفوظة:" if ar else "Saved Templates:"),
                state="disabled",
            )
            for t_name in list(templates.keys())[:8]:
                menu.add_command(
                    label=f"  ⚡ {t_name}",
                    command=lambda n=t_name: app.apply_overlay_template(n, replace_existing=True, notify=True),
                )
            menu.add_separator()

        menu.add_command(
            label="💾 " + ("حفظ كقالب جديد..." if ar else "Save Current as Template..."),
            command=self._quick_save_template_prompt,
        )
        menu.add_command(
            label="⭐ " + ("إدارة وتخصيص القوالب..." if ar else "Manage Overlay Templates..."),
            command=lambda: app.open_overlay_templates_dialog() if hasattr(app, "open_overlay_templates_dialog") else None,
        )

        try:
            x = self.btn_add_tpl.winfo_rootx()
            y = self.btn_add_tpl.winfo_rooty() + self.btn_add_tpl.winfo_height()
            menu.tk_popup(x, y)
        except Exception:
            app.open_overlay_templates_dialog()

    def _create_dark_menu(self, master=None) -> tk.Menu:
        m = master or self
        is_dark = getattr(self, "is_dark", True)
        return tk.Menu(
            m,
            tearoff=0,
            bg="#161920" if is_dark else "#ffffff",
            fg="#e6edf3" if is_dark else "#1f2328",
            activebackground="#1f6feb" if is_dark else "#0969da",
            activeforeground="#ffffff",
            activeborderwidth=0,
            relief="flat",
            bd=1,
            font=("Segoe UI", 9),
        )

    def _quick_save_template_prompt(self):
        app = getattr(self, "app", None) or self._get_app()
        if not app:
            return
        from ui_dialogs.modern_prompt_dialog import ask_modern_string
        ar = self._is_ar()
        prompt = "أدخل اسماً لحفظ عناصر التايم لاين الحالية كقالب:" if ar else "Enter name to save current timeline overlays:"
        name = ask_modern_string(
            parent=self,
            title="حفظ قالب جديد" if ar else "Save New Template",
            prompt=prompt,
            initial_value="قالب القناة الافتراضي" if ar else "Default Channel Template",
            icon="💾",
            is_ar=ar,
        )
        if name and name.strip():
            ok, msg = app.save_overlay_template(name.strip())
            if ok:
                self.show_hud_toast(f"💾 تم حفظ قالب [{name.strip()}]")
            else:
                from tkinter import messagebox
                messagebox.showwarning(app.text("app_title"), msg, parent=self)

    def _show_add_track_menu(self):
        ar = self._is_ar()
        m = self._create_dark_menu()
        m.add_command(
            label="🎵 " + ("مسار صوتي / موسيقى (A2)" if ar else "Audio Track (A2)"),
            command=lambda: self.add_audio_file_dialog(self.playhead_sec),
        )
        m.add_separator()
        m.add_command(
            label="📝 " + ("طبقة نصوص (Text)" if ar else "Text Track"),
            command=lambda: self.add_extra_track("text"),
        )
        m.add_command(
            label="⭐ " + ("طبقة وسائط / أيقونات (Media)" if ar else "Media Track"),
            command=lambda: self.add_extra_track("media"),
        )
        m.add_command(
            label="🛡️ " + ("طبقة لوجو (Logo)" if ar else "Logo Track"),
            command=lambda: self.add_extra_track("logo"),
        )
        try:
            x = self.btn_add_track.winfo_rootx()
            y = self.btn_add_track.winfo_rooty() + self.btn_add_track.winfo_height()
            m.tk_popup(x, y)
        finally:
            m.grab_release()

    def add_extra_track(self, track_type: str = "text"):
        ar = self._is_ar()
        existing = [t for t in self.track_specs if len(t) > 7 and t[7] == track_type]
        num = len(existing) + 1
        pfx_map = {"text": "TXT", "media": "MED", "logo": "LOG", "video": "VID"}
        pfx = pfx_map.get(track_type, track_type[:3].upper())
        tkey = f"{pfx}_{len(self.track_specs) + 1}"
        if track_type == "text":
            spec = [tkey, 30, "#8f7549", "#ad8f5b", f"📝 نصوص {num}", f"📝 Text {num}", "+", "text"]
        elif track_type == "media":
            spec = [tkey, 30, "#55359e", "#6d46c7", f"⭐ وسائط {num}", f"⭐ Media {num}", "+", "media"]
        elif track_type == "logo":
            spec = [tkey, 30, "#1b4d6e", "#266b99", f"🛡️ لوجو {num}", f"🛡️ Logo {num}", "+", "logo"]
        else:
            spec = [tkey, 30, "#27476e", "#356094", f"🎬 طبقة {num}", f"🎬 Track {num}", "+", track_type]

        # Insert above V1
        v1_idx = 0
        for i, t in enumerate(self.track_specs):
            if t[0] == "V1":
                v1_idx = i
                break
        self.track_specs.insert(v1_idx, spec)
        self.nle.add_track(tkey, track_type)
        self.nle.track_enabled[tkey] = True
        self.canvas.configure(height=self.total_canvas_height)
        self.on_modified()
        self.redraw()
        self.show_hud_toast("✅ تمت إضافة طبقة جديدة بنجاح" if ar else "✅ New layer added successfully")

    def delete_track(self, track_key: str):
        ar = self._is_ar()
        if track_key in ("V1", "A1", "A2"):
            self.show_hud_toast("⚠️ لا يمكن حذف مسارات المشروع الأساسية" if ar else "⚠️ Cannot delete primary project tracks")
            return
        idx = next((i for i, t in enumerate(self.track_specs) if t[0] == track_key), None)
        if idx is None:
            return
        self.nle.delete_track(track_key)
        self.track_specs.pop(idx)
        self.selected_items = {it for it in self.selected_items if it[0] != track_key}
        self._sync_selection_refs()
        self.canvas.configure(height=self.total_canvas_height)
        self.on_modified()
        self.redraw()
        self.show_hud_toast("🗑️ تم حذف الطبقة بنجاح" if ar else "🗑️ Layer deleted successfully")

    def move_track_up(self, track_key: str):
        idx = next((i for i, t in enumerate(self.track_specs) if t[0] == track_key), None)
        if idx is None or idx <= 0:
            return
        target_idx = idx - 1
        self.track_specs[idx], self.track_specs[target_idx] = self.track_specs[target_idx], self.track_specs[idx]
        self.redraw()
        ar = self._is_ar()
        tspec = self.track_specs[target_idx]
        lbl = tspec[4] if ar else tspec[5]
        self.show_hud_toast(f"⬆️ تم تحريك مسار ({lbl}) للأعلى" if ar else f"⬆️ Moved track ({lbl}) Up")

    def move_track_down(self, track_key: str):
        idx = next((i for i, t in enumerate(self.track_specs) if t[0] == track_key), None)
        if idx is None or idx >= len(self.track_specs) - 1:
            return
        target_idx = idx + 1
        self.track_specs[idx], self.track_specs[target_idx] = self.track_specs[target_idx], self.track_specs[idx]
        self.redraw()
        ar = self._is_ar()
        tspec = self.track_specs[target_idx]
        lbl = tspec[4] if ar else tspec[5]
        self.show_hud_toast(f"⬇️ تم تحريك مسار ({lbl}) للأسفل" if ar else f"⬇️ Moved track ({lbl}) Down")

    def reset_default_track_order(self):
        default_keys = [t[0] for t in self.DEFAULT_TRACK_SPECS]
        existing_by_key = {t[0]: t for t in self.track_specs}
        new_specs = []
        for t in self.DEFAULT_TRACK_SPECS:
            if t[0] in existing_by_key:
                new_specs.append(existing_by_key[t[0]])
            else:
                new_specs.append(list(t))
        for t in self.track_specs:
            if t[0] not in default_keys:
                new_specs.append(t)
        self.track_specs = new_specs
        self.redraw()
        ar = self._is_ar()
        self.show_hud_toast("🔄 تم إعادة الترتيب الافتراضي للمسارات" if ar else "🔄 Reset to default track order")

    def _draw_reorder_indicator(self, cur_y: float, dest_tkey: Optional[str]):
        self.canvas.delete("reorder_guide")
        if not dest_tkey or dest_tkey == "RULER":
            return
        y0, y1 = self._track_y_bounds(dest_tkey)
        line_y = y0 if cur_y < (y0 + y1) / 2 else y1
        cw = max(self.canvas.winfo_width(), 800)
        self.canvas.create_line(0, line_y, cw, line_y, fill="#00e5ff", width=3, tags="reorder_guide")

    def _reorder_track_to(self, src_key: str, dest_key: str, drop_y: float = 0.0):
        if src_key == dest_key or not src_key or not dest_key:
            return
        src_idx = next((i for i, t in enumerate(self.track_specs) if t[0] == src_key), None)
        dest_idx = next((i for i, t in enumerate(self.track_specs) if t[0] == dest_key), None)
        if src_idx is None or dest_idx is None:
            return
        y0, y1 = self._track_y_bounds(dest_key)
        if drop_y > (y0 + y1) / 2 and dest_idx < src_idx:
            dest_idx += 1
        spec = self.track_specs.pop(src_idx)
        self.track_specs.insert(dest_idx, spec)
        self.redraw()
        ar = self._is_ar()
        lbl = spec[4] if ar else spec[5]
        self.show_hud_toast(f"↕️ تم نقل مسار ({lbl}) بنجاح" if ar else f"↕️ Reordered track ({lbl}) successfully")

    def toggle_compact_tracks(self):
        if self.track_height_scale < 0.90:
            self.track_height_scale = 1.0
            self.is_compact_tracks = False
        else:
            self.track_height_scale = 0.58
            self.is_compact_tracks = True
        self._on_track_height_changed()

    def step_track_height(self, delta: float):
        new_scale = max(0.45, min(1.80, self.track_height_scale + delta))
        self.track_height_scale = round(new_scale, 2)
        self.is_compact_tracks = (self.track_height_scale <= 0.65)
        self._on_track_height_changed()

    def _on_track_height_changed(self):
        self.canvas.configure(height=self.total_canvas_height)
        pct = int(round(self.track_height_scale * 100))
        if hasattr(self, "lbl_track_h"):
            self.lbl_track_h.configure(text=f"↕️ {pct}%")
        if hasattr(self, "btn_compact_tracks"):
            ar = self._is_ar()
            if self.is_compact_tracks:
                self.btn_compact_tracks.configure(text="📐 " + ("تكبير الطبقات" if ar else "Expand Tracks"), bg="#3b2d18", fg="#ffd700")
            else:
                self.btn_compact_tracks.configure(text="📐 " + ("تصغير الطبقات" if ar else "Compact Tracks"), bg="#232834", fg="#c9d1d9")
        self.redraw()

    def toggle_two_tracks_view(self):
        pw = self.master
        if not isinstance(pw, tk.PanedWindow):
            return
        try:
            pw_h = pw.winfo_height()
            if pw_h < 150:
                return
            cur_h = self.winfo_height()
            ar = self._is_ar()
            if cur_h > 165:
                self._expanded_saved_h = cur_h
                target_tl_h = 135
                target_sash_y = max(180, pw_h - target_tl_h)
                pw.sash_place(0, 1, target_sash_y)
                self.show_hud_toast("↕️ تم تقليص التايم لاين لعرض طبقتين وتكبير مساحة الفيديو" if ar else "↕️ Shrunk to 2-tracks view & expanded video")
                if hasattr(self, "btn_preset_2tracks"):
                    self.btn_preset_2tracks.configure(text="↕️ " + ("كامل الطبقات" if ar else "All Tracks"), bg="#2e381f", fg="#7ee787")
            else:
                target_tl_h = getattr(self, "_expanded_saved_h", None) or (self.total_canvas_height + 40)
                target_sash_y = max(180, pw_h - int(target_tl_h))
                pw.sash_place(0, 1, target_sash_y)
                self.show_hud_toast("↕️ تم إظهار كامل الطبقات على التايم لاين" if ar else "↕️ Expanded to show all tracks")
                if hasattr(self, "btn_preset_2tracks"):
                    self.btn_preset_2tracks.configure(text="↕️ " + ("عرض طبقتين" if ar else "2-Tracks View"), bg="#202a3a", fg="#79c0ff")
        except Exception:
            pass

    def _sync_selection_refs(self):
        self.selected_clip_indices = {it[1] for it in self.selected_items if len(it) == 2 and it[0] in ("clip", "V1_clip", "A1_clip")}
        if self.selected_items:
            if self.selected_ref not in self.selected_items:
                self.selected_ref = next(iter(self.selected_items))
        else:
            self.selected_ref = None
        self.on_select(self.selected_ref)

    def select_all_items(self):
        self.selected_items.clear()
        for i in range(len(self.nle.clips)):
            self.selected_items.add(("clip", i))
        for tspec in self.track_specs:
            tkey = tspec[0]
            ttype = tspec[7] if len(tspec) > 7 else "text"
            if ttype in ("video", "audio") or tkey in ("V1", "A1"):
                continue
            items = self.nle.get_track_list(tkey)
            for i, it in enumerate(items):
                if it.get("enabled", True):
                    self.selected_items.add((tkey, i))
        self._sync_selection_refs()
        self.redraw()
        ar = self._is_ar()
        self.show_hud_toast(f"✅ تم تحديد الكل ({len(self.selected_items)} عنصر)" if ar else f"✅ All items selected ({len(self.selected_items)} items)")

    def set_tool_mode(self, mode: str):
        self.tool_mode = mode if mode in ("select", "blade", "transition_place") else "select"
        self._hover_blade_sec = None
        self._clear_trans_guides()
        self._refresh_tool_buttons()
        self.redraw()

    def _refresh_tool_buttons(self):
        is_dark = getattr(self, "is_dark", True)
        inactive_bg = "#232834" if is_dark else "#ffffff"
        inactive_fg = "#c9d1d9" if is_dark else "#24292f"
        if self.tool_mode == "select":
            self.btn_tool_select.configure(bg="#1f6feb" if is_dark else "#0969da", fg="#ffffff")
            self.btn_tool_blade.configure(bg=inactive_bg, fg=inactive_fg)
        elif self.tool_mode == "blade":
            self.btn_tool_select.configure(bg=inactive_bg, fg=inactive_fg)
            self.btn_tool_blade.configure(bg="#da3633" if is_dark else "#cf222e", fg="#ffffff")
        else:
            self.btn_tool_select.configure(bg=inactive_bg, fg=inactive_fg)
            self.btn_tool_blade.configure(bg=inactive_bg, fg=inactive_fg)

    def apply_theme(self, is_dark: bool):
        self.is_dark = bool(is_dark)
        bar_bg = "#161920" if is_dark else "#e8ecf2"
        bar_border = "#2b313d" if is_dark else "#d0d7de"
        canvas_bg = "#11141a" if is_dark else "#f6f8fa"
        lbl_fg = "#8b949e" if is_dark else "#57606a"
        sep_bg = "#30363d" if is_dark else "#d0d7de"

        if hasattr(self, "bar") and self.bar.winfo_exists():
            self.bar.configure(bg=bar_bg, highlightbackground=bar_border)
        if hasattr(self, "canvas") and self.canvas.winfo_exists():
            self.canvas.configure(bg=canvas_bg, highlightbackground=bar_border)

        for sep in getattr(self, "_bar_separators", []):
            if sep.winfo_exists():
                try:
                    sep.configure(bg=sep_bg)
                except Exception:
                    pass

        for lbl in (getattr(self, "lbl_track_h", None), getattr(self, "lbl_hud_toast", None), getattr(self, "lbl_zoom", None)):
            if lbl and lbl.winfo_exists():
                try:
                    lbl.configure(bg=bar_bg, fg=lbl_fg)
                except Exception:
                    pass

        if hasattr(self, "chk_ripple") and self.chk_ripple.winfo_exists():
            self.chk_ripple.configure(
                bg=bar_bg,
                fg="#c9d1d9" if is_dark else "#24292f",
                selectcolor="#1f6feb" if is_dark else "#0969da",
                activebackground=bar_bg,
                activeforeground="#ffffff" if is_dark else "#000000",
            )

        if is_dark:
            btn_styles = {
                "btn_split_now": ("#232834", "#ffd700"),
                "btn_delete_sel": ("#232834", "#ff7b72"),
                "btn_dup_sel": ("#232834", "#c9d1d9"),
                "btn_copy": ("#1a2d3b", "#79c0ff"),
                "btn_paste": ("#1b382b", "#7ee787"),
                "btn_close_gaps": ("#1d2f42", "#79c0ff"),
                "btn_split_silence": ("#1d3829", "#56d364"),
                "btn_merge_all": ("#2a243a", "#d2a8ff"),
                "btn_undo": ("#1a2736", "#79c0ff"),
                "btn_redo": ("#1a2736", "#79c0ff"),
                "btn_shortcuts": ("#212638", "#a5d6ff"),
                "btn_add_track": ("#1d3042", "#79c0ff"),
                "btn_compact_tracks": ("#232834", "#c9d1d9"),
                "btn_preset_2tracks": ("#202a3a", "#79c0ff"),
                "btn_th_minus": ("#232834", "#e6edf3"),
                "btn_th_plus": ("#232834", "#e6edf3"),
                "btn_add_txt": ("#3b3222", "#f8e3a1"),
                "btn_add_ico": ("#2d224c", "#d2a8ff"),
                "btn_add_img": ("#22354c", "#79c0ff"),
                "btn_add_lgo": ("#1d3b3a", "#56d364"),
                "btn_add_aud": ("#134e5e", "#7ee787"),
                "btn_add_tpl": ("#2e2640", "#f0883e"),
                "btn_zoom_fit": ("#232834", "#c9d1d9"),
                "btn_zoom_cut": ("#2a223d", "#d2a8ff"),
                "btn_zoom_in": ("#232834", "#e6edf3"),
                "btn_zoom_out": ("#232834", "#e6edf3"),
            }
        else:
            btn_styles = {
                "btn_split_now": ("#fff8e1", "#b08800"),
                "btn_delete_sel": ("#ffeef0", "#cf222e"),
                "btn_dup_sel": ("#ffffff", "#24292f"),
                "btn_copy": ("#ddf4ff", "#0969da"),
                "btn_paste": ("#dafbe1", "#1a7f37"),
                "btn_close_gaps": ("#ddf4ff", "#0969da"),
                "btn_split_silence": ("#dafbe1", "#1a7f37"),
                "btn_merge_all": ("#f1e0ff", "#6e40c9"),
                "btn_undo": ("#f6f8fa", "#0969da"),
                "btn_redo": ("#f6f8fa", "#0969da"),
                "btn_shortcuts": ("#f0f3f6", "#24292f"),
                "btn_add_track": ("#ddf4ff", "#0969da"),
                "btn_compact_tracks": ("#ffffff", "#24292f"),
                "btn_preset_2tracks": ("#ddf4ff", "#0969da"),
                "btn_th_minus": ("#ffffff", "#24292f"),
                "btn_th_plus": ("#ffffff", "#24292f"),
                "btn_add_txt": ("#fff8e1", "#9a6700"),
                "btn_add_ico": ("#fbefff", "#8250df"),
                "btn_add_img": ("#ddf4ff", "#0969da"),
                "btn_add_lgo": ("#dafbe1", "#1a7f37"),
                "btn_add_aud": ("#dafbe1", "#116329"),
                "btn_add_tpl": ("#fff1e5", "#bc4c00"),
                "btn_zoom_fit": ("#ffffff", "#24292f"),
                "btn_zoom_cut": ("#fbefff", "#8250df"),
                "btn_zoom_in": ("#ffffff", "#24292f"),
                "btn_zoom_out": ("#ffffff", "#24292f"),
            }

        act_bg = "#343c4d" if is_dark else "#eaeef2"
        act_fg = "#ffffff" if is_dark else "#000000"
        for name, (bg, fg) in btn_styles.items():
            btn = getattr(self, name, None)
            if btn and btn.winfo_exists():
                try:
                    btn.configure(bg=bg, fg=fg, activebackground=act_bg, activeforeground=act_fg)
                except Exception:
                    pass

        self._refresh_tool_buttons()
        self._update_link_button()
        self._update_magnet_button()
        if hasattr(self, "redraw") and self.winfo_ismapped():
            self.redraw()

    def _on_ripple_toggle(self):
        self.nle.ripple_mode = bool(self.ripple_var.get())

    def close_all_gaps_action(self):
        if self.nle.close_all_gaps():
            self.on_modified()
            self.redraw()

    def _call_split_silences(self, remove_silences: bool, merge_result: bool = True):
        if not self.on_split_silences:
            return
        try:
            self.on_split_silences(remove_silences, merge_result)
        except TypeError:
            self.on_split_silences(remove_silences)

    def _show_silence_split_menu(self):
        if not self.on_split_silences:
            return
        ar = self._is_ar()
        menu = self._create_dark_menu()
        menu.add_command(
            label="⚡ " + ("حذف السكتات ودمج المقطع (ملف واحد)" if ar else "Auto-Remove Silences & Merge"),
            command=lambda: self._call_split_silences(True, True),
        )
        menu.add_command(
            label="✂️ " + ("حذف السكتات وتركها كمقاطع منفصلة" if ar else "Remove Silences (Separate Clips)"),
            command=lambda: self._call_split_silences(True, False),
        )
        menu.add_command(
            label="🔇 " + ("تقسيم السكتات وكتمها للمراجعة" if ar else "Split Silences for Review"),
            command=lambda: self._call_split_silences(False, False),
        )
        try:
            bx = self.btn_split_silence.winfo_rootx()
            by = self.btn_split_silence.winfo_rooty() + self.btn_split_silence.winfo_height()
            menu.tk_popup(bx, by)
        finally:
            menu.grab_release()

    # ------------------------------------------------------------------
    # O(1) Fast Playhead & Hover Updates (Zero Lag at 30-60 FPS!)
    # ------------------------------------------------------------------
    def _update_playhead_fast(self) -> bool:
        if (
            self._cached_metrics is None
            or self._playhead_line_id is None
            or self._playhead_cap_id is None
            or self._tc_text_id is None
            or not self.canvas.winfo_exists()
        ):
            return False
        tot_dur, tot_px, cached_scroll, cw, tracks_bottom_y = self._cached_metrics
        if abs(cached_scroll - self.scroll_px) > 0.5 or tot_dur <= 0:
            return False

        c = self.canvas
        px = self.HEADER_W + (self.playhead_sec / tot_dur) * tot_px - cached_scroll
        prec = "hundredth" if (tot_px / tot_dur) >= 120 else "tenth"
        tc_text = self._fmt_tc(self.playhead_sec, prec)
        if getattr(self, "_last_playhead_tc", None) != tc_text:
            self._last_playhead_tc = tc_text
            c.itemconfigure(self._tc_text_id, text=tc_text)
        if self.HEADER_W <= px <= cw:
            c.coords(self._playhead_line_id, px, 12, px, tracks_bottom_y)
            c.coords(
                self._playhead_cap_id,
                px - 7, 1, px + 7, 1, px + 7, 10, px, 17, px - 7, 10,
            )
            c.itemconfigure(self._playhead_line_id, state="normal")
            c.itemconfigure(self._playhead_cap_id, state="normal")
        else:
            c.itemconfigure(self._playhead_line_id, state="hidden")
            c.itemconfigure(self._playhead_cap_id, state="hidden")

        if getattr(self, "_snap_guide_line_id", None) is not None:
            if self._snap_guide_sec is not None:
                gx = self.HEADER_W + (self._snap_guide_sec / tot_dur) * tot_px - cached_scroll
                if self.HEADER_W <= gx <= cw:
                    c.coords(self._snap_guide_line_id, gx, self.RULER_H, gx, tracks_bottom_y)
                    c.itemconfigure(self._snap_guide_line_id, state="normal")
                else:
                    c.itemconfigure(self._snap_guide_line_id, state="hidden")
            else:
                c.itemconfigure(self._snap_guide_line_id, state="hidden")
        return True

    def _update_blade_preview_fast(self) -> bool:
        if (
            self._cached_metrics is None
            or self._blade_line_id is None
            or self._blade_box_id is None
            or self._blade_txt_id is None
            or not self.canvas.winfo_exists()
        ):
            return False
        tot_dur, tot_px, cached_scroll, cw, tracks_bottom_y = self._cached_metrics
        c = self.canvas
        if self.tool_mode != "blade" or self._hover_blade_sec is None or tot_dur <= 0:
            c.itemconfigure(self._blade_line_id, state="hidden")
            c.itemconfigure(self._blade_box_id, state="hidden")
            c.itemconfigure(self._blade_txt_id, state="hidden")
            return True

        bx = self.HEADER_W + (self._hover_blade_sec / tot_dur) * tot_px - cached_scroll
        if self.HEADER_W <= bx <= cw:
            prec = "hundredth" if (tot_px / tot_dur) >= 140 else "tenth"
            tc_str = f"✂️ {self._fmt_tc(self._hover_blade_sec, prec)}"
            box_w = max(72, len(tc_str) * 7 + 8)
            c.coords(self._blade_line_id, bx, self.RULER_H, bx, tracks_bottom_y)
            c.coords(self._blade_box_id, bx + 4, self.RULER_H + 2, bx + 4 + box_w, self.RULER_H + 19)
            c.coords(self._blade_txt_id, bx + 8, self.RULER_H + 10)
            c.itemconfigure(self._blade_txt_id, text=tc_str, state="normal")
            c.itemconfigure(self._blade_line_id, state="normal")
            c.itemconfigure(self._blade_box_id, state="normal")
        else:
            c.itemconfigure(self._blade_line_id, state="hidden")
            c.itemconfigure(self._blade_box_id, state="hidden")
            c.itemconfigure(self._blade_txt_id, state="hidden")
        return True

    def set_playhead(self, tl_sec: float, auto_follow: bool = False, notify: bool = False):
        tot = max(0.1, self.nle.total_duration)
        self.playhead_sec = max(0.0, min(tot, float(tl_sec or 0.0)))
        scrolled = False
        if auto_follow:
            vw, tot_px = self._viewport_metrics()
            px = (self.playhead_sec / tot) * tot_px
            margin_right = max(32.0, vw * 0.10)
            if px < self.scroll_px or px > self.scroll_px + vw - margin_right:
                new_sc = max(0.0, min(max(0.0, tot_px - vw), px - vw * 0.15))
                if abs(new_sc - self.scroll_px) > 1.0:
                    self.scroll_px = new_sc
                    scrolled = True
        if scrolled or not self._update_playhead_fast():
            self.redraw()
        if notify and callable(self.on_scrub):
            self.on_scrub(self.playhead_sec, True)

    # ------------------------------------------------------------------
    # Extreme Precision Zoom & Scroll Geometry (Up to 300 px/sec!)
    # ------------------------------------------------------------------
    def _max_zoom(self) -> float:
        cw = max(360, self.canvas.winfo_width())
        vw = max(180.0, float(cw - self.HEADER_W - 12))
        tot_dur = max(5.0, float(self.nle.total_duration or 10.0))
        # Guarantee up to ~300 pixels per second even on 1-2 hour videos!
        return max(100.0, min(5000.0, (tot_dur * 300.0) / vw))

    MIN_ZOOM = 0.25

    def _slider_to_zoom(self, s_val: float) -> float:
        s = max(0.0, min(100.0, float(s_val)))
        if s <= 15.0:
            return self.MIN_ZOOM * ((1.0 / self.MIN_ZOOM) ** (s / 15.0))
        return max(1.0, self._max_zoom() ** ((s - 15.0) / 85.0))

    def _zoom_to_slider(self, z_val: float) -> float:
        mz = self._max_zoom()
        z = max(self.MIN_ZOOM, min(mz, float(z_val)))
        if z < 1.0:
            return max(0.0, 15.0 * math.log(z / self.MIN_ZOOM) / math.log(1.0 / self.MIN_ZOOM))
        if abs(z - 1.0) <= 0.02:
            return 15.0
        return max(15.0, min(100.0, 15.0 + 85.0 * math.log(z) / max(1e-6, math.log(mz))))

    def _sync_zoom_ui_indicator(self):
        if hasattr(self, "lbl_zoom"):
            if self.zoom_factor < 1.0:
                z_txt = f"🔍{self.zoom_factor:.2f}x"
            elif self.zoom_factor < 10.0:
                z_txt = f"🔍{self.zoom_factor:.1f}x"
            else:
                z_txt = f"🔍{int(round(self.zoom_factor))}x"
            self.lbl_zoom.configure(text=z_txt)
        if hasattr(self, "zoom_scale") and not self._syncing_zoom_slider:
            self._syncing_zoom_slider = True
            try:
                self.zoom_scale.set(self._zoom_to_slider(self.zoom_factor))
            finally:
                self._syncing_zoom_slider = False

    def _viewport_metrics(self) -> Tuple[float, float]:
        cw = max(240, self.canvas.winfo_width())
        vw = max(100.0, float(cw - self.HEADER_W - 12))
        tot_px = max(40.0, vw * float(self.zoom_factor))
        max_scroll = max(0.0, tot_px - vw)
        if self.scroll_px > max_scroll:
            self.scroll_px = max_scroll
        return vw, tot_px

    def _sec_to_x(self, sec: float, tot_dur: float, tot_px: float) -> float:
        if tot_dur <= 0:
            return float(self.HEADER_W)
        return self.HEADER_W + (float(sec) / tot_dur) * tot_px - self.scroll_px

    def _x_to_sec(self, x: float) -> float:
        tot_dur = max(0.1, self.nle.total_duration)
        _vw, tot_px = self._viewport_metrics()
        rel_px = max(0.0, min(tot_px, (float(x) - self.HEADER_W) + self.scroll_px))
        return (rel_px / tot_px) * tot_dur

    def _on_zoom_slider(self, val):
        if self._syncing_zoom_slider:
            return
        new_z = self._slider_to_zoom(float(val))
        self._syncing_zoom_slider = True
        try:
            self._apply_zoom_around(new_z, anchor_sec=self.playhead_sec, center_in_view=True)
        finally:
            self._syncing_zoom_slider = False
        if hasattr(self, "lbl_zoom"):
            self.lbl_zoom.configure(
                text=f"🔍{self.zoom_factor:.2f}x" if self.zoom_factor < 1.0 else (f"🔍{self.zoom_factor:.1f}x" if self.zoom_factor < 10.0 else f"🔍{int(round(self.zoom_factor))}x")
            )

    def step_zoom(self, factor: float):
        mz = self._max_zoom()
        new_z = max(self.MIN_ZOOM, min(mz, self.zoom_factor * factor))
        self._apply_zoom_around(new_z, anchor_sec=self.playhead_sec, center_in_view=True)
        self._sync_zoom_ui_indicator()

    def zoom_to_cut(self):
        """Instant 1-click deep syllable/frame zoom (~200 px/sec) centered directly on the red playhead!"""
        tot_dur = max(0.5, self.nle.total_duration)
        vw, _ = self._viewport_metrics()
        target_z = min(self._max_zoom(), max(4.0, (tot_dur * 200.0) / max(120.0, vw)))
        self.zoom_factor = target_z
        new_tot_px = max(vw, vw * self.zoom_factor)
        playhead_px = (self.playhead_sec / tot_dur) * new_tot_px
        self.scroll_px = max(0.0, min(max(0.0, new_tot_px - vw), playhead_px - vw * 0.45))
        self._sync_zoom_ui_indicator()
        self.redraw()

    def zoom_fit(self):
        self.zoom_factor = 1.0
        self.scroll_px = 0.0
        self._sync_zoom_ui_indicator()
        self.redraw()

    def _apply_zoom_around(self, new_z: float, anchor_sec: Optional[float] = None, center_in_view: bool = False):
        tot_dur = max(0.1, self.nle.total_duration)
        if anchor_sec is None:
            anchor_sec = getattr(self, "playhead_sec", 0.0)
        anchor_sec = max(0.0, min(tot_dur, float(anchor_sec)))
        vw, old_tot_px = self._viewport_metrics()

        cur_screen_x = self._sec_to_x(anchor_sec, tot_dur, old_tot_px)

        # If center_in_view requested or anchor is outside/near viewport margins:
        # Keep anchor centered right in front of the user (vw * 0.50)!
        is_outside = (cur_screen_x < self.HEADER_W + 30) or (cur_screen_x > self.HEADER_W + vw - 30)
        if center_in_view or is_outside:
            target_screen_x = self.HEADER_W + (vw * 0.50)
        else:
            target_screen_x = cur_screen_x

        self.zoom_factor = max(self.MIN_ZOOM, min(self._max_zoom(), new_z))
        new_tot_px = max(40.0, vw * self.zoom_factor)
        desired_scroll = (anchor_sec / tot_dur) * new_tot_px - (target_screen_x - self.HEADER_W)
        max_sc = max(0.0, new_tot_px - vw)
        self.scroll_px = max(0.0, min(max_sc, desired_scroll))
        self.redraw()

    def _on_hscroll(self, *args):
        vw, tot_px = self._viewport_metrics()
        max_sc = max(0.0, tot_px - vw)
        if not args:
            return
        if args[0] == "moveto":
            frac = max(0.0, min(1.0, float(args[1])))
            self.scroll_px = min(max_sc, frac * tot_px)
        elif args[0] == "scroll":
            amt = int(args[1])
            kind = args[2] if len(args) > 2 else "units"
            step = vw * 0.6 if kind == "pages" else 55.0
            self.scroll_px = max(0.0, min(max_sc, self.scroll_px + amt * step))
        self.redraw()

    def _on_vscroll(self, *args):
        if not args:
            return
        ch = max(self.RULER_H + 20, self.canvas.winfo_height())
        avail_tracks_h = max(20, ch - self.RULER_H)
        tot_tracks_h = self.total_tracks_height
        max_v_sc = max(0.0, float(tot_tracks_h - avail_tracks_h))
        if max_v_sc <= 0:
            return

        cmd = args[0]
        if cmd == "moveto" and len(args) > 1:
            try:
                frac = float(args[1])
                self.v_scroll_px = max(0.0, min(max_v_sc, frac * tot_tracks_h))
            except ValueError:
                pass
        elif cmd == "scroll" and len(args) > 2:
            try:
                cnt = int(args[1])
                unit = args[2]
                if unit.startswith("page"):
                    delta = cnt * avail_tracks_h * 0.85
                else:
                    delta = cnt * 32.0
                self.v_scroll_px = max(0.0, min(max_v_sc, self.v_scroll_px + delta))
            except ValueError:
                pass
        self.redraw()

    def _on_hscroll_mousewheel(self, event):
        vw, tot_px = self._viewport_metrics()
        max_sc = max(0.0, tot_px - vw)
        delta_px = -65.0 if event.delta > 0 else 65.0
        self.scroll_px = max(0.0, min(max_sc, self.scroll_px + delta_px))
        self.redraw()

    def _is_zoom_wheel(self, event) -> bool:
        state = getattr(event, "state", 0)
        # Ctrl is 0x0004
        # Alt on Windows Tkinter: 0x20000 (131072) or 0x0080
        # NOTE: Do NOT use 0x0008 (NumLock) or 0x0020 (ScrollLock)!
        is_ctrl = bool(state & 0x0004)
        is_alt = bool((state & 0x20000) or (state & 0x0080))
        return is_ctrl or is_alt

    def _on_zoom_mousewheel(self, event):
        factor = 1.25 if event.delta > 0 else (1.0 / 1.25)
        new_z = max(self.MIN_ZOOM, min(self._max_zoom(), self.zoom_factor * factor))
        # Always focus on current playhead position ("المكان اللي أنا فيه") so it stays centered right in front of the user
        self._apply_zoom_around(new_z, anchor_sec=self.playhead_sec, center_in_view=True)
        self._sync_zoom_ui_indicator()

    def _on_plain_mousewheel(self, event):
        if self._is_zoom_wheel(event) or event.y <= self.RULER_H:
            self._on_zoom_mousewheel(event)
            return

        ch = max(self.RULER_H + 20, self.canvas.winfo_height())
        avail_tracks_h = max(20, ch - self.RULER_H)
        tot_tracks_h = self.total_tracks_height
        max_v_sc = max(0.0, float(tot_tracks_h - avail_tracks_h))

        is_shift = bool(event.state & 0x0001)
        # Vertical track scrolling if over headers or if there is vertical overflow and not Shift
        if event.x < self.HEADER_W or (max_v_sc > 0 and not is_shift):
            delta = -32.0 if event.delta > 0 else 32.0
            self.v_scroll_px = max(0.0, min(max_v_sc, getattr(self, "v_scroll_px", 0.0) + delta))
            self.redraw()
        else:
            vw, tot_px = self._viewport_metrics()
            max_sc = max(0.0, tot_px - vw)
            delta_px = -65.0 if event.delta > 0 else 65.0
            self.scroll_px = max(0.0, min(max_sc, self.scroll_px + delta_px))
            self.redraw()

    def _on_mousewheel(self, event):
        self._on_plain_mousewheel(event)

    def _on_canvas_key(self, event):
        k = (event.keysym or "").lower()
        kc = getattr(event, "keycode", 0)
        ctrl = bool(event.state & 0x0004)
        shift = bool(event.state & 0x0001)

        is_b = (kc == 66) or (k in ("b", "arabic_laa", "arabic_lam_alef", "\u0644\u0627", "\u0644"))
        is_s = (kc == 83) or (k in ("s", "arabic_seen", "seen", "\u0633"))
        is_a = (kc == 65) or (k in ("a", "arabic_sheen", "sheen", "\u0634"))
        is_d = (kc == 68) or (k in ("d", "arabic_yeh", "yeh", "\u064a"))
        is_c = (kc == 67) or (k in ("c", "arabic_hamza_on_ya", "hamza_on_ya", "\u0626"))
        is_v = (kc == 86) or (k in ("v", "arabic_ra", "ra", "\u0631"))
        is_n = (kc == 78) or (k in ("n", "arabic_noon", "noon", "\u0646"))
        is_z = (kc == 90) or (k in ("z", "arabic_yeh_hamzaabove", "yeh_hamzaabove", "\u0626"))
        is_y = (kc == 89) or (k in ("y", "arabic_ghain", "ghain", "\u063a"))

        # Undo / Redo shortcuts on timeline
        if ctrl and ((shift and is_z) or is_y):
            self.do_redo()
            return "break"
        if ctrl and is_z:
            self.do_undo()
            return "break"

        if ctrl and is_c:
            self.copy_selected()
            return "break"
        if ctrl and is_v:
            self.paste_at_playhead()
            return "break"
        if ctrl and is_a:
            self.select_all_items()
            return "break"
        if ctrl and is_b:
            self.split_at_playhead()
            return "break"
        if not ctrl and is_b:
            self.set_tool_mode("blade")
            return "break"
        if not ctrl and is_n:
            self.toggle_snapping()
            return "break"
        if k == "delete" or kc == 46:
            self.delete_selected(ripple=True)
            return "break"
        if k == "backspace" or kc == 8:
            self.delete_selected(ripple=False)
            return "break"

        if k in ("left", "right") or kc in (37, 39):
            app = self._get_app()
            if app and hasattr(app, "_handle_studio_arrow_key"):
                if app._handle_studio_arrow_key(event) == "break":
                    return "break"
            alt_held = bool(event.state & 0x20000) if sys.platform.startswith("win") else bool(event.state & 0x0008)
            step = 10.0 if alt_held else (5.0 if shift else (0.1 if ctrl else 1.0))
            delta = -step if (k == "left" or kc == 37) else step
            if app and hasattr(app, "seek_relative"):
                app.seek_relative(delta)
                return "break"

        # Playback speed & transport controls (A, S, D, Space)
        if not ctrl:
            if is_a:
                cb = getattr(self, "on_speed_step_request", None)
                if cb and callable(cb):
                    cb(-1)
                    return "break"
                app = getattr(self, "master", None)
                while app:
                    if hasattr(app, "adjust_playback_speed_step"):
                        app.adjust_playback_speed_step(-1)
                        return "break"
                    app = getattr(app, "master", None)
            elif is_s or k == "space" or kc == 32:
                cb = getattr(self, "on_play_pause_request", None)
                if cb and callable(cb):
                    cb()
                    return "break"
                app = getattr(self, "master", None)
                while app:
                    if hasattr(app, "toggle_play_pause"):
                        app.toggle_play_pause()
                        return "break"
                    app = getattr(app, "master", None)
            elif is_d:
                cb = getattr(self, "on_speed_step_request", None)
                if cb and callable(cb):
                    cb(1)
                    return "break"
                app = getattr(self, "master", None)
                while app:
                    if hasattr(app, "adjust_playback_speed_step"):
                        app.adjust_playback_speed_step(1)
                        return "break"
                    app = getattr(app, "master", None)

    # ------------------------------------------------------------------
    # Actions: Split, Delete, Duplicate, Undo, Redo
    # ------------------------------------------------------------------
    def split_at_playhead(self):
        app = self._get_app()
        if app and app._is_playing():
            app.pause_playback()
        ar = self._is_ar()
        if self.selected_ref and (self.selected_ref[0] in ("V2", "V3", "V4") or self.selected_ref[0].startswith(("TXT", "MED", "LOG"))):
            tk_key, idx = self.selected_ref
            if bool(hasattr(self.nle, "is_track_locked") and self.nle.is_track_locked(tk_key)):
                self.show_hud_toast("🔒 المسار مقفول ضد التقسيم (إلغاء القفل أولاً)" if ar else "🔒 Track is locked against splitting")
                return
            new_idx = self.nle.split_overlay_at(tk_key, idx, self.playhead_sec)
            if new_idx is not None:
                self.selected_ref = (tk_key, new_idx)
                self.selected_items = {self.selected_ref}
                self.on_select(self.selected_ref)
                self.on_modified()
                self.redraw()
                return

        if bool(hasattr(self.nle, "is_track_locked") and self.nle.is_track_locked("V1")):
            self.show_hud_toast("🔒 مسار الفيديو الرئيسي مقفول (إلغاء القفل أولاً للقص)" if ar else "🔒 Video track is locked (unlock first to split)")
            return

        new_c = self.nle.split_clip_at(self.playhead_sec)
        if new_c is not None:
            self.selected_ref = ("clip", new_c)
            self.selected_items = {self.selected_ref}
            self.on_select(self.selected_ref)
            self.on_modified()
            self.redraw()

    def delete_selected(self, ripple: Optional[bool] = None):
        ar = self._is_ar()
        if getattr(self, "_selected_ruler_kf", None) is not None:
            _kt, k_kind, k_cidx, k_lt, k_ch, _k_chs = self._selected_ruler_kf
            self._selected_ruler_kf = None
            self._delete_ruler_keyframe(k_kind, k_cidx, k_lt, ch_name=k_ch)
            self.show_hud_toast("🗑️ تم حذف نقطة الحركة المحددة" if ar else "🗑️ Selected keyframe deleted")
            return
        targets = set(self.selected_items) if self.selected_items else (set([self.selected_ref]) if self.selected_ref else set())
        if not targets:
            return
        unlocked_targets = {it for it in targets if not self._is_item_track_locked(it)}
        if not unlocked_targets:
            self.show_hud_toast("🔒 لا يمكن الحذف: كافة العناصر المحددة تقع ضمن مسارات مقفولة" if ar else "🔒 Cannot delete: selected items are on locked tracks")
            return
        targets = unlocked_targets

        # Check if any target is an animation rectangle:
        anim_targets = [it for it in targets if len(it) == 3 and it[0] in ("anim_in", "anim_out")]
        if anim_targets:
            self.nle.push_undo()
            for anim_side, tkey, idx in anim_targets:
                t_list = self.nle.get_track_list(tkey)
                if 0 <= idx < len(t_list):
                    t_list[idx][anim_side] = "none"
                    side_lbl = "حركة الدخول" if anim_side == "anim_in" else "حركة الخروج"
                    self.show_hud_toast(f"🗑️ تم حذف {side_lbl} بنجاح" if ar else f"🗑️ Removed {anim_side} animation successfully")
                self.selected_ref = (tkey, idx)
                self.selected_items = {self.selected_ref}
            self.on_modified()
            self._sync_selection_refs()
            app = self._get_app()
            if app:
                if hasattr(app, "_save_settings"):
                    app._save_settings()
                if hasattr(app, "_update_inspector_properties"):
                    app._update_inspector_properties()
                if hasattr(app, "_render_player_studio_canvas"):
                    app._render_player_studio_canvas()
            self.redraw()
            return

        do_ripple = self.nle.ripple_mode if ripple is None else bool(ripple)
        self.nle.push_undo()
        by_track: Dict[str, List[int]] = {}
        clip_indices: List[int] = []
        for it in targets:
            if len(it) != 2:
                continue
            kind, idx = it
            if kind in ("clip", "V1_clip"):
                clip_indices.append(idx)
            elif kind == "A1_clip":
                if 0 <= idx < len(self.nle.clips):
                    self.nle.clips[idx]["muted"] = True
                    self.nle.clips[idx]["volume"] = 0.0
                    self.show_hud_toast("🔇 تم كتم/حذف صوت المقطع المحدد" if ar else "🔇 Muted/deleted audio for selected clip")
            else:
                by_track.setdefault(kind, []).append(idx)

        # Delete overlays from highest index to lowest
        for tkey, idx_list in by_track.items():
            t_list = self.nle.get_track_list(tkey)
            for idx in sorted(set(idx_list), reverse=True):
                if 0 <= idx < len(t_list):
                    t_list.pop(idx)

        # Delete clips from highest index to lowest
        deleted_count = 0
        for c_idx in sorted(set(clip_indices), reverse=True):
            if 0 <= c_idx < len(self.nle.clips):
                if len(self.nle.clips) > 1:
                    removed = self.nle.clips.pop(c_idx)
                    removed_dur = float(removed.get("tl_dur", 0.0))
                    removed_start = float(removed.get("tl_start", 0.0))
                    deleted_count += 1
                    if do_ripple and removed_dur > 0:
                        for j in range(c_idx, len(self.nle.clips)):
                            self.nle.clips[j]["tl_start"] = round(max(0.0, float(self.nle.clips[j].get("tl_start", 0.0)) - removed_dur), 3)

                        new_tot = self.nle.total_duration
                        for track_list in (self.nle.media_items, self.nle.text_items, self.nle.logo_items):
                            for it in track_list:
                                if it.get("full_duration", False):
                                    continue
                                s = float(it.get("start_sec", 0.0))
                                e = float(it.get("end_sec", 5.0))
                                if s >= removed_start + removed_dur:
                                    it["start_sec"] = round(max(0.0, s - removed_dur), 2)
                                    it["end_sec"] = round(max(it["start_sec"] + 0.3, e - removed_dur), 2)
                                elif e > removed_start:
                                    it["end_sec"] = round(min(new_tot, max(s + 0.3, e - min(removed_dur, e - removed_start))), 2)

        self.nle.recompute_timeline(pack_gaps=False)
        self.selected_items.clear()
        self.selected_clip_indices.clear()
        self.selected_ref = ("clip", 0) if self.nle.clips else None
        self.playhead_sec = min(self.playhead_sec, self.nle.total_duration)
        if deleted_count > 0:
            if do_ripple:
                self.show_hud_toast("🗑️ تم حذف المقطع وضم التايم لاين (Ripple Delete)" if ar else "🗑️ Ripple Delete (Timeline closed)")
            else:
                self.show_hud_toast("🗑️ تم حذف المقطع وترك مكانه فارغاً (Lift Delete)" if ar else "🗑️ Lift Delete (Gap preserved)")
        self.on_select(self.selected_ref)
        self.on_modified()
        self.redraw()

    def duplicate_selected(self):
        targets = set(self.selected_items) if self.selected_items else (set([self.selected_ref]) if self.selected_ref else set())
        if not targets:
            return
        targets = {(it[1], it[2]) if len(it) == 3 else it for it in targets}
        self.nle.push_undo()
        new_targets = set()
        # Duplicate overlay items
        for kind, idx in sorted(targets, key=lambda x: (x[0], -x[1])):
            if kind not in ("clip", "V1_clip", "A1_clip"):
                t_list = self.nle.get_track_list(kind)
                if 0 <= idx < len(t_list):
                    orig = t_list[idx]
                    dup = copy.deepcopy(orig)
                    dup["id"] = self.nle.next_id(kind.lower())
                    if dup.get("full_duration", False):
                        dup["full_duration"] = False
                        dup["start_sec"] = round(self.playhead_sec, 2)
                        dup["end_sec"] = round(self.playhead_sec + 5.0, 2)
                    else:
                        dur = max(0.8, float(dup.get("end_sec", 5.0)) - float(dup.get("start_sec", 0.0)))
                        ns = float(dup.get("end_sec", 5.0)) + 0.2
                        dup["start_sec"] = round(ns, 2)
                        dup["end_sec"] = round(ns + dur, 2)
                    t_list.append(dup)
                    new_targets.add((kind, len(t_list) - 1))
            else:
                new_i = self.nle.duplicate_clip(idx)
                if new_i is not None:
                    new_targets.add((kind, new_i))

        if new_targets:
            self.selected_items = new_targets
            self._sync_selection_refs()
        self.on_modified()
        self.redraw()

    def copy_selected(self):
        """Copies all currently selected clips and overlay items into internal clipboard."""
        targets = set(self.selected_items) if self.selected_items else (set([self.selected_ref]) if self.selected_ref else set())
        if not targets:
            self.show_hud_toast("⚠️ لا يوجد عناصر محددة لنسخها" if self._is_ar() else "⚠️ No items selected to copy")
            return
        targets = {(it[1], it[2]) if len(it) == 3 else it for it in targets}
        items = []
        for kind, idx in sorted(targets, key=lambda x: (x[0], x[1])):
            if kind in ("clip", "V1_clip", "A1_clip"):
                if 0 <= idx < len(self.nle.clips):
                    c = copy.deepcopy(self.nle.clips[idx])
                    s = float(c.get("tl_start", 0.0))
                    e = float(c.get("tl_end", s + 1.0))
                    items.append({"kind": kind, "orig_idx": idx, "start": s, "end": e, "data": c})
            else:
                t_list = self.nle.get_track_list(kind)
                if 0 <= idx < len(t_list):
                    it = copy.deepcopy(t_list[idx])
                    s = float(it.get("start_sec", 0.0))
                    e = float(it.get("end_sec", s + 3.0))
                    items.append({"kind": kind, "orig_idx": idx, "start": s, "end": e, "data": it})
        if not items:
            return
        self._clipboard_base_start = min(it["start"] for it in items)
        self._clipboard_items = items
        ar = self._is_ar()
        cnt = len(items)
        self.show_hud_toast(f"📋 تم نسخ {cnt} عنصر (اضغط Ctrl+V للصق عند المؤشر)" if ar else f"📋 Copied {cnt} item(s) (Press Ctrl+V to paste at playhead)")

    def paste_at_playhead(self):
        """Pastes clipboard clips and overlays starting at the current playhead position preserving relative timing."""
        if not getattr(self, "_clipboard_items", None):
            self.show_hud_toast("⚠️ الحافظة فارغة! حدد عنصراً واضغط Ctrl+C أولاً" if self._is_ar() else "⚠️ Clipboard is empty! Select an item and press Ctrl+C first")
            return
        # Check locked tracks
        v1_locked = bool(hasattr(self.nle, "is_track_locked") and self.nle.is_track_locked("V1"))
        valid_items = [it for it in self._clipboard_items if not (it["kind"] in ("clip", "V1_clip", "A1_clip") and v1_locked) and not (it["kind"] not in ("clip", "V1_clip", "A1_clip") and hasattr(self.nle, "is_track_locked") and self.nle.is_track_locked(it["kind"]))]
        if not valid_items:
            self.show_hud_toast("🔒 لا يمكن اللصق: كافة المسارات المستهدفة مقفولة" if self._is_ar() else "🔒 Cannot paste: destination tracks are locked")
            return

        self.nle.push_undo()
        dest_time = max(0.0, round(self.playhead_sec, 3))
        new_targets = set()

        # 1. Paste clips (if V1 not locked)
        clip_copies = [it for it in self._clipboard_items if it["kind"] in ("clip", "V1_clip", "A1_clip")] if not v1_locked else []
        for it in clip_copies:
            c_data = copy.deepcopy(it["data"])
            c_data["id"] = self.nle.next_id("clip") if hasattr(self.nle, "next_id") else f"c_{len(self.nle.clips) + 1}"
            b_name = c_data.get("name", "Clip").split(" #")[0].replace(" (Copy)", "")
            c_data["name"] = f"{b_name} (Copy)"
            c_data.pop("custom_name", None)
            rel_s = it["start"] - self._clipboard_base_start
            want_s = max(0.0, round(dest_time + rel_s, 3))
            dur = max(0.08, float(it["end"] - it["start"]))
            c_data["tl_start"] = want_s
            c_data["tl_dur"] = dur
            c_data["tl_end"] = round(want_s + dur, 3)

            others = list(self.nle.clips)
            insert_pos = 0
            for oc in others:
                oc_mid = float(oc.get("tl_start", 0.0)) + float(oc.get("tl_dur", 1.0)) * 0.5
                if want_s > oc_mid:
                    insert_pos += 1
                else:
                    break
            new_order = others[:insert_pos] + [c_data] + others[insert_pos:]
            running_end = round(want_s + dur, 3)
            for j in range(insert_pos + 1, len(new_order)):
                nc = new_order[j]
                ns = float(nc.get("tl_start", 0.0))
                nd = float(nc.get("tl_dur", 1.0))
                if ns < running_end:
                    nc["tl_start"] = round(running_end, 3)
                    running_end = round(running_end + nd, 3)
                else:
                    running_end = round(ns + nd, 3)
            self.nle.clips = new_order
            self.nle.recompute_timeline(pack_gaps=False)

            for ci, cl in enumerate(self.nle.clips):
                if cl["id"] == c_data["id"]:
                    new_targets.add(("clip", ci))
                    break

        # 2. Paste overlay items (skip locked tracks)
        for it in self._clipboard_items:
            kind = it["kind"]
            if kind in ("clip", "V1_clip", "A1_clip") or (hasattr(self.nle, "is_track_locked") and self.nle.is_track_locked(kind)):
                continue
            data = copy.deepcopy(it["data"])
            data["id"] = self.nle.next_id(kind.lower()) if hasattr(self.nle, "next_id") else f"{kind}_{len(self.nle.get_track_list(kind)) + 1}"
            rel_s = it["start"] - self._clipboard_base_start
            dur = max(0.2, float(it["end"] - it["start"]))
            new_s = max(0.0, round(dest_time + rel_s, 2))
            data["start_sec"] = new_s
            data["end_sec"] = round(new_s + dur, 2)
            if data.get("full_duration", False):
                data["full_duration"] = False
            t_list = self.nle.get_track_list(kind)
            t_list.append(data)
            new_targets.add((kind, len(t_list) - 1))

        if new_targets:
            self.selected_items = new_targets
            self._sync_selection_refs()

        self.on_modified()
        self.redraw()
        ar = self._is_ar()
        cnt = len(new_targets)
        self.show_hud_toast(f"📋 تم لصق {cnt} عنصر عند المؤشر ({dest_time:.1f}s)" if ar else f"📋 Pasted {cnt} item(s) at playhead ({dest_time:.1f}s)")
        app = getattr(self, "parent", None)
        while app and not hasattr(app, "_refresh_master_export_summary"):
            app = getattr(app, "parent", None)
        if app and hasattr(app, "_refresh_master_export_summary"):
            app._refresh_master_export_summary()

    def open_shortcuts_guide(self):
        """Opens the comprehensive shortcuts & app instructions modal dialog."""
        app = getattr(self, "parent", None)
        while app and not hasattr(app, "open_shortcuts_guide_dialog"):
            app = getattr(app, "parent", None)
        if app and hasattr(app, "open_shortcuts_guide_dialog"):
            app.open_shortcuts_guide_dialog()
        else:
            from ui_dialogs.shortcuts_guide_dialog import ShortcutsGuideDialog
            ShortcutsGuideDialog(self.winfo_toplevel(), is_ar=self._is_ar())

    def do_undo(self):
        if hasattr(self, "on_undo_request") and callable(self.on_undo_request):
            if self.on_undo_request():
                return
        if self.nle.undo():
            self.selected_ref = ("clip", 0) if self.nle.clips else None
            self.playhead_sec = min(self.playhead_sec, self.nle.total_duration)
            self.on_select(self.selected_ref)
            self.on_modified()
            self.redraw()

    def do_redo(self):
        if hasattr(self, "on_redo_request") and callable(self.on_redo_request):
            if self.on_redo_request():
                return
        if self.nle.redo():
            self.selected_ref = ("clip", 0) if self.nle.clips else None
            self.playhead_sec = min(self.playhead_sec, self.nle.total_duration)
            self.on_select(self.selected_ref)
            self.on_modified()
            self.redraw()

    def show_hud_toast(self, text: str):
        if hasattr(self, "lbl_hud_toast"):
            self.lbl_hud_toast.configure(text=text)
            self.after(2600, lambda: self.lbl_hud_toast.configure(text="") if hasattr(self, "lbl_hud_toast") else None)

    # ------------------------------------------------------------------
    # Transition Placement & Drag/Drop Engine
    # ------------------------------------------------------------------
    def _get_app(self):
        curr = self
        for _ in range(8):
            if hasattr(curr, "video_branding_config") and hasattr(curr, "push_app_undo"):
                return curr
            curr = getattr(curr, "parent", getattr(curr, "master", None))
            if curr is None:
                break
        return None

    def _get_transitions_config(self) -> Dict[str, Any]:
        app = self._get_app()
        if app and hasattr(app, "video_branding_config"):
            tc = app.video_branding_config.get("transitions_config")
            if not isinstance(tc, dict):
                tc = dict(DEFAULT_TRANSITIONS_CONFIG)
                app.video_branding_config["transitions_config"] = tc
            return tc
        return {}

    def _sync_and_redraw_transitions(self):
        app = self._get_app()
        if app:
            if hasattr(app, "_save_settings"):
                app._save_settings()
            if hasattr(app, "refresh_video_transitions_panel"):
                app.refresh_video_transitions_panel()
            if hasattr(app, "_refresh_master_export_summary"):
                app._refresh_master_export_summary()
        self.redraw()

    def _hit_test_cut_seam(self, mx: float, my: float, tol: float = 16.0) -> Optional[Tuple[int, float, bool, str, float]]:
        """Returns (cut_idx, cut_x, has_cut_trans, t_key, t_dur) or None."""
        for cut_idx, cut_x, v1_y0, v1_y1, a1_y1, has_trans, t_key, t_dur in self._cut_hit_boxes:
            if (v1_y0 - 4) <= my <= (a1_y1 + 4) and abs(mx - cut_x) <= tol:
                return (cut_idx, cut_x, has_trans, t_key, t_dur)
        return None

    def _find_nearest_cut_seam(self, mx: float, my: float, tolerance_px: float = 32.0) -> Optional[int]:
        v1_y0, _ = self._track_y_bounds("V1")
        _, a1_y1 = self._track_y_bounds("A1")
        if not (v1_y0 - 15 <= my <= a1_y1 + 15):
            return None
        best_d = tolerance_px
        best_idx = None
        for cut_idx, cut_x, *_rest in self._cut_hit_boxes:
            d = abs(mx - cut_x)
            if d < best_d:
                best_d = d
                best_idx = cut_idx
        return best_idx

    def _clear_trans_guides(self):
        if self._trans_guide_ids:
            for gid in self._trans_guide_ids:
                try:
                    self.canvas.delete(gid)
                except Exception:
                    pass
            self._trans_guide_ids.clear()

    def assign_transition_to_cut(self, cut_idx: int, trans_key: str, dur: float):
        if len(self.nle.clips) <= 1:
            ar = self._is_ar()
            self.show_hud_toast("⚠️ لا توجد تقطيعات في الفيديو (قسّم الفيديو بـ Ctrl+B أولاً)" if ar else "⚠️ No cuts in video (split with Ctrl+B first)")
            return
        tc = self._get_transitions_config()
        tc["enabled"] = True
        tc["apply_to_all"] = False
        if "clip_transitions" not in tc or not isinstance(tc["clip_transitions"], dict):
            tc["clip_transitions"] = {}
        tc["clip_transitions"][str(cut_idx)] = {
            "transition": trans_key,
            "duration": round(float(dur), 2)
        }
        app = self._get_app()
        if app and hasattr(app, "push_app_undo"):
            info = get_transition_info(trans_key)
            name = info.get("label_ar") if self._is_ar() else info.get("label_en")
            app.push_app_undo(f"وضع انتقال {name} على القطع #{cut_idx+1}", f"Set transition on cut #{cut_idx+1}")
        self._sync_and_redraw_transitions()

    def remove_transition_from_cut(self, cut_idx: int):
        tc = self._get_transitions_config()
        clip_map = tc.get("clip_transitions", {})
        if str(cut_idx) in clip_map:
            del clip_map[str(cut_idx)]
        if int(cut_idx) in clip_map:
            del clip_map[int(cut_idx)]
        if not clip_map and not tc.get("apply_to_all", False):
            tc["enabled"] = False
        app = self._get_app()
        if app and hasattr(app, "push_app_undo"):
            app.push_app_undo(f"إزالة الانتقال من القطع #{cut_idx+1}", f"Remove transition from cut #{cut_idx+1}")
        self._sync_and_redraw_transitions()
        msg = f"تمت إزالة الانتقال من القطع #{cut_idx+1} (قطع مباشر)" if self._is_ar() else f"Transition removed from cut #{cut_idx+1}"
        self.show_hud_toast(msg)

    def heal_cut_seam(self, cut_idx: int):
        """Merges two contiguous untouched clips back into one (Through Edit healing)."""
        ar = self._is_ar()
        if not hasattr(self.nle, "can_heal_cut") or not hasattr(self.nle, "heal_cut"):
            return
        can_heal, reason = self.nle.can_heal_cut(cut_idx)
        if not can_heal:
            self.show_hud_toast(f"⚠️ {reason}" if ar else f"⚠️ Cannot heal cut: {reason}")
            return

        app = self._get_app()
        if app and hasattr(app, "push_app_undo"):
            app.push_app_undo(f"لحام القطع #{cut_idx+1} (دمج المقطعين)", f"Heal cut #{cut_idx+1}")

        success = self.nle.heal_cut(cut_idx)
        if not success:
            self.show_hud_toast("⚠️ تعذر لحام القطع" if ar else "⚠️ Failed to heal cut")
            return

        # Clean up and shift transitions down
        tc = self._get_transitions_config()
        clip_map = tc.get("clip_transitions", {})
        new_clip_map = {}
        for k, v in clip_map.items():
            try:
                k_int = int(k)
                if k_int < cut_idx:
                    new_clip_map[str(k_int)] = v
                elif k_int > cut_idx:
                    new_clip_map[str(k_int - 1)] = v
            except ValueError:
                pass
        tc["clip_transitions"] = new_clip_map
        if not new_clip_map and not tc.get("apply_to_all", False):
            tc["enabled"] = False

        # Selection fix
        if self.selected_ref and self.selected_ref[0] in ("clip", "V1_clip", "A1_clip"):
            sel_idx = self.selected_ref[1]
            if sel_idx >= cut_idx + 1:
                new_sel_idx = max(cut_idx, sel_idx - 1)
                self.selected_ref = (self.selected_ref[0], new_sel_idx)
                self.selected_items = {self.selected_ref}
            elif sel_idx == cut_idx:
                self.selected_items = {self.selected_ref}
            if self.on_select:
                self.on_select(self.selected_ref)

        if app and hasattr(app, "active_playback_clip_idx"):
            if app.active_playback_clip_idx > cut_idx:
                app.active_playback_clip_idx = max(0, app.active_playback_clip_idx - 1)

        self._sync_and_redraw_transitions()
        self.redraw()

        if app:
            if hasattr(app, "_save_settings"):
                app._save_settings()
            if hasattr(app, "_refresh_master_export_summary"):
                app._refresh_master_export_summary()
            if hasattr(app, "_update_inspector_properties"):
                app._update_inspector_properties()
            if hasattr(app, "_render_player_studio_canvas"):
                app._ready_composed_video = None
                app._render_player_studio_canvas()

        toast_msg = (
            f"🔗 تم لحام القطع #{cut_idx+1} بنجاح"
            if ar else
            f"🔗 Cut #{cut_idx+1} healed successfully"
        )
        self.show_hud_toast(toast_msg)

    def _show_cut_transition_menu(self, event, cut_idx: int, has_trans: bool, t_key: str, t_dur: float):
        ar = self._is_ar()
        menu = self._create_dark_menu()
        app = self._get_app()
        cur_k = "smoothleft"
        cur_dur = 0.5
        if app and hasattr(app, "_studio_trans_map") and hasattr(app, "trans_preset_var"):
            cur_disp = app.trans_preset_var.get()
            cur_k = app._studio_trans_map.get(cur_disp, "smoothleft")
            try:
                cur_dur = float(app.trans_dur_var.get())
            except Exception:
                cur_dur = 0.5

        # ----------------- Through Edit / Heal Cut -----------------
        can_heal, heal_reason = self.nle.can_heal_cut(cut_idx) if hasattr(self.nle, "can_heal_cut") else (False, "")
        if can_heal:
            menu.add_command(
                label="🔗 " + ("لحام القطع" if ar else "Heal Cut"),
                command=lambda: self.heal_cut_seam(cut_idx),
                font=("Segoe UI", 9, "bold"),
            )
            menu.add_separator()
        else:
            menu.add_command(
                label="🔗 " + (f"لحام القطع غير متاح ({heal_reason})" if ar else f"Heal Cut Unavailable ({heal_reason})"),
                state="disabled",
            )
            menu.add_separator()

        if has_trans:
            info = get_transition_info(t_key)
            name = info.get("label_ar") if ar else info.get("label_en")
            icon = info.get("icon", "✨")
            menu.add_command(
                label=f"{icon} {name} ({t_dur:.2f} ث)",
                state="disabled",
            )
            menu.add_separator()
            menu.add_command(
                label="📂 " + ("تغيير الانتقال..." if ar else "Change Transition..."),
                command=lambda: self._open_trans_dialog_for_cut(cut_idx),
            )
            menu.add_command(
                label="⚡ " + ("المدة: 0.3 ثانية" if ar else "Duration: 0.3s"),
                command=lambda: self.assign_transition_to_cut(cut_idx, t_key, 0.30),
            )
            menu.add_command(
                label="🎬 " + ("المدة: 0.5 ثانية" if ar else "Duration: 0.5s"),
                command=lambda: self.assign_transition_to_cut(cut_idx, t_key, 0.50),
            )
            menu.add_command(
                label="🌊 " + ("المدة: 1.0 ثانية" if ar else "Duration: 1.0s"),
                command=lambda: self.assign_transition_to_cut(cut_idx, t_key, 1.00),
            )
            menu.add_separator()
            menu.add_command(
                label="❌ " + ("إزالة الانتقال" if ar else "Remove Transition"),
                command=lambda: self.remove_transition_from_cut(cut_idx),
            )
            menu.add_command(
                label="🌐 " + ("تطبيق على كافة الفواصل" if ar else "Apply to All Cuts"),
                command=lambda: self._apply_trans_to_all_cuts(t_key, t_dur),
            )
        else:
            cur_info = get_transition_info(cur_k)
            c_name = cur_info.get("label_ar") if ar else cur_info.get("label_en")
            c_icon = cur_info.get("icon", "✨")
            menu.add_command(
                label="🎬 " + (f"فاصل #{cut_idx+1}" if ar else f"Cut #{cut_idx+1}"),
                state="disabled",
            )
            menu.add_separator()
            menu.add_command(
                label=f"✨ " + (f"وضع الانتقال الحالي ({c_name})" if ar else f"Place Current ({c_name})"),
                command=lambda: self.assign_transition_to_cut(cut_idx, cur_k, cur_dur),
            )
            menu.add_command(
                label="📂 " + ("مكتبة الانتقالات..." if ar else "Transitions Library..."),
                command=lambda: self._open_trans_dialog_for_cut(cut_idx),
            )

        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _open_trans_dialog_for_cut(self, cut_idx: int):
        app = self._get_app()
        if app and hasattr(app, "open_video_transitions_dialog"):
            app.open_video_transitions_dialog(target_cut_index=cut_idx)
        else:
            from ui_dialogs.video_transition_dialog import VideoTransitionDialog
            dlg = VideoTransitionDialog(self, target_cut_index=cut_idx)
            dlg.wait_window()
            self._sync_and_redraw_transitions()

    def _apply_trans_to_all_cuts(self, trans_key: str, dur: float):
        tc = self._get_transitions_config()
        tc["enabled"] = True
        tc["default_transition"] = trans_key
        tc["default_duration"] = round(float(dur), 2)
        tc["apply_to_all"] = True
        tc["clip_transitions"] = {}
        app = self._get_app()
        if app and hasattr(app, "push_app_undo"):
            app.push_app_undo("تطبيق الانتقال على كل التقطيعات", "Apply transition to all cuts")
        self._sync_and_redraw_transitions()
        msg = "تم تطبيق الانتقال على جميع تقطيعات التايم لاين" if self._is_ar() else "Applied transition to all cuts"
        self.show_hud_toast(msg)

    def on_external_trans_drag_hover(self, root_x: int, root_y: int, key: str, dur: float):
        if not self.canvas.winfo_exists():
            return
        cx = root_x - self.canvas.winfo_rootx()
        cy = root_y - self.canvas.winfo_rooty()
        cw = max(240, self.canvas.winfo_width())
        ch = max(self.total_canvas_height, self.canvas.winfo_height())

        self._clear_trans_guides()
        if cx < self.HEADER_W or cx > cw or cy < self.RULER_H or cy > ch:
            return

        cut_idx = self._find_nearest_cut_seam(cx, cy, tolerance_px=36.0)
        c = self.canvas
        v1_y0, _ = self._track_y_bounds("V1")
        _, a1_y1 = self._track_y_bounds("A1")

        if cut_idx is not None:
            cut_x = None
            for idx, kx, *_ in self._cut_hit_boxes:
                if idx == cut_idx:
                    cut_x = kx
                    break
            if cut_x is not None:
                lid = c.create_line(cut_x, self.RULER_H, cut_x, a1_y1, fill="#00e5ff", width=3)
                lbl_txt = f"🟢 إفلات لوضع الانتقال على القطع #{cut_idx+1}" if self._is_ar() else f"🟢 Drop on Cut #{cut_idx+1}"
                bid = c.create_rectangle(cut_x - 72, v1_y0 + 6, cut_x + 72, v1_y0 + 26, fill="#0d2d1f", outline="#00e5ff", width=2)
                tid = c.create_text(cut_x, v1_y0 + 16, text=lbl_txt, fill="#b7f5cb", font=("Segoe UI", 8, "bold"))
                self._trans_guide_ids.extend([lid, bid, tid])
        else:
            lid = c.create_line(cx, v1_y0, cx, a1_y1, fill="#ff4d4f", width=2, dash=(4, 2))
            lbl_txt = "🚫 لا يوجد قطع هنا" if self._is_ar() else "🚫 No cut here"
            bid = c.create_rectangle(cx - 52, v1_y0 + 6, cx + 52, v1_y0 + 26, fill="#381014", outline="#ff4d4f", width=1)
            tid = c.create_text(cx, v1_y0 + 16, text=lbl_txt, fill="#ffa39e", font=("Segoe UI", 8, "bold"))
            self._trans_guide_ids.extend([lid, bid, tid])

    def on_external_trans_drag_drop(self, root_x: int, root_y: int, key: str, dur: float):
        self._clear_trans_guides()
        if not self.canvas.winfo_exists():
            return
        cx = root_x - self.canvas.winfo_rootx()
        cy = root_y - self.canvas.winfo_rooty()
        cw = max(240, self.canvas.winfo_width())
        ch = max(self.total_canvas_height, self.canvas.winfo_height())
        ar = self._is_ar()

        if len(self.nle.clips) <= 1:
            msg = "⚠️ لا توجد تقطيعات في التايم لاين حالياً!\nيجب تقسيم الفيديو أولاً (Ctrl+B) لإضافة انتقال." if ar else "⚠️ No cuts on timeline! Split video first with Ctrl+B."
            self.show_hud_toast(msg)
            return

        if cx < self.HEADER_W or cx > cw or cy < self.RULER_H or cy > ch:
            msg = "⚠️ تم الإفلات خارج التايم لاين - لم يتم إضافة شيء" if ar else "⚠️ Dropped outside timeline - nothing added"
            self.show_hud_toast(msg)
            return

        cut_idx = self._find_nearest_cut_seam(cx, cy, tolerance_px=36.0)
        if cut_idx is not None:
            self.assign_transition_to_cut(cut_idx, key, dur)
            info = get_transition_info(key)
            t_name = info.get("label_ar") if ar else info.get("label_en")
            self.show_hud_toast(f"✅ تم وضع انتقال ({t_name}) بنجاح على القطع #{cut_idx+1}!")
        else:
            msg = "⚠️ لم يتم العثور على قطع في هذا المكان! لا يمكن إضافة انتقال إلا عند فواصل التقطيع (قسّم بـ Ctrl+B أولاً)." if ar else "⚠️ No cut seam found here! Transitions require a cut point (split with Ctrl+B first)."
            self.show_hud_toast(msg)

    # ------------------------------------------------------------------
    # Formatting Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _fmt_tc(seconds: float, precision: Any = "sec") -> str:
        s = max(0.0, float(seconds or 0.0))
        whole = int(s)
        frac = s - whole
        m, sec = divmod(whole, 60)
        h, m = divmod(m, 60)
        base = f"{h:02d}:{m:02d}:{sec:02d}" if h > 0 else f"{m:02d}:{sec:02d}"
        if precision is True or precision == "tenth":
            return f"{base}.{int(frac * 10)}"
        if precision == "hundredth":
            return f"{base}.{int(round(frac * 100)) % 100:02d}"
        return base

    # ------------------------------------------------------------------
    # Rendering (DaVinci Resolve Style)
    # ------------------------------------------------------------------
    def redraw(self):
        if not self.canvas.winfo_exists():
            return
        c = self.canvas
        c.delete("all")
        self._item_hit_boxes.clear()
        self._anim_hit_boxes.clear()
        self._gap_hit_boxes.clear()
        self._cut_hit_boxes.clear()
        self._clear_trans_guides()

        cw = max(240, c.winfo_width())
        ch = max(self.RULER_H + 20, c.winfo_height())
        ar = self._is_ar()

        self.nle.recompute_timeline()
        tot_dur = max(0.3, self.nle.total_duration)
        vw, tot_px = self._viewport_metrics()

        # Sync horizontal scrollbar thumb
        lo_frac = self.scroll_px / max(1.0, tot_px)
        hi_frac = min(1.0, (self.scroll_px + vw) / max(1.0, tot_px))
        self.h_scroll.set(lo_frac, hi_frac)

        # Clamp & Sync vertical scrollbar thumb
        tot_tracks_h = self.total_tracks_height
        avail_tracks_h = max(20, ch - self.RULER_H)
        max_v_sc = max(0.0, float(tot_tracks_h - avail_tracks_h))
        self.v_scroll_px = max(0.0, min(max_v_sc, getattr(self, "v_scroll_px", 0.0)))
        if hasattr(self, "v_scroll") and self.v_scroll:
            if max_v_sc > 0:
                v_lo = self.v_scroll_px / float(tot_tracks_h)
                v_hi = min(1.0, (self.v_scroll_px + avail_tracks_h) / float(tot_tracks_h))
                self.v_scroll.set(v_lo, v_hi)
            else:
                self.v_scroll.set(0.0, 1.0)

        # Update undo/redo & gaps visual state
        is_dark = getattr(self, "is_dark", True)
        can_u = self.can_undo_fn() if (hasattr(self, "can_undo_fn") and callable(self.can_undo_fn)) else self.nle.can_undo()
        can_r = self.can_redo_fn() if (hasattr(self, "can_redo_fn") and callable(self.can_redo_fn)) else self.nle.can_redo()
        u_bg_on = "#1a2736" if is_dark else "#ddf4ff"
        u_bg_off = "#161920" if is_dark else "#f6f8fa"
        u_fg_on = "#79c0ff" if is_dark else "#0969da"
        u_fg_off = "#555d69" if is_dark else "#8c959f"
        self.btn_undo.configure(fg=u_fg_on if can_u else u_fg_off, bg=u_bg_on if can_u else u_bg_off)
        self.btn_redo.configure(fg=u_fg_on if can_r else u_fg_off, bg=u_bg_on if can_r else u_bg_off)
        has_gaps = bool(self.nle.get_timeline_gaps())
        self.btn_close_gaps.configure(fg=u_fg_on if has_gaps else u_fg_off)

        # 1. Background Track Lanes
        bg_fill = "#11141a" if is_dark else "#f6f8fa"
        c.create_rectangle(self.HEADER_W, self.RULER_H, cw, ch, fill=bg_fill, outline="")
        cur_y = self.RULER_H - int(self.v_scroll_px)
        for idx, tspec in enumerate(self.track_specs):
            th = self._get_track_height(tspec)
            tkey = tspec[0]
            is_locked = bool(hasattr(self.nle, "is_track_locked") and self.nle.is_track_locked(tkey))
            if is_dark:
                lane_bg = "#13171f" if idx % 2 == 0 else "#161b24"
                if not self.nle.track_enabled.get(tkey, True):
                    lane_bg = "#0d0f13"
                elif is_locked:
                    lane_bg = "#19150f"
            else:
                lane_bg = "#f6f8fa" if idx % 2 == 0 else "#ffffff"
                if not self.nle.track_enabled.get(tkey, True):
                    lane_bg = "#eaeef2"
                elif is_locked:
                    lane_bg = "#fff8e1"
            if cur_y + th > self.RULER_H and cur_y < ch:
                c.create_rectangle(self.HEADER_W, cur_y, cw, cur_y + th, fill=lane_bg, outline="")
                if is_locked:
                    c.create_text(cw - 12, cur_y + th // 2, text="🔒", fill="#e3b341", anchor="e", font=("Segoe UI", 8))
                c.create_line(0, cur_y + th, cw, cur_y + th, fill="#242a35" if is_dark else "#d0d7de", width=1)
            cur_y += th

        # 2. Adaptive High-Zoom Timecode Ruler Ticks & Vertical Grid Lines
        px_per_sec = tot_px / tot_dur
        nice_steps = [0.05, 0.1, 0.2, 0.25, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900]
        major_step = nice_steps[-1]
        for st in nice_steps:
            if st * px_per_sec >= 66:
                major_step = st
                break
        minor_step = major_step / 5.0

        start_vis_s = max(0.0, (self.scroll_px / tot_px) * tot_dur)
        end_vis_s = min(tot_dur, ((self.scroll_px + vw + 24) / tot_px) * tot_dur)

        first_tick = math.floor(start_vis_s / minor_step) * minor_step
        t_val = first_tick
        tc_prec = "hundredth" if major_step < 0.1 else ("tenth" if major_step < 1.0 else "sec")
        tick_guard = 0
        ruler_ticks_info = []
        while t_val <= end_vis_s + 1e-6 and tick_guard < 450:
            tick_guard += 1
            tx = self._sec_to_x(t_val, tot_dur, tot_px)
            if self.HEADER_W <= tx <= cw:
                is_major = abs(round(t_val / major_step) * major_step - t_val) < (minor_step * 0.20)
                if is_major:
                    c.create_line(tx, self.RULER_H, tx, max(ch, cur_y), fill="#1d222c", width=1)
                ruler_ticks_info.append((tx, is_major, t_val, tc_prec))
            t_val += minor_step

        # 3. Draw Overlay Tracks (V4, V3, V2, and any dynamic extra tracks)
        for tspec in self.track_specs:
            tkey = tspec[0]
            ttype = tspec[7] if len(tspec) > 7 else "text"
            if ttype in ("video", "audio") or tkey in ("V1", "A1"):
                continue
            col_body = tspec[2]
            col_hdr = tspec[3]
            y0, y1 = self._track_y_bounds(tkey)
            items = self.nle.get_track_list(tkey)
            track_on = self.nle.track_enabled.get(tkey, True)
            for idx, it in enumerate(items):
                if not it.get("enabled", True):
                    continue
                is_full = bool(it.get("full_duration", False))
                s_sec = 0.0 if is_full else max(0.0, float(it.get("start_sec", 0.0)))
                e_sec = tot_dur if is_full else max(s_sec + 0.15, float(it.get("end_sec", min(tot_dur, s_sec + 5.0))))
                x0 = self._sec_to_x(s_sec, tot_dur, tot_px)
                x1 = max(x0 + 10, self._sec_to_x(e_sec, tot_dur, tot_px))
                if x1 < self.HEADER_W or x0 > cw:
                    continue

                dx0 = max(self.HEADER_W, x0)
                dx1 = min(cw, x1)
                is_sel = ((tkey, idx) in self.selected_items) or (self.selected_ref == (tkey, idx))
                fill_c = col_body if track_on else "#252932"
                hdr_c = col_hdr if track_on else "#303540"
                out_c = "#ffd700" if is_sel else ("#64b5f6" if is_sel else "#424a57")

                c.create_rectangle(dx0, y0 + 2, dx1, y1 - 2, fill=fill_c, outline=out_c, width=2 if is_sel else 1)
                if (y1 - y0) >= 22:
                    c.create_rectangle(dx0 + 1, y0 + 3, dx1 - 1, y0 + 8, fill=hdr_c, outline="")

                # Draw In-Animation & Out-Animation Transition blocks on Clip
                if not is_full:
                    anim_in = str(it.get("anim_in", "none") or "none").lower()
                    anim_out = str(it.get("anim_out", "none") or "none").lower()
                    dur_in = float(it.get("anim_dur_in", it.get("anim_dur", 0.5)) or 0.5)
                    dur_out = float(it.get("anim_dur_out", it.get("anim_dur", 0.5)) or 0.5)
                    c_dur = max(0.1, e_sec - s_sec)
                    dur_in = min(dur_in, c_dur * 0.48)
                    dur_out = min(dur_out, c_dur * 0.48)

                    if anim_in != "none":
                        in_x1 = self._sec_to_x(s_sec + dur_in, tot_dur, tot_px)
                        ax0 = dx0
                        ax1 = min(dx1 - 4, max(dx0 + 8, in_x1))
                        if ax1 > ax0:
                            is_in_sel = (self.selected_ref == ("anim_in", tkey, idx)) or (("anim_in", tkey, idx) in getattr(self, "selected_items", set()))
                            fill_c = "#d97706" if is_in_sel else "#b45309"
                            outl_c = "#ffffff" if is_in_sel else "#f59e0b"
                            w_line = 2 if is_in_sel else 1
                            # Amber transition rectangle
                            c.create_rectangle(ax0, y0 + 2, ax1, y1 - 2, fill=fill_c, outline=outl_c, width=w_line)
                            c.create_rectangle(ax0 + 1, y0 + 3, ax1 - 1, min(y1 - 2, y0 + 6), fill="#fde68a", outline="")
                            c.create_line(ax1, y0 + 2, ax1, y1 - 2, fill="#ffffff" if is_in_sel else "#fef08a", width=2)
                            bead_fill = "#ffffff" if is_in_sel else "#fef08a"
                            bead_r = 4 if is_in_sel else 3
                            c.create_oval(ax1 - bead_r, (y0 + y1) // 2 - bead_r, ax1 + bead_r, (y0 + y1) // 2 + bead_r, fill=bead_fill, outline="#78350f")
                            if is_in_sel:
                                c.create_rectangle(ax0 - 1, y0, ax1 + 1, y1, outline="#fde047", width=1, dash=(3, 2))
                            if (ax1 - ax0) >= 18:
                                c.create_text(ax0 + 4, (y0 + y1) // 2, text="▶", anchor="w", fill="#ffffff" if is_in_sel else "#fef08a", font=("Segoe UI", 7, "bold"))
                            self._anim_hit_boxes.append(("anim_in", tkey, idx, ax0, ax1, y0 + 1, y1 - 1, s_sec, e_sec))

                    if anim_out != "none":
                        out_px0 = self._sec_to_x(e_sec - dur_out, tot_dur, tot_px)
                        bx0 = max(dx0 + 4, min(dx1 - 8, out_px0))
                        bx1 = dx1
                        if bx1 > bx0:
                            is_out_sel = (self.selected_ref == ("anim_out", tkey, idx)) or (("anim_out", tkey, idx) in getattr(self, "selected_items", set()))
                            fill_c = "#dc2626" if is_out_sel else "#991b1b"
                            outl_c = "#ffffff" if is_out_sel else "#f87171"
                            w_line = 2 if is_out_sel else 1
                            # Crimson transition rectangle
                            c.create_rectangle(bx0, y0 + 2, bx1, y1 - 2, fill=fill_c, outline=outl_c, width=w_line)
                            c.create_rectangle(bx0 + 1, y0 + 3, bx1 - 1, min(y1 - 2, y0 + 6), fill="#fecaca", outline="")
                            c.create_line(bx0, y0 + 2, bx0, y1 - 2, fill="#ffffff" if is_out_sel else "#fecaca", width=2)
                            bead_fill = "#ffffff" if is_out_sel else "#fecaca"
                            bead_r = 4 if is_out_sel else 3
                            c.create_oval(bx0 - bead_r, (y0 + y1) // 2 - bead_r, bx0 + bead_r, (y0 + y1) // 2 + bead_r, fill=bead_fill, outline="#7f1d1d")
                            if is_out_sel:
                                c.create_rectangle(bx0 - 1, y0, bx1 + 1, y1, outline="#fca5a5", width=1, dash=(3, 2))
                            if (bx1 - bx0) >= 18:
                                c.create_text(bx1 - 4, (y0 + y1) // 2, text="◀", anchor="e", fill="#ffffff" if is_out_sel else "#fecaca", font=("Segoe UI", 7, "bold"))
                            self._anim_hit_boxes.append(("anim_out", tkey, idx, bx0, bx1, y0 + 1, y1 - 1, s_sec, e_sec))

                if ttype == "audio_item" or tkey == "A2" or tkey.startswith("AUD"):
                    audio_path = str(it.get("audio_path") or it.get("path") or "").strip()
                    item_muted = (not track_on) or bool(it.get("muted", False)) or float(it.get("volume", 1.0)) <= 0.01
                    peaks, wf_dur = self._get_audio_item_peaks(audio_path)
                    cs0 = float(it.get("src_start", 0.0))
                    c_span = max(0.05, e_sec - s_sec)
                    wf_total = wf_dur if wf_dur > 0.1 else float(it.get("duration") or c_span)
                    self._draw_waveform_polygon(
                        c=c,
                        peaks=peaks,
                        wf_total=wf_total,
                        x0=x0,
                        dx0=dx0,
                        dx1=dx1,
                        y0=y0,
                        y1=y1,
                        vol_mul=min(1.5, float(it.get("volume", 1.0))),
                        wave_fill="#4b5563" if item_muted else "#99f6e4",
                        center_line_col="#374151" if item_muted else "#2dd4bf",
                        cs0=cs0,
                        c_span=c_span,
                        full_clip_w=max(1.0, x1 - x0),
                        pad_y=5.0,
                    )

                lbl = self._overlay_display_label(tkey, it, ar)
                if is_full:
                    lbl = f"∞ {lbl}"
                avail_w = dx1 - dx0 - 10
                if avail_w > 18:
                    max_chars = max(3, int(avail_w / 6.0))
                    f_sz = 7 if (y1 - y0) < 24 else 8
                    if ttype == "audio_item" or tkey == "A2" or tkey.startswith("AUD"):
                        c.create_text(dx0 + 6, (y0 + y1) // 2 + 1, text=lbl[:max_chars], anchor="w", fill="#071b18", font=("Segoe UI", f_sz, "bold"))
                    c.create_text(dx0 + 5, (y0 + y1) // 2, text=lbl[:max_chars], anchor="w", fill="#ffffff" if is_sel else "#f0f6fc", font=("Segoe UI", f_sz, "bold"))

                if is_sel:
                    c.create_rectangle(dx0, y0 + 2, min(dx1, dx0 + 4), y1 - 2, fill="#ffffff", outline="")
                    c.create_rectangle(max(dx0, dx1 - 4), y0 + 2, dx1, y1 - 2, fill="#ffffff", outline="")

                self._item_hit_boxes.append((tkey, idx, x0, y0 + 1, x1, y1 - 1))

        # 4. Draw Track V1 (Video Clips + Visual Gaps) & Track A1 (Green Audio Waveform!)
        v1_y0, v1_y1 = self._track_y_bounds("V1")
        a1_y0, a1_y1 = self._track_y_bounds("A1")
        src_total = max(0.5, float(self.nle.source_duration or tot_dur))
        a1_track_on = self.nle.track_enabled.get("A1", True)

        # 4a. Draw Timeline Gaps between separated clips
        for gs, ge in self.nle.get_timeline_gaps():
            gx0 = self._sec_to_x(gs, tot_dur, tot_px)
            gx1 = self._sec_to_x(ge, tot_dur, tot_px)
            if gx1 < self.HEADER_W or gx0 > cw:
                continue
            dgx0 = max(self.HEADER_W, gx0)
            dgx1 = min(cw, gx1)
            if dgx1 - dgx0 >= 3:
                c.create_rectangle(
                    dgx0, v1_y0 + 3, dgx1, a1_y1 - 3,
                    fill="#0b0e14", outline="#30363d", dash=(3, 3), width=1,
                )
                g_dur = ge - gs
                if dgx1 - dgx0 >= 48:
                    g_lbl = f"↔ فجوة {g_dur:.1f}s" if ar else f"↔ Gap {g_dur:.1f}s"
                    c.create_text(
                        (dgx0 + dgx1) / 2.0,
                        (v1_y0 + a1_y1) / 2.0,
                        text=g_lbl,
                        fill="#6e7681",
                        font=("Segoe UI", 7, "italic"),
                    )
                self._gap_hit_boxes.append((gs, ge, gx0, gx1))

        # 4b. Draw V1 & A1 Clips
        if not self.nle.clips:
            empty_msg = "🎬 اسحب وأفلت فيديو هنا أو اختر ملفاً للبدء" if ar else "🎬 Drag & drop video here or choose a file to begin"
            c.create_text(
                (self.HEADER_W + cw) / 2.0,
                (v1_y0 + a1_y1) / 2.0,
                text=empty_msg,
                fill="#555d6b",
                font=("Segoe UI", 9, "bold"),
            )
        for idx, clip in enumerate(self.nle.clips):
            tl_s = float(clip["tl_start"])
            tl_e = float(clip["tl_end"])
            v_tl_s = tl_s
            v_tl_e = tl_e
            vx0 = self._sec_to_x(v_tl_s, tot_dur, tot_px)
            vx1 = max(vx0 + 6, self._sec_to_x(v_tl_e, tot_dur, tot_px))

            a_tl_s = float(clip["audio_tl_start"]) if clip.get("audio_tl_start") is not None else v_tl_s
            a_tl_dur = float(clip.get("audio_tl_dur", v_tl_e - v_tl_s))
            a_tl_e = a_tl_s + a_tl_dur
            ax0 = self._sec_to_x(a_tl_s, tot_dur, tot_px)
            ax1 = max(ax0 + 6, self._sec_to_x(a_tl_e, tot_dur, tot_px))

            v_visible = not (vx1 < self.HEADER_W or vx0 > cw)
            a_visible = not (ax1 < self.HEADER_W or ax0 > cw)
            if not v_visible and not a_visible:
                continue

            v_dx0 = max(self.HEADER_W, vx0)
            v_dx1 = min(cw, vx1)
            a_dx0 = max(self.HEADER_W, ax0)
            a_dx1 = min(cw, ax1)

            is_v_sel = (self.selected_ref in (("clip", idx), ("V1_clip", idx))) or (("clip", idx) in getattr(self, "selected_items", set())) or (("V1_clip", idx) in getattr(self, "selected_items", set()))
            is_a_sel = (self.selected_ref in (("clip", idx), ("A1_clip", idx))) or (("clip", idx) in getattr(self, "selected_items", set())) or (("A1_clip", idx) in getattr(self, "selected_items", set()))
            is_sil_clip = str(clip.get("name", "")).startswith("🔇")
            is_compound = bool(clip.get("sub_clips"))
            v_out_c = "#ffd700" if is_v_sel else "#11141a"
            v_out_w = 2 if is_v_sel else 1
            a_out_c = "#ffd700" if is_a_sel else "#11141a"
            a_out_w = 2 if is_a_sel else 1

            # --- V1 Blue Video Clip Block ---
            if v_visible and v_dx1 > v_dx0:
                v_fill = "#3a2528" if is_sil_clip else ("#1e3d4f" if is_compound else "#28486e")
                v_hdr = "#543237" if is_sil_clip else ("#2a5a73" if is_compound else "#366194")
                c.create_rectangle(v_dx0, v1_y0 + 2, v_dx1 - 1, v1_y1 - 2, fill=v_fill, outline=v_out_c, width=v_out_w)

                badges = []
                if is_compound:
                    badges.append(f"🔗{len(clip['sub_clips'])} " + ("أجزاء" if ar else "parts"))
                if clip.get("custom_transform"):
                    badges.append(f"🔍{float(clip.get('zoom', 1.0)):.1f}x")
                if clip.get("custom_color") and not is_color_neutral(clip.get("color_config") or {}):
                    badges.append("🎨")
                if abs(float(clip.get("speed", 1.0)) - 1.0) > 0.02:
                    badges.append(f"⚡{float(clip.get('speed', 1.0)):.2g}x")
                title_str = f"{clip.get('name', f'Clip {idx+1}')}  {' '.join(badges)}".strip()
                avail_vw = v_dx1 - v_dx0 - 10
                if avail_vw > 28:
                    c.create_text(
                        v_dx0 + 6,
                        v1_y1 - 10,
                        text=title_str[: max(4, int(avail_vw / 6.5))],
                        anchor="w",
                        fill="#ffffff",
                        font=("Segoe UI", 8, "bold"),
                    )
                    dur_lbl = f"@{v_tl_s:.1f}s | {self._fmt_tc(clip['src_start'], 'tenth')}→{self._fmt_tc(clip['src_end'], 'tenth')}"
                    if avail_vw > 76:
                        c.create_text(
                            v_dx0 + 6,
                            v1_y0 + 10,
                            text=dur_lbl[: max(6, int(avail_vw / 5.8))],
                            anchor="w",
                            fill="#9ec5fe",
                            font=("Consolas", 7),
                        )

                if is_v_sel:
                    c.create_rectangle(v_dx0, v1_y0 + 2, min(v_dx1, v_dx0 + 4), v1_y1 - 2, fill="#ffffff", outline="")
                    c.create_rectangle(max(v_dx0, v_dx1 - 5), v1_y0 + 2, v_dx1 - 1, v1_y1 - 2, fill="#ffffff", outline="")

            # --- A1 Green Audio Clip Block + High-Density Waveform ---
            if a_visible and a_dx1 > a_dx0:
                clip_muted = (not a1_track_on) or bool(clip.get("muted", False)) or float(clip.get("volume", 1.0)) <= 0.01
                a_fill = "#1d2922" if clip_muted else "#2c643b"
                c.create_rectangle(a_dx0, a1_y0 + 2, a_dx1 - 1, a1_y1 - 2, fill=a_fill, outline=a_out_c, width=a_out_w)

                center_line_col = "#3d5747" if clip_muted else "#5bb87e"
                wave_fill = "#56695e" if clip_muted else "#e2faeb"
                peaks = self.waveform_peaks
                cs0 = float(clip.get("audio_src_start", clip["src_start"]))
                cs1 = float(clip.get("audio_src_end", clip["src_end"]))
                c_span = max(0.05, cs1 - cs0)
                full_clip_w = max(1.0, ax1 - ax0)
                vol_mul = min(1.5, float(clip.get("volume", 1.0)))

                sub_clips = clip.get("sub_clips")
                sub_map = None
                tot_tl_dur = 0.0
                if sub_clips:
                    sub_map = []
                    cur_off = 0.0
                    for sc in sub_clips:
                        sc_s0 = float(sc.get("audio_src_start", sc["src_start"]))
                        sc_s1 = float(sc.get("audio_src_end", sc["src_end"]))
                        sc_spd = max(0.25, float(sc.get("speed", 1.0)))
                        sc_dur = float(sc.get("tl_dur", (float(sc["src_end"]) - float(sc["src_start"])) / sc_spd))
                        sub_map.append((cur_off, cur_off + sc_dur, sc_s0, sc_s1, max(0.001, sc_dur)))
                        cur_off += sc_dur
                    tot_tl_dur = max(0.05, cur_off)

                wf_dur = float(getattr(self, "waveform_duration", 0.0) or getattr(peaks, "duration", 0.0) or 0.0)
                wf_total = wf_dur if wf_dur > 0.1 else src_total

                self._draw_waveform_polygon(
                    c=c,
                    peaks=peaks,
                    wf_total=wf_total,
                    x0=ax0,
                    dx0=a_dx0,
                    dx1=a_dx1,
                    y0=a1_y0,
                    y1=a1_y1,
                    vol_mul=vol_mul,
                    wave_fill=wave_fill,
                    center_line_col=center_line_col,
                    cs0=cs0,
                    c_span=c_span,
                    full_clip_w=full_clip_w,
                    sub_map=sub_map,
                    tot_tl_dur=tot_tl_dur,
                    pad_y=5.0,
                )

                if is_a_sel:
                    c.create_rectangle(a_dx0, a1_y0 + 2, min(a_dx1, a_dx0 + 4), a1_y1 - 2, fill="#ffffff", outline="")
                    c.create_rectangle(max(a_dx0, a_dx1 - 5), a1_y0 + 2, a_dx1 - 1, a1_y1 - 2, fill="#ffffff", outline="")

                avail_aw = a_dx1 - a_dx0 - 16
                if avail_aw > 36:
                    a_lbl = "🔇 صامت" if (clip_muted and ar) else ("🔇 Muted" if clip_muted else f"{clip.get('name', 'Audio')}")
                    a_txt = a_lbl[: max(4, int(avail_aw / 6.5))]
                    if clip_muted:
                        c.create_text(a_dx0 + 7, a1_y1 - 8, text=a_txt, anchor="w", fill="#0d1b11", font=("Segoe UI", 8, "bold"))
                        c.create_text(a_dx0 + 6, a1_y1 - 9, text=a_txt, anchor="w", fill="#ffffff", font=("Segoe UI", 8, "bold"))
                    else:
                        txt_id = c.create_text(
                            a_dx0 + 9,
                            a1_y1 - 10,
                            text=a_txt,
                            anchor="w",
                            fill="#000000",
                            font=("Segoe UI", 8, "bold"),
                        )
                        bbox = c.bbox(txt_id)
                        if bbox:
                            bx0 = max(a_dx0 + 4, bbox[0] - 4)
                            by0 = max(a1_y0 + 3, bbox[1] - 1)
                            bx1 = min(a_dx1 - 4, bbox[2] + 4)
                            by1 = min(a1_y1 - 3, bbox[3] + 1)
                            bg_id = c.create_rectangle(
                                bx0, by0, bx1, by1,
                                fill="#d8f5e3",
                                outline="#1b4332",
                                width=1,
                            )
                            c.tag_raise(txt_id, bg_id)

            if idx > 0:
                if self.HEADER_W <= vx0 <= cw:
                    c.create_line(vx0, v1_y0, vx0, v1_y1, fill="#090b0f", width=2)
                if self.HEADER_W <= ax0 <= cw:
                    c.create_line(ax0, a1_y0, ax0, a1_y1, fill="#090b0f", width=2)

            if getattr(self, "linked_selection", True):
                self._item_hit_boxes.append(("clip", idx, min(vx0, ax0), v1_y0 + 2, max(vx1, ax1), a1_y1 - 2))
            else:
                self._item_hit_boxes.append(("V1_clip", idx, vx0, v1_y0 + 2, vx1, v1_y1 - 2))
                self._item_hit_boxes.append(("A1_clip", idx, ax0, a1_y0 + 2, ax1, a1_y1 - 2))

            # 4c. Draw transition indicator badge and register cut hit boxes
            if idx < len(self.nle.clips) - 1:
                cut_idx = idx
                cut_x = vx1
                tc = self._get_transitions_config()
                en = bool(tc.get("enabled", False))
                apply_all = bool(tc.get("apply_to_all", True))
                clip_map = tc.get("clip_transitions", {})

                cut_data = clip_map.get(str(cut_idx), clip_map.get(cut_idx, None))
                has_cut_trans = False
                t_key = "none"
                t_dur = float(tc.get("default_duration", 0.5))

                if en:
                    if cut_data is not None:
                        if isinstance(cut_data, dict):
                            t_key = cut_data.get("transition", "none")
                            t_dur = float(cut_data.get("duration", t_dur))
                        elif isinstance(cut_data, str):
                            t_key = cut_data
                        has_cut_trans = (t_key not in ("none", "", None))
                    elif apply_all:
                        t_key = tc.get("default_transition", "smoothleft")
                        has_cut_trans = (t_key not in ("none", "", None))

                self._cut_hit_boxes.append((cut_idx, cut_x, v1_y0, v1_y1, a1_y1, has_cut_trans, t_key, t_dur))

                if self.HEADER_W + 6 <= cut_x <= cw - 6:
                    if has_cut_trans:
                        t_info = get_transition_info(t_key)
                        t_icon = t_info.get("icon", "✨")
                        c.create_rectangle(
                            cut_x - 11, v1_y0 + 5, cut_x + 11, v1_y0 + 25,
                            fill="#1f6feb", outline="#58a6ff", width=1
                        )
                        c.create_text(cut_x, v1_y0 + 15, text=t_icon, font=("Segoe UI", 8))
                        # Small duration badge below icon
                        c.create_text(
                            cut_x, v1_y0 + 32,
                            text=f"{t_dur:.1f}s",
                            fill="#79c0ff",
                            font=("Consolas", 6, "bold"),
                        )
                    else:
                        can_h = False
                        if hasattr(self.nle, "can_heal_cut"):
                            can_h, _ = self.nle.can_heal_cut(cut_idx)
                        if can_h:
                            # Through Edit stitch notch (indicates cut can be healed seamlessly)
                            c.create_rectangle(
                                cut_x - 3, v1_y0 + 1, cut_x + 3, v1_y0 + 8,
                                fill="#238636", outline="#3fb950", width=1
                            )
                            c.create_line(cut_x, v1_y0 + 8, cut_x, a1_y1, fill="#3fb950", width=1, dash=(3, 3))
                        else:
                            # Subtle seam marker that invites adding transition
                            c.create_polygon(
                                [cut_x - 4, v1_y0 + 2, cut_x + 4, v1_y0 + 2, cut_x, v1_y0 + 8],
                                fill="#6e7681", outline=""
                            )

        # 5. Magnetic Snap Guide Line
        self._snap_guide_line_id = c.create_line(0, self.RULER_H, 0, cur_y, fill="#00e5ff", width=2, dash=(5, 3), state="hidden")
        if self._snap_guide_sec is not None:
            sx = self._sec_to_x(self._snap_guide_sec, tot_dur, tot_px)
            if self.HEADER_W <= sx <= cw:
                c.coords(self._snap_guide_line_id, sx, self.RULER_H, sx, cur_y)
                c.itemconfigure(self._snap_guide_line_id, state="normal")

        # 6. Hover Blade / Razor Split Preview Items (kept persistent for O(1) hover updates)
        self._blade_line_id = c.create_line(0, self.RULER_H, 0, cur_y, fill="#ffd700", width=2, dash=(5, 3), state="hidden")
        self._blade_box_id = c.create_rectangle(0, 0, 10, 10, fill="#2b2300", outline="#ffd700", state="hidden")
        self._blade_txt_id = c.create_text(0, 0, text="", anchor="w", fill="#ffd700", font=("Consolas", 8, "bold"), state="hidden")

        # 7. Left Track Headers Column (scrolls vertically with tracks)
        c.create_rectangle(0, self.RULER_H, self.HEADER_W, ch, fill="#191d26" if is_dark else "#e8ecf2", outline="")

        hy = self.RULER_H - int(self.v_scroll_px)
        for tspec in self.track_specs:
            tkey = tspec[0]
            th = self._get_track_height(tspec)
            col_body = tspec[2]
            col_hdr = tspec[3]
            lbl_ar = tspec[4]
            lbl_en = tspec[5]
            act_sym = tspec[6]
            en = self.nle.track_enabled.get(tkey, True)
            if hy + th > self.RULER_H and hy < ch:
                hdr_row_bg = ("#1a1f29" if en else "#12151c") if is_dark else ("#f0f3f6" if en else "#e1e4e8")
                c.create_rectangle(0, hy, self.HEADER_W, hy + th, fill=hdr_row_bg, outline="")
                c.create_rectangle(0, hy + 1, 4, hy + th - 1, fill=col_body if en else "#30363d", outline="")
                c.create_line(0, hy + th, self.HEADER_W, hy + th, fill="#282f3c" if is_dark else "#d0d7de", width=1)

                # Eye / Speaker toggle box (x: 6..34)
                is_audio_t = (tkey in ("A1", "A2") or tkey.startswith("AUD"))
                toggle_icon = ("🔊" if en else "🔇") if is_audio_t else ("👁" if en else "🚫")
                bh = min(22, max(14, th - 4))
                box_x0, box_x1 = 6, 34
                box_y0, box_y1 = hy + (th // 2) - bh // 2, hy + (th // 2) + bh // 2

                if is_audio_t:
                    box_bg = "#153a22" if en else "#5c1d1d"
                    box_border = "#2ea043" if en else "#f85149"
                    icon_fg = "#3fb950" if en else "#ffffff"
                else:
                    box_bg = "#1c2838" if en else "#441c1c"
                    box_border = "#388bfd" if en else "#da3633"
                    icon_fg = "#58a6ff" if en else "#ff7b72"

                c.create_rectangle(box_x0, box_y0, box_x1, box_y1, fill=box_bg, outline=box_border, width=1)
                c.create_text((box_x0 + box_x1) // 2, hy + th // 2, text=toggle_icon, fill=icon_fg, font=("Segoe UI Emoji", 9 if th < 26 else 10, "bold"))

                # Track title
                t_label = lbl_ar if ar else lbl_en
                f_sz = 7 if th < 24 else 8
                title_fg = ("#e6edf3" if en else "#8b949e") if is_dark else ("#24292f" if en else "#6e7781")
                c.create_text(38, hy + th // 2, text=t_label, anchor="w", fill=title_fg, font=("Segoe UI", f_sz, "bold"))

                # Lock / Unlock toggle box (x: HEADER_W - 44 .. HEADER_W - 24)
                is_locked = bool(hasattr(self.nle, "is_track_locked") and self.nle.is_track_locked(tkey))
                lx0, lx1 = self.HEADER_W - 44, self.HEADER_W - 24
                ly0, ly1 = hy + (th // 2) - bh // 2, hy + (th // 2) + bh // 2
                c.create_rectangle(lx0, ly0, lx1, ly1, fill="#382b14" if is_locked else ("#202530" if is_dark else "#e1e4e8"), outline="#e3b341" if is_locked else ("#384152" if is_dark else "#b0b8c1"))
                c.create_text((lx0 + lx1) // 2, hy + th // 2, text="🔒" if is_locked else "🔓", fill="#ffd700" if is_locked else ("#6e7681" if is_dark else "#57606a"), font=("Segoe UI", 7 if th < 24 else 8))

                # Per-Track Quick Add / Split Button (x: HEADER_W-22 .. HEADER_W-5)
                bx0, bx1 = self.HEADER_W - 22, self.HEADER_W - 5
                by0, by1 = hy + (th // 2) - bh // 2, hy + (th // 2) + bh // 2
                c.create_rectangle(bx0, by0, bx1, by1, fill=col_hdr if en else ("#252a34" if is_dark else "#d0d7de"), outline="#485266" if is_dark else "#b0b8c1")
                c.create_text((bx0 + bx1) // 2, hy + th // 2, text=act_sym, fill="#ffffff", font=("Segoe UI", f_sz, "bold"))
            hy += th

        c.create_line(self.HEADER_W, self.RULER_H, self.HEADER_W, ch, fill="#343b48" if is_dark else "#d0d7de", width=1)

        # 8. Pinned Top Ruler & Top-Left Timecode Header (PINNED ON TOP)
        c.create_rectangle(self.HEADER_W, 0, cw, self.RULER_H, fill="#181c24" if is_dark else "#e1e4e8", outline="")
        c.create_line(self.HEADER_W, self.RULER_H, cw, self.RULER_H, fill="#343b48" if is_dark else "#d0d7de", width=1)

        for tx, is_major, t_val, tc_prec in ruler_ticks_info:
            if is_major:
                c.create_line(tx, self.RULER_H - 9, tx, self.RULER_H, fill="#8b949e" if is_dark else "#57606a", width=1)
                c.create_text(
                    tx + 3, 4,
                    text=self._fmt_tc(t_val, tc_prec),
                    anchor="nw",
                    fill="#9ca3af" if is_dark else "#24292f",
                    font=("Consolas", 8),
                )
            else:
                c.create_line(tx, self.RULER_H - 4, tx, self.RULER_H, fill="#484f58" if is_dark else "#b0b8c1", width=1)

        # Top-Left Timecode Box
        c.create_rectangle(0, 0, self.HEADER_W, self.RULER_H, fill="#191d26" if is_dark else "#e8ecf2", outline="")
        c.create_rectangle(2, 2, self.HEADER_W - 3, self.RULER_H - 2, fill="#101319" if is_dark else "#ffffff", outline="#2b313d" if is_dark else "#d0d7de")
        self._tc_text_id = c.create_text(
            self.HEADER_W // 2,
            self.RULER_H // 2,
            text=self._fmt_tc(self.playhead_sec, "tenth"),
            fill="#ff5533" if is_dark else "#cf222e",
            font=("Consolas", 9, "bold"),
        )
        c.create_line(self.HEADER_W, 0, self.HEADER_W, self.RULER_H, fill="#343b48" if is_dark else "#d0d7de", width=1)
        c.create_line(0, self.RULER_H, self.HEADER_W, self.RULER_H, fill="#343b48" if is_dark else "#d0d7de", width=1)

        # 8b. DaVinci Transform Keyframe Diamonds on Ruler (color-coded per channel)
        from video_studio.aspect_ratios import TRANSFORM_CHANNEL_COLORS

        app_ref = self._get_app() if hasattr(self, "_get_app") else None
        kf_entries = []  # (tl_sec, kind, clip_idx, local_sec, channels)
        if app_ref and hasattr(app_ref, "video_branding_config"):
            for kf in (app_ref.video_branding_config.get("video_keyframes") or []):
                if isinstance(kf, dict) and "time" in kf:
                    lt = float(kf["time"])
                    chs = tuple(kf.get("channels") or ("zoom", "pan_x", "pan_y", "rotation"))
                    kf_entries.append((lt, "global", None, lt, chs))
        for ci, clp in enumerate(getattr(getattr(self, "nle", None), "clips", []) or []):
            if clp.get("custom_transform") and clp.get("keyframes"):
                c_tl = float(clp.get("tl_start", 0.0))
                for kf in clp.get("keyframes", []):
                    if isinstance(kf, dict) and "time" in kf:
                        lt = float(kf["time"])
                        chs = tuple(kf.get("channels") or ("zoom", "pan_x", "pan_y", "rotation"))
                        kf_entries.append((c_tl + lt, "clip", ci, lt, chs))
        self._kf_hit_boxes = []
        ordered_chs = ("zoom", "pan_x", "pan_y", "rotation")
        for kt, k_kind, k_cidx, k_lt, k_chs in kf_entries:
            kx = self._sec_to_x(kt, tot_dur, tot_px)
            if self.HEADER_W <= kx <= cw:
                ky = self.RULER_H - 6
                active_chs = [ch_n for ch_n in ordered_chs if ch_n in (k_chs or ordered_chs)]
                if not active_chs:
                    active_chs = ["zoom"]
                n_chs = len(active_chs)
                r = 5
                sel_kf = getattr(self, "_selected_ruler_kf", None)
                for idx_ch, ch_name in enumerate(active_chs):
                    dx = (idx_ch - (n_chs - 1) / 2.0) * 10.0 if n_chs > 1 else 0.0
                    cx_d = kx + dx
                    kcol = TRANSFORM_CHANNEL_COLORS.get(ch_name, "#f0b429")
                    is_kf_sel = (
                        sel_kf is not None
                        and abs(float(sel_kf[0]) - float(kt)) < 0.02
                        and sel_kf[1] == k_kind
                        and sel_kf[2] == k_cidx
                        and sel_kf[4] == ch_name
                    )
                    if is_kf_sel:
                        c.create_polygon(
                            [cx_d, ky - (r + 2), cx_d + (r + 2), ky, cx_d, ky + (r + 2), cx_d - (r + 2), ky],
                            fill="",
                            outline="#00e5ff",
                            width=2,
                        )
                    c.create_polygon(
                        [cx_d, ky - r, cx_d + r, ky, cx_d, ky + r, cx_d - r, ky],
                        fill=kcol,
                        outline="#ffffff" if is_kf_sel else "#0d1117",
                        width=1,
                    )
                    self._kf_hit_boxes.append((cx_d, ky, kt, k_kind, k_cidx, k_lt, ch_name, tuple(active_chs)))

        # 9. DaVinci Resolve Red Playhead (persistent IDs for O(1) playback updates)
        tracks_bottom_y = max(ch, cur_y)
        self._playhead_line_id = c.create_line(0, 12, 0, tracks_bottom_y, fill="#ff2e2e", width=2, state="hidden")
        self._playhead_cap_id = c.create_polygon(
            [0, 1, 14, 1, 14, 10, 7, 17, 0, 10],
            fill="#ff2e2e",
            outline="#ffffff",
            width=1,
            state="hidden",
        )
        self._cached_metrics = (tot_dur, tot_px, self.scroll_px, cw, tracks_bottom_y)
        self._update_playhead_fast()
        self._update_blade_preview_fast()

    def _get_audio_item_peaks(self, audio_path: str) -> Tuple[Optional[List[float]], float]:
        """Return cached (peaks, duration) for an external audio file, loading asynchronously on miss."""
        if not audio_path:
            return None, 0.0
        try:
            p = Path(audio_path).resolve()
            key = str(p)
        except Exception:
            p = Path(audio_path)
            key = str(audio_path)

        cached = self._audio_waveform_cache.get(key)
        if cached is not None:
            return cached

        if key not in self._audio_waveform_loading and p.is_file():
            self._audio_waveform_loading.add(key)

            def _worker():
                peaks = None
                wf_d = 0.0
                try:
                    ff_exe = None
                    try:
                        import convert
                        ff_exe = str(convert.ffmpeg_executable())
                    except Exception:
                        ff_exe = None
                    peaks = extract_audio_waveform_peaks(p, ffmpeg_exe=ff_exe)
                    if peaks:
                        wf_d = float(getattr(peaks, "duration", 0.0) or 0.0)
                except Exception:
                    peaks = None
                    wf_d = 0.0

                def _apply():
                    self._audio_waveform_loading.discard(key)
                    self._audio_waveform_cache[key] = (peaks, wf_d)
                    if self.winfo_exists():
                        self.redraw()

                try:
                    self.after(0, _apply)
                except Exception:
                    self._audio_waveform_loading.discard(key)

            threading.Thread(target=_worker, daemon=True).start()

        return None, 0.0

    @staticmethod
    def _sample_waveform_peaks(
        peaks: Optional[List[float]],
        n_peaks: int,
        wf_total: float,
        t_a: float,
        t_b: float,
    ) -> float:
        """Sample normalized peak amplitude in [t_a, t_b] across [0, wf_total]."""
        if not peaks or n_peaks <= 0 or wf_total <= 0:
            return 0.0
        if t_b < t_a:
            t_a, t_b = t_b, t_a
        if t_b <= 0.0 or t_a >= wf_total:
            return 0.0
        fp0 = max(0.0, min(float(n_peaks - 1), (t_a / wf_total) * (n_peaks - 1)))
        fp1 = max(0.0, min(float(n_peaks - 1), (t_b / wf_total) * (n_peaks - 1)))
        ip0 = int(fp0)
        ip1 = int(fp1)
        if ip1 > ip0:
            sub = peaks[max(0, ip0): min(n_peaks, ip1 + 1)]
            if not sub:
                return 0.0
            mx = max(sub)
            if len(sub) > 6:
                avg = sum(sub) / len(sub)
                return min(1.0, 0.45 * mx + 0.55 * min(1.0, avg * 1.7))
            return mx
        if 0 <= ip0 < n_peaks:
            if ip0 + 1 < n_peaks:
                frac = fp0 - ip0
                return (1.0 - frac) * peaks[ip0] + frac * peaks[ip0 + 1]
            return peaks[ip0]
        return 0.0

    def _draw_waveform_polygon(
        self,
        c: tk.Canvas,
        peaks: Optional[List[float]],
        wf_total: float,
        x0: float,
        dx0: float,
        dx1: float,
        y0: float,
        y1: float,
        vol_mul: float,
        wave_fill: str,
        center_line_col: str,
        cs0: float = 0.0,
        c_span: float = 0.0,
        full_clip_w: float = 1.0,
        sub_map: Optional[List[Tuple[float, float, float, float, float]]] = None,
        tot_tl_dur: float = 0.0,
        pad_y: float = 5.0,
    ) -> None:
        """Render a mirrored high-density audio waveform polygon and center baseline."""
        px_span = int(dx1 - dx0 - 2)
        if px_span < 2:
            return
        wf_mid = (y0 + y1) / 2.0
        wf_half = max(3.0, (y1 - y0) / 2.0 - pad_y)
        n_peaks = len(peaks) if peaks else 0

        if n_peaks > 0 and wf_total > 0:
            step_px = 1
            top_pts = []
            bot_pts = []
            sc_i = 0
            for bx in range(int(dx0 + 1), int(dx1 - 1), step_px):
                rel_frac0 = max(0.0, min(1.0, (bx - x0) / full_clip_w))
                rel_frac1 = max(0.0, min(1.0, (bx + step_px - x0) / full_clip_w))
                if sub_map:
                    lt0 = rel_frac0 * tot_tl_dur
                    lt1 = rel_frac1 * tot_tl_dur
                    if lt1 < lt0:
                        lt0, lt1 = lt1, lt0
                    while sc_i + 1 < len(sub_map) and lt0 >= sub_map[sc_i][1]:
                        sc_i += 1
                    amp = 0.0
                    scan_i = sc_i
                    while scan_i < len(sub_map):
                        off0, off1, s0, s1, s_dur = sub_map[scan_i]
                        if off0 > lt1:
                            break
                        ov0 = max(lt0, off0)
                        ov1 = min(lt1, off1)
                        if ov1 >= ov0:
                            f0 = max(0.0, min(1.0, (ov0 - off0) / s_dur))
                            f1 = max(0.0, min(1.0, (ov1 - off0) / s_dur))
                            val = self._sample_waveform_peaks(
                                peaks, n_peaks, wf_total, s0 + f0 * (s1 - s0), s0 + f1 * (s1 - s0)
                            )
                            if val > amp:
                                amp = val
                        if off1 >= lt1:
                            break
                        scan_i += 1
                else:
                    t0 = cs0 + rel_frac0 * c_span
                    t1 = cs0 + rel_frac1 * c_span
                    amp = self._sample_waveform_peaks(peaks, n_peaks, wf_total, t0, t1)

                amp = min(1.0, max(0.0, amp * vol_mul))
                bh = 0.0 if amp <= 0.001 else max(1.0, min(wf_half, amp * wf_half))
                top_pts.append((bx, wf_mid - bh))
                bot_pts.append((bx, wf_mid + bh))

            if top_pts and bot_pts:
                poly_pts = []
                for px, py in top_pts:
                    poly_pts.extend((px, py))
                for px, py in reversed(bot_pts):
                    poly_pts.extend((px, py))
                c.create_polygon(poly_pts, fill=wave_fill, outline="")

        c.create_line(dx0 + 1, wf_mid, dx1 - 1, wf_mid, fill=center_line_col, width=1)

    def _overlay_display_label(self, tkey: str, item: Dict[str, Any], ar: bool) -> str:
        if tkey == "A2" or tkey.startswith("AUD") or item.get("audio_path"):
            p = str(item.get("audio_path", "")).strip()
            nm = Path(p).name if p else ("صوت" if ar else "Audio")
            vol = int(round(float(item.get("volume", 1.0)) * 100))
            mut = " 🔇" if item.get("muted") else ""
            return f"🎵 {nm} ({vol}%){mut}"
        if tkey.startswith("TXT") or tkey == "V3":
            raw = str(item.get("text", "")).strip() or ("نص" if ar else "Text")
            single_line = " ⁞ ".join(ln.strip() for ln in raw.splitlines() if ln.strip()) or raw
            return f"T+ {single_line}"
        if tkey.startswith("LOG") or tkey == "V4":
            p = str(item.get("path", "")).strip()
            nm = Path(p).name if p else ("الشعار" if ar else "Logo")
            return f"🛡️ {nm}"
        if item.get("type") == "image":
            p = str(item.get("path", "")).strip()
            return f"🖼️ {Path(p).name if p else 'Image'}"
        ikey = item.get("icon_key", "subscribe_ar")
        info = ICON_PRESETS.get(ikey, {})
        return info.get("label_ar" if ar else "label_en", ikey)

    # ------------------------------------------------------------------
    # Mouse Interactions (Free Clip Dragging, Edge Trimming, Track [+] Buttons)
    # ------------------------------------------------------------------
    def _hit_test(self, mx: float, my: float) -> Tuple[Optional[Tuple[str, int]], str]:
        # 1. Check edges of currently selected items first (ensures multi-selection edge grab is lightning fast & 100% reliable)
        if self.selected_items:
            for kind, idx, x0, y0, x1, y1 in reversed(self._item_hit_boxes):
                if (kind, idx) in self.selected_items:
                    if (y0 - 4) <= my <= (y1 + 4):
                        if (x1 - x0) >= 10:
                            if abs(mx - x1) <= 13.0:
                                return (kind, idx), "right"
                            if abs(mx - x0) <= 13.0:
                                return (kind, idx), "left"

        # 2. Overlay tracks (V4, V3, V2, and extra tracks)
        for kind, idx, x0, y0, x1, y1 in reversed(self._item_hit_boxes):
            if kind not in ("clip", "V1_clip", "A1_clip") and (y0 - 3) <= my <= (y1 + 3) and (x0 - 13) <= mx <= (x1 + 13):
                is_sel = ((kind, idx) in self.selected_items) or (self.selected_ref == (kind, idx))
                edge_tol = 13.0 if is_sel else 10.0
                if (x1 - x0) >= 10:
                    if abs(mx - x0) <= edge_tol:
                        return (kind, idx), "left"
                    if abs(mx - x1) <= edge_tol:
                        return (kind, idx), "right"
                return (kind, idx), "body"

        # 3. Video & Audio Clips (Track V1 / A1)
        clip_boxes = [box for box in self._item_hit_boxes if box[0] in ("clip", "V1_clip", "A1_clip")]
        if not clip_boxes:
            return None, "none"

        matching_y = [box for box in clip_boxes if (box[3] - 4 <= my <= box[5] + 4)]
        if matching_y:
            clip_boxes = matching_y
        else:
            v_min = min(b[3] for b in clip_boxes)
            v_max = max(b[5] for b in clip_boxes)
            if not (v_min - 4 <= my <= v_max + 4):
                return None, "none"

        clip_boxes.sort(key=lambda b: b[1])
        num_clips = len(clip_boxes)
        EDGE_TOL = 12.0

        # Step 2a: Check EDGES across all clips with priority to boundaries
        for i, (_k, idx, x0, _y0, x1, _y1) in enumerate(clip_boxes):
            # Check RIGHT edge of clip idx (at x1)
            if abs(mx - x1) <= EDGE_TOL:
                if i < num_clips - 1:
                    next_k = clip_boxes[i + 1][0]
                    next_idx = clip_boxes[i + 1][1]
                    next_x0 = clip_boxes[i + 1][2]
                    if abs(next_x0 - x1) <= 3:
                        # Adjacent cut seam between clip i and clip i+1
                        if self.selected_ref == (_k, idx):
                            return (_k, idx), "right"
                        elif self.selected_ref == (next_k, next_idx):
                            return (next_k, next_idx), "left"
                        elif mx <= x1:
                            return (_k, idx), "right"
                        else:
                            return (next_k, next_idx), "left"
                return (_k, idx), "right"

            # Check LEFT edge of clip idx (at x0)
            if abs(mx - x0) <= EDGE_TOL:
                if i == 0 or abs(clip_boxes[i - 1][4] - x0) > 3:
                    return (_k, idx), "left"
                else:
                    prev_k = clip_boxes[i - 1][0]
                    prev_idx = clip_boxes[i - 1][1]
                    if self.selected_ref == (_k, idx):
                        return (_k, idx), "left"
                    elif self.selected_ref == (prev_k, prev_idx):
                        return (prev_k, prev_idx), "right"
                    elif mx >= x0:
                        return (_k, idx), "left"
                    else:
                        return (prev_k, prev_idx), "right"

        # Step 2b: If no edge matched, check which clip BODY contains mx
        for _k, idx, x0, _y0, x1, _y1 in clip_boxes:
            if x0 <= mx <= x1:
                return (_k, idx), "body"

        return None, "none"

    def _snap_time(self, raw_sec: float, ignore_ref: Optional[Union[Tuple, str, set, list]] = None) -> Tuple[float, Optional[float]]:
        if not getattr(self, "snap_enabled", True):
            return raw_sec, None

        tot_dur = max(0.3, self.nle.total_duration)
        _vw, tot_px = self._viewport_metrics()
        # Pixel-based snap threshold (14px radius on screen, at least 1 frame 0.04s)
        sec_per_px = tot_dur / max(10.0, tot_px)
        thresh_sec = max(0.04, 14.0 * sec_per_px)

        ignored = set()
        if ignore_ref:
            if isinstance(ignore_ref, (set, list)):
                ignored.update(ignore_ref)
            elif isinstance(ignore_ref, tuple) and len(ignore_ref) == 2 and isinstance(ignore_ref[1], int):
                ignored.add(ignore_ref)
        if getattr(self, "selected_items", None) and len(self.selected_items) > 1:
            ignored.update(self.selected_items)

        candidates = [0.0, tot_dur]
        if ignore_ref != "playhead":
            candidates.append(self.playhead_sec)

        # 1. Video & Audio Clips (V1, A1)
        for idx, c in enumerate(self.nle.clips):
            if ("clip", idx) not in ignored and ("V1_clip", idx) not in ignored:
                tl_s = float(c.get("tl_start", 0.0))
                tl_dur = float(c.get("tl_dur", max(0.01, float(c.get("src_end", 1.0)) - float(c.get("src_start", 0.0)))))
                tl_e = float(c.get("tl_end", tl_s + tl_dur))
                candidates.append(tl_s)
                candidates.append(tl_e)

            if ("clip", idx) not in ignored and ("A1_clip", idx) not in ignored:
                if c.get("audio_tl_start") is not None:
                    a_s = float(c["audio_tl_start"])
                    a_dur = float(c.get("audio_tl_dur", c.get("tl_dur", max(0.01, float(c.get("src_end", 1.0)) - float(c.get("src_start", 0.0))))))
                    candidates.append(a_s)
                    candidates.append(a_s + a_dur)

        # 2. V2 Media / Images
        for idx, it in enumerate(getattr(self.nle, "media_items", [])):
            if ("V2", idx) in ignored:
                continue
            s = float(it.get("start_sec", 0.0))
            e = float(it.get("end_sec", s + 1.0))
            candidates.append(s)
            candidates.append(e)
            dur_in = float(it.get("anim_dur_in", it.get("anim_duration", 0.5)))
            dur_out = float(it.get("anim_dur_out", it.get("anim_duration", 0.5)))
            if it.get("anim_in", "none") != "none" and dur_in > 0:
                candidates.append(s + dur_in)
            if it.get("anim_out", "none") != "none" and dur_out > 0:
                candidates.append(e - dur_out)

        # 3. V3 Text Items
        for idx, it in enumerate(getattr(self.nle, "text_items", [])):
            if ("V3", idx) in ignored:
                continue
            s = float(it.get("start_sec", 0.0))
            e = float(it.get("end_sec", s + 1.0))
            candidates.append(s)
            candidates.append(e)
            dur_in = float(it.get("anim_dur_in", it.get("anim_duration", 0.5)))
            dur_out = float(it.get("anim_dur_out", it.get("anim_duration", 0.5)))
            if it.get("anim_in", "none") != "none" and dur_in > 0:
                candidates.append(s + dur_in)
            if it.get("anim_out", "none") != "none" and dur_out > 0:
                candidates.append(e - dur_out)

        # 4. V4 Logo Items
        for idx, it in enumerate(getattr(self.nle, "logo_items", [])):
            if ("V4", idx) in ignored:
                continue
            candidates.append(float(it.get("start_sec", 0.0)))
            candidates.append(float(it.get("end_sec", float(it.get("start_sec", 0.0)) + 1.0)))

        # 5. A2 Audio Items
        for idx, it in enumerate(getattr(self.nle, "audio_items", [])):
            if ("A2", idx) in ignored:
                continue
            candidates.append(float(it.get("start_sec", 0.0)))
            candidates.append(float(it.get("end_sec", float(it.get("start_sec", 0.0)) + 1.0)))

        # 6. Extra tracks if dynamically added
        for tkey, items in getattr(self.nle, "extra_tracks", {}).items():
            for idx, it in enumerate(items):
                if (tkey, idx) in ignored:
                    continue
                candidates.append(float(it.get("start_sec", 0.0)))
                candidates.append(float(it.get("end_sec", float(it.get("start_sec", 0.0)) + 1.0)))

        best_d = thresh_sec
        snapped = raw_sec
        guide = None
        for cand in candidates:
            d = abs(raw_sec - cand)
            if d < best_d:
                best_d = d
                snapped = cand
                guide = cand
        return snapped, guide

    def _is_item_track_locked(self, target: Optional[Tuple[str, int]]) -> bool:
        if not target or not isinstance(target, tuple):
            return False
        if len(target) == 3 and target[0] in ("anim_in", "anim_out"):
            tkey = target[1]
            return bool(hasattr(self.nle, "is_track_locked") and self.nle.is_track_locked(tkey))
        kind, _ = target
        tkey = "V1" if kind in ("clip", "V1_clip") else ("A1" if kind == "A1_clip" else kind)
        return bool(hasattr(self.nle, "is_track_locked") and self.nle.is_track_locked(tkey))

    def _handle_header_click(self, event, tkey: str):
        mx = event.x
        # Clicked Per-Track [+] / Action button on right side of track header
        if mx >= self.HEADER_W - 23:
            tspec = next((t for t in self.track_specs if t[0] == tkey), None)
            ttype = tspec[7] if (tspec and len(tspec) > 7) else ("text" if tkey.startswith("TXT") or tkey == "V3" else ("media" if tkey.startswith("MED") or tkey == "V2" else ("logo" if tkey.startswith("LOG") or tkey == "V4" else "video")))
            if ttype == "audio_item" or tkey == "A2" or tkey.startswith("AUD"):
                self.add_audio_file_dialog(self.playhead_sec)
            elif ttype == "logo" or tkey == "V4":
                self.on_add_element("logo", self.playhead_sec)
            elif ttype == "text" or tkey == "V3":
                self.on_add_element("text", self.playhead_sec)
            elif ttype == "media" or tkey == "V2":
                ar = self._is_ar()
                m = self._create_dark_menu()
                m.add_command(
                    label="⭐ " + ("إضافة أيقونة" if ar else "Add Icon"),
                    command=lambda: self.on_add_element("icon", self.playhead_sec),
                )
                m.add_command(
                    label="🖼️ " + ("إضافة صورة" if ar else "Add Image"),
                    command=lambda: self.on_add_element("image", self.playhead_sec),
                )
                try:
                    m.tk_popup(event.x_root, event.y_root)
                finally:
                    m.grab_release()
            elif tkey == "V1":
                self.split_at_playhead()
            elif tkey == "A1":
                self._show_silence_split_menu()
            return

        # Clicked Lock toggle (x: HEADER_W - 44 .. HEADER_W - 24)
        if self.HEADER_W - 45 <= mx < self.HEADER_W - 23:
            new_locked = self.nle.toggle_track_lock(tkey)
            self.on_modified()
            self.redraw()
            ar = self._is_ar()
            if new_locked:
                self.show_hud_toast("🔒 تم قفل المسار لمنع التعديل والقص" if ar else "🔒 Track locked against edits & cuts")
            else:
                self.show_hud_toast("🔓 تم إلغاء قفل المسار" if ar else "🔓 Track unlocked")
            return

        # Clicked Visibility / Mute toggle (left side of track header)
        self._toggle_track_visibility(tkey)

    def _toggle_track_visibility(self, tkey: str):
        self.nle.track_enabled[tkey] = not self.nle.track_enabled.get(tkey, True)
        self.on_modified()
        self.redraw()
        ar = self._is_ar()
        is_on = self.nle.track_enabled.get(tkey, True)
        app = self._get_app()
        if app and hasattr(app, "_apply_active_clip_playback_fx"):
            app._apply_active_clip_playback_fx()
            if hasattr(app, "_refresh_audio_inspector_status"):
                app._refresh_audio_inspector_status()
        if tkey == "A1":
            self.show_hud_toast("🔊 تم تفعيل صوت الفيديو الأصلي" if is_on else "🔇 تم كتم صوت الفيديو الأصلي بالكامل" if ar else ("🔊 Original video audio enabled" if is_on else "🔇 Original video audio muted"))
        elif tkey == "A2" or tkey.startswith("AUD"):
            self.show_hud_toast("🎵 تم تفعيل مسار الصوت المضاف" if is_on else "🔇 تم كتم مسار الصوت المضاف" if ar else ("🎵 Added audio track enabled" if is_on else "🔇 Added audio track muted"))
        elif tkey == "V1":
            self.show_hud_toast("👁️ تم إظهار مسار الفيديو" if is_on else "🚫 تم إخفاء مسار الفيديو" if ar else ("👁️ Video track shown" if is_on else "🚫 Video track hidden"))

    def _on_press(self, event):
        self.canvas.focus_set()
        if hasattr(self, "_canvas_tip"):
            self._canvas_tip.hide()
        mx, my = event.x, event.y
        self._drag_moved = False
        self._undo_pushed_for_drag = False
        self._snap_guide_sec = None

        # 1. Left Track Headers (Visibility/Mute, Lock, [+] Button, or Drag Reorder)
        if mx < self.HEADER_W:
            tkey = self._y_to_track(my)
            if tkey and tkey != "RULER":
                if 6 <= mx <= 35:
                    self._toggle_track_visibility(tkey)
                elif self.HEADER_W - 45 <= mx < self.HEADER_W - 23:
                    new_locked = self.nle.toggle_track_lock(tkey)
                    self.on_modified()
                    self.redraw()
                    ar = self._is_ar()
                    if new_locked:
                        self.show_hud_toast("🔒 تم قفل المسار لمنع التعديل والقص" if ar else "🔒 Track locked against edits & cuts")
                    else:
                        self.show_hud_toast("🔓 تم إلغاء قفل المسار" if ar else "🔓 Track unlocked")
                elif mx >= self.HEADER_W - 23:
                    self._handle_header_click(event, tkey)
                else:
                    self._drag_action = "reorder_track"
                    self._drag_track_key = tkey
                    self._drag_start_y = my
                    self._drag_start_x = mx
                    self.canvas.configure(cursor="arrow")
            return

        tot_dur = max(0.3, self.nle.total_duration)
        _vw, tot_px = self._viewport_metrics()
        self._drag_ref_tot_dur = tot_dur
        self._drag_ref_tot_px = tot_px
        px = self._sec_to_x(self.playhead_sec, tot_dur, tot_px)

        # 2. Ruler Keyframe Diamond click -> select specific channel keyframe for Delete / inspection
        if mx >= self.HEADER_W and my <= self.RULER_H:
            best_kf = None
            best_dist = 999.0
            for kx, ky, kt, k_kind, k_cidx, k_lt, k_ch, k_chs in getattr(self, "_kf_hit_boxes", []):
                dx = abs(mx - kx)
                if dx <= 10 and abs(my - ky) <= 10 and dx < best_dist:
                    best_dist = dx
                    best_kf = (kt, k_kind, k_cidx, k_lt, k_ch, k_chs)
            if best_kf is not None:
                self._selected_ruler_kf = best_kf
                self.playhead_sec = best_kf[0]
                self.on_scrub(best_kf[0], False)
                self.redraw()
                self._drag_action = None
                return

        if getattr(self, "_selected_ruler_kf", None) is not None:
            self._selected_ruler_kf = None

        # 2b. Ruler or Red Playhead Needle -> Scrub Playhead (O(1) update)
        if my <= self.RULER_H or abs(mx - px) <= 14:
            self._drag_action = "scrub"
            raw_sec = self._x_to_sec(max(self.HEADER_W, mx))
            if getattr(self, "snap_enabled", True):
                sec, guide = self._snap_time(raw_sec, ignore_ref="playhead")
                self._snap_guide_sec = guide
            else:
                sec = raw_sec
                self._snap_guide_sec = None
            self.playhead_sec = sec
            if not self._update_playhead_fast():
                self.redraw()
            self.on_scrub(sec, False)
            return

        # 3. Transition Placement Tool Mode
        if self.tool_mode == "transition_place":
            cut_hit = self._hit_test_cut_seam(mx, my, tol=26.0)
            if cut_hit is not None:
                cut_idx, cut_x, has_cut_trans, t_key, t_dur = cut_hit
                app = self._get_app()
                cur_k = "smoothleft"
                cur_dur = 0.5
                if app and hasattr(app, "_studio_trans_map") and hasattr(app, "trans_preset_var"):
                    cur_disp = app.trans_preset_var.get()
                    cur_k = app._studio_trans_map.get(cur_disp, "smoothleft")
                    try:
                        cur_dur = float(app.trans_dur_var.get())
                    except Exception:
                        cur_dur = 0.5
                self.assign_transition_to_cut(cut_idx, cur_k, cur_dur)
                info = get_transition_info(cur_k)
                lbl = info.get("label_ar") if self._is_ar() else info.get("label_en")
                self.show_hud_toast(f"✅ تم وضع انتقال ({lbl}) على القطع #{cut_idx+1}")
            else:
                ar = self._is_ar()
                self.show_hud_toast("⚠️ لم يتم العثور على قطع هنا! (قسّم الفيديو بـ Ctrl+B أولاً)" if ar else "⚠️ No cut seam found here! (Split with Ctrl+B first)")
            return

        # 4. Blade / Razor Mode -> Immediate Frame-Accurate Split on Any Track!
        if self.tool_mode == "blade":
            sec = self._x_to_sec(mx)
            hit_ref, _ = self._hit_test(mx, my)
            ar = self._is_ar()
            if hit_ref and self._is_item_track_locked(hit_ref):
                self.show_hud_toast("🔒 المسار مقفول ضد القص (قم بإلغاء القفل أولاً)" if ar else "🔒 Track is locked against cutting")
                return
            if (not hit_ref or hit_ref[0] in ("clip", "V1_clip", "A1_clip")) and self.nle.is_track_locked("V1"):
                self.show_hud_toast("🔒 مسار الفيديو الرئيسي مقفول ضد القص" if ar else "🔒 Video track is locked against cutting")
                return
            if hit_ref and hit_ref[0] not in ("clip", "V1_clip", "A1_clip"):
                new_i = self.nle.split_overlay_at(hit_ref[0], hit_ref[1], sec)
                if new_i is not None:
                    self.selected_ref = (hit_ref[0], new_i)
                    self.selected_items = {self.selected_ref}
                    self.on_select(self.selected_ref)
                    self.on_modified()
            else:
                new_c = self.nle.split_clip_at(sec)
                if new_c is not None:
                    target_kind = hit_ref[0] if (hit_ref and hit_ref[0] in ("V1_clip", "A1_clip")) else "clip"
                    self.selected_ref = (target_kind, new_c)
                    self.selected_items = {self.selected_ref}
                    self.on_select(self.selected_ref)
                    self.on_modified()
            self.playhead_sec = sec
            self.on_scrub(sec, True)
            self.redraw()
            return

        # 5. Select Mode -> Hit test clips & overlays first
        hit_ref, part = self._hit_test(mx, my)
        is_mod = bool(event.state & 0x0001 or event.state & 0x0004)

        # 4c. Check Animation Handle & Block click with user priority rules:
        # Rule 1: If multi-selection is active and click hits a selected item -> multi-selection has priority!
        # Rule 2: If clicking near overlay trim edges (part in "left", "right") -> overlay trimming has priority!
        # Rule 3: If an animation is already selected -> dragging it resizes the animation.
        # Rule 4: If text/overlay is selected -> clicking on body moves text; only clicking on the bead handle selects/resizes animation.
        # Rule 5: If unselected -> clicking bead handle selects animation; clicking edges/body selects/modifies text.
        if not is_mod and hit_ref and hit_ref[0] not in ("clip", "V1_clip", "A1_clip"):
            tkey, idx = hit_ref
            is_item_sel = ((tkey, idx) in self.selected_items) or (self.selected_ref == (tkey, idx))
            is_multi_sel = len(self.selected_items) > 1 and ((tkey, idx) in self.selected_items)

            # If multi-selection is active on this item, or clicking item trim edges, item has 100% priority!
            if not is_multi_sel and part not in ("left", "right"):
                item_anims = [ab for ab in getattr(self, "_anim_hit_boxes", []) if ab[1] == tkey and ab[2] == idx and ab[5] <= my <= ab[6]]
                for a_type, _tk, _i, ax0, ax1, y0, y1, s_sec, e_sec in item_anims:
                    is_this_anim_sel = (self.selected_ref == (a_type, tkey, idx)) or ((a_type, tkey, idx) in self.selected_items)
                    bead_x = ax1 if a_type == "anim_in" else ax0
                    is_bead_click = abs(mx - bead_x) <= 6

                    # If this animation is already selected, clicking anywhere on its block resizes it
                    if is_this_anim_sel:
                        is_in_block = (ax0 - 2 <= mx <= ax1 + 6) if a_type == "anim_in" else (ax0 - 6 <= mx <= ax1 + 2)
                        if is_in_block:
                            self._drag_action = "resize_anim_in" if a_type == "anim_in" else "resize_anim_out"
                            self._drag_target = (tkey, idx)
                            self._drag_start_x = mx
                            self._drag_moved = False
                            t_list = self.nle.get_track_list(tkey)
                            if 0 <= idx < len(t_list):
                                it = t_list[idx]
                                dur_k = "anim_dur_in" if a_type == "anim_in" else "anim_dur_out"
                                self._drag_anim_orig_dur = float(it.get(dur_k, it.get("anim_dur", 0.5)) or 0.5)
                            return

                    # If clicking specifically on the bead handle (whether item is selected or not)
                    elif is_bead_click:
                        self._drag_action = "resize_anim_in" if a_type == "anim_in" else "resize_anim_out"
                        self._drag_target = (tkey, idx)
                        self._drag_start_x = mx
                        self._drag_moved = False
                        t_list = self.nle.get_track_list(tkey)
                        if 0 <= idx < len(t_list):
                            it = t_list[idx]
                            dur_k = "anim_dur_in" if a_type == "anim_in" else "anim_dur_out"
                            self._drag_anim_orig_dur = float(it.get(dur_k, it.get("anim_dur", 0.5)) or 0.5)
                            self.selected_ref = (a_type, tkey, idx)
                            self.selected_items = {self.selected_ref}
                            self._sync_selection_refs()
                            self.on_select(self.selected_ref)
                            self.redraw()
                        return

        if hit_ref is not None:
            kind, idx = hit_ref
            if is_mod:
                if hit_ref in self.selected_items:
                    self.selected_items.remove(hit_ref)
                else:
                    self.selected_items.add(hit_ref)
            else:
                if hit_ref not in self.selected_items:
                    self.selected_items = {hit_ref}

            self._sync_selection_refs()
            self._drag_target = hit_ref
            self._drag_start_x = mx

            # Record origins for multi-drag
            self._drag_multi_origins.clear()
            self._drag_multi_audio_origins = {}
            for sel_k, sel_i in self.selected_items:
                if sel_k in ("clip", "V1_clip", "A1_clip"):
                    if 0 <= sel_i < len(self.nle.clips):
                        cl = self.nle.clips[sel_i]
                        if sel_k == "A1_clip":
                            self._drag_multi_origins[(sel_k, sel_i)] = float(cl.get("audio_tl_start", cl["tl_start"]))
                        else:
                            self._drag_multi_origins[(sel_k, sel_i)] = float(cl["tl_start"])
                            if cl.get("audio_tl_start") is not None:
                                self._drag_multi_audio_origins[(sel_k, sel_i)] = float(cl["audio_tl_start"])
                else:
                    t_list = self.nle.get_track_list(sel_k)
                    if 0 <= sel_i < len(t_list):
                        it = t_list[sel_i]
                        s0 = 0.0 if it.get("full_duration") else float(it.get("start_sec", 0.0))
                        e0 = tot_dur if it.get("full_duration") else float(it.get("end_sec", tot_dur))
                        self._drag_multi_origins[(sel_k, sel_i)] = (s0, e0)

            has_locked = any(self._is_item_track_locked(it) for it in self.selected_items)
            if has_locked:
                self._drag_action = "locked"
            elif part in ("left", "right") and len(self.selected_items) > 1 and (kind, idx) in self.selected_items:
                # Multi-item trim left or right
                self._drag_action = "trim_multi_left" if part == "left" else "trim_multi_right"
                self._drag_multi_trim_origins = {}
                self._drag_multi_sub_clips = {}
                tot_dur = self.nle.total_duration or 10.0
                for sel_k, sel_i in self.selected_items:
                    if sel_k in ("clip", "V1_clip", "A1_clip"):
                        if 0 <= sel_i < len(self.nle.clips):
                            cl = self.nle.clips[sel_i]
                            s0 = float(cl["src_start"])
                            e0 = float(cl["src_end"])
                            tl_s = float(cl["tl_start"])
                            self._drag_multi_trim_origins[(sel_k, sel_i)] = (s0, e0, tl_s)
                            if cl.get("sub_clips"):
                                self._drag_multi_sub_clips[(sel_k, sel_i)] = copy.deepcopy(cl["sub_clips"])
                    else:
                        t_list = self.nle.get_track_list(sel_k)
                        if 0 <= sel_i < len(t_list):
                            it = t_list[sel_i]
                            s0 = 0.0 if it.get("full_duration") else float(it.get("start_sec", 0.0))
                            e0 = tot_dur if it.get("full_duration") else float(it.get("end_sec", tot_dur))
                            self._drag_multi_trim_origins[(sel_k, sel_i)] = (s0, e0, s0)
            elif len(self.selected_items) == 1:
                if kind not in ("clip", "V1_clip", "A1_clip"):
                    it = self.nle.get_track_list(kind)[idx]
                    s0 = 0.0 if it.get("full_duration") else float(it.get("start_sec", 0.0))
                    e0 = tot_dur if it.get("full_duration") else float(it.get("end_sec", tot_dur))
                    self._drag_orig_s = s0
                    self._drag_orig_e = e0
                    if part == "left":
                        self._drag_action = "trim_ov_left"
                    elif part == "right":
                        self._drag_action = "trim_ov_right"
                    else:
                        self._drag_action = "move_ov"
                else:
                    cl = self.nle.clips[idx]
                    if kind == "A1_clip":
                        self._drag_orig_s = float(cl.get("audio_src_start", cl["src_start"]))
                        self._drag_orig_e = float(cl.get("audio_src_end", cl["src_end"]))
                        self._drag_orig_tl_s = float(cl.get("audio_tl_start", cl["tl_start"]))
                        self._drag_orig_audio_tl_s = self._drag_orig_tl_s
                    else:
                        self._drag_orig_s = float(cl["src_start"])
                        self._drag_orig_e = float(cl["src_end"])
                        self._drag_orig_tl_s = float(cl["tl_start"])
                        self._drag_orig_audio_tl_s = float(cl.get("audio_tl_start", cl["tl_start"]))
                    self._drag_orig_sub_clips = copy.deepcopy(cl["sub_clips"]) if cl.get("sub_clips") else None
                    if part == "left":
                        self._drag_action = "trim_clip_left"
                        self._drag_multi_origins = {("clip", j): float(self.nle.clips[j]["tl_start"]) for j in range(len(self.nle.clips))}
                    elif part == "right":
                        self._drag_action = "trim_clip_right"
                        self._drag_multi_origins = {("clip", j): float(self.nle.clips[j]["tl_start"]) for j in range(len(self.nle.clips))}
                    else:
                        self._drag_action = "move_or_click_clip"
            else:
                self._drag_action = "move_multi"
            self.redraw()
        else:
            # Clicked empty lane or gap -> Rubber-band Marquee Selection start!
            is_mod = bool(event.state & 0x0001 or event.state & 0x0004)
            if not is_mod:
                self.selected_items.clear()
                self._sync_selection_refs()
            self._drag_action = "marquee"
            self._marquee_start_x = mx
            self._marquee_start_y = my
            self._drag_start_x = mx
            raw_sec = self._x_to_sec(max(self.HEADER_W, mx))
            if getattr(self, "snap_enabled", True):
                sec, guide = self._snap_time(raw_sec, ignore_ref="playhead")
                self._snap_guide_sec = guide
            else:
                sec = raw_sec
                self._snap_guide_sec = None
            self.playhead_sec = sec
            self.redraw()
            self.on_scrub(sec, False)

    @staticmethod
    def _apply_subclips_trim(
        orig_subs: List[Dict[str, Any]],
        is_left: bool,
        dt_tl: float,
        src_max: float,
    ) -> Tuple[List[Dict[str, Any]], float]:
        """Trim or extend a compound clip's sub_clips list by dt_tl timeline seconds.

        Returns (new_sub_clips, actual_delta_tl) where actual_delta_tl is:
        - for is_left=True: positive when trimmed in (left edge moved right), negative when extended left.
        - for is_left=False: positive when extended right, negative when trimmed in (right edge moved left).
        """
        def _subs_dur(subs: List[Dict[str, Any]]) -> float:
            tot = 0.0
            for s in subs:
                spd = max(0.25, float(s.get("speed", 1.0) or 1.0))
                tot += max(0.0, float(s["src_end"]) - float(s["src_start"])) / spd
            return tot

        orig_dur = _subs_dur(orig_subs)
        if is_left:
            if dt_tl >= 0.0:
                rem = max(0.0, min(orig_dur - 0.12, dt_tl))
                new_subs: List[Dict[str, Any]] = []
                for i, sc in enumerate(orig_subs):
                    sc_c = copy.deepcopy(sc)
                    spd = max(0.25, float(sc_c.get("speed", 1.0) or 1.0))
                    s0 = float(sc_c["src_start"])
                    s1 = float(sc_c["src_end"])
                    d_tl = (s1 - s0) / spd
                    if rem > 0.0:
                        if rem >= d_tl - 0.05 and i < len(orig_subs) - 1:
                            rem -= d_tl
                            continue
                        sc_c["src_start"] = round(min(s1 - 0.12, s0 + rem * spd), 3)
                        rem = 0.0
                    new_subs.append(sc_c)
                if not new_subs:
                    new_subs = [copy.deepcopy(orig_subs[-1])]
            else:
                new_subs = copy.deepcopy(orig_subs)
                spd0 = max(0.25, float(new_subs[0].get("speed", 1.0) or 1.0))
                new_s0 = max(0.0, float(new_subs[0]["src_start"]) + dt_tl * spd0)
                new_subs[0]["src_start"] = round(new_s0, 3)
            actual_delta_tl = round(orig_dur - _subs_dur(new_subs), 3)
        else:
            if dt_tl >= 0.0:
                new_subs = copy.deepcopy(orig_subs)
                spd_last = max(0.25, float(new_subs[-1].get("speed", 1.0) or 1.0))
                new_e1 = min(src_max, float(new_subs[-1]["src_end"]) + dt_tl * spd_last)
                new_subs[-1]["src_end"] = round(new_e1, 3)
            else:
                rem = max(0.0, min(orig_dur - 0.12, -dt_tl))
                rev_subs: List[Dict[str, Any]] = []
                for i in range(len(orig_subs) - 1, -1, -1):
                    sc_c = copy.deepcopy(orig_subs[i])
                    spd = max(0.25, float(sc_c.get("speed", 1.0) or 1.0))
                    s0 = float(sc_c["src_start"])
                    s1 = float(sc_c["src_end"])
                    d_tl = (s1 - s0) / spd
                    if rem > 0.0:
                        if rem >= d_tl - 0.05 and i > 0:
                            rem -= d_tl
                            continue
                        sc_c["src_end"] = round(max(s0 + 0.12, s1 - rem * spd), 3)
                        rem = 0.0
                    rev_subs.append(sc_c)
                new_subs = list(reversed(rev_subs)) if rev_subs else [copy.deepcopy(orig_subs[0])]
            actual_delta_tl = round(_subs_dur(new_subs) - orig_dur, 3)

        return new_subs, actual_delta_tl

    def _on_drag(self, event):
        if not self._drag_action or self._drag_action == "locked":
            if self._drag_action == "locked" and abs(event.x - getattr(self, "_drag_start_x", event.x)) > 5:
                ar = self._is_ar()
                self.show_hud_toast("🔒 المسار مقفول (قم بإلغاء القفل أولاً للتحريك أو التعديل)" if ar else "🔒 Track is locked (unlock to move or trim)")
            return
        mx = event.x
        dx_px = mx - self._drag_start_x
        if abs(dx_px) > 3 or abs(event.y - getattr(self, "_drag_start_y", event.y)) > 3:
            self._drag_moved = True

        if self._drag_action in ("resize_anim_in", "resize_anim_out"):
            if not self._undo_pushed_for_drag:
                self.nle.push_undo()
                self._undo_pushed_for_drag = True
            tkey, idx = self._drag_target
            tlist = self.nle.get_track_list(tkey)
            if 0 <= idx < len(tlist):
                it = tlist[idx]
                s_sec = float(it.get("start_sec", 0.0))
                e_sec = float(it.get("end_sec", s_sec + 5.0))
                max_dur = max(0.15, (e_sec - s_sec) * 0.48)
                px_per_sec = max(1.0, self._drag_ref_tot_px / max(0.1, self._drag_ref_tot_dur))
                dt = dx_px / px_per_sec

                if self._drag_action == "resize_anim_in":
                    new_d = round(max(0.10, min(max_dur, min(3.0, self._drag_anim_orig_dur + dt))), 2)
                    it["anim_dur"] = new_d
                    it["anim_dur_in"] = new_d
                else:
                    new_d = round(max(0.10, min(max_dur, min(3.0, self._drag_anim_orig_dur - dt))), 2)
                    it["anim_dur"] = new_d
                    it["anim_dur_out"] = new_d

                self.redraw()
                ar = self._is_ar()
                side_str = "الدخول" if self._drag_action == "resize_anim_in" else "الخروج"
                self.show_hud_toast(f"⏱ مدة حركة {side_str}: {new_d:.2f}s" if ar else f"⏱ Animation Duration: {new_d:.2f}s")
            return

        if self._drag_action == "reorder_track":
            dest_tkey = self._y_to_track(event.y)
            self._draw_reorder_indicator(event.y, dest_tkey)
            return

        if self._drag_action == "marquee":
            c = self.canvas
            c.delete("marquee_box")
            x0 = min(self._marquee_start_x, mx)
            y0 = min(self._marquee_start_y, event.y)
            x1 = max(self._marquee_start_x, mx)
            y1 = max(self._marquee_start_y, event.y)
            c.create_rectangle(
                x0, y0, x1, y1,
                fill="#1f6feb",
                outline="#58a6ff",
                width=1.5,
                stipple="gray25",
                tags="marquee_box",
            )
            # Find all items intersecting marquee box
            box_sel = set()
            for kind, idx, bx0, by0, bx1, by1 in self._item_hit_boxes:
                if not (bx1 < x0 or bx0 > x1 or by1 < y0 or by0 > y1):
                    box_sel.add((kind, idx))
            is_mod = bool(event.state & 0x0001 or event.state & 0x0004)
            if is_mod:
                self.selected_items.update(box_sel)
            else:
                self.selected_items = box_sel
            self._sync_selection_refs()
            return

        if self._drag_action == "scrub":
            raw_sec = self._x_to_sec(max(self.HEADER_W, mx))
            if getattr(self, "snap_enabled", True):
                sec, guide = self._snap_time(raw_sec, ignore_ref="playhead")
                self._snap_guide_sec = guide
            else:
                sec = raw_sec
                self._snap_guide_sec = None
            self.playhead_sec = sec
            if not self._update_playhead_fast():
                self.redraw()
            self.on_scrub(sec, False)
            return

        dt_sec = (dx_px / max(1.0, self._drag_ref_tot_px)) * self._drag_ref_tot_dur

        if self._drag_action == "move_multi" and abs(dx_px) > 3:
            if not self._undo_pushed_for_drag:
                self.nle.push_undo()
                self._undo_pushed_for_drag = True

            # Calculate earliest start time across all selected items to prevent pushing items < 0.0
            min_s0 = None
            items_bounds = {}
            tot_dur = self.nle.total_duration or 10.0

            for sel_k, sel_i in self.selected_items:
                s0, e0 = None, None
                if sel_k in ("clip", "V1_clip", "A1_clip"):
                    if 0 <= sel_i < len(self.nle.clips):
                        cl = self.nle.clips[sel_i]
                        if sel_k == "A1_clip":
                            s0 = self._drag_multi_origins.get((sel_k, sel_i), float(cl.get("audio_tl_start", cl["tl_start"])))
                            dur = float(cl.get("audio_tl_dur", cl.get("tl_dur", cl["src_end"] - cl["src_start"])))
                            e0 = s0 + dur
                        else:
                            s0 = self._drag_multi_origins.get((sel_k, sel_i), float(cl["tl_start"]))
                            dur = float(cl.get("tl_dur", cl["src_end"] - cl["src_start"]))
                            e0 = s0 + dur
                else:
                    t_list = self.nle.get_track_list(sel_k)
                    if 0 <= sel_i < len(t_list):
                        it = t_list[sel_i]
                        orig_pair = self._drag_multi_origins.get((sel_k, sel_i))
                        if orig_pair:
                            s0, e0 = orig_pair
                        else:
                            s0 = 0.0 if it.get("full_duration") else float(it.get("start_sec", 0.0))
                            e0 = tot_dur if it.get("full_duration") else float(it.get("end_sec", tot_dur))
                if s0 is not None and e0 is not None:
                    items_bounds[(sel_k, sel_i)] = (s0, e0)
                    if min_s0 is None or s0 < min_s0:
                        min_s0 = s0

            # Clamp dt_sec so no item goes before 0.0 (preserving relative spacing)
            if min_s0 is not None:
                dt_sec = max(-min_s0, dt_sec)

            snapped_dt = dt_sec
            self._snap_guide_sec = None

            # Magnet Snapping for Multi-Item Movement
            if getattr(self, "snap_enabled", True) and items_bounds:
                best_dist = float("inf")
                best_guide = None
                best_snap_dt = None

                # Test handle item first if present, then all other items
                items_order = []
                if self._drag_target and self._drag_target in items_bounds:
                    items_order.append(self._drag_target)
                for it_ref in items_bounds:
                    if it_ref not in items_order:
                        items_order.append(it_ref)

                for it_ref in items_order:
                    s0, e0 = items_bounds[it_ref]
                    is_primary = (it_ref == self._drag_target)

                    # 1. Test start edge snap
                    cand_s = s0 + dt_sec
                    snap_s, guide_s = self._snap_time(cand_s, ignore_ref=self.selected_items)
                    if guide_s is not None:
                        dist = abs(cand_s - guide_s)
                        effective_dist = dist * 0.85 if is_primary else dist
                        cand_dt = guide_s - s0
                        # Ensure candidate snap doesn't push any item < 0.0
                        if min_s0 is None or (min_s0 + cand_dt >= -0.001):
                            if effective_dist < best_dist:
                                best_dist = effective_dist
                                best_guide = guide_s
                                best_snap_dt = cand_dt

                    # 2. Test end edge snap
                    cand_e = e0 + dt_sec
                    snap_e, guide_e = self._snap_time(cand_e, ignore_ref=self.selected_items)
                    if guide_e is not None:
                        dist = abs(cand_e - guide_e)
                        effective_dist = dist * 0.85 if is_primary else dist
                        cand_dt = guide_e - e0
                        # Ensure candidate snap doesn't push any item < 0.0
                        if min_s0 is None or (min_s0 + cand_dt >= -0.001):
                            if effective_dist < best_dist:
                                best_dist = effective_dist
                                best_guide = guide_e
                                best_snap_dt = cand_dt

                if best_snap_dt is not None:
                    snapped_dt = best_snap_dt
                    self._snap_guide_sec = best_guide

            for sel_k, sel_i in self.selected_items:
                if sel_k in ("clip", "V1_clip", "A1_clip"):
                    if 0 <= sel_i < len(self.nle.clips):
                        cl = self.nle.clips[sel_i]
                        if sel_k == "A1_clip":
                            orig_a_tl = self._drag_multi_origins.get((sel_k, sel_i), float(cl.get("audio_tl_start", cl["tl_start"])))
                            cl["audio_tl_start"] = round(max(0.0, orig_a_tl + snapped_dt), 3)
                            if "audio_tl_dur" not in cl:
                                cl["audio_tl_dur"] = float(cl.get("tl_dur", cl["src_end"] - cl["src_start"]))
                        elif sel_k == "V1_clip":
                            if cl.get("audio_tl_start") is None:
                                cl["audio_tl_start"] = float(cl["tl_start"])
                                cl["audio_tl_dur"] = float(cl.get("tl_dur", cl["src_end"] - cl["src_start"]))
                                cl["audio_src_start"] = float(cl["src_start"])
                                cl["audio_src_end"] = float(cl["src_end"])
                            orig_tl = self._drag_multi_origins.get((sel_k, sel_i), float(cl["tl_start"]))
                            cl["tl_start"] = round(max(0.0, orig_tl + snapped_dt), 3)
                        else:  # "clip" (linked)
                            orig_tl = self._drag_multi_origins.get((sel_k, sel_i), float(cl["tl_start"]))
                            cl["tl_start"] = round(max(0.0, orig_tl + snapped_dt), 3)
                            if cl.get("audio_tl_start") is not None:
                                orig_a_tl = getattr(self, "_drag_multi_audio_origins", {}).get((sel_k, sel_i), float(cl["audio_tl_start"]))
                                cl["audio_tl_start"] = round(max(0.0, orig_a_tl + snapped_dt), 3)
                else:
                    t_list = self.nle.get_track_list(sel_k)
                    if 0 <= sel_i < len(t_list):
                        it = t_list[sel_i]
                        orig_pair = self._drag_multi_origins.get((sel_k, sel_i))
                        if orig_pair:
                            s0, e0 = orig_pair
                            span = max(0.2, e0 - s0)
                            new_s = max(0.0, s0 + snapped_dt)
                            it["full_duration"] = False
                            it["start_sec"] = round(new_s, 2)
                            it["end_sec"] = round(new_s + span, 2)
            self.nle.recompute_timeline(pack_gaps=False)
            self.redraw()
            return

        if self._drag_action in ("trim_multi_left", "trim_multi_right"):
            if not self._undo_pushed_for_drag:
                self.nle.push_undo()
                self._undo_pushed_for_drag = True

            is_left = (self._drag_action == "trim_multi_left")
            tot_dur = self.nle.total_duration or 10.0

            # Snap against timeline using the dragged reference item
            snapped_dt = dt_sec
            if getattr(self, "snap_enabled", True) and self._drag_target:
                ref_orig = getattr(self, "_drag_multi_trim_origins", {}).get(self._drag_target)
                if ref_orig:
                    s0, e0, _ = ref_orig
                    target_time = (s0 + dt_sec) if is_left else (e0 + dt_sec)
                    snapped_t, guide = self._snap_time(target_time, self._drag_target)
                    self._snap_guide_sec = guide
                    if snapped_t is not None:
                        snapped_dt = snapped_t - (s0 if is_left else e0)
                else:
                    self._snap_guide_sec = None
            else:
                self._snap_guide_sec = None

            for (sel_k, sel_i), (s0, e0, tl_s0) in getattr(self, "_drag_multi_trim_origins", {}).items():
                if sel_k in ("clip", "V1_clip", "A1_clip"):
                    if 0 <= sel_i < len(self.nle.clips):
                        cl = self.nle.clips[sel_i]
                        orig_subs = getattr(self, "_drag_multi_sub_clips", {}).get((sel_k, sel_i))
                        if orig_subs and sel_k != "A1_clip":
                            src_max = max(1.0, float(self.nle.source_duration or tot_dur))
                            new_subs, actual_dt = self._apply_subclips_trim(orig_subs, is_left, snapped_dt, src_max)
                            cl["sub_clips"] = new_subs
                            if is_left and (not self.nle.ripple_mode or actual_dt < 0.0):
                                cl["tl_start"] = round(max(0.0, tl_s0 + actual_dt), 3)
                        else:
                            spd = max(0.25, float(cl.get("speed", 1.0)))
                            if is_left:
                                new_s = max(0.0, min(e0 - 0.12, s0 + snapped_dt * spd))
                                cl["src_start"] = round(new_s, 3)
                                delta_tl = (new_s - s0) / spd
                                if not self.nle.ripple_mode or delta_tl < 0.0:
                                    cl["tl_start"] = round(max(0.0, tl_s0 + delta_tl), 3)
                            else:
                                src_max = max(1.0, float(self.nle.source_duration or tot_dur))
                                new_e = min(src_max, max(s0 + 0.12, e0 + snapped_dt * spd))
                                cl["src_end"] = round(new_e, 3)
                else:
                    t_list = self.nle.get_track_list(sel_k)
                    if 0 <= sel_i < len(t_list):
                        it = t_list[sel_i]
                        it["full_duration"] = False
                        if is_left:
                            new_s = max(0.0, min(e0 - 0.15, s0 + snapped_dt))
                            it["start_sec"] = round(new_s, 2)
                            it["end_sec"] = round(e0, 2)
                        else:
                            new_e = max(s0 + 0.15, e0 + snapped_dt)
                            it["start_sec"] = round(s0, 2)
                            it["end_sec"] = round(new_e, 2)

            self.nle.recompute_timeline(pack_gaps=False)
            self.redraw()
            return

        if not self._drag_target:
            return
        kind, idx = self._drag_target

        if kind not in ("clip", "V1_clip", "A1_clip"):
            t_list = self.nle.get_track_list(kind)
            if not (0 <= idx < len(t_list)):
                return
            it = t_list[idx]
            if it.get("full_duration", False) and self._drag_action == "move_ov" and abs(dx_px) < 6:
                return
            if not self._undo_pushed_for_drag:
                self.nle.push_undo()
                self._undo_pushed_for_drag = True
            it["full_duration"] = False

            if self._drag_action == "move_ov":
                span = max(0.2, self._drag_orig_e - self._drag_orig_s)
                raw_s = max(0.0, self._drag_orig_s + dt_sec)
                snapped_s, guide = self._snap_time(raw_s, self._drag_target)
                if guide is None:
                    snapped_e, guide_e = self._snap_time(raw_s + span, self._drag_target)
                    if guide_e is not None:
                        snapped_s = max(0.0, snapped_e - span)
                        guide = guide_e
                self._snap_guide_sec = guide
                it["start_sec"] = round(snapped_s, 2)
                it["end_sec"] = round(snapped_s + span, 2)

            elif self._drag_action == "trim_ov_left":
                raw_s = max(0.0, min(self._drag_orig_e - 0.2, self._drag_orig_s + dt_sec))
                snapped_s, guide = self._snap_time(raw_s, self._drag_target)
                snapped_s = min(self._drag_orig_e - 0.2, snapped_s)
                self._snap_guide_sec = guide
                it["start_sec"] = round(snapped_s, 2)
                it["end_sec"] = round(self._drag_orig_e, 2)

            elif self._drag_action == "trim_ov_right":
                raw_e = max(self._drag_orig_s + 0.2, self._drag_orig_e + dt_sec)
                snapped_e, guide = self._snap_time(raw_e, self._drag_target)
                snapped_e = max(self._drag_orig_s + 0.2, snapped_e)
                self._snap_guide_sec = guide
                it["start_sec"] = round(self._drag_orig_s, 2)
                it["end_sec"] = round(snapped_e, 2)

            self.redraw()

        elif kind in ("clip", "V1_clip", "A1_clip") and 0 <= idx < len(self.nle.clips):
            cl = self.nle.clips[idx]
            spd = max(0.25, float(cl.get("speed", 1.0)))
            src_max = max(1.0, float(self.nle.source_duration or self._drag_ref_tot_dur))

            if self._drag_action == "trim_clip_left":
                if not self._undo_pushed_for_drag:
                    self.nle.push_undo()
                    self._undo_pushed_for_drag = True
                prev_end = float(self.nle.clips[idx - 1]["tl_end"]) if idx > 0 else 0.0
                orig_subs = getattr(self, "_drag_orig_sub_clips", None)
                if orig_subs and kind in ("clip", "V1_clip"):
                    eff_dt = dt_sec
                    if eff_dt < 0.0 and (self._drag_orig_tl_s + eff_dt) < prev_end:
                        eff_dt = min(0.0, prev_end - self._drag_orig_tl_s)
                    new_subs, delta_tl = self._apply_subclips_trim(orig_subs, True, eff_dt, src_max)
                    if kind == "V1_clip" and cl.get("audio_tl_start") is None:
                        cl["audio_tl_start"] = float(cl["tl_start"])
                        cl["audio_tl_dur"] = float(cl.get("tl_dur", cl["src_end"] - cl["src_start"]))
                        cl["audio_src_start"] = float(cl["src_start"])
                        cl["audio_src_end"] = float(cl["src_end"])
                    cl["sub_clips"] = new_subs
                    if (not self.nle.ripple_mode) or (delta_tl < 0.0):
                        cl["tl_start"] = round(max(prev_end, self._drag_orig_tl_s + delta_tl), 3)
                    self.nle.recompute_timeline(pack_gaps=False)
                    self.redraw()
                else:
                    eff_dt = dt_sec
                    if kind in ("clip", "V1_clip") and eff_dt < 0.0 and (self._drag_orig_tl_s + eff_dt) < prev_end:
                        eff_dt = min(0.0, prev_end - self._drag_orig_tl_s)
                    new_s = max(0.0, min(self._drag_orig_e - 0.12, self._drag_orig_s + eff_dt * spd))
                    delta_tl = (new_s - self._drag_orig_s) / spd
                    if kind == "A1_clip":
                        cl["audio_src_start"] = round(new_s, 3)
                        if "audio_src_end" not in cl:
                            cl["audio_src_end"] = float(cl["src_end"])
                        cl["audio_tl_start"] = round(max(0.0, self._drag_orig_audio_tl_s + delta_tl), 3)
                        cl["audio_tl_dur"] = round(max(0.1, (float(cl["audio_src_end"]) - new_s) / spd), 3)
                        self.redraw()
                    elif kind == "V1_clip":
                        if cl.get("audio_tl_start") is None:
                            cl["audio_tl_start"] = float(cl["tl_start"])
                            cl["audio_tl_dur"] = float(cl.get("tl_dur", cl["src_end"] - cl["src_start"]))
                            cl["audio_src_start"] = float(cl["src_start"])
                            cl["audio_src_end"] = float(cl["src_end"])
                        cl["src_start"] = round(new_s, 3)
                        if (not self.nle.ripple_mode) or (delta_tl < 0.0):
                            cl["tl_start"] = round(max(prev_end, self._drag_orig_tl_s + delta_tl), 3)
                        self.nle.recompute_timeline(pack_gaps=False)
                        self.redraw()
                    else:  # kind == "clip"
                        cl["src_start"] = round(new_s, 3)
                        if cl.get("audio_tl_start") is not None:
                            cl["audio_src_start"] = round(new_s, 3)
                            cl["audio_tl_start"] = round(max(0.0, self._drag_orig_audio_tl_s + delta_tl), 3)
                            cl["audio_tl_dur"] = round(max(0.1, (float(cl.get("audio_src_end", cl["src_end"])) - new_s) / spd), 3)
                        if (not self.nle.ripple_mode) or (delta_tl < 0.0):
                            cl["tl_start"] = round(max(prev_end, self._drag_orig_tl_s + delta_tl), 3)
                        self.nle.recompute_timeline(pack_gaps=False)
                        self.redraw()

            elif self._drag_action == "trim_clip_right":
                if not self._undo_pushed_for_drag:
                    self.nle.push_undo()
                    self._undo_pushed_for_drag = True
                orig_subs = getattr(self, "_drag_orig_sub_clips", None)
                if orig_subs and kind in ("clip", "V1_clip"):
                    new_subs, delta_tl = self._apply_subclips_trim(orig_subs, False, dt_sec, src_max)
                    if kind == "V1_clip" and cl.get("audio_tl_start") is None:
                        cl["audio_tl_start"] = float(cl["tl_start"])
                        cl["audio_tl_dur"] = float(cl.get("tl_dur", cl["src_end"] - cl["src_start"]))
                        cl["audio_src_start"] = float(cl["src_start"])
                        cl["audio_src_end"] = float(cl["src_end"])
                    cl["sub_clips"] = new_subs
                    if self.nle.ripple_mode and idx < len(self.nle.clips) - 1:
                        for j in range(idx + 1, len(self.nle.clips)):
                            orig_start = self._drag_multi_origins.get(("clip", j), float(self.nle.clips[j]["tl_start"]))
                            self.nle.clips[j]["tl_start"] = round(max(0.0, orig_start + delta_tl), 3)
                    self.nle.recompute_timeline(pack_gaps=False)
                    self.redraw()
                else:
                    new_e = max(self._drag_orig_s + 0.12, min(src_max, self._drag_orig_e + dt_sec * spd))
                    if kind == "A1_clip":
                        cl["audio_src_end"] = round(new_e, 3)
                        if "audio_src_start" not in cl:
                            cl["audio_src_start"] = float(cl["src_start"])
                        if "audio_tl_start" not in cl:
                            cl["audio_tl_start"] = float(cl["tl_start"])
                        cl["audio_tl_dur"] = round(max(0.1, (new_e - float(cl["audio_src_start"])) / spd), 3)
                        self.redraw()
                    elif kind == "V1_clip":
                        if cl.get("audio_tl_start") is None:
                            cl["audio_tl_start"] = float(cl["tl_start"])
                            cl["audio_tl_dur"] = float(cl.get("tl_dur", cl["src_end"] - cl["src_start"]))
                            cl["audio_src_start"] = float(cl["src_start"])
                            cl["audio_src_end"] = float(cl["src_end"])
                        cl["src_end"] = round(new_e, 3)
                        if self.nle.ripple_mode and idx < len(self.nle.clips) - 1:
                            delta_tl = (new_e - self._drag_orig_e) / spd
                            for j in range(idx + 1, len(self.nle.clips)):
                                orig_start = self._drag_multi_origins.get(("clip", j), float(self.nle.clips[j]["tl_start"]))
                                self.nle.clips[j]["tl_start"] = round(max(0.0, orig_start + delta_tl), 3)
                        self.nle.recompute_timeline(pack_gaps=False)
                        self.redraw()
                    else:  # kind == "clip"
                        cl["src_end"] = round(new_e, 3)
                        if cl.get("audio_tl_start") is not None:
                            cl["audio_src_end"] = round(new_e, 3)
                            cl["audio_tl_dur"] = round(max(0.1, (new_e - float(cl.get("audio_src_start", cl["src_start"]))) / spd), 3)
                        if self.nle.ripple_mode and idx < len(self.nle.clips) - 1:
                            delta_tl = (new_e - self._drag_orig_e) / spd
                            for j in range(idx + 1, len(self.nle.clips)):
                                orig_start = self._drag_multi_origins.get(("clip", j), float(self.nle.clips[j]["tl_start"]))
                                self.nle.clips[j]["tl_start"] = round(max(0.0, orig_start + delta_tl), 3)
                        self.nle.recompute_timeline(pack_gaps=False)
                        self.redraw()

            elif self._drag_action == "move_or_click_clip" and abs(dx_px) > 4:
                if not self._undo_pushed_for_drag:
                    self.nle.push_undo()
                    self._undo_pushed_for_drag = True
                if kind == "A1_clip":
                    raw_a_s = max(0.0, self._drag_orig_audio_tl_s + dt_sec)
                    snapped_a_s, guide = self._snap_time(raw_a_s, ignore_ref=("A1_clip", idx))
                    self._snap_guide_sec = guide
                    v_s = float(cl.get("tl_start", 0.0))
                    if abs(snapped_a_s - v_s) <= 0.04:
                        cl.pop("audio_tl_start", None)
                        cl.pop("audio_tl_dur", None)
                        cl.pop("audio_src_start", None)
                        cl.pop("audio_src_end", None)
                    else:
                        cl["audio_tl_start"] = round(snapped_a_s, 3)
                        if "audio_tl_dur" not in cl:
                            cl["audio_tl_dur"] = round(float(cl.get("tl_dur", cl["src_end"] - cl["src_start"])), 3)
                        if "audio_src_start" not in cl:
                            cl["audio_src_start"] = float(cl["src_start"])
                        if "audio_src_end" not in cl:
                            cl["audio_src_end"] = float(cl["src_end"])
                    self.redraw()
                elif kind == "V1_clip":
                    if cl.get("audio_tl_start") is None:
                        cl["audio_tl_start"] = float(cl["tl_start"])
                        cl["audio_tl_dur"] = float(cl.get("tl_dur", cl["src_end"] - cl["src_start"]))
                        cl["audio_src_start"] = float(cl["src_start"])
                        cl["audio_src_end"] = float(cl["src_end"])
                    raw_tl_s = max(0.0, self._drag_orig_tl_s + dt_sec)
                    snapped_tl_s, guide = self._snap_time(raw_tl_s, ignore_ref=("V1_clip", idx))
                    self._snap_guide_sec = guide
                    new_idx = self.nle.move_clip_to_time(idx, snapped_tl_s, push_undo=False)
                    self._drag_target = (kind, new_idx)
                    self.selected_ref = (kind, new_idx)
                    self._sync_selection_refs()
                    self.redraw()
                else:  # kind == "clip" (linked)
                    raw_tl_s = max(0.0, self._drag_orig_tl_s + dt_sec)
                    snapped_tl_s, guide = self._snap_time(raw_tl_s, ignore_ref=("clip", idx))
                    self._snap_guide_sec = guide
                    new_idx = self.nle.move_clip_to_time(idx, snapped_tl_s, push_undo=False)
                    if self.nle.clips[new_idx].get("audio_tl_start") is not None:
                        self.nle.clips[new_idx]["audio_tl_start"] = round(max(0.0, self._drag_orig_audio_tl_s + dt_sec), 3)
                    self._drag_target = (kind, new_idx)
                    self.selected_ref = (kind, new_idx)
                    self._sync_selection_refs()
                    self.redraw()

    def _on_release(self, event):
        act = self._drag_action
        self._drag_action = None
        self._snap_guide_sec = None

        if act in ("resize_anim_in", "resize_anim_out"):
            self.on_modified()
            self._sync_selection_refs()
            app = self._get_app()
            if app and hasattr(app, "_save_settings"):
                app._save_settings()
            if app and hasattr(app, "_update_inspector_properties"):
                app._update_inspector_properties()
            if app and hasattr(app, "_render_player_studio_canvas"):
                app._render_player_studio_canvas()
            self.redraw()
            return

        if act == "reorder_track":
            self.canvas.delete("reorder_guide")
            self.canvas.configure(cursor="arrow")
            if self._drag_moved:
                dest_tkey = self._y_to_track(event.y)
                if dest_tkey and dest_tkey != "RULER":
                    self._reorder_track_to(self._drag_track_key, dest_tkey, event.y)
            return
        elif act == "marquee":
            self.canvas.delete("marquee_box")
            if not self._drag_moved:
                raw_sec = self._x_to_sec(max(self.HEADER_W, event.x))
                if getattr(self, "snap_enabled", True):
                    sec, _ = self._snap_time(raw_sec, ignore_ref="playhead")
                else:
                    sec = raw_sec
                self._snap_guide_sec = None
                self.playhead_sec = sec
                self.redraw()
                self.on_scrub(sec, True)
            else:
                self.redraw()
            return
        elif act in ("move_multi", "trim_multi_left", "trim_multi_right"):
            self.nle.recompute_timeline(pack_gaps=False)
            self.on_modified()
            self._sync_selection_refs()
            self.redraw()
            return
        elif act == "scrub":
            raw_sec = self._x_to_sec(max(self.HEADER_W, event.x))
            if getattr(self, "snap_enabled", True):
                sec, _ = self._snap_time(raw_sec, ignore_ref="playhead")
            else:
                sec = raw_sec
            self._snap_guide_sec = None
            self.playhead_sec = sec
            self.redraw()
            self.on_scrub(sec, True)
        elif act == "move_or_click_clip" and not self._drag_moved:
            raw_sec = self._x_to_sec(max(self.HEADER_W, event.x))
            if getattr(self, "snap_enabled", True):
                sec, _ = self._snap_time(raw_sec, ignore_ref="playhead")
            else:
                sec = raw_sec
            self._snap_guide_sec = None
            self.playhead_sec = sec
            self.redraw()
            self.on_scrub(sec, True)
            if self.selected_ref:
                self.on_select(self.selected_ref)
        elif act:
            self.on_modified()
            if self.selected_ref:
                self.on_select(self.selected_ref)
            self.redraw()

    def _on_hover(self, event):
        mx, my = event.x, event.y
        ar = self._is_ar()
        tip = getattr(self, "_canvas_tip", None)

        # 1. Left Track Headers Area
        if mx < self.HEADER_W:
            if self._hover_blade_sec is not None:
                self._hover_blade_sec = None
                if not self._update_blade_preview_fast():
                    self.redraw()
            tkey = self._y_to_track(my)
            if not tkey or tkey == "RULER":
                self.canvas.configure(cursor="arrow")
                if tip:
                    tip.hide()
                return

            tspec = next((t for t in self.track_specs if t[0] == tkey), None)
            lbl = (tspec[4] if ar else tspec[5]) if tspec else tkey
            en = self.nle.track_enabled.get(tkey, True)
            is_locked = bool(hasattr(self.nle, "is_track_locked") and self.nle.is_track_locked(tkey))

            if 6 <= mx <= 35:
                # Eye / Mute toggle
                self.canvas.configure(cursor="hand2")
                if tkey == "A1":
                    txt_ar = "🔊 انقر لكتم صوت الفيديو الأصلي (A1)" if en else "🔇 انقر لتفعيل وتشغيل صوت الفيديو الأصلي (A1)"
                    txt_en = "🔊 Click to Mute Original Audio (A1)" if en else "🔇 Click to Unmute Original Audio (A1)"
                elif tkey in ("A2", "AUD") or tkey.startswith("AUD"):
                    txt_ar = f"🔊 انقر لكتم مسار الصوت ({lbl})" if en else f"🔇 انقر لتفعيل مسار الصوت ({lbl})"
                    txt_en = f"🔊 Click to Mute Audio Track ({lbl})" if en else f"🔇 Click to Unmute Audio Track ({lbl})"
                elif tkey == "V1":
                    txt_ar = "👁️ انقر لإخفاء مسار الفيديو (V1)" if en else "🚫 انقر لإظهار مسار الفيديو (V1)"
                    txt_en = "👁️ Click to Hide Video Track (V1)" if en else "🚫 Click to Show Video Track (V1)"
                else:
                    txt_ar = f"👁️ انقر لإخفاء طبقة ({lbl})" if en else f"🚫 انقر لإظهار طبقة ({lbl})"
                    txt_en = f"👁️ Click to Hide Track ({lbl})" if en else f"🚫 Click to Show Track ({lbl})"
                if tip:
                    tip.show(txt_ar, txt_en, event.x_root, event.y_root)
            elif self.HEADER_W - 45 <= mx < self.HEADER_W - 23:
                # Lock toggle
                self.canvas.configure(cursor="hand2")
                txt_ar = f"🔒 مسار ({lbl}) مقفول ضد التعديل والقص\n💡 انقر لإلغاء القفل" if is_locked else f"🔓 مسار ({lbl}) مفتوح للتعديل\n💡 انقر لقفل المسار لمنع التعديل والقص بالخطأ"
                txt_en = f"🔒 Track ({lbl}) is Locked against edits\n💡 Click to unlock" if is_locked else f"🔓 Track ({lbl}) is Unlocked\n💡 Click to lock track"
                if tip:
                    tip.show(txt_ar, txt_en, event.x_root, event.y_root)
            elif mx >= self.HEADER_W - 23:
                # Action [+] button
                self.canvas.configure(cursor="hand2")
                if tkey == "V1":
                    txt_ar = "✂️ تقسيم الفيديو عند المؤشر (Ctrl+B)"
                    txt_en = "✂️ Split video at playhead (Ctrl+B)"
                elif tkey == "A1":
                    txt_ar = "🔇 كتم المقاطع الصامتة تلقائياً أو تقسيم مسار الصوت"
                    txt_en = "🔇 Auto-mute silence or split audio"
                elif tkey == "A2" or tkey.startswith("AUD"):
                    txt_ar = "🎵 إضافة ملف صوتي جديد (موسيقى / مؤثرات)"
                    txt_en = "🎵 Add new audio file (music / SFX)"
                elif tkey == "V2" or tkey.startswith("MED"):
                    txt_ar = "⭐ إضافة أيقونة أو شارة أو صورة خارجية عند المؤشر"
                    txt_en = "⭐ Add icon badge or image at playhead"
                elif tkey == "V3" or tkey.startswith("TXT"):
                    txt_ar = "📝 إضافة نص أو ترجمة متحركة عند المؤشر"
                    txt_en = "📝 Add animated text or subtitle at playhead"
                elif tkey == "V4" or tkey.startswith("LOG"):
                    txt_ar = "🛡️ إضافة شعار أو علامة مائية عند المؤشر"
                    txt_en = "🛡️ Add logo or watermark at playhead"
                else:
                    txt_ar = f"➕ إضافة عنصر جديد إلى مسار ({lbl})"
                    txt_en = f"➕ Add item to track ({lbl})"
                if tip:
                    tip.show(txt_ar, txt_en, event.x_root, event.y_root)
            else:
                # Track header label (reorder drag handle)
                self.canvas.configure(cursor="arrow")
                txt_ar = f"↕️ اضغط واسحب للأعلى أو للأسفل لتغيير ترتيب مسار ({lbl})\n💡 أو انقر بزر الفأرة الأيمن لخيارات الطبقة"
                txt_en = f"↕️ Click and Drag Up/Down to reorder track ({lbl})\n💡 Or Right-click for track options"
                if tip:
                    tip.show(txt_ar, txt_en, event.x_root, event.y_root)
            return

        # 2. Ruler or Playhead Area
        tot_dur = max(0.3, self.nle.total_duration)
        _vw, tot_px = self._viewport_metrics()
        px = self._sec_to_x(self.playhead_sec, tot_dur, tot_px)

        if my <= self.RULER_H:
            self.canvas.configure(cursor="hand2")
            if abs(mx - px) <= 9:
                txt_ar = f"🔴 مؤشر التشغيل (Playhead: {self._fmt_tc(self.playhead_sec, 'hundredth')})\n💡 اسحب للتمرير والتحرك الدقيق عبر الفيديو"
                txt_en = f"🔴 Playhead ({self._fmt_tc(self.playhead_sec, 'hundredth')})\n💡 Drag to scrub precisely"
            else:
                cur_s = self._x_to_sec(mx)
                txt_ar = f"⏱️ المسطرة الزمنية ({self._fmt_tc(cur_s, 'tenth')})\n💡 انقر للتنقل السريع للمؤشر، أو اسحب للمسح"
                txt_en = f"⏱️ Timeline Ruler ({self._fmt_tc(cur_s, 'tenth')})\n💡 Click or scrub playhead"
            if tip:
                tip.show(txt_ar, txt_en, event.x_root, event.y_root)
            return

        # 3. Transition Placement Tool Mode
        if self.tool_mode == "transition_place":
            self.canvas.configure(cursor="hand2")
            cut_idx = self._find_nearest_cut_seam(mx, my, tolerance_px=28.0)
            self._clear_trans_guides()
            if cut_idx is not None:
                c = self.canvas
                v1_y0, _ = self._track_y_bounds("V1")
                _, a1_y1 = self._track_y_bounds("A1")
                cut_x = None
                for idx, kx, *_ in self._cut_hit_boxes:
                    if idx == cut_idx:
                        cut_x = kx
                        break
                if cut_x is not None:
                    lid = c.create_line(cut_x, self.RULER_H, cut_x, a1_y1, fill="#00e5ff", width=2)
                    lbl_txt = f"🪄 انقر لوضع الانتقال على القطع #{cut_idx+1}" if ar else f"🪄 Click to Place on Cut #{cut_idx+1}"
                    bid = c.create_rectangle(cut_x - 72, v1_y0 + 6, cut_x + 72, v1_y0 + 26, fill="#0d2d1f", outline="#00e5ff", width=2)
                    tid = c.create_text(cut_x, v1_y0 + 16, text=lbl_txt, fill="#b7f5cb", font=("Segoe UI", 8, "bold"))
                    self._trans_guide_ids.extend([lid, bid, tid])
                if tip:
                    tip.show(f"🪄 انقر لوضع الانتقال المختار على القطع #{cut_idx+1}", f"🪄 Click to place transition on cut #{cut_idx+1}", event.x_root, event.y_root)
            elif tip:
                tip.hide()
            return

        # 4. Blade / Razor Mode
        if self.tool_mode == "blade":
            self.canvas.configure(cursor="arrow")
            sec = self._x_to_sec(mx)
            self._hover_blade_sec = sec
            if not self._update_blade_preview_fast():
                self.redraw()
            if tip:
                tip.show(f"✂️ شفرة القص الدقيق ({self._fmt_tc(sec, 'hundredth')})\n💡 انقر لقص وتقسيم المقطع هنا فوراً", f"✂️ Razor Blade Tool ({self._fmt_tc(sec, 'hundredth')})\n💡 Click to split clip at this exact frame", event.x_root, event.y_root)
            return

        # 5. Check Cut Seams
        cut_hit = self._hit_test_cut_seam(mx, my, tol=14.0)
        if cut_hit is not None:
            self.canvas.configure(cursor="hand2")
            cut_idx, _kx, has_trans, t_key, t_dur = cut_hit
            can_heal, heal_reason = self.nle.can_heal_cut(cut_idx) if hasattr(self.nle, "can_heal_cut") else (False, "")
            if has_trans:
                t_info = get_transition_info(t_key)
                t_lbl = t_info.get("label_ar") if ar else t_info.get("label_en")
                txt_ar = f"✨ انتقال سينمائي ({t_lbl} - {t_dur:.2f}s) على القطع #{cut_idx+1}\n💡 انقر بزر الفأرة الأيمن لتغيير الانتقال أو إزالته أو لحام القطع"
                txt_en = f"✨ Transition ({t_lbl} - {t_dur:.2f}s) on Cut #{cut_idx+1}\n💡 Right-click to edit, remove or heal cut"
            elif can_heal:
                txt_ar = f"🔗 فاصل قطع متطابق قابل للحام (Through Edit) #{cut_idx+1}\n💡 انقر بزر الفأرة الأيمن للحام ودمج المقطعين كما لو لم يُقطعا"
                txt_en = f"🔗 Identical Cut Seam #{cut_idx+1} (Healable / Through Edit)\n💡 Right-click to heal cut back into single original clip"
            else:
                txt_ar = f"✂️ فاصل قطع بين المقاطع #{cut_idx+1} ({heal_reason})\n💡 انقر بزر الفأرة الأيمن لإضافة انتقال سينمائي"
                txt_en = f"✂️ Cut seam between clips #{cut_idx+1} ({heal_reason})\n💡 Right-click to add transition"
            if tip:
                tip.show(txt_ar, txt_en, event.x_root, event.y_root)
            return

        # 5b. Smart Hit Testing with user priority rules
        hit_ref, part = self._hit_test(mx, my)

        # Priority Rule 1: Item Edge Trimming (Single or Multi-selection)
        if hit_ref and part in ("left", "right"):
            self.canvas.configure(cursor="sb_h_double_arrow")
            if tip:
                if len(self.selected_items) > 1 and hit_ref in self.selected_items:
                    side_ar = "بداية" if part == "left" else "نهاية"
                    side_en = "Start" if part == "left" else "End"
                    txt_ar = f"↔️ تقليم وتغيير {side_ar} العناصر المحددة ({len(self.selected_items)} عناصر)\n💡 اضغط واسحب لتطويل أو تقصير كافة العناصر المحددة معاً"
                    txt_en = f"↔️ Trim {side_en} of Selected Items ({len(self.selected_items)} items)\n💡 Drag to lengthen or shorten all selected items together"
                else:
                    kind, _ = hit_ref
                    is_clip = kind in ("clip", "V1_clip", "A1_clip")
                    if part == "left":
                        txt_ar = "↔️ تقليم بداية المقطع (Trim In)\n💡 اضغط واسحب لتغيير بداية المقطع" if is_clip else "↔️ تقليم وتغيير بداية العنصر (Trim In)\n💡 اضغط واسحب لتطويل أو تقصير بداية العنصر"
                        txt_en = "↔️ Trim Clip Start (Trim In)\n💡 Drag to trim in-point" if is_clip else "↔️ Trim Item Start (Trim In)\n💡 Drag to lengthen or shorten start"
                    else:
                        txt_ar = "↔️ تقليم نهاية المقطع (Trim Out)\n💡 اضغط واسحب لتغيير نهاية المقطع" if is_clip else "↔️ تقليم وتغيير نهاية العنصر (Trim Out)\n💡 اضغط واسحب لتطويل أو تقصير نهاية العنصر"
                        txt_en = "↔️ Trim Clip End (Trim Out)\n💡 Drag to trim out-point" if is_clip else "↔️ Trim Item End (Trim Out)\n💡 Drag to lengthen or shorten end"
                tip.show(txt_ar, txt_en, event.x_root, event.y_root)
            return

        # Priority Rule 2: Multi-selection Body Move
        if len(self.selected_items) > 1 and hit_ref in self.selected_items:
            self.canvas.configure(cursor="arrow")
            if tip:
                txt_ar = f"🎯 تم تحديد {len(self.selected_items)} عناصر معاً\n💡 اضغط واسحب لتحريك جميع العناصر المحددة معاً في التايم لاين"
                txt_en = f"🎯 {len(self.selected_items)} items selected\n💡 Drag to move all selected items together"
                tip.show(txt_ar, txt_en, event.x_root, event.y_root)
            return

        # Priority Rule 3: Animation Handles & Selected Animation
        if hit_ref and hit_ref[0] not in ("clip", "V1_clip", "A1_clip"):
            tkey, idx = hit_ref
            item_anims = [ab for ab in getattr(self, "_anim_hit_boxes", []) if ab[1] == tkey and ab[2] == idx and ab[5] <= my <= ab[6]]
            for a_type, _tk, _i, ax0, ax1, _y0, _y1, s_sec, e_sec in item_anims:
                is_this_anim_sel = (self.selected_ref == (a_type, tkey, idx)) or ((a_type, tkey, idx) in self.selected_items)
                bead_x = ax1 if a_type == "anim_in" else ax0
                is_bead = abs(mx - bead_x) <= 6

                # If this animation is explicitly selected, hovering anywhere in its block shows resize cursor
                if is_this_anim_sel:
                    is_in_area = (ax0 - 2 <= mx <= ax1 + 6) if a_type == "anim_in" else (ax0 - 6 <= mx <= ax1 + 2)
                    if is_in_area:
                        self.canvas.configure(cursor="sb_h_double_arrow")
                        t_list = self.nle.get_track_list(tkey)
                        if 0 <= idx < len(t_list):
                            it = t_list[idx]
                            side_lbl = "الدخول" if a_type == "anim_in" else "الخروج"
                            dur_k = "anim_dur_in" if a_type == "anim_in" else "anim_dur_out"
                            cur_dur = float(it.get(dur_k, it.get("anim_dur", 0.5)) or 0.5)
                            p_name = it.get(a_type, "none")
                            txt_ar = f"↔️ تعديل مدة حركة {side_lbl} ({cur_dur:.2f}s) [محدد] [{p_name}]\n💡 اضغط واسحب لتطويل أو تقصير مدة الحركة"
                            txt_en = f"↔️ Resize {a_type} ({cur_dur:.2f}s) [Selected] [{p_name}]\n💡 Drag to lengthen or shorten transition"
                            if tip:
                                tip.show(txt_ar, txt_en, event.x_root, event.y_root)
                        return

                # If mouse is on bead handle specifically
                if is_bead:
                    self.canvas.configure(cursor="sb_h_double_arrow")
                    t_list = self.nle.get_track_list(tkey)
                    if 0 <= idx < len(t_list):
                        it = t_list[idx]
                        side_lbl = "الدخول" if a_type == "anim_in" else "الخروج"
                        dur_k = "anim_dur_in" if a_type == "anim_in" else "anim_dur_out"
                        cur_dur = float(it.get(dur_k, it.get("anim_dur", 0.5)) or 0.5)
                        p_name = it.get(a_type, "none")
                        txt_ar = f"↔️ مقبض حركة {side_lbl} ({cur_dur:.2f}s) [{p_name}]\n💡 اضغط واسحب لتعديل مدة الحركة، أو انقر لتحديد الحركة"
                        txt_en = f"↔️ {a_type} Handle ({cur_dur:.2f}s) [{p_name}]\n💡 Drag to resize transition, or click to select"
                        if tip:
                            tip.show(txt_ar, txt_en, event.x_root, event.y_root)
                    return

        # 6. Check Clips and Overlay Items (Body)
        if hit_ref:
            kind, idx = hit_ref

            self.canvas.configure(cursor="arrow")
            if kind in ("clip", "V1_clip", "A1_clip"):
                cl = self.nle.clips[idx] if (0 <= idx < len(self.nle.clips)) else None
                if cl:
                    tl_s = float(cl.get("tl_start", 0.0))
                    tl_e = float(cl.get("tl_end", tl_s + 1.0))
                    dur = max(0.0, tl_e - tl_s)
                    spd = float(cl.get("speed", 1.0))
                    spd_txt = f" | السرعة: {spd:.2g}x" if abs(spd - 1.0) > 0.02 else ""
                    c_name = cl.get("name", f"Clip #{idx+1}")
                    if kind == "V1_clip":
                        txt_ar = f"🎬 مسار الفيديو الرئيسي V1: {c_name}\n⏱️ البداية: {tl_s:.2f}s | المدة: {dur:.2f}s{spd_txt}\n💡 انقر لتعديل أبعاد أو ألوان الفيديو، أو اسحب للتحريك"
                        txt_en = f"🎬 Video Track V1: {c_name}\n⏱️ Start: {tl_s:.2f}s | Dur: {dur:.2f}s{spd_txt}\n💡 Click to edit crop/color/speed, or drag to move"
                    elif kind == "A1_clip":
                        txt_ar = f"🔊 مسار صوت الفيديو الأصلي A1: {c_name}\n⏱️ البداية: {tl_s:.2f}s | المدة: {dur:.2f}s\n💡 انقر لتعديل الصوت والمؤثرات أو الكتم، أو اسحب للتحريك"
                        txt_en = f"🔊 Video Original Audio A1: {c_name}\n⏱️ Start: {tl_s:.2f}s | Dur: {dur:.2f}s\n💡 Click to edit volume/EQ or mute, or drag to move"
                    else:
                        txt_ar = f"🎬 مقطع فيديو وصوت مرتبطين: {c_name}\n⏱️ البداية: {tl_s:.2f}s | المدة: {dur:.2f}s{spd_txt}\n💡 انقر للتحديد والتعديل، أو افصل الصوت بزر التثبيت بالأعلى"
                        txt_en = f"🎬 Linked Video & Audio Clip: {c_name}\n⏱️ Start: {tl_s:.2f}s | Dur: {dur:.2f}s{spd_txt}\n💡 Click to select, or unlink via toolbar button"
                    if tip:
                        tip.show(txt_ar, txt_en, event.x_root, event.y_root)
                    return
            else:
                t_list = self.nle.get_track_list(kind)
                it = t_list[idx] if (0 <= idx < len(t_list)) else None
                if it:
                    lbl = self._overlay_display_label(kind, it, ar)
                    is_full = bool(it.get("full_duration", False))
                    dur_lbl = ("كامل مدة الفيديو (∞)" if ar else "Full Duration (∞)") if is_full else f"{float(it.get('start_sec', 0.0)):.2f}s → {float(it.get('end_sec', 0.0)):.2f}s"
                    txt_ar = f"📌 {lbl}\n⏱️ التوقيت: {dur_lbl}\n💡 انقر للتحديد والتعديل، أو اسحب للتحريك والتقليم"
                    txt_en = f"📌 {lbl}\n⏱️ Timing: {dur_lbl}\n💡 Click to select/edit, or drag to move/trim"
                    if tip:
                        tip.show(txt_ar, txt_en, event.x_root, event.y_root)
                    return

        # 7. Check Gaps
        for gs, ge, gx0, gx1 in self._gap_hit_boxes:
            if gx0 <= mx <= gx1:
                self.canvas.configure(cursor="hand2")
                g_dur = ge - gs
                txt_ar = f"↔️ فجوة زمنية فارغة ({g_dur:.2f}s)\n💡 انقر بزر الفأرة الأيمن لحذف الفجوة وتقريب المقاطع (Ripple Delete)"
                txt_en = f"↔️ Empty Gap ({g_dur:.2f}s)\n💡 Right-click to ripple delete this gap"
                if tip:
                    tip.show(txt_ar, txt_en, event.x_root, event.y_root)
                return

        # 8. Empty Timeline Canvas Space
        self.canvas.configure(cursor="arrow")
        if tip:
            tip.hide()

    def _on_leave(self, _e):
        if hasattr(self, "_canvas_tip"):
            self._canvas_tip.hide()
        self._clear_trans_guides()
        if self._hover_blade_sec is not None:
            self._hover_blade_sec = None
            if not self._update_blade_preview_fast():
                self.redraw()

    def _close_single_gap(self, gs: float, ge: float):
        gap_dur = ge - gs
        if gap_dur <= 0.02 or not self.nle.clips:
            return
        self.nle.push_undo()
        for c in self.nle.clips:
            if float(c.get("tl_start", 0.0)) >= ge - 0.03:
                c["tl_start"] = round(max(0.0, float(c["tl_start"]) - gap_dur), 3)
        self.nle.recompute_timeline(pack_gaps=False)
        self.on_modified()
        self.redraw()

    @staticmethod
    def _remove_channel_from_kfs(kfs: list, k_lt: float, ch_name: Optional[str]) -> list:
        all_chs = ("zoom", "pan_x", "pan_y", "rotation")
        new_kfs = []
        for k in kfs:
            if not (isinstance(k, dict) and abs(float(k.get("time", -999)) - k_lt) < 0.08):
                new_kfs.append(k)
                continue
            if ch_name is None:
                continue
            cur_chs = [c for c in (k.get("channels") or all_chs) if c != ch_name]
            if cur_chs:
                k_copy = dict(k)
                k_copy["channels"] = cur_chs
                new_kfs.append(k_copy)
        return new_kfs

    def _delete_ruler_keyframe(self, k_kind: str, k_cidx: Optional[int], k_lt: float, ch_name: Optional[str] = None):
        app_ref = self._get_app() if hasattr(self, "_get_app") else None
        if not app_ref:
            return
        if hasattr(app_ref, "push_app_undo"):
            app_ref.push_app_undo("حذف نقطة حركة (Keyframe)", "Delete Transform Keyframe")
        if k_kind == "global" and hasattr(app_ref, "video_branding_config"):
            kfs = list(app_ref.video_branding_config.get("video_keyframes") or [])
            app_ref.video_branding_config["video_keyframes"] = self._remove_channel_from_kfs(kfs, k_lt, ch_name)
        elif k_kind == "clip" and k_cidx is not None and hasattr(app_ref, "nle_project"):
            clips = getattr(app_ref.nle_project, "clips", [])
            if 0 <= k_cidx < len(clips):
                kfs = list(clips[k_cidx].get("keyframes") or [])
                clips[k_cidx]["keyframes"] = self._remove_channel_from_kfs(kfs, k_lt, ch_name)
        self._selected_ruler_kf = None
        app_ref._ready_composed_video = None
        if hasattr(app_ref, "_sync_transform_sliders_from_state"):
            app_ref._sync_transform_sliders_from_state()
        self.redraw()
        if hasattr(app_ref, "_save_settings"):
            app_ref._save_settings()
        if hasattr(app_ref, "_refresh_master_export_summary"):
            app_ref._refresh_master_export_summary()
        if hasattr(app_ref, "_render_player_studio_canvas"):
            app_ref._render_player_studio_canvas()

    def _on_right_click(self, event):
        mx, my = event.x, event.y
        ar = self._is_ar()
        if mx >= self.HEADER_W and my <= self.RULER_H:
            hit_kf = None
            best_dist = 999.0
            for kx, ky, kt, k_kind, k_cidx, k_lt, k_ch, k_chs in getattr(self, "_kf_hit_boxes", []):
                dx = abs(mx - kx)
                if dx <= 12 and abs(my - ky) <= 10 and dx < best_dist:
                    best_dist = dx
                    hit_kf = (kt, k_kind, k_cidx, k_lt, k_ch, k_chs)
            if hit_kf is not None:
                self._selected_ruler_kf = hit_kf
            if hit_kf is not None or getattr(self, "_kf_hit_boxes", []):
                menu = self._create_dark_menu()
                if hit_kf is not None:
                    kt, k_kind, k_cidx, k_lt, k_ch, k_chs = hit_kf
                    ch_names_ar = {"zoom": "التكبير", "pan_x": "التحرك الأفقي", "pan_y": "التحرك الرأسي", "rotation": "الدوران"}
                    ch_names_en = {"zoom": "Zoom", "pan_x": "Horizontal Pan", "pan_y": "Vertical Pan", "rotation": "Rotation"}
                    ch_lbl_ar = ch_names_ar.get(k_ch, "حركة")
                    ch_lbl_en = ch_names_en.get(k_ch, "Motion")
                    menu.add_command(
                        label="🎯 " + (f"الانتقال لنقطة {ch_lbl_ar}" if ar else f"Jump to {ch_lbl_en} Keyframe"),
                        command=lambda t=kt: self.set_playhead(t, auto_follow=True, notify=True),
                    )
                    menu.add_command(
                        label="🗑️ " + (f"حذف نقطة {ch_lbl_ar} هذه فقط" if ar else f"Delete Only This {ch_lbl_en} Keyframe"),
                        command=lambda kd=k_kind, ci=k_cidx, lt=k_lt, ch=k_ch: self._delete_ruler_keyframe(kd, ci, lt, ch_name=ch),
                    )
                    if len(k_chs or ()) > 1:
                        menu.add_command(
                            label="🗑️ " + ("حذف كل القنوات في هذه اللحظة" if ar else "Delete All Channels at This Time"),
                            command=lambda kd=k_kind, ci=k_cidx, lt=k_lt: self._delete_ruler_keyframe(kd, ci, lt, ch_name=None),
                        )
                    menu.add_separator()
                app_ref = self._get_app() if hasattr(self, "_get_app") else None
                if app_ref and hasattr(app_ref, "_clear_transform_keyframes"):
                    menu.add_command(
                        label="🧹 " + ("مسح جميع نقاط الحركة" if ar else "Clear All Keyframes"),
                        command=app_ref._clear_transform_keyframes,
                    )
                try:
                    menu.tk_popup(event.x_root, event.y_root)
                finally:
                    menu.grab_release()
                return
        if mx < self.HEADER_W:
            tkey = self._y_to_track(my)
            if not tkey or tkey == "RULER":
                return
            menu = self._create_dark_menu()
            menu.add_command(
                label="➕ " + ("إضافة عنصر" if ar else "Add Item"),
                command=lambda: self._handle_header_click(event, tkey),
            )
            en = self.nle.track_enabled.get(tkey, True)
            menu.add_command(
                label=("🚫 إخفاء المسار" if en else "👁️ إظهار المسار") if ar else ("🚫 Hide Track" if en else "👁️ Show Track"),
                command=lambda: self._toggle_track_visibility(tkey),
            )
            menu.add_separator()
            menu.add_command(
                label="⬆️ " + ("تحريك لأعلى" if ar else "Move Track Up"),
                command=lambda: self.move_track_up(tkey),
            )
            menu.add_command(
                label="⬇️ " + ("تحريك لأسفل" if ar else "Move Track Down"),
                command=lambda: self.move_track_down(tkey),
            )
            menu.add_command(
                label="🔄 " + ("إعادة الترتيب الافتراضي" if ar else "Reset Track Order"),
                command=self.reset_default_track_order,
            )
            if tkey not in ("V1", "A1"):
                menu.add_separator()
                menu.add_command(
                    label="🗑️ " + ("حذف المسار" if ar else "Delete Track"),
                    command=lambda: self.delete_track(tkey),
                )
            menu.add_separator()
            compact_lbl = ("الوضع القياسي" if self.is_compact_tracks else "الوضع المضغوط") if ar else ("Standard Heights" if self.is_compact_tracks else "Compact Heights")
            menu.add_command(
                label="📐 " + compact_lbl,
                command=self.toggle_compact_tracks,
            )
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                menu.grab_release()
            return
        cut_hit = self._hit_test_cut_seam(mx, my, tol=16.0)
        if cut_hit is not None:
            cut_idx, cut_x, has_cut_trans, t_key, t_dur = cut_hit
            self._show_cut_transition_menu(event, cut_idx, has_cut_trans, t_key, t_dur)
            return
        click_sec = self._x_to_sec(mx)
        hit_ref, part = self._hit_test(mx, my)
        anim_hit = None

        is_multi_sel = len(self.selected_items) > 1 and (hit_ref in self.selected_items)
        if not is_multi_sel and hit_ref and hit_ref[0] not in ("clip", "V1_clip", "A1_clip"):
            tkey, idx = hit_ref
            is_item_sel = ((tkey, idx) in self.selected_items) or (self.selected_ref == (tkey, idx))
            item_anims = [ab for ab in getattr(self, "_anim_hit_boxes", []) if ab[1] == tkey and ab[2] == idx and ab[5] <= my <= ab[6]]
            for a_type, _tk, _i, ax0, ax1, _y0, _y1, _as, _ae in item_anims:
                is_this_anim_sel = (self.selected_ref == (a_type, tkey, idx)) or ((a_type, tkey, idx) in self.selected_items)
                bead_x = ax1 if a_type == "anim_in" else ax0
                is_bead = abs(mx - bead_x) <= 6

                # If animation is already selected and right-clicked within its block
                if is_this_anim_sel:
                    is_in_area = (ax0 - 2 <= mx <= ax1 + 6) if a_type == "anim_in" else (ax0 - 6 <= mx <= ax1 + 2)
                    if is_in_area:
                        anim_hit = (a_type, tkey, idx)
                        break
                elif is_bead:
                    # Right-clicked specifically on the bead handle
                    anim_hit = (a_type, tkey, idx)
                    break

        if anim_hit:
            if anim_hit not in self.selected_items:
                self.selected_ref = anim_hit
                self.selected_items = {anim_hit}
                self.on_select(anim_hit)
                self.redraw()
            else:
                self.selected_ref = anim_hit
        else:
            if hit_ref:
                if hit_ref not in self.selected_items:
                    self.selected_ref = hit_ref
                    self.selected_items = {hit_ref}
                    self.on_select(hit_ref)
                    self.redraw()
                else:
                    self.selected_ref = hit_ref

        ar = self._is_ar()
        menu = self._create_dark_menu()

        # Check for overlay elements in current selection
        app = self._get_app()
        all_selected = set(self.selected_items) if getattr(self, "selected_items", None) else set()
        if self.selected_ref:
            all_selected.add(self.selected_ref)

        sel_overlays = {
            it for it in all_selected
            if isinstance(it, tuple) and len(it) == 2 and it[0] in ("V2", "V3", "V4", "A2")
        }

        # Check if right-clicked inside a Timeline Gap
        clicked_gap = None
        for gs, ge, gx0, gx1 in self._gap_hit_boxes:
            if gx0 <= mx <= gx1:
                clicked_gap = (gs, ge)
                break
        if clicked_gap is not None:
            gs, ge = clicked_gap
            menu.add_command(
                label="🧲 " + (f"إغلاق الفجوة ({ge - gs:.1f} ث)" if ar else f"Close Gap ({ge - gs:.1f}s)"),
                command=lambda: self._close_single_gap(gs, ge),
            )
            menu.add_command(
                label="🧲 " + ("ضم كافة الفجوات" if ar else "Close All Gaps"),
                command=self.close_all_gaps_action,
            )
            menu.add_separator()

        menu.add_command(
            label="✂️ " + ("قص وتقسيم هنا" if ar else "Split Here"),
            command=lambda: self._split_at_exact(click_sec, hit_ref),
        )
        menu.add_command(
            label="🎯 " + ("تكبير موضعي" if ar else "Zoom Here"),
            command=lambda: self._zoom_deep_at(click_sec),
        )
        if getattr(self, "_clipboard_items", None):
            menu.add_command(
                label="📌 " + ("لصق (Ctrl+V)" if ar else "Paste (Ctrl+V)"),
                command=self.paste_at_playhead,
            )
        if self.selected_ref or getattr(self, "selected_items", None):
            menu.add_command(
                label="📄 " + ("نسخ (Ctrl+C)" if ar else "Copy (Ctrl+C)"),
                command=self.copy_selected,
            )
            menu.add_command(
                label="📋 " + ("تكرار" if ar else "Duplicate"),
                command=self.duplicate_selected,
            )
            if sel_overlays:
                menu.add_command(
                    label="⭐ " + (f"حفظ كقالب ({len(sel_overlays)})..." if ar else f"Save as Template ({len(sel_overlays)})..."),
                    command=lambda: app.open_overlay_templates_dialog(selected_refs=sel_overlays) if (app and hasattr(app, "open_overlay_templates_dialog")) else None,
                )
            if self.selected_ref and self.selected_ref[0] in ("clip", "V1_clip", "A1_clip"):
                c_idx = self.selected_ref[1]
                if 0 <= c_idx < len(self.nle.clips):
                    menu.add_command(
                        label="✏️ " + (f"إعادة التسمية (#{c_idx+1})..." if ar else f"Rename Clip #{c_idx+1}..."),
                        command=lambda ci=c_idx: self._rename_clip_dialog(ci),
                    )
                    menu.add_separator()
                    is_linked = getattr(self, "linked_selection", True)
                    menu.add_command(
                        label="⛓️ " + ("فصل الصوت عن الفيديو" if ar else "Unlink Audio") if is_linked else "🔗 " + ("ربط الصوت بالفيديو" if ar else "Link Audio"),
                        command=self.toggle_linked_selection,
                    )
                    is_m = self.nle.clips[c_idx].get("muted", False)
                    m_lbl = ("🔊 تشغيل الصوت" if is_m else "🔇 كتم الصوت") if ar else ("🔊 Unmute Clip" if is_m else "🔇 Mute Clip")
                    menu.add_command(label=m_lbl, command=lambda: self._toggle_clip_mute(c_idx))

                    has_a_offset = bool(self.nle.clips[c_idx].get("audio_tl_start") is not None)
                    if has_a_offset:
                        menu.add_command(
                            label="🎯 " + ("إعادة محاذاة الصوت" if ar else "Re-align Audio"),
                            command=lambda ci=c_idx: self._realign_clip_audio(ci),
                        )

                    # Multi-selection merge (when multiple clips are selected via Ctrl/Shift+Click)
                    sel_indices = sorted(list(getattr(self, "selected_clip_indices", set())))
                    if len(sel_indices) > 1 and c_idx in sel_indices:
                        if sel_indices == list(range(sel_indices[0], sel_indices[-1] + 1)):
                            menu.add_command(
                                label="⚡ " + (f"دمج ولحام المقاطع ({len(sel_indices)})" if ar else f"Merge Selected ({len(sel_indices)})"),
                                command=lambda: self._join_clips_action(sel_indices),
                            )

                    # Neighbor merge / heal commands
                    if c_idx < len(self.nle.clips) - 1:
                        can_heal_next, _ = self.nle.can_heal_cut(c_idx) if hasattr(self.nle, "can_heal_cut") else (False, "")
                        if can_heal_next:
                            menu.add_command(
                                label="🔗 " + ("لحام القطع مع التالي" if ar else "Heal Cut with Next"),
                                command=lambda ci=c_idx: self.heal_cut_seam(ci),
                                font=("Segoe UI", 9, "bold"),
                            )
                        else:
                            menu.add_command(
                                label="⚡ " + ("دمج مع المقطع التالي" if ar else "Merge with Next"),
                                command=lambda ci=c_idx: self._join_clips_action([ci, ci + 1]),
                            )
                    if c_idx > 0:
                        can_heal_prev, _ = self.nle.can_heal_cut(c_idx - 1) if hasattr(self.nle, "can_heal_cut") else (False, "")
                        if can_heal_prev:
                            menu.add_command(
                                label="🔗 " + ("لحام القطع مع السابق" if ar else "Heal Cut with Previous"),
                                command=lambda ci=c_idx: self.heal_cut_seam(ci - 1),
                                font=("Segoe UI", 9, "bold"),
                            )
                        else:
                            menu.add_command(
                                label="⚡ " + ("دمج مع المقطع السابق" if ar else "Merge with Previous"),
                                command=lambda ci=c_idx: self._join_clips_action([ci - 1, ci]),
                            )
                    if self.nle.clips[c_idx].get("sub_clips"):
                        menu.add_command(
                            label="⚡ " + ("فك دمج المقطع" if ar else "Unmerge Clip"),
                            command=lambda ci=c_idx: self._unmerge_clip_action(ci),
                        )

                    menu.add_command(
                        label="🎨 " + ("ضبط ألوان هذا المقطع..." if ar else "Color Grade This Clip..."),
                        command=lambda ci=c_idx: (
                            self._get_app().open_video_color_dialog(target_clip_idx=ci)
                            if (self._get_app() and hasattr(self._get_app(), "open_video_color_dialog"))
                            else None
                        ),
                    )
                    menu.add_command(
                        label="✨ " + ("تعديل حركة الانتقال..." if ar else "Edit Transition..."),
                        command=lambda ci=c_idx: self._open_transition_editor(ci),
                    )
                    if self.on_export_clip:
                        menu.add_command(
                            label="🚀 " + ("تصدير المقطع المحدد..." if ar else "Export Selected Clip..."),
                            command=lambda ci=c_idx: self.on_export_clip(ci),
                        )
                    if getattr(self, "on_export_all_clips", None) and hasattr(self, "nle") and len(self.nle.clips) > 1:
                        menu.add_command(
                            label="📂 " + (f"تصدير كافة المقاطع ({len(self.nle.clips)})..." if ar else f"Export All Clips ({len(self.nle.clips)})..."),
                            command=self.on_export_all_clips,
                        )
            elif self.selected_ref and len(self.selected_ref) == 3 and self.selected_ref[0] in ("anim_in", "anim_out"):
                anim_side, tkey, o_idx = self.selected_ref
                tlist = self.nle.get_track_list(tkey) if hasattr(self, "nle") else []
                if 0 <= o_idx < len(tlist):
                    ov_item = tlist[o_idx]
                    is_in = (anim_side == "anim_in")
                    side_lbl = "حركة الدخول" if is_in else "حركة الخروج"
                    menu.add_separator()

                    # 1. Preset change submenu
                    sub_menu = self._create_dark_menu(menu)
                    presets_list = [
                        ("tilt_slide_up", "📐 انزلاق مائل لأعلى" if ar else "📐 Tilted Slide Up"),
                        ("tilt_slide_down", "📐 انزلاق مائل لأسفل" if ar else "📐 Tilted Slide Down"),
                        ("slide_up", "⬆ انزلاق لأعلى" if ar else "⬆ Slide Up"),
                        ("slide_down", "⬇ انزلاق لأسفل" if ar else "⬇ Slide Down"),
                        ("slide_left", "⬅ انزلاق يسار" if ar else "⬅ Slide Left"),
                        ("slide_right", "➡ انزلاق يمين" if ar else "➡ Slide Right"),
                        ("float_in", "🎈 طفو ناعم" if ar else "🎈 Float In"),
                        ("fade", "💫 تلاشي" if ar else "💫 Fade"),
                        ("bounce", "🏀 قفز مطاطي" if ar else "🏀 Elastic Bounce"),
                        ("pop", "💥 وثب سريع" if ar else "💥 Pop / Snap"),
                        ("zoom_in", "🔍 تكبير" if ar else "🔍 Zoom In"),
                        ("zoom_out", "🔎 هبوط تكبير" if ar else "🔎 Zoom In Large"),
                        ("dramatic_zoom", "🎬 زوم سينمائي" if ar else "🎬 Dramatic Zoom"),
                        ("spin_in", "🌪 دوران 360°" if ar else "🌪 Spin In"),
                        ("drop_in", "🪂 سقوط" if ar else "🪂 Gravity Drop"),
                        ("flash", "⚡ وميض" if ar else "⚡ Flash"),
                        ("glitch", "📺 اهتزاز" if ar else "📺 Glitch Shake"),
                        ("none", "🚫 بدون حركة" if ar else "🚫 None"),
                    ] if is_in else [
                        ("slide_down", "⬇ انزلاق لأسفل" if ar else "⬇ Slide Down"),
                        ("slide_up", "⬆ انزلاق لأعلى" if ar else "⬆ Slide Up"),
                        ("slide_left", "⬅ انزلاق يسار" if ar else "⬅ Slide Left"),
                        ("slide_right", "➡ انزلاق يمين" if ar else "➡ Slide Right"),
                        ("tilt_slide_down", "📐 خروج مائل لأسفل" if ar else "📐 Tilted Slide Down"),
                        ("fade", "💫 تلاشي" if ar else "💫 Fade"),
                        ("shrink", "🤏 انكماش" if ar else "🤏 Shrink Out"),
                        ("zoom_out", "🔍 زوم واختفاء" if ar else "🔍 Zoom Out"),
                        ("spin_out", "🌪 دوران 360°" if ar else "🌪 Spin Out"),
                        ("drop_out", "🪂 سقوط" if ar else "🪂 Gravity Drop"),
                        ("flash", "⚡ وميض" if ar else "⚡ Flash Out"),
                        ("none", "🚫 بدون حركة" if ar else "🚫 None"),
                    ]

                    cur_p = str(ov_item.get(anim_side, "none"))
                    for pk, pl in presets_list:
                        chk = "✓ " if cur_p == pk else "   "
                        def _set_p(k=pk):
                            self.nle.push_undo()
                            ov_item[anim_side] = k
                            ov_item["full_duration"] = False
                            self.on_modified()
                            app = self._get_app()
                            if app:
                                if hasattr(app, "_save_settings"):
                                    app._save_settings()
                                if hasattr(app, "_update_inspector_properties"):
                                    app._update_inspector_properties()
                                if hasattr(app, "_render_player_studio_canvas"):
                                    app._render_player_studio_canvas()
                            self.redraw()
                        sub_menu.add_command(label=f"{chk}{pl}", command=_set_p)

                    menu.add_cascade(label=f"✨ تغيير {side_lbl}" if ar else f"✨ Change {anim_side}", menu=sub_menu)

                    # 2. Preview
                    def _anim_preview_now():
                        cur_s = float(ov_item.get("start_sec", 0.0) or 0.0)
                        cur_e = float(ov_item.get("end_sec", cur_s + 5.0) or (cur_s + 5.0))
                        dur = float(ov_item.get("anim_dur_in" if is_in else "anim_dur_out", ov_item.get("anim_dur", 0.5)) or 0.5)
                        t_pt = max(0.0, cur_s - 0.05) if is_in else max(0.0, cur_e - dur - 0.20)
                        self.playhead_sec = t_pt
                        self.redraw()
                        self.on_scrub(self.playhead_sec, True)
                        app = self._get_app()
                        if app and hasattr(app, "play_playback"):
                            app.play_playback()
                            self.after(int(max(800, (dur + 0.6) * 1000)), lambda: getattr(app, "pause_playback", lambda: None)())

                    menu.add_command(label="▶ " + ("معاينة الحركة" if ar else "Preview Animation"), command=_anim_preview_now)

                    # 3. Delete this animation
                    def _del_anim_right_click():
                        self.nle.push_undo()
                        ov_item[anim_side] = "none"
                        self.selected_ref = (tkey, o_idx)
                        self.selected_items = {self.selected_ref}
                        self.on_modified()
                        self._sync_selection_refs()
                        app = self._get_app()
                        if app:
                            if hasattr(app, "_save_settings"):
                                app._save_settings()
                            if hasattr(app, "_update_inspector_properties"):
                                app._update_inspector_properties()
                            if hasattr(app, "_render_player_studio_canvas"):
                                app._render_player_studio_canvas()
                        self.redraw()
                        self.show_hud_toast(f"🗑️ تم حذف {side_lbl}" if ar else f"🗑️ Removed {side_lbl}")

                    menu.add_separator()
                    menu.add_command(
                        label="🗑️ " + (f"إزالة {side_lbl}" if ar else f"Delete {side_lbl}"),
                        command=_del_anim_right_click,
                    )
                    menu.add_command(
                        label="⬅ " + ("تحديد العنصر" if ar else "Select Item"),
                        command=lambda: (setattr(self, "selected_ref", (tkey, o_idx)), setattr(self, "selected_items", {(tkey, o_idx)}), self.on_select((tkey, o_idx)), self.redraw()),
                    )
            elif self.selected_ref and (self.selected_ref[0] in ("V2", "V3", "V4") or str(self.selected_ref[0]).startswith("TXT") or str(self.selected_ref[0]).startswith("LOG")):
                tkey = self.selected_ref[0]
                o_idx = self.selected_ref[1]
                tlist = self.nle.get_track_list(tkey) if hasattr(self, "nle") else []
                if 0 <= o_idx < len(tlist):
                    ov_item = tlist[o_idx]
                    menu.add_separator()

                    # 1. In-Animation Submenu
                    menu_in = self._create_dark_menu(menu)
                    in_presets = [
                        ("tilt_slide_up", "📐 انزلاق مائل لأعلى" if ar else "📐 Tilted Slide Up"),
                        ("tilt_slide_down", "📐 انزلاق مائل لأسفل" if ar else "📐 Tilted Slide Down"),
                        ("slide_up", "⬆ انزلاق لأعلى" if ar else "⬆ Slide Up"),
                        ("slide_down", "⬇ انزلاق لأسفل" if ar else "⬇ Slide Down"),
                        ("slide_left", "⬅ انزلاق يسار" if ar else "⬅ Slide Left"),
                        ("slide_right", "➡ انزلاق يمين" if ar else "➡ Slide Right"),
                        ("float_in", "🎈 طفو ناعم" if ar else "🎈 Float In"),
                        ("fade", "💫 تلاشي" if ar else "💫 Fade"),
                        ("bounce", "🏀 قفز مطاطي" if ar else "🏀 Elastic Bounce"),
                        ("pop", "💥 وثب سريع" if ar else "💥 Pop / Snap"),
                        ("zoom_in", "🔍 تكبير" if ar else "🔍 Zoom In"),
                        ("zoom_out", "🔎 هبوط تكبير" if ar else "🔎 Zoom In Large"),
                        ("dramatic_zoom", "🎬 زوم سينمائي" if ar else "🎬 Dramatic Zoom"),
                        ("spin_in", "🌪 دوران 360°" if ar else "🌪 Spin In"),
                        ("drop_in", "🪂 سقوط" if ar else "🪂 Gravity Drop"),
                        ("flash", "⚡ وميض" if ar else "⚡ Flash"),
                        ("glitch", "📺 اهتزاز" if ar else "📺 Glitch Shake"),
                        ("none", "🚫 بدون حركة دخول" if ar else "🚫 None"),
                    ]

                    def _set_tl_in(pk):
                        self.nle.push_undo()
                        ov_item["anim_in"] = pk
                        ov_item["full_duration"] = False
                        self.on_modified()
                        app = self._get_app()
                        if app:
                            if hasattr(app, "_save_settings"):
                                app._save_settings()
                            if hasattr(app, "_update_inspector_properties"):
                                app._update_inspector_properties()
                            if hasattr(app, "_render_player_studio_canvas"):
                                app._render_player_studio_canvas()
                        self.redraw()

                    cur_in = str(ov_item.get("anim_in", "none"))
                    for pk, pl in in_presets:
                        chk = "✓ " if cur_in == pk else "   "
                        menu_in.add_command(label=f"{chk}{pl}", command=lambda k=pk: _set_tl_in(k))
                    menu.add_cascade(label="✨ " + ("حركة الدخول" if ar else "Entrance Animation"), menu=menu_in)

                    # 2. Out-Animation Submenu
                    menu_out = self._create_dark_menu(menu)
                    out_presets = [
                        ("slide_down", "⬇ انزلاق لأسفل" if ar else "⬇ Slide Down"),
                        ("slide_up", "⬆ انزلاق لأعلى" if ar else "⬆ Slide Up"),
                        ("slide_left", "⬅ انزلاق يسار" if ar else "⬅ Slide Left"),
                        ("slide_right", "➡ انزلاق يمين" if ar else "➡ Slide Right"),
                        ("tilt_slide_down", "📐 خروج مائل لأسفل" if ar else "📐 Tilted Slide Down"),
                        ("fade", "💫 تلاشي" if ar else "💫 Fade"),
                        ("shrink", "🤏 انكماش" if ar else "🤏 Shrink Out"),
                        ("zoom_out", "🔍 زوم واختفاء" if ar else "🔍 Zoom Out"),
                        ("spin_out", "🌪 دوران 360°" if ar else "🌪 Spin Out"),
                        ("drop_out", "🪂 سقوط" if ar else "🪂 Gravity Drop"),
                        ("flash", "⚡ وميض" if ar else "⚡ Flash Out"),
                        ("none", "🚫 بدون حركة خروج" if ar else "🚫 None"),
                    ]

                    def _set_tl_out(pk):
                        self.nle.push_undo()
                        ov_item["anim_out"] = pk
                        ov_item["full_duration"] = False
                        self.on_modified()
                        app = self._get_app()
                        if app:
                            if hasattr(app, "_save_settings"):
                                app._save_settings()
                            if hasattr(app, "_update_inspector_properties"):
                                app._update_inspector_properties()
                            if hasattr(app, "_render_player_studio_canvas"):
                                app._render_player_studio_canvas()
                        self.redraw()

                    cur_out = str(ov_item.get("anim_out", "none"))
                    for pk, pl in out_presets:
                        chk = "✓ " if cur_out == pk else "   "
                        menu_out.add_command(label=f"{chk}{pl}", command=lambda k=pk: _set_tl_out(k))
                    menu.add_cascade(label="✨ " + ("حركة الخروج" if ar else "Exit Animation"), menu=menu_out)

                    # 3. Quick Preview
                    def _tl_quick_preview():
                        s_v = float(ov_item.get("start_sec", 0.0) or 0.0)
                        self.playhead_sec = max(0.0, s_v - 0.05)
                        self.redraw()
                        self.on_scrub(self.playhead_sec, True)
                        app = self._get_app()
                        if app and hasattr(app, "play_playback"):
                            app.play_playback()
                            self.after(1400, lambda: getattr(app, "pause_playback", lambda: None)())

                    menu.add_command(label="▶ " + ("معاينة الحركة" if ar else "Preview Animation"), command=_tl_quick_preview)
            menu.add_command(
                label="🗑️ " + ("حذف وضم (Delete)" if ar else "Ripple Delete (Delete)"),
                command=lambda: self.delete_selected(ripple=True),
            )
            menu.add_command(
                label="⌫ " + ("حذف وتفريغ (Backspace)" if ar else "Lift Delete (Backspace)"),
                command=lambda: self.delete_selected(ripple=False),
            )
        if self.on_split_silences:
            menu.add_separator()
            menu.add_command(
                label="⚡ " + ("حذف السكتات ودمج المقطع (ملف واحد)" if ar else "Auto-Remove Silences & Merge"),
                command=lambda: self._call_split_silences(True, True),
            )
            menu.add_command(
                label="✂️ " + ("حذف السكتات وتركها كمقاطع منفصلة" if ar else "Remove Silences (Separate Clips)"),
                command=lambda: self._call_split_silences(True, False),
            )
            menu.add_command(
                label="🔇 " + ("تقسيم السكتات وكتمها للمراجعة" if ar else "Split Silences for Review"),
                command=lambda: self._call_split_silences(False, False),
            )
        menu.add_separator()
        menu.add_command(
            label="📝 " + ("إضافة نص" if ar else "Add Text"),
            command=lambda: self.on_add_element("text", click_sec),
        )
        menu.add_command(
            label="⭐ " + ("إضافة أيقونة" if ar else "Add Icon"),
            command=lambda: self.on_add_element("icon", click_sec),
        )
        menu.add_command(
            label="🖼️ " + ("إضافة صورة" if ar else "Add Image"),
            command=lambda: self.on_add_element("image", click_sec),
        )
        menu.add_command(
            label="🛡️ " + ("إضافة لوجو" if ar else "Add Logo"),
            command=lambda: self.on_add_element("logo", click_sec),
        )
        menu.add_separator()

        # Overlay Templates Submenu
        tpl_menu = self._create_dark_menu(menu)
        if sel_overlays:
            tpl_menu.add_command(
                label="⭐ " + (f"حفظ كقالب ({len(sel_overlays)})..." if ar else f"Save Selected as Template ({len(sel_overlays)})..."),
                command=lambda: app.open_overlay_templates_dialog(selected_refs=sel_overlays) if (app and hasattr(app, "open_overlay_templates_dialog")) else None,
            )
        tpl_menu.add_command(
            label="💾 " + ("حفظ كقالب..." if ar else "Save All Overlays as Template..."),
            command=lambda: app.open_overlay_templates_dialog() if (app and hasattr(app, "open_overlay_templates_dialog")) else None,
        )
        tpl_menu.add_command(
            label="📋 " + ("مكتبة القوالب الجاهزة..." if ar else "Manage Saved Templates..."),
            command=lambda: app.open_overlay_templates_dialog() if (app and hasattr(app, "open_overlay_templates_dialog")) else None,
        )

        saved_tpls = app.get_saved_overlay_templates() if (app and hasattr(app, "get_saved_overlay_templates")) else {}
        if saved_tpls:
            tpl_menu.add_separator()
            for t_name in list(saved_tpls.keys())[:20]:
                tpl_menu.add_command(
                    label=f"✨ {t_name}",
                    command=lambda tn=t_name: app.apply_overlay_template(tn, replace_existing=True, notify=True) if (app and hasattr(app, "apply_overlay_template")) else None,
                )

        menu.add_cascade(
            label="⭐ " + ("قوالب العناصر الجاهزة..." if ar else "Overlay Templates..."),
            menu=tpl_menu,
        )
        menu.add_separator()
        menu.add_command(
            label="💡 " + ("دليل الاختصارات..." if ar else "Shortcuts Guide..."),
            command=self.open_shortcuts_guide,
        )
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _zoom_deep_at(self, sec: float):
        self.playhead_sec = sec
        self.on_scrub(sec, True)
        self.zoom_to_cut()

    def _split_at_exact(self, sec: float, hit_ref: Optional[Tuple[str, int]]):
        if hit_ref and hit_ref[0] in ("V2", "V3", "V4"):
            ni = self.nle.split_overlay_at(hit_ref[0], hit_ref[1], sec)
            if ni is not None:
                self.selected_ref = (hit_ref[0], ni)
                self.on_select(self.selected_ref)
                self.on_modified()
                self.redraw()
                return
        nc = self.nle.split_clip_at(sec)
        if nc is not None:
            self.selected_ref = ("clip", nc)
            self.on_select(self.selected_ref)
            self.on_modified()
            self.redraw()

    def _realign_clip_audio(self, clip_idx: int):
        if 0 <= clip_idx < len(self.nle.clips):
            self.nle.push_undo()
            cl = self.nle.clips[clip_idx]
            cl.pop("audio_tl_start", None)
            cl.pop("audio_tl_dur", None)
            cl.pop("audio_src_start", None)
            cl.pop("audio_src_end", None)
            self.on_modified()
            self.redraw()
            ar = self._is_ar()
            self.show_hud_toast("🎯 تم إعادة محاذاة الصوت مع الفيديو بنجاح" if ar else "🎯 Audio re-aligned with video successfully")

    def _rename_clip_dialog(self, c_idx: int):
        from ui_dialogs.modern_prompt_dialog import ask_modern_string
        ar = self._is_ar()
        if 0 <= c_idx < len(self.nle.clips):
            c = self.nle.clips[c_idx]
            cur_name = c.get("name", f"Clip {c_idx+1}")
            new_name = ask_modern_string(
                parent=self,
                title="تسمية المقطع" if ar else "Rename Clip",
                prompt=f"أدخل اسماً مخصصاً للمقطع #{c_idx+1}:" if ar else f"Enter custom name for clip #{c_idx+1}:",
                initial_value=cur_name,
                icon="✏️",
                is_ar=ar,
            )
            if new_name is not None and new_name.strip():
                self.nle.push_undo()
                c["name"] = new_name.strip()
                c["custom_name"] = True
                self.on_modified()
                self.redraw()
                self.show_hud_toast(f"✏️ {c['name']}")

    def _toggle_clip_mute(self, c_idx: int):
        if 0 <= c_idx < len(self.nle.clips):
            self.nle.push_undo()
            self.nle.clips[c_idx]["muted"] = not self.nle.clips[c_idx].get("muted", False)
            self.on_modified()
            self.redraw()

    def _open_transition_editor(self, clip_idx: int):
        app = getattr(self, "parent", None)
        if app and not hasattr(app, "open_video_transitions_dialog"):
            app = getattr(app, "parent", None)
        if app and hasattr(app, "open_video_transitions_dialog"):
            app.open_video_transitions_dialog(target_cut_index=clip_idx)

    def _merge_all_clips_action(self):
        ar = self._is_ar()
        if not self.nle.clips:
            self.show_hud_toast("⚠️ لا توجد مقاطع للدمج" if ar else "⚠️ No clips to merge")
            return
        if len(self.nle.clips) == 1:
            self.show_hud_toast("ℹ️ التايم لاين يحتوي بالفعل على مقطع واحد فقط" if ar else "ℹ️ Timeline already has only one clip")
            return
        self._join_clips_action(list(range(len(self.nle.clips))))

    def _join_clips_action(self, indices: List[int]):
        ar = self._is_ar()
        res_idx = self.nle.join_clips(indices)
        if res_idx is not None:
            self.selected_clip_indices = {res_idx}
            self.selected_ref = ("clip", res_idx)
            self.on_select(self.selected_ref)
            self.on_modified()
            self.redraw()
            self.show_hud_toast("⚡ تم دمج ولحام المقاطع بنجاح" if ar else "⚡ Clips joined into single clip successfully")
            app = getattr(self, "parent", None)
            while app and not hasattr(app, "_refresh_master_export_summary"):
                app = getattr(app, "parent", None)
            if app and hasattr(app, "_refresh_master_export_summary"):
                app._refresh_master_export_summary()

    def _unmerge_clip_action(self, clip_idx: int):
        ar = self._is_ar()
        if self.nle.unmerge_clip(clip_idx):
            self.selected_clip_indices = {clip_idx}
            self.selected_ref = ("clip", clip_idx)
            self.on_select(self.selected_ref)
            self.on_modified()
            self.redraw()
            self.show_hud_toast("⚡ تم فك دمج المقطع واستعادة المقاطع" if ar else "⚡ Compound clip unmerged successfully")
            app = getattr(self, "parent", None)
            while app and not hasattr(app, "_refresh_master_export_summary"):
                app = getattr(app, "parent", None)
            if app and hasattr(app, "_refresh_master_export_summary"):
                app._refresh_master_export_summary()
