# -*- coding: utf-8 -*-
"""现代化自绘控件：圆角卡片、圆角按钮、圆角进度条。"""
import tkinter as tk
from tkinter import font as tkfont

UI_FONT = "Microsoft YaHei UI"
MDL2 = "Segoe MDL2 Assets"


def round_rect(canvas, x1, y1, x2, y2, r, **kw):
    r = max(0, min(r, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    pts = [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]
    return canvas.create_polygon(pts, smooth=True, splinesteps=24, **kw)


def parent_bg(widget, default="#F3F5F9"):
    try:
        return widget.cget("bg")
    except Exception:
        return default


class RoundedCard(tk.Canvas):
    """圆角白色卡片，内部 body 为普通 tk.Frame，可正常 pack/grid 子控件。"""

    def __init__(self, parent, radius=12, bg="#FFFFFF", border="#E4E9F2", padding=0,
                 outer_bg=None, **kw):
        ob = outer_bg if outer_bg is not None else parent_bg(parent)
        super().__init__(parent, highlightthickness=0, bd=0, bg=ob, **kw)
        self._radius = radius
        self._card_bg = bg
        self._border = border
        self._pad = padding
        self.body = tk.Frame(self, bg=bg)
        self._win = self.create_window(padding, padding, window=self.body, anchor="nw")
        self.bind("<Configure>", self._on_configure)

    def _on_configure(self, _evt=None):
        w = max(2, self.winfo_width())
        h = max(2, self.winfo_height())
        self.delete("cardbg")
        round_rect(self, 1, 1, w - 1, h - 1, self._radius, fill=self._card_bg,
                   outline=self._border or self._card_bg, width=1, tags="cardbg")
        self.tag_lower("cardbg")
        p = self._pad
        self.coords(self._win, p, p)
        self.itemconfigure(self._win, width=max(1, w - 2 * p), height=max(1, h - 2 * p))


class RoundedButton(tk.Canvas):
    STYLES = {
        "primary": {"bg": "#2563EB", "fg": "#FFFFFF", "hover": "#1D4ED8", "border": "#2563EB",
                    "dis_bg": "#BFD3F8", "dis_fg": "#FFFFFF"},
        "secondary": {"bg": "#FFFFFF", "fg": "#334155", "hover": "#F8FAFC", "border": "#D8DFEA",
                      "dis_bg": "#F8FAFC", "dis_fg": "#94A3B8"},
        "soft": {"bg": "#EFF6FF", "fg": "#2563EB", "hover": "#DBEAFE", "border": "#EFF6FF",
                 "dis_bg": "#F8FAFC", "dis_fg": "#94A3B8"},
        "danger": {"bg": "#FEF2F2", "fg": "#DC2626", "hover": "#FEE2E2", "border": "#FECACA",
                   "dis_bg": "#F8FAFC", "dis_fg": "#94A3B8"},
        "ghost": {"bg": "#FFFFFF", "fg": "#5B6B82", "hover": "#F1F5F9", "border": "#FFFFFF",
                  "dis_bg": "#FFFFFF", "dis_fg": "#CBD5E1"},
    }

    def __init__(self, parent, text="", command=None, kind="primary", width=120, height=36,
                 font=None, radius=9, outer_bg=None, icon=None):
        ob = outer_bg if outer_bg is not None else parent_bg(parent)
        super().__init__(parent, width=width, height=height, bg=ob, highlightthickness=0, bd=0,
                         cursor="hand2")
        self._text = text
        self._command = command
        self._kind = kind if kind in self.STYLES else "primary"
        self._enabled = True
        self._hover = False
        self._radius = radius
        self._font = font or (UI_FONT, 9)
        self._icon = icon
        self._req_w = width
        self._req_h = height
        self.bind("<Configure>", lambda e: self._redraw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_press)
        self._redraw()

    def _on_enter(self, _e=None):
        if self._enabled:
            self._hover = True
            self._redraw()

    def _on_leave(self, _e=None):
        self._hover = False
        self._redraw()

    def _on_press(self, e=None):
        if not self._enabled or self._command is None:
            return
        try:
            w, h = self.winfo_width(), self.winfo_height()
            if e is not None and not (0 <= e.x <= w and 0 <= e.y <= h):
                return
        except Exception:
            pass
        self._command()

    def _redraw(self):
        try:
            w = max(self._req_w, self.winfo_width())
            h = max(self._req_h, self.winfo_height())
        except Exception:
            w, h = self._req_w, self._req_h
        self.delete("all")
        st = self.STYLES[self._kind]
        if self._enabled:
            fill = st["hover"] if self._hover else st["bg"]
            fg = st["fg"]
            border = st["border"]
        else:
            fill = st["dis_bg"]
            fg = st["dis_fg"]
            border = st["border"] if self._kind != "ghost" else st["dis_bg"]
        round_rect(self, 0.5, 0.5, w - 0.5, h - 0.5, self._radius, fill=fill, outline=border, width=1)
        fnt = tkfont.Font(font=self._font)
        tw = fnt.measure(self._text)
        if self._icon:
            ifnt = tkfont.Font(family=MDL2, size=max(9, self._font[1]))
            iw = ifnt.measure(self._icon)
            gap = 7
            total = iw + gap + tw
            x0 = (w - total) / 2.0
            self.create_text(x0 + iw / 2.0, h / 2.0, text=self._icon, font=ifnt, fill=fg)
            self.create_text(x0 + iw + gap + tw / 2.0, h / 2.0, text=self._text, font=self._font, fill=fg)
        else:
            self.create_text(w / 2.0, h / 2.0, text=self._text, font=self._font, fill=fg)

    def set_text(self, text):
        self._text = text
        self._redraw()

    def set_enabled(self, enabled):
        self._enabled = bool(enabled)
        self.configure(cursor="hand2" if self._enabled else "arrow")
        self._redraw()

    def set_kind(self, kind):
        if kind in self.STYLES:
            self._kind = kind
            self._redraw()

    def set_command(self, command):
        self._command = command

    # 兼容旧式 Button.configure(text=..., state=...) 调用
    def configure(self, cnf=None, **kw):
        if isinstance(cnf, dict):
            kw = dict(cnf, **kw)
            cnf = None
        changed = False
        if "state" in kw:
            st = kw.pop("state")
            self._enabled = str(st) != "disabled"
            changed = True
        if "text" in kw:
            self._text = kw.pop("text")
            changed = True
        if "command" in kw:
            self._command = kw.pop("command")
        for k in ("bg", "fg", "activebackground", "activeforeground", "disabledforeground",
                  "cursor", "relief", "bd", "highlightthickness"):
            kw.pop(k, None)
        if changed:
            self._redraw()
        if kw or cnf is not None:
            try:
                if cnf is not None:
                    return super().configure(cnf, **kw)
                return super().configure(**kw)
            except Exception:
                return None
        return None

    config = configure


class ModernProgress(tk.Canvas):
    """圆角进度条，兼容 ttk.Progressbar 的 configure(maximum=, value=) 调用。"""

    def __init__(self, parent, height=10, radius=5, track="#E2E8F0", fill="#2563EB", outer_bg=None):
        ob = outer_bg if outer_bg is not None else parent_bg(parent)
        super().__init__(parent, height=height, bg=ob, highlightthickness=0, bd=0)
        self._h = height
        self._radius = radius
        self._track = track
        self._fill = fill
        self._max = 100.0
        self._value = 0.0
        self.bind("<Configure>", lambda e: self._redraw())

    def _redraw(self):
        try:
            w = max(4, self.winfo_width())
        except Exception:
            w = 300
        h = self._h
        self.delete("all")
        round_rect(self, 0, 0, w, h, self._radius, fill=self._track, outline=self._track)
        if self._max > 0 and self._value > 0:
            frac = max(0.0, min(1.0, self._value / self._max))
            fw = max(h, w * frac)
            fw = min(fw, w)
            round_rect(self, 0, 0, fw, h, self._radius, fill=self._fill, outline=self._fill)

    def configure(self, cnf=None, **kw):
        if isinstance(cnf, dict):
            kw = dict(cnf, **kw)
            cnf = None
        changed = False
        if "maximum" in kw:
            try:
                self._max = float(kw.pop("maximum"))
            except Exception:
                self._max = 100.0
            changed = True
        if "value" in kw:
            try:
                self._value = float(kw.pop("value"))
            except Exception:
                self._value = 0.0
            changed = True
        if changed:
            self._redraw()
        if kw or cnf is not None:
            try:
                if cnf is not None:
                    return super().configure(cnf, **kw)
                return super().configure(**kw)
            except Exception:
                return None
        return None

    config = configure

    def set(self, value):
        self._value = float(value)
        self._redraw()


class ModernCheck(tk.Canvas):
    """自绘圆角复选框：蓝底白勾，带文字。完全兼容 BooleanVar。"""

    def __init__(self, parent, text="", variable=None, bg=None, fg="#334155",
                 font=None, outer_bg=None, height=26):
        ob = outer_bg if outer_bg is not None else parent_bg(parent)
        self._bg = bg if bg is not None else ob
        self._fg = fg
        self._font = font or (UI_FONT, 9)
        self._text = text
        self._var = variable if variable is not None else tk.BooleanVar(value=False)
        self._enabled = True
        fnt = tkfont.Font(font=self._font)
        w = fnt.measure(text) + 30
        super().__init__(parent, width=w, height=height, bg=ob, highlightthickness=0, bd=0,
                         cursor="hand2")
        self.bind("<Button-1>", self._toggle)
        self.bind("<Configure>", lambda e: self._redraw())
        try:
            self._trace_id = self._var.trace_add("write", lambda *a: self._redraw())
        except Exception:
            self._trace_id = None
        self._redraw()

    def _toggle(self, _e=None):
        if not self._enabled:
            return
        self._var.set(not bool(self._var.get()))
        self._redraw()

    def _redraw(self):
        self.delete("all")
        h = 26
        try:
            h = max(20, self.winfo_height())
        except Exception:
            pass
        checked = bool(self._var.get())
        box = 16
        x0 = 2
        y0 = (h - box) / 2.0
        if not self._enabled:
            fill = "#E2E8F0" if checked else "#F8FAFC"
            outline = "#CBD5E1"
            fg = "#94A3B8"
        else:
            fill = "#2563EB" if checked else "#FFFFFF"
            outline = "#2563EB" if checked else "#C4CEDC"
            fg = self._fg
        round_rect(self, x0, y0, x0 + box, y0 + box, 4, fill=fill, outline=outline, width=1.2)
        if checked:
            self.create_line(x0 + 3.6, y0 + 8.2, x0 + 6.8, y0 + 11.4, x0 + 12.4, y0 + 4.8,
                             fill="#FFFFFF", width=1.9, capstyle="round", joinstyle="round")
        self.create_text(box + 10, h / 2.0, text=self._text, font=self._font, fill=fg, anchor="w")

    def set_enabled(self, enabled):
        self._enabled = bool(enabled)
        try:
            self.configure(cursor="hand2" if self._enabled else "arrow")
        except Exception:
            pass
        self._redraw()

    def configure(self, cnf=None, **kw):
        if isinstance(cnf, dict):
            kw = dict(cnf, **kw)
            cnf = None
        if "state" in kw:
            self._enabled = str(kw.pop("state")) != "disabled"
            self._redraw()
        if "text" in kw:
            self._text = kw.pop("text")
            self._redraw()
        for k in ("bg", "fg", "activebackground", "foreground"):
            kw.pop(k, None)
        if kw or cnf is not None:
            try:
                if cnf is not None:
                    return super().configure(cnf, **kw)
                return super().configure(**kw)
            except Exception:
                return None
        return None

    config = configure


class NavButton(tk.Canvas):
    """侧边栏导航项：图标 + 文字 + 可选徽标，带激活/悬停状态。"""

    def __init__(self, parent, text, icon="", command=None, width=176, height=40,
                 outer_bg="#FFFFFF", font=None):
        super().__init__(parent, width=width, height=height, bg=outer_bg, highlightthickness=0,
                         bd=0, cursor="hand2")
        self._text = text
        self._icon = icon
        self._command = command
        self._req_w = width
        self._req_h = height
        self._bg = outer_bg
        self._font = font or (UI_FONT, 10)
        self._active = False
        self._hover = False
        self._badge = ""
        self.bind("<Configure>", lambda e: self._redraw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)
        self._redraw()

    def _on_enter(self, _e=None):
        self._hover = True
        self._redraw()

    def _on_leave(self, _e=None):
        self._hover = False
        self._redraw()

    def _on_click(self, e=None):
        if self._command:
            self._command()

    def set_active(self, active):
        self._active = bool(active)
        self._redraw()

    def set_badge(self, badge):
        self._badge = str(badge) if badge else ""
        self._redraw()

    def _redraw(self):
        try:
            w = max(self._req_w, self.winfo_width())
            h = max(self._req_h, self.winfo_height())
        except Exception:
            w, h = self._req_w, self._req_h
        self.delete("all")
        if self._active:
            fill, fg, icon_fg = "#EFF6FF", "#2563EB", "#2563EB"
        elif self._hover:
            fill, fg, icon_fg = "#F8FAFC", "#0B1220", "#475569"
        else:
            fill, fg, icon_fg = self._bg, "#475569", "#64748B"
        round_rect(self, 1, 1, w - 1, h - 1, 9, fill=fill, outline=fill)
        if self._icon:
            self.create_text(20, h / 2.0, text=self._icon, font=(MDL2, 11), fill=icon_fg)
        self.create_text(38, h / 2.0, text=self._text,
                         font=(UI_FONT, 10, "bold" if self._active else "normal"), fill=fg, anchor="w")
        if self._badge:
            self.create_text(w - 14, h / 2.0, text=self._badge, font=(UI_FONT, 9),
                             fill="#2563EB" if self._active else "#64748B", anchor="e")
