"""
Master Export Controller Mixin
Handles selective modular export orchestration, branding configs, silence options, and export execution.
"""

import copy
import re
import sys
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, filedialog, ttk

from video_studio.aspect_ratios import ASPECT_RATIOS, slice_keyframes_for_clip
from video_studio.color_grading import is_color_neutral
from video_studio.transitions import get_transition_info
from video_studio.filter_compositor import get_available_video_encoders
import convert


class MasterExportMixin:
    """Provides master video and audio export methods for MediaAudioStudioApp."""

    @staticmethod
    def _propagate_parent_transform_to_subclips(parent_clip: dict, sub_clips_list: list, parent_tl_base: float = 0.0):
        """Ensures sub_clips inherit parent clip's custom_transform when not individually overridden."""
        if not isinstance(parent_clip, dict) or not parent_clip.get("custom_transform"):
            return
        parent_kfs = list(parent_clip.get("keyframes", []) or [])
        for sc in sub_clips_list:
            if sc.get("custom_transform"):
                continue
            sc["custom_transform"] = True
            sc["zoom"] = parent_clip.get("zoom", 1.0)
            sc["pan_x"] = parent_clip.get("pan_x", 0.0)
            sc["pan_y"] = parent_clip.get("pan_y", 0.0)
            sc["rotation"] = parent_clip.get("rotation", 0.0)
            sc["flip_h"] = bool(parent_clip.get("flip_h", False))
            if parent_kfs:
                sc_local_t = max(0.0, float(sc.get("tl_start", 0.0)) - float(parent_tl_base or 0.0))
                sc_dur = max(0.05, float(sc.get("tl_dur", 0.1) or 0.1))
                sc_spd = max(0.25, float(sc.get("speed", 1.0) or 1.0))
                sc["keyframes"] = slice_keyframes_for_clip(parent_kfs, sc_local_t, sc_dur, speed=sc_spd)

    @staticmethod
    def _resolve_clip_local_video_transform(parent_clip: dict, base_vt: dict, clip_tl_start: float, clip_dur: float) -> dict:
        """
        Builds a clip-local video_transform whose global keyframes are sliced to [0, clip_dur]
        relative to the parent clip's original timeline start.
        """
        if isinstance(parent_clip, dict) and parent_clip.get("custom_transform"):
            return {
                "zoom": parent_clip.get("zoom", 1.0),
                "pan_x": parent_clip.get("pan_x", 0.0),
                "pan_y": parent_clip.get("pan_y", 0.0),
                "rotation": parent_clip.get("rotation", 0.0),
                "flip_h": bool(parent_clip.get("flip_h", False)),
                "clamp_edges": bool((base_vt or {}).get("clamp_edges", True)),
                "keyframes": list(parent_clip.get("keyframes", []) or []),
            }
        local_vt = dict(base_vt or {})
        global_kfs = local_vt.get("keyframes")
        if global_kfs:
            local_vt["keyframes"] = slice_keyframes_for_clip(
                global_kfs,
                clip_tl_start=float(clip_tl_start or 0.0),
                clip_tl_dur=max(0.1, float(clip_dur or 0.1)),
                speed=1.0,
            )
        return local_vt

    def _set_all_export_toggles(self, state: bool):
        val = bool(state)
        for v_attr in (
            "export_opt_framing_var",
            "export_opt_timeline_var",
            "export_opt_overlays_var",
            "trim_color_var",
            "trim_remove_silence_var",
            "export_opt_audio_fx_var",
            "trim_burn_subs_var",
            "export_opt_transcript_files_var",
        ):
            if hasattr(self, v_attr):
                getattr(self, v_attr).set(val)
        self._on_trim_branding_toggle()

    def _refresh_modular_export_combos(self):
        if not hasattr(self, "export_format_combo"):
            return
        is_ar = self.language_var.get() == "العربية"
        fmt_items = [
            ("same", "نفس الصيغة الأصلية" if is_ar else "Same as Source"),
            (".mp4", "MP4 (H.264 متوافق شامل)" if is_ar else "MP4 (H.264 Universal)"),
            (".mp4_hevc", "MP4 (H.265 ضغط فائق)" if is_ar else "MP4 (H.265 / HEVC Ultra Compress)"),
            (".mkv", "MKV"),
            (".mov", "MOV"),
            (".webm", "WebM (VP9)"),
            (".avi", "AVI"),
            (".mp3", "MP3 (صوت فقط)" if is_ar else "MP3 (Audio Only)"),
        ]
        self._exp_fmt_map = {disp: k for k, disp in fmt_items}
        self._exp_fmt_rev = {k: disp for k, disp in fmt_items}
        self.export_format_combo.configure(values=[disp for _, disp in fmt_items])
        cur_fk = getattr(self, "export_format_key", "same")
        self.export_format_combo_var.set(self._exp_fmt_rev.get(cur_fk, fmt_items[0][1]))

        is_audio_only_fmt = cur_fk in {".mp3", ".m4a", ".wav", ".flac", ".ogg"}
        if is_audio_only_fmt:
            sz_items = [
                ("Audio 320k", "🎵 جودة فائقة جداً (320 kbps)" if is_ar else "🎵 Ultra Audio (320 kbps)"),
                ("Audio 192k", "🎯 جودة عالية قياسية (192 kbps)" if is_ar else "🎯 High Standard (192 kbps)"),
                ("Audio 160k", "🎧 جودة متوازنة (160 kbps)" if is_ar else "🎧 Balanced Quality (160 kbps)"),
                ("Audio 128k", "⚡ ضغط ذكي (128 kbps)" if is_ar else "⚡ Smart Compress (128 kbps)"),
                ("Audio 96k", "🗜️ ضغط قوي (96 kbps)" if is_ar else "🗜️ High Compress (96 kbps)"),
                ("Audio 64k", "📦 أصغر حجم - واتساب (64 kbps)" if is_ar else "📦 Smallest Size (64 kbps)"),
            ]
            default_sk = "Audio 192k"
        else:
            sz_items = [
                ("Match Source", "🎯 نفس جودة وحجم المصدر" if is_ar else "🎯 Match Source (Original Size)"),
                ("Smart Compress", "⚡ ضغط ذكي متوازن (~30 ميجا لدقيقتين)" if is_ar else "⚡ Smart Compress (Balanced Quality, ~30MB)"),
                ("High Compress", "🗜️ ضغط قوي (~18-20 ميجا لدقيقتين)" if is_ar else "🗜️ High Compression (Small File, ~20MB)"),
                ("Ultra Compress", "📦 ضغط فائق جداً (~12-15 ميجا - واتساب وتليجرام)" if is_ar else "📦 Ultra Compress (Smallest File, ~12-15MB)"),
                ("Very High", "جودة فائقة (CRF 18)" if is_ar else "Ultra Quality (CRF 18)"),
                ("High", "جودة عالية متوازنة (CRF 21)" if is_ar else "High Quality (CRF 21)"),
                ("Medium", "جودة متوسطة مضغوطة (CRF 26)" if is_ar else "Medium Quality (CRF 26)"),
            ]
            default_sk = "Match Source"

        self._exp_sz_map = {disp: k for k, disp in sz_items}
        self._exp_sz_rev = {k: disp for k, disp in sz_items}
        self.export_size_combo.configure(values=[disp for _, disp in sz_items])
        cur_sk = getattr(self, "export_size_key", default_sk)
        if cur_sk not in self._exp_sz_rev:
            cur_sk = default_sk
        self.export_size_key = cur_sk
        self.export_size_combo_var.set(self._exp_sz_rev.get(cur_sk, sz_items[0][1]))

        if hasattr(self, "lbl_exp_size"):
            self.lbl_exp_size.configure(
                text=("جودة الصوت:" if is_ar else "Audio Quality:")
                if is_audio_only_fmt
                else ("الضغط/الجودة:" if is_ar else "Quality/Comp:")
            )

        # GPU / Hardware Acceleration Encoders (disabled for audio-only export)
        if hasattr(self, "export_encoder_combo"):
            if is_audio_only_fmt:
                audio_enc_disp = "🎵 صوت فقط (MP3 LAME)" if is_ar else "🎵 Audio Only (MP3 LAME)"
                self._exp_enc_map = {audio_enc_disp: "auto"}
                self._exp_enc_rev = {"auto": audio_enc_disp}
                self.export_encoder_combo.configure(values=[audio_enc_disp], state="disabled")
                self.export_encoder_combo_var.set(audio_enc_disp)
            else:
                is_hevc = (cur_fk == ".mp4_hevc")
                enc_list = get_available_video_encoders(is_hevc=is_hevc)
                self._exp_enc_map = {}
                self._exp_enc_rev = {}
                combo_vals = []
                for item in enc_list:
                    disp = item["name_ar"] if is_ar else item["name_en"]
                    self._exp_enc_map[disp] = item["id"]
                    self._exp_enc_rev[item["id"]] = disp
                    combo_vals.append(disp)
                self.export_encoder_combo.configure(values=combo_vals, state="readonly")
                cur_enc = getattr(self, "export_encoder_key", "auto")
                self.export_encoder_combo_var.set(self._exp_enc_rev.get(cur_enc, combo_vals[0] if combo_vals else "auto"))

    def _on_export_format_or_size_changed(self, _e=None):
        old_fk = getattr(self, "export_format_key", "same")
        if hasattr(self, "_exp_fmt_map"):
            self.export_format_key = self._exp_fmt_map.get(self.export_format_combo_var.get(), "same")
        if hasattr(self, "_exp_sz_map"):
            self.export_size_key = self._exp_sz_map.get(self.export_size_combo_var.get(), "Match Source")
        _audio_fmts = {".mp3", ".m4a", ".wav", ".flac", ".ogg"}
        if (old_fk == ".mp4_hevc") != (self.export_format_key == ".mp4_hevc") or (old_fk in _audio_fmts) != (self.export_format_key in _audio_fmts):
            self._refresh_modular_export_combos()
        self._refresh_master_export_summary()

    def _on_export_encoder_changed(self, _e=None):
        if hasattr(self, "_exp_enc_map") and hasattr(self, "export_encoder_combo_var"):
            self.export_encoder_key = self._exp_enc_map.get(self.export_encoder_combo_var.get(), "auto")
        self._refresh_master_export_summary()

    def _on_export_scope_changed(self):
        self._sync_export_clip_filter_ui()
        self._refresh_master_export_summary()
        self._update_export_name_preview()

    def _sync_export_clip_filter_ui(self):
        """Show/hide and update the clip-subset controls for separate batch export."""
        if not hasattr(self, "exp_clip_filter_frame"):
            return
        scope = self.export_scope_var.get() if hasattr(self, "export_scope_var") else ""
        if scope != "separate":
            self.exp_clip_filter_frame.grid_remove()
            return

        self.exp_clip_filter_frame.grid()
        clips = getattr(getattr(self, "nle_project", None), "clips", []) or []
        total = max(1, len(clips))
        is_ar = self.language_var.get() == "العربية"

        if hasattr(self, "spin_exp_range_from"):
            self.spin_exp_range_from.configure(to=total)
        if hasattr(self, "spin_exp_range_to"):
            self.spin_exp_range_to.configure(to=total)
        if hasattr(self, "export_clip_range_to_var"):
            cur_to = self.export_clip_range_to_var.get().strip()
            if not cur_to or cur_to == "1" and total > 1 and not getattr(self, "_range_to_user_edited", False):
                self.export_clip_range_to_var.set(str(total))
        if hasattr(self, "lbl_exp_range_hint"):
            self.lbl_exp_range_hint.configure(
                text=f"(المتاح: 1 إلى {len(clips)})" if is_ar else f"(Available: 1 to {len(clips)})"
            )

        mode = self.export_clip_filter_mode_var.get() if hasattr(self, "export_clip_filter_mode_var") else "all"
        if mode == "range":
            self.exp_clip_range_box.grid()
            self.exp_clip_custom_box.grid_remove()
        elif mode == "custom":
            self.exp_clip_range_box.grid_remove()
            self.exp_clip_custom_box.grid()
        else:
            self.exp_clip_range_box.grid_remove()
            self.exp_clip_custom_box.grid_remove()

    def _on_export_clip_filter_changed(self):
        self._sync_export_clip_filter_ui()
        self._refresh_master_export_summary()
        self._update_export_name_preview()

    def _on_export_clip_filter_inputs_changed(self):
        if getattr(self, "_suppress_clip_filter_trace", False):
            return
        if hasattr(self, "export_clip_filter_mode_var") and self.export_clip_filter_mode_var.get() == "range":
            self._range_to_user_edited = True
        self._refresh_master_export_summary()
        self._update_export_name_preview()

    @staticmethod
    def _normalize_clip_number_text(raw: str) -> str:
        trans = str.maketrans("٠١٢٣٤٥٦٧٨٩،؛", "0123456789,,")
        return str(raw or "").translate(trans)

    def _resolve_selected_export_clips(self):
        """Return ([(orig_idx_0based, clip_dict), ...], error_message_or_None)."""
        clips = getattr(getattr(self, "nle_project", None), "clips", []) or []
        is_ar = self.language_var.get() == "العربية"
        if not clips:
            return [], ("لا توجد مقاطع على التايم لاين." if is_ar else "No clips on timeline.")

        total = len(clips)
        mode = self.export_clip_filter_mode_var.get() if hasattr(self, "export_clip_filter_mode_var") else "all"
        if mode == "all":
            return [(i, cl) for i, cl in enumerate(clips)], None

        if mode == "range":
            s_raw = self._normalize_clip_number_text(self.export_clip_range_from_var.get()).strip()
            e_raw = self._normalize_clip_number_text(self.export_clip_range_to_var.get()).strip()
            if not s_raw.isdigit() or not e_raw.isdigit():
                return [], ("أدخل أرقاماً صحيحة للنطاق (من - إلى)." if is_ar else "Enter valid numbers for range (From - To).")
            s_num = int(s_raw)
            e_num = int(e_raw)
            if s_num < 1 or e_num > total or s_num > e_num:
                return [], (
                    f"النطاق يجب أن يكون بين 1 و {total} (ومن <= إلى)."
                    if is_ar
                    else f"Range must be between 1 and {total} (From <= To)."
                )
            return [(i, clips[i]) for i in range(s_num - 1, e_num)], None

        # mode == "custom"
        raw_list = self._normalize_clip_number_text(self.export_clip_custom_list_var.get()).strip()
        if not raw_list:
            return [], ("أدخل أرقام المقاطع (مثل: 1, 3, 5) أو اختر من القائمة." if is_ar else "Enter clip numbers (e.g. 1, 3, 5) or pick from list.")

        chosen_indices = []
        seen = set()
        tokens = [t.strip() for t in re.split(r"[,\s]+", raw_list) if t.strip()]
        for tok in tokens:
            if "-" in tok:
                parts = tok.split("-")
                if len(parts) != 2 or not parts[0].strip().isdigit() or not parts[1].strip().isdigit():
                    return [], (f"صيغة غير صحيحة: '{tok}'" if is_ar else f"Invalid range token: '{tok}'")
                a, b = int(parts[0].strip()), int(parts[1].strip())
                if a < 1 or b > total or a > b:
                    return [], (
                        f"النطاق '{tok}' خارج حدود المقاطع (1 إلى {total})."
                        if is_ar
                        else f"Range '{tok}' is out of bounds (1 to {total})."
                    )
                for n in range(a, b + 1):
                    if (n - 1) not in seen:
                        seen.add(n - 1)
                        chosen_indices.append(n - 1)
            elif tok.isdigit():
                n = int(tok)
                if n < 1 or n > total:
                    return [], (
                        f"رقم المقطع {n} خارج الحدود (1 إلى {total})."
                        if is_ar
                        else f"Clip number {n} is out of bounds (1 to {total})."
                    )
                if (n - 1) not in seen:
                    seen.add(n - 1)
                    chosen_indices.append(n - 1)
            else:
                return [], (f"قيمة غير صالحة: '{tok}'" if is_ar else f"Invalid value: '{tok}'")

        if not chosen_indices:
            return [], ("لم يتم تحديد أي مقاطع." if is_ar else "No clips selected.")
        return [(idx, clips[idx]) for idx in chosen_indices], None

    @staticmethod
    def _format_clip_indices_compact(indices_1based) -> str:
        """Format sorted 1-based indices into compact string like '1-3, 5, 7-8'."""
        nums = sorted(set(int(x) for x in indices_1based))
        if not nums:
            return ""
        ranges = []
        start = prev = nums[0]
        for n in nums[1:]:
            if n == prev + 1:
                prev = n
            else:
                ranges.append(f"{start}-{prev}" if start != prev else f"{start}")
                start = prev = n
        ranges.append(f"{start}-{prev}" if start != prev else f"{start}")
        return ", ".join(ranges)

    def _open_export_clip_picker_dialog(self):
        """Open a checklist dialog allowing the user to pick specific clips to export."""
        clips = getattr(getattr(self, "nle_project", None), "clips", []) or []
        is_ar = self.language_var.get() == "العربية"
        if not clips:
            messagebox.showwarning(
                self.text("app_title"),
                "لا توجد مقاطع على التايم لاين حالياً." if is_ar else "No clips on timeline.",
            )
            return

        # Pre-check currently resolved indices if valid, otherwise check all
        cur_pairs, cur_err = self._resolve_selected_export_clips()
        if not cur_err and cur_pairs:
            prechecked = {idx for idx, _ in cur_pairs}
        else:
            prechecked = set(range(len(clips)))

        dlg = tk.Toplevel(self)
        dlg.title("☑️ اختيار المقاطع للتصدير" if is_ar else "☑️ Select Clips to Export")
        dlg.geometry("480x480")
        dlg.transient(self)
        dlg.grab_set()
        if hasattr(self, "_apply_theme_to_toplevel"):
            try:
                self._apply_theme_to_toplevel(dlg)
            except Exception:
                pass

        header = ttk.Frame(dlg, padding=(10, 8))
        header.pack(fill="x")
        ttk.Label(
            header,
            text=f"اختر المقاطع المطلوب تصديرها ({len(clips)} مقطع):" if is_ar else f"Select clips to export ({len(clips)} total):",
            font=("Segoe UI", 10, "bold"),
        ).pack(anchor="w")

        quick_bar = ttk.Frame(dlg, padding=(10, 0, 10, 6))
        quick_bar.pack(fill="x")

        vars_list = []

        def _set_all(val: bool):
            for v in vars_list:
                v.set(val)

        def _select_first_n(n: int):
            for i, v in enumerate(vars_list):
                v.set(i < n)

        def _invert():
            for v in vars_list:
                v.set(not v.get())

        ttk.Button(quick_bar, text="تحديد الكل" if is_ar else "Select All", command=lambda: _set_all(True)).pack(side="left", padx=(0, 4))
        ttk.Button(quick_bar, text="إلغاء الكل" if is_ar else "Clear All", command=lambda: _set_all(False)).pack(side="left", padx=(0, 4))
        ttk.Button(quick_bar, text="أول 5" if is_ar else "First 5", command=lambda: _select_first_n(5)).pack(side="left", padx=(0, 4))
        ttk.Button(quick_bar, text="عكس التحديد" if is_ar else "Invert", command=_invert).pack(side="left")

        list_container = ttk.Frame(dlg, padding=(10, 2))
        list_container.pack(fill="both", expand=True)

        bg_col = "#161b22" if getattr(self, "dark_mode_var", None) and self.dark_mode_var.get() else "#ffffff"
        canvas = tk.Canvas(list_container, highlightthickness=0, bg=bg_col)
        scrollbar = ttk.Scrollbar(list_container, orient="vertical", command=canvas.yview)
        inner = ttk.Frame(canvas)
        inner.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas_win = canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(canvas_win, width=e.width))
        canvas.configure(yscrollcommand=scrollbar.set)

        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        def _on_mousewheel(event):
            canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        canvas.bind("<MouseWheel>", _on_mousewheel)

        for idx, cl in enumerate(clips):
            var = tk.BooleanVar(value=(idx in prechecked))
            vars_list.append(var)

            c_title = self._get_clip_custom_name(cl) or self._get_clip_text_export_name(cl, idx)
            if not c_title:
                c_title = str(cl.get("name", "")).strip() or (f"مقطع {idx + 1}" if is_ar else f"Clip {idx + 1}")
            if len(c_title) > 36:
                c_title = c_title[:35] + "…"

            if cl.get("sub_clips"):
                s0 = float(cl["sub_clips"][0].get("src_start", 0.0))
                s1 = float(cl["sub_clips"][-1].get("src_end", 0.0))
                dur = sum(
                    float(sc.get("tl_dur", (float(sc["src_end"]) - float(sc["src_start"])) / max(0.25, float(sc.get("speed", 1.0) or 1.0))))
                    for sc in cl["sub_clips"]
                )
            else:
                s0 = float(cl.get("src_start", 0.0))
                s1 = float(cl.get("src_end", 0.0))
                spd = max(0.25, float(cl.get("speed", 1.0) or 1.0))
                dur = max(0.1, (s1 - s0) / spd)

            label_txt = f"#{idx + 1:02d} — {c_title}  ({convert.format_time_label(s0)} → {convert.format_time_label(s1)} | {dur:.1f}s)"
            chk = ttk.Checkbutton(inner, text=label_txt, variable=var)
            chk.pack(anchor="w", fill="x", pady=2, padx=4)

        footer = ttk.Frame(dlg, padding=(10, 8))
        footer.pack(fill="x")

        def _apply():
            picked = [i + 1 for i, v in enumerate(vars_list) if v.get()]
            if not picked:
                messagebox.showwarning(
                    self.text("app_title"),
                    "يرجى تحديد مقطع واحد على الأقل." if is_ar else "Please select at least one clip.",
                    parent=dlg,
                )
                return
            self._suppress_clip_filter_trace = True
            try:
                if hasattr(self, "export_clip_filter_mode_var"):
                    self.export_clip_filter_mode_var.set("custom")
                if hasattr(self, "export_clip_custom_list_var"):
                    self.export_clip_custom_list_var.set(self._format_clip_indices_compact(picked))
            finally:
                self._suppress_clip_filter_trace = False
            self._sync_export_clip_filter_ui()
            self._refresh_master_export_summary()
            self._update_export_name_preview()
            dlg.destroy()

        ttk.Button(footer, text="✅ تطبيق" if is_ar else "✅ Apply", command=_apply, style="Action.TButton").pack(side="right", padx=(6, 0))
        ttk.Button(footer, text="إلغاء" if is_ar else "Cancel", command=dlg.destroy).pack(side="right")

    def _get_clip_custom_name(self, clip) -> str:
        """Return sanitized user-assigned custom name for a clip, or '' if auto-generated."""
        if not isinstance(clip, dict):
            return ""
        raw_nm = str(clip.get("name", "")).strip()
        if not raw_nm:
            return ""
        if not clip.get("custom_name"):
            stem = self.input_path.stem if getattr(self, "input_path", None) else ""
            stem_prefix = stem[:28] if stem else ""
            check_nm = raw_nm
            while True:
                stripped = re.sub(
                    r"(?:\s*\((?:Copy|بدون سكتات|No Silences)\)|\s*#\d+)$",
                    "",
                    check_nm,
                ).strip()
                if stripped == check_nm:
                    break
                check_nm = stripped
            if not check_nm:
                return ""
            if stem and (check_nm == stem or check_nm == stem_prefix):
                return ""
            if re.match(r"^Clip(?:\s*#?\d+)?$", check_nm):
                return ""
            if check_nm.startswith("🔗 مقطع مدمج") or check_nm.startswith("🔇"):
                return ""
        return re.sub(r'[\\/*?:"<>|]', '_', raw_nm).strip()

    def _get_clip_text_export_name(self, clip, clip_idx: int = 0) -> str:
        """
        If a clip has no custom name and no global export name is provided,
        derive a sequential filename from the clip's V3 text overlay:
        e.g. '01 - <text>'.
        """
        if not isinstance(clip, dict) or not hasattr(self, "nle_project"):
            return ""
        nle = self.nle_project
        raw_texts = nle.all_text_items() if hasattr(nle, "all_text_items") else getattr(nle, "text_items", [])
        if not raw_texts:
            return ""

        c_tl_start = float(clip.get("tl_start", 0.0) or 0.0)
        if clip.get("tl_end") is not None:
            c_tl_end = float(clip["tl_end"])
        elif clip.get("sub_clips"):
            dur_sum = sum(
                float(sc.get("tl_dur", (float(sc.get("src_end", 0.0)) - float(sc.get("src_start", 0.0))) / max(0.25, float(sc.get("speed", 1.0) or 1.0))))
                for sc in clip["sub_clips"]
            )
            c_tl_end = c_tl_start + max(0.1, dur_sum)
        else:
            spd = max(0.25, float(clip.get("speed", 1.0) or 1.0))
            dur = (float(clip.get("src_end", 0.0)) - float(clip.get("src_start", 0.0))) / spd
            c_tl_end = c_tl_start + max(0.1, dur)

        best_specific = None  # (overlap, start_sec, text)
        best_full = None
        for it in raw_texts:
            if not isinstance(it, dict) or not it.get("enabled", True):
                continue
            txt = str(it.get("text", "") or "").strip()
            if not txt:
                continue
            if it.get("full_duration", False):
                if best_full is None:
                    best_full = txt
                continue
            s_sec = float(it.get("start_sec", 0.0) or 0.0)
            e_sec = float(it.get("end_sec", s_sec + 5.0) or (s_sec + 5.0))
            ov = min(c_tl_end, e_sec) - max(c_tl_start, s_sec)
            if ov > 0.05:
                cand = (ov, -s_sec, txt)
                if best_specific is None or cand > best_specific:
                    best_specific = cand

        chosen = best_specific[2] if best_specific is not None else best_full
        if not chosen:
            return ""
        clean = re.sub(r'\s+', ' ', chosen).strip()
        clean = re.sub(r'[\\/*?:"<>|]', '_', clean).strip(" .")
        if len(clean) > 120:
            clean = clean[:120].rstrip(" .")
        if not clean:
            return ""
        return f"{int(clip_idx) + 1:02d} - {clean}"

    def _reset_export_custom_name(self):
        self._auto_prefilled_clip_export_name = None
        if hasattr(self, "export_custom_name_var"):
            self.export_custom_name_var.set("")
        if hasattr(self, "entry_export_custom_name") and hasattr(self.entry_export_custom_name, "delete"):
            self.entry_export_custom_name.delete("1.0", "end")
        self._update_export_name_preview()

    def _update_export_name_preview(self):
        if not hasattr(self, "lbl_export_name_preview") or not self.lbl_export_name_preview.winfo_exists():
            return
        is_ar = (getattr(self, "language_var", None) and self.language_var.get() == "العربية")
        stem = self.input_path.stem if getattr(self, "input_path", None) else "video"
        
        c_name = ""
        if hasattr(self, "entry_export_custom_name") and hasattr(self.entry_export_custom_name, "get"):
            c_name = self.entry_export_custom_name.get().strip()
        if not c_name and hasattr(self, "export_custom_name_var"):
            c_name = self.export_custom_name_var.get().strip()

        fmt = getattr(self, "export_format_key", ".mp4")
        ext = ".mp4" if (not fmt or fmt in ("same", ".mp4_hevc")) else fmt.lower()
        scope = self.export_scope_var.get() if hasattr(self, "export_scope_var") else ""

        if not scope:
            preview = "معاينة: (يرجى اختيار نوع ونطاق التصدير أعلاه)" if is_ar else "Preview: (please select export scope above)"
            self.lbl_export_name_preview.configure(text=preview)
            return

        if scope == "separate":
            base = c_name if c_name else stem
            clips_list = getattr(self.nle_project, "clips", []) if hasattr(self, "nle_project") else []
            if clips_list:
                sel_pairs, sel_err = self._resolve_selected_export_clips()
                if sel_err:
                    preview = f"⚠️ {sel_err}"
                else:
                    sample_names = []
                    for idx, cl in sel_pairs[:2]:
                        cl_custom = self._get_clip_custom_name(cl)
                        cl_text = self._get_clip_text_export_name(cl, idx) if (not c_name and not cl_custom) else ""
                        if cl_custom:
                            sample_names.append(f"{cl_custom}{ext}")
                        elif cl_text:
                            sample_names.append(f"{cl_text}{ext}")
                        elif cl.get("sub_clips"):
                            sample_names.append(f"{base}_{idx+1:02d}_merged{ext}" if c_name else f"{stem}_clip{idx+1:02d}_merged{ext}")
                        else:
                            sample_names.append(f"{base}_مقطع_{idx+1:02d}{ext}" if is_ar else f"{base}_clip{idx+1:02d}{ext}")
                    sep = " ، " if is_ar else ", "
                    tail = " ..." if len(sel_pairs) > 2 else ""
                    prefix = (f"معاينة ({len(sel_pairs)} مقطع): " if is_ar else f"Preview ({len(sel_pairs)} clips): ")
                    preview = prefix + sep.join(sample_names) + tail
            else:
                preview = f"معاينة: {base}_مقطع_01{ext} ، {base}_مقطع_02{ext} ..." if is_ar else f"Preview: {base}_clip01{ext}, {base}_clip02{ext} ..."
        elif scope == "selected":
            sel_idx = 1
            clip_title = ""
            sel_ref = getattr(self, "player_canvas_selected", None)
            if isinstance(sel_ref, tuple) and sel_ref[0] in ("clip", "V1_clip", "A1_clip"):
                sel_idx = sel_ref[1] + 1
                if hasattr(self, "nle_project") and 0 <= sel_ref[1] < len(self.nle_project.clips):
                    clip_title = self._get_clip_custom_name(self.nle_project.clips[sel_ref[1]])
            elif hasattr(self, "davinci_timeline") and self.davinci_timeline.selected_ref and self.davinci_timeline.selected_ref[0] in ("clip", "V1_clip", "A1_clip"):
                sel_idx = self.davinci_timeline.selected_ref[1] + 1
                if hasattr(self, "nle_project") and 0 <= self.davinci_timeline.selected_ref[1] < len(self.nle_project.clips):
                    clip_title = self._get_clip_custom_name(self.nle_project.clips[self.davinci_timeline.selected_ref[1]])

            effective_name = c_name or clip_title or (
                self._get_clip_text_export_name(self.nle_project.clips[sel_idx - 1], sel_idx - 1)
                if hasattr(self, "nle_project") and 0 <= (sel_idx - 1) < len(self.nle_project.clips)
                else ""
            )
            if effective_name:
                preview = f"معاينة: {effective_name}{ext}" if is_ar else f"Preview: {effective_name}{ext}"
            else:
                preview = f"معاينة: {stem}_clip{sel_idx}_styled{ext}" if is_ar else f"Preview: {stem}_clip{sel_idx}_styled{ext}"
        else:
            single_clip_name = ""
            if not c_name and hasattr(self, "nle_project") and len(self.nle_project.clips) == 1:
                single_clip_name = self._get_clip_custom_name(self.nle_project.clips[0]) or self._get_clip_text_export_name(self.nle_project.clips[0], 0)
            effective_name = c_name or single_clip_name
            if effective_name:
                preview = f"معاينة: {effective_name}{ext}" if is_ar else f"Preview: {effective_name}{ext}"
            else:
                preview = f"معاينة: {stem}_styled{ext}" if is_ar else f"Preview: {stem}_styled{ext}"
        self.lbl_export_name_preview.configure(text=preview)

    def export_selected_clip_only(self, clip_idx=None):
        if clip_idx is None:
            sel = getattr(self, "player_canvas_selected", None)
            if isinstance(sel, tuple) and sel[0] in ("clip", "V1_clip", "A1_clip"):
                clip_idx = sel[1]
            elif hasattr(self, "davinci_timeline") and self.davinci_timeline.selected_ref and self.davinci_timeline.selected_ref[0] in ("clip", "V1_clip", "A1_clip"):
                clip_idx = self.davinci_timeline.selected_ref[1]
            else:
                clip_idx = 0

        if not hasattr(self, "nle_project") or not (0 <= clip_idx < len(self.nle_project.clips)):
            is_ar = self.language_var.get() == "العربية"
            messagebox.showwarning(self.text("app_title"), "يرجى تحديد مقطع من شريط التايم لاين لتصديره." if is_ar else "Please select a clip on the timeline first.")
            return

        self.player_canvas_selected = ("clip", clip_idx)
        if hasattr(self, "davinci_timeline"):
            self.davinci_timeline.selected_ref = ("clip", clip_idx)
            self.davinci_timeline.redraw()

        if hasattr(self, "export_scope_var"):
            self.export_scope_var.set("selected")

        c = self.nle_project.clips[clip_idx]
        self.trim_start_var.set(self._format_time(float(c.get("src_start", 0.0))))
        self.trim_end_var.set(self._format_time(float(c.get("src_end", 0.0))))

        # Auto-prefill custom name from clip title if custom title exists and entry is empty or previously auto-prefilled
        clip_custom_title = self._get_clip_custom_name(c)
        current_entry_val = ""
        if hasattr(self, "entry_export_custom_name") and hasattr(self.entry_export_custom_name, "get"):
            current_entry_val = self.entry_export_custom_name.get().strip()
        if not current_entry_val and hasattr(self, "export_custom_name_var"):
            current_entry_val = self.export_custom_name_var.get().strip()
        last_auto = getattr(self, "_auto_prefilled_clip_export_name", None)
        if not current_entry_val or (last_auto and current_entry_val == last_auto):
            if hasattr(self, "entry_export_custom_name") and hasattr(self.entry_export_custom_name, "insert"):
                self.entry_export_custom_name.delete("1.0", "end")
                if clip_custom_title:
                    self.entry_export_custom_name.insert("1.0", clip_custom_title)
            if hasattr(self, "export_custom_name_var"):
                self.export_custom_name_var.set(clip_custom_title)
            self._auto_prefilled_clip_export_name = clip_custom_title or None

        self._refresh_master_export_summary()
        self._update_export_name_preview()
        if hasattr(self, "notebook") and hasattr(self, "tab_player"):
            try:
                self.notebook.select(self.tab_player)
            except Exception:
                pass
        if hasattr(self, "_show_inspector_context"):
            self._show_inspector_context("export")

    def export_all_clips_separately(self):
        if not hasattr(self, "nle_project") or not self.nle_project.clips:
            is_ar = self.language_var.get() == "العربية"
            messagebox.showwarning(self.text("app_title"), "لا توجد مقاطع على التايم لاين لتصديرها." if is_ar else "No clips on timeline to export.")
            return
        last_auto = getattr(self, "_auto_prefilled_clip_export_name", None)
        if last_auto:
            cur_val = ""
            if hasattr(self, "entry_export_custom_name") and hasattr(self.entry_export_custom_name, "get"):
                cur_val = self.entry_export_custom_name.get().strip()
            if not cur_val and hasattr(self, "export_custom_name_var"):
                cur_val = self.export_custom_name_var.get().strip()
            if cur_val == last_auto:
                self._reset_export_custom_name()
        if hasattr(self, "export_scope_var"):
            self.export_scope_var.set("separate")
        self._refresh_master_export_summary()
        if hasattr(self, "notebook") and hasattr(self, "tab_player"):
            try:
                self.notebook.select(self.tab_player)
            except Exception:
                pass
        if hasattr(self, "_show_inspector_context"):
            self._show_inspector_context("export")

    def _refresh_master_export_summary(self):
        if not hasattr(self, "master_export_summary_var"):
            return
        is_ar = self.language_var.get() == "العربية"

        # Modular selection states
        inc_framing = bool(self.export_opt_framing_var.get()) if hasattr(self, "export_opt_framing_var") else True
        inc_timeline = bool(self.export_opt_timeline_var.get()) if hasattr(self, "export_opt_timeline_var") else True
        inc_overlays = bool(self.export_opt_overlays_var.get()) if hasattr(self, "export_opt_overlays_var") else True
        inc_color = bool(self.trim_color_var.get()) if hasattr(self, "trim_color_var") else False
        inc_silence = bool(self.trim_remove_silence_var.get()) if hasattr(self, "trim_remove_silence_var") else False
        inc_audio = bool(self.export_opt_audio_fx_var.get()) if hasattr(self, "export_opt_audio_fx_var") else True
        inc_subs = bool(self.trim_burn_subs_var.get()) if hasattr(self, "trim_burn_subs_var") else False
        inc_transcript = bool(self.export_opt_transcript_files_var.get()) if hasattr(self, "export_opt_transcript_files_var") else False

        ratio = self.trim_aspect_var.get() if hasattr(self, "trim_aspect_var") else "original"
        ratio_name = ASPECT_RATIOS.get(ratio, {}).get("label_ar" if is_ar else "label_en", ratio)

        has_nle = hasattr(self, "nle_project")
        v4_on = (not has_nle) or self.nle_project.track_enabled.get("V4", True)
        v3_on = (not has_nle) or self.nle_project.track_enabled.get("V3", True)
        v2_on = (not has_nle) or self.nle_project.track_enabled.get("V2", True)

        all_media = self.nle_project.all_media_items() if (has_nle and hasattr(self.nle_project, "all_media_items")) else (self.nle_project.media_items if has_nle else [])
        all_text = self.nle_project.all_text_items() if (has_nle and hasattr(self.nle_project, "all_text_items")) else (self.nle_project.text_items if has_nle else [])
        all_logos = self.nle_project.all_logo_items() if (has_nle and hasattr(self.nle_project, "all_logo_items")) else (self.nle_project.logo_items if has_nle else [])

        media_count = len(all_media) if (has_nle and inc_overlays and v2_on) else 0
        text_count = len(all_text) if (has_nle and inc_overlays and v3_on) else (1 if (inc_overlays and v3_on and self.video_branding_config.get("title_text")) else 0)
        has_logo = bool(inc_overlays and v4_on and (all_logos or self.video_branding_config.get("logo_path")))

        export_scope = self.export_scope_var.get() if hasattr(self, "export_scope_var") else ""
        is_clip_only = (export_scope == "selected")
        is_batch_separate = (export_scope == "separate")

        selected_clip_idx = None
        if has_nle:
            sel_ref = getattr(self, "player_canvas_selected", None)
            if isinstance(sel_ref, tuple) and sel_ref[0] in ("clip", "V1_clip", "A1_clip"):
                selected_clip_idx = sel_ref[1]
            elif hasattr(self, "davinci_timeline") and self.davinci_timeline.selected_ref and self.davinci_timeline.selected_ref[0] in ("clip", "V1_clip", "A1_clip"):
                selected_clip_idx = self.davinci_timeline.selected_ref[1]

        clip_count = len(self.nle_project.clips) if has_nle else 1

        parts = []
        if not export_scope:
            if hasattr(self, "btn_master_export") and self.btn_master_export:
                self.btn_master_export.configure(
                    state="disabled",
                    text="👈 " + ("اختر نوع ونطاق التصدير للبدء" if is_ar else "Select Export Scope to Begin"),
                )
            parts.append("👈 يرجى تحديد نوع ونطاق التصدير المطلوب أعلاه" if is_ar else "👈 Please select export scope above")
        elif is_clip_only and has_nle and selected_clip_idx is not None and 0 <= selected_clip_idx < len(self.nle_project.clips):
            c_info = self.nle_project.clips[selected_clip_idx]
            dur_c = (float(c_info.get("src_end", 0.0)) - float(c_info.get("src_start", 0.0))) / max(0.25, float(c_info.get("speed", 1.0) or 1.0))
            parts.append(f"🎞️ المقطع المحدد (#{selected_clip_idx + 1} - {dur_c:.1f}ث)" if is_ar else f"🎞️ Selected Clip (#{selected_clip_idx + 1} - {dur_c:.1f}s)")
            if hasattr(self, "btn_master_export") and self.btn_master_export:
                self.btn_master_export.configure(
                    state="normal",
                    text=f"🚀 تصدير المقطع المحدد فقط (#{selected_clip_idx + 1})" if is_ar else f"🚀 Export Selected Clip Only (#{selected_clip_idx + 1})",
                )
        elif is_batch_separate:
            sel_pairs, sel_err = self._resolve_selected_export_clips()
            if sel_err:
                parts.append(f"⚠️ {sel_err}")
                if hasattr(self, "btn_master_export") and self.btn_master_export:
                    self.btn_master_export.configure(
                        state="disabled",
                        text="⚠️ " + ("حدد مقاطع صالحة للتصدير" if is_ar else "Select valid clips to export"),
                    )
            else:
                sel_count = len(sel_pairs)
                if sel_count == clip_count:
                    parts.append(f"📂 {sel_count} ملفات مستقلة (دفعة واحدة)" if is_ar else f"📂 {sel_count} separate files (batch)")
                    btn_txt = f"📂 تصدير جميع المقاطع منفصلة ({sel_count})" if is_ar else f"📂 Export All Clips Separately ({sel_count})"
                else:
                    parts.append(
                        f"📂 {sel_count} من أصل {clip_count} مقاطع منفصلة"
                        if is_ar
                        else f"📂 {sel_count} of {clip_count} clips separately"
                    )
                    btn_txt = (
                        f"📂 تصدير {sel_count} مقاطع منفصلة (من {clip_count})"
                        if is_ar
                        else f"📂 Export {sel_count} Selected Clips ({clip_count} total)"
                    )
                if hasattr(self, "btn_master_export") and self.btn_master_export:
                    self.btn_master_export.configure(state="normal", text=btn_txt)
        elif is_clip_only:
            parts.append("🎞️ المقطع المحدد (حدد مقطعاً من التايم لاين)" if is_ar else "🎞️ Selected Clip (select a clip on timeline)")
            if hasattr(self, "btn_master_export") and self.btn_master_export:
                self.btn_master_export.configure(
                    state="normal",
                    text="🚀 تصدير المقطع المحدد" if is_ar else "🚀 Export Selected Clip",
                )
        else:
            has_clip_edits = has_nle and inc_timeline and (self.nle_project.has_timeline_cuts_or_clip_fx() or clip_count > 1)
            if has_clip_edits:
                parts.append(f"🎬 {clip_count} مقاطع (كامل الشريط)" if is_ar else f"🎬 {clip_count} clips (full sequence)")
            elif not inc_timeline:
                parts.append("🎬 ملف كامل بدون تقطيع" if is_ar else "🎬 Full uncut file")
            else:
                parts.append("🎬 كامل المشروع (فيديو مدمج)" if is_ar else "🎬 Full Sequence")
            if hasattr(self, "btn_master_export") and self.btn_master_export:
                self.btn_master_export.configure(
                    state="normal",
                    text=self.text("master_export_btn"),
                )

        if inc_framing:
            parts.append(f"📐 {ratio_name}")
        else:
            parts.append("📐 أبعاد المصدر" if is_ar else "📐 Original Ratio")

        if inc_silence:
            parts.append("✂️ قص السكتات" if is_ar else "✂️ Silence Cut")
        tc = self.video_branding_config.get("transitions_config")
        if tc and tc.get("enabled"):
            t_info = get_transition_info(tc.get("default_transition", "smoothleft"))
            t_lbl = t_info.get("label_ar") if is_ar else t_info.get("label_en")
            parts.append(f"✨ {t_lbl}")
        if inc_color:
            parts.append("🎨 ألوان" if is_ar else "🎨 Color")
        if media_count > 0:
            parts.append(f"⭐ {media_count} أيقونة/صورة" if is_ar else f"⭐ {media_count} icons")
        if text_count > 0:
            parts.append(f"📝 {text_count} نصوص" if is_ar else f"📝 {text_count} texts")
        if has_logo:
            parts.append("🛡️ لوجو" if is_ar else "🛡️ Logo")
        if inc_audio:
            parts.append("🔊 صوت" if is_ar else "🔊 Audio")
        if inc_subs:
            parts.append("💬 دمج ترجمة" if is_ar else "💬 Burn Subs")
        if inc_transcript:
            parts.append("📄 تفريغ نصي" if is_ar else "📄 Transcript")

        self.master_export_summary_var.set(" | ".join(parts))
        self._update_export_name_preview()

    def _build_silence_config(self):
        if not hasattr(self, "trim_remove_silence_var") or not self.trim_remove_silence_var.get():
            return None
        noise_db, min_dur, padding, mode = self._get_silence_params()
        cfg = {
            "enabled": True,
            "noise_db": noise_db,
            "min_silence_sec": min_dur,
            "padding_sec": padding,
            "mode": mode,
            "speed_factor": 4,
            "sync_subtitles": bool(self.silence_sync_subs_var.get() if hasattr(self, "silence_sync_subs_var") else True),
        }
        if getattr(self, "silence_analysis_result", None) and self.silence_analysis_result.get("keep_intervals"):
            cfg["keep_intervals"] = self.silence_analysis_result["keep_intervals"]
        return cfg

    def _build_branding_configs(self, remap_subs_to_nle: bool = False):
        """
        Builds complete DaVinci transform, V2/V3/V4 multi-track overlays, color grading,
        and timeline-synchronized subtitle configs for FFmpeg export.
        """
        aspect_ratio = self.trim_aspect_var.get() if hasattr(self, "trim_aspect_var") else "original"
        fit_mode = self.video_branding_config.get("fit_mode", "crop")
        video_transform = {
            "zoom": float(self.video_branding_config.get("video_zoom", 1.0)),
            "pan_x": float(self.video_branding_config.get("video_pan_x", 0.0)),
            "pan_y": float(self.video_branding_config.get("video_pan_y", 0.0)),
            "rotation": float(self.video_branding_config.get("video_rotation", 0.0)),
            "flip_h": bool(self.video_branding_config.get("video_flip_h", False)),
            "clamp_edges": bool(self.video_branding_config.get("video_clamp_edges", True)),
            "keyframes": list(self.video_branding_config.get("video_keyframes", []) or []),
        }

        has_nle = hasattr(self, "nle_project")
        logo_cfg = None
        logo_items = None
        title_cfg = None
        media_overlays = None
        sub_cfg = None

        # 1. V2 Media Overlays (and extra media tracks)
        if has_nle and self.nle_project.track_enabled.get("V2", True):
            all_media = self.nle_project.all_media_items() if hasattr(self.nle_project, "all_media_items") else self.nle_project.media_items
            valid_v2 = [
                dict(it) for it in all_media
                if it.get("enabled", True) and (it.get("type") != "image" or (it.get("path") and Path(str(it["path"])).is_file()))
            ]
            if valid_v2:
                media_overlays = valid_v2

        # 2. V4 Logo Watermarks (and extra logo tracks)
        v4_on = (not has_nle) or self.nle_project.track_enabled.get("V4", True)
        if (hasattr(self, "trim_logo_var") and self.trim_logo_var.get() and v4_on) or (has_nle and v4_on and bool(getattr(self.nle_project, "logo_items", []))):
            all_logos = self.nle_project.all_logo_items() if (has_nle and hasattr(self.nle_project, "all_logo_items")) else (self.nle_project.logo_items if has_nle else [])
            if all_logos:
                valid_v4 = [
                    dict(it) for it in all_logos
                    if it.get("enabled", True) and it.get("path") and Path(str(it["path"])).is_file()
                ]
                if valid_v4:
                    logo_items = valid_v4
            if not logo_items:
                logo_p = self.video_branding_config.get("logo_path", "").strip()
                if logo_p and Path(logo_p).is_file():
                    logo_cfg = {
                        "enabled": True,
                        "path": logo_p,
                        "x_pct": float(self.video_branding_config.get("logo_x", 0.82)),
                        "y_pct": float(self.video_branding_config.get("logo_y", 0.04)),
                        "position": self.video_branding_config.get("logo_position", "top_right"),
                        "scale": float(self.video_branding_config.get("logo_scale", 0.16)),
                        "opacity": float(self.video_branding_config.get("logo_opacity", 0.85)),
                    }
                else:
                    is_clip_scope = hasattr(self, "export_scope_var") and self.export_scope_var.get() in ("selected", "separate")
                    if not is_clip_scope and getattr(self, "_allow_interactive_prompts", True):
                        is_ar = self.language_var.get() == "العربية"
                        ask_msg = (
                            "خيار اللوجو مفعل ولكن لم يتم اختيار صورة شعار بعد.\nهل تريد اختيار صورة لوجو الآن؟ (اضغط 'لا' للتصدير بدون لوجو)"
                            if is_ar else
                            "Logo watermark is enabled, but no logo file is selected.\nWould you like to choose a logo image now? (Click 'No' to export without logo)"
                        )
                        from ui_dialogs.modern_prompt_dialog import modern_askyesno
                        if modern_askyesno(
                            self,
                            title=self.text("app_title"),
                            message=ask_msg,
                            confirm_text="اختيار اللوجو" if is_ar else "Choose Logo",
                            cancel_text="بدون لوجو" if is_ar else "Export Without",
                            icon="🛡️",
                        ):
                            self._nle_add_element("logo", self.nle_playhead_sec)
                            ref_logos = self.nle_project.all_logo_items() if hasattr(self.nle_project, "all_logo_items") else self.nle_project.logo_items
                            if has_nle and ref_logos:
                                valid_v4 = [
                                    dict(it) for it in ref_logos
                                    if it.get("enabled", True) and it.get("path") and Path(str(it["path"])).is_file()
                                ]
                                if valid_v4:
                                    logo_items = valid_v4

        # 3. V3 Text+ Overlays (and extra text tracks)
        v3_on = (not has_nle) or self.nle_project.track_enabled.get("V3", True)
        if (hasattr(self, "trim_title_var") and self.trim_title_var.get() and v3_on) or (has_nle and v3_on and bool(getattr(self.nle_project, "text_items", []))):
            raw_items = self.nle_project.all_text_items() if (has_nle and hasattr(self.nle_project, "all_text_items")) else (self.nle_project.text_items if has_nle else self.video_branding_config.get("text_items", []))
            valid_items = [
                dict(it) for it in raw_items
                if it.get("enabled", True) and str(it.get("text", "")).strip()
            ]
            if valid_items:
                title_cfg = {
                    "enabled": True,
                    "text_items": valid_items,
                }
            elif self.video_branding_config.get("title_text", "").strip():
                title_cfg = {
                    "enabled": True,
                    "text": self.video_branding_config.get("title_text").strip(),
                    "position": self.video_branding_config.get("title_position", "top"),
                    "bg_color": self.video_branding_config.get("title_bg", "black"),
                    "text_color": self.video_branding_config.get("title_color", "white"),
                }

        # 4. Subtitles
        if hasattr(self, "trim_burn_subs_var") and self.trim_burn_subs_var.get():
            srt_path = None
            raw_segments = None
            if getattr(self, "caption_current_result", None) and (self.caption_current_result.get("srt") or self.caption_current_result.get("segments")):
                raw_segments = self.caption_current_result.get("segments")
                if not raw_segments and self.caption_current_result.get("srt"):
                    from video_studio.arabic_support import parse_srt_segments
                    raw_segments = parse_srt_segments(self.caption_current_result["srt"])
                if remap_subs_to_nle and has_nle and raw_segments and self.nle_project.has_timeline_cuts_or_clip_fx():
                    srt_content = convert.generate_srt_content(self.nle_project.remap_srt_segments_to_timeline(raw_segments))
                else:
                    srt_content = self.caption_current_result.get("srt") or convert.generate_srt_content(raw_segments or [])
                cache_dir = getattr(convert, "CACHE_DIR", convert.APP_DIR / ".cache")
                cache_dir.mkdir(parents=True, exist_ok=True)
                sub_tmp = cache_dir / f"trim_subs_{int(time.time() * 1000)}.srt"
                sub_tmp.write_text(srt_content, encoding="utf-8-sig")
                srt_path = sub_tmp
            elif self.input_path and self.input_path.with_suffix(".srt").exists():
                srt_path = self.input_path.with_suffix(".srt")
            else:
                is_clip_scope = hasattr(self, "export_scope_var") and self.export_scope_var.get() in ("selected", "separate")
                if not is_clip_scope and getattr(self, "_allow_interactive_prompts", True):
                    is_ar = self.language_var.get() == "العربية"
                    ask_msg = "خيار دمج الترجمة مفعل ولكن لم يتم استخراج ترجمة لهذا الفيديو بعد.\nهل تريد اختيار ملف ترجمة خارجي (.srt) لدمجه؟" if is_ar else "Subtitle burning is enabled, but no subtitles were generated yet.\nWould you like to select an external (.srt) file?"
                    from ui_dialogs.modern_prompt_dialog import modern_askyesno
                    if modern_askyesno(
                        self,
                        title=self.text("app_title"),
                        message=ask_msg,
                        confirm_text="اختيار ملف ترجمة" if is_ar else "Choose Subtitle",
                        cancel_text="بدون ترجمة" if is_ar else "Skip Subtitles",
                        icon="💬",
                    ):
                        dlg_title = "اختر ملف الترجمة (.srt)" if is_ar else "Select Subtitle file (.srt)"
                        chosen_srt = filedialog.askopenfilename(
                            parent=self,
                            title=dlg_title,
                            filetypes=[("Subtitle files", "*.srt *.vtt *.ass"), ("All files", "*.*")],
                        )
                        if chosen_srt:
                            srt_path = Path(chosen_srt)

            if srt_path and srt_path.is_file() and raw_segments is None and remap_subs_to_nle and has_nle and self.nle_project.has_timeline_cuts_or_clip_fx():
                if srt_path.suffix.lower() == ".srt":
                    try:
                        from video_studio.arabic_support import parse_srt_segments
                        parsed_ext = parse_srt_segments(srt_path.read_text(encoding="utf-8-sig", errors="replace"))
                        if parsed_ext:
                            remapped_ext = self.nle_project.remap_srt_segments_to_timeline(parsed_ext)
                            cache_dir = getattr(convert, "CACHE_DIR", convert.APP_DIR / ".cache")
                            cache_dir.mkdir(parents=True, exist_ok=True)
                            sub_tmp = cache_dir / f"nle_remapped_subs_{int(time.time() * 1000)}.srt"
                            sub_tmp.write_text(convert.generate_srt_content(remapped_ext), encoding="utf-8-sig")
                            srt_path = sub_tmp
                    except Exception:
                        pass

            if srt_path and srt_path.is_file():
                sub_cfg = {
                    "enabled": True,
                    "srt_path": srt_path,
                    "style": getattr(self, "subtitle_style", {}),
                }

        # 5. Color Grading
        color_cfg = None
        raw_c = self.video_branding_config.get("color_config", {})
        global_col_on = isinstance(raw_c, dict) and bool(raw_c.get("enabled", False))
        if global_col_on and not is_color_neutral(raw_c):
            color_cfg = dict(raw_c)
            color_cfg["enabled"] = True

        return {
            "aspect_ratio": aspect_ratio,
            "fit_mode": fit_mode,
            "video_transform": video_transform,
            "color_cfg": color_cfg,
            "logo_cfg": logo_cfg,
            "logo_items": logo_items,
            "title_cfg": title_cfg,
            "media_overlays": media_overlays,
            "sub_cfg": sub_cfg,
        }

    def start_master_export(self):
        if self.worker and self.worker.is_alive():
            return

        # Ensure video playback is stopped / paused first before starting export
        try:
            if hasattr(self, "pause_playback"):
                if (hasattr(self, "_is_playing") and self._is_playing()) or \
                   (hasattr(self, "media_player") and self.media_player and hasattr(self.media_player, "is_playing") and self.media_player.is_playing()) or \
                   getattr(self, "_transport_running", False):
                    self.pause_playback()
        except Exception:
            pass

        if not self.input_path or not self.input_path.is_file() or not convert.has_video_stream(self.input_path):
            messagebox.showwarning(self.text("app_title"), self.text("video_required"))
            return

        # Read Selective Modular Export options
        inc_framing = bool(self.export_opt_framing_var.get()) if hasattr(self, "export_opt_framing_var") else True
        inc_timeline = bool(self.export_opt_timeline_var.get()) if hasattr(self, "export_opt_timeline_var") else True
        inc_overlays = bool(self.export_opt_overlays_var.get()) if hasattr(self, "export_opt_overlays_var") else True
        inc_color = bool(self.trim_color_var.get()) if hasattr(self, "trim_color_var") else False
        inc_silence = bool(self.trim_remove_silence_var.get()) if hasattr(self, "trim_remove_silence_var") else False
        inc_audio = bool(self.export_opt_audio_fx_var.get()) if hasattr(self, "export_opt_audio_fx_var") else True
        inc_burn_subs = bool(self.trim_burn_subs_var.get()) if hasattr(self, "trim_burn_subs_var") else False
        inc_transcript = bool(self.export_opt_transcript_files_var.get()) if hasattr(self, "export_opt_transcript_files_var") else False

        # Check export scope: All Timeline Sequence vs Selected Clip Only vs All Clips Separately
        export_scope = self.export_scope_var.get() if hasattr(self, "export_scope_var") else ""
        if not export_scope:
            is_ar = self.language_var.get() == "العربية"
            messagebox.showwarning(
                self.text("app_title"),
                "يرجى تحديد نوع ونطاق التصدير أولاً (كامل المشروع، المقطع المحدد، أو كل مقطع في ملف منفصل)." if is_ar else "Please select the export scope first (Full Sequence, Selected Clip, or Each Clip Separately)."
            )
            return
        is_clip_only = (export_scope == "selected")
        is_batch_separate = (export_scope == "separate")

        has_nle = hasattr(self, "nle_project") and bool(self.nle_project.clips)
        a1_muted = has_nle and (not self.nle_project.track_enabled.get("A1", True))
        export_audio_items = []

        # Auto-enable overlays and timeline options whenever user work exists on timeline
        if has_nle and (getattr(self.nle_project, "media_items", None) or getattr(self.nle_project, "text_items", None) or getattr(self.nle_project, "logo_items", None)):
            if hasattr(self, "export_opt_overlays_var"):
                self.export_opt_overlays_var.set(True)
            inc_overlays = True

        if has_nle and (len(self.nle_project.clips) > 1 or self.nle_project.has_timeline_cuts_or_clip_fx()):
            if hasattr(self, "export_opt_timeline_var"):
                self.export_opt_timeline_var.set(True)
            inc_timeline = True
        if has_nle and self.nle_project.track_enabled.get("A2", True):
            export_audio_items = [
                copy.deepcopy(it) for it in getattr(self.nle_project, "audio_items", [])
                if it.get("enabled", True) and not it.get("muted", False)
            ]

        if is_batch_separate:
            if not has_nle or not self.nle_project.clips:
                is_ar = self.language_var.get() == "العربية"
                messagebox.showwarning(self.text("app_title"), "لا توجد مقاطع على التايم لاين لتصديرها." if is_ar else "No clips on timeline to export.")
                return

        selected_clip = None
        selected_clip_idx = None
        if has_nle and not is_batch_separate:
            sel_ref = getattr(self, "player_canvas_selected", None)
            if isinstance(sel_ref, tuple) and sel_ref[0] in ("clip", "V1_clip", "A1_clip"):
                c_idx = sel_ref[1]
                if 0 <= c_idx < len(self.nle_project.clips):
                    selected_clip = self.nle_project.clips[c_idx]
                    selected_clip_idx = c_idx
            elif hasattr(self, "davinci_timeline") and self.davinci_timeline.selected_ref and self.davinci_timeline.selected_ref[0] in ("clip", "V1_clip", "A1_clip"):
                c_idx = self.davinci_timeline.selected_ref[1]
                if 0 <= c_idx < len(self.nle_project.clips):
                    selected_clip = self.nle_project.clips[c_idx]
                    selected_clip_idx = c_idx

        if is_clip_only and selected_clip is None and has_nle:
            selected_clip = self.nle_project.clips[0]
            selected_clip_idx = 0

        # Determine time range and clips
        if is_batch_separate:
            self.nle_project.recompute_timeline()
            sel_pairs, sel_err = self._resolve_selected_export_clips()
            if sel_err or not sel_pairs:
                messagebox.showwarning(self.text("app_title"), sel_err or ("لم يتم تحديد أي مقاطع." if self.language_var.get() == "العربية" else "No clips selected."))
                return
            nle_clips = []
            for orig_idx, cl in sel_pairs:
                cl_copy = copy.deepcopy(cl)
                cl_copy["_orig_clip_idx"] = orig_idx
                nle_clips.append(cl_copy)
            use_nle_clips = True
            scope_tag = "batch_clips"
            start_seconds = 0.0
            dur_seconds = None
        elif is_clip_only and selected_clip is not None:
            if selected_clip.get("sub_clips"):
                sub_clips_copy = copy.deepcopy(selected_clip["sub_clips"])
                tl_cur = 0.0
                for sc in sub_clips_copy:
                    sc_spd = max(0.25, float(sc.get("speed", 1.0) or 1.0))
                    sc_dur = float(sc.get("tl_dur", (float(sc["src_end"]) - float(sc["src_start"])) / sc_spd))
                    sc["tl_start"] = tl_cur
                    sc["tl_dur"] = sc_dur
                    sc["tl_end"] = tl_cur + sc_dur
                    tl_cur += sc_dur
                self._propagate_parent_transform_to_subclips(selected_clip, sub_clips_copy)
                start_seconds = float(sub_clips_copy[0]["src_start"])
                dur_seconds = max(0.1, tl_cur)
                use_nle_clips = True
                nle_clips = sub_clips_copy
                scope_tag = f"clip{selected_clip_idx + 1}"
            else:
                c_s0 = float(selected_clip.get("src_start", 0.0))
                c_s1 = float(selected_clip.get("src_end", 0.0))
                c_spd = max(0.25, float(selected_clip.get("speed", 1.0) or 1.0))
                start_seconds = c_s0
                dur_seconds = max(0.1, (c_s1 - c_s0) / c_spd)
                use_nle_clips = True
                sel_copy = copy.deepcopy(selected_clip)
                sel_copy["tl_start"] = 0.0
                sel_copy["tl_dur"] = dur_seconds
                sel_copy["tl_end"] = dur_seconds
                nle_clips = [sel_copy]
                scope_tag = f"clip{selected_clip_idx + 1}"
        else:
            scope_tag = ""
            start_seconds = 0.0
            dur_seconds = None
            s_raw = self.trim_start_var.get().strip()
            e_raw = self.trim_end_var.get().strip()
            try:
                s_val = convert.parse_time_seconds(s_raw)
                e_val = convert.parse_time_seconds(e_raw)
                if e_val > s_val and (s_val > 0 or (self.media_duration and e_val < self.media_duration - 1)):
                    start_seconds = s_val
                    dur_seconds = e_val - s_val
            except Exception:
                start_seconds = 0.0
                dur_seconds = None

            has_clip_edits = has_nle and (self.nle_project.has_timeline_cuts_or_clip_fx() or len(self.nle_project.clips) > 1 or a1_muted or bool(export_audio_items))
            if inc_timeline and has_clip_edits:
                use_nle_clips = True
                start_seconds = 0.0
                dur_seconds = None
            else:
                has_manual_trim = (start_seconds > 0) or (dur_seconds is not None)
                use_nle_clips = inc_timeline and (not has_manual_trim) and has_nle and (self.nle_project.has_timeline_cuts_or_clip_fx() or a1_muted or bool(export_audio_items))
            nle_clips = None
            if use_nle_clips:
                self.nle_project.recompute_timeline()
                flat = []
                for cl in self.nle_project.clips:
                    if cl.get("sub_clips"):
                        tl_cur = float(cl.get("tl_start", 0.0))
                        cl_subs = []
                        for sc in cl["sub_clips"]:
                            sc_copy = copy.deepcopy(sc)
                            sc_spd = max(0.25, float(sc_copy.get("speed", 1.0) or 1.0))
                            sc_dur = float(sc_copy.get("tl_dur", (float(sc_copy["src_end"]) - float(sc_copy["src_start"])) / sc_spd))
                            sc_copy["tl_start"] = tl_cur
                            sc_copy["tl_dur"] = sc_dur
                            sc_copy["tl_end"] = tl_cur + sc_dur
                            tl_cur += sc_dur
                            if a1_muted:
                                sc_copy["muted"] = True
                            cl_subs.append(sc_copy)
                        self._propagate_parent_transform_to_subclips(cl, cl_subs, parent_tl_base=float(cl.get("tl_start", 0.0)))
                        flat.extend(cl_subs)
                    else:
                        cl_copy = copy.deepcopy(cl)
                        if a1_muted:
                            cl_copy["muted"] = True
                        flat.append(cl_copy)
                nle_clips = flat

        try:
            configs = self._build_branding_configs(remap_subs_to_nle=use_nle_clips)
        except Exception as exc:
            messagebox.showerror(self.text("app_title"), f"Error preparing branding: {exc}")
            return
        if configs is None:
            return

        # Modular Framing & Video Transform
        if inc_framing:
            aspect_ratio = configs["aspect_ratio"]
            fit_mode = configs["fit_mode"]
            video_transform = configs["video_transform"]
        else:
            aspect_ratio = "original"
            fit_mode = "fit"
            video_transform = {"zoom": 1.0, "pan_x": 0.0, "pan_y": 0.0, "rotation": 0.0, "flip_h": False, "flip_v": False}

        if is_clip_only and selected_clip is not None:
            video_transform = self._resolve_clip_local_video_transform(
                selected_clip,
                video_transform,
                clip_tl_start=float(selected_clip.get("tl_start", 0.0)),
                clip_dur=float(dur_seconds or 0.1),
            )

        # Modular Overlays
        if inc_overlays:
            logo_cfg = configs["logo_cfg"]
            logo_items = configs["logo_items"]
            title_cfg = configs["title_cfg"]
            media_overlays = configs["media_overlays"]
        else:
            logo_cfg = None
            logo_items = None
            title_cfg = None
            media_overlays = None

        if is_clip_only and selected_clip is not None:
            c_tl_start = float(selected_clip.get("tl_start", 0.0))
            c_tl_end = float(selected_clip.get("tl_end", c_tl_start + dur_seconds))

            def _filter_and_shift(items_list):
                if not items_list:
                    return None
                shifted = []
                for it in items_list:
                    if not it.get("enabled", True):
                        continue
                    if it.get("full_duration", False):
                        shifted.append(copy.deepcopy(it))
                        continue
                    s = float(it.get("start_sec", 0.0) or 0.0)
                    e = float(it.get("end_sec", 0.0) or (s + 5.0))
                    if e > c_tl_start and s < c_tl_end:
                        new_it = copy.deepcopy(it)
                        new_it["start_sec"] = max(0.0, s - c_tl_start)
                        new_it["end_sec"] = min(dur_seconds, e - c_tl_start)
                        shifted.append(new_it)
                return shifted if shifted else None

            if media_overlays:
                media_overlays = _filter_and_shift(media_overlays)
            if logo_items:
                logo_items = _filter_and_shift(logo_items)
            if title_cfg and "text_items" in title_cfg and isinstance(title_cfg["text_items"], list):
                shifted_texts = _filter_and_shift(title_cfg["text_items"])
                if shifted_texts:
                    title_cfg = {"enabled": True, "text_items": shifted_texts}
                else:
                    title_cfg = None
        elif (start_seconds > 0) and not use_nle_clips:
            # Single manual trim with -ss start_seconds
            t_shift = float(start_seconds)
            max_d = float(dur_seconds) if dur_seconds is not None else 999999.0
            def _shift_manual(items_list):
                if not items_list:
                    return None
                shifted = []
                for it in items_list:
                    if not it.get("enabled", True):
                        continue
                    if it.get("full_duration", False):
                        shifted.append(copy.deepcopy(it))
                        continue
                    s = float(it.get("start_sec", 0.0) or 0.0)
                    e = float(it.get("end_sec", 0.0) or (s + 5.0))
                    if e > t_shift and s < (t_shift + max_d):
                        new_it = copy.deepcopy(it)
                        new_it["start_sec"] = max(0.0, s - t_shift)
                        new_it["end_sec"] = min(max_d, e - t_shift)
                        shifted.append(new_it)
                return shifted if shifted else None

            if media_overlays:
                media_overlays = _shift_manual(media_overlays)
            if logo_items:
                logo_items = _shift_manual(logo_items)
            if title_cfg and "text_items" in title_cfg and isinstance(title_cfg["text_items"], list):
                shifted_texts = _shift_manual(title_cfg["text_items"])
                if shifted_texts:
                    title_cfg = {"enabled": True, "text_items": shifted_texts}
                else:
                    title_cfg = None

        color_cfg = configs["color_cfg"]
        if is_clip_only and selected_clip and selected_clip.get("custom_color"):
            sc_col = selected_clip.get("color_config")
            if isinstance(sc_col, dict) and sc_col.get("enabled", True) and not is_color_neutral(sc_col):
                color_cfg = dict(sc_col)
                color_cfg["enabled"] = True
            else:
                color_cfg = None
        silence_cfg = self._build_silence_config() if inc_silence else None

        if inc_audio:
            enhancement = self.selected_enhancement()
            boost_gain = self.boost_gain_var.get() if hasattr(self, "boost_gain_var") else 0
            audio_fx_filter = convert.ffmpeg_audio_filter_str(enhancement)
            if boost_gain != 0:
                gain_str = f"volume={boost_gain}dB"
                audio_fx_filter = f"{audio_fx_filter},{gain_str}" if audio_fx_filter else gain_str
        else:
            audio_fx_filter = None

        sub_cfg = configs["sub_cfg"] if inc_burn_subs else None
        if is_clip_only and selected_clip is not None and inc_burn_subs and sub_cfg and sub_cfg.get("srt_path"):
            try:
                from video_studio.arabic_support import parse_srt_segments
                s_orig = Path(sub_cfg["srt_path"])
                if s_orig.is_file():
                    parsed = parse_srt_segments(s_orig.read_text(encoding="utf-8-sig", errors="replace"))
                    if parsed:
                        c_s0 = float(selected_clip.get("src_start", 0.0))
                        c_s1 = float(selected_clip.get("src_end", 0.0))
                        c_spd = max(0.25, float(selected_clip.get("speed", 1.0) or 1.0))
                        clip_subs = []
                        for seg in parsed:
                            ss = float(seg.get("start", 0.0))
                            se = float(seg.get("end", 0.0))
                            ov_s = max(c_s0, ss)
                            ov_e = min(c_s1, se)
                            if ov_e - ov_s >= 0.12:
                                clip_subs.append({
                                    "start": round((ov_s - c_s0) / c_spd, 3),
                                    "end": round((ov_e - c_s0) / c_spd, 3),
                                    "text": seg.get("text", ""),
                                })
                        if clip_subs:
                            cache_dir = getattr(convert, "CACHE_DIR", convert.APP_DIR / ".cache")
                            cache_dir.mkdir(parents=True, exist_ok=True)
                            sub_clip_tmp = cache_dir / f"clip_subs_{int(time.time() * 1000)}.srt"
                            sub_clip_tmp.write_text(convert.generate_srt_content(clip_subs), encoding="utf-8-sig")
                            sub_cfg = dict(sub_cfg)
                            sub_cfg["srt_path"] = sub_clip_tmp
                        else:
                            sub_cfg = None
            except Exception:
                pass

        fmt_key = getattr(self, "export_format_key", "same")
        chosen_enc = getattr(self, "export_encoder_key", "auto")
        if fmt_key == "same":
            target_ext = self.input_path.suffix.lower()
            if target_ext not in {".mp4", ".mkv", ".mov", ".webm", ".avi", ".mp3", ".m4a", ".wav"}:
                target_ext = ".mp4"
            video_codec = chosen_enc
        elif fmt_key == ".mp4_hevc":
            target_ext = ".mp4"
            video_codec = "libx265" if chosen_enc in ("auto", "default", None) else chosen_enc
        else:
            target_ext = fmt_key.lower()
            video_codec = chosen_enc

        size_key = getattr(self, "export_size_key", "Match Source")
        quality = size_key

        is_ar = self.language_var.get() == "العربية"
        self._clear_log()
        self._begin_operation("master_export", self.btn_master_export)
        self._append_log("[Master Export] " + self.text("master_export_desc") + "\n")

        active_tags = []
        if inc_framing and aspect_ratio != "original":
            active_tags.append(f"كادر {aspect_ratio}" if is_ar else f"Framing {aspect_ratio}")
        if inc_timeline and nle_clips:
            active_tags.append(f"تايم لاين ({len(nle_clips)} مقطع)" if is_ar else f"Timeline ({len(nle_clips)} clips)")
        if inc_color and color_cfg:
            active_tags.append("تعديل ألوان" if is_ar else "Color Grading")
        if inc_silence and silence_cfg:
            active_tags.append("قص السكتات" if is_ar else "Silence Removal")
        if inc_overlays and (logo_cfg or logo_items or title_cfg or media_overlays):
            active_tags.append("لوجو وعناصر" if is_ar else "Overlays & Logos")
        if inc_audio and audio_fx_filter:
            active_tags.append("تحسين الصوت" if is_ar else "Audio FX")
        if inc_burn_subs:
            active_tags.append("دمج ترجمة" if is_ar else "Burn Subs")
        if inc_transcript:
            active_tags.append("تفريغ نصي AI" if is_ar else "AI Transcript")

        tags_msg = " + ".join(active_tags) if active_tags else ("تصدير قياسي" if is_ar else "Standard Export")
        codec_tag = " (H.265 / HEVC)" if video_codec == "libx265" else ""
        self._append_log(f"[Mod Export] {'التعديلات النشطة' if is_ar else 'Active Edits'}: {tags_msg}\n")
        self._append_log(f"[Target] {'الصيغة' if is_ar else 'Format'}: {target_ext}{codec_tag} | {'الضغط/الجودة' if is_ar else 'Compression/Quality'}: {quality}\n")

        self.status_var.set(self.text("master_export_btn"))
        self._set_busy(True)
        if hasattr(self, "_set_export_lock"):
            self._set_export_lock(True)
        self.progress.configure(mode="determinate", maximum=100, value=0)
        self.progress_var.set(self.text("progress_detail", current=0, total=1, file_percent=0, overall_percent=0, remaining_percent=100, elapsed="00:00", eta=self.text("estimating")))

        # Resolve custom export name on the main thread safely
        custom_export_name = ""
        if hasattr(self, "entry_export_custom_name") and hasattr(self.entry_export_custom_name, "get"):
            custom_export_name = self.entry_export_custom_name.get().strip()
        if not custom_export_name and hasattr(self, "export_custom_name_var"):
            custom_export_name = self.export_custom_name_var.get().strip()

        if not custom_export_name:
            if is_clip_only and selected_clip:
                sel_c_idx = 0
                if has_nle:
                    for _ci, _cc in enumerate(self.nle_project.clips):
                        if _cc is selected_clip or _cc.get("id") == selected_clip.get("id"):
                            sel_c_idx = _ci
                            break
                custom_export_name = self._get_clip_custom_name(selected_clip) or self._get_clip_text_export_name(selected_clip, sel_c_idx)
            elif (not is_batch_separate) and has_nle and len(self.nle_project.clips) == 1:
                custom_export_name = self._get_clip_custom_name(self.nle_project.clips[0]) or self._get_clip_text_export_name(self.nle_project.clips[0], 0)

        custom_export_name = re.sub(r'[\\/*?:"<>|]', '_', custom_export_name).strip()
        render_tl_base = float(selected_clip.get("tl_start", 0.0)) if (is_clip_only and selected_clip) else float(start_seconds or 0.0)

        self.worker = threading.Thread(
            target=self._run_master_export,
            args=(
                start_seconds,
                dur_seconds,
                quality,
                target_ext,
                audio_fx_filter,
                aspect_ratio,
                fit_mode,
                color_cfg,
                logo_cfg,
                title_cfg,
                sub_cfg,
                silence_cfg,
                video_transform,
                media_overlays,
                logo_items,
                nle_clips,
                inc_transcript,
                inc_burn_subs,
                video_codec,
                scope_tag,
                is_ar,
                is_batch_separate,
                export_audio_items,
                a1_muted,
                custom_export_name,
                render_tl_base,
            ),
            daemon=True,
        )
        self.worker.start()

    def _run_master_export(
        self,
        start_seconds,
        dur_seconds,
        quality,
        target_ext,
        audio_fx_filter,
        aspect_ratio,
        fit_mode,
        color_cfg,
        logo_cfg,
        title_cfg,
        sub_cfg,
        silence_cfg=None,
        video_transform=None,
        media_overlays=None,
        logo_items=None,
        nle_clips=None,
        inc_transcript=False,
        inc_burn_subs=False,
        video_codec="auto",
        scope_tag="",
        is_ar=True,
        is_batch_separate=False,
        export_audio_items=None,
        a1_muted=False,
        custom_export_name="",
        render_tl_base=None,
    ):
        export_audio_items = export_audio_items or []
        a1_muted = bool(a1_muted)
        old_stdout = sys.stdout
        old_stderr = sys.stderr
        from gui import QueueWriter
        writer = QueueWriter(self.messages)
        sys.stdout = writer
        sys.stderr = writer

        out_dir = self.output_dir or self.input_path.parent / "output"
        out_dir.mkdir(parents=True, exist_ok=True)
        stem = self.input_path.stem

        # 1. AI Audio Transcription (Faster-Whisper) only if requested
        active_sub_cfg = copy.deepcopy(sub_cfg) if sub_cfg else None
        existing_srt = None
        if active_sub_cfg and active_sub_cfg.get("srt_path"):
            p = Path(active_sub_cfg["srt_path"])
            if p.is_file():
                existing_srt = p
        if not existing_srt and self.input_path and self.input_path.with_suffix(".srt").is_file():
            existing_srt = self.input_path.with_suffix(".srt")

        if inc_transcript:
            if convert.whisper_available():
                self.messages.put("[AI Whisper] " + ("جاري استخراج التفريغ الصوتي بالذكاء الاصطناعي..." if is_ar else "Generating AI Speech-to-Text Transcription...") + "\n")
                try:
                    def _wh_prog(pct, cur_txt, *extra):
                        if self._progress_request:
                            self._progress_request(0, 1, self.input_path, min(95, int(pct * 0.4)))

                    trans_res = convert.transcribe_media(
                        source_path=self.input_path,
                        output_dir=out_dir,
                        model_size="small",
                        export_srt=True,
                        export_txt=True,
                        cancel_callback=self._operation_canceled,
                        progress_callback=_wh_prog,
                    )
                    if trans_res and trans_res.get("srt_path"):
                        existing_srt = Path(trans_res["srt_path"])
                        if inc_transcript and trans_res.get("txt_path"):
                            self.messages.put(f"[Transcript] Saved: {Path(trans_res['txt_path']).name}\n")
                except convert.CancelledError:
                    raise
                except Exception as w_exc:
                    self.messages.put(f"[Whisper Warning] Transcription error: {w_exc}\n")
            else:
                self.messages.put("[Whisper] faster-whisper not installed; run: py -3.12 -m pip install faster-whisper\n")

        if inc_burn_subs and existing_srt:
            if not active_sub_cfg:
                active_sub_cfg = {"enabled": True, "style": "Default"}
            active_sub_cfg["srt_path"] = str(existing_srt)

        # Batch Export: Export each timeline clip as an individual separate file
        if is_batch_separate and nle_clips:
            total_clips = len(nle_clips)
            exported_results = []
            self.messages.put(f"\n[Batch Export] " + (f"بدء تصدير {total_clips} مقاطع كملفات منفصلة..." if is_ar else f"Starting batch export of {total_clips} separate clips...") + "\n")

            def _filter_and_shift_clip(items_list, clip_start, clip_end, clip_dur):
                if not items_list:
                    return None
                shifted = []
                for it in items_list:
                    if not it.get("enabled", True):
                        continue
                    if it.get("full_duration", False):
                        shifted.append(copy.deepcopy(it))
                        continue
                    s = float(it.get("start_sec", 0.0) or 0.0)
                    e = float(it.get("end_sec", 0.0) or (s + 5.0))
                    if e > clip_start and s < clip_end:
                        new_it = copy.deepcopy(it)
                        new_it["start_sec"] = max(0.0, s - clip_start)
                        new_it["end_sec"] = min(clip_dur, e - clip_start)
                        shifted.append(new_it)
                return shifted if shifted else None

            try:
                for c_i, c_clip in enumerate(nle_clips):
                    if self._operation_canceled() or (hasattr(self, "cancel_event") and self.cancel_event.is_set()):
                        self.messages.put("\n[Batch Export] " + ("تم إلغاء التصدير." if is_ar else "Batch export canceled.") + "\n")
                        self.messages.put("\n__CANCELED__")
                        return

                    orig_i = int(c_clip.get("_orig_clip_idx", c_i))
                    c_title_clean = self._get_clip_custom_name(c_clip)
                    custom_base = str(custom_export_name or "").strip()
                    if not custom_base and hasattr(self, "export_custom_name_var"):
                        custom_base = self.export_custom_name_var.get().strip()
                    custom_base = re.sub(r'[\\/*?:"<>|]', '_', custom_base).strip()
                    c_text_name = self._get_clip_text_export_name(c_clip, orig_i) if (not c_title_clean and not custom_base) else ""

                    if c_clip.get("sub_clips"):
                        sub_clips_copy = copy.deepcopy(c_clip["sub_clips"])
                        tl_cur = 0.0
                        for sc in sub_clips_copy:
                            sc_spd = max(0.25, float(sc.get("speed", 1.0) or 1.0))
                            sc_dur = float(sc.get("tl_dur", (float(sc["src_end"]) - float(sc["src_start"])) / sc_spd))
                            sc["tl_start"] = tl_cur
                            sc["tl_dur"] = sc_dur
                            sc["tl_end"] = tl_cur + sc_dur
                            tl_cur += sc_dur
                        self._propagate_parent_transform_to_subclips(c_clip, sub_clips_copy)
                        c_dur = max(0.1, tl_cur)
                        c_s0 = float(sub_clips_copy[0]["src_start"])
                        c_s1 = float(sub_clips_copy[-1]["src_end"])
                        pass_nle_clips = sub_clips_copy
                        if c_title_clean:
                            c_name = f"{c_title_clean}{target_ext}"
                        elif c_text_name:
                            c_name = f"{c_text_name}{target_ext}"
                        elif custom_base:
                            c_name = f"{custom_base}_{orig_i+1:02d}_merged_{len(sub_clips_copy)}parts{target_ext}"
                        else:
                            c_name = f"{stem}_clip{orig_i+1:02d}_merged_{len(sub_clips_copy)}parts{target_ext}"
                    else:
                        c_s0 = float(c_clip.get("src_start", 0.0))
                        c_s1 = float(c_clip.get("src_end", 0.0))
                        c_spd = max(0.25, float(c_clip.get("speed", 1.0) or 1.0))
                        c_dur = max(0.1, (c_s1 - c_s0) / c_spd)

                        sel_copy = copy.deepcopy(c_clip)
                        sel_copy["tl_start"] = 0.0
                        sel_copy["tl_dur"] = c_dur
                        sel_copy["tl_end"] = c_dur
                        pass_nle_clips = [sel_copy]

                        if c_title_clean:
                            c_name = f"{c_title_clean}{target_ext}"
                        elif c_text_name:
                            c_name = f"{c_text_name}{target_ext}"
                        elif custom_base:
                            c_name = f"{custom_base}_مقطع_{orig_i+1:02d}{target_ext}" if is_ar else f"{custom_base}_clip_{orig_i+1:02d}{target_ext}"
                        else:
                            c_name = f"{stem}_clip{orig_i+1:02d}_{convert.format_time_label(c_s0)}_to_{convert.format_time_label(c_s1)}{target_ext}"

                    c_tl_start = float(c_clip.get("tl_start", 0.0))
                    c_tl_end = float(c_clip.get("tl_end", c_tl_start + c_dur))
                    clip_video_transform = self._resolve_clip_local_video_transform(
                        c_clip,
                        video_transform,
                        clip_tl_start=c_tl_start,
                        clip_dur=c_dur,
                    )

                    clip_media_ov = _filter_and_shift_clip(media_overlays, c_tl_start, c_tl_end, c_dur)
                    clip_logo_it = _filter_and_shift_clip(logo_items, c_tl_start, c_tl_end, c_dur)
                    clip_title_cfg = None
                    if title_cfg and "text_items" in title_cfg and isinstance(title_cfg["text_items"], list):
                        sh_txt = _filter_and_shift_clip(title_cfg["text_items"], c_tl_start, c_tl_end, c_dur)
                        if sh_txt:
                            clip_title_cfg = {"enabled": True, "text_items": sh_txt}
                    elif title_cfg:
                        clip_title_cfg = title_cfg

                    clip_sub_cfg = None
                    if inc_burn_subs and active_sub_cfg and active_sub_cfg.get("srt_path"):
                        try:
                            from video_studio.arabic_support import parse_srt_segments
                            s_orig = Path(active_sub_cfg["srt_path"])
                            if s_orig.is_file():
                                parsed = parse_srt_segments(s_orig.read_text(encoding="utf-8-sig", errors="replace"))
                                if parsed:
                                    clip_subs = []
                                    for seg in parsed:
                                        ss = float(seg.get("start", 0.0))
                                        se = float(seg.get("end", 0.0))
                                        ov_s = max(c_s0, ss)
                                        ov_e = min(c_s1, se)
                                        if ov_e - ov_s >= 0.12:
                                            clip_subs.append({
                                                "start": round((ov_s - c_s0) / c_spd, 3),
                                                "end": round((ov_e - c_s0) / c_spd, 3),
                                                "text": seg.get("text", ""),
                                            })
                                    if clip_subs:
                                        cache_dir = getattr(convert, "CACHE_DIR", convert.APP_DIR / ".cache")
                                        cache_dir.mkdir(parents=True, exist_ok=True)
                                        c_srt = cache_dir / f"clip_{c_i+1}_subs_{int(time.time() * 1000)}.srt"
                                        c_srt.write_text(convert.generate_srt_content(clip_subs), encoding="utf-8-sig")
                                        clip_sub_cfg = copy.deepcopy(active_sub_cfg)
                                        clip_sub_cfg["srt_path"] = str(c_srt)
                        except Exception:
                            pass

                    c_out_path = convert.unique_output_path(out_dir / c_name)

                    self.messages.put(f"\n[Clip {c_i+1}/{total_clips}] " + (f"جاري تصدير المقطع #{c_i+1} ({c_dur:.1f} ثانية)..." if is_ar else f"Exporting clip #{c_i+1} ({c_dur:.1f}s)...") + "\n")

                    _last_batch_sync = [0.0]
                    _smoothed_b_rem = [None]
                    self._master_export_rendering = True

                    def _c_prog(pct, cur_s, tot_s, ci=c_i):
                        now_wall = time.monotonic()
                        cur_v = max(0.0, float(cur_s or 0.0))
                        tot_v = max(0.1, float(tot_s or 1.0))
                        clip_p = max(0, min(100, int((cur_v / tot_v) * 100))) if tot_v > 0 else int(pct)

                        base_p = (ci / float(total_clips)) * 100.0
                        chunk_p = (1.0 / float(total_clips)) * clip_p
                        eff_pct = min(99, int(base_p + chunk_p))

                        target_tl_sec = float(c_tl_start) + float(cur_s or 0.0)
                        try:
                            self.after(0, lambda s=target_tl_sec: self._sync_render_playhead_safe(s))
                        except Exception:
                            pass

                        if now_wall - _last_batch_sync[0] >= 0.25:
                            _last_batch_sync[0] = now_wall
                            elapsed_s = max(0.1, now_wall - getattr(self, "run_started_at", now_wall))
                            raw_rem = None
                            if eff_pct > 0 and elapsed_s >= 0.8:
                                raw_rem = max(0.0, (100.0 - eff_pct) * (elapsed_s / float(eff_pct)))
                            elif cur_v > 0.05 and elapsed_s >= 0.8:
                                clip_spd = cur_v / elapsed_s
                                if clip_spd > 0.001:
                                    clip_rem = max(0.0, (tot_v - cur_v) / clip_spd)
                                    clips_left = max(0, total_clips - (ci + 1))
                                    raw_rem = clip_rem + clips_left * (tot_v / clip_spd)

                            if raw_rem is not None:
                                if _smoothed_b_rem[0] is not None and abs(_smoothed_b_rem[0] - raw_rem) < 300:
                                    _smoothed_b_rem[0] = 0.85 * _smoothed_b_rem[0] + 0.15 * raw_rem
                                else:
                                    _smoothed_b_rem[0] = raw_rem
                                eta_text = self._format_seconds(_smoothed_b_rem[0])
                            else:
                                eta_text = self.text("estimating")

                            el_text = self._format_seconds(elapsed_s)

                            def _sync_b_ui(p=eff_pct, cp=clip_p, cur_idx=ci+1, el=el_text, et=eta_text):
                                try:
                                    self.progress.configure(value=p)
                                    self.progress_var.set(
                                        self.text("progress_detail_multi", current=cur_idx, total=total_clips, file_percent=cp, overall_percent=p, remaining_percent=100-p, elapsed=el, eta=et)
                                    )
                                    if hasattr(self, "master_export_summary_var"):
                                        s_msg = f"⏳ مقطع {cur_idx} من {total_clips} ({cp}%) | الإجمالي: {p}% | المنقضي: {el} | المتبقي: {et}" if is_ar else f"⏳ Clip {cur_idx}/{total_clips} ({cp}%) | Total: {p}% | Elapsed: {el} | Remaining: {et}"
                                        self.master_export_summary_var.set(s_msg)
                                    if hasattr(self, "btn_master_export") and self.btn_master_export:
                                        b_msg = f"🛑 إلغاء ({cur_idx}/{total_clips} - {p}%)" if is_ar else f"🛑 Cancel ({cur_idx}/{total_clips} - {p}%)"
                                        self.btn_master_export.configure(text=b_msg)
                                except Exception:
                                    pass

                            self.after(0, _sync_b_ui)

                    c_res = convert.export_styled_video(
                        video_path=self.input_path,
                        output_path=c_out_path,
                        start_seconds=c_s0,
                        duration_seconds=c_dur,
                        aspect_ratio=aspect_ratio,
                        fit_mode=fit_mode,
                        video_transform=clip_video_transform,
                        color_config=color_cfg,
                        transitions_config=None,
                        logo_config=logo_cfg,
                        logo_items=clip_logo_it,
                        title_config=clip_title_cfg,
                        media_overlays=clip_media_ov,
                        subtitle_config=clip_sub_cfg,
                        silence_config=silence_cfg,
                        nle_clips=pass_nle_clips,
                        audio_items=export_audio_items,
                        a1_muted=a1_muted,
                        audio_enhancement_filter=audio_fx_filter,
                        video_quality=quality,
                        video_codec=video_codec,
                        ffmpeg_exe=str(convert.ffmpeg_executable()),
                        cancel_callback=self._operation_canceled,
                        progress_callback=_c_prog,
                        is_ar=is_ar,
                    )
                    if c_res:
                        exported_results.append(c_res)
                        self.messages.put(f"[Clip {c_i+1}/{total_clips}] Saved: {Path(c_res).name}\n")

                if exported_results:
                    self.output_dir = out_dir
                    self._last_exported_file = Path(exported_results[0])
                    self._last_exported_dir = out_dir
                    self._last_batch_count = len(exported_results)
                    self.messages.put(f"\n[Batch Export] " + (f"تم تصدير {len(exported_results)} مقاطع بنجاح في: {out_dir}" if is_ar else f"Successfully exported {len(exported_results)} clips to: {out_dir}") + "\n")
                    self.messages.put("\n__DONE__")
                elif self._operation_canceled() or (hasattr(self, "cancel_event") and self.cancel_event.is_set()):
                    self.messages.put("\n[Batch Export] " + ("تم إلغاء التصدير." if is_ar else "Batch export canceled.") + "\n")
                    self.messages.put("\n__CANCELED__")
                else:
                    self.messages.put("\n__FAILED__")
            except convert.CancelledError:
                self.messages.put("\n[Batch Export] " + ("تم إلغاء التصدير." if is_ar else "Batch export canceled.") + "\n")
                self.messages.put("\n__CANCELED__")
            except Exception as exc:
                is_canceled = (
                    self._operation_canceled()
                    or (hasattr(self, "cancel_event") and self.cancel_event.is_set())
                    or "cancel" in type(exc).__name__.lower()
                    or "cancel" in str(exc).lower()
                    or "stopped" in str(exc).lower()
                )
                if is_canceled:
                    self.messages.put("\n[Batch Export] " + ("تم إلغاء التصدير." if is_ar else "Batch export canceled.") + "\n")
                    self.messages.put("\n__CANCELED__")
                else:
                    self.last_error_message = str(exc)
                    self.messages.put(f"\n[Batch Export] Error: {exc}\n")
                    self.messages.put("\n__FAILED__")
            finally:
                self._master_export_rendering = False
            return

        # 2. Output file naming
        c_val = str(custom_export_name or "").strip()
        if not c_val:
            custom_name = getattr(self, "export_custom_name_var", None)
            c_val = custom_name.get().strip() if custom_name else ""
        c_val = re.sub(r'[\\/*?:"<>|]', '_', c_val).strip()

        trans_cfg = self.video_branding_config.get("transitions_config") if getattr(self, "video_branding_config", None) else None

        if c_val:
            name = f"{c_val}{target_ext}"
        else:
            mod_tags = []
            if scope_tag:
                mod_tags.append(scope_tag)
            if aspect_ratio != "original":
                mod_tags.append(aspect_ratio.replace(":", "x"))
            if (not scope_tag) and nle_clips and len(nle_clips) > 1:
                mod_tags.append(f"{len(nle_clips)}clips")
            if silence_cfg and silence_cfg.get("enabled"):
                mod_tags.append("silence_cut")
            if trans_cfg and trans_cfg.get("enabled"):
                mod_tags.append("transitions")
            if color_cfg and not is_color_neutral(color_cfg):
                mod_tags.append("color")
            if media_overlays or logo_cfg or logo_items or title_cfg:
                mod_tags.append("styled")
            if active_sub_cfg and active_sub_cfg.get("enabled"):
                mod_tags.append("subs")
            if inc_transcript:
                mod_tags.append("transcript")
            if video_codec == "libx265":
                mod_tags.append("hevc")
            if quality in ("Smart Compress", "smart_compress"):
                mod_tags.append("compressed")
            elif quality in ("High Compress", "high_compress"):
                mod_tags.append("mini")

            tag_str = "_" + "_".join(mod_tags) if mod_tags else "_export"
            if dur_seconds is not None:
                tag_str += f"_{convert.format_time_label(start_seconds)}_to_{convert.format_time_label(start_seconds + dur_seconds)}"

            name = f"{stem}{tag_str}{target_ext}"

        # Guard against Windows MAX_PATH (260 chars) [WinError 206]
        _max_name_len = max(20, 235 - len(str(out_dir)) - 1)
        if len(name) > _max_name_len:
            _p_tmp = Path(name)
            _keep = max(8, _max_name_len - len(_p_tmp.suffix))
            name = f"{_p_tmp.stem[:_keep].rstrip(' ._')}{_p_tmp.suffix}"

        output_path = convert.unique_output_path(out_dir / name)

        try:
            _last_render_playhead_sync = [0.0]
            _last_ui_sync = [0.0]
            _smoothed_export_rem = [None]
            if render_tl_base is not None:
                _render_tl_base = float(render_tl_base)
            else:
                _render_tl_base = float(start_seconds or 0.0)
            self._master_export_rendering = True

            def _prog(pct, cur_s, tot_s):
                now_wall = time.monotonic()
                cur_v = max(0.0, float(cur_s or 0.0))
                tot_v = max(0.1, float(tot_s or 1.0))
                calc_pct = max(0, min(100, int((cur_v / tot_v) * 100))) if tot_v > 0 else int(pct)
                eff_pct = max(int(pct), calc_pct)

                base_off = 20 if (inc_transcript or inc_burn_subs) else 0
                if base_off > 0:
                    eff_pct = base_off + int(eff_pct * ((100 - base_off) / 100.0))

                # Zero-lag live timeline playhead visual follower during export
                if now_wall - _last_render_playhead_sync[0] >= 0.12:  # max ~8 updates/sec
                    _last_render_playhead_sync[0] = now_wall
                    target_tl_sec = _render_tl_base + float(cur_s or 0.0)
                    try:
                        self.after(0, lambda s=target_tl_sec: self._sync_render_playhead_safe(s))
                    except Exception:
                        pass

                if now_wall - _last_ui_sync[0] >= 0.25:
                    _last_ui_sync[0] = now_wall
                    elapsed_s = max(0.1, now_wall - getattr(self, "run_started_at", now_wall))
                    raw_rem = None
                    if cur_v > 0.05 and elapsed_s >= 0.8:
                        speed = cur_v / elapsed_s
                        if speed > 0.001 and tot_v > cur_v:
                            raw_rem = (tot_v - cur_v) / speed
                    if raw_rem is None and eff_pct > 0 and elapsed_s >= 0.8:
                        raw_rem = max(0.0, (100.0 - eff_pct) * (elapsed_s / float(eff_pct)))

                    if raw_rem is not None:
                        if _smoothed_export_rem[0] is not None and abs(_smoothed_export_rem[0] - raw_rem) < 300:
                            _smoothed_export_rem[0] = 0.85 * _smoothed_export_rem[0] + 0.15 * raw_rem
                        else:
                            _smoothed_export_rem[0] = raw_rem
                        eta_text = self._format_seconds(_smoothed_export_rem[0])
                    else:
                        eta_text = self.text("estimating")

                    el_text = self._format_seconds(elapsed_s)

                    def _sync_ui(p=eff_pct, el=el_text, et=eta_text):
                        try:
                            self.progress.configure(value=p)
                            self.progress_var.set(
                                self.text("progress_detail", file_percent=p, overall_percent=p, remaining_percent=100-p, elapsed=el, eta=et)
                            )
                            if hasattr(self, "master_export_summary_var"):
                                s_msg = f"⏳ جاري التصدير: {p}% | المنقضي: {el} | المتبقي: {et}" if is_ar else f"⏳ Exporting: {p}% | Elapsed: {el} | Remaining: {et}"
                                self.master_export_summary_var.set(s_msg)
                            if hasattr(self, "btn_master_export") and self.btn_master_export:
                                b_msg = f"🛑 إلغاء ({p}%)" if is_ar else f"🛑 Cancel ({p}%)"
                                self.btn_master_export.configure(text=b_msg)
                        except Exception:
                            pass

                    self.after(0, _sync_ui)

            result = convert.export_styled_video(
                video_path=self.input_path,
                output_path=output_path,
                start_seconds=start_seconds if start_seconds > 0 else None,
                duration_seconds=dur_seconds,
                aspect_ratio=aspect_ratio,
                fit_mode=fit_mode,
                video_transform=video_transform,
                color_config=color_cfg,
                transitions_config=trans_cfg,
                logo_config=logo_cfg,
                logo_items=logo_items,
                title_config=title_cfg,
                media_overlays=media_overlays,
                subtitle_config=active_sub_cfg,
                silence_config=silence_cfg,
                nle_clips=nle_clips,
                audio_items=export_audio_items,
                a1_muted=a1_muted,
                audio_enhancement_filter=audio_fx_filter,
                video_quality=quality,
                video_codec=video_codec,
                ffmpeg_exe=str(convert.ffmpeg_executable()),
                cancel_callback=self._operation_canceled,
                progress_callback=_prog,
                is_ar=is_ar,
            )
            if result:
                out_file_p = Path(result)
                self.output_dir = out_file_p.parent
                self._last_exported_file = out_file_p
                self._last_exported_dir = out_file_p.parent
                self._last_batch_count = 1
                self.messages.put(f"\n[Master Export] Saved: {result}\n")
                self.messages.put("\n__DONE__")
            else:
                if self._operation_canceled() or (hasattr(self, "cancel_event") and self.cancel_event.is_set()):
                    if output_path and output_path.exists():
                        output_path.unlink(missing_ok=True)
                    self.messages.put("\n[Master Export] " + ("تم إلغاء التصدير بنجاح." if is_ar else "Export canceled by user.") + "\n")
                    self.messages.put("\n__CANCELED__")
                else:
                    self.messages.put("\n__FAILED__")
        except convert.CancelledError:
            if output_path and output_path.exists():
                output_path.unlink(missing_ok=True)
            self.messages.put("\n[Master Export] " + ("تم إلغاء التصدير بنجاح." if is_ar else "Export canceled by user.") + "\n")
            self.messages.put("\n__CANCELED__")
        except Exception as exc:
            is_canceled = (
                self._operation_canceled()
                or (hasattr(self, "cancel_event") and self.cancel_event.is_set())
                or "cancel" in type(exc).__name__.lower()
                or "cancel" in str(exc).lower()
                or "stopped" in str(exc).lower()
            )
            if is_canceled:
                if output_path and output_path.exists():
                    output_path.unlink(missing_ok=True)
                self.messages.put("\n[Master Export] " + ("تم إلغاء التصدير بنجاح." if is_ar else "Export canceled by user.") + "\n")
                self.messages.put("\n__CANCELED__")
            else:
                self.last_error_message = str(exc)
                self.messages.put(f"\n[Master Export] Error: {exc}\n")
                self.messages.put("\n__FAILED__")
        finally:
            self._master_export_rendering = False
            sys.stdout = old_stdout
            sys.stderr = old_stderr
