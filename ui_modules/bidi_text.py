import tkinter as tk
import tkinter.font as tkfont
import re
from typing import Optional

class BidiCanvasText(tk.Frame):
    """
    A pure-Tkinter multiline text editor designed for Arabic/RTL (and mixed) text.
    Eliminates the Tkinter C-level tkTextDisp chunk-splitting bug that causes words
    to jump and circulate around the insertion cursor.
    """
    def __init__(
        self,
        parent,
        height=3,
        bg="#252b36",
        fg="#ffffff",
        insertbackground="#ffffff",
        selectbackground="#1f6feb",
        selectforeground="#ffffff",
        relief="solid",
        bd=1,
        highlightthickness=1,
        highlightbackground="#3b4455",
        highlightcolor="#58a6ff",
        font=("Segoe UI", 9),
        padx=5,
        pady=4,
        single_line=False,
        placeholder="",
        placeholder_fg="#6e7681",
        is_dark: Optional[bool] = None,
        **kwargs
    ):
        super().__init__(
            parent,
            bg=bg,
            bd=bd,
            relief=relief,
            highlightthickness=highlightthickness,
            highlightbackground=highlightbackground,
            highlightcolor=highlightcolor,
        )
        self.bg = bg
        self.fg = fg
        self.insert_bg = insertbackground
        self.sel_bg = selectbackground
        self.sel_fg = selectforeground
        self._border_col = highlightbackground
        self.font = tkfont.Font(font=font)
        self.line_h = self.font.metrics("linespace") + 4
        self.pad_x = padx
        self.pad_y = pady
        self.single_line = single_line
        self.placeholder = placeholder
        self.placeholder_fg = placeholder_fg
        self.max_display_lines = max(1, height)

        self.lines = [""]
        self.cur_line = 0
        self.cur_col = 0
        self.sel_anchor = None # (line, col)
        
        self._callbacks = []
        self._is_focused = False
        self._blink_visible = True
        self._blink_after_id = None
        self._is_bidi_text = True

        if self.single_line:
            calc_h = max(28, self.line_h + (self.pad_y * 2))
        else:
            calc_h = self.line_h * self.max_display_lines + (self.pad_y * 2)
        self.canvas = tk.Canvas(
            self,
            bg=bg,
            height=calc_h,
            highlightthickness=0,
            bd=0,
        )
        self.canvas._is_bidi_text = True
        self.canvas.pack(fill="both", expand=True)

        self.canvas.bind("<Configure>", self._on_configure)
        self.canvas.bind("<Button-1>", self._on_b1_down)
        self.canvas.bind("<B1-Motion>", self._on_b1_motion)
        self.canvas.bind("<Double-Button-1>", self._on_double_click)
        self.canvas.bind("<Triple-Button-1>", self._on_triple_click)
        self.canvas.bind("<FocusIn>", self._on_focus_in)
        self.canvas.bind("<FocusOut>", self._on_focus_out)

        self.canvas.bind("<Key>", self._on_key)
        self.canvas.bind("<space>", self._on_space)
        self.canvas.bind("<Key-space>", self._on_space)
        self.canvas.bind("<KeyRelease-space>", lambda _e: "break")
        self.canvas.bind("<Left>", self._on_arrow_left)
        self.canvas.bind("<Right>", self._on_arrow_right)
        self.canvas.bind("<Up>", self._on_arrow_up)
        self.canvas.bind("<Down>", self._on_arrow_down)
        self.canvas.bind("<Home>", self._on_home)
        self.canvas.bind("<End>", self._on_end)
        self.canvas.bind("<BackSpace>", self._on_backspace)
        self.canvas.bind("<Delete>", self._on_delete)
        self.canvas.bind("<Return>", self._on_return)

        # Word jumps and selection bindings
        for k in ("<Control-Left>", "<Control-Right>", "<Shift-Left>", "<Shift-Right>",
                  "<Control-Shift-Left>", "<Control-Shift-Right>"):
            self.canvas.bind(k, self._on_nav_mod)

        # Cut / Copy / Paste / Select All shortcuts (English & Arabic keyboards)
        self.canvas.bind("<Control-KeyPress>", self._on_ctrl_key)
        self.canvas.bind("<<Paste>>", lambda _e: self._paste_from_clipboard())
        self.canvas.bind("<<Copy>>", lambda _e: self._copy_to_clipboard())
        self.canvas.bind("<<Cut>>", lambda _e: self._cut_to_clipboard())
        self.bind("<<Paste>>", lambda _e: self._paste_from_clipboard())
        self.bind("<<Copy>>", lambda _e: self._copy_to_clipboard())
        self.bind("<<Cut>>", lambda _e: self._cut_to_clipboard())
        self.canvas.bind("<Button-3>", self._show_context_menu)

        if is_dark is not None:
            self.set_theme(is_dark)
        else:
            try:
                top = parent.winfo_toplevel()
                if hasattr(top, "theme_var"):
                    self.set_theme(top.theme_var.get() == "dark")
            except Exception:
                pass

    @staticmethod
    def _is_arabic(text: str) -> bool:
        if not text:
            return True # default Arabic alignment
        return any(
            "\u0600" <= c <= "\u06ff" or "\u0750" <= c <= "\u077f" or "\u08a0" <= c <= "\u08ff"
            for c in text
        )

    def _on_configure(self, _event=None):
        self._redraw()

    def _on_focus_in(self, _event=None):
        self._is_focused = True
        self._blink_visible = True
        self.configure(highlightbackground=getattr(self, "_focus_col", self.cget("highlightcolor")))
        self._start_blink()
        self._redraw()

    def _on_focus_out(self, _event=None):
        self._is_focused = False
        self._blink_visible = False
        self.configure(highlightbackground=getattr(self, "_border_col", "#3b4455"))
        self._stop_blink()
        self._redraw()
        self._trigger_callbacks("FocusOut")

    def set_theme(self, is_dark: bool):
        if is_dark:
            self.bg = "#1c2128" if getattr(self, "_deep_bg", False) else "#252b36"
            self.fg = "#f0f6fc"
            self.insert_bg = "#58a6ff"
            self.sel_bg = "#1f6feb"
            self.sel_fg = "#ffffff"
            self.placeholder_fg = "#6e7681"
            self._border_col = "#3b4455"
            self._focus_col = "#58a6ff"
            focus_col = "#58a6ff"
        else:
            self.bg = "#ffffff"
            self.fg = "#1f2328"
            self.insert_bg = "#0969da"
            self.sel_bg = "#0078d7"
            self.sel_fg = "#ffffff"
            self.placeholder_fg = "#6e7781"
            self._border_col = "#b8c0cc"
            self._focus_col = "#0969da"
            focus_col = "#0969da"
        try:
            self.configure(
                bg=self.bg,
                highlightbackground=focus_col if self._is_focused else self._border_col,
                highlightcolor=focus_col,
            )
            self.canvas.configure(bg=self.bg)
        except Exception:
            pass
        self._redraw()

    def _start_blink(self):
        self._stop_blink()
        self._blink_loop()

    def _stop_blink(self):
        if self._blink_after_id:
            try:
                self.after_cancel(self._blink_after_id)
            except Exception:
                pass
            self._blink_after_id = None

    def _blink_loop(self):
        if self._is_focused:
            self._blink_visible = not self._blink_visible
            self._draw_cursor_only()
            self._blink_after_id = self.after(500, self._blink_loop)

    def _draw_cursor_only(self):
        self.canvas.delete("cursor_item")
        if not self._is_focused or not self._blink_visible:
            return
        w = max(20, self.canvas.winfo_width())
        line_idx = self.cur_line
        col_idx = self.cur_col
        line_txt = self.lines[line_idx] if line_idx < len(self.lines) else ""
        is_ar = self._is_arabic(line_txt)

        sub_txt = line_txt[:col_idx]
        sub_w = self.font.measure(sub_txt)

        if is_ar:
            cur_x = w - self.pad_x - sub_w
        else:
            cur_x = self.pad_x + sub_w

        cur_y1 = self.pad_y + line_idx * self.line_h + 2
        cur_y2 = cur_y1 + self.font.metrics("linespace")
        self.canvas.create_line(
            cur_x, cur_y1, cur_x, cur_y2,
            fill=self.insert_bg, width=2, tags="cursor_item"
        )

    def _redraw(self):
        self.canvas.delete("all")
        w = max(20, self.canvas.winfo_width())
        
        # Calculate normalized selection range
        sel_range = self._get_normalized_selection()

        # Draw placeholder if empty and not focused
        is_empty = (not self.lines) or (len(self.lines) == 1 and not self.lines[0])
        if not self._is_focused and is_empty and getattr(self, "placeholder", ""):
            ph = self.placeholder
            ph_ar = self._is_arabic(ph)
            tx = (w - self.pad_x) if ph_ar else self.pad_x
            anchor = "e" if ph_ar else "w"
            y_center = self.pad_y + (self.line_h // 2)
            self.canvas.create_text(
                tx, y_center,
                text=ph,
                font=self.font,
                fill=getattr(self, "placeholder_fg", "#6e7681"),
                anchor=anchor,
                tags="placeholder_item"
            )

        for idx, line in enumerate(self.lines):
            is_ar = self._is_arabic(line)
            y = self.pad_y + idx * self.line_h

            # Draw selection highlight if this line has selection
            if sel_range:
                (s_l, s_c), (e_l, e_c) = sel_range
                if s_l <= idx <= e_l:
                    c_start = s_c if idx == s_l else 0
                    c_end = e_c if idx == e_l else len(line)
                    if c_start < c_end:
                        txt_before = line[:c_start]
                        txt_sel = line[c_start:c_end]
                        w_before = self.font.measure(txt_before)
                        w_sel = self.font.measure(txt_sel)
                        if is_ar:
                            rx = w - self.pad_x - w_before
                            lx = rx - w_sel
                        else:
                            lx = self.pad_x + w_before
                            rx = lx + w_sel
                        sy1 = self.pad_y + idx * self.line_h + 1
                        sy2 = sy1 + self.line_h - 2
                        self.canvas.create_rectangle(
                            lx, sy1, rx, sy2,
                            fill=self.sel_bg, outline="", tags="sel_item"
                        )

            # Draw the whole line in ONE call: prevents any Uniscribe splitting
            if is_ar:
                anchor = "e"
                tx = w - self.pad_x
            else:
                anchor = "w"
                tx = self.pad_x

            y_center = self.pad_y + idx * self.line_h + (self.line_h // 2)
            self.canvas.create_text(
                tx, y_center,
                text=line,
                font=self.font,
                fill=self.fg,
                anchor=anchor,
                tags="text_item"
            )

        self._draw_cursor_only()

    def _get_normalized_selection(self):
        if not self.sel_anchor:
            return None
        cur = (self.cur_line, self.cur_col)
        anc = self.sel_anchor
        if cur == anc:
            return None
        if cur < anc:
            return cur, anc
        return anc, cur

    def _clear_selection(self):
        self.sel_anchor = None

    def _delete_selection(self):
        sel = self._get_normalized_selection()
        if not sel:
            return False
        (s_l, s_c), (e_l, e_c) = sel
        if s_l == e_l:
            line = self.lines[s_l]
            self.lines[s_l] = line[:s_c] + line[e_c:]
        else:
            first_part = self.lines[s_l][:s_c]
            last_part = self.lines[e_l][e_c:]
            self.lines[s_l] = first_part + last_part
            del self.lines[s_l + 1:e_l + 1]
        self.cur_line = s_l
        self.cur_col = s_c
        self.sel_anchor = None
        self._redraw()
        self._trigger_callbacks("KeyRelease")
        return True

    def _trigger_callbacks(self, event_type="KeyRelease"):
        for cb in list(self._callbacks):
            try:
                cb(None)
            except Exception:
                pass

    # --- Mouse interaction ---
    def _resolve_mouse_coords(self, event):
        w = max(20, self.canvas.winfo_width())
        clicked_line = max(0, min(len(self.lines) - 1, max(0, event.y - self.pad_y) // self.line_h))
        line_txt = self.lines[clicked_line]
        if not line_txt:
            return clicked_line, 0
        is_ar = self._is_arabic(line_txt)

        if is_ar:
            if event.x >= (w - self.pad_x - 2):
                return clicked_line, 0
            offset_from_anchor = max(0, (w - self.pad_x) - event.x)
        else:
            if event.x <= (self.pad_x + 2):
                return clicked_line, 0
            offset_from_anchor = max(0, event.x - self.pad_x)

        total_line_w = self.font.measure(line_txt)
        if offset_from_anchor >= total_line_w:
            return clicked_line, len(line_txt)

        # Find character boundary where click landed
        prev_w = 0
        for c in range(1, len(line_txt) + 1):
            curr_w = self.font.measure(line_txt[:c])
            char_mid = (prev_w + curr_w) / 2.0
            if offset_from_anchor <= char_mid:
                return clicked_line, c - 1
            elif offset_from_anchor <= curr_w:
                return clicked_line, c
            prev_w = curr_w
        return clicked_line, len(line_txt)

    def _on_b1_down(self, event):
        self.canvas.focus_set()
        l, c = self._resolve_mouse_coords(event)
        self.cur_line = l
        self.cur_col = c
        self.sel_anchor = (l, c)
        self._blink_visible = True
        self._redraw()

    def _on_b1_motion(self, event):
        l, c = self._resolve_mouse_coords(event)
        self.cur_line = l
        self.cur_col = c
        self._blink_visible = True
        self._redraw()

    def _on_double_click(self, event):
        l, c = self._resolve_mouse_coords(event)
        line = self.lines[l]
        if not line:
            return
        c = min(c, len(line) - 1)
        # Find word boundaries
        start = c
        while start > 0 and not line[start - 1].isspace():
            start -= 1
        end = c
        while end < len(line) and not line[end].isspace():
            end += 1
        self.cur_line = l
        self.cur_col = end
        self.sel_anchor = (l, start)
        self._redraw()

    def _on_triple_click(self, event):
        l, _c = self._resolve_mouse_coords(event)
        self.cur_line = l
        self.cur_col = len(self.lines[l])
        self.sel_anchor = (l, 0)
        self._redraw()

    # --- Keyboard interaction ---
    def _on_space(self, _event=None):
        self._delete_selection()
        line = self.lines[self.cur_line]
        self.lines[self.cur_line] = line[:self.cur_col] + " " + line[self.cur_col:]
        self.cur_col += 1
        self.sel_anchor = None
        self._blink_visible = True
        self._redraw()
        self._trigger_callbacks("KeyRelease")
        return "break"

    def _on_key(self, event):
        if not event.char or (len(event.char) == 1 and ord(event.char) < 32):
            return
        if event.char == " " or (getattr(event, "keysym", "").lower() == "space"):
            return self._on_space(event)
        # If text is selected, replace it
        self._delete_selection()
        line = self.lines[self.cur_line]
        ch = event.char
        self.lines[self.cur_line] = line[:self.cur_col] + ch + line[self.cur_col:]
        self.cur_col += len(ch)
        self.sel_anchor = None
        self._blink_visible = True
        self._redraw()
        self._trigger_callbacks("KeyRelease")
        return "break"

    def _on_return(self, _event=None):
        if getattr(self, "single_line", False):
            self._trigger_callbacks("Return")
            return "break"
        self._delete_selection()
        line = self.lines[self.cur_line]
        left = line[:self.cur_col]
        right = line[self.cur_col:]
        self.lines[self.cur_line] = left
        self.lines.insert(self.cur_line + 1, right)
        self.cur_line += 1
        self.cur_col = 0
        self.sel_anchor = None
        self._blink_visible = True
        self._redraw()
        self._trigger_callbacks("KeyRelease")
        return "break"

    def _on_backspace(self, event=None):
        if self._delete_selection():
            return "break"
        is_ctrl = bool(event and (getattr(event, "state", 0) & 0x0004))
        if is_ctrl:
            line = self.lines[self.cur_line]
            is_ar = self._is_arabic(line)
            c = self.cur_col
            if is_ar:
                w_end = c
                while w_end < len(line) and line[w_end].isspace():
                    w_end += 1
                while w_end < len(line) and not line[w_end].isspace():
                    w_end += 1
                self.lines[self.cur_line] = line[:c] + line[w_end:]
            else:
                w_start = c
                while w_start > 0 and line[w_start - 1].isspace():
                    w_start -= 1
                while w_start > 0 and not line[w_start - 1].isspace():
                    w_start -= 1
                self.lines[self.cur_line] = line[:w_start] + line[c:]
                self.cur_col = w_start
            self._blink_visible = True
            self._redraw()
            self._trigger_callbacks("KeyRelease")
            return "break"
        if self.cur_col > 0:
            line = self.lines[self.cur_line]
            self.lines[self.cur_line] = line[:self.cur_col - 1] + line[self.cur_col:]
            self.cur_col -= 1
            self._blink_visible = True
            self._redraw()
            self._trigger_callbacks("KeyRelease")
        elif self.cur_line > 0:
            prev_line = self.lines[self.cur_line - 1]
            curr_line = self.lines[self.cur_line]
            prev_len = len(prev_line)
            self.lines[self.cur_line - 1] = prev_line + curr_line
            self.lines.pop(self.cur_line)
            self.cur_line -= 1
            self.cur_col = prev_len
            self._blink_visible = True
            self._redraw()
            self._trigger_callbacks("KeyRelease")
        return "break"

    def _on_delete(self, _event=None):
        if self._delete_selection():
            return "break"
        line = self.lines[self.cur_line]
        if self.cur_col < len(line):
            self.lines[self.cur_line] = line[:self.cur_col] + line[self.cur_col + 1:]
            self._blink_visible = True
            self._redraw()
            self._trigger_callbacks("KeyRelease")
        elif self.cur_line < len(self.lines) - 1:
            next_line = self.lines[self.cur_line + 1]
            self.lines[self.cur_line] = line + next_line
            self.lines.pop(self.cur_line + 1)
            self._blink_visible = True
            self._redraw()
            self._trigger_callbacks("KeyRelease")
        return "break"

    def _on_arrow_left(self, event):
        is_shift = bool(event.state & 0x0001)
        if is_shift and not self.sel_anchor:
            self.sel_anchor = (self.cur_line, self.cur_col)
        elif not is_shift:
            self.sel_anchor = None

        line = self.lines[self.cur_line]
        is_ar = self._is_arabic(line)
        # In Arabic RTL, moving Left visually means moving to next char (cur_col + 1)
        if is_ar:
            if self.cur_col < len(line):
                self.cur_col += 1
            elif self.cur_line < len(self.lines) - 1:
                self.cur_line += 1
                self.cur_col = 0
        else:
            if self.cur_col > 0:
                self.cur_col -= 1
            elif self.cur_line > 0:
                self.cur_line -= 1
                self.cur_col = len(self.lines[self.cur_line])

        self._blink_visible = True
        self._redraw()
        return "break"

    def _on_arrow_right(self, event):
        is_shift = bool(event.state & 0x0001)
        if is_shift and not self.sel_anchor:
            self.sel_anchor = (self.cur_line, self.cur_col)
        elif not is_shift:
            self.sel_anchor = None

        line = self.lines[self.cur_line]
        is_ar = self._is_arabic(line)
        # In Arabic RTL, moving Right visually means moving to prev char (cur_col - 1)
        if is_ar:
            if self.cur_col > 0:
                self.cur_col -= 1
            elif self.cur_line > 0:
                self.cur_line -= 1
                self.cur_col = len(self.lines[self.cur_line])
        else:
            if self.cur_col < len(line):
                self.cur_col += 1
            elif self.cur_line < len(self.lines) - 1:
                self.cur_line += 1
                self.cur_col = 0

        self._blink_visible = True
        self._redraw()
        return "break"

    def _on_arrow_up(self, event):
        is_shift = bool(event.state & 0x0001)
        if is_shift and not self.sel_anchor:
            self.sel_anchor = (self.cur_line, self.cur_col)
        elif not is_shift:
            self.sel_anchor = None

        if getattr(self, "single_line", False):
            self.cur_col = 0
        elif self.cur_line > 0:
            self.cur_line -= 1
            self.cur_col = min(self.cur_col, len(self.lines[self.cur_line]))
        self._blink_visible = True
        self._redraw()
        return "break"

    def _on_arrow_down(self, event):
        is_shift = bool(event.state & 0x0001)
        if is_shift and not self.sel_anchor:
            self.sel_anchor = (self.cur_line, self.cur_col)
        elif not is_shift:
            self.sel_anchor = None

        if getattr(self, "single_line", False):
            self.cur_col = len(self.lines[0]) if self.lines else 0
        elif self.cur_line < len(self.lines) - 1:
            self.cur_line += 1
            self.cur_col = min(self.cur_col, len(self.lines[self.cur_line]))
        self._blink_visible = True
        self._redraw()
        return "break"

    def _on_home(self, event):
        is_shift = bool(event.state & 0x0001)
        if is_shift and not self.sel_anchor:
            self.sel_anchor = (self.cur_line, self.cur_col)
        elif not is_shift:
            self.sel_anchor = None
        self.cur_col = 0
        self._blink_visible = True
        self._redraw()
        return "break"

    def _on_end(self, event):
        is_shift = bool(event.state & 0x0001)
        if is_shift and not self.sel_anchor:
            self.sel_anchor = (self.cur_line, self.cur_col)
        elif not is_shift:
            self.sel_anchor = None
        self.cur_col = len(self.lines[self.cur_line])
        self._blink_visible = True
        self._redraw()
        return "break"

    def _on_nav_mod(self, event):
        is_shift = bool(event.state & 0x0001)
        is_ctrl = bool(event.state & 0x0004)
        if is_shift and not self.sel_anchor:
            self.sel_anchor = (self.cur_line, self.cur_col)
        elif not is_shift:
            self.sel_anchor = None

        line = self.lines[self.cur_line]
        is_ar = self._is_arabic(line)

        if "Left" in event.keysym:
            if is_ctrl:
                # Jump next word
                if is_ar:
                    # Move forward through word to next start
                    c = self.cur_col
                    while c < len(line) and not line[c].isspace():
                        c += 1
                    while c < len(line) and line[c].isspace():
                        c += 1
                    self.cur_col = c
                else:
                    c = self.cur_col
                    while c > 0 and line[c - 1].isspace():
                        c -= 1
                    while c > 0 and not line[c - 1].isspace():
                        c -= 1
                    self.cur_col = c
            else:
                return self._on_arrow_left(event)
        elif "Right" in event.keysym:
            if is_ctrl:
                if is_ar:
                    c = self.cur_col
                    while c > 0 and line[c - 1].isspace():
                        c -= 1
                    while c > 0 and not line[c - 1].isspace():
                        c -= 1
                    self.cur_col = c
                else:
                    c = self.cur_col
                    while c < len(line) and not line[c].isspace():
                        c += 1
                    while c < len(line) and line[c].isspace():
                        c += 1
                    self.cur_col = c
            else:
                return self._on_arrow_right(event)

        self._blink_visible = True
        self._redraw()
        return "break"

    def select_all(self):
        """Selects all text content across all lines."""
        if not self.lines:
            return
        self.sel_anchor = (0, 0)
        self.cur_line = len(self.lines) - 1
        self.cur_col = len(self.lines[-1])
        self._blink_visible = True
        self._redraw()

    def _show_context_menu(self, event):
        """Displays rich right-click context menu (Cut, Copy, Paste, Select All)."""
        try:
            self.canvas.focus_set()
        except Exception:
            pass
        menu = tk.Menu(self.canvas, tearoff=0)
        has_sel = bool(self._get_normalized_selection())
        has_clip = False
        try:
            has_clip = bool(self.clipboard_get())
        except Exception:
            has_clip = False

        full_text = self.get()
        is_ar = self._is_arabic(full_text)

        menu.add_command(
            label="✂️ " + ("قص (Ctrl+X)" if is_ar else "Cut (Ctrl+X)"),
            command=self._cut_to_clipboard,
            state="normal" if has_sel else "disabled",
        )
        menu.add_command(
            label="📋 " + ("نسخ (Ctrl+C)" if is_ar else "Copy (Ctrl+C)"),
            command=self._copy_to_clipboard,
            state="normal" if has_sel else "disabled",
        )
        menu.add_command(
            label="📌 " + ("لصق (Ctrl+V)" if is_ar else "Paste (Ctrl+V)"),
            command=self._paste_from_clipboard,
            state="normal" if has_clip else "disabled",
        )
        menu.add_separator()
        menu.add_command(
            label="⚡ " + ("تحديد الكل (Ctrl+A)" if is_ar else "Select All (Ctrl+A)"),
            command=self.select_all,
        )
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _on_ctrl_key(self, event):
        kc = getattr(event, "keycode", 0)
        sym = getattr(event, "keysym", "").lower()
        char = getattr(event, "char", "")
        # Select All (Ctrl+A): keycode 65 on Windows, or keysym 'a', or ASCII '\x01', or Arabic sheen
        if kc == 65 or sym in ('a', 'arabic_sheen', 'sheen') or char == '\x01':
            self.select_all()
            return "break"
        # Copy (Ctrl+C): keycode 67 on Windows, or keysym 'c', or ASCII '\x03', or Arabic hamza / waw
        elif kc == 67 or sym in ('c', 'arabic_hamza', 'hamza', 'arabic_hamzaup', 'arabic_waw', 'waw') or char == '\x03':
            self._copy_to_clipboard()
            return "break"
        # Cut (Ctrl+X): keycode 88 on Windows, or keysym 'x', or ASCII '\x18', or Arabic hamzaabove
        elif kc == 88 or sym in ('x', 'arabic_hamzaabove', 'hamzaabove') or char == '\x18':
            self._cut_to_clipboard()
            return "break"
        # Paste (Ctrl+V): keycode 86 on Windows, or keysym 'v', or ASCII '\x16', or Arabic ra
        elif kc == 86 or sym in ('v', 'arabic_ra', 'ra') or char == '\x16':
            self._paste_from_clipboard()
            return "break"

    def _copy_to_clipboard(self):
        sel = self._get_normalized_selection()
        if not sel:
            return
        (s_l, s_c), (e_l, e_c) = sel
        if s_l == e_l:
            txt = self.lines[s_l][s_c:e_c]
        else:
            parts = [self.lines[s_l][s_c:]]
            for l in range(s_l + 1, e_l):
                parts.append(self.lines[l])
            parts.append(self.lines[e_l][:e_c])
            txt = "\n".join(parts)
        self.clipboard_clear()
        self.clipboard_append(txt)

    def _cut_to_clipboard(self):
        self._copy_to_clipboard()
        self._delete_selection()

    def _paste_from_clipboard(self):
        try:
            clip = self.clipboard_get()
        except Exception:
            return "break"
        if not clip:
            return "break"
        self._delete_selection()
        if getattr(self, "single_line", False):
            clip = clip.replace("\r\n", " ").replace("\r", " ").replace("\n", " ").strip()
            clip_lines = [clip]
        else:
            clip = clip.replace("\r\n", "\n").replace("\r", "\n")
            clip_lines = clip.split("\n")
        curr_line = self.lines[self.cur_line]
        left_txt = curr_line[:self.cur_col]
        right_txt = curr_line[self.cur_col:]

        if len(clip_lines) == 1:
            self.lines[self.cur_line] = left_txt + clip_lines[0] + right_txt
            self.cur_col += len(clip_lines[0])
        else:
            self.lines[self.cur_line] = left_txt + clip_lines[0]
            new_lines = clip_lines[1:-1]
            last_line = clip_lines[-1] + right_txt
            for idx, nl in enumerate(new_lines):
                self.lines.insert(self.cur_line + 1 + idx, nl)
            insert_pos = self.cur_line + len(clip_lines) - 1
            self.lines.insert(insert_pos, last_line)
            self.cur_line = insert_pos
            self.cur_col = len(clip_lines[-1])

        self.sel_anchor = None
        self._blink_visible = True
        self._redraw()
        self._trigger_callbacks("KeyRelease")
        return "break"

    # --- API Compatibility with tk.Text / ttk.Entry ---
    def get(self, *args):
        if getattr(self, "single_line", False):
            return self.lines[0] if self.lines else ""
        return "\n".join(self.lines)

    def insert(self, _pos, text):
        text = str(text or "")
        if getattr(self, "single_line", False):
            text = text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
            self.lines = [text]
        else:
            text = text.replace("\r\n", "\n").replace("\r", "\n")
            self.lines = text.split("\n") if text else [""]
        self.cur_line = 0
        self.cur_col = len(self.lines[0])
        self.sel_anchor = None
        self._redraw()
        self._trigger_callbacks("KeyRelease")

    def set_text(self, text):
        self.delete("1.0", "end")
        self.insert("1.0", text)

    def delete(self, *args):
        self.lines = [""]
        self.cur_line = 0
        self.cur_col = 0
        self.sel_anchor = None
        self._redraw()
        self._trigger_callbacks("KeyRelease")

    def clear(self):
        self.delete("1.0", "end")

    def focus_set(self):
        self.canvas.focus_set()

    def tag_configure(self, *args, **kwargs):
        pass

    def tag_add(self, *args, **kwargs):
        pass

    def tag_ranges(self, tag):
        if tag == "sel" and self._get_normalized_selection():
            return ("1.0", "end")
        return ()

    def tag_remove(self, tag, *args):
        if tag == "sel":
            self.sel_anchor = None
            self._redraw()

    def mark_set(self, mark, index):
        pass

    def see(self, index):
        pass

    def index(self, idx):
        if idx == "insert":
            return f"{self.cur_line + 1}.{self.cur_col}"
        return "1.0"

    def edit_modified(self, *args):
        return False

    def bind(self, sequence=None, func=None, add=None):
        if sequence in ("<KeyRelease>", "<FocusOut>", "<<Modified>>"):
            if func:
                self._callbacks.append(func)
        else:
            super().bind(sequence, func, add=add)
            self.canvas.bind(sequence, func, add=add)
