# -*- coding: utf-8 -*-
"""肯度助手 v1.0.0 单文件安装程序（含卸载）。

用法：
  正常启动：现代化图形安装向导
  --uninstall [--silent]：卸载
  --silent [--install-dir=...] [--no-launch] [--no-desktop]：静默安装（用于自动验收）
"""
from __future__ import annotations

import os
import subprocess
import sys
import tkinter as tk
from tkinter import filedialog

APP_NAME = "肯度助手"
APP_VERSION = "1.0.0"
PUBLISHER = "陈逸飞"
EXE_NAME = APP_NAME + ".exe"
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\肯度助手"

BG = "#F3F6FB"
CARD = "#FFFFFF"
INK = "#0F172A"
SUB = "#64748B"
LINE = "#E2E8F0"
PRIMARY = "#2563EB"
PRIMARY_HOVER = "#1D4ED8"
SUCCESS = "#16A34A"
FONT = "Microsoft YaHei UI"


def base_dir():
    local = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(local, "Programs", APP_NAME)


def _res(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def payload_path():
    p = os.path.join(_res("payload"), EXE_NAME)
    if os.path.isfile(p):
        return p
    alt = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dist", EXE_NAME)
    return alt if os.path.isfile(alt) else p


def lnk_paths(target):
    desktop = os.path.join(os.path.expanduser("~"), "Desktop", APP_NAME + ".lnk")
    menu = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"),
                        "Microsoft", "Windows", "Start Menu", "Programs", APP_NAME + ".lnk")
    return desktop, menu


def make_shortcut(lnk, target, workdir):
    ps = (
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{lnk}');"
        "$s.TargetPath='{target}';$s.WorkingDirectory='{workdir}';"
        "$s.IconLocation='{target},0';$s.Description='{desc}';$s.Save()"
    ).format(lnk=lnk.replace("'", "''"), target=target.replace("'", "''"),
             workdir=workdir.replace("'", "''"), desc=APP_NAME)
    try:
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=15)
    except Exception:
        pass


def reg_write(target):
    try:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as k:
            winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
            winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, APP_VERSION)
            winreg.SetValueEx(k, "Publisher", 0, winreg.REG_SZ, PUBLISHER)
            winreg.SetValueEx(k, "InstallLocation", 0, winreg.REG_SZ, target)
            winreg.SetValueEx(k, "UninstallString", 0, winreg.REG_SZ,
                              '"%s" --uninstall' % os.path.join(target, EXE_NAME))
            winreg.SetValueEx(k, "NoModify", 0, winreg.REG_DWORD, 1)
            winreg.SetValueEx(k, "NoRepair", 0, winreg.REG_DWORD, 1)
    except Exception:
        pass


def reg_delete():
    try:
        import winreg
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY)
    except Exception:
        pass


def launch_app(target):
    dst = os.path.join(target, EXE_NAME)
    log = os.path.join(os.environ.get("LOCALAPPDATA") or "", "肯度网工作助手", "updater.log")
    def _log(msg):
        try:
            os.makedirs(os.path.dirname(log), exist_ok=True)
            with open(log, "a", encoding="utf-8") as f:
                f.write(msg + "\n")
        except Exception:
            pass
    _log("launch_app dst=%s exists=%s" % (dst, os.path.isfile(dst)))
    if os.path.isfile(dst):
        try:
            if os.name == "nt":
                os.startfile(dst)
                _log("startfile ok")
                return True
            subprocess.Popen([dst], cwd=target)
            _log("popen ok")
            return True
        except Exception as e:
            _log("launch failed: %r" % (e,))
    return False


def wait_pid_exit(pid, timeout=45):
    """自动更新：等待旧版主程序退出后再覆盖 exe，避免文件占用。"""
    if not pid:
        return
    import time
    import ctypes
    try:
        pid = int(pid)
    except Exception:
        return
    kernel32 = ctypes.windll.kernel32
    h = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return
    end = time.time() + timeout
    try:
        while time.time() < end:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(h, ctypes.byref(code)) or code.value != 259:
                return
            time.sleep(0.25)
    finally:
        kernel32.CloseHandle(h)


def do_install(target, desktop_icon=True, launch=True, progress=None):
    src = payload_path()
    if not os.path.isfile(src):
        raise RuntimeError("安装包缺少程序文件：%s" % src)
    os.makedirs(target, exist_ok=True)
    dst = os.path.join(target, EXE_NAME)
    total = os.path.getsize(src)
    done = 0
    with open(src, "rb") as fi, open(dst, "wb") as fo:
        while True:
            chunk = fi.read(512 * 1024)
            if not chunk:
                break
            fo.write(chunk)
            done += len(chunk)
            if progress:
                progress(min(1.0, done / float(total or 1)))
    desktop, menu = lnk_paths(target)
    if desktop_icon:
        make_shortcut(desktop, dst, target)
    make_shortcut(menu, dst, target)
    reg_write(target)
    if launch:
        launch_app(target)
    return dst


def do_uninstall(target=None):
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as k:
            try:
                target = target or winreg.QueryValueEx(k, "InstallLocation")[0]
            except Exception:
                pass
    except Exception:
        pass
    target = target or base_dir()
    desktop, menu = lnk_paths(target)
    for p in (desktop, menu):
        try:
            if os.path.isfile(p):
                os.remove(p)
        except Exception:
            pass
    reg_delete()
    try:
        exe = os.path.join(target, EXE_NAME)
        if os.path.isfile(exe):
            os.remove(exe)
    except Exception:
        pass
    try:
        os.rmdir(target)
    except Exception:
        pass
    return target


def _rr(canvas, x1, y1, x2, y2, r, **kw):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
           x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
           x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return canvas.create_polygon(pts, smooth=True, **kw)


class RoundedButton(tk.Canvas):
    def __init__(self, parent, text, command=None, kind="primary", width=118, height=40, bg=BG):
        super().__init__(parent, width=width, height=height, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self._bw, self._bh = width, height
        self._cmd = command
        self._kind = kind
        self._hover = False
        self._text = text
        self._draw()
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<ButtonRelease-1>", self._click)

    def _colors(self):
        if self._kind == "primary":
            return (PRIMARY_HOVER if self._hover else PRIMARY, "#FFFFFF", None)
        if self._kind == "danger":
            return ("#B91C1C" if self._hover else "#DC2626", "#FFFFFF", None)
        return ("#E2E8F0" if self._hover else "#EEF2F7", INK, LINE)

    def _draw(self):
        self.delete("all")
        fill, fg, outline = self._colors()
        _rr(self, 1, 1, self._bw - 1, self._bh - 1, 10, fill=fill, outline=outline or fill, width=1)
        self.create_text(self._bw / 2, self._bh / 2, text=self._text, fill=fg,
                         font=(FONT, 10, "bold"), anchor="center")

    def _enter(self, _e):
        self._hover = True
        self._draw()

    def _leave(self, _e):
        self._hover = False
        self._draw()


    def _click(self, _e):
        if self._cmd:
            self._cmd()


class Switch(tk.Canvas):
    def __init__(self, parent, value=True, command=None, bg=CARD):
        super().__init__(parent, width=44, height=24, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self.value = bool(value)
        self.command = command
        self._draw()
        self.bind("<ButtonRelease-1>", self._toggle)

    def _draw(self):
        self.delete("all")
        track = PRIMARY if self.value else "#CBD5E1"
        _rr(self, 1, 1, 43, 23, 11, fill=track, outline=track)
        cx = 31 if self.value else 13
        self.create_oval(cx - 8, 4, cx + 8, 20, fill="#FFFFFF", outline="#FFFFFF")

    def _toggle(self, _e=None):
        self.value = not self.value
        self._draw()
        if self.command:
            self.command(self.value)


class Card(tk.Frame):
    def __init__(self, parent):
        super().__init__(parent, bg=CARD, highlightbackground=LINE, highlightcolor=LINE,
                         highlightthickness=1, bd=0)


class Progress(tk.Canvas):
    def __init__(self, parent, width=600, height=10, bg=CARD):
        super().__init__(parent, width=width, height=height, bg=bg, highlightthickness=0, bd=0)
        self._pw, self._ph = width, height
        self._value = 0.0
        self._draw()

    def set(self, ratio):
        self._value = max(0.0, min(1.0, float(ratio or 0)))
        self._draw()

    def _draw(self):
        self.delete("all")
        mid = self._ph / 2
        self.create_line(5, mid, self._pw - 5, mid, fill="#E2E8F0", width=8, capstyle="round")
        if self._value > 0:
            x = 5 + (self._pw - 10) * self._value
            self.create_line(5, mid, max(6, x), mid, fill=PRIMARY, width=8, capstyle="round")


class InstallerUI:
    W, H = 720, 548

    def __init__(self, uninstall=False):
        self.uninstall = uninstall
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
        self.root = tk.Tk()
        self.root.title(("卸载 " if uninstall else "安装 ") + APP_NAME)
        self.root.configure(bg=BG)
        self.root.resizable(False, False)
        self.desktop_on = True
        self.launch_on = True
        self.var_dir = tk.StringVar(value=base_dir())
        self._center()
        try:
            ico = _res("app_icon.ico")
            if os.path.isfile(ico):
                self.root.iconbitmap(ico)
        except Exception:
            pass
        self._header()
        self.body = tk.Frame(self.root, bg=BG)
        self.body.pack(fill="both", expand=True, padx=34, pady=(18, 22))
        self._render_main()

    def _center(self):
        self.root.update_idletasks()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = max(0, (sw - self.W) // 2)
        y = max(0, (sh - self.H) // 2 - 20)
        self.root.geometry("%dx%d+%d+%d" % (self.W, self.H, x, y))

    def _header(self):
        c = tk.Canvas(self.root, width=self.W, height=132, highlightthickness=0, bd=0, bg=PRIMARY)
        c.pack(fill="x")
        for i in range(self.W):
            t = i / float(self.W - 1)
            r = int(37 + (14 - 37) * t)
            g = int(99 + (165 - 99) * t)
            b = int(235 + (233 - 235) * t)
            c.create_line(i, 0, i, 132, fill="#%02X%02X%02X" % (r, g, b))
        c.create_oval(self.W - 190, -90, self.W + 40, 140, fill="#FFFFFF", outline="", stipple="gray25")
        c.create_oval(self.W - 110, 45, self.W + 20, 190, fill="#FFFFFF", outline="", stipple="gray12")
        icon = None
        try:
            p = _res("app_icon.png")
            if os.path.isfile(p):
                icon = tk.PhotoImage(file=p)
                w0 = icon.width()
                if w0 > 58:
                    icon = icon.subsample(max(1, w0 // 52))
                c.create_oval(36, 34, 100, 98, fill="#FFFFFF", outline="")
                c.create_image(68, 66, image=icon)
                self._icon = icon
        except Exception:
            icon = None
        if icon is None:
            _rr(c, 38, 36, 98, 96, 16, fill="#FFFFFF", outline="#FFFFFF")
            c.create_text(68, 66, text="肯", fill=PRIMARY, font=(FONT, 22, "bold"))
        c.create_text(118, 48, text=APP_NAME, fill="#FFFFFF", anchor="w", font=(FONT, 21, "bold"))
        sub = ("卸载向导 · 移除程序与快捷方式" if self.uninstall else
               "v%s  ·  安装向导  ·  内部效率工具" % APP_VERSION)
        c.create_text(119, 82, text=sub, fill="#DBEAFE", anchor="w", font=(FONT, 10))

    def _clear_body(self):
        for w in self.body.winfo_children():
            w.destroy()

    def _render_main(self):
        self._clear_body()
        if self.uninstall:
            self._render_uninstall()
        else:
            self._render_install()

    def _footer(self, buttons):
        foot = tk.Frame(self.body, bg=BG)
        foot.pack(fill="x", side="bottom")
        tk.Label(foot, text="© 2026 %s · %s" % (PUBLISHER, APP_NAME), bg=BG, fg="#94A3B8",
                 font=(FONT, 8)).pack(side="left")
        for text, cmd, kind, width in reversed(buttons):
            RoundedButton(foot, text, cmd, kind=kind, width=width, height=42, bg=BG).pack(side="right", padx=(10, 0))
        return foot

    def _render_install(self):
        self._footer([("取消", self.root.destroy, "secondary", 84),
                      ("开始安装", self._start_install, "primary", 124)])
        card = Card(self.body)
        card.pack(fill="x", pady=(0, 10))
        pad = tk.Frame(card, bg=CARD)
        pad.pack(fill="x", padx=24, pady=20)
        tk.Label(pad, text="安装位置", bg=CARD, fg=INK, font=(FONT, 10, "bold")).pack(anchor="w")
        tk.Label(pad, text="程序将安装到以下目录，数据与导出文件保存在程序目录的 data 文件夹中。",
                 bg=CARD, fg=SUB, font=(FONT, 9)).pack(anchor="w", pady=(3, 10))
        row = tk.Frame(pad, bg=CARD)
        row.pack(fill="x")
        box = tk.Frame(row, bg="#F8FAFC", highlightbackground=LINE, highlightthickness=1)
        box.pack(side="left", fill="x", expand=True)
        ent = tk.Entry(box, textvariable=self.var_dir, font=(FONT, 9), relief="flat",
                       bg="#F8FAFC", fg=INK, insertbackground=PRIMARY, bd=0)
        ent.pack(fill="x", padx=12, pady=9)
        ent.bind("<FocusIn>", lambda e: box.configure(highlightbackground=PRIMARY))
        ent.bind("<FocusOut>", lambda e: box.configure(highlightbackground=LINE))
        RoundedButton(row, "浏览…", self._browse, kind="secondary", width=78, height=40, bg=CARD).pack(side="left", padx=(10, 0))
        tk.Frame(pad, bg=LINE, height=1).pack(fill="x", pady=(18, 12))
        self._switch_row(pad, "创建桌面快捷方式", "在桌面放置快捷入口", "desktop")
        self._switch_row(pad, "安装完成后立即运行", "安装结束自动打开工作台", "launch", last=True)

    def _switch_row(self, parent, title, desc, key, last=False):
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", pady=(0, 0 if last else 11))
        txt = tk.Frame(row, bg=CARD)
        txt.pack(side="left", fill="x", expand=True)
        tk.Label(txt, text=title, bg=CARD, fg=INK, font=(FONT, 10)).pack(anchor="w")
        tk.Label(txt, text=desc, bg=CARD, fg=SUB, font=(FONT, 9)).pack(anchor="w", pady=(2, 0))
        val = self.desktop_on if key == "desktop" else self.launch_on
        sw = Switch(row, value=val, bg=CARD, command=lambda v, k=key: setattr(self, k + "_on", v))
        sw.pack(side="right")

    def _browse(self):
        d = filedialog.askdirectory(initialdir=self.var_dir.get() or base_dir(), title="选择安装位置")
        if d:
            self.var_dir.set(d)

    def _render_progress(self, title, detail):
        self._clear_body()
        card = Card(self.body)
        card.pack(fill="x")
        pad = tk.Frame(card, bg=CARD)
        pad.pack(fill="x", padx=24, pady=22)
        tk.Label(pad, text=title, bg=CARD, fg=INK, font=(FONT, 12, "bold")).pack(anchor="w")
        self.status_lbl = tk.Label(pad, text=detail, bg=CARD, fg=SUB, font=(FONT, 9))
        self.status_lbl.pack(anchor="w", pady=(4, 14))
        self.pbar = Progress(pad, width=604, height=10, bg=CARD)
        self.pbar.pack(anchor="w")
        self.pct_lbl = tk.Label(pad, text="0%", bg=CARD, fg=PRIMARY, font=(FONT, 10, "bold"))
        self.pct_lbl.pack(anchor="e", pady=(6, 0))
        foot = tk.Frame(self.body, bg=BG)
        foot.pack(fill="x", side="bottom")
        tk.Label(foot, text="请稍候，正在处理，请勿关闭窗口…", bg=BG, fg=SUB, font=(FONT, 9)).pack(side="left")

    def _start_install(self):
        target = self.var_dir.get().strip() or base_dir()
        self._render_progress("正在安装", "正在复制程序文件到 " + target)
        try:
            def prog(ratio):
                self.pbar.set(ratio)
                self.pct_lbl.config(text="%d%%" % int(ratio * 100))
                self.root.update_idletasks()
            do_install(target, self.desktop_on, False, prog)
            self.pbar.set(1.0)
            self.pct_lbl.config(text="100%")
            self.root.update_idletasks()
            launched = launch_app(target) if self.launch_on else False
            self._render_done(True, target, launched)
        except Exception as e:
            self._render_error("安装失败", str(e), retry=True)

    def _render_uninstall(self):
        target = base_dir()
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as k:
                target = winreg.QueryValueEx(k, "InstallLocation")[0] or target
        except Exception:
            pass
        self._target = target
        card = Card(self.body)
        card.pack(fill="x")
        pad = tk.Frame(card, bg=CARD)
        pad.pack(fill="x", padx=24, pady=20)
        tk.Label(pad, text="确认卸载 " + APP_NAME + " ？", bg=CARD, fg=INK,
                 font=(FONT, 12, "bold")).pack(anchor="w")
        tk.Label(pad, text="将移除程序本体、桌面与开始菜单快捷方式。data 文件夹中的历史记录、话术与导出文件会保留，不会被删除。",
                 justify="left", wraplength=600, bg=CARD, fg=SUB, font=(FONT, 9)).pack(anchor="w", pady=(8, 12))
        box = tk.Frame(pad, bg="#F8FAFC", highlightbackground=LINE, highlightthickness=1)
        box.pack(fill="x")
        tk.Label(box, text="卸载目录", bg="#F8FAFC", fg=SUB, font=(FONT, 9)).pack(anchor="w", padx=12, pady=(8, 0))
        tk.Label(box, text=target, bg="#F8FAFC", fg=INK, font=(FONT, 9)).pack(anchor="w", padx=12, pady=(2, 8))
        self._footer([("取消", self.root.destroy, "secondary", 84),
                      ("卸载", self._start_uninstall, "danger", 100)])

    def _start_uninstall(self):
        target = getattr(self, "_target", base_dir())
        self._render_progress("正在卸载", "正在移除程序与快捷方式…")
        try:
            self.pbar.set(0.45)
            self.pct_lbl.config(text="45%")
            self.root.update_idletasks()
            do_uninstall(target)
            self.pbar.set(1.0)
            self.pct_lbl.config(text="100%")
            self.root.update_idletasks()
            self._render_done(False, target, False)
        except Exception as e:
            self._render_error("卸载失败", str(e), retry=False)

    def _render_done(self, installed, target, launched):
        self._clear_body()
        card = Card(self.body)
        card.pack(fill="x")
        pad = tk.Frame(card, bg=CARD)
        pad.pack(fill="x", padx=24, pady=22)
        mark = tk.Canvas(pad, width=52, height=52, bg=CARD, highlightthickness=0, bd=0)
        mark.pack(anchor="w")
        ok_color = SUCCESS if installed else "#64748B"
        mark.create_oval(2, 2, 50, 50, fill=ok_color, outline=ok_color)
        mark.create_line(15, 27, 23, 35, 38, 18, fill="#FFFFFF", width=4, capstyle="round", joinstyle="round")
        tk.Label(pad, text="安装完成" if installed else "卸载完成", bg=CARD, fg=INK,
                 font=(FONT, 15, "bold")).pack(anchor="w", pady=(10, 2))
        if installed:
            desc = "已安装到：\n%s\n\n%s" % (
                target,
                "程序已自动启动，现在可以开始使用了。" if launched else
                "可在桌面或开始菜单中找到「%s」启动。" % APP_NAME)
        else:
            desc = "程序与快捷方式已移除；data 文件夹已保留。\n\n%s" % target
        tk.Label(pad, text=desc, justify="left", bg=CARD, fg=SUB, font=(FONT, 9)).pack(anchor="w")
        btns = [("完成", self.root.destroy, "primary", 92)]
        if installed and not launched:
            btns.insert(0, ("立即运行", lambda: (launch_app(target), self.root.destroy()), "secondary", 100))
        self._footer(btns)

    def _render_error(self, title, detail, retry=True):
        self._clear_body()
        card = Card(self.body)
        card.pack(fill="x")
        pad = tk.Frame(card, bg=CARD)
        pad.pack(fill="x", padx=24, pady=22)
        tk.Label(pad, text=title, bg=CARD, fg="#B91C1C", font=(FONT, 14, "bold")).pack(anchor="w")
        tk.Label(pad, text=str(detail)[:400], justify="left", wraplength=600, bg=CARD, fg=SUB,
                 font=(FONT, 9)).pack(anchor="w", pady=(8, 0))
        btns = [("关闭", self.root.destroy, "secondary", 84)]
        if retry:
            btns.insert(0, ("返回重试", self._render_main, "primary", 104))
        self._footer(btns)

    def mainloop(self):
        self.root.mainloop()


def main():
    args = sys.argv[1:]
    silent = "--silent" in args
    uninstall = "--uninstall" in args
    target = None
    for a in args:
        if a.startswith("--install-dir="):
            target = a.split("=", 1)[1]
    no_launch = "--no-launch" in args
    desktop = "--no-desktop" not in args
    wait_pid = None
    for a in args:
        if a.startswith("--wait-pid="):
            wait_pid = a.split("=", 1)[1]
    relaunch = "--relaunch" in args
    if silent:
        try:
            if wait_pid:
                wait_pid_exit(wait_pid)
            if uninstall:
                do_uninstall(target)
            else:
                do_install(target or base_dir(), desktop, (relaunch or not no_launch))
        except Exception as e:
            print("ERROR:", e)
            sys.exit(1)
        sys.exit(0)
    InstallerUI(uninstall).mainloop()


if __name__ == "__main__":
    main()
