# -*- coding: utf-8 -*-
"""检测机构采集助手 v3.0

新增：地市/区县筛选、高级条件组合（OR/AND/NOT）、结果页搜索/筛选/排序/勾选导出、
设置页（自动导出开关、导出文件夹、导出列、按地市分表、定时监控）、任务历史、
失败自动重跑、多省批量队列、定时增量监控、多网站适配框架。
"""
import json
import os
import queue
import re
import sys
import threading
import time
import traceback
import webbrowser
from datetime import datetime

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import exporter
import history as history_mod
import monitor
import regions
from datasources import get_site, list_sites
from presets import PRESETS
from scraper import CollectTask
from ui_widgets import RoundedCard, RoundedButton, ModernProgress, ModernCheck, NavButton, MDL2, round_rect

APP_NAME = "检测机构采集助手"
VERSION = "v4.0"
DEFAULT_PRESET = "环境检测（默认）"

BG = "#F3F5F9"
CARD = "#FFFFFF"
CARD_SOFT = "#F8FAFC"
BORDER = "#E4E9F2"
TEXT = "#0B1220"
TEXT_MID = "#5B6B82"
TEXT_LIGHT = "#8A98AB"
PRIMARY = "#2563EB"
PRIMARY_DARK = "#1D4ED8"
PRIMARY_SOFT = "#EFF6FF"
SUCCESS = "#10B981"
SUCCESS_SOFT = "#ECFDF5"
DANGER = "#EF4444"
DANGER_SOFT = "#FEF2F2"
NAVY = "#0F172A"
FONT = "Microsoft YaHei UI"
MONO = "Consolas"
MDL2 = "Segoe MDL2 Assets"

HELP_TEXT = """检测机构采集助手 v4.0 · 使用说明

一、用途
从全国认证认可信息公共服务平台（cx.cnca.cn）省级资质认定获证机构名录中，按省份/地市/区县、筛选条件批量提取检验检测机构，逐家核验场所能力明细并导出 Excel。

二、采集范围
· 省份：单选；勾选“多省…”可一次选择多个省份排队采集（多省模式下不启用市/区县筛选）。
· 地市/区县：可选（山东提供完整区县下拉，其他省份可手动输入区县名）；支持只采集指定地区。
· 筛选类型：默认“环境检测（默认）”，可切换其他预设或自定义关键词。
· 筛选关键词：任一命中即符合；点击“高级条件…”可设置：同时具备（AND）、排除词（NOT）。
· 仅有效证书：默认勾选；最多采集：最多采集多少家【符合条件】机构，采满立即停止且不再加载后续页；0=全部。

三、运行与结果（“新建采集”页点击“开始采集”/F5；停止/Esc；运行后自动切到“采集结果”页）
· 点击“开始采集”，后台并发核验；可随时“停止采集”，进度自动保存，下次同条件可继续。
· 结果页实时显示命中机构：可搜索、按地市/类别筛选、排序；勾选行后点“导出所选”导出。
· 双击命中行可打开官网详情。
· 任务完成后失败机构会自动再重跑一次。

四、设置（左侧“设置”或顶部菜单“设置 → 导出与任务设置…”）
· 自动导出：开启时任务完成后自动导出到“导出文件夹”；关闭时不自动生成文件，由你在结果页勾选后“导出所选”。
· 自动导出开启时若手动导出所选，会先弹出确认提示。
· 导出列、按地市拆分工作表、导出文件夹均可在此设置。
· 定时增量监控：可创建 Windows 每日计划任务，按当前任务配置采集，只导出新增符合条件机构。

五、任务历史
左侧“任务历史”页面（或菜单“任务 → 任务历史”/Ctrl+H）查看历次任务条件、数量与文件；可打开文件/文件夹、按原条件重跑或删除记录。

六、导出说明
· 自动导出：统计汇总 + 符合条件机构 + 全部扫描明细（可选每个地市单独 Sheet）。
· 手动导出所选：支持 .xlsx（含按地市分表）与 .csv；导出列遵循设置页勾选。

七、筛选口径
只依据官网“场所能力明细”原文（能力项目/类别）匹配，不凭企业名称推断；未公示字段保持为空。
"""


def resource_path(rel):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel)


def enable_dpi():
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass


def fmt_dur(sec):
    sec = max(0, int(sec))
    m, s = divmod(sec, 60)
    if m >= 60:
        h, m = divmod(m, 60)
        return "%d:%02d:%02d" % (h, m, s)
    return "%02d:%02d" % (m, s)


def desktop_dir():
    base = os.path.join(os.path.expanduser("~"), "Desktop")
    return base if os.path.isdir(base) else os.path.expanduser("~")


def default_export_dir():
    return os.path.join(desktop_dir(), "检测机构采集结果")


def read_jsonl(path):
    out = []
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        out.append(json.loads(line))
                    except Exception:
                        pass
        except Exception:
            pass
    return out


def short_region_name(province):
    return province.replace("省", "").replace("市", "").replace("自治区", "").replace("壮族", "").replace("回族", "").replace("维吾尔", "")


class App:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_NAME)
        enable_dpi()
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        wx0, wy0, ww, wh = 0, 0, sw, sh
        if os.name == "nt":
            try:
                import ctypes
                from ctypes import wintypes
                rc = wintypes.RECT()
                if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rc), 0):
                    wx0, wy0 = rc.left, rc.top
                    ww, wh = rc.right - rc.left, rc.bottom - rc.top
            except Exception:
                pass
        win_w = min(1480, max(1180, ww - 100))
        win_h = min(870, max(700, wh - 110))
        px = wx0 + max(0, (ww - win_w) // 2)
        py = wy0 + max(0, (wh - win_h) // 2)
        self.root.geometry("%dx%d+%d+%d" % (win_w, win_h, px, py))
        self.root.minsize(min(1120, win_w), min(700, win_h))
        self.root.configure(bg=BG)
        try:
            icon = resource_path("app_icon.ico")
            if os.path.isfile(icon):
                self.root.iconbitmap(icon)
            png = resource_path("app_icon.png")
            self._icon_img = tk.PhotoImage(file=png).subsample(12, 12)
        except Exception:
            self._icon_img = None

        self.q = queue.Queue()
        self.running = False
        self.cancel_event = None
        self.thread = None
        self.jobs = []
        self.last_output = ""
        self._updating = False
        self._refresh_after = None
        self.site_id = "cnca"
        self.site = get_site("cnca")

        # settings
        self.auto_export = True
        self.export_dir = default_export_dir()
        self.export_columns = list(exporter.OPTIONAL_COLUMN_KEYS)
        self.split_city = False
        self._saved_keywords = None
        self._saved_and = []
        self._saved_not = []

        # form state
        self.province_var = tk.StringVar(value="山东省")
        self.preset_var = tk.StringVar(value=DEFAULT_PRESET)
        self.city_var = tk.StringVar(value=regions.ALL)
        self.county_var = tk.StringVar(value=regions.ALL)
        self.batch_provinces = []
        self.and_keywords = []
        self.not_keywords = []
        self.only_valid_var = tk.BooleanVar(value=True)
        self.max_count_var = tk.StringVar(value="0")
        self.batch_summary_var = tk.StringVar(value="")
        self.kw_count_var = tk.StringVar(value="")
        self.adv_summary_var = tk.StringVar(value="")
        self.export_summary_var = tk.StringVar(value="")
        # 运行摘要（新建采集页右侧卡片）
        self.summary_scope_var = tk.StringVar(value="山东省")
        self.summary_preset_var = tk.StringVar(value=DEFAULT_PRESET)
        self.summary_kw_var = tk.StringVar(value="任一命中 35 项；同时具备 0；排除 0")
        self.summary_quota_var = tk.StringVar(value="全部候选机构")
        self.summary_cert_var = tk.StringVar(value="仅有效证书")
        self.summary_export_var = tk.StringVar(value="")
        self.page_sub_var = tk.StringVar(value="实时查看采集进度、命中机构与导出结果")
        self.pages = {}
        self.nav_items = {}
        self.active_page = "new"
        self.hist_records = []

        # results view state
        self.search_var = tk.StringVar(value="")
        self.filter_city_var = tk.StringVar(value="全部地市")
        self.filter_cat_var = tk.StringVar(value="全部类别")
        self.sort_var = tk.StringVar(value="按序号")
        self.export_btn_text = tk.StringVar(value="导出所选 (0)")
        self.show_count_var = tk.StringVar(value="")

        # metrics
        self.status_var = tk.StringVar(value="就绪，等待开始")
        self.percent_var = tk.StringVar(value="0%")
        self.current_var = tk.StringVar(value="选择范围与筛选条件，点击“开始采集”")
        self.stat_scanned_var = tk.StringVar(value="0")
        self.stat_time_var = tk.StringVar(value="00:00")
        self.dot_var = tk.StringVar(value="● 就绪")

        self.running_jobs = 0
        self.batch_count = 1
        self.batch_index = 0
        self.batch_province = ""
        self.job_scanned = 0
        self.job_hits = 0
        self.job_total = 0
        self.job_start_ts = 0.0
        self.scanned_count = 0
        self.total_count = 0
        self.hits_count = 0
        self.quota_target = 0
        self.start_ts = 0.0
        self.phase = "idle"
        self.hit_rows = {}
        self.hit_order = []
        self.hit_seq = {}
        self.checked_ids = set()
        self.form_widgets = []
        self.current_scope_label = "山东省"
        self.current_region_text = ""

        self._load_settings()
        self._init_style()
        self._build_ui()
        self._apply_initial_settings()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(110, self._poll)
        self.root.after(500, self._tick)

    # ================= settings =================
    def _settings_path(self):
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "检测机构采集助手", "settings.json")

    def _load_settings(self):
        try:
            with open(self._settings_path(), encoding="utf-8") as f:
                st = json.load(f)
            if st.get("province") in self.site.list_provinces():
                self.province_var.set(st["province"])
            if st.get("preset") in PRESETS:
                self.preset_var.set(st["preset"])
            if "only_valid" in st:
                self.only_valid_var.set(bool(st["only_valid"]))
            if st.get("max_count") is not None:
                self.max_count_var.set(str(st["max_count"]))
            self._saved_keywords = st.get("keywords")
            self._saved_and = list(st.get("and_keywords") or [])
            self._saved_not = list(st.get("not_keywords") or [])
            if st.get("city"):
                self.city_var.set(st["city"])
            if st.get("county"):
                self.county_var.set(st["county"])
            if isinstance(st.get("batch_provinces"), list):
                self.batch_provinces = [p for p in st["batch_provinces"] if p in self.site.list_provinces()]
            if "auto_export" in st:
                self.auto_export = bool(st["auto_export"])
            if st.get("export_dir"):
                self.export_dir = st["export_dir"]
            if isinstance(st.get("export_columns"), list):
                self.export_columns = [c for c in st["export_columns"] if c in exporter.OPTIONAL_COLUMN_KEYS]
            if "split_city" in st:
                self.split_city = bool(st["split_city"])
            if st.get("site_id"):
                self.site_id = st["site_id"]
        except Exception:
            pass

    def _save_settings(self):
        try:
            p = self._settings_path()
            os.makedirs(os.path.dirname(p), exist_ok=True)
            preset = self.preset_var.get()
            data = {
                "site_id": self.site_id,
                "province": self.province_var.get(),
                "preset": preset,
                "keywords": self.kw_text.get("1.0", "end-1c") if preset != "全部（不筛选）" else "",
                "and_keywords": list(self.and_keywords),
                "not_keywords": list(self.not_keywords),
                "only_valid": bool(self.only_valid_var.get()),
                "max_count": self.max_count_var.get(),
                "city": self.city_var.get(),
                "county": self.county_var.get(),
                "batch_provinces": list(self.batch_provinces),
                "auto_export": bool(self.auto_export),
                "export_dir": self.export_dir,
                "export_columns": list(self.export_columns),
                "split_city": bool(self.split_city),
            }
            with open(p, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
        except Exception:
            pass

    # ================= style =================
    def _init_style(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("Modern.Horizontal.TProgressbar", troughcolor="#E2E8F0", background=PRIMARY,
                        bordercolor="#E2E8F0", lightcolor=PRIMARY, darkcolor=PRIMARY, thickness=12)
        style.configure("TCombobox", padding=6, fieldbackground="#FFFFFF", background="#FFFFFF",
                        bordercolor="#D8DFEA", lightcolor="#D8DFEA", darkcolor="#D8DFEA",
                        arrowcolor="#64748B", arrowsize=13)
        style.map("TCombobox", fieldbackground=[("readonly", "#FFFFFF"), ("disabled", "#F1F5F9")],
                  selectbackground=[("readonly", "#FFFFFF")], selectforeground=[("readonly", TEXT)])
        style.configure("TSpinbox", padding=3, arrowsize=11, fieldbackground="#FFFFFF")
        style.map("TSpinbox", fieldbackground=[("disabled", "#F1F5F9")])
        style.configure("Card.TCheckbutton", background=CARD, foreground="#334155", font=(FONT, 9))
        style.map("Card.TCheckbutton", background=[("active", CARD)], foreground=[("disabled", "#94A3B8")])
        style.configure("Custom.Vertical.TScrollbar", gripcount=0, background="#CBD5E1", troughcolor="#F1F5F9",
                        bordercolor="#F1F5F9", lightcolor="#CBD5E1", darkcolor="#CBD5E1", arrowsize=10)
        style.configure("Treeview", background="#FFFFFF", fieldbackground="#FFFFFF", foreground=TEXT,
                        rowheight=32, borderwidth=0, font=(FONT, 10))
        style.configure("Treeview.Heading", background="#F8FAFC", foreground="#64748B",
                        font=(FONT, 9, "bold"), relief="flat", padding=(6, 8))
        style.map("Treeview.Heading", background=[("active", "#F1F5F9")])
        style.map("Treeview", background=[("selected", "#DBEAFE")], foreground=[("selected", TEXT)])
        self.root.option_add("*TCombobox*Listbox.font", (FONT, 9))

    # ================= native menu / shell =================
    def _build_native_menu(self):
        menubar = tk.Menu(self.root, tearoff=0, font=(FONT, 9))

        def add(menu, items):
            for it in items:
                if it == "-":
                    menu.add_separator()
                else:
                    label, cmd, accel = (list(it) + [None])[:3]
                    menu.add_command(label=label, command=cmd, accelerator=accel or "")

        m_file = tk.Menu(menubar, tearoff=0, font=(FONT, 9))
        add(m_file, [("新建采集任务", lambda: self._switch_page("new"), "Ctrl+N"),
                     ("查看采集结果", lambda: self._switch_page("results"), None), "-",
                     ("打开导出文件夹", self._open_output_dir, None),
                     ("打开数据目录", self._open_data_dir, None), "-",
                     ("退出", self.on_close, None)])
        m_task = tk.Menu(menubar, tearoff=0, font=(FONT, 9))
        add(m_task, [("开始采集", self.on_start, "F5"), ("停止采集", self.on_stop, "Esc"), "-",
                     ("任务历史", self._show_history, "Ctrl+H"), "-",
                     ("高级筛选条件…", self._edit_advanced, None),
                     ("多省批量队列…", self._choose_batch_provinces, None), "-",
                     ("清除当前条件断点", self._clear_current_checkpoint, None)])
        m_set = tk.Menu(menubar, tearoff=0, font=(FONT, 9))
        add(m_set, [("导出与任务设置…", self._show_settings, "Ctrl+,"),
                    ("定时增量监控…", self._show_settings, None)])
        m_help = tk.Menu(menubar, tearoff=0, font=(FONT, 9))
        add(m_help, [("使用说明", self._show_help, "F1"), "-",
                     ("关于检测机构采集助手", self._show_about, None)])
        menubar.add_cascade(label="文件(F)", menu=m_file)
        menubar.add_cascade(label="任务(T)", menu=m_task)
        menubar.add_cascade(label="设置(S)", menu=m_set)
        menubar.add_cascade(label="帮助(H)", menu=m_help)
        self.root.config(menu=menubar)
        self._menubar = menubar

    def _build_header(self):
        bar = tk.Frame(self.root, bg=CARD, height=62)
        bar.pack(fill="x")
        bar.pack_propagate(False)
        inner = tk.Frame(bar, bg=CARD)
        inner.pack(fill="both", expand=True, padx=20)
        left = tk.Frame(inner, bg=CARD)
        left.pack(side="left", fill="y")
        if self._icon_img is not None:
            tk.Label(left, image=self._icon_img, bg=CARD).pack(side="left", padx=(0, 11))
        tbox = tk.Frame(left, bg=CARD)
        tbox.pack(side="left")
        tk.Label(tbox, text=APP_NAME, bg=CARD, fg=TEXT, font=(FONT, 14, "bold")).pack(anchor="w", pady=(11, 0))
        tk.Label(tbox, text="检验检测机构批量筛选与信息汇总", bg=CARD, fg=TEXT_LIGHT,
                 font=(FONT, 9)).pack(anchor="w")
        right = tk.Frame(inner, bg=CARD)
        right.pack(side="right", fill="y")
        tk.Label(right, text="●  公开数据 · 本机运行 · 不上传", bg=SUCCESS_SOFT, fg="#047857",
                 font=(FONT, 8), padx=10, pady=4).pack(side="left", padx=(0, 10))
        tk.Label(right, text=VERSION, bg=BG, fg=TEXT_MID, font=(FONT, 8, "bold"), padx=9, pady=4).pack(side="left")
        tk.Frame(self.root, bg=BORDER, height=1).pack(fill="x")

    def _build_ui(self):
        self._build_native_menu()
        self._build_header()
        self._build_statusbar()
        shell = tk.Frame(self.root, bg=BG)
        shell.pack(fill="both", expand=True)
        self._build_sidebar(shell)
        tk.Frame(shell, bg=BORDER, width=1).pack(side="left", fill="y")
        self.container = tk.Frame(shell, bg=BG)
        self.container.pack(side="left", fill="both", expand=True)
        self.container.grid_rowconfigure(0, weight=1)
        self.container.grid_columnconfigure(0, weight=1)
        self._build_new_task_page()
        self._build_results_page()
        self._build_history_page()
        self._switch_page("new")
        self.root.bind("<F5>", lambda e: self.on_start())
        self.root.bind("<F1>", lambda e: self._show_help())
        self.root.bind("<Escape>", lambda e: self.on_stop())
        self.root.bind("<Control-h>", lambda e: self._show_history())
        self.root.bind("<Control-H>", lambda e: self._show_history())
        self.root.bind("<Control-comma>", lambda e: self._show_settings())
        self.root.bind("<Control-n>", lambda e: self._switch_page("new"))

    def _build_sidebar(self, shell):
        side = tk.Frame(shell, bg=CARD, width=202)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        inner = tk.Frame(side, bg=CARD)
        inner.pack(fill="both", expand=True, padx=12, pady=(10, 0))

        def sec(text, top=12, bottom=4):
            tk.Label(inner, text=text, bg=CARD, fg=TEXT_LIGHT, font=(FONT, 8, "bold")).pack(
                anchor="w", padx=8, pady=(top, bottom))

        sec("工作台", top=4, bottom=4)
        for key, text, icon, cmd in (
                ("new", "新建采集", "\ue710", lambda: self._switch_page("new")),
                ("results", "采集结果", "\ue8fd", lambda: self._switch_page("results")),
                ("history", "任务历史", "\ue81c", lambda: self._show_history())):
            b = NavButton(inner, text=text, icon=icon, command=cmd, width=178, height=40, outer_bg=CARD)
            b.pack(pady=2)
            self.nav_items[key] = b
        sec("管理", top=16, bottom=4)
        for key, text, icon, cmd in (
                ("settings", "设置", "\ue713", self._show_settings),
                ("help", "使用说明", "\ue897", self._show_help)):
            b = NavButton(inner, text=text, icon=icon, command=cmd, width=178, height=40, outer_bg=CARD)
            b.pack(pady=2)
            self.nav_items[key] = b
        bottom = tk.Frame(side, bg=CARD)
        bottom.pack(side="bottom", fill="x", padx=16, pady=14)
        tk.Frame(bottom, bg=BORDER, height=1).pack(fill="x", pady=(0, 9))
        tk.Label(bottom, text="%s  ·  本机处理" % VERSION, bg=CARD, fg=TEXT_LIGHT,
                 font=(FONT, 8)).pack(anchor="w")
        tk.Label(bottom, text="公开数据 · 不采集个人隐私", bg=CARD, fg=TEXT_LIGHT,
                 font=(FONT, 8)).pack(anchor="w", pady=(1, 0))

    def _switch_page(self, name):
        if name not in self.pages:
            return
        for k, f in self.pages.items():
            f.grid_remove()
        self.pages[name].grid(row=0, column=0, sticky="nsew")
        self.active_page = name
        for k, b in self.nav_items.items():
            if k in ("new", "results", "history"):
                b.set_active(k == name)
        if name == "history":
            self._refresh_history_page()
        elif name == "new":
            self._update_task_summary()

    def _page_header(self, parent, title, subtitle, right_builder=None):
        h = tk.Frame(parent, bg=BG)
        h.pack(fill="x", padx=24, pady=(16, 10))
        left = tk.Frame(h, bg=BG)
        left.pack(side="left")
        tk.Label(left, text=title, bg=BG, fg=TEXT, font=(FONT, 16, "bold")).pack(anchor="w")
        tk.Label(left, text=subtitle, bg=BG, fg=TEXT_LIGHT, font=(FONT, 9)).pack(anchor="w", pady=(2, 0))
        if right_builder:
            right_builder(h)
        return h

    def _section_title(self, parent, num, title, desc=None, top=0):
        wrap = tk.Frame(parent, bg=CARD)
        wrap.pack(fill="x", pady=(top, 6))
        row = tk.Frame(wrap, bg=CARD)
        row.pack(fill="x")
        c = tk.Canvas(row, width=24, height=24, bg=CARD, highlightthickness=0, bd=0)
        round_rect(c, 0, 0, 24, 24, 7, fill=PRIMARY_SOFT, outline=PRIMARY_SOFT)
        c.create_text(12, 12, text=str(num), font=(FONT, 9, "bold"), fill=PRIMARY)
        c.pack(side="left", padx=(0, 8))
        tk.Label(row, text=title, bg=CARD, fg=TEXT, font=(FONT, 11, "bold")).pack(side="left")
        if desc:
            tk.Label(wrap, text=desc, bg=CARD, fg=TEXT_LIGHT, font=(FONT, 8), justify="left").pack(
                anchor="w", padx=(32, 0), pady=(2, 0))

    # ================= page: new task =================
    def _build_new_task_page(self):
        page = tk.Frame(self.container, bg=BG)
        self.pages["new"] = page
        self._page_header(
            page, "新建采集任务", "配置采集范围与筛选规则，启动后自动切换到“采集结果”实时查看进度",
            right_builder=lambda h: RoundedButton(
                h, text="查看采集结果 ›", command=lambda: self._switch_page("results"), kind="ghost",
                width=124, height=32, font=(FONT, 9), radius=8, outer_bg=BG).pack(side="right", pady=(8, 0)))

        content = tk.Frame(page, bg=BG)
        content.pack(fill="both", expand=True, padx=24, pady=(0, 16))
        content.grid_columnconfigure(0, weight=1)
        content.grid_columnconfigure(1, minsize=336)
        content.grid_rowconfigure(0, weight=1)

        # 左侧表单卡片
        form_card = RoundedCard(content, radius=14, bg=CARD, border=BORDER, padding=18)
        form_card.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        form = form_card.body

        # 1 采集范围
        self._section_title(form, "1", "采集范围", "可精确到地市/区县；点击“多省…”可一次选择多个省份排队采集", top=0)
        prow = tk.Frame(form, bg=CARD)
        prow.pack(fill="x")
        self.cb_province = ttk.Combobox(prow, textvariable=self.province_var, values=self.site.list_provinces(),
                                        state="readonly", font=(FONT, 10))
        self.cb_province.pack(side="left", fill="x", expand=True)
        self.cb_province.bind("<<ComboboxSelected>>", self._on_province_changed)
        self.btn_batch = RoundedButton(prow, text="多省…", command=self._choose_batch_provinces, kind="secondary",
                                       width=82, height=36, font=(FONT, 9), radius=8, outer_bg=CARD)
        self.btn_batch.pack(side="left", padx=(8, 0))
        self.batch_lbl = tk.Label(form, textvariable=self.batch_summary_var, bg="#EFF6FF", fg=PRIMARY,
                                  font=(FONT, 9), anchor="w", padx=8, pady=4, cursor="hand2")
        self.batch_lbl.bind("<Button-1>", lambda e: self._choose_batch_provinces())

        rrow = tk.Frame(form, bg=CARD)
        rrow.pack(fill="x", pady=(8, 0))
        rrow.grid_columnconfigure(1, weight=1)
        rrow.grid_columnconfigure(3, weight=1)
        tk.Label(rrow, text="地市", bg=CARD, fg=TEXT_MID, font=(FONT, 9)).grid(row=0, column=0, sticky="w")
        self.cb_city = ttk.Combobox(rrow, textvariable=self.city_var, values=self.site.list_cities("山东省"),
                                    state="normal", font=(FONT, 9), width=8)
        self.cb_city.grid(row=0, column=1, sticky="ew", padx=(6, 14))
        self.cb_city.bind("<<ComboboxSelected>>", self._on_city_changed)
        self.cb_city.bind("<FocusOut>", self._on_city_changed)
        tk.Label(rrow, text="区县", bg=CARD, fg=TEXT_MID, font=(FONT, 9)).grid(row=0, column=2, sticky="w")
        self.cb_county = ttk.Combobox(rrow, textvariable=self.county_var, values=[regions.ALL],
                                      state="normal", font=(FONT, 9), width=8)
        self.cb_county.grid(row=0, column=3, sticky="ew", padx=(6, 0))

        # 2 筛选规则
        self._section_title(form, "2", "筛选规则",
                            "只按官网公开的“场所能力明细”原文匹配，不凭企业名称推断", top=12)
        self.cb_preset = ttk.Combobox(form, textvariable=self.preset_var, values=list(PRESETS.keys()),
                                      state="readonly", font=(FONT, 10))
        self.cb_preset.pack(fill="x", pady=(0, 9))
        self.cb_preset.bind("<<ComboboxSelected>>", self._on_preset_changed)

        kw_head = tk.Frame(form, bg=CARD)
        kw_head.pack(fill="x", pady=(0, 5))
        tk.Label(kw_head, text="筛选关键词（任一命中）", bg=CARD, fg=TEXT_MID, font=(FONT, 9, "bold")).pack(side="left")
        adv_link = tk.Label(kw_head, text="高级条件 ›", bg=CARD, fg=PRIMARY, font=(FONT, 9), cursor="hand2")
        adv_link.pack(side="right")
        adv_link.bind("<Button-1>", lambda e: self._edit_advanced())
        tk.Label(kw_head, textvariable=self.kw_count_var, bg=CARD, fg=TEXT_LIGHT, font=(FONT, 8)).pack(side="right", padx=(0, 8))

        kw_box = tk.Frame(form, bg="#FFFFFF", highlightbackground="#D8DFEA", highlightthickness=1)
        kw_box.pack(fill="x")
        self.kw_text = tk.Text(kw_box, height=4, width=1, wrap="word", bd=0, bg="#FFFFFF", fg=TEXT,
                               font=(FONT, 9), padx=9, pady=5, insertbackground=PRIMARY, relief="flat")
        kw_sb = ttk.Scrollbar(kw_box, orient="vertical", command=self.kw_text.yview,
                              style="Custom.Vertical.TScrollbar")
        self.kw_text.configure(yscrollcommand=kw_sb.set)
        kw_sb.pack(side="right", fill="y")
        self.kw_text.pack(side="left", fill="both", expand=True)
        self.kw_text.bind("<<Modified>>", self._on_kw_modified)
        adv_lbl = tk.Label(form, textvariable=self.adv_summary_var, bg=CARD, fg=TEXT_LIGHT,
                           font=(FONT, 8), anchor="w", cursor="hand2")
        adv_lbl.pack(fill="x", pady=(4, 5))
        adv_lbl.bind("<Button-1>", lambda e: self._edit_advanced())

        # 3 采集选项
        self._section_title(form, "3", "采集选项", "“最多采集”按符合条件机构计数：采满即停，不再加载/扫描后续机构", top=12)
        opt = tk.Frame(form, bg=CARD_SOFT)
        opt.pack(fill="x", pady=(0, 7))
        self.chk_valid = ModernCheck(opt, text="仅有效证书", variable=self.only_valid_var,
                                     bg=CARD_SOFT, fg="#334155", font=(FONT, 9), outer_bg=CARD_SOFT)
        self.chk_valid.pack(side="left", padx=(10, 0), pady=6)
        tk.Label(opt, text="最多采集", bg=CARD_SOFT, fg=TEXT_MID, font=(FONT, 9)).pack(side="left", padx=(12, 4))
        self.spin_max = ttk.Spinbox(opt, from_=0, to=99999, textvariable=self.max_count_var,
                                    width=5, font=(FONT, 9))
        self.spin_max.pack(side="left")
        tk.Label(opt, text="家符合条件（0=全部）", bg=CARD_SOFT, fg=TEXT_LIGHT, font=(FONT, 9)).pack(side="left", padx=(4, 10))
        tk.Label(form, text="提示：可随时点击“停止采集”，进度会自动保存；下次同条件启动可选择断点续跑。",
                 bg=CARD, fg=TEXT_LIGHT, font=(FONT, 8)).pack(anchor="w", pady=(0, 8))

        self.form_widgets = [self.cb_province, self.btn_batch, self.cb_city, self.cb_county, self.cb_preset,
                             self.kw_text, self.chk_valid, self.spin_max]

        # 右侧运行摘要 + 操作
        sum_card = RoundedCard(content, radius=14, bg=CARD, border=BORDER, padding=18)
        sum_card.grid(row=0, column=1, sticky="nsew")
        sb = sum_card.body
        tk.Label(sb, text="运行摘要", bg=CARD, fg=TEXT, font=(FONT, 13, "bold")).pack(anchor="w")
        tk.Label(sb, text="开始前请确认以下配置", bg=CARD, fg=TEXT_LIGHT, font=(FONT, 8)).pack(anchor="w", pady=(1, 4))

        btns = tk.Frame(sb, bg=CARD)
        btns.pack(side="bottom", fill="x", pady=(6, 0))
        self.btn_start = RoundedButton(btns, text="开始采集", command=self.on_start, kind="primary",
                                       width=250, height=44, font=(FONT, 11, "bold"), radius=10,
                                       outer_bg=CARD, icon="\ue768")
        self.btn_start.pack(fill="x")
        self.btn_stop = RoundedButton(btns, text="停止采集", command=self.on_stop, kind="secondary",
                                      width=250, height=34, font=(FONT, 9, "bold"), radius=9,
                                      outer_bg=CARD, icon="\ue71a")
        self.btn_stop.pack(fill="x", pady=(6, 0))
        self.btn_stop.set_enabled(False)
        tk.Label(btns, text="快捷键：F5 开始 · Esc 停止", bg=CARD, fg=TEXT_LIGHT,
                 font=(FONT, 8)).pack(pady=(5, 0))

        def sum_row(label, var):
            tk.Label(sb, text=label, bg=CARD, fg=TEXT_LIGHT, font=(FONT, 8)).pack(anchor="w", pady=(5, 0))
            tk.Label(sb, textvariable=var, bg=CARD, fg=TEXT, font=(FONT, 9), justify="left",
                     anchor="w", wraplength=292).pack(anchor="w")
            tk.Frame(sb, bg="#EEF2F7", height=1).pack(fill="x", pady=(4, 0))

        sum_row("采集范围", self.summary_scope_var)
        sum_row("筛选规则", self.summary_preset_var)
        sum_row("关键词条件", self.summary_kw_var)
        sum_row("采集上限", self.summary_quota_var)
        sum_row("证书要求", self.summary_cert_var)
        sum_row("导出方式", self.summary_export_var)

        hint = tk.Frame(sb, bg=PRIMARY_SOFT)
        hint.pack(fill="x", pady=(8, 0))
        tk.Label(hint, text="建议先填“最多采集 10 家”试跑；确认筛选结果符合预期后，\n再改为 0 跑全量。修改导出设置请在左侧“设置”或菜单操作。",
                 bg=PRIMARY_SOFT, fg="#1E40AF", font=(FONT, 8), justify="left", padx=9, pady=6).pack(anchor="w")

    def _update_task_summary(self):
        if not hasattr(self, "kw_text"):
            return
        try:
            prov = self.province_var.get().strip()
            if self.batch_provinces:
                names = "、".join(short_region_name(p) for p in self.batch_provinces[:6])
                if len(self.batch_provinces) > 6:
                    names += " 等"
                scope = "多省批量（%d 省）\n%s" % (len(self.batch_provinces), names)
            else:
                parts = [prov]
                city = self.city_var.get().strip()
                county = self.county_var.get().strip()
                if city and city != regions.ALL:
                    parts.append(city)
                if county and county != regions.ALL:
                    parts.append(county)
                scope = " · ".join(parts)
            self.summary_scope_var.set(scope)
            preset = self.preset_var.get()
            self.summary_preset_var.set(preset)
            if preset == "全部（不筛选）":
                kw = "不筛选，导出该范围内全部机构"
            else:
                kws = self._parse_keywords(self.kw_text.get("1.0", "end-1c"))
                kw = "任一命中 %d 项" % len(kws)
                if self.and_keywords:
                    kw += "；同时具备 %d 项" % len(self.and_keywords)
                if self.not_keywords:
                    kw += "；排除词 %d 项" % len(self.not_keywords)
            self.summary_kw_var.set(kw)
            try:
                mc = int((self.max_count_var.get() or "0").strip())
            except Exception:
                mc = 0
            self.summary_quota_var.set("全部候选机构" if mc <= 0 else ("%d 家符合条件（采满即停）" % mc))
            self.summary_cert_var.set("仅有效证书" if self.only_valid_var.get() else "全部证书状态")
            mode = "自动导出" if self.auto_export else "手动勾选导出"
            folder = os.path.basename(self.export_dir.rstrip("\\/")) or self.export_dir
            self.summary_export_var.set("%s · %s" % (mode, folder))
        except Exception:
            pass

    # ================= page: results =================
    def _icon_badge(self, parent, glyph, fg, bg, size=40):
        c = tk.Canvas(parent, width=size, height=size, bg=parent.cget("bg"), highlightthickness=0, bd=0)
        round_rect(c, 0, 0, size, size, 10, fill=bg, outline=bg)
        c.create_text(size / 2.0, size / 2.0, text=glyph, font=(MDL2, 13), fill=fg)
        return c

    def _stat_card(self, parent, title, color, glyph, soft_bg):
        card = RoundedCard(parent, radius=13, bg=CARD, border=BORDER, padding=0, height=104)
        inner = card.body
        left_icon = self._icon_badge(inner, glyph, color, soft_bg, 40)
        left_icon.pack(side="left", padx=(16, 12), pady=16)
        tb = tk.Frame(inner, bg=CARD)
        tb.pack(side="left", fill="both", expand=True, pady=8)
        tk.Label(tb, text=title, bg=CARD, fg=TEXT_LIGHT, font=(FONT, 9)).pack(anchor="w")
        val = tk.Label(tb, text="0", bg=CARD, fg=color, font=(FONT, 21, "bold"))
        val.pack(anchor="w")
        sub = tk.Label(tb, text="", bg=CARD, fg=TEXT_LIGHT, font=(FONT, 9))
        sub.pack(anchor="w")
        return card, val, sub

    def _build_results_page(self):
        page = tk.Frame(self.container, bg=BG)
        self.pages["results"] = page
        self._page_header(
            page, "采集结果", "实时查看扫描进度、命中机构与导出结果",
            right_builder=lambda h: RoundedButton(
                h, text="‹ 新建采集", command=lambda: self._switch_page("new"), kind="ghost",
                width=108, height=32, font=(FONT, 9), radius=8, outer_bg=BG).pack(side="right", pady=(8, 0)))
        content = tk.Frame(page, bg=BG)
        content.pack(fill="both", expand=True, padx=24, pady=(0, 16))
        self._build_right(content)

    def _build_right(self, parent):
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(2, weight=1)
        stats = tk.Frame(parent, bg=BG)
        stats.grid(row=0, column=0, sticky="ew")
        for i in range(3):
            stats.grid_columnconfigure(i, weight=1)
        c1, self.val_scanned, self.sub_scanned = self._stat_card(
            stats, "已扫描机构", TEXT, "\ue8a5", "#F1F5F9")
        c1.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        c2, self.val_hits, self.sub_hits = self._stat_card(
            stats, "符合条件", SUCCESS, "\ue73e", SUCCESS_SOFT)
        c2.grid(row=0, column=1, sticky="ew", padx=4)
        c3, self.val_time, self.sub_time = self._stat_card(
            stats, "已用时间", PRIMARY, "\ue823", PRIMARY_SOFT)
        c3.grid(row=0, column=2, sticky="ew", padx=(8, 0))

        prog = RoundedCard(parent, radius=13, bg=CARD, border=BORDER, padding=0, height=112)
        prog.grid(row=1, column=0, sticky="ew", pady=(12, 0))
        pin = tk.Frame(prog.body, bg=CARD)
        pin.pack(fill="both", expand=True, padx=18, pady=8)
        top = tk.Frame(pin, bg=CARD)
        top.pack(fill="x")
        tk.Label(top, textvariable=self.status_var, bg=CARD, fg=TEXT, font=(FONT, 11, "bold")).pack(side="left")
        tk.Label(top, textvariable=self.percent_var, bg=CARD, fg=PRIMARY, font=(FONT, 11, "bold")).pack(side="right")
        self.pb = ModernProgress(pin, height=9, radius=5, track="#E5EAF2", fill=PRIMARY, outer_bg=CARD)
        self.pb.pack(fill="x", pady=(10, 8))
        bottom = tk.Frame(pin, bg=CARD)
        bottom.pack(fill="x")
        tk.Label(bottom, textvariable=self.current_var, bg=CARD, fg=TEXT_MID, font=(FONT, 9)).pack(side="left")
        tk.Label(bottom, text="12 线程并发 · 失败自动重跑", bg=CARD, fg=TEXT_LIGHT, font=(FONT, 8)).pack(side="right")

        content = RoundedCard(parent, radius=13, bg=CARD, border=BORDER, padding=0)
        content.grid(row=2, column=0, sticky="nsew", pady=(12, 0))
        content.body.grid_rowconfigure(1, weight=1)
        content.body.grid_columnconfigure(0, weight=1)
        tabbar = tk.Frame(content.body, bg=CARD)
        tabbar.grid(row=0, column=0, sticky="ew", padx=18, pady=(9, 0))

        def make_tab(text, cmd, active):
            f = tk.Frame(tabbar, bg=CARD)
            f.pack(side="left", padx=(0, 16))
            b = tk.Button(f, text=text, command=cmd, bg=CARD, fg=PRIMARY if active else TEXT_LIGHT,
                          activebackground=CARD, activeforeground=PRIMARY, relief="flat", bd=0,
                          highlightthickness=0, font=(FONT, 11, "bold" if active else "normal"),
                          cursor="hand2", padx=1, pady=3)
            b.pack()
            ind = tk.Frame(f, bg=PRIMARY if active else CARD, height=3)
            ind.pack(fill="x", pady=(1, 0))
            return b, ind

        self.tab_hit_btn, self.tab_hit_ind = make_tab("命中机构 (0)", lambda: self._switch_tab("hits"), True)
        self.tab_log_btn, self.tab_log_ind = make_tab("运行日志", lambda: self._switch_tab("log"), False)
        tk.Label(tabbar, textvariable=self.show_count_var, bg=CARD, fg=TEXT_LIGHT,
                 font=(FONT, 9)).pack(side="right", pady=(4, 0))
        tk.Frame(content.body, bg=BORDER, height=1).grid(row=0, column=0, sticky="sew")

        self.pane = tk.Frame(content.body, bg=CARD)
        self.pane.grid(row=1, column=0, sticky="nsew", padx=12, pady=(6, 10))
        self._build_hits_pane()
        self._build_log_pane()
        self.active_tab = "hits"
        self.hits_pane.pack(fill="both", expand=True)

    def _build_hits_pane(self):
        self.hits_pane = tk.Frame(self.pane, bg=CARD)
        tb = tk.Frame(self.hits_pane, bg=CARD)
        tb.pack(fill="x", pady=(4, 9))
        search_wrap = tk.Frame(tb, bg=CARD, highlightbackground="#D8DFEA", highlightthickness=1)
        search_wrap.pack(side="left", padx=(0, 7))
        tk.Label(search_wrap, text="\ue721", bg=CARD, fg=TEXT_LIGHT, font=(MDL2, 9)).pack(side="left", padx=(7, 2))
        self.search_entry = tk.Entry(search_wrap, textvariable=self.search_var, width=20, bd=0,
                                     bg="#FFFFFF", fg=TEXT, font=(FONT, 9), relief="flat")
        self.search_entry.pack(side="left", padx=(0, 6), pady=5)
        self.search_ph = tk.Label(search_wrap, text="搜索企业 / 证书 / 范围", bg="#FFFFFF", fg="#A7B3C4",
                                  font=(FONT, 9))
        self.search_ph.place(x=25, rely=0.5, anchor="w")
        self.search_ph.bind("<Button-1>", lambda e: (self.search_ph.place_forget(), self.search_entry.focus_set()))
        self.search_entry.bind("<FocusIn>", lambda e: self.search_ph.place_forget())
        self.search_entry.bind("<FocusOut>", lambda e: self._update_search_placeholder())
        self.search_var.trace_add("write", lambda *a: (self._update_search_placeholder(), self._schedule_refresh_hits()))

        self.cb_fcity = ttk.Combobox(tb, textvariable=self.filter_city_var, values=["全部地市"],
                                     state="readonly", font=(FONT, 9), width=8)
        self.cb_fcity.pack(side="left", padx=(0, 5))
        self.cb_fcity.bind("<<ComboboxSelected>>", lambda e: self._refresh_hit_tree())
        self.cb_fcat = ttk.Combobox(tb, textvariable=self.filter_cat_var, values=["全部类别"],
                                    state="readonly", font=(FONT, 9), width=8)
        self.cb_fcat.pack(side="left", padx=(0, 5))
        self.cb_fcat.bind("<<ComboboxSelected>>", lambda e: self._refresh_hit_tree())
        self.cb_sort = ttk.Combobox(tb, textvariable=self.sort_var, values=["按序号", "按企业名称", "按地市", "按命中项数"],
                                    state="readonly", font=(FONT, 9), width=10)
        self.cb_sort.pack(side="left", padx=(0, 5))
        self.cb_sort.bind("<<ComboboxSelected>>", lambda e: self._refresh_hit_tree())

        self.btn_export_sel = RoundedButton(tb, text="导出所选 (0)", command=self._export_selected, kind="soft",
                                            width=124, height=32, font=(FONT, 9, "bold"), radius=8,
                                            outer_bg=CARD, icon="\ue896")
        self.btn_export_sel.pack(side="right")
        self.btn_check_all = RoundedButton(tb, text="全选", command=self._toggle_check_all_visible, kind="secondary",
                                           width=58, height=32, font=(FONT, 9), radius=8, outer_bg=CARD)
        self.btn_check_all.pack(side="right", padx=(0, 6))
        self.export_btn_text.set("导出所选 (0)")

        tree_wrap = tk.Frame(self.hits_pane, bg=CARD)
        tree_wrap.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(tree_wrap, columns=("sel", "idx", "name", "city", "cert", "cnt", "items"),
                                 show="headings", selectmode="browse")
        heads = [("sel", "选", 32, "center", False), ("idx", "#", 38, "center", False),
                 ("name", "企业名称", 200, "w", True), ("city", "所在地市", 96, "w", True),
                 ("cert", "证书编号", 104, "center", False), ("cnt", "命中", 50, "center", False),
                 ("items", "环境检测范围 / 项目", 240, "w", True)]
        for cid, text, width, anchor, stretch in heads:
            self.tree.heading(cid, text=text, anchor=anchor)
            self.tree.column(cid, width=width, minwidth=32 if not stretch else 80, anchor=anchor, stretch=stretch)
        vsb = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.tree.yview,
                            style="Custom.Vertical.TScrollbar")
        self.tree.configure(yscrollcommand=vsb.set)
        vsb.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.tag_configure("odd", background="#F8FAFC")
        self.tree.bind("<Button-1>", self._on_tree_click)
        self.tree.bind("<Double-1>", self._open_selected_hit)
        self.empty_box = tk.Frame(tree_wrap, bg=CARD)
        tk.Label(self.empty_box, text="\ue8a5", bg=CARD, fg="#CBD5E1", font=(MDL2, 30)).pack()
        self.empty_title = tk.Label(self.empty_box, text="暂无采集结果", bg=CARD, fg="#64748B",
                                    font=(FONT, 12, "bold"))
        self.empty_title.pack(pady=(6, 2))
        self.empty_desc = tk.Label(self.empty_box, text="在左侧“新建采集”配置条件并开始采集\n符合条件的企业会实时显示在这里",
                                   bg=CARD, fg=TEXT_LIGHT, font=(FONT, 9), justify="center")
        self.empty_desc.pack()
        self._show_empty("empty")

    def _build_log_pane(self):
        self.log_pane = tk.Frame(self.pane, bg="#0B1220")
        self.log_text = tk.Text(self.log_pane, bg="#0B1220", fg="#CBD5E1", bd=0, relief="flat",
                                font=(MONO, 9), padx=12, pady=10, wrap="word", state="disabled",
                                insertbackground="#FFFFFF")
        lsb = ttk.Scrollbar(self.log_pane, orient="vertical", command=self.log_text.yview,
                            style="Custom.Vertical.TScrollbar")
        self.log_text.configure(yscrollcommand=lsb.set)
        lsb.pack(side="right", fill="y")
        self.log_text.pack(side="left", fill="both", expand=True)
        self.log_text.tag_configure("time", foreground="#64748B")
        self.log_text.tag_configure("info", foreground="#CBD5E1")
        self.log_text.tag_configure("hit", foreground="#4ADE80")
        self.log_text.tag_configure("warn", foreground="#FBBF24")
        self.log_text.tag_configure("err", foreground="#F87171")

    def _build_statusbar(self):
        bar = tk.Frame(self.root, bg=CARD)
        bar.pack(side="bottom", fill="x")
        tk.Frame(bar, bg=BORDER, height=1).pack(fill="x", side="top")
        inner = tk.Frame(bar, bg=CARD)
        inner.pack(fill="x", padx=20, pady=5)
        self.dot_lbl = tk.Label(inner, textvariable=self.dot_var, bg=CARD, fg=SUCCESS, font=(FONT, 9))
        self.dot_lbl.pack(side="left")
        tk.Label(inner, text="  数据来源：cx.cnca.cn（全国认证认可信息公共服务平台）", bg=CARD,
                 fg=TEXT_LIGHT, font=(FONT, 8)).pack(side="left")
        tk.Label(inner, text="%s · F5 开始 · Esc 停止 · 自动轮换会话 · 本机处理" % VERSION, bg=CARD,
                 fg=TEXT_LIGHT, font=(FONT, 8)).pack(side="right")

    # ================= init values =================
    def _apply_initial_settings(self):
        self._on_preset_changed(initial=True)
        self.and_keywords = list(self._saved_and)
        self.not_keywords = list(self._saved_not)
        self._saved_keywords = None
        self._saved_and = []
        self._saved_not = []
        self._update_region_options(initial=True)
        self._update_batch_ui()
        self._update_adv_summary()
        self._update_export_summary()
        try:
            self.max_count_var.trace_add("write", lambda *a: self._update_task_summary())
            self.only_valid_var.trace_add("write", lambda *a: self._update_task_summary())
        except Exception:
            pass
        self._update_task_summary()
        self.sub_scanned.configure(text="共 0 家")
        self.sub_hits.configure(text="命中率 0.0%")
        self.val_time.configure(text="00:00")
        self.sub_time.configure(text="预计剩余 --:--")
        self._append_log("检测机构采集助手 %s 已启动。" % VERSION, "info")
        self._append_log("默认环境检测；可切换省份/地市/区县、多省排队、高级条件，右上角可打开设置与任务历史。", "info")

    # ================= region / preset / settings helpers =================
    def _update_region_options(self, initial=False):
        prov = self.province_var.get()
        cities = self.site.list_cities(prov)
        self.cb_city.configure(values=cities)
        if not initial:
            self.city_var.set(regions.ALL)
        if self.city_var.get() not in cities:
            self.city_var.set(regions.ALL)
        counties = self.site.list_counties(prov, self.city_var.get())
        self.cb_county.configure(values=counties)
        if not initial and self.county_var.get() not in counties:
            self.county_var.set(regions.ALL)
        if self.county_var.get() not in counties:
            self.county_var.set(regions.ALL)

    def _on_province_changed(self, _evt=None):
        self._update_region_options()
        self._update_task_summary()

    def _on_city_changed(self, _evt=None):
        city = self.city_var.get().strip() or regions.ALL
        self.city_var.set(city)
        counties = self.site.list_counties(self.province_var.get(), city)
        self.cb_county.configure(values=counties)
        if self.county_var.get() not in counties:
            self.county_var.set(regions.ALL)
        self._update_task_summary()

    def _on_kw_modified(self, _evt=None):
        if self._updating:
            return
        try:
            self.kw_text.edit_modified(False)
        except Exception:
            pass
        self._update_kw_count()

    def _update_kw_count(self):
        if self.preset_var.get() == "全部（不筛选）":
            self.kw_count_var.set("不筛选")
            self._update_task_summary()
            return
        try:
            kws = self._parse_keywords(self.kw_text.get("1.0", "end-1c"))
        except Exception:
            kws = []
        self.kw_count_var.set("共 %d 个" % len(kws))
        self._update_task_summary()

    def _update_adv_summary(self):
        if self.preset_var.get() == "全部（不筛选）":
            self.adv_summary_var.set("高级条件：当前“全部”不筛选，不生效")
            self._update_task_summary()
            return
        a = len(self.and_keywords)
        n = len(self.not_keywords)
        if a or n:
            self.adv_summary_var.set("高级条件：同时具备 %d 项 ｜ 排除词 %d 项（点击修改）" % (a, n))
        else:
            self.adv_summary_var.set("高级条件：未设置同时具备/排除项（点击设置）")
        self._update_task_summary()

    def _update_export_summary(self):
        mode = "自动导出" if self.auto_export else "手动勾选导出"
        folder = os.path.basename(self.export_dir.rstrip("/\\")) or self.export_dir
        cols = len(self.export_columns)
        self.export_summary_var.set("%s · %s\n导出列 %d 项可选%s · 可在「设置」菜单修改" % (
            mode, folder, cols, " · 按地市分表" if self.split_city else ""))
        self._update_task_summary()

    def _on_preset_changed(self, _evt=None, initial=False):
        preset = self.preset_var.get()
        cfg = PRESETS.get(preset, {})
        self._updating = True
        try:
            self.kw_text.configure(state="normal", bg="#FFFFFF")
            self.kw_text.delete("1.0", "end")
            if preset == "全部（不筛选）":
                self.kw_text.insert("1.0", "")
                self.kw_text.configure(state="disabled", bg="#F8FAFC")
            else:
                if initial and self._saved_keywords is not None:
                    text = self._saved_keywords
                elif preset == "自定义关键词":
                    text = ""
                else:
                    text = "、".join(cfg.get("keywords", []))
                self.kw_text.insert("1.0", text)
            try:
                self.kw_text.edit_modified(False)
            except Exception:
                pass
        finally:
            self._updating = False
        self._update_kw_count()
        self._update_adv_summary()
        self._update_task_summary()

    def _parse_keywords(self, raw):
        parts = re.split(r"[,，、;；\n\r\t]+", raw or "")
        out = []
        for p in parts:
            p = p.strip()
            if p and p not in out:
                out.append(p)
        return out

    def _edit_advanced(self):
        if self.preset_var.get() == "全部（不筛选）":
            messagebox.showinfo("提示", "当前筛选类型为“全部（不筛选）”，高级条件不生效。\n请先切换为环境检测、自定义关键词等筛选类型。", parent=self.root)
            return
        win = tk.Toplevel(self.root)
        win.title("高级条件组合")
        win.geometry("600x500")
        win.configure(bg=CARD)
        win.transient(self.root)
        win.grab_set()
        try:
            win.iconbitmap(resource_path("app_icon.ico"))
        except Exception:
            pass
        frm = tk.Frame(win, bg=CARD)
        frm.pack(fill="both", expand=True, padx=18, pady=14)
        tk.Label(frm, text="高级条件（在基础关键词之上生效）", bg=CARD, fg=TEXT, font=(FONT, 11, "bold")).pack(anchor="w")
        tk.Label(frm, text="① 任一命中（OR）：基础关键词，命中任一能力项即符合\n② 同时具备（AND）：下列每个词都必须在机构能力项中出现\n③ 排除词（NOT）：能力项包含这些词时不计入命中", bg=CARD, fg=TEXT_MID,
                 font=(FONT, 8), justify="left").pack(anchor="w", pady=(4, 8))

        def make_box(label, init_text, height=3):
            tk.Label(frm, text=label, bg=CARD, fg=TEXT_MID, font=(FONT, 8, "bold")).pack(anchor="w", pady=(6, 2))
            box = tk.Frame(frm, bg=CARD, highlightbackground="#CBD5E1", highlightthickness=1)
            box.pack(fill="x")
            t = tk.Text(box, height=height, width=1, wrap="word", bd=0, bg="#FFFFFF", fg=TEXT,
                        font=(FONT, 9), padx=7, pady=4, relief="flat")
            t.insert("1.0", init_text)
            t.pack(fill="both", expand=True)
            return t

        t_or = make_box("任一命中（OR，多个词用“、”或逗号分隔）", self.kw_text.get("1.0", "end-1c"), 3)
        t_and = make_box("同时具备（AND，全部满足；可留空）", "、".join(self.and_keywords), 2)
        t_not = make_box("排除词（NOT，含这些词的能力项不计入；可留空）", "、".join(self.not_keywords), 2)

        def ok():
            or_kw = self._parse_keywords(t_or.get("1.0", "end-1c"))
            if not or_kw and not self._parse_keywords(t_and.get("1.0", "end-1c")):
                messagebox.showwarning("提示", "请至少填写“任一命中”或“同时具备”中的一项。", parent=win)
                return
            self._updating = True
            try:
                self.kw_text.configure(state="normal")
                self.kw_text.delete("1.0", "end")
                self.kw_text.insert("1.0", "、".join(or_kw))
                self.kw_text.edit_modified(False)
            finally:
                self._updating = False
            self.and_keywords = self._parse_keywords(t_and.get("1.0", "end-1c"))
            self.not_keywords = self._parse_keywords(t_not.get("1.0", "end-1c"))
            self._update_kw_count()
            self._update_adv_summary()
            win.destroy()

        btns = tk.Frame(frm, bg=CARD)
        btns.pack(fill="x", pady=(10, 0))
        RoundedButton(btns, text="保存条件", command=ok, kind="primary", width=96, height=34,
                      font=(FONT, 9, "bold"), radius=7, outer_bg=CARD).pack(side="right")
        RoundedButton(btns, text="取消", command=win.destroy, kind="secondary", width=76, height=34,
                      font=(FONT, 9), radius=7, outer_bg=CARD).pack(side="right", padx=(0, 8))

    # ================= batch provinces =================
    def _choose_batch_provinces(self):
        if self.running:
            return
        win = tk.Toplevel(self.root)
        win.title("多省批量排队")
        win.geometry("680x550")
        win.configure(bg=CARD)
        win.transient(self.root)
        win.grab_set()
        try:
            win.iconbitmap(resource_path("app_icon.ico"))
        except Exception:
            pass
        tk.Label(win, text="选择需要依次采集的省份（按省份列表顺序排队执行；多省模式不启用市/区县筛选）",
                 bg=CARD, fg=TEXT, font=(FONT, 10, "bold")).pack(anchor="w", padx=16, pady=(12, 6))
        frm = tk.Frame(win, bg=CARD)
        frm.pack(fill="both", expand=True, padx=16)
        provinces = self.site.list_provinces()
        initial = set(self.batch_provinces or [self.province_var.get()])
        vars_ = {}
        for i, p in enumerate(provinces):
            v = tk.BooleanVar(value=(p in initial))
            vars_[p] = v
            cb = ModernCheck(frm, text=p, variable=v, bg=CARD, fg="#334155", font=(FONT, 9),
                             outer_bg=CARD)
            cb.grid(row=i // 3, column=i % 3, sticky="w", padx=8, pady=4)
        bottom = tk.Frame(win, bg=CARD)
        bottom.pack(fill="x", padx=16, pady=10)

        def all_sel(val):
            for v in vars_.values():
                v.set(val)

        RoundedButton(bottom, text="全选", command=lambda: all_sel(True), kind="secondary", width=60,
                      height=30, font=(FONT, 8), radius=7, outer_bg=CARD).pack(side="left")
        RoundedButton(bottom, text="清空", command=lambda: all_sel(False), kind="secondary", width=60,
                      height=30, font=(FONT, 8), radius=7, outer_bg=CARD).pack(side="left", padx=(6, 0))

        def confirm():
            selected = [p for p in provinces if vars_[p].get()]
            if not selected:
                self.batch_provinces = []
            elif len(selected) == 1:
                self.batch_provinces = []
                self.province_var.set(selected[0])
                self._update_region_options()
            else:
                self.batch_provinces = selected
            self._update_batch_ui()
            win.destroy()

        RoundedButton(bottom, text="确定", command=confirm, kind="primary", width=86, height=32,
                      font=(FONT, 9, "bold"), radius=7, outer_bg=CARD).pack(side="right")
        RoundedButton(bottom, text="取消", command=win.destroy, kind="secondary", width=74, height=32,
                      font=(FONT, 9), radius=7, outer_bg=CARD).pack(side="right", padx=(0, 8))

    def _update_batch_ui(self):
        if self.batch_provinces:
            names = "、".join(short_region_name(p) for p in self.batch_provinces[:6])
            if len(self.batch_provinces) > 6:
                names += " 等"
            self.batch_summary_var.set("批量：%s（%d 省） 点击修改" % (names, len(self.batch_provinces)))
            self.batch_lbl.pack(fill="x", pady=(0, 4), after=self.btn_batch.master)
            if not self.running:
                self.cb_province.configure(state="disabled")
                self.cb_city.configure(state="disabled")
                self.cb_county.configure(state="disabled")
                self.city_var.set(regions.ALL)
                self.county_var.set(regions.ALL)
        else:
            self.batch_summary_var.set("")
            try:
                self.batch_lbl.pack_forget()
            except Exception:
                pass
            if not self.running:
                self.cb_province.configure(state="readonly")
                self.cb_city.configure(state="normal")
                self.cb_county.configure(state="normal")
        try:
            self._update_task_summary()
        except Exception:
            pass

    # ================= settings dialog =================
    def _show_settings(self):
        win = tk.Toplevel(self.root)
        win.title("设置")
        win.geometry("740x720")
        win.configure(bg=BG)
        win.transient(self.root)
        win.grab_set()
        try:
            win.iconbitmap(resource_path("app_icon.ico"))
        except Exception:
            pass
        # header
        head = tk.Frame(win, bg=CARD, height=62)
        head.pack(fill="x")
        head.pack_propagate(False)
        hi = tk.Frame(head, bg=CARD)
        hi.pack(fill="both", expand=True, padx=18)
        tk.Label(hi, text="设置", bg=CARD, fg=TEXT, font=(FONT, 14, "bold")).pack(anchor="w", pady=(10, 0))
        tk.Label(hi, text="导出方式、导出列、按地市分表与定时增量监控", bg=CARD, fg=TEXT_LIGHT,
                 font=(FONT, 8)).pack(anchor="w")
        tk.Frame(win, bg=BORDER, height=1).pack(fill="x")

        body = tk.Frame(win, bg=BG)
        body.pack(fill="both", expand=True, padx=16, pady=12)

        def section(parent, title, desc=None):
            wrap = tk.Frame(parent, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
            wrap.pack(fill="x", pady=(0, 10))
            inner = tk.Frame(wrap, bg=CARD)
            inner.pack(fill="x", padx=14, pady=11)
            tk.Label(inner, text=title, bg=CARD, fg=TEXT, font=(FONT, 10, "bold")).pack(anchor="w")
            if desc:
                tk.Label(inner, text=desc, bg=CARD, fg=TEXT_LIGHT, font=(FONT, 8), justify="left").pack(anchor="w", pady=(2, 6))
            return inner

        # ---------- export settings ----------
        sec1 = section(body, "导出设置")
        v_auto = tk.BooleanVar(value=self.auto_export)
        ModernCheck(sec1, text="自动导出（任务完成后自动生成 Excel 到下方文件夹；关闭则手动勾选导出）",
                    variable=v_auto, bg=CARD, fg="#334155", font=(FONT, 9), outer_bg=CARD).pack(anchor="w")
        tk.Label(sec1, text="开启自动导出后，若在结果页点击“导出所选”会先弹出确认提示。", bg=CARD,
                 fg=TEXT_LIGHT, font=(FONT, 8)).pack(anchor="w", padx=(26, 0), pady=(1, 8))

        row = tk.Frame(sec1, bg=CARD)
        row.pack(fill="x", pady=(0, 8))
        tk.Label(row, text="导出文件夹", bg=CARD, fg=TEXT_MID, font=(FONT, 8, "bold")).pack(side="left")
        v_dir = tk.StringVar(value=self.export_dir)
        ebox = tk.Frame(row, bg="#FFFFFF", highlightbackground="#D8DFEA", highlightthickness=1)
        ebox.pack(side="left", fill="x", expand=True, padx=(8, 6))
        tk.Entry(ebox, textvariable=v_dir, font=(FONT, 9), bd=0, bg="#FFFFFF", fg=TEXT,
                 relief="flat").pack(fill="x", padx=7, pady=5)

        def choose_dir():
            d = filedialog.askdirectory(parent=win, initialdir=v_dir.get() or desktop_dir(), title="选择导出文件夹")
            if d:
                v_dir.set(d)

        RoundedButton(row, text="选择…", command=choose_dir, kind="secondary", width=66, height=30,
                      font=(FONT, 8), radius=7, outer_bg=CARD).pack(side="left")

        v_split = tk.BooleanVar(value=self.split_city)
        ModernCheck(sec1, text="按地市拆分工作表（自动导出和手动导出 xlsx 时为每个地市生成单独 Sheet）",
                    variable=v_split, bg=CARD, fg="#334155", font=(FONT, 8), outer_bg=CARD).pack(anchor="w", pady=(0, 8))
        tk.Label(sec1, text="导出列（序号、企业名称、地市、区县、证书编号、检测范围/项目 为核心列始终导出）",
                 bg=CARD, fg=TEXT_MID, font=(FONT, 8, "bold")).pack(anchor="w", pady=(0, 4))
        col_frame = tk.Frame(sec1, bg=CARD_SOFT)
        col_frame.pack(fill="x")
        col_labels = {k: h for k, h, core, _ in exporter.COLUMN_DEFS}
        col_vars = {}
        opt_keys = list(exporter.OPTIONAL_COLUMN_KEYS)
        for i, k in enumerate(opt_keys):
            var = tk.BooleanVar(value=(k in self.export_columns))
            col_vars[k] = var
            cb = ModernCheck(col_frame, text=col_labels.get(k, k), variable=var, bg=CARD_SOFT,
                             fg="#475569", font=(FONT, 8), outer_bg=CARD_SOFT)
            cb.grid(row=i // 5, column=i % 5, sticky="w", padx=(6, 4), pady=4)
            col_frame.grid_columnconfigure(i % 5, weight=1)

        # ---------- schedule ----------
        sec2 = section(body, "定时增量监控",
                       "按保存时左侧的任务配置（省份/多省、筛选条件、导出文件夹）每天自动采集，\n"
                       "只导出相比上次新增的符合条件机构；创建后本程序无需保持打开。")
        srow = tk.Frame(sec2, bg=CARD)
        srow.pack(fill="x", pady=(0, 6))
        v_sched = tk.BooleanVar(value=monitor.query_task())
        ModernCheck(srow, text="启用每日定时", variable=v_sched, bg=CARD, fg="#334155",
                    font=(FONT, 8), outer_bg=CARD).pack(side="left")
        tk.Label(srow, text="运行时间", bg=CARD, fg=TEXT_MID, font=(FONT, 8, "bold")).pack(side="left", padx=(22, 6))
        cfg_old = monitor.load_config() or {}
        v_time = tk.StringVar(value=cfg_old.get("time", "08:00"))
        tbox = tk.Frame(srow, bg="#FFFFFF", highlightbackground="#D8DFEA", highlightthickness=1)
        tbox.pack(side="left")
        tk.Entry(tbox, textvariable=v_time, width=7, font=(FONT, 9), bd=0, bg="#FFFFFF", fg=TEXT,
                 relief="flat", justify="center").pack(padx=4, pady=3)
        tk.Label(srow, text="格式 HH:MM", bg=CARD, fg=TEXT_LIGHT, font=(FONT, 8)).pack(side="left", padx=(6, 0))

        sbtn = tk.Frame(sec2, bg=CARD)
        sbtn.pack(fill="x", pady=(2, 4))
        sched_status = tk.Label(sec2, text=("当前状态：已创建计划任务" if monitor.query_task() else "当前状态：未创建计划任务"),
                                bg=CARD, fg=TEXT_MID, font=(FONT, 8), justify="left", wraplength=620)
        sched_status.pack(anchor="w", pady=(2, 0))

        def apply_settings():
            self.auto_export = bool(v_auto.get())
            d = v_dir.get().strip() or default_export_dir()
            self.export_dir = d
            self.split_city = bool(v_split.get())
            self.export_columns = [k for k in opt_keys if col_vars[k].get()]
            self._save_settings()
            self._update_export_summary()

        def save_and_close():
            apply_settings()
            win.destroy()

        def make_sched():
            apply_settings()
            t = (v_time.get() or "").strip()
            if not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", t):
                messagebox.showwarning("提示", "时间格式请填写 HH:MM，例如 08:00。", parent=win)
                return
            try:
                spec = self._get_form_values(validate=True)
            except ValueError as e:
                messagebox.showwarning("提示", str(e), parent=win)
                return
            provinces = spec["provinces"]
            jobs_cfg = []
            for p in provinces:
                jobs_cfg.append({
                    "province": p,
                    "city": spec["city"] if len(provinces) == 1 else "",
                    "county": spec["county"] if len(provinces) == 1 else "",
                    "preset": spec["preset"],
                    "keywords": spec["keywords"],
                    "exclude": spec["exclude"],
                    "and_keywords": spec["and_keywords"],
                    "not_keywords": spec["not_keywords"],
                    "filtering": spec["filtering"],
                    "only_valid": spec["only_valid"],
                    "max_count": 0,
                    "site_id": self.site_id,
                })
            cfg = {
                "time": t,
                "export_dir": self.export_dir,
                "export_columns": self.export_columns,
                "split_city": self.split_city,
                "site_id": self.site_id,
                "jobs": jobs_cfg,
            }
            monitor.save_config(cfg)
            if getattr(sys, "frozen", False):
                cmd = '"%s" --scheduled' % sys.executable
            else:
                cmd = '"%s" "%s" --scheduled' % (sys.executable, os.path.abspath(__file__))
            ok, msg = monitor.create_task(t, cmd)
            if ok:
                sched_status.configure(text="当前状态：已创建每日定时任务（每天 %s）\n采集条件已保存为当前配置。" % t, fg=SUCCESS)
                v_sched.set(True)
                messagebox.showinfo("定时监控", "已创建每日定时任务：每天 %s 运行。\n电脑需保持开机并登录当前用户。" % t, parent=win)
            else:
                sched_status.configure(text="创建失败：%s" % msg[:180], fg=DANGER)
                messagebox.showerror("创建失败", "无法创建计划任务：\n%s" % msg[:300], parent=win)

        def del_sched():
            ok, msg = monitor.delete_task()
            if ok:
                sched_status.configure(text="当前状态：已删除计划任务", fg=TEXT_MID)
                v_sched.set(False)
            else:
                sched_status.configure(text="删除失败：%s" % msg[:180], fg=DANGER)

        RoundedButton(sbtn, text="保存并创建/更新定时任务", command=make_sched, kind="soft", width=190,
                      height=32, font=(FONT, 8, "bold"), radius=7, outer_bg=CARD).pack(side="left")
        RoundedButton(sbtn, text="删除定时任务", command=del_sched, kind="secondary", width=100,
                      height=32, font=(FONT, 8), radius=7, outer_bg=CARD).pack(side="left", padx=(8, 0))
        tk.Label(sec2, text="提示：定时任务按保存时左侧界面条件执行；修改条件后请重新点击“保存并创建/更新定时任务”。",
                 bg=CARD, fg=TEXT_LIGHT, font=(FONT, 8), justify="left").pack(anchor="w", pady=(2, 0))

        # footer
        foot = tk.Frame(win, bg=CARD)
        foot.pack(fill="x", side="bottom")
        tk.Frame(foot, bg=BORDER, height=1).pack(fill="x", side="top")
        fin = tk.Frame(foot, bg=CARD)
        fin.pack(fill="x", padx=18, pady=10)
        RoundedButton(fin, text="保存设置", command=save_and_close, kind="primary", width=104, height=34,
                      font=(FONT, 9, "bold"), radius=7, outer_bg=CARD).pack(side="right")
        RoundedButton(fin, text="取消", command=win.destroy, kind="secondary", width=78, height=34,
                      font=(FONT, 9), radius=7, outer_bg=CARD).pack(side="right", padx=(0, 8))

    # ================= page: history =================
    def _build_history_page(self):
        page = tk.Frame(self.container, bg=BG)
        self.pages["history"] = page
        self._page_header(
            page, "任务历史", "每次采集自动记录条件、数量与导出文件；可回填条件重新采集",
            right_builder=lambda h: RoundedButton(
                h, text="刷新", command=self._refresh_history_page, kind="ghost", width=70,
                height=32, font=(FONT, 9), radius=8, outer_bg=BG, icon="\ue72c").pack(side="right", pady=(8, 0)))
        content = tk.Frame(page, bg=BG)
        content.pack(fill="both", expand=True, padx=24, pady=(0, 16))
        card = RoundedCard(content, radius=14, bg=CARD, border=BORDER, padding=16)
        card.pack(fill="both", expand=True)
        body = card.body
        bar = tk.Frame(body, bg=CARD)
        bar.pack(fill="x", pady=(0, 10))
        for text, cmd, kind, w in (
                ("打开文件", self._hist_open_file, "primary", 82),
                ("打开所在文件夹", self._hist_open_folder, "secondary", 120),
                ("按此条件填入", self._hist_apply, "secondary", 104),
                ("删除记录", self._hist_delete, "secondary", 82),
                ("清空历史", self._hist_clear, "danger", 82)):
            RoundedButton(bar, text=text, command=cmd, kind=kind, width=w, height=32,
                          font=(FONT, 8, "bold" if kind == "primary" else "normal"), radius=8,
                          outer_bg=CARD).pack(side="left", padx=(0, 6))
        tk.Label(bar, text="最多保留 200 条 · 双击行可打开导出文件", bg=CARD, fg=TEXT_LIGHT,
                 font=(FONT, 8)).pack(side="right")
        wrap = tk.Frame(body, bg=CARD)
        wrap.pack(fill="both", expand=True)
        cols = ("time", "type", "prov", "cond", "scanned", "hits", "status", "out")
        self.hist_tv = ttk.Treeview(wrap, columns=cols, show="headings", selectmode="browse")
        for cid, text, w, anchor, stretch in (
                ("time", "时间", 138, "center", False), ("type", "类型", 84, "center", False),
                ("prov", "省份/地区", 138, "w", False), ("cond", "筛选条件", 250, "w", True),
                ("scanned", "扫描", 58, "center", False), ("hits", "命中", 48, "center", False),
                ("status", "状态", 76, "center", False), ("out", "导出文件", 240, "w", True)):
            self.hist_tv.heading(cid, text=text, anchor=anchor)
            self.hist_tv.column(cid, width=w, anchor=anchor, stretch=stretch)
        vsb = ttk.Scrollbar(wrap, orient="vertical", command=self.hist_tv.yview,
                            style="Custom.Vertical.TScrollbar")
        self.hist_tv.configure(yscrollcommand=vsb.set)
        vsb.pack(side="right", fill="y")
        self.hist_tv.pack(side="left", fill="both", expand=True)
        self.hist_tv.tag_configure("odd", background="#F8FAFC")
        self.hist_tv.bind("<Double-1>", lambda e: self._hist_open_file())
        self.hist_empty = tk.Label(wrap, text="暂无任务历史\n完成一次采集后，记录会自动出现在这里",
                                   bg=CARD, fg=TEXT_LIGHT, font=(FONT, 10), justify="center")
        self.hist_empty.place(relx=0.5, rely=0.52, anchor="center")
        self._refresh_history_page()

    def _refresh_history_page(self):
        if not hasattr(self, "hist_tv"):
            return
        for i in self.hist_tv.get_children():
            self.hist_tv.delete(i)
        self.hist_records = history_mod.load_history()
        for i, rec in enumerate(self.hist_records):
            reg = " / ".join([x for x in (rec.get("province", ""), rec.get("city", ""), rec.get("county", "")) if x and x != "全部"])
            kws = rec.get("keywords") or []
            cond = rec.get("preset", "") + (("：" + "、".join(kws[:2]) + ("…" if len(kws) > 2 else "")) if kws else "")
            out = rec.get("output", "")
            out_disp = os.path.basename(out) if out else "（未自动导出）"
            self.hist_tv.insert("", "end", iid=str(i), values=(
                rec.get("time", ""), rec.get("type", "常规") or "常规", reg, cond,
                rec.get("scanned", 0), rec.get("hits", 0), rec.get("status", ""), out_disp),
                tags=("odd" if i % 2 == 1 else "",))
        if self.hist_records:
            self.hist_empty.place_forget()
        else:
            self.hist_empty.place(relx=0.5, rely=0.52, anchor="center")

    def _history_selected(self):
        sel = self.hist_tv.selection()
        if not sel:
            messagebox.showinfo("提示", "请先在列表中选择一条任务记录。", parent=self.root)
            return None
        try:
            idx = int(sel[0])
            if 0 <= idx < len(self.hist_records):
                return self.hist_records[idx]
        except Exception:
            pass
        return None

    def _hist_open_file(self):
        rec = self._history_selected()
        if not rec:
            return
        p = rec.get("output", "")
        if p and os.path.exists(p):
            try:
                os.startfile(p)
            except Exception as e:
                messagebox.showinfo("提示", str(e), parent=self.root)
        else:
            messagebox.showinfo("提示", "该记录没有可打开的导出文件（未开启自动导出或文件已移动）。", parent=self.root)

    def _hist_open_folder(self):
        rec = self._history_selected()
        if not rec:
            return
        p = rec.get("output", "")
        folder = os.path.dirname(p) if p and os.path.exists(p) else self.export_dir
        try:
            os.makedirs(folder, exist_ok=True)
            os.startfile(folder)
        except Exception as e:
            messagebox.showinfo("提示", str(e), parent=self.root)

    def _hist_apply(self):
        rec = self._history_selected()
        if not rec:
            return
        if self.running:
            messagebox.showinfo("提示", "任务运行中，暂不能载入历史条件。", parent=self.root)
            return
        self._apply_history_record(rec)
        self._switch_page("new")

    def _hist_delete(self):
        rec = self._history_selected()
        if not rec:
            return
        if messagebox.askyesno("删除", "确定删除这条历史记录吗？（不会删除已导出的 Excel 文件）", parent=self.root):
            history_mod.delete_history(rec.get("id"))
            self._refresh_history_page()

    def _hist_clear(self):
        if not self.hist_records:
            return
        if messagebox.askyesno("清空", "确定清空全部任务历史吗？", parent=self.root):
            history_mod.clear_history()
            self._refresh_history_page()

    def _show_history(self):
        self._switch_page("history")
        self._refresh_history_page()

    def _apply_history_record(self, rec):
        if self.running:
            messagebox.showinfo("提示", "任务运行中，暂不能载入历史条件。", parent=self.root)
            return
        prov = rec.get("province") or "山东省"
        if prov not in self.site.list_provinces():
            prov = "山东省"
        self.province_var.set(prov)
        self.batch_provinces = []
        self._update_region_options()
        self.preset_var.set(rec.get("preset") if rec.get("preset") in PRESETS else DEFAULT_PRESET)
        self._on_preset_changed(initial=True)
        kws = rec.get("keywords")
        if isinstance(kws, list) and self.preset_var.get() != "全部（不筛选）":
            self._updating = True
            try:
                self.kw_text.configure(state="normal")
                self.kw_text.delete("1.0", "end")
                self.kw_text.insert("1.0", "、".join(kws))
                self.kw_text.edit_modified(False)
            finally:
                self._updating = False
        self.and_keywords = list(rec.get("and_keywords") or [])
        self.not_keywords = list(rec.get("not_keywords") or [])
        self.only_valid_var.set(bool(rec.get("only_valid", True)))
        self.max_count_var.set(str(rec.get("max_count", 0)))
        if rec.get("city"):
            self.city_var.set(rec["city"])
            self._on_city_changed()
        if rec.get("county"):
            self.county_var.set(rec["county"])
        self._update_batch_ui()
        self._update_kw_count()
        self._update_adv_summary()
        self._update_task_summary()
        self._append_log("已载入历史条件：%s %s。点击“开始采集”即可按此条件运行。" % (
            prov, rec.get("preset", "")), "info")

    # ================= tabs =================
    def _switch_tab(self, which):
        self.active_tab = which
        if which == "hits":
            self.log_pane.pack_forget()
            self.hits_pane.pack(fill="both", expand=True)
            self.tab_hit_btn.configure(fg=PRIMARY, font=(FONT, 10, "bold"))
            self.tab_log_btn.configure(fg=TEXT_LIGHT, font=(FONT, 10))
            self.tab_hit_ind.configure(bg=PRIMARY)
            self.tab_log_ind.configure(bg=CARD)
        else:
            self.hits_pane.pack_forget()
            self.log_pane.pack(fill="both", expand=True)
            self.tab_hit_btn.configure(fg=TEXT_LIGHT, font=(FONT, 10))
            self.tab_log_btn.configure(fg=PRIMARY, font=(FONT, 10, "bold"))
            self.tab_hit_ind.configure(bg=CARD)
            self.tab_log_ind.configure(bg=PRIMARY)

    def _append_log(self, msg, level="info"):
        ts = datetime.now().strftime("%H:%M:%S")
        self.log_text.configure(state="normal")
        self.log_text.insert("end", "[%s] " % ts, ("time",))
        self.log_text.insert("end", str(msg) + "\n", (level,))
        self.log_text.configure(state="disabled")
        self.log_text.see("end")

    # ================= results table =================
    def _show_empty(self, mode=None):
        if not mode:
            try:
                self.empty_box.place_forget()
            except Exception:
                pass
            return
        if mode == "filtered":
            self.empty_title.configure(text="没有匹配的机构")
            self.empty_desc.configure(text="请调整搜索词、地市或类别筛选条件")
        else:
            self.empty_title.configure(text="暂无命中记录")
            self.empty_desc.configure(text="配置左侧条件后点击“开始采集”\n符合条件的企业会实时显示在这里")
        try:
            self.empty_box.place(relx=0.5, rely=0.52, anchor="center")
        except Exception:
            pass

    def _update_search_placeholder(self):
        try:
            if (self.search_var.get() or "") == "" and self.root.focus_get() is not self.search_entry:
                self.search_ph.place(x=23, rely=0.5, anchor="w")
            else:
                self.search_ph.place_forget()
        except Exception:
            pass

    def _schedule_refresh_hits(self):
        if self._refresh_after is not None:
            try:
                self.root.after_cancel(self._refresh_after)
            except Exception:
                pass
        try:
            self._refresh_after = self.root.after(180, self._refresh_hit_tree_safe)
        except Exception:
            self._refresh_after = None

    def _refresh_hit_tree_safe(self):
        self._refresh_after = None
        try:
            self._refresh_hit_tree()
        except Exception:
            pass

    def _record_blob(self, rec):
        return " ".join(str(x or "") for x in (
            rec.get("entName"), rec.get("cerCode"), rec.get("city"), rec.get("county"),
            rec.get("addr"), rec.get("contactName"), rec.get("contactTel"),
            rec.get("scopeText"), rec.get("hitSummary"), "、".join(rec.get("subcats") or []),
            rec.get("basis"))).lower()

    def _refresh_hit_tree(self):
        q = (self.search_var.get() or "").strip().lower()
        fc = self.filter_city_var.get() or "全部地市"
        fcat = self.filter_cat_var.get() or "全部类别"
        sort = self.sort_var.get() or "按序号"
        items = []
        for cid in self.hit_order:
            rec = self.hit_rows.get(cid)
            if not rec:
                continue
            if fc != "全部地市" and (rec.get("city") or "") != fc:
                continue
            if fcat != "全部类别" and fcat not in (rec.get("subcats") or []):
                continue
            if q and q not in self._record_blob(rec):
                continue
            items.append(rec)
        if sort == "按企业名称":
            items.sort(key=lambda r: r.get("entName", ""))
        elif sort == "按地市":
            items.sort(key=lambda r: (r.get("city", ""), r.get("county", ""), r.get("entName", "")))
        elif sort == "按命中项数":
            items.sort(key=lambda r: -int(r.get("hitCount", 0) or 0))
        else:
            items.sort(key=lambda r: self.hit_seq.get(str(r.get("certId", "")), 10 ** 9))
        for i in self.tree.get_children():
            self.tree.delete(i)
        for pos, rec in enumerate(items, 1):
            self._insert_tree_row(rec, pos)
        self.show_count_var.set("显示 %d / 共 %d 家" % (len(items), len(self.hit_rows)) if self.hit_rows else "")
        self.tab_hit_btn.configure(text="命中机构 (%d)" % len(self.hit_rows))
        self._show_empty(("filtered" if self.hit_rows else "empty") if not items else None)

    def _insert_tree_row(self, rec, pos):
        cid = str(rec.get("certId") or "")
        if not cid:
            return
        loc = (rec.get("city") or "")
        if rec.get("county"):
            loc += "·" + rec.get("county")
        summary = rec.get("scopeText") or rec.get("hitSummary") or ""
        vals = ("☑" if cid in self.checked_ids else "☐",
                self.hit_seq.get(cid, pos), rec.get("entName", ""), loc, rec.get("cerCode", ""),
                rec.get("hitCount", 0), summary)
        try:
            self.tree.insert("", "end", iid=cid, values=vals, tags=("odd" if pos % 2 == 0 else "",))
        except Exception:
            pass

    def _default_view(self):
        return ((self.search_var.get() or "").strip() == "" and
                (self.filter_city_var.get() or "全部地市") == "全部地市" and
                (self.filter_cat_var.get() or "全部类别") == "全部类别" and
                (self.sort_var.get() or "按序号") == "按序号")

    def _add_hit_row(self, rec):
        cid = str(rec.get("certId") or "")
        if not cid or cid in self.hit_rows:
            return
        self.hit_rows[cid] = rec
        self.hit_order.append(cid)
        self.hit_seq[cid] = len(self.hit_order)
        self._show_empty(None)
        if self._default_view():
            self._insert_tree_row(rec, len(self.hit_order))
            self.show_count_var.set("显示 %d / 共 %d 家" % (len(self.hit_order), len(self.hit_order)))
        else:
            self._schedule_refresh_hits()
        self.hits_count = len(self.hit_order)
        self.tab_hit_btn.configure(text="命中机构 (%d)" % self.hits_count)
        try:
            self.nav_items["results"].set_badge(str(self.hits_count))
        except Exception:
            pass
        self.val_hits.configure(text=str(self.hits_count))
        self._update_hits_sub()
        if self._default_view():
            self.tree.yview_moveto(1.0)

    def _rebuild_filter_options(self):
        cities = sorted({r.get("city") for r in self.hit_rows.values() if r.get("city")})
        cats = sorted({c for r in self.hit_rows.values() for c in (r.get("subcats") or [])})
        cur_c = self.filter_city_var.get()
        self.cb_fcity.configure(values=["全部地市"] + cities)
        if cur_c not in (["全部地市"] + cities):
            self.filter_city_var.set("全部地市")
        cur_k = self.filter_cat_var.get()
        self.cb_fcat.configure(values=["全部类别"] + cats)
        if cur_k not in (["全部类别"] + cats):
            self.filter_cat_var.set("全部类别")

    def _on_tree_click(self, event):
        if self.tree.identify_region(event.x, event.y) != "cell":
            return None
        col = self.tree.identify_column(event.x)
        if col != "#1":
            return None
        iid = self.tree.identify_row(event.y)
        if not iid:
            return None
        self._toggle_checked(iid)
        return "break"

    def _toggle_checked(self, cid):
        if cid in self.checked_ids:
            self.checked_ids.discard(cid)
        else:
            self.checked_ids.add(cid)
        mark = "☑" if cid in self.checked_ids else "☐"
        try:
            self.tree.set(cid, "sel", mark)
        except Exception:
            pass
        self._update_export_btn()

    def _update_export_btn(self):
        n = len(self.checked_ids)
        txt = "导出所选 (%d)" % n
        self.export_btn_text.set(txt)
        if hasattr(self, "btn_export_sel"):
            try:
                self.btn_export_sel.set_text(txt)
                self.btn_export_sel.set_kind("primary" if n else "soft")
            except Exception:
                pass

    def _visible_tree_ids(self):
        return list(self.tree.get_children())

    def _toggle_check_all_visible(self):
        vis = self._visible_tree_ids()
        if not vis:
            return
        all_checked = all(cid in self.checked_ids for cid in vis)
        if all_checked:
            for cid in vis:
                self.checked_ids.discard(cid)
        else:
            for cid in vis:
                self.checked_ids.add(cid)
        for cid in vis:
            try:
                self.tree.set(cid, "sel", "☑" if cid in self.checked_ids else "☐")
            except Exception:
                pass
        self._update_export_btn()

    def _export_selected(self):
        if self.export_btn_text.get() == "导出所选 (0)":
            # 仍允许点击时给出提示
            pass
        rows = [self.hit_rows[cid] for cid in self.hit_order if cid in self.checked_ids and cid in self.hit_rows]
        if not rows:
            messagebox.showinfo("提示", "请先在结果列表中勾选需要导出的机构（点击每行第一列的 ☐）。", parent=self.root)
            return
        if self.auto_export:
            if not messagebox.askyesno(
                    "自动导出已开启",
                    "当前设置中“自动导出”已开启，采集完成后会自动导出全部结果到导出文件夹。\n\n仍要手动导出所选 %d 家机构吗？" % len(rows),
                    parent=self.root):
                return
        preset = PRESETS.get(self.preset_var.get(), {})
        prov_label = self.current_scope_label or self.province_var.get()
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_name = "手动导出_%s_%s.xlsx" % (short_region_name(self.province_var.get()), stamp)
        os.makedirs(self.export_dir, exist_ok=True)
        path = filedialog.asksaveasfilename(
            parent=self.root, title="导出所选机构",
            initialdir=self.export_dir, initialfile=default_name, defaultextension=".xlsx",
            filetypes=[("Excel 工作簿", "*.xlsx"), ("CSV（UTF-8）", "*.csv")])
        if not path:
            return
        try:
            out = exporter.export_selected(
                path, prov_label, self.preset_var.get(), self._parse_keywords(self.kw_text.get("1.0", "end-1c")) if self.preset_var.get() != "全部（不筛选）" else [],
                rows, columns=self.export_columns, split_city=self.split_city,
                title="手动导出所选机构", region_text=self.current_region_text,
                only_valid=bool(self.only_valid_var.get()))
            self.last_output = out
            self._append_log("已手动导出所选 %d 家机构：%s" % (len(rows), out), "hit")
            if messagebox.askyesno("导出完成", "已导出 %d 家机构到：\n%s\n\n是否立即打开文件？" % (len(rows), out),
                                   parent=self.root):
                try:
                    os.startfile(out)
                except Exception as e:
                    messagebox.showinfo("提示", str(e), parent=self.root)
        except Exception as e:
            messagebox.showerror("导出失败", "手动导出失败：%s" % e, parent=self.root)

    def _open_selected_hit(self, event=None):
        iid = self.tree.focus()
        if not iid:
            sel = self.tree.selection()
            iid = sel[0] if sel else None
        if not iid:
            return
        rec = self.hit_rows.get(iid)
        if rec and rec.get("sourceUrl"):
            try:
                webbrowser.open(rec["sourceUrl"])
            except Exception:
                pass

    # ================= form state =================
    def _set_form_enabled(self, enabled):
        for w in self.form_widgets:
            try:
                if w is self.kw_text:
                    if enabled and self.preset_var.get() != "全部（不筛选）":
                        w.configure(state="normal", bg="#FFFFFF")
                    else:
                        w.configure(state="disabled", bg="#F8FAFC")
                elif w is self.cb_preset:
                    w.configure(state="readonly" if enabled else "disabled")
                elif w is self.cb_province:
                    if enabled and not self.batch_provinces:
                        w.configure(state="readonly")
                    elif enabled and self.batch_provinces:
                        w.configure(state="disabled")
                    else:
                        w.configure(state="disabled")
                elif w in (self.cb_city, self.cb_county):
                    w.configure(state=("normal" if (enabled and not self.batch_provinces) else "disabled"))
                elif w is self.btn_batch:
                    w.configure(state="normal" if enabled else "disabled")
                elif w is self.chk_valid:
                    w.set_enabled(enabled)
                elif w is self.spin_max:
                    w.configure(state="normal" if enabled else "disabled")
            except Exception:
                pass

    def _set_running_ui(self, running):
        self.running = running
        if running:
            self._set_form_enabled(False)
            self.btn_start.set_enabled(False)
            self.btn_start.set_text("采集中…")
            self.btn_stop.set_kind("danger")
            self.btn_stop.set_enabled(True)
            self.btn_stop.set_text("停止采集")
            self.dot_var.set("● 采集中")
            self.dot_lbl.configure(fg=PRIMARY)
        else:
            self._set_form_enabled(True)
            self.btn_start.set_enabled(True)
            self.btn_start.set_text("开始采集")
            self.btn_stop.set_kind("secondary")
            self.btn_stop.set_enabled(False)
            self.btn_stop.set_text("停止采集")
            self.dot_var.set("● 就绪")
            self.dot_lbl.configure(fg=SUCCESS)

    def _reset_run_metrics(self, quota=0):
        self.job_scanned = 0
        self.job_hits = 0
        self.job_total = 0
        self.scanned_count = 0
        self.total_count = 0
        self.hits_count = 0
        self.quota_target = max(0, int(quota or 0))
        self.start_ts = time.time()
        self.job_start_ts = self.start_ts
        self.phase = "starting"
        self.hit_rows = {}
        self.hit_order = []
        self.hit_seq = {}
        self.checked_ids = set()
        self._update_export_btn()
        self.search_var.set("")
        self.filter_city_var.set("全部地市")
        self.filter_cat_var.set("全部类别")
        self.sort_var.set("按序号")
        self.cb_fcity.configure(values=["全部地市"])
        self.cb_fcat.configure(values=["全部类别"])
        for i in self.tree.get_children():
            self.tree.delete(i)
        self.show_count_var.set("")
        self._show_empty("empty")
        self.val_scanned.configure(text="0")
        self.sub_scanned.configure(text="共 0 家")
        self.val_hits.configure(text="0")
        self.sub_hits.configure(text=("目标 %d 家（0/%d）" % (self.quota_target, self.quota_target)) if self.quota_target > 0 else "命中率 0.0%")
        self.val_time.configure(text="00:00")
        self.sub_time.configure(text="预计剩余 --:--")
        self.tab_hit_btn.configure(text="命中机构 (0)")
        try:
            self.nav_items["results"].set_badge("")
        except Exception:
            pass
        self.pb.configure(value=0)
        self.percent_var.set("0%")

    def _update_hits_sub(self):
        if self.batch_count > 1:
            self.sub_hits.configure(text="已累计命中 %d 家" % len(self.hit_rows))
        elif self.quota_target > 0:
            self.sub_hits.configure(text="目标 %d 家（%d/%d）" % (
                self.quota_target, min(self.hits_count, self.quota_target), self.quota_target))
        elif self.scanned_count:
            self.sub_hits.configure(text="命中率 %.1f%%" % (self.hits_count / self.scanned_count * 100))
        else:
            self.sub_hits.configure(text="命中率 0.0%")

    # ================= gather form values =================
    def _get_form_values(self, validate=True):
        province = self.province_var.get().strip()
        preset = self.preset_var.get().strip()
        cfg = PRESETS.get(preset)
        if not province or not cfg:
            if validate:
                raise ValueError("请选择省份与筛选类型。")
            return None
        filtering = bool(cfg.get("filtering", True))
        keywords = self._parse_keywords(self.kw_text.get("1.0", "end-1c")) if filtering else []
        if filtering and not keywords and not self.and_keywords:
            if validate:
                raise ValueError("当前筛选类型需要至少填写一个关键词（或通过“高级条件”设置同时具备条件）。")
            return None
        try:
            max_count = int(self.max_count_var.get().strip() or "0")
            if max_count < 0:
                raise ValueError
        except Exception:
            if validate:
                raise ValueError("“最多采集”请填写不小于 0 的整数（0 表示扫描全部）。")
            return None
        provinces = list(self.batch_provinces) if self.batch_provinces else [province]
        single = len(provinces) == 1
        city = self.city_var.get().strip() if single else ""
        county = self.county_var.get().strip() if single else ""
        if city == regions.ALL:
            city = ""
        if county == regions.ALL:
            county = ""
        return {
            "province": provinces[0] if single else province,
            "provinces": provinces,
            "preset": preset,
            "keywords": keywords,
            "exclude": list(cfg.get("exclude_keywords", [])),
            "filtering": filtering,
            "and_keywords": list(self.and_keywords) if filtering else [],
            "not_keywords": list(self.not_keywords) if filtering else [],
            "only_valid": bool(self.only_valid_var.get()),
            "max_count": max_count,
            "city": city,
            "county": county,
            "site_id": self.site_id,
        }

    # ================= start / stop =================
    def on_start(self):
        if self.running:
            return
        try:
            spec = self._get_form_values(validate=True)
        except ValueError as e:
            messagebox.showwarning("提示", str(e), parent=self.root)
            return
        self._save_settings()
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        preset_short = spec["preset"].replace("（默认）", "").replace("（不筛选）", "").replace("（", "_").replace("）", "")
        provinces = spec["provinces"]
        n = len(provinces)
        self.cancel_event = threading.Event()
        self.jobs = []
        for i, prov in enumerate(provinces):
            out_path = ""
            if self.auto_export:
                out_path = os.path.join(self.export_dir, "%s_%s_%s.xlsx" % (
                    short_region_name(prov), preset_short, ts))
            ctx = {"idx": i, "n": n, "province": prov, "base_scanned": 0, "base_hits": 0}
            region_label = ""
            city = spec["city"] if n == 1 else ""
            county = spec["county"] if n == 1 else ""

            def make_callbacks(ctx_ref):
                def log_cb(s):
                    p = ""
                    if ctx_ref["n"] > 1:
                        p = "[%d/%d %s] " % (ctx_ref["idx"] + 1, ctx_ref["n"], short_region_name(ctx_ref["province"]))
                    self.q.put(("log", (p + str(s),)))
                def prog_cb(phase, sc, tot, h, ex):
                    extra = dict(ex or {})
                    extra["_ctx"] = {
                        "idx": ctx_ref["idx"], "n": ctx_ref["n"], "province": ctx_ref["province"],
                        "base_scanned": ctx_ref["base_scanned"], "base_hits": ctx_ref["base_hits"],
                    }
                    self.q.put(("progress", (phase, sc, tot, h, extra)))
                def hit_cb(rec):
                    self.q.put(("hit", (rec,)))
                return log_cb, prog_cb, hit_cb

            log_cb, prog_cb, hit_cb = make_callbacks(ctx)
            try:
                task = self.site.create_task(
                    province=prov, keywords=spec["keywords"], exclude_keywords=spec["exclude"],
                    filtering=spec["filtering"], preset_name=spec["preset"],
                    only_valid=spec["only_valid"], output_path=out_path, max_count=spec["max_count"],
                    workers=12, log_cb=log_cb, progress_cb=prog_cb, hit_cb=hit_cb,
                    cancel_event=self.cancel_event, city=city, county=county,
                    and_keywords=spec["and_keywords"], not_keywords=spec["not_keywords"],
                    auto_export=self.auto_export, export_columns=self.export_columns,
                    split_city=self.split_city, site_id=self.site_id,
                )
            except Exception as e:
                messagebox.showerror("启动失败", "创建采集任务失败：%s" % e, parent=self.root)
                return
            self.jobs.append({
                "province": prov, "city": city, "county": county, "preset": spec["preset"],
                "keywords": spec["keywords"], "and_keywords": spec["and_keywords"],
                "not_keywords": spec["not_keywords"], "only_valid": spec["only_valid"],
                "filtering": spec["filtering"], "max_count": spec["max_count"],
                "auto_export": self.auto_export, "output_path": out_path, "ctx": ctx, "task": task,
            })

        # checkpoint check
        existing = []
        for job in self.jobs:
            ex, sc, tot, hits = job["task"].checkpoint_status()
            if ex:
                existing.append((job, sc, tot, hits))
        resume = False
        if existing:
            lines = "\n".join("· %s：已扫描 %d / 候选 %d，已命中 %d" % (
                j["province"], sc, tot, h) for j, sc, tot, h in existing[:8])
            ans = messagebox.askyesno(
                "发现未完成任务",
                "以下任务存在未完成进度：\n%s%s\n\n是否继续上次进度？\n选“是”继续；选“否”清空断点重新开始。" % (
                    lines, "\n…" if len(existing) > 8 else ""),
                parent=self.root)
            if ans:
                resume = True
            else:
                for job in self.jobs:
                    job["task"].clear_checkpoint()

        # prepare UI
        self.batch_count = n
        self.batch_index = 0
        self.batch_province = provinces[0]
        self.current_scope_label = provinces[0] if n == 1 else "多省（%d）" % n
        self.current_region_text = " / ".join([x for x in (spec["city"], spec["county"]) if x]) if n == 1 else ""
        self._reset_run_metrics(spec["max_count"])
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")
        self._append_log("任务开始：%s%s · %s · %s；仅有效证书=%s；最多采集 %s" % (
            ("多省批量（%d 省）：" % n + "、".join(provinces)) if n > 1 else provinces[0],
            (" / " + self.current_region_text) if self.current_region_text else "",
            spec["preset"], "按条件筛选" if spec["filtering"] else "不筛选",
            "是" if spec["only_valid"] else "否",
            "全部" if spec["max_count"] == 0 else "%d 家符合条件" % spec["max_count"]), "info")
        self._append_log("导出设置：%s；文件夹：%s" % ("自动导出" if self.auto_export else "手动勾选导出", self.export_dir), "info")
        if spec["and_keywords"] or spec["not_keywords"]:
            self._append_log("高级条件：同时具备 %s；排除词 %s" % (
                "、".join(spec["and_keywords"]) or "无", "、".join(spec["not_keywords"]) or "无"), "info")
        if spec["max_count"] > 0:
            self._append_log("最多采集 %d 家符合条件机构：按列表顺序核验，采满即停，不再加载/扫描后续机构。" % spec["max_count"], "info")
        if resume:
            for job in self.jobs:
                ex, sc, tot, hits = job["task"].checkpoint_status()
                if ex:
                    self._preload_results(job["task"].ckpt_dir)
            self.hits_count = len(self.hit_rows)
            self.val_hits.configure(text=str(self.hits_count))
            self.tab_hit_btn.configure(text="命中机构 (%d)" % self.hits_count)
            self._update_hits_sub()
            self._refresh_hit_tree()
            self._rebuild_filter_options()
        self.status_var.set("正在启动采集…")
        self.current_var.set("正在初始化后台会话，请稍候…")
        self._set_running_ui(True)
        self._switch_tab("hits")
        self._switch_page("results")
        # 线程开始前重置每任务的 cumulative context
        for job in self.jobs:
            job["ctx"]["base_scanned"] = 0
            job["ctx"]["base_hits"] = 0
            job["ctx"]["idx"] = self.jobs.index(job)
            job["ctx"]["n"] = n
        self.thread = threading.Thread(target=self._worker_batch, name="collector", daemon=True)
        self.thread.start()

    def _preload_results(self, ckpt_dir):
        for rec in read_jsonl(os.path.join(ckpt_dir, "results.jsonl")):
            cid = str(rec.get("certId") or "")
            if not cid or cid in self.hit_rows:
                continue
            self.hit_rows[cid] = rec
            self.hit_order.append(cid)
            self.hit_seq[cid] = len(self.hit_order)

    def on_stop(self):
        if not self.running or self.cancel_event is None:
            return
        if self.cancel_event.is_set():
            return
        self.cancel_event.set()
        try:
            self.btn_stop.configure(state="disabled", text="正在停止…")
        except Exception:
            pass
        self.status_var.set("正在停止并保存进度…")
        self.current_var.set("正在结束当前请求，通常 1–4 秒内完成")
        self._append_log("收到停止指令，正在结束当前请求并保存断点…", "warn")

    def _worker_batch(self):
        summary = []
        cancelled = False
        error = None
        base_scanned = 0
        base_hits = 0
        n = len(self.jobs)
        try:
            for i, job in enumerate(self.jobs):
                if self.cancel_event.is_set():
                    cancelled = True
                    break
                ctx = job["ctx"]
                ctx["idx"] = i
                ctx["n"] = n
                ctx["base_scanned"] = base_scanned
                ctx["base_hits"] = base_hits
                self.q.put(("job_start", (i, job, n, base_scanned, base_hits)))
                task = job["task"]
                try:
                    res = task.run()
                except Exception as e:
                    error = str(e)
                    self.q.put(("log", ("[%s] 采集异常：%s" % (job["province"], str(e)[:160]),)))
                    break
                if not res.get("cancelled"):
                    base_scanned += int(res.get("scanned", 0) or 0)
                    base_hits += int(res.get("hits", 0) or 0)
                else:
                    base_scanned += int(res.get("scanned", 0) or 0)
                    base_hits += int(res.get("hits", 0) or 0)
                summary.append((job, res))
                self.q.put(("job_done", (i, job, res, base_scanned, base_hits)))
                if res.get("cancelled"):
                    cancelled = True
                    break
        except Exception as e:
            error = str(e) + "\n" + traceback.format_exc()
        self.q.put(("batch_done", (summary, cancelled, error, base_scanned, base_hits)))

    # ================= queue / events =================
    def _poll(self):
        try:
            while True:
                kind, args = self.q.get_nowait()
                if kind == "log":
                    msg = args[0]
                    lvl = "info"
                    if "命中 [" in msg:
                        lvl = "hit"
                    elif "异常" in msg or "失败" in msg or "错误" in msg or "停止" in msg:
                        lvl = "warn"
                    self._append_log(msg, lvl)
                    if "接口会话异常" in msg or "网络异常" in msg:
                        self.current_var.set("官网临时限制访问（521），正在自动冷却并重建会话后重试…")
                    elif "正在轮换新会话" in msg:
                        self.current_var.set("正在自动轮换采集会话…")
                elif kind == "hit":
                    self._add_hit_row(args[0])
                elif kind == "progress":
                    self._handle_progress(*args)
                elif kind == "job_start":
                    self._handle_job_start(*args)
                elif kind == "job_done":
                    self._handle_job_done(*args)
                elif kind == "batch_done":
                    self._handle_batch_done(*args)
        except queue.Empty:
            pass
        try:
            self.root.after(100, self._poll)
        except Exception:
            pass

    def _handle_job_start(self, idx, job, n, base_scanned, base_hits):
        self.batch_index = idx
        self.batch_province = job["province"]
        self.job_scanned = 0
        self.job_hits = 0
        self.job_total = 0
        self.job_start_ts = time.time()
        self.phase = "starting"
        self.pb.configure(value=0)
        self.percent_var.set("0%")
        if n > 1:
            self.status_var.set("第 %d/%d 个省份：正在启动 %s…" % (idx + 1, n, short_region_name(job["province"])))
            self.current_var.set("正在初始化后台会话…")
            if idx > 0:
                self._append_log("开始第 %d/%d 个省份任务：%s" % (idx + 1, n, job["province"]), "info")
        else:
            self.status_var.set("正在启动采集…")
            self.current_var.set("正在初始化后台会话，请稍候…")

    def _handle_progress(self, phase, scanned, total, hits, extra):
        extra = extra or {}
        ctx = extra.get("_ctx") or {"idx": 0, "n": 1, "province": self.province_var.get(),
                                    "base_scanned": 0, "base_hits": 0}
        n = ctx.get("n", 1)
        base_scanned = ctx.get("base_scanned", 0)
        base_hits = ctx.get("base_hits", 0)
        if phase == "list":
            self.phase = "list"
            total = max(1, int(total or 0))
            n_total = extra.get("total") or 0
            if n_total:
                self.total_count = int(n_total)
            prefix = ("第 %d/%d 省 · " % (ctx.get("idx", 0) + 1, n)) if n > 1 else ""
            if self.quota_target > 0:
                self.percent_var.set(prefix + "加载列表 %d/%d 页" % (scanned, total))
                self.status_var.set(prefix + "正在加载候选列表")
                self.current_var.set("已加载 %d/%d 页%s" % (
                    scanned, total, "，共 %d 家机构" % n_total if n_total else ""))
                if n_total:
                    self.sub_scanned.configure(text="共 %d 家" % n_total)
            else:
                self.pb.configure(maximum=100, value=min(100, scanned / total * 100))
                self.percent_var.set(prefix + "加载列表 %d/%d 页" % (scanned, total))
                self.status_var.set(prefix + "正在读取企业列表")
                self.current_var.set("已加载 %d/%d 页%s" % (
                    scanned, total, "，共 %d 家机构" % n_total if n_total else ""))
                if n <= 1:
                    self.val_scanned.configure(text="0")
                else:
                    self.val_scanned.configure(text=str(base_scanned))
                self.sub_scanned.configure(text="共 %d 家" % n_total if n_total else "读取列表中…")
        elif phase == "detail":
            self.phase = "detail"
            ls = int(scanned or 0)
            lh = int(hits or 0)
            self.job_scanned = ls
            self.job_hits = lh
            self.job_total = int(total or 0)
            disp_scanned = base_scanned + ls
            disp_hits = base_hits + lh
            self.scanned_count = disp_scanned
            self.total_count = self.job_total or self.total_count
            self.hits_count = max(disp_hits, len(self.hit_rows))
            prefix = ("第 %d/%d 省 · " % (ctx.get("idx", 0) + 1, n)) if n > 1 else ""
            if self.quota_target > 0:
                pct = min(100.0, lh / max(1, self.quota_target) * 100)
                self.pb.configure(maximum=100, value=pct)
                self.percent_var.set(prefix + "目标 %d/%d" % (min(lh, self.quota_target), self.quota_target))
                self.status_var.set(prefix + "正在采集符合条件机构")
            else:
                pct = min(100.0, ls / max(1, self.job_total) * 100)
                self.pb.configure(maximum=100, value=pct)
                self.percent_var.set("%.0f%%" % pct)
                self.status_var.set(prefix + "正在核验场所能力")
            self.val_scanned.configure(text=str(disp_scanned))
            self.sub_scanned.configure(text=("本省 %d/%d 家" % (ls, self.job_total)) if n > 1 else ("共 %d 家" % self.job_total))
            self.val_hits.configure(text=str(self.hits_count))
            self._update_hits_sub()
            cur = extra.get("current") or ""
            self.current_var.set(("正在核验：" + cur[:24]) if cur else "正在核验场所能力…")
            self._update_eta()
        elif phase == "done":
            self.phase = "done"

    def _update_eta(self):
        if self.phase != "detail" or self.job_scanned < 3:
            self.sub_time.configure(text="预计剩余 --:--")
            return
        elapsed = max(0.1, time.time() - self.job_start_ts)
        if self.quota_target > 0:
            if self.job_hits >= self.quota_target:
                self.sub_time.configure(text="目标即将完成")
                return
            if self.job_hits <= 0:
                self.sub_time.configure(text="预计剩余 --:--")
                return
            est_total = self.job_scanned / self.job_hits * self.quota_target
            remain = max(0.0, est_total - self.job_scanned)
            self.sub_time.configure(text="预计剩余 " + fmt_dur(elapsed / max(1, self.job_scanned) * remain))
            return
        if not self.job_total:
            self.sub_time.configure(text="预计剩余 --:--")
            return
        remain = elapsed / self.job_scanned * max(0, self.job_total - self.job_scanned)
        self.sub_time.configure(text="预计剩余 " + fmt_dur(remain))

    def _tick(self):
        try:
            if self.running and self.start_ts:
                self.val_time.configure(text=fmt_dur(time.time() - self.start_ts))
                if self.phase == "detail":
                    self._update_eta()
            self.root.after(500, self._tick)
        except Exception:
            pass

    def _handle_job_done(self, idx, job, res, base_scanned, base_hits):
        status = "已停止" if res.get("cancelled") else "已完成"
        try:
            history_mod.add_history({
                "type": "多省批量" if len(self.jobs) > 1 else "常规",
                "site": self.site_id,
                "province": job["province"],
                "city": job.get("city", ""),
                "county": job.get("county", ""),
                "preset": job.get("preset", ""),
                "keywords": job.get("keywords", []),
                "and_keywords": job.get("and_keywords", []),
                "not_keywords": job.get("not_keywords", []),
                "only_valid": job.get("only_valid", True),
                "filtering": job.get("filtering", True),
                "max_count": job.get("max_count", 0),
                "auto_export": job.get("auto_export", True),
                "scanned": res.get("scanned", 0),
                "hits": res.get("hits", 0),
                "failed": res.get("failed", 0),
                "status": status,
                "output": res.get("output", ""),
                "duration": fmt_dur(time.time() - self.job_start_ts),
            })
        except Exception:
            pass
        if not res.get("cancelled"):
            self._rebuild_filter_options()
            if not self._default_view():
                self._schedule_refresh_hits()

    def _handle_batch_done(self, summary, cancelled, error, base_scanned, base_hits):
        self.phase = "idle"
        self._set_running_ui(False)
        total_scanned = base_scanned
        total_hits = len(self.hit_rows)
        self.scanned_count = total_scanned
        self.hits_count = total_hits
        self.val_scanned.configure(text=str(total_scanned))
        self.val_hits.configure(text=str(total_hits))
        self.sub_time.configure(text="已完成" if not cancelled and not error else "已停止")
        self._rebuild_filter_options()
        self._refresh_hit_tree()
        self._update_hits_sub()
        if error:
            self.status_var.set("采集失败")
            self.current_var.set("任务中断，已保留已完成进度；可再次开始继续")
            self._append_log("采集失败：%s" % str(error)[:300], "err")
            self._switch_tab("log")
            messagebox.showerror("采集失败", "任务中断：%s\n\n已完成的进度会自动保留，可再次点击“开始采集”继续。" % str(error)[:300],
                                 parent=self.root)
            return
        if cancelled:
            self.status_var.set("已停止，进度已保存")
            self.current_var.set("已扫描 %d 家、命中 %d 家，下次点击开始可继续" % (total_scanned, total_hits))
            self._append_log("已停止：共扫描 %d 家，命中 %d 家；进度已保存。" % (total_scanned, total_hits), "warn")
            messagebox.showinfo("已停止", "采集已停止，当前进度已保存。\n\n已扫描：%d 家\n已命中：%d 家\n\n下次用相同条件点击“开始采集”可继续。"
                                % (total_scanned, total_hits), parent=self.root)
            return
        self.status_var.set("采集完成")
        self.pb.configure(maximum=100, value=100)
        self.percent_var.set("完成")
        outs = []
        failed = 0
        for job, res in summary:
            failed += int(res.get("failed", 0) or 0)
            if res.get("output"):
                outs.append(res.get("output"))
        self._append_log("全部任务完成：共扫描 %d 家，符合条件 %d 家%s。" % (
            total_scanned, total_hits, "，查询失败 %d 家" % failed if failed else ""), "hit")
        if self.auto_export:
            n_outputs = len(outs)
            self.last_output = outs[-1] if outs else ""
            self.current_var.set("结果已保存：%s" % (os.path.basename(self.last_output) if self.last_output else "（无）"))
            if n_outputs <= 1:
                msg = "扫描机构：%d 家\n符合条件：%d 家%s\n\nExcel 已保存至：\n%s" % (
                    total_scanned, total_hits, ("\n查询失败：%d 家（详见“全部扫描明细”）" % failed) if failed else "",
                    outs[0] if outs else "（无输出）")
            else:
                lines = "\n".join("· " + os.path.basename(p) for p in outs[:10])
                msg = "扫描机构：%d 家（多省批量）\n符合条件：%d 家%s\n\n已生成 %d 个 Excel 文件：\n%s\n\n文件夹：%s" % (
                    total_scanned, total_hits, ("\n查询失败：%d 家" % failed) if failed else "",
                    n_outputs, lines, os.path.dirname(outs[0]))
            ans = messagebox.askyesno("采集完成", msg + "\n\n是否立即打开%s？" % ("文件" if n_outputs <= 1 else "第一个文件"),
                                      parent=self.root)
            if ans and outs and os.path.exists(outs[0]):
                try:
                    os.startfile(outs[0])
                except Exception as e:
                    messagebox.showinfo("提示", str(e), parent=self.root)
        else:
            self.current_var.set("未开启自动导出，请在结果页勾选后点击“导出所选”")
            messagebox.showinfo("采集完成",
                                "扫描机构：%d 家\n符合条件：%d 家%s\n\n当前为“手动勾选导出”模式：\n请在结果页勾选需要导出的机构，然后点击“导出所选”。"
                                % (total_scanned, total_hits,
                                   ("\n查询失败：%d 家（详见“全部扫描明细”）" % failed) if failed else ""),
                                parent=self.root)

    def on_close(self):
        if self.running:
            if not messagebox.askokcancel("退出", "任务正在运行。\n退出将停止采集，但已扫描进度会保留，下次可继续。\n\n确定退出？",
                                          parent=self.root):
                return
            if self.cancel_event is not None:
                self.cancel_event.set()
            self.status_var.set("正在停止并保存进度…")
            try:
                self.root.update_idletasks()
            except Exception:
                pass
            if self.thread is not None:
                self.thread.join(timeout=8)
        self.root.destroy()

    # ================= misc simple dialogs =================
    def _open_output_dir(self):
        path = self.last_output
        if path and os.path.exists(path):
            folder = os.path.dirname(path)
        else:
            folder = self.export_dir
            try:
                os.makedirs(folder, exist_ok=True)
            except Exception:
                folder = os.path.expanduser("~")
        try:
            os.startfile(folder)
        except Exception as e:
            messagebox.showinfo("提示", "无法打开文件夹：%s" % e, parent=self.root)

    def _open_data_dir(self):
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        folder = os.path.join(base, "检测机构采集助手")
        try:
            os.makedirs(folder, exist_ok=True)
            os.startfile(folder)
        except Exception as e:
            messagebox.showinfo("提示", "无法打开数据目录：%s" % e, parent=self.root)

    def _clear_current_checkpoint(self):
        try:
            spec = self._get_form_values(validate=False)
        except Exception:
            spec = None
        if not spec:
            messagebox.showinfo("提示", "当前条件不完整，无法定位断点。", parent=self.root)
            return
        if not messagebox.askyesno("清除断点", "确定清除当前条件（省份/地区/筛选词/证书范围）对应的未完成进度吗？\n仅删除断点，不影响已导出的 Excel。", parent=self.root):
            return
        n = 0
        for prov in spec["provinces"]:
            try:
                probe = self.site.create_task(
                    province=prov, keywords=spec["keywords"], exclude_keywords=spec["exclude"],
                    filtering=spec["filtering"], preset_name=spec["preset"],
                    only_valid=spec["only_valid"], output_path="", max_count=spec["max_count"],
                    workers=12, city=spec["city"] if len(spec["provinces"]) == 1 else "",
                    county=spec["county"] if len(spec["provinces"]) == 1 else "",
                    and_keywords=spec["and_keywords"], not_keywords=spec["not_keywords"],
                    site_id=self.site_id,
                )
                if os.path.isdir(probe.ckpt_dir):
                    n += 1
                probe.clear_checkpoint()
            except Exception:
                pass
        self._append_log("已清除当前条件断点（%d 个）。" % n, "info")
        messagebox.showinfo("已清除", "已清除 %d 个匹配的未完成任务断点。" % n, parent=self.root)

    def _show_about(self):
        messagebox.showinfo(
            "关于 " + APP_NAME,
            "%s %s\n\n数据来源：全国认证认可信息公共服务平台（cx.cnca.cn）\n"
            "多网站适配框架已内置，当前接入 CNCA 数据源。\n\n"
            "功能：地市/区县筛选 · 高级条件（OR/AND/NOT）· 上限按命中数 · 多省队列 ·\n"
            "结果勾选导出 · 任务历史 · 失败自动重跑 · 定时增量监控 · 断点续跑。\n\n"
            "全部数据仅本机处理，不上传服务器。" % (APP_NAME, VERSION),
            parent=self.root)

    def _show_help(self):
        win = tk.Toplevel(self.root)
        win.title("使用说明 · " + APP_NAME)
        win.geometry("780x630")
        win.configure(bg=CARD)
        win.transient(self.root)
        try:
            win.iconbitmap(resource_path("app_icon.ico"))
        except Exception:
            pass
        frame = tk.Frame(win, bg=CARD)
        frame.pack(fill="both", expand=True, padx=18, pady=14)
        txt = tk.Text(frame, wrap="word", bd=0, relief="flat", bg=CARD, fg="#334155",
                      font=(FONT, 9), padx=4, pady=4)
        sb = ttk.Scrollbar(frame, orient="vertical", command=txt.yview, style="Custom.Vertical.TScrollbar")
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        txt.pack(side="left", fill="both", expand=True)
        txt.insert("1.0", HELP_TEXT)
        txt.configure(state="disabled")
        RoundedButton(win, text="知道了", command=win.destroy, kind="primary", width=104, height=34,
                      font=(FONT, 9, "bold"), radius=7, outer_bg=CARD).pack(pady=(0, 14))
        win.bind("<Escape>", lambda e: win.destroy())


def run_selftest(out_dir, max_count=3):
    os.makedirs(out_dir, exist_ok=True)
    logs = []

    def safe_print(s):
        try:
            if sys.stdout:
                print(s, flush=True)
        except Exception:
            pass

    def log(s):
        logs.append(s)
        safe_print(s)

    preset = DEFAULT_PRESET
    cfg = PRESETS[preset]
    out = os.path.join(out_dir, "selftest_山东环境检测.xlsx")
    t0 = time.time()
    task = CollectTask(
        "山东省", cfg["keywords"], cfg["exclude_keywords"], True, preset,
        only_valid=True, output_path=out, max_count=max_count, workers=12, log_cb=log,
    )
    res = {"ok": False}
    try:
        res = task.run()
    except Exception as e:
        res = {"ok": False, "error": str(e), "trace": traceback.format_exc()}
        safe_print(res["trace"])
    res["seconds"] = round(time.time() - t0, 1)
    res["logs"] = logs
    res["output_exists"] = os.path.isfile(out)
    with open(os.path.join(out_dir, "selftest_result.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    return 0 if res.get("ok") and not res.get("cancelled") and res.get("output_exists") else 2


def main():
    if "--scheduled" in sys.argv:
        sys.exit(monitor.run_scheduled())
    if "--selftest" in sys.argv:
        i = sys.argv.index("--selftest")
        out_dir = sys.argv[i + 1] if len(sys.argv) > i + 1 else os.path.join(os.getcwd(), "_selftest")
        n = 3
        if "--max" in sys.argv:
            try:
                n = int(sys.argv[sys.argv.index("--max") + 1])
            except Exception:
                pass
        sys.exit(run_selftest(out_dir, n))
    enable_dpi()
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
