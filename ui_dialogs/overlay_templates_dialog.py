"""
Overlay & Branding Templates Management Dialog for ClipCraft Studio
Enables users to manage, save, and apply their multi-track overlay presets (Logo, Text, Images, Audio).

Developer: ahmed elshazly
Email: Elshazly.gsm@gmail.com
"""

import tkinter as tk
from tkinter import ttk, messagebox
from typing import Optional
from ui_modules.bidi_text import BidiCanvasText
from ui_dialogs.modern_prompt_dialog import center_window


class OverlayTemplatesDialog(tk.Toplevel):
    def __init__(self, app, selected_refs=None):
        super().__init__(app)
        self.app = app
        self.selected_refs = set(selected_refs) if selected_refs else None
        is_ar = (getattr(self.app, "language_var", None) and self.app.language_var.get() == "العربية")
        self.is_ar = is_ar
        is_dark = (getattr(self.app, "theme_var", None) and self.app.theme_var.get() == "dark")
        self._init_palette(is_dark)

        self.title("⭐ قوالب عناصر التايم لاين والعلامة التجارية" if is_ar else "⭐ Timeline Overlays & Branding Templates")
        self.geometry("740x620")
        self.minsize(620, 500)
        self.transient(app)
        self.configure(bg=self.p_bg)

        if hasattr(self.app, "_apply_theme_to_toplevel"):
            self.app._apply_theme_to_toplevel(self)

        self.replace_var = tk.BooleanVar(value=True)
        self.auto_var = tk.BooleanVar(value=False)

        self._build_ui()
        self._refresh_templates_list()
        center_window(self, parent=self.app)

    def _init_palette(self, is_dark: bool):
        self.is_dark = is_dark
        if is_dark:
            self.p_bg = "#161920"
            self.p_hdr_bg = "#0d1117"
            self.p_hdr_border = "#30363d"
            self.p_card_bg = "#161920"
            self.p_item_bg = "#161b22"
            self.p_item_border = "#30363d"
            self.p_canvas_bg = "#0d1117"
            self.p_fg = "#e6edf3"
            self.p_muted = "#8b949e"
            self.p_btn_close_bg = "#21262d"
            self.p_title_fg = "#58a6ff"
            self.p_accent = "#1f6feb"
        else:
            self.p_bg = "#f0f0f0"
            self.p_hdr_bg = "#ffffff"
            self.p_hdr_border = "#d0d7de"
            self.p_card_bg = "#ffffff"
            self.p_item_bg = "#ffffff"
            self.p_item_border = "#d0d7de"
            self.p_canvas_bg = "#f6f8fa"
            self.p_fg = "#1f2328"
            self.p_muted = "#57606a"
            self.p_btn_close_bg = "#eaeef2"
            self.p_title_fg = "#0969da"
            self.p_accent = "#0969da"

    def _build_ui(self):
        # ---------------- Header Banner ----------------
        hdr = tk.Frame(self, bg=self.p_hdr_bg, padx=16, pady=12, highlightthickness=1, highlightbackground=self.p_hdr_border)
        hdr.pack(fill="x")

        lbl_title = tk.Label(
            hdr,
            text="⭐ قوالب عناصر التايم لاين والعلامة التجارية" if self.is_ar else "⭐ Timeline Overlays & Branding Templates",
            font=("Segoe UI", 12, "bold"),
            bg=self.p_hdr_bg,
            fg=self.p_title_fg,
        )
        lbl_title.pack(anchor="w" if not self.is_ar else "e")

        desc_txt = (
            "احفظ شعارك ونصوصك وصورك في قالب جاهز، لتطبيقها على أي فيديو جديد بضغطة زر واحدة أو تلقائياً فور فتحه!"
            if self.is_ar else
            "Save your logos, texts, and images as reusable templates to apply them to any new video in one click or automatically!"
        )
        lbl_desc = tk.Label(
            hdr,
            text=desc_txt,
            font=("Segoe UI", 8),
            bg=self.p_hdr_bg,
            fg=self.p_muted,
        )
        lbl_desc.pack(anchor="w" if not self.is_ar else "e", pady=(2, 0))

        # ---------------- Current Timeline Elements Card (Save New) ----------------
        has_sel = bool(self.selected_refs)
        card_title = (
            ("💾 حفظ العناصر المحددة كقالب جديد" if self.is_ar else "💾 Save Selected Items as New Template")
            if has_sel else
            ("💾 حفظ عناصر التايم لاين الحالية كقالب جديد" if self.is_ar else "💾 Save Current Timeline Elements as New Template")
        )
        save_card = tk.LabelFrame(
            self,
            text=card_title,
            bg=self.p_card_bg,
            fg=self.p_title_fg,
            font=("Segoe UI", 9, "bold"),
            padx=12,
            pady=8,
            highlightthickness=1,
            highlightbackground=self.p_hdr_border,
        )
        save_card.pack(fill="x", padx=14, pady=(10, 6))

        # Summarize timeline items (either selected only, or all)
        nle = getattr(self.app, "nle_project", None)
        if has_sel:
            c_logos = sum(1 for it in self.selected_refs if it[0] == "V4")
            c_texts = sum(1 for it in self.selected_refs if it[0] == "V3")
            c_media = sum(1 for it in self.selected_refs if it[0] == "V2")
            c_audio = sum(1 for it in self.selected_refs if it[0] == "A2")
            cur_summary = (
                f"العناصر المحددة لحفظها في القالب: 🛡️ {c_logos} لوجو | 📝 {c_texts} نصوص | 🖼️ {c_media} صور/أيقونات"
                if self.is_ar else
                f"Selected items to save in template: 🛡️ {c_logos} Logo(s) | 📝 {c_texts} Text(s) | 🖼️ {c_media} Image(s)"
            )
        else:
            c_logos = len(getattr(nle, "logo_items", [])) if nle else 0
            c_texts = len(getattr(nle, "text_items", [])) if nle else 0
            c_media = len(getattr(nle, "media_items", [])) if nle else 0
            c_audio = len(getattr(nle, "audio_items", [])) if nle else 0
            cur_summary = (
                f"العناصر المكتشفة على التايم لاين: 🛡️ {c_logos} لوجو | 📝 {c_texts} نصوص | 🖼️ {c_media} صور/أيقونات"
                if self.is_ar else
                f"Detected on Timeline: 🛡️ {c_logos} Logo(s) | 📝 {c_texts} Text(s) | 🖼️ {c_media} Image(s)"
            )
        if c_audio > 0:
            cur_summary += f" | 🎵 {c_audio} صوت" if self.is_ar else f" | 🎵 {c_audio} Audio"

        lbl_cur = tk.Label(
            save_card,
            text=cur_summary,
            font=("Segoe UI", 8),
            bg=self.p_card_bg,
            fg="#2ea043" if (c_logos + c_texts + c_media + c_audio) > 0 else self.p_muted,
        )
        lbl_cur.pack(anchor="w" if not self.is_ar else "e", pady=(0, 6))

        # Inputs Row 1: Name entry and Save button
        row_name = tk.Frame(save_card, bg=self.p_card_bg)
        row_name.pack(fill="x", pady=(2, 4))

        if has_sel:
            default_name = "قالب العناصر المحددة" if self.is_ar else "Selected Overlays Template"
        else:
            default_name = "قالب القناة الافتراضي" if self.is_ar else "Default Channel Template"

        # Pack the fixed-width Save Button FIRST so it never gets squeezed
        btn_save = tk.Button(
            row_name,
            text="💾 " + ("حفظ القالب الآن" if self.is_ar else "Save Template Now"),
            command=self._on_save_clicked,
            bg="#238636",
            fg="#ffffff",
            activebackground="#2ea043",
            activeforeground="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=14,
            pady=4,
            cursor="hand2",
        )
        btn_save.pack(side="left" if self.is_ar else "right", padx=(4, 0) if self.is_ar else (0, 4))

        # Pack the label on the opposite side
        tk.Label(
            row_name,
            text="اسم القالب:" if self.is_ar else "Template Name:",
            bg=self.p_card_bg,
            fg=self.p_fg,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="right" if self.is_ar else "left", padx=(0, 6) if self.is_ar else (6, 0))

        # Pack the entry in between with expand=True
        self.entry_name = BidiCanvasText(
            row_name,
            height=1,
            single_line=True,
            placeholder="اكتب اسم القالب هنا..." if self.is_ar else "Enter template name here...",
            placeholder_fg=self.p_muted,
            is_dark=self.is_dark,
            font=("Segoe UI", 9),
            padx=8,
            pady=4,
        )
        self.entry_name.set_text(default_name)
        self.entry_name.pack(side="right" if self.is_ar else "left", fill="x", expand=True, padx=4)
        self.entry_name.bind("Return", lambda _e: self._on_save_clicked())

        # Inputs Row 2: Options (Auto-apply checkbox)
        row_opts = tk.Frame(save_card, bg=self.p_card_bg)
        row_opts.pack(fill="x", pady=(2, 2))

        chk_auto = tk.Checkbutton(
            row_opts,
            text="⭐ " + ("تطبيق هذا القالب تلقائياً على أي فيديو جديد يتم فتحه" if self.is_ar else "Auto-apply this template on newly loaded videos"),
            variable=self.auto_var,
            bg=self.p_card_bg,
            fg="#d97706" if not self.is_dark else "#e3b341",
            selectcolor=self.p_accent,
            activebackground=self.p_card_bg,
            activeforeground=self.p_fg,
            font=("Segoe UI", 8),
            cursor="hand2",
        )
        chk_auto.pack(anchor="e" if self.is_ar else "w", padx=4)

        # ---------------- Saved Templates Section ----------------
        list_card = tk.LabelFrame(
            self,
            text="📂 القوالب المحفوظة" if self.is_ar else "📂 Saved Templates",
            bg=self.p_card_bg,
            fg=self.p_title_fg,
            font=("Segoe UI", 9, "bold"),
            padx=10,
            pady=8,
            highlightthickness=1,
            highlightbackground=self.p_hdr_border,
        )
        list_card.pack(fill="both", expand=True, padx=14, pady=4)

        # Scrollable container for template cards
        self.canvas_scroll = tk.Canvas(list_card, bg=self.p_canvas_bg, highlightthickness=0)
        self.scrollbar = ttk.Scrollbar(list_card, orient="vertical", command=self.canvas_scroll.yview)
        self.scroll_frame = tk.Frame(self.canvas_scroll, bg=self.p_canvas_bg)

        self.scroll_frame.bind(
            "<Configure>",
            lambda e: self.canvas_scroll.configure(scrollregion=self.canvas_scroll.bbox("all"))
        )
        self.canvas_window = self.canvas_scroll.create_window((0, 0), window=self.scroll_frame, anchor="nw")
        self.canvas_scroll.configure(yscrollcommand=self.scrollbar.set)

        self.canvas_scroll.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")
        self.canvas_scroll.bind("<Configure>", lambda e: self.canvas_scroll.itemconfig(self.canvas_window, width=e.width))

        # ---------------- Footer Bar ----------------
        ftr = tk.Frame(self, bg=self.p_bg, padx=14, pady=8)
        ftr.pack(fill="x")

        chk_repl = tk.Checkbutton(
            ftr,
            text="استبدال العناصر الحالية عند تطبيق أي قالب" if self.is_ar else "Replace existing overlays on apply",
            variable=self.replace_var,
            bg=self.p_bg,
            fg=self.p_fg,
            selectcolor=self.p_accent,
            activebackground=self.p_bg,
            activeforeground=self.p_fg,
            font=("Segoe UI", 8),
            cursor="hand2",
        )
        chk_repl.pack(side="left" if not self.is_ar else "right")

        btn_close = tk.Button(
            ftr,
            text="إغلاق" if self.is_ar else "Close",
            command=self.destroy,
            bg=self.p_btn_close_bg,
            fg=self.p_fg,
            activebackground=self.p_hdr_border,
            activeforeground=self.p_fg,
            font=("Segoe UI", 9),
            relief="flat",
            padx=14,
            pady=4,
            cursor="hand2",
        )
        btn_close.pack(side="right" if not self.is_ar else "left")

    def _refresh_templates_list(self):
        for widget in self.scroll_frame.winfo_children():
            widget.destroy()

        templates = self.app.get_saved_overlay_templates()
        auto_tpl = self.app.get_auto_apply_template()

        if not templates:
            empty_lbl = tk.Label(
                self.scroll_frame,
                text=(
                    "لا توجد قوالب محفوظة حتى الآن.\n\n"
                    "أضف اللوجو والنصوص والصور على التايم لاين، ثم اضغط على زر 'حفظ القالب' بالأعلى!"
                    if self.is_ar else
                    "No saved templates yet.\n\n"
                    "Add logos, texts, or images to the timeline, then click 'Save Template' above!"
                ),
                font=("Segoe UI", 9),
                bg=self.p_canvas_bg,
                fg=self.p_muted,
                justify="center",
                pady=40,
            )
            empty_lbl.pack(fill="both", expand=True)
            return

        for t_name, t_data in templates.items():
            self._render_template_card(t_name, t_data, is_auto=(t_name == auto_tpl))

    def _render_template_card(self, t_name: str, t_data: dict, is_auto: bool):
        card = tk.Frame(self.scroll_frame, bg=self.p_item_bg, padx=10, pady=8, highlightthickness=1, highlightbackground=self.p_item_border)
        card.pack(fill="x", padx=6, pady=4)

        # Header of card: Name + Date + Auto badge
        hdr_row = tk.Frame(card, bg=self.p_item_bg)
        hdr_row.pack(fill="x")

        title_lbl = tk.Label(
            hdr_row,
            text=f"📁 {t_name}",
            font=("Segoe UI", 10, "bold"),
            bg=self.p_item_bg,
            fg="#f0883e" if self.is_dark else "#d97706",
        )
        title_lbl.pack(side="left" if not self.is_ar else "right")

        if is_auto:
            auto_lbl = tk.Label(
                hdr_row,
                text="⭐ نشط تلقائياً عند فتح كل فيديو" if self.is_ar else "⭐ Auto-applies on every new video",
                font=("Segoe UI", 8, "bold"),
                bg="#238636",
                fg="#ffffff",
                padx=6,
                pady=1,
            )
            auto_lbl.pack(side="left" if not self.is_ar else "right", padx=6)

        c_date = t_data.get("created_at", "")
        if c_date:
            date_lbl = tk.Label(
                hdr_row,
                text=c_date,
                font=("Consolas", 7),
                bg=self.p_item_bg,
                fg=self.p_muted,
            )
            date_lbl.pack(side="right" if not self.is_ar else "left")

        # Badges summary of contents
        logos = t_data.get("logo_items", [])
        texts = t_data.get("text_items", [])
        media = t_data.get("media_items", [])
        audio = t_data.get("audio_items", [])
        aspect = t_data.get("aspect_ratio", "original")

        summary_parts = []
        if logos:
            summary_parts.append(f"🛡️ {len(logos)} لوجو" if self.is_ar else f"🛡️ {len(logos)} Logo")
        if texts:
            # Show first text sample
            t0 = texts[0].get("text", "")
            t0_trunc = (t0[:18] + "..") if len(t0) > 18 else t0
            summary_parts.append(f"📝 {len(texts)} نص ({t0_trunc})" if self.is_ar else f"📝 {len(texts)} Text ({t0_trunc})")
        if media:
            summary_parts.append(f"🖼️ {len(media)} صورة/أيقونة" if self.is_ar else f"🖼️ {len(media)} Image(s)")
        if audio:
            summary_parts.append(f"🎵 {len(audio)} صوت" if self.is_ar else f"🎵 {len(audio)} Audio")
        if aspect and aspect != "original":
            summary_parts.append(f"📐 كادر {aspect}" if self.is_ar else f"📐 Aspect {aspect}")

        badges_text = " | ".join(summary_parts) if summary_parts else ("قالب فارغ" if self.is_ar else "Empty template")
        lbl_badges = tk.Label(
            card,
            text=badges_text,
            font=("Segoe UI", 8),
            bg=self.p_item_bg,
            fg=self.p_muted,
        )
        lbl_badges.pack(anchor="w" if not self.is_ar else "e", pady=(3, 6))

        # Action Buttons row
        btn_row = tk.Frame(card, bg=self.p_item_bg)
        btn_row.pack(fill="x")

        # 1. Apply Now Button
        btn_apply = tk.Button(
            btn_row,
            text="⚡ تطبيق على التايم لاين" if self.is_ar else "⚡ Apply to Timeline",
            command=lambda n=t_name: self._on_apply_template(n),
            bg=self.p_accent,
            fg="#ffffff",
            activebackground="#388bfd" if self.is_dark else "#218bff",
            activeforeground="#ffffff",
            font=("Segoe UI", 8, "bold"),
            relief="flat",
            padx=10,
            pady=2,
            cursor="hand2",
        )
        btn_apply.pack(side="left" if not self.is_ar else "right", padx=(0, 4))

        # 2. Toggle Auto-Apply
        auto_btn_txt = "⭐ إيقاف التلقائي" if is_auto else "⭐ تعيين كافتراضي تلقائي"
        if not self.is_ar:
            auto_btn_txt = "⭐ Disable Auto" if is_auto else "⭐ Set as Default Auto"
        auto_btn_bg = "#238636" if is_auto else (self.p_btn_close_bg)
        auto_btn_fg = "#ffffff" if is_auto or self.is_dark else "#1f2328"

        btn_auto = tk.Button(
            btn_row,
            text=auto_btn_txt,
            command=lambda n=t_name, cur=is_auto: self._on_toggle_auto(n, cur),
            bg=auto_btn_bg,
            fg=auto_btn_fg,
            activebackground=self.p_hdr_border,
            activeforeground=self.p_fg,
            font=("Segoe UI", 8),
            relief="flat",
            padx=8,
            pady=2,
            cursor="hand2",
        )
        btn_auto.pack(side="left" if not self.is_ar else "right", padx=4)

        # 3. Delete
        del_bg = "#21262d" if self.is_dark else "#ffeef0"
        del_fg = "#f85149" if self.is_dark else "#cf222e"
        btn_del = tk.Button(
            btn_row,
            text="🗑️ حذف" if self.is_ar else "🗑️ Delete",
            command=lambda n=t_name: self._on_delete_template(n),
            bg=del_bg,
            fg=del_fg,
            activebackground="#b62324",
            activeforeground="#ffffff",
            font=("Segoe UI", 8),
            relief="flat",
            padx=8,
            pady=2,
            cursor="hand2",
        )
        btn_del.pack(side="right" if not self.is_ar else "left", padx=4)

    def _on_save_clicked(self):
        name = self.entry_name.get().strip()
        set_auto = bool(self.auto_var.get())
        ok, msg = self.app.save_overlay_template(
            name,
            set_as_auto=set_auto,
            selected_refs=getattr(self, "selected_refs", None),
        )
        if ok:
            messagebox.showinfo(self.app.text("app_title"), msg, parent=self)
            self._refresh_templates_list()
        else:
            messagebox.showwarning(self.app.text("app_title"), msg, parent=self)

    def _on_apply_template(self, t_name: str):
        replace = bool(self.replace_var.get())
        ok = self.app.apply_overlay_template(t_name, replace_existing=replace, notify=True)
        if ok:
            # Keep dialog open but update list
            self._refresh_templates_list()

    def _on_toggle_auto(self, t_name: str, currently_auto: bool):
        if currently_auto:
            self.app.set_auto_apply_template("")
        else:
            self.app.set_auto_apply_template(t_name)
        self._refresh_templates_list()

    def _on_delete_template(self, t_name: str):
        confirm_msg = (
            f"هل أنت متأكد من حذف القالب [{t_name}]؟"
            if self.is_ar else
            f"Are you sure you want to delete template [{t_name}]?"
        )
        from ui_dialogs.modern_prompt_dialog import modern_askyesno
        if modern_askyesno(
            self,
            title=self.app.text("app_title"),
            message=confirm_msg,
            confirm_text="حذف القالب" if self.is_ar else "Delete Template",
            cancel_text="إلغاء" if self.is_ar else "Cancel",
            is_danger=True,
            icon="🗑️",
        ):
            self.app.delete_overlay_template(t_name)
            self._refresh_templates_list()
