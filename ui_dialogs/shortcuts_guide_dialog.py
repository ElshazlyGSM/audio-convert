"""
Comprehensive Application & Timeline Shortcuts and User Guide Dialog
Provides structured tabs for Keyboard Shortcuts, Mouse Gestures,
Video Studio & NLE Operations, Overlays, and Master Export.
Developer: ahmed elshazly | Elshazly.gsm@gmail.com
"""

import tkinter as tk
from tkinter import ttk
from typing import Callable, List, Optional, Tuple


class ShortcutsGuideDialog(tk.Toplevel):
    def __init__(self, parent, is_ar_fn: Optional[Callable[[], bool]] = None, is_ar: Optional[bool] = None):
        super().__init__(parent)
        if is_ar is not None:
            self.is_ar = bool(is_ar)
            self.is_ar_fn = lambda: self.is_ar
        elif callable(is_ar_fn):
            self.is_ar_fn = is_ar_fn
            self.is_ar = bool(is_ar_fn())
        elif isinstance(is_ar_fn, bool):
            self.is_ar = is_ar_fn
            self.is_ar_fn = lambda: self.is_ar
        else:
            self.is_ar = True
            self.is_ar_fn = lambda: True

        self.is_dark = True
        try:
            top_p = parent.winfo_toplevel() if (parent and hasattr(parent, "winfo_toplevel")) else parent
            if top_p is not None and hasattr(top_p, "theme_var"):
                self.is_dark = (top_p.theme_var.get() == "dark")
        except Exception:
            pass
        if self.is_dark:
            self._pal = {
                "bg": "#12151c",
                "hdr_bg": "#1a1f2c",
                "hdr_border": "#2e384d",
                "title_fg": "#ffffff",
                "sub_fg": "#8b949e",
                "accent": "#58a6ff",
                "card_bg": "#181c26",
                "card_border": "#272d3b",
                "badge_bg": "#2d333b",
                "card_title": "#79c0ff",
                "row_title": "#e6edf3",
                "body_fg": "#c9d1d9",
                "footer_bg": "#161a23",
                "btn_bg": "#21262d",
                "btn_fg": "#ffffff",
                "btn_active": "#30363d",
            }
        else:
            self._pal = {
                "bg": "#f5f6f8",
                "hdr_bg": "#e8ecf2",
                "hdr_border": "#d0d7de",
                "title_fg": "#1f2328",
                "sub_fg": "#57606a",
                "accent": "#0969da",
                "card_bg": "#ffffff",
                "card_border": "#d0d7de",
                "badge_bg": "#eaeef2",
                "card_title": "#0969da",
                "row_title": "#1f2328",
                "body_fg": "#24292f",
                "footer_bg": "#eaeef2",
                "btn_bg": "#d8dee6",
                "btn_fg": "#1f2328",
                "btn_active": "#c9d1d9",
            }

        title_text = "دليل الاختصارات والتعليمات الشامل للبرنامج" if self.is_ar else "Comprehensive Shortcuts & Application Guide"
        self.title(title_text)
        self.geometry("860x620")
        self.minsize(720, 500)
        self.configure(bg=self._pal["bg"])
        self.transient(parent)
        try:
            top_p = parent.winfo_toplevel() if (parent and hasattr(parent, "winfo_toplevel")) else parent
            if top_p is not None and hasattr(top_p, "_apply_theme_to_toplevel"):
                top_p._apply_theme_to_toplevel(self)
        except Exception:
            pass

        self._build_ui()
        self._center_window(parent)
        try:
            self.grab_set()
        except Exception:
            pass
        try:
            self.focus_set()
        except Exception:
            pass

    def _check_ar(self) -> bool:
        try:
            return bool(self.is_ar_fn())
        except Exception:
            return True

    def _center_window(self, parent):
        self.update_idletasks()
        pw = parent.winfo_width()
        ph = parent.winfo_height()
        px = parent.winfo_rootx()
        py = parent.winfo_rooty()
        w = self.winfo_width()
        h = self.winfo_height()
        x = max(20, px + (pw - w) // 2)
        y = max(20, py + (ph - h) // 2)
        self.geometry(f"+{x}+{y}")

    def _build_ui(self):
        p = self._pal
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        # ---------------- Header Bar ----------------
        hdr = tk.Frame(self, bg=p["hdr_bg"], padx=16, pady=12, highlightthickness=1, highlightbackground=p["hdr_border"])
        hdr.grid(row=0, column=0, sticky="ew")
        hdr.columnconfigure(1, weight=1)

        tk.Label(
            hdr,
            text="⌨️",
            font=("Segoe UI", 20),
            bg=p["hdr_bg"],
            fg=p["accent"],
        ).pack(side="left" if not self.is_ar else "right", padx=(0, 10) if not self.is_ar else (10, 0))

        title_frame = tk.Frame(hdr, bg=p["hdr_bg"])
        title_frame.pack(side="left" if not self.is_ar else "right", fill="both", expand=True)

        main_title = "دليل استخدام واختصارات استديو المونتاج والبرنامج" if self.is_ar else "Video Studio & App Shortcuts Guide"
        sub_title = "مرجع سريع لجميع مفاتيح الاختصار، حركات الفأرة، والوظائف الاحترافية" if self.is_ar else "Quick reference for all keyboard shortcuts, mouse gestures, and pro features"

        tk.Label(
            title_frame,
            text=main_title,
            font=("Segoe UI", 12, "bold"),
            bg=p["hdr_bg"],
            fg=p["title_fg"],
            anchor="w" if not self.is_ar else "e",
        ).pack(fill="x")

        tk.Label(
            title_frame,
            text=sub_title,
            font=("Segoe UI", 9),
            bg=p["hdr_bg"],
            fg=p["sub_fg"],
            anchor="w" if not self.is_ar else "e",
        ).pack(fill="x")

        # ---------------- Tabs Container ----------------
        nb = ttk.Notebook(self)
        nb.grid(row=1, column=0, sticky="nsew", padx=14, pady=10)

        # Tab 1: Keyboard Shortcuts
        tab_keys = ttk.Frame(nb, padding=12)
        nb.add(tab_keys, text="⌨️ " + ("اختصارات الكيبورد" if self.is_ar else "Keyboard Shortcuts"))
        self._build_shortcuts_tab(tab_keys)

        # Tab 2: Mouse Gestures & Timeline
        tab_mouse = ttk.Frame(nb, padding=12)
        nb.add(tab_mouse, text="🖱️ " + ("حركات الفأرة والتايم لاين" if self.is_ar else "Mouse & Timeline Controls"))
        self._build_mouse_tab(tab_mouse)

        # Tab 3: Studio & Editing Features
        tab_studio = ttk.Frame(nb, padding=12)
        nb.add(tab_studio, text="🎬 " + ("دليل المونتاج والتقطيع" if self.is_ar else "Editing & Studio Guide"))
        self._build_studio_tab(tab_studio)

        # Tab 4: Overlays & Branding (Text, Media, Logo)
        tab_brand = ttk.Frame(nb, padding=12)
        nb.add(tab_brand, text="🎨 " + ("النصوص والوسائط والشعار" if self.is_ar else "Overlays & Branding"))
        self._build_brand_tab(tab_brand)

        # Tab 5: Silence Detection & Master Export
        tab_export = ttk.Frame(nb, padding=12)
        nb.add(tab_export, text="⚡ " + ("السكتات والتصدير" if self.is_ar else "Silence & Export Guide"))
        self._build_export_tab(tab_export)

        # ---------------- Footer Bar ----------------
        p = self._pal
        footer = tk.Frame(self, bg=p["footer_bg"], padx=16, pady=10, highlightthickness=1, highlightbackground=p["hdr_border"])
        footer.grid(row=2, column=0, sticky="ew")

        btn_close = tk.Button(
            footer,
            text="✖️ " + ("إغلاق الدليل" if self.is_ar else "Close Guide"),
            command=self.destroy,
            bg=p["btn_bg"],
            fg=p["btn_fg"],
            activebackground=p["btn_active"],
            activeforeground=p["btn_fg"],
            relief="flat",
            bd=0,
            padx=16,
            pady=6,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        )
        btn_close.pack(side="right" if not self.is_ar else "left")

        tip_lbl = "💡 نصيحة: يمكنك النقر على Ctrl+C لنسخ أي عنصر محدد ولصقه بـ Ctrl+V عند المؤشر!" if self.is_ar else "💡 Pro Tip: Press Ctrl+C to copy selected clips/overlays, then Ctrl+V to paste at playhead!"
        tk.Label(
            footer,
            text=tip_lbl,
            bg=p["footer_bg"],
            fg=p["accent"],
            font=("Segoe UI", 9),
        ).pack(side="left" if not self.is_ar else "right", padx=8)

    def _create_scrollable_area(self, parent):
        p = self._pal
        canvas = tk.Canvas(parent, bg=p["bg"], highlightthickness=0)
        v_scroll = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
        content = tk.Frame(canvas, bg=p["bg"])

        content.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        c_win = canvas.create_window((0, 0), window=content, anchor="nw")
        canvas.bind("<Configure>", lambda e: canvas.itemconfig(c_win, width=e.width))

        canvas.configure(yscrollcommand=v_scroll.set)
        canvas.pack(side="left", fill="both", expand=True)
        v_scroll.pack(side="right", fill="y")
        return content

    def _render_shortcut_row(self, parent, key_badge: str, title: str, desc: str, bg=None):
        p = self._pal
        row_bg = bg or p["card_bg"]
        row = tk.Frame(parent, bg=row_bg, padx=10, pady=7, highlightthickness=1, highlightbackground=p["card_border"])
        row.pack(fill="x", pady=2)
        row.columnconfigure(1, weight=1)

        # Key Badge
        badge = tk.Label(
            row,
            text=f" {key_badge} ",
            bg=p["badge_bg"],
            fg=p["accent"],
            font=("Consolas", 10, "bold"),
            relief="solid",
            bd=1,
            padx=6,
            pady=2,
        )
        badge.pack(side="left" if not self.is_ar else "right", padx=6)

        txt_frame = tk.Frame(row, bg=row_bg)
        txt_frame.pack(side="left" if not self.is_ar else "right", fill="both", expand=True, padx=8)

        tk.Label(
            txt_frame,
            text=title,
            font=("Segoe UI", 9, "bold"),
            bg=row_bg,
            fg=p["row_title"],
            anchor="w" if not self.is_ar else "e",
        ).pack(fill="x")

        tk.Label(
            txt_frame,
            text=desc,
            font=("Segoe UI", 8),
            bg=row_bg,
            fg=p["sub_fg"],
            anchor="w" if not self.is_ar else "e",
        ).pack(fill="x")

    def _build_shortcuts_tab(self, parent):
        content = self._create_scrollable_area(parent)
        ar = self.is_ar

        shortcuts = [
            ("Ctrl + C", "نسخ العناصر المحددة" if ar else "Copy Selected Items", "نسخ أي مقاطع فيديو، نصوص، صور، أو لوجو محددة في الحافظة" if ar else "Copy any selected clips, text, media, or logo items to clipboard"),
            ("Ctrl + V", "لصق عند مؤشر التشغيل" if ar else "Paste at Playhead", "لصق العناصر المنسوخة عند توقيت المؤشر الحالي مع الحفاظ على المسافات النسبية" if ar else "Paste copied items at current playhead position preserving relative offsets"),
            ("Ctrl + A", "تحديد الكل" if ar else "Select All", "تحديد جميع مقاطع الفيديو وجميع عناصر الطبقات دفعة واحدة" if ar else "Select every single clip, title, and overlay on the timeline simultaneously"),
            ("Delete", "حذف المقطع وضم التايم لاين (Ripple)" if ar else "Ripple Delete", "حذف المقطع المحدد وتقريب المقاطع اللاحقة لغلق الفراغ" if ar else "Delete selected clip and ripple timeline left to close gap"),
            ("Backspace", "حذف المقطع مع ترك فجوة (Lift)" if ar else "Lift Delete", "حذف المقطع المحدد وترك مكانه كفجوة فارغة دون ترحيل ما بعده" if ar else "Delete selected clip leaving empty gap without shifting subsequent clips"),
            ("Ctrl + Z", "تراجع (Undo)" if ar else "Undo", "التراجع عن آخر حركة، قص، حذف، إضافة، أو تعديل" if ar else "Undo the last action (cut, move, trim, delete, layer addition)"),
            ("Ctrl + Y", "إعادة (Redo)" if ar else "Redo", "إعادة تطبيق العملية المتراجع عنها (أو Ctrl + Shift + Z)" if ar else "Redo the previously undone action"),
            ("A", "تقليل سرعة الفيديو" if ar else "Slow Down Playback", "تبطيء سرعة تشغيل الفيديو تدريجياً (0.5x, 0.75x, 1.0x)" if ar else "Slow down playback speed step by step"),
            ("S  أو  Space", "تشغيل / إيقاف مؤقت" if ar else "Play / Pause", "بدء أو إيقاف تشغيل الفيديو والتايم لاين فوراً" if ar else "Play or pause live preview playback of the video"),
            ("D", "زيادة سرعة الفيديو" if ar else "Speed Up Playback", "تسريع تشغيل الفيديو تدريجياً (1.25x, 1.5x, 2.0x)" if ar else "Speed up playback speed step by step"),
            ("←  /  →", "تقديم وتأخير الفيديو (1 ثانية)" if ar else "Seek Backward / Forward (1s)", "عند الوقوف على الفيديو في التايم لاين: السهم الأيمن يقدم ثانية والأيسر يرجع ثانية" if ar else "When on video in timeline: Right arrow seeks forward 1s, Left arrow seeks backward 1s"),
            ("Shift + ← / →", "قفزة سريعة (5 ثوانٍ)" if ar else "Fast Jump (5s)", "تقديم أو تأخير الفيديو بمقدار 5 ثوانٍ مع الاستمرار على Shift" if ar else "Seek forward or backward by 5 seconds while holding Shift"),
            ("Ctrl + ← / →", "تحريك دقيق جداً (0.1 ثانية)" if ar else "Fine Precision Seek (0.1s)", "تقديم أو تأخير الفيديو بمقدار 0.1 ثانية للوصول لإطار محدد بدقة" if ar else "Fine seek forward or backward by 0.1 seconds for frame-accurate positioning"),
            ("Alt + ← / →", "قفزة كبيرة (10 ثوانٍ)" if ar else "Large Jump (10s)", "تقديم أو تأخير الفيديو بمقدار 10 ثوانٍ دفعة واحدة" if ar else "Jump forward or backward by 10 seconds at once"),
            ("Ctrl + B", "قص عند المؤشر" if ar else "Split at Playhead", "قص وتقسيم المقطع الموجود تحت مؤشر التشغيل الأحمر فوراً" if ar else "Split the active clip or overlay under the red playhead immediately"),
            ("B", "أداة المقص السريع (Blade/Razor)" if ar else "Razor / Blade Tool", "تقسيم وقص أي مقطع أو نص مباشرة وبدقة متناهية بمجرد النقر عليه بالفأرة" if ar else "Split any clip or overlay element at the exact frame clicked"),
            ("V", "أداة التحديد السريع (Select)" if ar else "Select Tool", "العودة لأداة السهم الافتراضية لتحديد وسحب المقاطع والعناصر" if ar else "Switch back to default pointer tool for selecting and dragging items"),
            ("N", "المحاذاة المغناطيسية (Snapping)" if ar else "Toggle Snapping", "تفعيل أو إيقاف الالتصاق المغناطيسي التلقائي عند حواف المقاطع والمؤشر" if ar else "Toggle magnetic snapping to clip edges and playhead"),
            ("I  /  O", "تحديد بداية ونهاية القص (In / Out)" if ar else "Mark Trim Start / End (In / Out)", "تعيين نقطة بداية القص (I) ونقطة نهاية القص (O) عند التوقيت الحالي" if ar else "Set trim start point (I) and trim end point (O) at current playhead"),
            ("↑ / ↓ / ← / →", "تحريك العنصر المحدد (نص/لوجو/أيقونة)" if ar else "Nudge Selected Overlay (Text/Logo/Icon)", "عند تحديد نص أو شعار على الشاشة: الأسهم تحرك موضعه (Ctrl = دقيق جداً 0.2%، عادي = 0.5%، Shift = سريع 2%، Alt = قفزة كبيرة 5%)" if ar else "When an overlay is selected: arrows nudge its position (Ctrl = ultra-fine 0.2%, Normal = 0.5%, Shift = fast 2%, Alt = large jump 5%)"),
            ("Alt / Ctrl + عجلة الفأرة", "زوم فائق ودقيق حول الفأرة" if ar else "Precision Zoom (Alt / Ctrl + Wheel)", "تكبير وتصغير التايم لاين حتى 300 بكسل/ثانية لرؤية أجزاء الثانية والكلمات بدقة" if ar else "Zoom in/out up to 300 px/sec anchored around the mouse cursor position"),
            ("عجلة الفأرة فقط", "تمرير التايم لاين أفقياً" if ar else "Horizontal Scroll (Wheel)", "تحريك شريط التايم لاين يميناً ويساراً بسلاسة تامة" if ar else "Scroll horizontally left and right across the timeline without zooming"),
            ("Shift + عجلة الفأرة (على الشاشة)", "تكبير وتصغير العنصر المحدد" if ar else "Scale Selected Overlay (Shift + Wheel)", "تغيير حجم الخط أو مقياس الشعار/الصورة المحددة مباشرة فوق شاشة العرض" if ar else "Resize font or scale of the selected overlay directly on the preview canvas"),
            ("Ctrl + S", "حفظ المشروع" if ar else "Save Project", "حفظ التعديلات الحالية في ملف المشروع مباشرة" if ar else "Save current project changes to disk"),
            ("Ctrl + Shift + S", "حفظ المشروع باسم جديد" if ar else "Save Project As", "حفظ نسخة جديدة من المشروع في مسار أو اسم مختلف" if ar else "Save a copy of the project to a new file"),
            ("Ctrl + O", "فتح مشروع" if ar else "Open Project", "فتح واستعادة مشروع محفوظ سابقاً" if ar else "Open and restore a previously saved project"),
            ("Ctrl + D", "تبديل المظهر (ليلي / نهاري)" if ar else "Toggle Dark / Light Theme", "التبديل السريع بين الوضع الليلي والوضع النهاري للبرنامج" if ar else "Quickly switch between Dark and Light application themes"),
            ("F12", "التقاط صورة للإطار الحالي" if ar else "Capture Frame Snapshot", "حفظ لقطة شاشة عالية الجودة للإطار المعروض حالياً (كغلاف أو صورة)" if ar else "Save a high-quality image snapshot of the current video frame"),
            ("F11  أو  Ctrl + F", "ملء الشاشة / تكبير العرض" if ar else "Toggle Fullscreen / Video Size", "تبديل وضع الشاشة الكاملة الأنيق أو تكبير نافذة المعاينة" if ar else "Toggle immersive fullscreen mode or expand video preview size"),
            ("Esc", "إلغاء أو إغلاق" if ar else "Escape", "إلغاء وضع ملء الشاشة أو إغلاق النوافذ المنبثقة" if ar else "Exit fullscreen preview or close current dialog"),
        ]

        for key, title, desc in shortcuts:
            self._render_shortcut_row(content, key, title, desc)

    def _build_mouse_tab(self, parent):
        content = self._create_scrollable_area(parent)
        ar = self.is_ar

        features = [
            ("📦 مستطيل التحديد (Marquee Box)", "انقر واسحب بالفأرة على أي مساحة فارغة في التايم لاين لتظهر علبة تحديد زرقاء شفافة؛ أي عنصر تلمسه العلبة يتم تحديده فوراً." if ar else "Click and drag on any empty timeline lane to draw a blue marquee box; all clips, texts, and icons intersected are selected."),
            ("🖱️ تحديد متعدد (Ctrl / Shift + Click)", "اضغط باستمرار على Ctrl أو Shift وانقر على أي عنصر لإضافته إلى مجموعة التحديد أو إزالته بحرية." if ar else "Hold Ctrl or Shift while clicking to add or remove individual clips, texts, or logos to/from multi-selection."),
            ("↔️ تحريك متزامن للمحدد", "عند تحديد عدة عناصر، اسحب أي عنصر منها ليتحرك الجميع معاً بنفس المسافة والتوقيت." if ar else "When multiple items are selected, dragging any one of them moves all selected items in lockstep."),
            ("📐 ضبط ارتفاع الطبقات (Compact Mode)", "زر '📐 تصغير الطبقات' يخفض ارتفاع الطبقات بنسبة ~42% لتناسب الشاشة براحة، مع أزرار '↕️-' و '↕️+' للضبط الدقيق." if ar else "Toggle Compact Mode to shrink track heights by ~42% so 8+ layers fit comfortably, plus ↕️- and ↕️+ for granular scaling."),
            ("🧲 المحاذاة المغناطيسية (Magnetic Snapping)", "عند سحب مقطع أو نص، يلتصق تلقائياً ببدايات ونهايات المقاطع الأخرى ومؤشر التشغيل مع خط دليل أحمر." if ar else "Items automatically snap to clip edges and playhead positions with an intuitive red guide line."),
            ("🪄 إدارة الانتقالات بين التقطيعات", "انقر كليك يمين على خط القطع بين أي مقطعين لاختيار ووضع انتقال سينمائي من مكتبة الـ 46 حركة احترافية." if ar else "Right-click any cut seam between clips to assign or change transitions from the 46+ transitions library."),
            ("🧲 إغلاق الفجوات الزمنية (Gaps)", "انقر كليك يمين على أي فجوة زمنية (Gap) في شريط الفيديو لاختيار إغلاقها فوراً أو ضم التايم لاين كاملاً." if ar else "Right-click any timeline gap between clips to instantly close it or close all timeline gaps at once."),
            ("📑 إدارة وتخصيص الطبقات", "انقر كليك يمين على عنوان أي طبقة (V2, V3, إلخ) لتحريكها لأعلى/لأسفل، إخفائها، أو حذفها بالكامل." if ar else "Right-click any track header on the left to move it up/down, toggle visibility, or delete the track."),
        ]

        for title, desc in features:
            self._render_card(content, title, desc)

    def _build_studio_tab(self, parent):
        content = self._create_scrollable_area(parent)
        ar = self.is_ar

        sections = [
            ("🎬 شاشة العرض التفاعلية (Interactive Canvas)", "عرض فوري للقطات مع خطوط إرشادية. يمكنك النقر على النصوص والشعارات لتحريكها وسحبها مباشرة على شاشة العرض." if ar else "Live video preview canvas with overlays. Click and drag text titles and logos directly on the player screen."),
            ("✂️ التقطيع الدقيق والفصل", "قسّم الفيديو بدقة عند أي ثانية باستخدام أداة المقص (B) أو اختصار القص (Ctrl+B). تظهر المقاطع بوضوح مع تمييز الأجزاء الصامتة." if ar else "Frame-accurate razor splitting using Blade (B) or Split (Ctrl+B). Compound clips preserve inner seam edit history."),
            ("🔗 دمج ولحام المقاطع (Compound Clips)", "حدد مقطعين متجاورين أو أكثر واضغط كليك يمين واختر 'دمج ولحام' لدمجهم في مقطع واحد مع إمكانية فك الدمج لاحقاً." if ar else "Select multiple adjacent clips, right-click and choose 'Merge Clips' into a single Compound Clip with full unmerge support."),
            ("📐 أبعاد ونسب الفيديو (Aspect Ratios)", "تحويل فوري لأبعاد الفيديو بضغطة زر واحدة:\n• 16:9 (يوتيوب وشاشات العرض)\n• 9:16 (تيك توك، ريلز، شورتس)\n• 1:1 (مربع انستجرام وفيسبوك)\n• 4:5 (منشورات البورتريه)" if ar else "Instant 1-click aspect ratio conversion:\n• 16:9 (YouTube & TV Landscape)\n• 9:16 (TikTok, Reels, Shorts Vertical)\n• 1:1 (Square)\n• 4:5 (Portrait Feed)"),
            ("🔊 التحكم في الصوت وموجات الصوت الخضراء (A1)", "عرض موجي فائق الدقة (Waveform) لطبقة الصوت. يمكنك كتم صوت أي مقطع محدد كليك يمين، أو ضبط مستوى الصوت والسرعة." if ar else "High-density green audio waveform track. Right-click any clip to mute/unmute, adjust speed (0.25x-4x), and volume."),
        ]

        for title, desc in sections:
            self._render_card(content, title, desc)

    def _build_brand_tab(self, parent):
        content = self._create_scrollable_area(parent)
        ar = self.is_ar

        sections = [
            ("📝 طبقات النصوص الاحترافية (Text+)", "إضافة عناوين نصوص ديناميكية في أي توقيت. تحكم كامل بالخطوط العربية والإنجليزية، حجم الخط، لون النص، ولون الخلفية والشفافية." if ar else "Add rich dynamic text titles at any playhead timestamp. Full control over fonts, sizes, colors, background box, and opacity."),
            ("⭐ الشارات والأيقونات الجاهزة (Pro Icons)", "مكتبة مدمجة للأيقونات التفاعلية: أزرار الاشتراك (Subscribe)، زر الإعجاب (Like)، جرس التنبيهات، وشارات التواصل الاجتماعي." if ar else "Built-in presets for animated stickers: Subscribe badges, Like buttons, Notification bells, and social icons."),
            ("🖼️ الصور الخارجية والشعارات (Custom Images)", "إمكانية إدراج صور خارجية بصيغة PNG شفافة أو JPG ووضعها فوق الفيديو في أي توقيت أو سحبها لتغطي كامل الفيديو." if ar else "Insert external PNG/JPG images or stickers anywhere on the timeline with custom position and scale."),
            ("🛡️ الشعار والعلامة المائية (Logo Watermark)", "إضافة لوجو القناة في الزوايا مع تثبيته طوال مدة الفيديو تلقائياً أو جعله يظهر في مقاطع محددة فقط." if ar else "Add your channel logo watermark with global full-duration pinning or per-clip timing options."),
            ("➕ إضافة مسارات إضافية ديناميكياً", "يمكنك عبر زر '➕ إضافة طبقة' إنشاء مسارات نصوص إضافية، مسارات وسائط، أو مسارات شعار لتنسيق المشاهد المعقدة." if ar else "Use '➕ Add Layer' button to dynamically spawn multiple independent text, media, or logo tracks."),
        ]

        for title, desc in sections:
            self._render_card(content, title, desc)

    def _build_export_tab(self, parent):
        content = self._create_scrollable_area(parent)
        ar = self.is_ar

        sections = [
            ("⚡ كشف وحذف السكتات تلقائياً (Auto Silence Detection)", "فحص فوري للموجات الصوتية واكتشاف لحظات الصمت والوقفات في الكلام، مع خيارين:\n1. فصل وحذف السكتات تلقائياً لضغط الفيديو وتسريع الكلام.\n2. تقسيم السكتات كمقاطع صامتة للمراجعة اليدوية والتعديل." if ar else "Detect speech vs silences automatically:\n1. Auto-cut & remove silences to tighten speech.\n2. Split silences as muted clips for manual review."),
            ("🎯 نطاقات وأنواع التصدير (Export Scopes)", "زر '🚀 تصدير الفيديو' يتيح لك 3 خيارات احترافية محددة بوضوح:\n• 🎬 تصدير الفيديو كاملاً بجميع التعديلات والطبقات (Full Timeline).\n• ✂️ تصدير هذا المقطع المحدد فقط (Selected Clip Only).\n• 📦 تصدير كل مقطع كفيديو منفصل دفعة واحدة (Batch Separate Clips)." if ar else "Master Export offers 3 dedicated scopes:\n• 🎬 Full Timeline Sequence (All clips & layers merged).\n• ✂️ Selected Clip Only.\n• 📦 Batch Export Every Clip Separately into individual files."),
            ("⚙️ جودة التصدير وسرعة المعالجة (GPU Acceleration)", "دعم المعالجة السريعة عبر كارت الشاشة (NVIDIA NVENC, AMD AMF, Intel QSV, Apple VideoToolbox) أو ترميز CPU عالي الجودة (x264/x265)." if ar else "Hardware-accelerated rendering (NVIDIA NVENC, AMD, Intel QSV) or high-quality CPU encoders (x264, x265, ProRes)."),
        ]

        for title, desc in sections:
            self._render_card(content, title, desc)

    def _render_card(self, parent, title: str, body: str):
        p = self._pal
        card = tk.Frame(parent, bg=p["card_bg"], padx=12, pady=10, highlightthickness=1, highlightbackground=p["card_border"])
        card.pack(fill="x", pady=4)

        tk.Label(
            card,
            text=title,
            font=("Segoe UI", 10, "bold"),
            bg=p["card_bg"],
            fg=p["card_title"],
            anchor="w" if not self.is_ar else "e",
        ).pack(fill="x", pady=(0, 4))

        tk.Label(
            card,
            text=body,
            font=("Segoe UI", 9),
            bg=p["card_bg"],
            fg=p["body_fg"],
            justify="left" if not self.is_ar else "right",
            anchor="w" if not self.is_ar else "e",
            wraplength=760,
        ).pack(fill="x")
