"""
Modern Dark-Themed Modal Prompt Dialog for ClipCraft Studio
Replaces standard tkinter simpledialog.askstring with a DaVinci-styled,
centered, BiDi-supported (BidiCanvasText) prompt dialog.

Developer: ahmed elshazly
Email: Elshazly.gsm@gmail.com
"""

import tkinter as tk
from typing import Optional
from ui_modules.bidi_text import BidiCanvasText


def center_window(window, parent=None, min_w=None, min_h=None):
    """
    Universally centers any Toplevel window on screen or relative to its parent window.
    Ensures windows never open in screen corners or off-screen, and never clip their content.
    """
    try:
        window.update_idletasks()
        req_w = window.winfo_reqwidth()
        req_h = window.winfo_reqheight()

        w = 0
        h = 0
        geom = window.geometry()
        if geom and "x" in geom:
            try:
                size_part = geom.split("+")[0]
                wh = size_part.split("x")
                if len(wh) == 2:
                    w = int(wh[0])
                    h = int(wh[1])
            except Exception:
                pass

        if req_w > w:
            w = req_w
        if req_h > h:
            h = req_h

        if min_w and w < min_w:
            w = min_w
        if min_h and h < min_h:
            h = min_h

        w = max(440, w + 12)
        h = max(180, h + 10)

        # Determine target parent bounds
        top_parent = parent.winfo_toplevel() if (parent and hasattr(parent, "winfo_toplevel")) else parent
        if top_parent and hasattr(top_parent, "winfo_rootx") and hasattr(top_parent, "winfo_width"):
            try:
                top_parent.update_idletasks()
                pw = top_parent.winfo_width()
                ph = top_parent.winfo_height()
                px = top_parent.winfo_rootx()
                py = top_parent.winfo_rooty()
                if pw > 150 and ph > 150:
                    x = px + max(0, (pw - w) // 2)
                    y = py + max(0, (ph - h) // 2)
                else:
                    sw = window.winfo_screenwidth()
                    sh = window.winfo_screenheight()
                    x = max(0, (sw - w) // 2)
                    y = max(0, (sh - h) // 2)
            except Exception:
                sw = window.winfo_screenwidth()
                sh = window.winfo_screenheight()
                x = max(0, (sw - w) // 2)
                y = max(0, (sh - h) // 2)
        else:
            sw = window.winfo_screenwidth()
            sh = window.winfo_screenheight()
            x = max(0, (sw - w) // 2)
            y = max(0, (sh - h) // 2)

        sw = window.winfo_screenwidth()
        sh = window.winfo_screenheight()
        x = max(10, min(sw - w - 10, x))
        y = max(10, min(sh - h - 40, y))

        window.geometry(f"{w}x{h}+{x}+{y}")
    except Exception:
        pass


def _resolve_is_dark(parent) -> bool:
    try:
        for obj in (parent, parent.winfo_toplevel() if (parent and hasattr(parent, "winfo_toplevel")) else None):
            if obj is not None and hasattr(obj, "theme_var"):
                return obj.theme_var.get() == "dark"
            app_ref = getattr(obj, "app", None) if obj is not None else None
            if app_ref is not None and hasattr(app_ref, "theme_var"):
                return app_ref.theme_var.get() == "dark"
    except Exception:
        pass
    return True


def _dialog_palette(is_dark: bool) -> dict:
    if is_dark:
        return {
            "bg": "#161920",
            "hdr_bg": "#0d1117",
            "hdr_border": "#30363d",
            "fg": "#f0f6fc",
            "body_fg": "#c9d1d9",
            "box_bg": "#1c2128",
            "entry_bg": "#0d1117",
            "entry_fg": "#ffffff",
            "entry_border": "#30363d",
            "placeholder_fg": "#6e7681",
            "cancel_bg": "#21262d",
            "cancel_fg": "#c9d1d9",
            "cancel_active": "#30363d",
            "cancel_active_fg": "#ffffff",
            "accent_info": "#58a6ff",
            "accent_warn": "#d29922",
            "accent_err": "#f85149",
            "accent_ok": "#3fb950",
        }
    return {
        "bg": "#f5f6f8",
        "hdr_bg": "#e8ecf2",
        "hdr_border": "#d0d7de",
        "fg": "#1f2328",
        "body_fg": "#24292f",
        "box_bg": "#ffffff",
        "entry_bg": "#ffffff",
        "entry_fg": "#1f2328",
        "entry_border": "#b8c0cc",
        "placeholder_fg": "#6e7781",
        "cancel_bg": "#e4e8ee",
        "cancel_fg": "#1f2328",
        "cancel_active": "#d0d7de",
        "cancel_active_fg": "#1f2328",
        "accent_info": "#0969da",
        "accent_warn": "#9a6700",
        "accent_err": "#cf222e",
        "accent_ok": "#1a7f37",
    }


def _apply_dwm_now(win, parent, top_parent, is_dark: bool):
    for obj in (parent, top_parent, getattr(parent, "app", None)):
        if obj is not None and hasattr(obj, "_set_window_immersive_dark_mode"):
            try:
                obj._set_window_immersive_dark_mode(win, is_dark)
                return
            except Exception:
                pass


class ModernPromptDialog(tk.Toplevel):
    """
    A full DaVinci themed modal input prompt with Arabic RTL support (BidiCanvasText).
    """

    def __init__(
        self,
        parent,
        title: str = "إدخال نص",
        prompt: str = "أدخل النص:",
        initial_value: str = "",
        placeholder: str = "",
        icon: str = "✏️",
        is_ar: bool = True,
        width: int = 540,
        height: int = 230,
    ):
        top_parent = parent.winfo_toplevel() if (parent and hasattr(parent, "winfo_toplevel")) else parent
        super().__init__(top_parent)
        self.withdraw()
        self.parent = top_parent
        self.is_ar = is_ar
        self.is_dark = _resolve_is_dark(parent)
        self._pal = _dialog_palette(self.is_dark)
        self.result: Optional[str] = None

        self.title(f"{icon} {title}")
        self.geometry(f"{width}x{height}")
        self.minsize(440, 200)
        self.configure(bg=self._pal["bg"])
        self.transient(top_parent)

        # Immersive theme & title bar
        if hasattr(parent, "_apply_theme_to_toplevel"):
            parent._apply_theme_to_toplevel(self)
        elif top_parent and hasattr(top_parent, "_apply_theme_to_toplevel"):
            top_parent._apply_theme_to_toplevel(self)

        self._build_ui(title, prompt, initial_value, placeholder, icon)

        # Center on parent window
        center_window(self, parent=top_parent, min_w=width, min_h=height)
        self.deiconify()
        _apply_dwm_now(self, parent, top_parent, self.is_dark)

        self.protocol("WM_DELETE_WINDOW", self._on_cancel)
        self.bind("<Escape>", lambda _e: self._on_cancel())

        # Modal grab
        self.grab_set()
        self.entry.focus_set()
        self.wait_window(self)

    def _build_ui(self, title, prompt, initial_value, placeholder, icon):
        p = self._pal
        # Header banner
        hdr = tk.Frame(self, bg=p["hdr_bg"], padx=16, pady=10, highlightthickness=1, highlightbackground=p["hdr_border"])
        hdr.pack(fill="x")

        lbl_t = tk.Label(
            hdr,
            text=f"{icon}  {title}",
            font=("Segoe UI", 11, "bold"),
            bg=p["hdr_bg"],
            fg=p["accent_info"],
        )
        lbl_t.pack(anchor="e" if self.is_ar else "w")

        # Body container
        body = tk.Frame(self, bg=p["bg"], padx=18, pady=12)
        body.pack(fill="both", expand=True)

        lbl_p = tk.Label(
            body,
            text=prompt,
            font=("Segoe UI", 9),
            bg=p["bg"],
            fg=p["body_fg"],
        )
        lbl_p.pack(anchor="e" if self.is_ar else "w", pady=(0, 6))

        # Modern BidiCanvasText (single line)
        self.entry = BidiCanvasText(
            body,
            height=1,
            single_line=True,
            placeholder=placeholder or prompt,
            placeholder_fg=p["placeholder_fg"],
            bg=p["entry_bg"],
            fg=p["entry_fg"],
            insertbackground=p["accent_info"],
            selectbackground="#1f6feb" if self.is_dark else "#0078d7",
            selectforeground="#ffffff",
            relief="solid",
            bd=1,
            highlightthickness=1,
            highlightbackground=p["entry_border"],
            highlightcolor=p["accent_info"],
            font=("Segoe UI", 10),
            padx=8,
            pady=5,
        )
        self.entry.pack(fill="x", pady=(0, 10))

        if initial_value:
            self.entry.set_text(str(initial_value))
            # Pre-select all text so typing immediately replaces, or arrow navigates cleanly
            self.entry.sel_anchor = (0, 0)
            self.entry.cur_line = 0
            self.entry.cur_col = len(self.entry.lines[0])
            self.entry._redraw()

        # Handle Enter key in single_line BidiCanvasText
        self.entry.bind("Return", lambda _e: self._on_confirm())
        self.bind("<Return>", lambda _e: self._on_confirm())

        # Action Buttons footer
        btn_bar = tk.Frame(body, bg=p["bg"])
        btn_bar.pack(fill="x", side="bottom")

        btn_ok = tk.Button(
            btn_bar,
            text="✓ " + ("تأكيد وحفظ" if self.is_ar else "Confirm"),
            command=self._on_confirm,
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
        btn_ok.pack(side="left" if not self.is_ar else "right", padx=(0, 8) if not self.is_ar else (8, 0))

        btn_cancel = tk.Button(
            btn_bar,
            text="✕ " + ("إلغاء" if self.is_ar else "Cancel"),
            command=self._on_cancel,
            bg=p["cancel_bg"],
            fg=p["cancel_fg"],
            activebackground=p["cancel_active"],
            activeforeground=p["cancel_active_fg"],
            font=("Segoe UI", 9),
            relief="flat",
            padx=12,
            pady=4,
            cursor="hand2",
        )
        btn_cancel.pack(side="left" if not self.is_ar else "right")

    def _on_confirm(self):
        val = self.entry.get().strip()
        self.result = val
        self.destroy()

    def _on_cancel(self):
        self.result = None
        self.destroy()


class ModernConfirmDialog(tk.Toplevel):
    """
    A full DaVinci themed modal confirmation dialog (replaces messagebox.askyesno).
    Features immersive title bar, professional RTL/BiDi Arabic typography,
    and distinct Danger/Primary styling.
    """

    def __init__(
        self,
        parent,
        title: str = "تأكيد",
        message: str = "",
        is_ar: bool = True,
        confirm_text: Optional[str] = None,
        cancel_text: Optional[str] = None,
        is_danger: bool = False,
        icon: str = "❓",
        width: int = 540,
        height: Optional[int] = None,
    ):
        top_parent = parent.winfo_toplevel() if (parent and hasattr(parent, "winfo_toplevel")) else parent
        super().__init__(top_parent)
        self.withdraw()
        self.parent = top_parent
        self.is_ar = is_ar
        self.is_dark = _resolve_is_dark(parent)
        self._pal = _dialog_palette(self.is_dark)
        self.result: bool = False

        self.title(f"{icon} {title}")
        self.configure(bg=self._pal["bg"])
        self.transient(top_parent)

        if hasattr(parent, "_apply_theme_to_toplevel"):
            parent._apply_theme_to_toplevel(self)
        elif top_parent and hasattr(top_parent, "_apply_theme_to_toplevel"):
            top_parent._apply_theme_to_toplevel(self)

        self._build_ui(title, message, confirm_text, cancel_text, is_danger, icon)

        # Dynamically calculate required window bounds so nothing is ever clipped:
        self.update_idletasks()
        req_w = max(width, self.winfo_reqwidth() + 20)
        line_count = len(str(message).splitlines())
        calc_h = max(240, 150 + line_count * 24)
        req_h = max(calc_h, self.winfo_reqheight() + 15)
        if height is not None:
            req_h = max(height, req_h)

        self.geometry(f"{req_w}x{req_h}")
        self.minsize(440, 200)
        center_window(self, parent=top_parent, min_w=req_w, min_h=req_h)
        self.deiconify()
        _apply_dwm_now(self, parent, top_parent, self.is_dark)

        self.protocol("WM_DELETE_WINDOW", self._on_cancel)
        self.bind("<Escape>", lambda _e: self._on_cancel())
        self.bind("<Return>", lambda _e: self._on_confirm())

        self.grab_set()
        self.wait_window(self)

    def _build_ui(self, title, message, confirm_text, cancel_text, is_danger, icon):
        p = self._pal
        hdr_fg = p["accent_err"] if is_danger else p["accent_info"]
        hdr = tk.Frame(self, bg=p["hdr_bg"], padx=18, pady=10, highlightthickness=1, highlightbackground=p["hdr_border"])
        hdr.pack(fill="x")

        lbl_t = tk.Label(
            hdr,
            text=f"{icon}  {title}",
            font=("Segoe UI", 11, "bold"),
            bg=p["hdr_bg"],
            fg=hdr_fg,
        )
        lbl_t.pack(anchor="e" if self.is_ar else "w")

        body = tk.Frame(self, bg=p["bg"], padx=22, pady=16)
        body.pack(fill="both", expand=True)

        # 1. ALWAYS PACK ACTION BUTTONS TO THE BOTTOM FIRST SO THEY CAN NEVER BE CLIPPED!
        btn_bar = tk.Frame(body, bg=p["bg"])
        btn_bar.pack(fill="x", side="bottom", pady=(14, 0))

        if confirm_text is None:
            confirm_text = ("إيقاف وإغلاق" if is_danger else "نعم") if self.is_ar else ("Stop & Exit" if is_danger else "Yes")
        if cancel_text is None:
            cancel_text = ("متابعة العمل" if is_danger else "إلغاء") if self.is_ar else ("Keep Running" if is_danger else "Cancel")

        btn_ok = tk.Button(
            btn_bar,
            text=f"✓ {confirm_text}",
            command=self._on_confirm,
            bg="#dc2626" if is_danger else "#1f6feb",
            fg="#ffffff",
            activebackground="#b91c1c" if is_danger else "#388bfd",
            activeforeground="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=18,
            pady=6,
            cursor="hand2",
        )
        btn_ok.pack(side="left" if not self.is_ar else "right", padx=(0, 10) if not self.is_ar else (10, 0))

        btn_cancel = tk.Button(
            btn_bar,
            text=f"✕ {cancel_text}",
            command=self._on_cancel,
            bg=p["cancel_bg"],
            fg=p["cancel_fg"],
            activebackground=p["cancel_active"],
            activeforeground=p["cancel_active_fg"],
            font=("Segoe UI", 9),
            relief="flat",
            padx=16,
            pady=6,
            cursor="hand2",
        )
        btn_cancel.pack(side="left" if not self.is_ar else "right")
        btn_cancel.focus_set()

        # 2. PACK MESSAGE IN REMAINING SPACE
        msg_frame = tk.Frame(body, bg=p["bg"])
        msg_frame.pack(fill="both", expand=True)

        lines = str(message).splitlines()
        if len(lines) > 9:
            txt_box = tk.Text(
                msg_frame,
                font=("Segoe UI", 10),
                bg=p["box_bg"],
                fg=p["fg"],
                wrap="word",
                height=min(12, max(6, len(lines))),
                relief="flat",
                padx=10,
                pady=8,
            )
            txt_box.insert("1.0", message)
            txt_box.configure(state="disabled")
            txt_box.pack(fill="both", expand=True)
        else:
            lbl_msg = tk.Label(
                msg_frame,
                text=message,
                font=("Segoe UI", 10),
                bg=p["bg"],
                fg=p["fg"],
                justify="right" if self.is_ar else "left",
                wraplength=480,
            )
            lbl_msg.pack(anchor="e" if self.is_ar else "w", fill="both", expand=True)

    def _on_confirm(self):
        self.result = True
        self.destroy()

    def _on_cancel(self):
        self.result = False
        self.destroy()


def _normalize_modal_args(first_arg=None, second_arg=None, third_arg=None, **kwargs):
    parent = None
    title = ""
    message = ""

    # Check if first_arg is a Tk widget/window
    if first_arg is not None and (hasattr(first_arg, "winfo_toplevel") or hasattr(first_arg, "tk") or hasattr(first_arg, "winfo_exists")):
        parent = first_arg
        title = second_arg if second_arg is not None else kwargs.pop("title", "")
        message = third_arg if third_arg is not None else kwargs.pop("message", "")
    else:
        # Standard messagebox style: first_arg is title, second_arg is message
        title = first_arg if first_arg is not None else kwargs.pop("title", "")
        message = second_arg if second_arg is not None else kwargs.pop("message", "")
        parent = third_arg if third_arg is not None else kwargs.pop("parent", None)

    if parent is None:
        parent = kwargs.pop("parent", None) or getattr(tk, "_default_root", None)

    # Determine is_ar
    is_ar = kwargs.pop("is_ar", None)
    if is_ar is None:
        if hasattr(parent, "_is_ar") and callable(parent._is_ar):
            try:
                is_ar = bool(parent._is_ar())
            except Exception:
                is_ar = None
        elif hasattr(parent, "language_var"):
            try:
                is_ar = (parent.language_var.get() == "العربية")
            except Exception:
                is_ar = None

    if is_ar is None:
        combined = str(title) + " " + str(message)
        is_ar = any("\u0600" <= c <= "\u06FF" for c in combined)

    return parent, str(title), str(message), bool(is_ar), kwargs


def modern_askyesno(
    parent=None,
    title: Optional[str] = None,
    message: Optional[str] = None,
    is_ar: Optional[bool] = None,
    confirm_text: Optional[str] = None,
    cancel_text: Optional[str] = None,
    is_danger: bool = False,
    icon: str = "❓",
    **kwargs,
) -> bool:
    """
    Displays a centered, dark-mode confirmation modal dialog.
    Returns True if confirmed, False otherwise.
    Compatible with both (parent, title, message) and (title, message, parent=...).
    """
    if "is_ar" not in kwargs and is_ar is not None:
        kwargs["is_ar"] = is_ar
    actual_parent, actual_title, actual_message, det_is_ar, extra_kw = _normalize_modal_args(parent, title, message, **kwargs)
    c_txt = confirm_text or extra_kw.pop("confirm_text", None) or ("نعم" if det_is_ar else "Yes")
    k_txt = cancel_text or extra_kw.pop("cancel_text", None) or ("لا" if det_is_ar else "No")
    dlg = ModernConfirmDialog(
        parent=actual_parent,
        title=actual_title or ("تأكيد" if det_is_ar else "Confirm"),
        message=actual_message,
        is_ar=det_is_ar,
        confirm_text=c_txt,
        cancel_text=k_txt,
        is_danger=is_danger or extra_kw.pop("is_danger", False),
        icon=icon or extra_kw.pop("icon", "❓"),
    )
    return bool(dlg.result)


def ask_modern_string(parent, title: str, prompt: str, initial_value: str = "", placeholder: str = "", icon: str = "✏️", is_ar: Optional[bool] = None) -> Optional[str]:
    """
    Displays a centered, dark-mode, BiDi-supported input prompt modal dialog.
    Returns the entered string, or None if the user cancelled.
    """
    if is_ar is None:
        if hasattr(parent, "_is_ar"):
            is_ar = bool(parent._is_ar())
        elif hasattr(parent, "language_var"):
            is_ar = (parent.language_var.get() == "العربية")
        else:
            is_ar = True
    dlg = ModernPromptDialog(
        parent=parent,
        title=title,
        prompt=prompt,
        initial_value=initial_value,
        placeholder=placeholder,
        icon=icon,
        is_ar=is_ar,
    )
    return dlg.result


class ModernInfoDialog(tk.Toplevel):
    """
    A full DaVinci themed information/alert modal dialog (replaces messagebox.showinfo, showwarning, showerror).
    """

    def __init__(
        self,
        parent,
        title: str = "معلومات",
        message: str = "",
        is_ar: bool = True,
        button_text: Optional[str] = None,
        icon: str = "ℹ️",
        mode: str = "info",  # "info", "success", "warning", "error"
        width: int = 540,
        height: Optional[int] = None,
    ):
        top_parent = parent.winfo_toplevel() if (parent and hasattr(parent, "winfo_toplevel")) else parent
        super().__init__(top_parent)
        self.withdraw()
        self.parent = top_parent
        self.is_ar = is_ar
        self.is_dark = _resolve_is_dark(parent)
        self._pal = _dialog_palette(self.is_dark)
        self.mode = mode

        self.title(f"{icon} {title}")
        self.configure(bg=self._pal["bg"])
        self.transient(top_parent)

        if hasattr(parent, "_apply_theme_to_toplevel"):
            parent._apply_theme_to_toplevel(self)
        elif top_parent and hasattr(top_parent, "_apply_theme_to_toplevel"):
            top_parent._apply_theme_to_toplevel(self)

        self._build_ui(title, message, button_text, icon, mode)

        self.update_idletasks()
        req_w = max(width, self.winfo_reqwidth() + 20)
        line_count = len(str(message).splitlines())
        calc_h = max(220, 140 + line_count * 22)
        req_h = max(calc_h, self.winfo_reqheight() + 15)
        if height is not None:
            req_h = max(height, req_h)

        self.geometry(f"{req_w}x{req_h}")
        self.minsize(440, 180)
        center_window(self, parent=top_parent, min_w=req_w, min_h=req_h)
        self.deiconify()
        _apply_dwm_now(self, parent, top_parent, self.is_dark)

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<Escape>", lambda _e: self._on_close())
        self.bind("<Return>", lambda _e: self._on_close())
        self.bind("<space>", lambda _e: self._on_close())

        self.grab_set()
        self.wait_window(self)

    def _build_ui(self, title, message, button_text, icon, mode):
        p = self._pal
        if mode == "success":
            hdr_fg = p["accent_ok"]
            btn_bg = "#238636"
            btn_active = "#2ea043"
        elif mode == "error":
            hdr_fg = p["accent_err"]
            btn_bg = "#da3633"
            btn_active = "#f85149"
        elif mode == "warning":
            hdr_fg = p["accent_warn"]
            btn_bg = "#1f6feb"
            btn_active = "#388bfd"
        else:
            hdr_fg = p["accent_info"]
            btn_bg = "#1f6feb"
            btn_active = "#388bfd"

        hdr = tk.Frame(self, bg=p["hdr_bg"], padx=18, pady=10, highlightthickness=1, highlightbackground=p["hdr_border"])
        hdr.pack(fill="x")

        lbl_t = tk.Label(
            hdr,
            text=f"{icon}  {title}",
            font=("Segoe UI", 11, "bold"),
            bg=p["hdr_bg"],
            fg=hdr_fg,
        )
        lbl_t.pack(anchor="e" if self.is_ar else "w")

        body = tk.Frame(self, bg=p["bg"], padx=22, pady=16)
        body.pack(fill="both", expand=True)

        # 1. ALWAYS PACK ACTION BUTTON FIRST TO BOTTOM!
        btn_bar = tk.Frame(body, bg=p["bg"])
        btn_bar.pack(fill="x", side="bottom", pady=(14, 0))

        if button_text is None:
            button_text = "حسناً" if self.is_ar else "OK"

        btn_ok = tk.Button(
            btn_bar,
            text=f"✓ {button_text}",
            command=self._on_close,
            bg=btn_bg,
            fg="#ffffff",
            activebackground=btn_active,
            activeforeground="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=20,
            pady=5,
            cursor="hand2",
        )
        btn_ok.pack(side="left" if not self.is_ar else "right")
        btn_ok.focus_set()

        # 2. PACK MESSAGE CONTAINER IN REMAINING SPACE
        msg_frame = tk.Frame(body, bg=p["bg"])
        msg_frame.pack(fill="both", expand=True)

        lines = str(message).splitlines()
        if len(lines) > 8:
            txt_box = tk.Text(
                msg_frame,
                font=("Segoe UI", 10),
                bg=p["box_bg"],
                fg=p["fg"],
                wrap="word",
                height=min(12, max(6, len(lines))),
                relief="flat",
                padx=8,
                pady=6,
            )
            txt_box.insert("1.0", message)
            txt_box.configure(state="disabled")
            txt_box.pack(fill="both", expand=True)
        else:
            lbl_msg = tk.Label(
                msg_frame,
                text=message,
                font=("Segoe UI", 10),
                bg=p["bg"],
                fg=p["fg"],
                justify="right" if self.is_ar else "left",
                wraplength=480,
            )
            lbl_msg.pack(anchor="e" if self.is_ar else "w", fill="both", expand=True)

    def _on_close(self):
        self.destroy()


def modern_showinfo(
    parent=None,
    title: Optional[str] = None,
    message: Optional[str] = None,
    is_ar: Optional[bool] = None,
    button_text: Optional[str] = None,
    icon: str = "ℹ️",
    **kwargs,
):
    """
    Displays a centered, dark-mode info/success dialog.
    Compatible with both (parent, title, message) and (title, message, parent=...).
    """
    if "is_ar" not in kwargs and is_ar is not None:
        kwargs["is_ar"] = is_ar
    actual_parent, actual_title, actual_message, det_is_ar, extra_kw = _normalize_modal_args(parent, title, message, **kwargs)
    b_txt = button_text or extra_kw.pop("button_text", None) or ("حسناً" if det_is_ar else "OK")
    actual_icon = icon or extra_kw.pop("icon", "ℹ️")
    dlg = ModernInfoDialog(
        parent=actual_parent,
        title=actual_title or ("معلومات" if det_is_ar else "Information"),
        message=actual_message,
        is_ar=det_is_ar,
        button_text=b_txt,
        icon=actual_icon,
        mode="info" if actual_icon not in ("🎉", "✅") else "success",
    )
    return "ok"


def modern_showwarning(
    parent=None,
    title: Optional[str] = None,
    message: Optional[str] = None,
    is_ar: Optional[bool] = None,
    button_text: Optional[str] = None,
    icon: str = "⚠️",
    **kwargs,
):
    """
    Displays a centered, dark-mode warning dialog.
    Compatible with both (parent, title, message) and (title, message, parent=...).
    """
    if "is_ar" not in kwargs and is_ar is not None:
        kwargs["is_ar"] = is_ar
    actual_parent, actual_title, actual_message, det_is_ar, extra_kw = _normalize_modal_args(parent, title, message, **kwargs)
    b_txt = button_text or extra_kw.pop("button_text", None) or ("حسناً" if det_is_ar else "OK")
    actual_icon = icon or extra_kw.pop("icon", "⚠️")
    dlg = ModernInfoDialog(
        parent=actual_parent,
        title=actual_title or ("تنبيه" if det_is_ar else "Warning"),
        message=actual_message,
        is_ar=det_is_ar,
        button_text=b_txt,
        icon=actual_icon,
        mode="warning",
    )
    return "ok"


def modern_showerror(
    parent=None,
    title: Optional[str] = None,
    message: Optional[str] = None,
    is_ar: Optional[bool] = None,
    button_text: Optional[str] = None,
    icon: str = "❌",
    **kwargs,
):
    """
    Displays a centered, dark-mode error alert dialog.
    Compatible with both (parent, title, message) and (title, message, parent=...).
    """
    if "is_ar" not in kwargs and is_ar is not None:
        kwargs["is_ar"] = is_ar
    actual_parent, actual_title, actual_message, det_is_ar, extra_kw = _normalize_modal_args(parent, title, message, **kwargs)
    b_txt = button_text or extra_kw.pop("button_text", None) or ("إغلاق" if det_is_ar else "Dismiss")
    actual_icon = icon or extra_kw.pop("icon", "❌")
    dlg = ModernInfoDialog(
        parent=actual_parent,
        title=actual_title or ("خطأ" if det_is_ar else "Error"),
        message=actual_message,
        is_ar=det_is_ar,
        button_text=b_txt,
        icon=actual_icon,
        mode="error",
    )
    return "ok"


def install_modern_messagebox():
    """
    Universally installs modern dark-themed modal dialogs into tkinter.messagebox.
    Any call to messagebox.showinfo, messagebox.showwarning, messagebox.showerror,
    messagebox.askyesno, messagebox.askokcancel, messagebox.askquestion anywhere in
    the application will automatically open the DaVinci Dark Mode dialog.
    """
    try:
        import tkinter.messagebox as mb
        mb.showinfo = modern_showinfo
        mb.showwarning = modern_showwarning
        mb.showerror = modern_showerror
        mb.askyesno = modern_askyesno
        mb.askokcancel = modern_askyesno
        mb.askquestion = lambda *args, **kwargs: "yes" if modern_askyesno(*args, **kwargs) else "no"
    except Exception:
        pass
