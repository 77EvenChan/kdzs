# -*- coding: utf-8 -*-
"""肯度助手 · 采集 → 自动导出 Excel → 完成提示 闭环服务。

设计：
- 采集复用 scraper.CollectTask（filtering=False / only_valid=False 读取「场所能力」全量条目）；
- 按业务范围分类筛选（v76_categories）+ 打分/去重（v76_scoring）+ 自动导出（v76_export）；
- 设置存 data\\settings.json；任务历史存 SQLite data\\db\\app.db（30 天清理）；
- 断点复用 scraper 的 checkpoints_v3（同省同地区同条件可续采）。
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import uuid
import zipfile
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, as_completed, wait
from datetime import datetime, timedelta

import requests

import regions
import v76_categories as cat
import v76_enrich
import v76_export as exporter76
import v76_scoring as scoring
from scraper import CollectCancelled, CollectTask, CookieManager, HttpPool, Q_ORG, retry_failed_records

APP_NAME = "肯度助手"
DEFAULT_SCRIPTS = []  # 话术由用户自行录入，不预置模板
QUIT_HOOKS = []  # 由桌面壳注册退出清理（Edge 进程树、托盘、本地服务）


def register_quit_hook(fn):
    if callable(fn) and fn not in QUIT_HOOKS:
        QUIT_HOOKS.append(fn)


VERSION = "v1.3.1"
SITE_ID = "cnca"
SITE_LABEL = "cx.cnca.cn"
TASK_RETENTION_DAYS = 90
DEFAULT_UPDATE_URL = "https://gitee.com/kenduzhushou/kenduzhushou/raw/main"
GITHUB_UPDATE_URL = "https://raw.githubusercontent.com/77EvenChan/kdzs/main"
MAX_LOGS = 400
DEFAULT_MAX_ITEMS = 30
PREVIEW_SAMPLE = 10        # 试采目标：命中（匹配所选业务范围）10 家即停止
PREVIEW_TARGET_HITS = 10
PREVIEW_MAX_SCAN = 150     # 试采最多扫描候选家数
PREVIEW_DEADLINE = 60.0    # 试采最长用时（秒，超时返回已抽部分结果）


def unique_export_path(export_dir, fname):
    """导出文件同名时自动加 _2/_3 后缀，避免覆盖已有文件。返回 (完整路径, 文件名)。"""
    base, ext = os.path.splitext(str(fname or "export.xlsx"))
    if not base:
        base = "export"
    cand = os.path.join(export_dir, base + ext)
    n = 2
    while os.path.exists(cand):
        cand = os.path.join(export_dir, "%s_%d%s" % (base, n, ext))
        n += 1
    return cand, os.path.basename(cand)


def _friendly_err(msg):
    """把底层的 HTTP 521 / 超时错误转成用户能懂的短句。"""
    t = str(msg or "")
    if "场所数据异常" in t or "场所地址" in t or "场所编号" in t:
        return t[:120]
    if "521" in t:
        return "站点限流（HTTP 521）"
    if "超时" in t or "timed out" in t.lower() or "Timeout" in t:
        return "网络超时"
    if "连续请求失败" in t:
        return "站点请求失败（已重试）"
    return t[:80]

_APP_DIR = os.path.dirname(os.path.abspath(__file__))


# --------------------------------------------------------------------------
# 目录工具
# --------------------------------------------------------------------------
def _program_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return _APP_DIR


def _writable_dir(path):
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, ".v76_write_%d_%s" % (os.getpid(), uuid.uuid4().hex[:6]))
        with open(probe, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(probe)
        return True
    except Exception:
        return False


def _pick_data_drive():
    """优先选择非系统盘且剩余空间最大的盘符，避免占用 C 盘。"""
    if os.name != "nt":
        return ""
    try:
        import ctypes
        free = ctypes.c_ulonglong(0)
        best, best_free = "", 0
        sys_drive = (os.environ.get("SystemDrive") or "C:").upper()
        for letter in "DEFGHIJKLMNOPQRSTUVWXYZ":
            drive = letter + ":"
            if drive == sys_drive or not os.path.isdir(drive + "\\"):
                continue
            if not ctypes.windll.kernel32.GetDiskFreeSpaceExW(
                    drive + "\\", ctypes.byref(free), None, None):
                continue
            if free.value > best_free and free.value > 1024 ** 3:
                best, best_free = drive, free.value
        return best
    except Exception:
        return ""


def _migrate_data_dir(old_dir, new_dir):
    """数据目录变更时整目录迁移（保留旧文件，不删除）。"""
    if not old_dir or not new_dir:
        return False
    old_abs, new_abs = os.path.abspath(old_dir), os.path.abspath(new_dir)
    if old_abs == new_abs or not os.path.isdir(old_abs):
        return False
    try:
        os.makedirs(new_abs, exist_ok=True)
        shutil.copytree(old_abs, new_abs, dirs_exist_ok=True)
        sp = os.path.join(new_abs, "settings.json")
        if os.path.isfile(sp):
            try:
                with open(sp, encoding="utf-8") as f:
                    st = json.load(f)
                if isinstance(st, dict):
                    st["data_dir"] = new_abs
                    if st.get("export_dir") and old_abs in str(st["export_dir"]):
                        st["export_dir"] = os.path.join(new_abs, "exports")
                    with open(sp, "w", encoding="utf-8") as f:
                        json.dump(st, f, ensure_ascii=False, indent=1)
            except Exception:
                pass
        return True
    except Exception:
        return False


def default_data_dir():
    """默认数据目录固定在非系统盘用户目录，与 exe 位置解耦；移动 exe / 快捷方式均不影响。"""
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    env_dir = os.environ.get("KDZS_DATA_DIR")
    if env_dir and _writable_dir(env_dir):
        return env_dir
    drive = _pick_data_drive()
    cand = os.path.join((drive + "\\") if drive else base, APP_NAME, "data")
    # 旧版数据位于 exe 同级 data、旧安装目录或 C 盘用户目录，首次启动一次性迁移
    legacies = [
        os.path.join(_program_dir(), "data"),
        os.path.join(base, "Programs", "肯度网-工作助手", "data"),
        os.path.join(base, "肯度网工作助手", "data"),
        os.path.join(base, APP_NAME, "data"),
    ]
    migrated = os.path.isfile(os.path.join(cand, "settings.json"))
    for old in legacies:
        if migrated or os.path.abspath(old) == os.path.abspath(cand) or not os.path.isdir(old):
            continue
        _migrate_data_dir(old, cand)
        migrated = os.path.isfile(os.path.join(cand, "settings.json"))
    if _writable_dir(cand):
        return cand
    fb = os.path.join(tempfile.gettempdir(), APP_NAME, "data")
    _writable_dir(fb)
    return fb


def _public_dir(path):
    try:
        return os.path.abspath(path)
    except Exception:
        return path


def _ver_tuple(v):
    nums = re.findall(r"\d+", str(v or ""))
    return tuple(int(x) for x in nums[:4]) if nums else (0,)


# --------------------------------------------------------------------------
# 采集任务子类：捕获每一条核验记录（含失败），用于实时状态与失败摘要
# --------------------------------------------------------------------------
class _V76Task(CollectTask):
    def __init__(self, *args, record_cb=None, **kwargs):
        self._v76_record_cb = record_cb or (lambda rec: None)
        super().__init__(*args, **kwargs)

    def _record(self, rec):
        try:
            self._v76_record_cb(rec)
        except Exception:
            pass
        return super()._record(rec)


class Service76(object):
    def __init__(self):
        self.lock = threading.RLock()
        self.phase = "idle"          # idle | running | stopped | done | error
        self.error = None
        self.categories = list(cat.DEFAULT_CATEGORIES)
        self.max_count = 0
        self.current_province = ""
        self.city = ""
        self.county = ""

        # 累计（已完成/已停止省份）
        self.acc_prepared_rows = []
        self.acc_failed_raw = []
        self.acc_categories_counts = {k: 0 for k in cat.CATEGORY_KEYS}
        self.acc_scanned = 0
        self.acc_total = 0
        self.acc_official_total = 0
        self.acc_supplement_total = 0
        self.acc_alias_total = 0
        self.acc_alias_in_province = 0
        self.acc_alias_out_of_province = 0
        self.acc_supplement_terms = []
        self.acc_elapsed = 0.0

        # 当前省份实时
        self.local_scanned = 0
        self.local_total = 0
        self.local_official_total = 0
        self.local_supplement_total = 0
        self.local_alias_total = 0
        self.local_alias_in_province = 0
        self.local_alias_out_of_province = 0
        self.local_supplement_terms = []
        self.local_current = ""
        self._records = {}           # certId -> trimmed record（当前省份）
        self._run_provinces = []
        self._single_mode = True

        self.exports = []
        self.export = None

        self.logs_list = []
        self._log_seq = 0            # 日志单调递增序号：前端按 seq 增量拉取，避免截断后索引错位
        self._start_guard = False    # 防止启动检查与置位间隙被并发启动
        self.start_ts = 0.0
        self._worker = None
        self._task = None
        self._cancel_event = None
        self._retry_running = False

        self._pv_cm = None
        self._pv_cm_lock = threading.Lock()
        self._pv_cm_ready = threading.Event()
        self._pv_cm_err = None
        # 异步试采状态
        self._pv_lock = threading.RLock()
        self._pv_cancel = None
        self._pv_thread = None
        self._pv_t0 = 0.0
        self._pv_state = {
            "running": False, "done": False, "cancelled": False, "error": None,
            "scanned": 0, "target_hits": PREVIEW_TARGET_HITS, "hits": 0, "failed": 0,
            "elapsed": 0.0, "deadline": PREVIEW_DEADLINE, "partial": False, "reason": "",
            "by_category": {k: 0 for k in cat.CATEGORY_KEYS},
            "rows": [], "failed_items": [], "advice": "",
        }
        self._pv_timeout = None
        self._pv_timer = None
        self._pv_stop_by_user = False

        self._mon_timer = None
        self._mon_state = "paused"
        self._mon_next = ""
        self._mon_at = "09:00"
        self._mon_params = {}

        self.settings = self._load_settings()
        self._ensure_dirs()
        self._init_db()
        self._load_monitor_config()
        self._log("服务已就绪（%s）· 数据目录 %s" % (VERSION, self.settings.get("data_dir")))
        self._prewarm_preview_cm()

    # 试采共用的会话 Cookie 管理器（后台预热，避免每次试采都重启无头浏览器）
    def _prewarm_preview_cm(self):
        def _work():
            try:
                cm = CookieManager(log_cb=lambda s: None)
                with self._pv_cm_lock:
                    self._pv_cm = cm
            except Exception as e:
                with self._pv_cm_lock:
                    self._pv_cm_err = str(e)[:160]
            finally:
                self._pv_cm_ready.set()
        def _launch():
            time.sleep(6)  # 避开窗口冷启动高峰，缩短用户感知的启动时长
            _work()
        threading.Thread(target=_launch, name="v76-cm-prewarm", daemon=True).start()

    def _get_preview_cm(self):
        """取共享的会话管理器；预热失败时回退到现场新建。"""
        try:
            self._pv_cm_ready.wait(timeout=8)
        except Exception:
            pass
        with self._pv_cm_lock:
            if self._pv_cm is not None:
                return self._pv_cm, True
            self._pv_cm_err = None
        return (CookieManager(log_cb=lambda s: None), False)

    # ------------------------------------------------------------------ 设置
    def _default_settings(self):
        dd = default_data_dir()
        return {
            "data_dir": dd,
            "export_dir": os.path.join(dd, "exports"),
            "storage_configured": False,
            "sound": False,
            "sound_opt_in": "v15",
            "flash": True,
            "workers": 8,
            "interval": 0.5,
            "retry": 3,
            "enable_batch": True,
            "enable_dedupe_priority": True,
            "enable_enrich": False,
            "auto_clean": False,
            "auto_copy": False,
            "max_count": 0,
            "province": "山东省",
            "city": "全部",
            "county": "全部",
            "categories": list(cat.DEFAULT_CATEGORIES),
            "env_keywords": list(cat.DEFAULT_ENV_KEYWORDS),
            "env_min_items": 1,
            "env_min_ratio": 0,
            "update_url": DEFAULT_UPDATE_URL,
            "lan_update_url": "",
        }

    def _settings_path(self, data_dir=None):
        base = data_dir or self.settings.get("data_dir") or default_data_dir()
        return os.path.join(base, "settings.json")

    def _load_settings(self):
        defaults = self._default_settings()
        # data_dir 优先从环境变量/程序目录推导；若程序目录 data/settings.json 有 data_dir 则尊重
        candidate = defaults["data_dir"]
        st = dict(defaults)
        had_settings = False
        try:
            p = self._settings_path(candidate)
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                had_settings = True
                for k in st:
                    if k in data and data[k] is not None:
                        st[k] = data[k]
                # 既有安装已有存储目录，视为已配置；仅全新安装（无 settings.json）强制引导
                if "storage_configured" not in data:
                    st["storage_configured"] = bool(data.get("data_dir") and data.get("export_dir"))
        except Exception:
            pass
        st["storage_configured"] = bool(st.get("storage_configured", had_settings))
        # 品牌更名后：设置中若仍指向旧安装目录 data，迁移到新目录并纠正路径
        old_marker = os.path.join("Programs", "肯度网-工作助手")
        dd = str(st.get("data_dir") or "")
        new_dd = defaults["data_dir"]
        if old_marker.lower() in dd.lower() and os.path.normcase(os.path.abspath(dd)) != os.path.normcase(os.path.abspath(new_dd)):
            try:
                os.makedirs(new_dd, exist_ok=True)
                for name in os.listdir(dd):
                    s = os.path.join(dd, name)
                    d = os.path.join(new_dd, name)
                    if os.path.exists(d):
                        continue
                    if os.path.isdir(s):
                        shutil.move(s, d)
                    else:
                        shutil.copy2(s, d)
            except Exception:
                pass
            st["data_dir"] = new_dd
            try:
                with open(self._settings_path(new_dd), "w", encoding="utf-8") as f:
                    json.dump(st, f, ensure_ascii=False, indent=2)
            except Exception:
                pass
        # 旧版 exe 同级 data 路径迁移到用户目录，避免覆盖升级后设置丢失或再次弹存储引导
        legacy_exe_data = os.path.abspath(os.path.join(_program_dir(), "data"))
        cur_dd = os.path.abspath(str(st.get("data_dir") or ""))
        if cur_dd == legacy_exe_data and os.path.normcase(cur_dd) != os.path.normcase(os.path.abspath(defaults["data_dir"])):
            st["data_dir"] = defaults["data_dir"]
            st["export_dir"] = os.path.join(defaults["data_dir"], "exports")
            st["storage_configured"] = True
        # 规范化
        try:
            st["workers"] = max(1, min(32, int(st.get("workers", 8))))
        except Exception:
            st["workers"] = 8
        try:
            st["interval"] = max(0.0, min(10.0, float(st.get("interval", 0.5))))
        except Exception:
            st["interval"] = 0.5
        try:
            st["retry"] = max(0, min(10, int(st.get("retry", 3))))
        except Exception:
            st["retry"] = 3
        try:
            st["max_count"] = max(0, int(st.get("max_count", 0) or 0))
        except Exception:
            st["max_count"] = 0
        for k in ("sound", "flash", "enable_batch", "enable_dedupe_priority"):
            st[k] = bool(st.get(k, True))
        for k in ("auto_clean", "auto_copy"):
            st[k] = bool(st.get(k, False))
        # v1.5：完成提示音改为默认关闭，由用户在设置中主动开启
        if st.get("sound_opt_in") != "v15":
            st["sound"] = False
            st["sound_opt_in"] = "v15"
            try:
                p0 = self._settings_path(st["data_dir"] if st.get("data_dir") else defaults["data_dir"])
                with open(p0, "w", encoding="utf-8") as f:
                    json.dump(st, f, ensure_ascii=False, indent=1)
            except Exception:
                pass
        st["enable_enrich"] = bool(st.get("enable_enrich", False))
        st["data_dir"] = _public_dir(st.get("data_dir") or defaults["data_dir"])
        if not st.get("export_dir"):
            st["export_dir"] = os.path.join(st["data_dir"], "exports")
        st["export_dir"] = _public_dir(st["export_dir"])
        # 业务范围固定为环境检测（不受旧设置/请求参数影响）
        st["categories"] = ["env"]
        st["env_keywords"] = cat.migrate_env_keywords(st.get("env_keywords"))
        if st.get("province") not in regions.PROVINCE_CITIES:
            st["province"] = "山东省"
        for k in ("city", "county"):
            if not st.get(k):
                st[k] = "全部"
        st["update_url"] = str(st.get("update_url") or DEFAULT_UPDATE_URL).strip()
        return st

    def _save_settings(self, data_dir=None):
        base = data_dir or self.settings.get("data_dir") or default_data_dir()
        try:
            os.makedirs(base, exist_ok=True)
            p = self._settings_path(base)
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.settings, f, ensure_ascii=False, indent=1)
            os.replace(tmp, p)
        except Exception:
            pass

    def _ensure_dirs(self):
        dd = self.settings.get("data_dir") or default_data_dir()
        for sub in ("exports", "logs", "db"):
            try:
                os.makedirs(os.path.join(dd, sub), exist_ok=True)
            except Exception:
                pass
        if self.settings.get("export_dir"):
            try:
                os.makedirs(self.settings["export_dir"], exist_ok=True)
            except Exception:
                pass

    def public_settings(self):
        st = dict(self.settings)
        return st

    # ------------------------------------------------------------------ DB
    def _db_path(self):
        return os.path.join(self.settings["data_dir"], "db", "app.db")

    def _connect(self):
        con = sqlite3.connect(self._db_path(), timeout=10.0)
        try:
            con.execute("PRAGMA busy_timeout=8000")
        except Exception:
            pass
        return con

    def _init_db(self):
        try:
            p = self._db_path()
            os.makedirs(os.path.dirname(p), exist_ok=True)
            con = sqlite3.connect(p, timeout=10.0)
            try:
                con.execute("PRAGMA journal_mode=WAL")
            except Exception:
                pass
            try:
                con.execute(
                    """CREATE TABLE IF NOT EXISTS tasks (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        started_at TEXT, site TEXT, site_label TEXT, region TEXT,
                        categories TEXT, categories_label TEXT,
                        scanned INTEGER, hits INTEGER, failed INTEGER,
                        status TEXT, filename TEXT, path TEXT, elapsed REAL,
                        province TEXT, city TEXT, county TEXT
                    )"""
                )
                con.commit()
                # 兼容旧表缺列
                cols = {row[1] for row in con.execute("PRAGMA table_info(tasks)").fetchall()}
                for col in ("site_label", "categories", "categories_label", "filename", "path",
                            "elapsed", "province", "city", "county"):
                    if col not in cols:
                        ctype = "REAL" if col == "elapsed" else ("INTEGER" if col in ("scanned", "hits", "failed") else "TEXT")
                        con.execute("ALTER TABLE tasks ADD COLUMN %s %s" % (col, ctype))
                con.execute(
                    """CREATE TABLE IF NOT EXISTS scripts (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        title TEXT, category TEXT, content TEXT, updated_at TEXT
                    )"""
                )
                con.execute(
                    """CREATE TABLE IF NOT EXISTS vault (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        site TEXT, url TEXT, username TEXT, password TEXT, note TEXT, updated_at TEXT
                    )"""
                )
                con.execute("CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT)")
                con.commit()
                self._cleanup_tasks(con)
            finally:
                con.close()
        except Exception:
            pass

    def _cleanup_tasks(self, con=None, days=TASK_RETENTION_DAYS):
        cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
        own = con is None
        if own:
            con = self._connect()
        try:
            con.execute("DELETE FROM tasks WHERE started_at < ?", (cutoff,))
            con.commit()
        except Exception:
            pass
        finally:
            if own:
                try:
                    con.close()
                except Exception:
                    pass

    def _add_task(self, row):
        try:
            con = self._connect()
            try:
                con.execute(
                    """INSERT INTO tasks (started_at, site, site_label, region, categories,
                        categories_label, scanned, hits, failed, status, filename, path,
                        elapsed, province, city, county)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        row.get("started_at"), row.get("site", SITE_LABEL), row.get("site_label", ""),
                        row.get("region", ""), json.dumps(row.get("categories") or [], ensure_ascii=False),
                        row.get("categories_label", ""), int(row.get("scanned", 0) or 0),
                        int(row.get("hits", 0) or 0), int(row.get("failed", 0) or 0),
                        row.get("status", ""), row.get("filename", "") or "", row.get("path", "") or "",
                        float(row.get("elapsed", 0) or 0), row.get("province", "") or "",
                        row.get("city", "") or "", row.get("county", "") or "",
                    ),
                )
                con.commit()
                return con.execute("SELECT last_insert_rowid()").fetchone()[0]
            finally:
                con.close()
        except Exception:
            return 0

    def _list_tasks(self):
        self._cleanup_tasks()
        out = []
        try:
            con = self._connect()
            con.row_factory = sqlite3.Row
            try:
                rows = con.execute(
                    "SELECT * FROM tasks ORDER BY started_at DESC, id DESC LIMIT 500"
                ).fetchall()
                for r in rows:
                    out.append({k: r[k] for k in r.keys()})
            finally:
                con.close()
        except Exception as e:
            try:
                self._log("任务历史读取失败：%s" % str(e)[:120], "err")
            except Exception:
                pass
        return out

    def _get_task(self, task_id):
        try:
            con = self._connect()
            con.row_factory = sqlite3.Row
            try:
                row = con.execute("SELECT * FROM tasks WHERE id = ?", (int(task_id),)).fetchone()
                return {k: row[k] for k in row.keys()} if row else None
            finally:
                con.close()
        except Exception:
            return None

    # ------------------------------------------------------------------ 日志
    def _log_path(self):
        return os.path.join(self.settings["data_dir"], "logs", "v76.log")

    def _log(self, msg, level="info"):
        text = str(msg)
        entry = {"t": time.strftime("%H:%M:%S"), "msg": text, "level": level}
        with self.lock:
            self._log_seq += 1
            entry["seq"] = self._log_seq
            self.logs_list.append(entry)
            if len(self.logs_list) > MAX_LOGS:
                self.logs_list = self.logs_list[-MAX_LOGS:]
        try:
            os.makedirs(os.path.dirname(self._log_path()), exist_ok=True)
            with open(self._log_path(), "a", encoding="utf-8") as f:
                f.write("[%s] %s\n" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), text))
        except Exception:
            pass

    def _recent_log_lines(self, limit=300):
        lines = []
        with self.lock:
            for e in self.logs_list[-limit:]:
                lines.append("[%s] %s" % (e.get("t", ""), e.get("msg", "")))
        if len(lines) < limit:
            try:
                p = self._log_path()
                if os.path.isfile(p):
                    with open(p, encoding="utf-8", errors="ignore") as f:
                        tail = f.readlines()[-limit:]
                    lines = [x.rstrip("\n") for x in tail]
            except Exception:
                pass
        return lines[-limit:]

    # ------------------------------------------------------------------ 工具
    def _clean_region(self, value):
        s = str(value or "").strip()
        if s in ("", "全部", "全部地市", "全部区县", regions.ALL):
            return ""
        return s

    def _env_gate(self):
        """环境检测命中门槛（v1.0.0 修复）：取消项数/占比门槛，任一环境检测能力项即命中，避免漏采。"""
        return 1, 0.0

    def _org_hit(self, cc, ability_total, categories):
        mi, mr = self._env_gate()
        return cat.org_match(cc, ability_total, categories, mi, mr)

    def _make_task(self, prov, city, county, max_count=0, log_cb=None, progress_cb=None,
                   cancel_event=None, record_cb=None, categories=None):
        filter_cats = ["env"]
        return _V76Task(
            province=prov,
            keywords=[],
            exclude_keywords=[],
            filtering=False,
            preset_name="环境检测",
            only_valid=False,
            output_path="",
            max_count=int(max_count or 0),
            workers=int(self.settings.get("workers") or 8),
            log_cb=log_cb or (lambda s: None),
            progress_cb=progress_cb or (lambda *a: None),
            hit_cb=None,
            cancel_event=cancel_event or threading.Event(),
            city=self._clean_region(city),
            county=self._clean_region(county),
            auto_export=False,
            site_id=SITE_ID,
            record_cb=record_cb,
            env_keywords=self.settings.get("env_keywords"),
            category_filter=filter_cats,
            env_min_items=self._env_gate()[0],
            env_min_ratio=self._env_gate()[1],
        )

    @staticmethod
    def _trim_record(rec, province):
        keys = (
            "certId", "entName", "addr", "cerCode", "cerState", "cerStateText",
            "issAuthName", "issBlicDate", "valTo", "contactName", "contactTel",
            "city", "county", "abilityTotal", "catCounts", "catItems",
            "queryError", "matched",
        )
        out = {}
        for k in keys:
            if k in rec:
                out[k] = rec.get(k)
        if not isinstance(out.get("catCounts"), dict):
            out["catCounts"] = {}
        if not isinstance(out.get("catItems"), dict):
            out["catItems"] = {}
        out["province"] = province or out.get("province") or ""
        return out

    def _api_row_from_prepared(self, row):
        phones = row.get("phones") or []
        if not isinstance(phones, list):
            phones = []
        contact = str(phones[0]) if phones else ""
        tel2 = " / ".join(str(p) for p in phones[1:]) if len(phones) > 1 else ""
        return {
            "entName": str(row.get("entName") or ""),
            "certNo": str(row.get("cerCode") or ""),
            "certValid": exporter76.format_date(row.get("valTo")),
            "city": str(row.get("city") or ""),
            "province": str(row.get("province") or ""),
            "scope": str(row.get("scope") or ""),
            "contactName": str(row.get("contactName") or ""),
            "contact": contact,
            "tel2": tel2,
            "priority": str(row.get("priority") or ""),
            "result": "ok",
            "reason": "",
        }

    def _api_row_from_failed(self, rec):
        phones = scoring.split_phones(rec.get("contactTel") or "")
        contact = phones[0] if phones else ""
        tel2 = " / ".join(phones[1:]) if len(phones) > 1 else ""
        return {
            "entName": str(rec.get("entName") or ""),
            "certNo": str(rec.get("cerCode") or ""),
            "certValid": exporter76.format_date(rec.get("valTo")),
            "city": str(rec.get("city") or ""),
            "province": str(rec.get("province") or ""),
            "scope": "",
            "contactName": str(rec.get("contactName") or ""),
            "contact": contact,
            "tel2": tel2,
            "priority": "",
            "result": "fail",
            "reason": str(rec.get("queryError") or "")[:200],
        }

    def _api_row_from_live(self, rec, categories, prov, dedupe_on):
        scope = cat.scope_text(rec.get("catItems") or {}, categories)
        priority = ""
        if dedupe_on:
            probe_rec = dict(rec)
            probe_rec["scope"] = scope
            priority = scoring.priority_of(scoring.score_record(probe_rec, prov))
        phones = scoring.split_phones(rec.get("contactTel") or "")
        contact = phones[0] if phones else ""
        tel2 = " / ".join(phones[1:]) if len(phones) > 1 else ""
        return {
            "entName": str(rec.get("entName") or ""),
            "certNo": str(rec.get("cerCode") or ""),
            "certValid": exporter76.format_date(rec.get("valTo")),
            "city": str(rec.get("city") or ""),
            "province": str(rec.get("province") or prov or ""),
            "scope": scope,
            "contactName": str(rec.get("contactName") or ""),
            "contact": contact,
            "tel2": tel2,
            "priority": priority,
            "result": "ok",
            "reason": "",
        }

    # ------------------------------------------------------------------ bootstrap / regions
    def bootstrap(self):
        st = self.settings
        prov = st.get("province") or "山东省"
        if prov not in regions.PROVINCE_CITIES:
            prov = "山东省"
        city = st.get("city") or "全部"
        cities = regions.get_cities(prov)
        if city not in cities:
            city = "全部"
        counties = regions.get_counties(prov, city)
        county = st.get("county") or "全部"
        if county not in counties:
            county = "全部"
        categories = list(st.get("categories") or cat.DEFAULT_CATEGORIES)
        ckpt = self.checkpoint_info({"province": prov, "city": city, "county": county,
                                     "categories": categories})
        last_export = None
        for row in self._list_tasks():
            if row.get("filename"):
                last_export = {
                    "filename": row.get("filename"),
                    "hits": int(row.get("hits") or 0),
                    "time": row.get("started_at") or "",
                    "path": row.get("path") or "",
                }
                break
        return {
            "ok": True,
            "app_name": APP_NAME,
            "version": VERSION,
            "provinces": list(regions.PROVINCE_CITIES.keys()),
            "cities": cities,
            "counties": counties,
            "categories": cat.category_defaults(),
            "settings": self.public_settings(),
            "checkpoint": ckpt,
            "last_export": last_export,
            "monitor": self.monitor_status(),
            "site": {"id": SITE_ID, "label": SITE_LABEL,
                     "name": "全国认证认可信息公共服务平台（cx.cnca.cn）"},
        }

    def regions_payload(self, payload):
        payload = payload or {}
        prov = (payload.get("province") or self.settings.get("province") or "山东省").strip()
        if prov not in regions.PROVINCE_CITIES:
            return {"ok": False, "error": "未知省份", "cities": [], "counties": []}
        city = (payload.get("city") or "全部").strip()
        return {
            "ok": True,
            "cities": regions.get_cities(prov),
            "counties": regions.get_counties(prov, city),
        }

    # ------------------------------------------------------------------ 设置更新
    def update_settings(self, payload):
        payload = payload or {}
        with self.lock:
            st = dict(self.settings)
            dd_changed = False
            old_dd = st.get("data_dir")
            if "data_dir" in payload and payload.get("data_dir") is not None:
                raw_dd = str(payload.get("data_dir") or "").strip()
                if not raw_dd:
                    return {"ok": False, "error": "数据目录不能为空"}
                new_dd = _public_dir(raw_dd)
                if new_dd != st.get("data_dir"):
                    if not _writable_dir(new_dd):
                        return {"ok": False, "error": "目录不可写：%s" % new_dd}
                    st["data_dir"] = new_dd
                    st["export_dir"] = os.path.join(new_dd, "exports")
                    dd_changed = True
            if dd_changed:
                _migrate_data_dir(old_dd, st["data_dir"])
            for k in ("sound", "flash", "enable_batch", "enable_dedupe_priority", "enable_enrich", "auto_clean", "auto_copy"):
                if k in payload:
                    st[k] = bool(payload[k])
            if "workers" in payload:
                try:
                    fv = float(payload["workers"])
                    if not fv.is_integer():
                        return {"ok": False, "error": "并发线程需为 1-32 的整数"}
                    st["workers"] = max(1, min(32, int(fv)))
                except Exception:
                    return {"ok": False, "error": "并发线程需为 1-32 的整数"}
            if "interval" in payload:
                try:
                    st["interval"] = max(0.0, min(10.0, float(payload["interval"])))
                except Exception:
                    return {"ok": False, "error": "请求间隔需为 0-10 的数字"}
            if "retry" in payload:
                try:
                    fv = float(payload["retry"])
                    if not fv.is_integer():
                        return {"ok": False, "error": "失败重试需为 0-10 的整数"}
                    st["retry"] = max(0, min(10, int(fv)))
                except Exception:
                    return {"ok": False, "error": "失败重试需为 0-10 的整数"}
            if "env_keywords" in payload:
                st["env_keywords"] = cat.normalize_env_keywords(payload.get("env_keywords"))
            if "env_min_items" in payload:
                st["env_min_items"] = 1
            if "env_min_ratio" in payload:
                st["env_min_ratio"] = 0
            if "max_count" in payload:
                try:
                    st["max_count"] = max(0, int(float(payload["max_count"] or 0)))
                except Exception:
                    return {"ok": False, "error": "单次上限需为不小于 0 的整数"}
            if "province" in payload and str(payload.get("province") or "").strip():
                prov = str(payload.get("province")).strip()
                if prov not in regions.PROVINCE_CITIES:
                    return {"ok": False, "error": "未知省份"}
                st["province"] = prov
                if "city" not in payload:
                    st["city"] = "全部"
                if "county" not in payload:
                    st["county"] = "全部"
            if "city" in payload:
                city = str(payload.get("city") or "全部").strip() or "全部"
                if city != "全部" and city not in regions.get_cities(st.get("province") or "山东省"):
                    city = "全部"
                st["city"] = city
                if "county" not in payload:
                    st["county"] = "全部"
            if "county" in payload:
                county = str(payload.get("county") or "全部").strip() or "全部"
                if county != "全部" and county not in regions.get_counties(st.get("province") or "山东省", st.get("city") or "全部"):
                    county = "全部"
                st["county"] = county
            if "categories" in payload:
                st["categories"] = ["env"]
            if "export_dir" in payload and payload.get("export_dir"):
                st["export_dir"] = _public_dir(str(payload["export_dir"]).strip())
            if "update_url" in payload:
                st["update_url"] = str(payload.get("update_url") or "").strip() or DEFAULT_UPDATE_URL
            if "lan_update_url" in payload:
                st["lan_update_url"] = str(payload.get("lan_update_url") or "").strip()
            if "storage_configured" in payload:
                st["storage_configured"] = bool(payload["storage_configured"])
            self.settings = st
            self._ensure_dirs()
            if dd_changed:
                self._init_db()
            self._save_settings()
        return {"ok": True, "settings": self.public_settings()}

    def complete_storage_setup(self, payload):
        """首次启动引导：确认数据文件夹与导出存储文件夹，完成后不再强制弹出。"""
        payload = payload or {}
        with self.lock:
            st = dict(self.settings)
            dd = _public_dir(str(payload.get("data_dir") or st.get("data_dir") or "").strip())
            ed = _public_dir(str(payload.get("export_dir") or st.get("export_dir") or "").strip())
            if not dd or not _writable_dir(dd):
                return {"ok": False, "error": "数据文件夹不可写，请重新选择"}
            if not ed or not _writable_dir(ed):
                return {"ok": False, "error": "存储文件夹不可写，请重新选择"}
            old_dd = st.get("data_dir")
            dd_changed = os.path.normcase(os.path.abspath(dd)) != os.path.normcase(
                os.path.abspath(old_dd or ""))
            st["data_dir"] = dd
            st["export_dir"] = ed
            st["storage_configured"] = True
            if dd_changed:
                _migrate_data_dir(old_dd, dd)
            self.settings = st
            self._ensure_dirs()
            if dd_changed:
                self._init_db()
            self._save_settings()
        return {"ok": True, "settings": self.public_settings()}

    # ------------------------------------------------------------------ 界面状态记忆（跨重启）
    def _ui_state_path(self):
        dd = self.settings.get("data_dir") or default_data_dir()
        return os.path.join(dd, "ui_state.json")

    def get_ui_state(self):
        try:
            p = self._ui_state_path()
            if os.path.isfile(p):
                with open(p, encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    return {"ok": True, "state": data}
        except Exception:
            pass
        return {"ok": True, "state": {}}

    def save_ui_state(self, payload):
        payload = payload or {}
        if not isinstance(payload, dict):
            return {"ok": False, "error": "界面状态格式错误"}
        state = {}
        try:
            p = self._ui_state_path()
            if os.path.isfile(p):
                with open(p, encoding="utf-8") as f:
                    old = json.load(f)
                if isinstance(old, dict):
                    state = old
        except Exception:
            state = {}
        allowed = ("module", "clean_html", "clean_result", "clean_opts", "clean_opts_ver", "clean_stats",
                   "result_tab", "settings_tab", "clean_ts", "words", "theme", "sc_categories", "win_size")
        if "win_size" in payload:
            ws = payload.get("win_size")
            if not (isinstance(ws, list) and len(ws) == 2 and
                    (1020 <= ws[0] <= 10000 and 680 <= ws[1] <= 10000)):
                payload = {k: v for k, v in payload.items() if k != "win_size"}
        for k in allowed:
            if k in payload:
                v = payload.get(k)
                if k == "words":
                    if isinstance(v, list):
                        seen = set()
                        cleaned = []
                        for w in v[:80]:
                            s = str(w or "").strip()[:40]
                            if s and s not in seen:
                                seen.add(s)
                                cleaned.append(s)
                        v = cleaned
                    else:
                        continue
                elif isinstance(v, str):
                    v = v[:400000]
                state[k] = v
        state["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        try:
            dd = self.settings.get("data_dir") or default_data_dir()
            os.makedirs(dd, exist_ok=True)
            tmp = self._ui_state_path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(state, f, ensure_ascii=False, separators=(",", ":"))
            os.replace(tmp, self._ui_state_path())
            return {"ok": True, "state": state}
        except Exception as e:
            return {"ok": False, "error": str(e)[:120]}

    # ------------------------------------------------------------------ 断点
    def checkpoint_info(self, payload=None):
        payload = payload or {}
        st = self.settings
        prov = (payload.get("province") or st.get("province") or "山东省").strip()
        if prov not in regions.PROVINCE_CITIES:
            return None
        city = self._clean_region(payload.get("city", st.get("city") or "全部"))
        county = self._clean_region(payload.get("county", st.get("county") or "全部"))
        categories = cat.normalize_categories(payload.get("categories") or st.get("categories"))
        if not categories:
            categories = list(cat.DEFAULT_CATEGORIES)
        try:
            task = self._make_task(prov, city, county, max_count=0)
            exists, scanned, total, _raw_hits = task.checkpoint_status()
            if not exists:
                return None
            hits = self._checkpoint_hits(task, categories)
            updated_at = ""
            try:
                state_path = os.path.join(task.ckpt_dir, "state.json")
                updated_at = datetime.fromtimestamp(os.path.getmtime(state_path)).strftime("%Y-%m-%d %H:%M:%S")
            except Exception:
                pass
            return {
                "exists": True, "province": prov, "scanned": int(scanned),
                "total": int(total), "hits": int(hits), "updated_at": updated_at,
            }
        except Exception:
            return None

    def _checkpoint_hits(self, task, categories):
        p = os.path.join(task.ckpt_dir, "results.jsonl")
        if not os.path.isfile(p):
            return 0
        n = 0
        try:
            with open(p, encoding="utf-8", errors="ignore") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except Exception:
                        continue
                    cc = rec.get("catCounts") or {}
                    if self._org_hit(cc, rec.get("abilityTotal", 0), categories):
                        n += 1
        except Exception:
            pass
        return n

    def checkpoints_clear(self, payload=None):
        payload = payload or {}
        st = self.settings
        provs = payload.get("provinces")
        if isinstance(provs, list) and provs:
            provs = [p for p in provs if p in regions.PROVINCE_CITIES]
        else:
            prov = (payload.get("province") or st.get("province") or "山东省").strip()
            provs = [prov] if prov in regions.PROVINCE_CITIES else []
        city = self._clean_region(payload.get("city", st.get("city") or "全部"))
        county = self._clean_region(payload.get("county", st.get("county") or "全部"))
        n = 0
        for prov in provs:
            try:
                task = self._make_task(prov, city, county, max_count=0)
                if os.path.isdir(task.ckpt_dir):
                    n += 1
                task.clear_checkpoint()
            except Exception:
                pass
        self._log("已清理未完成断点（%d 个）。" % n, "warn")
        with self.lock:
            if self.phase == "stopped":
                # 放弃断点后回到干净的空闲态（历史与导出文件不受影响）
                self.phase = "idle"
                self.error = None
                self.acc_prepared_rows = []
                self.acc_failed_raw = []
                self.acc_categories_counts = {k: 0 for k in cat.CATEGORY_KEYS}
                self.acc_scanned = 0
                self.acc_total = 0
                self.acc_elapsed = 0.0
                self.local_scanned = 0
                self.local_total = 0
                self.local_current = ""
                self._records = {}
                self.exports = []
                self.export = None
        return {"ok": True, "cleared": n}

    # ------------------------------------------------------------------ 采集状态
    def _reset_run_state(self, provinces, city, county, categories, max_count):
        with self.lock:
            self.phase = "idle"
            self.error = None
            self.categories = list(categories)
            self.max_count = int(max_count or 0)
            self._run_provinces = list(provinces)
            self._single_mode = len(provinces) == 1
            self.city = city if self._single_mode else ""
            self.county = county if self._single_mode else ""
            self.current_province = provinces[0] if provinces else ""
            self.acc_prepared_rows = []
            self.acc_failed_raw = []
            self.acc_categories_counts = {k: 0 for k in cat.CATEGORY_KEYS}
            self.acc_scanned = 0
            self.acc_total = 0
            self.acc_official_total = 0
            self.acc_supplement_total = 0
            self.acc_alias_total = 0
            self.acc_alias_in_province = 0
            self.acc_alias_out_of_province = 0
            self.acc_supplement_terms = []
            self.acc_elapsed = 0.0
            self.local_scanned = 0
            self.local_total = 0
            self.local_official_total = 0
            self.local_supplement_total = 0
            self.local_alias_total = 0
            self.local_alias_in_province = 0
            self.local_alias_out_of_province = 0
            self.local_supplement_terms = []
            self.local_current = ""
            self._records = {}
            self.exports = []
            self.export = None
            self.logs_list = []
            self.error = None

    def start(self, payload):
        payload = payload or {}
        with self.lock:
            if self.phase == "running" or (self._worker is not None and self._worker.is_alive()) \
                    or getattr(self, "_start_guard", False):
                return {"ok": False, "error": "已有采集任务正在运行，请先停止或等待完成。"}
            self._start_guard = True
        started_ok = False
        try:
            result = self._start_inner(payload)
            started_ok = bool(result.get("ok") and result.get("started"))
            return result
        finally:
            if not started_ok:
                with self.lock:
                    self._start_guard = False

    def _start_inner(self, payload):
        with self._pv_lock:
            if self._pv_state.get("running"):
                self._pv_stop_by_user = True
                if self._pv_cancel is not None:
                    self._pv_cancel.set()
                if getattr(self, "_pv_timer", None) is not None:
                    try:
                        self._pv_timer.cancel()
                    except Exception:
                        pass
                self._pv_state.update({"running": False, "done": True, "cancelled": True})

        raw_provs = payload.get("provinces")
        provinces = []
        if isinstance(raw_provs, list) and raw_provs:
            seen = set()
            for p in raw_provs:
                p = str(p).strip()
                if p in regions.PROVINCE_CITIES and p not in seen:
                    seen.add(p)
                    provinces.append(p)
        if not provinces:
            prov = str(payload.get("province") or self.settings.get("province") or "山东省").strip()
            if prov not in regions.PROVINCE_CITIES:
                return {"ok": False, "error": "请选择有效的省份。"}
            provinces = [prov]
        if len(provinces) > 1 and not bool(self.settings.get("enable_batch", True)):
            return {"ok": False, "error": "「批量与监控」已在设置中关闭，无法启动多省批量队列。"}

        categories = ["env"]

        try:
            max_count = max(0, int(float(payload.get("max_count", self.settings.get("max_count", 0)) or 0)))
        except Exception:
            max_count = 0

        single = len(provinces) == 1
        city = self._clean_region(payload.get("city", self.settings.get("city") or "全部")) if single else ""
        county = self._clean_region(payload.get("county", self.settings.get("county") or "全部")) if single else ""
        resume = payload.get("resume")

        # 记录最近使用的条件
        st = self.settings
        st.update({
            "province": provinces[0],
            "city": city or "全部",
            "county": county or "全部",
            "categories": list(categories),
            "max_count": max_count,
        })
        self._save_settings()

        # 检查断点
        existing = []
        for prov in provinces:
            try:
                task = self._make_task(prov, city, county, max_count=0, categories=categories)
                ex, sc, tot, _raw = task.checkpoint_status()
                if ex:
                    existing.append({
                        "province": prov, "scanned": int(sc), "total": int(tot),
                        "hits": self._checkpoint_hits(task, categories),
                    })
            except Exception:
                pass
        if existing and resume not in ("continue", "fresh"):
            return {"ok": False, "needs_confirm": True, "checkpoint": existing[0]}
        if resume == "fresh":
            for prov in provinces:
                try:
                    self._make_task(prov, city, county, max_count=0, categories=categories).clear_checkpoint()
                except Exception:
                    pass

        self._reset_run_state(provinces, city, county, categories, max_count)
        with self.lock:
            self.phase = "running"
            self.start_ts = time.time()
            self._cancel_event = threading.Event()
            self._worker = threading.Thread(
                target=self._run_batch,
                args=(provinces, city, county, categories, max_count),
                name="v76-collect", daemon=True,
            )
            self._worker.start()
            self._start_guard = False
        self._log("开始采集：%s · 业务范围 %s%s" % (
            "、".join(provinces), cat.categories_label(categories),
            (" · 单次上限 %d" % max_count) if max_count else "",
        ))
        return {"ok": True, "started": True}

    def _make_log_cb(self, prov, multi):
        def cb(msg):
            text = str(msg)
            if "未开启自动导出" in text or "请在结果页勾选" in text:
                return
            prefix = "[%s] " % prov if multi else ""
            self._log(prefix + text)
        return cb

    def _make_progress_cb(self):
        def cb(phase, scanned, total, hits, extra):
            extra = extra or {}
            with self.lock:
                if phase == "list":
                    t = int(extra.get("total") or 0)
                    if t:
                        self.local_total = t
                    if "official_total" in extra:
                        self.local_official_total = int(extra.get("official_total") or 0)
                        self.local_supplement_total = int(extra.get("supplement_total") or 0)
                        self.local_alias_total = int(extra.get("alias_total") or 0)
                        self.local_alias_in_province = int(extra.get("alias_in_province") or 0)
                        self.local_alias_out_of_province = int(extra.get("alias_out_of_province") or 0)
                    if "supplement_terms" in extra:
                        self.local_supplement_terms = list(extra.get("supplement_terms") or [])
                    cur = extra.get("current")
                    if cur:
                        self.local_current = str(cur)
                else:
                    self.local_scanned = int(scanned or 0)
                    if total:
                        self.local_total = int(total)
                    cur = extra.get("current")
                    if cur:
                        self.local_current = str(cur)
        return cb

    def _make_record_cb(self, prov):
        def cb(rec):
            item = self._trim_record(rec, prov)
            cid = str(item.get("certId") or "")
            if not cid:
                return
            with self.lock:
                self._records[cid] = item
        return cb

    def _enrich_records(self, records, prov):
        """Opt-in contact enrichment via Tavily/Baidu/official website for missing phone/contact."""
        targets = [
            r for r in records
            if (not r.get("queryError"))
            and (not str(r.get("contactTel") or "").strip() or not str(r.get("contactName") or "").strip())
        ]
        if not targets:
            self._log("补全联系方式：所有机构均已有联系人和电话，无需补全。")
            return
        self._log("开始补全联系方式：%d 家缺少联系人/电话（Tavily 搜索 / 官网 / 百度）…" % len(targets))
        from concurrent.futures import ThreadPoolExecutor, as_completed
        filled = 0
        ex = ThreadPoolExecutor(max_workers=4, thread_name_prefix="v76-enrich")
        try:
            futs = {ex.submit(v76_enrich.enrich_contact, str(r.get("entName") or ""),
                              str(r.get("city") or prov)): r for r in targets}
            for f in as_completed(futs):
                if self._cancel_event.is_set():
                    break
                rec = futs[f]
                try:
                    info = f.result() or {}
                except Exception:
                    continue
                phones = [str(x).strip() for x in (info.get("phones") or []) if str(x).strip()]
                if phones:
                    rec["contactTel"] = " / ".join(phones[:2])
                    filled += 1
                    self._log("补全 %s：%s（来源 %s）" % (
                        str(rec.get("entName") or "")[:24], rec["contactTel"],
                        "/".join(info.get("sources") or [])[:40]))
                cname = str(info.get("contact_name") or "").strip()
                if cname and not str(rec.get("contactName") or "").strip():
                    rec["contactName"] = cname
        finally:
            ex.shutdown(wait=False, cancel_futures=True)
        self._log("补全联系方式完成：%d/%d 家找到公开电话。" % (filled, len(targets)))

    def get_call_tip(self):
        content = ""
        try:
            con = self._connect()
            try:
                row = con.execute("SELECT v FROM kv WHERE k='call_tip'").fetchone()
                if row:
                    content = str(row[0] or "")
            finally:
                con.close()
        except Exception:
            pass
        return {"ok": True, "content": content}

    def save_call_tip(self, payload):
        payload = payload or {}
        content = str(payload.get("content") or "")[:8000]
        try:
            con = self._connect()
            try:
                con.execute("INSERT OR REPLACE INTO kv (k, v) VALUES ('call_tip', ?)", (content,))
                con.commit()
            finally:
                con.close()
            return {"ok": True, "content": content}
        except Exception as e:
            return {"ok": False, "error": str(e)[:150]}

    def list_scripts(self):
        out = []
        try:
            con = self._connect()
            con.row_factory = sqlite3.Row
            try:
                for row in con.execute("SELECT * FROM scripts ORDER BY id ASC"):
                    out.append({k: row[k] for k in row.keys()})
            finally:
                con.close()
        except Exception:
            pass
        return {"ok": True, "items": out}

    def save_script(self, payload):
        payload = payload or {}
        title = str(payload.get("title") or "").strip()[:60]
        category = str(payload.get("category") or "").strip()[:20] or "话术"
        content = str(payload.get("content") or "").strip()[:8000]
        if not title or not content:
            return {"ok": False, "error": "标题和内容不能为空"}
        sid = payload.get("id")
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            con = self._connect()
            con.row_factory = sqlite3.Row
            try:
                if sid:
                    cur = con.execute(
                        "UPDATE scripts SET title=?, category=?, content=?, updated_at=? WHERE id=?",
                        (title, category, content, now, int(sid)),
                    )
                    if not cur.rowcount:
                        return {"ok": False, "error": "未找到该话术"}
                else:
                    cur = con.execute(
                        "INSERT INTO scripts (title, category, content, updated_at) VALUES (?,?,?,?)",
                        (title, category, content, now),
                    )
                    sid = cur.lastrowid
                con.commit()
                row = con.execute("SELECT * FROM scripts WHERE id=?", (int(sid),)).fetchone()
                return {"ok": True, "item": {k: row[k] for k in row.keys()}}
            finally:
                con.close()
        except Exception as e:
            return {"ok": False, "error": str(e)[:150]}

    def delete_script(self, payload):
        payload = payload or {}
        sid = payload.get("id")
        if sid is None:
            return {"ok": False, "error": "缺少话术 id"}
        try:
            con = self._connect()
            try:
                con.execute("DELETE FROM scripts WHERE id=?", (int(sid),))
                con.commit()
            finally:
                con.close()
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)[:150]}

    # ------------------------------------------------------------------ 密码管理（本机轻量保护）
    @staticmethod
    def _vault_enc(text):
        key = b"kendu-local-vault"
        data = str(text or "").encode("utf-8")
        return base64.b64encode(bytes(b ^ key[i % len(key)] for i, b in enumerate(data))).decode("ascii")

    @staticmethod
    def _vault_dec(text):
        try:
            key = b"kendu-local-vault"
            out = base64.b64decode(str(text or "").encode("ascii"))
            return bytes(b ^ key[i % len(key)] for i, b in enumerate(out)).decode("utf-8")
        except Exception:
            return ""

    def list_vault(self):
        try:
            con = self._connect()
            con.row_factory = sqlite3.Row
            try:
                rows = con.execute("SELECT * FROM vault ORDER BY id").fetchall()
                return {"ok": True, "items": [{
                    "id": r["id"], "site": r["site"] or "", "url": r["url"] or "",
                    "username": r["username"] or "", "password": self._vault_dec(r["password"]),
                    "note": r["note"] or "", "updated_at": r["updated_at"] or "",
                } for r in rows]}
            finally:
                con.close()
        except Exception as e:
            return {"ok": False, "error": str(e)[:150], "items": []}

    def save_vault(self, payload):
        payload = payload or {}
        site = str(payload.get("site") or "").strip()[:120]
        url = str(payload.get("url") or "").strip()[:300]
        username = str(payload.get("username") or "").strip()[:160]
        password = str(payload.get("password") or "").strip()
        note = str(payload.get("note") or "").strip()[:500]
        for label, val in (("网站名称", site), ("网址", url), ("账号", username), ("密码", password), ("备注", note)):
            if not val:
                return {"ok": False, "error": "%s不能为空" % label}
        vid = payload.get("id")
        upd = time.strftime("%Y-%m-%d %H:%M:%S")
        vals = (site, url, username, self._vault_enc(password), note, upd)
        try:
            con = self._connect()
            try:
                if vid:
                    con.execute("UPDATE vault SET site=?,url=?,username=?,password=?,note=?,updated_at=? WHERE id=?",
                                vals + (int(vid),))
                else:
                    con.execute("INSERT INTO vault (site,url,username,password,note,updated_at) VALUES (?,?,?,?,?,?)", vals)
                new_id = int(vid) if vid else con.execute("SELECT last_insert_rowid()").fetchone()[0]
                con.commit()
            finally:
                con.close()
            return {"ok": True, "id": new_id}
        except Exception as e:
            return {"ok": False, "error": str(e)[:150]}

    def delete_vault(self, payload):
        payload = payload or {}
        vid = payload.get("id")
        if vid is None:
            return {"ok": False, "error": "缺少记录 id"}
        try:
            con = self._connect()
            try:
                con.execute("DELETE FROM vault WHERE id=?", (int(vid),))
                con.commit()
            finally:
                con.close()
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)[:150]}

    def _run_batch(self, provinces, city, county, categories, max_count):
        stopped = False
        errored = False
        single = len(provinces) == 1
        for prov in provinces:
            if self._cancel_event.is_set():
                stopped = True
                break
            started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            t0 = time.time()
            with self.lock:
                self.current_province = prov
                self.local_scanned = 0
                self.local_total = 0
                self.local_official_total = 0
                self.local_supplement_total = 0
                self.local_current = ""
                self._records = {}
                self.start_ts = t0
            log_cb = self._make_log_cb(prov, not single)
            prog_cb = self._make_progress_cb()
            rec_cb = self._make_record_cb(prov)
            task = self._make_task(
                prov, city if single else "", county if single else "", max_count,
                log_cb=log_cb, progress_cb=prog_cb,
                cancel_event=self._cancel_event, record_cb=rec_cb,
                categories=categories,
            )
            self._task = task
            res = {}
            err = ""
            try:
                ck_ex, ck_sc, ck_total, _ck_hits = task.checkpoint_status()
                if ck_ex:
                    with self.lock:
                        self.local_scanned = int(ck_sc or 0)
                        self.local_total = int(ck_total or 0)
                    self._log("检测到未完成断点，从已检 %d/%d 处继续…" % (int(ck_sc or 0), int(ck_total or 0)), "warn")
            except Exception:
                pass
            try:
                res = task.run() or {}
            except Exception as e:
                err = str(e)
                self._log("采集异常：%s" % err[:220], "err")
                self._log(traceback.format_exc()[-500:], "err")

            records = [self._trim_record(r, prov) for r in (task.scanned or [])]
            if not records and self._records:
                records = list(self._records.values())

            cancelled = bool(res.get("cancelled")) or self._cancel_event.is_set()
            elapsed = max(0.05, time.time() - t0)
            status_str = "失败" if err else ("已停止" if cancelled else "已完成")

            if not err and not cancelled and bool(self.settings.get("enable_enrich", False)):
                try:
                    self._enrich_records(records, prov)
                except Exception as e:
                    self._log("补全联系方式异常：%s" % str(e)[:160], "err")

            dedupe_on = bool(self.settings.get("enable_dedupe_priority", True))
            prepared = []
            if not err:
                try:
                    _mi, _mr = self._env_gate()
                    prepared = scoring.prepare_hits(records, categories, target_province=prov,
                                                    enable_dedupe=dedupe_on,
                                                    min_env_items=_mi, min_env_ratio=_mr)
                except Exception as e:
                    self._log("评分/去重异常：%s" % str(e)[:160], "err")
                    prepared = []
            failed_recs = [r for r in records if r.get("queryError")]

            cat_counts = {k: 0 for k in cat.CATEGORY_KEYS}
            for r in records:
                if r.get("queryError"):
                    continue
                cc = r.get("catCounts") or {}
                for k in cat.CATEGORY_KEYS:
                    if int(cc.get(k, 0) or 0) > 0:
                        cat_counts[k] += 1

            export = None
            partial_export = bool(err or cancelled)
            if prepared:
                # 容错：导出失败自动重试 1 次；异常/停止时也导出已命中结果（标“部分”），避免白采
                for attempt in range(2):
                    try:
                        fname = exporter76.build_filename(prov, categories)
                        if partial_export:
                            fname = fname.replace(".xlsx", "_部分.xlsx")
                        export_dir = self.settings.get("export_dir") or os.path.join(
                            self.settings["data_dir"], "exports")
                        os.makedirs(export_dir, exist_ok=True)
                        path, fname = unique_export_path(export_dir, fname)
                        exporter76.export_v76(path, prepared, prov, categories,
                                              meta={"province": prov, "categories": categories})
                        export = {"filename": fname, "path": path, "count": len(prepared),
                                  "partial": partial_export}
                        if attempt:
                            self._log("自动导出重试成功：%s" % fname)
                        break
                    except Exception as e:
                        self._log("自动导出%s失败：%s" % ("重试" if attempt else "", str(e)[:200]), "err")
                        if attempt == 0:
                            time.sleep(0.5)

            if export:
                self._log("已自动导出%s：%s（%d 条）" % (
                    "部分结果" if export.get("partial") else "", export["filename"], export["count"]))

            region = " ".join([x for x in (prov, (city if single else ""), (county if single else "")) if x])
            hist_row = {
                "started_at": started_at,
                "site": SITE_LABEL,
                "site_label": "全国认证认可信息公共服务平台",
                "region": region,
                "categories": categories,
                "categories_label": cat.categories_label(categories),
                "scanned": int(res.get("scanned") or len(records)),
                "hits": len(prepared),
                "failed": len(failed_recs),
                "status": status_str,
                "filename": export["filename"] if export else "",
                "path": export["path"] if export else "",
                "elapsed": round(elapsed, 1),
                "province": prov,
                "city": city if single else "",
                "county": county if single else "",
            }
            self._add_task(hist_row)

            with self.lock:
                self.acc_prepared_rows.extend(prepared)
                self.acc_failed_raw.extend(failed_recs)
                for k in cat.CATEGORY_KEYS:
                    self.acc_categories_counts[k] = self.acc_categories_counts.get(k, 0) + cat_counts[k]
                self.acc_scanned += int(res.get("scanned") or len(records))
                prov_total = int(self.local_total or 0)
                if not prov_total:
                    try:
                        prov_total = int((task.state or {}).get("total") or 0)
                    except Exception:
                        prov_total = 0
                self.acc_total += max(prov_total, len(records))
                self.acc_official_total += int(self.local_official_total or 0)
                self.acc_supplement_total += int(self.local_supplement_total or 0)
                self.acc_alias_total += int(self.local_alias_total or 0)
                self.acc_alias_in_province += int(self.local_alias_in_province or 0)
                self.acc_alias_out_of_province += int(self.local_alias_out_of_province or 0)
                self.acc_supplement_terms.extend(self.local_supplement_terms or [])
                self.acc_elapsed += elapsed
                if export:
                    self.exports.append(export)
                    self.export = export
                self._records = {}
                self.local_scanned = 0
                self.local_total = 0
                self.local_official_total = 0
                self.local_supplement_total = 0
                self.local_alias_total = 0
                self.local_alias_in_province = 0
                self.local_alias_out_of_province = 0
                self.local_supplement_terms = []
                self.local_current = ""
                if err:
                    self.error = err[:220]
                    self.phase = "error"
                    errored = True
                elif cancelled:
                    self.phase = "stopped"
                    stopped = True
                else:
                    # 单省任务直接完成；多省队列保持 running，由收尾统一置 done，
                    # 避免中间省份完成时前端提前弹出“全部完成”
                    if single:
                        self.phase = "done"

            self._log("【%s】采集结束：已检 %d 家，命中 %d 家，异常 %d 家%s。" % (
                prov, int(res.get("scanned") or len(records)), len(prepared), len(failed_recs),
                "（已停止，断点已保存）" if cancelled else ("（失败）" if err else ""),
            ), "warn" if (cancelled or err) else "info")
            if stopped or errored:
                break

        with self.lock:
            if self.phase == "running":
                self.phase = "done"
            if self.phase == "error" and not self.error:
                self.error = "采集任务异常"
        self._log("任务收尾：phase=%s" % self.phase)

    def stop(self):
        with self.lock:
            task = getattr(self, "_task", None)
            pool = getattr(task, "pool", None) if task is not None else None
            if pool is not None and hasattr(pool, "cancel_now"):
                pool.cancel_now()
            elif self._cancel_event is not None:
                self._cancel_event.set()
            if self.phase == "running":
                self._log("收到停止指令，正在中断在途请求并保存断点…", "warn")
            else:
                self._log("当前没有运行中的采集任务。", "warn")
        return {"ok": True}

    # ------------------------------------------------------------------ 状态
    def _live_data(self):
        with self.lock:
            recs = list(self._records.values())
            categories = list(self.categories)
            prov = self.current_province
            dedupe_on = bool(self.settings.get("enable_dedupe_priority", True))
        hits = []
        fails = []
        cat_counts = {k: 0 for k in cat.CATEGORY_KEYS}
        for r in recs:
            if r.get("queryError"):
                fails.append(self._api_row_from_failed(r))
                continue
            cc = r.get("catCounts") or {}
            for k in cat.CATEGORY_KEYS:
                if int(cc.get(k, 0) or 0) > 0:
                    cat_counts[k] = cat_counts.get(k, 0) + 1
            if not self._org_hit(cc, r.get("abilityTotal", 0), categories):
                continue
            hits.append(self._api_row_from_live(r, categories, prov, dedupe_on))
        return hits, fails, cat_counts

    def status(self, page=1, page_size=3, log_from=0):
        try:
            page = max(1, int(page))
        except Exception:
            page = 1
        try:
            page_size = max(1, min(50, int(page_size)))
        except Exception:
            page_size = 3
        try:
            log_from = max(0, int(log_from))
        except Exception:
            log_from = 0

        with self.lock:
            phase = self.phase
            running = phase == "running"
            logs_all = list(self.logs_list)
            acc_prepared = list(self.acc_prepared_rows)
            acc_failed_raw = list(self.acc_failed_raw)
            acc_cats = dict(self.acc_categories_counts)
            acc_scanned = int(self.acc_scanned)
            acc_total = int(self.acc_total)
            acc_elapsed = float(self.acc_elapsed)
            local_scanned = int(self.local_scanned)
            local_total = int(self.local_total)
            local_official_total = int(self.local_official_total or 0)
            local_supplement_total = int(self.local_supplement_total or 0)
            local_alias_total = int(self.local_alias_total or 0)
            local_alias_in_province = int(self.local_alias_in_province or 0)
            local_alias_out_of_province = int(self.local_alias_out_of_province or 0)
            local_supplement_terms = list(self.local_supplement_terms or [])
            acc_official_total = int(self.acc_official_total or 0)
            acc_supplement_total = int(self.acc_supplement_total or 0)
            acc_alias_total = int(self.acc_alias_total or 0)
            acc_alias_in_province = int(self.acc_alias_in_province or 0)
            acc_alias_out_of_province = int(self.acc_alias_out_of_province or 0)
            acc_supplement_terms = list(self.acc_supplement_terms or [])
            local_current = self.local_current if running else ""
            start_ts = float(self.start_ts or 0)
            export = dict(self.export) if self.export else None
            error = self.error

        if running:
            live_hits, live_fails, live_cats = self._live_data()
            acc_hit_rows = [self._api_row_from_prepared(r) for r in acc_prepared]
            acc_fail_rows = [self._api_row_from_failed(r) for r in acc_failed_raw]
            all_rows = acc_hit_rows + live_hits + acc_fail_rows + live_fails
            hit_count = len(acc_prepared) + len(live_hits)
            failed_count = len(acc_failed_raw) + len(live_fails)
            cats = {k: acc_cats.get(k, 0) + live_cats.get(k, 0) for k in cat.CATEGORY_KEYS}
            scanned_now = acc_scanned + local_scanned
            total_now = acc_total + local_total
            elapsed_now = acc_elapsed + max(0.0, time.time() - start_ts if start_ts else 0.0)
            failed_items = [
                {"entName": r.get("entName", ""), "certId": r.get("certId", ""),
                 "reason": _friendly_err(r.get("queryError"))}
                for r in acc_failed_raw
            ] + [
                {"entName": r.get("entName", ""), "certId": "", "reason": r.get("reason", "")}
                for r in live_fails
            ]
        else:
            acc_hit_rows = [self._api_row_from_prepared(r) for r in acc_prepared]
            acc_fail_rows = [self._api_row_from_failed(r) for r in acc_failed_raw]
            all_rows = acc_hit_rows + acc_fail_rows
            hit_count = len(acc_prepared)
            failed_count = len(acc_failed_raw)
            cats = acc_cats
            scanned_now = acc_scanned
            total_now = acc_total
            elapsed_now = acc_elapsed
            failed_items = [
                {"entName": r.get("entName", ""), "certId": r.get("certId", ""),
                 "reason": _friendly_err(r.get("queryError"))}
                for r in acc_failed_raw
            ]

        if phase == "done":
            percent = 100
        elif total_now > 0:
            percent = int(round(min(100.0, scanned_now * 100.0 / total_now)))
        else:
            percent = 0
        rate = round(scanned_now / elapsed_now, 2) if elapsed_now > 0.2 and scanned_now > 0 else 0
        eta_seconds = 0
        if running and rate > 0 and total_now > scanned_now:
            eta_seconds = int(max(0.0, (total_now - scanned_now) / rate))

        total_rows = len(all_rows)
        pages = max(1, (total_rows + page_size - 1) // page_size)
        page = min(page, pages)
        start = (page - 1) * page_size
        rows_slice = all_rows[start:start + page_size]

        # 增量日志：按日志序号 seq 过滤（与内存截断无关，长时间运行日志流不会中断）
        if log_from > 0:
            logs = [e for e in logs_all if int(e.get("seq", 0) or 0) > log_from]
        else:
            logs = logs_all
        last_seq = int(logs_all[-1].get("seq", 0)) if logs_all else self._log_seq
        failed_cap = failed_items[:100]
        retry_items = [
            {"entName": x.get("entName", ""), "reason": x.get("reason", ""), "attempt": 1}
            for x in failed_cap
        ]
        return {
            "running": running,
            "phase": phase,
            "scanned": scanned_now,
            "total": total_now,
            "official_total": (acc_official_total + (local_official_total if running else 0)),
            "supplement_total": (acc_supplement_total + (local_supplement_total if running else 0)),
            "alias_total": (acc_alias_total + (local_alias_total if running else 0)),
            "alias_in_province": (acc_alias_in_province + (local_alias_in_province if running else 0)),
            "alias_out_of_province": (acc_alias_out_of_province + (local_alias_out_of_province if running else 0)),
            "supplement_terms": (acc_supplement_terms + (local_supplement_terms if running else [])),
            "hits": hit_count,
            "failed": failed_count,
            "rate": rate,
            "elapsed": round(elapsed_now, 1),
            "eta_seconds": eta_seconds,
            "percent": percent,
            "current": local_current or "",
            "categories_counts": {k: int(cats.get(k, 0) or 0) for k in cat.CATEGORY_KEYS},
            "failed_items": failed_cap,
            "retry_items": retry_items,
            "logs": logs,
            "log_seq": last_seq,
            "rows": rows_slice,
            "hits_total": hit_count,
            "page": page,
            "pages": pages,
            "export": export,
            "error": error if phase == "error" else None,
        }

    # ------------------------------------------------------------------ 失败重跑
    def retry_failed(self, payload=None):
        with self.lock:
            if self.phase == "running":
                return {"ok": False, "error": "请先停止当前采集任务。"}
            if self._retry_running:
                return {"ok": False, "error": "已有失败机构重跑正在进行。"}
            recs = [dict(r) for r in self.acc_failed_raw]
            if not recs:
                return {"ok": False, "error": "当前没有需要重跑的异常机构。"}
            categories = list(self.categories)
            dedupe_on = bool(self.settings.get("enable_dedupe_priority", True))
            prov = self.current_province or (recs[0].get("province") or self.settings.get("province") or "山东省")
            self._retry_running = True

        self._log("开始手动重跑 %d 家异常机构…" % len(recs), "warn")
        spec = {
            "province": prov, "city": self.city, "county": self.county,
            "keywords": [], "filtering": False, "only_valid": False,
            "site_id": SITE_ID, "exclude": [], "and_keywords": [], "not_keywords": [],
        }
        recovered = []
        still = []
        try:
            recovered, still = retry_failed_records(recs, spec, log_cb=self._log, hit_cb=None)
        except Exception as e:
            self._log("异常机构重跑失败：%s" % str(e)[:160], "err")
            still = recs
        finally:
            with self.lock:
                self._retry_running = False

        still_ids = {str(r.get("certId") or "") for r in still}
        recovered_ids = {str(r.get("certId") or "") for r in recovered}
        # 未在结果中出现的按原样保留
        remaining = []
        seen = set()
        for r in recs:
            cid = str(r.get("certId") or "")
            if cid in still_ids or cid not in recovered_ids:
                if cid not in seen:
                    seen.add(cid)
                    remaining.append(r)
        recovered_norm = []
        for r in recovered:
            item = self._trim_record(r, prov)
            recovered_norm.append(item)

        with self.lock:
            self.acc_failed_raw = remaining
            if recovered_norm:
                try:
                    _mi, _mr = self._env_gate()
                    prepared = scoring.prepare_hits(recovered_norm, categories,
                                                    target_province=prov, enable_dedupe=dedupe_on,
                                                    min_env_items=_mi, min_env_ratio=_mr)
                except Exception:
                    prepared = []
                self.acc_prepared_rows.extend(prepared)
                for r in recovered_norm:
                    cc = r.get("catCounts") or {}
                    for k in cat.CATEGORY_KEYS:
                        if int(cc.get(k, 0) or 0) > 0:
                            self.acc_categories_counts[k] = self.acc_categories_counts.get(k, 0) + 1
            # 有恢复则重新导出当前累计（单省场景）
            if recovered_norm and self._single_mode and self.acc_prepared_rows:
                try:
                    fname = exporter76.build_filename(prov, categories)
                    export_dir = self.settings.get("export_dir") or os.path.join(
                        self.settings["data_dir"], "exports")
                    os.makedirs(export_dir, exist_ok=True)
                    path, fname = unique_export_path(export_dir, fname)
                    exporter76.export_v76(path, list(self.acc_prepared_rows), prov, categories,
                                          meta={"province": prov, "categories": categories})
                    export = {"filename": fname, "path": path, "count": len(self.acc_prepared_rows)}
                    self.exports.append(export)
                    self.export = export
                    self._log("重跑恢复后重新导出：%s（%d 条）" % (fname, len(self.acc_prepared_rows)))
                except Exception as e:
                    self._log("重跑后导出失败：%s" % str(e)[:160], "err")
        self._log("异常机构重跑完成：恢复 %d 家，仍失败 %d 家。" % (len(recovered), len(remaining)), "warn")
        return {"ok": True, "recovered": len(recovered), "still_failed": len(remaining)}

    # ------------------------------------------------------------------ 试采 / 探测
    def preview_start(self, payload):
        payload = payload or {}
        with self.lock:
            if self.phase == "running":
                return {"ok": False, "error": "任务运行中，不能执行试采。"}
        prov = str(payload.get("province") or self.settings.get("province") or "山东省").strip()
        if prov not in regions.PROVINCE_CITIES:
            return {"ok": False, "error": "请选择有效的省份。"}
        categories = ["env"]
        city = self._clean_region(payload.get("city", "全部"))
        county = self._clean_region(payload.get("county", "全部"))
        target_hits = PREVIEW_TARGET_HITS
        with self._pv_lock:
            if self._pv_state.get("running"):
                return {"ok": True, "started": True, "already": True}
            self._pv_cancel = threading.Event()
            self._pv_timeout = threading.Event()
            self._pv_stop_by_user = False
            self._pv_t0 = time.time()
            self._pv_state = {
                "running": True, "done": False, "cancelled": False, "error": None,
                "scanned": 0, "target_hits": target_hits, "hits": 0, "failed": 0,
                "elapsed": 0.0, "deadline": PREVIEW_DEADLINE, "partial": False,
                "reason": "", "by_category": {k: 0 for k in cat.CATEGORY_KEYS},
                "rows": [], "failed_items": [], "advice": "",
                "province": prov, "categories": list(categories),
            }

            def _on_timeout():
                try:
                    self._pv_timeout.set()
                    self._pv_cancel.set()
                except Exception:
                    pass

            self._pv_timer = threading.Timer(PREVIEW_DEADLINE, _on_timeout)
            self._pv_timer.daemon = True
            self._pv_timer.start()
            params = {"province": prov, "city": city, "county": county,
                      "categories": list(categories), "target_hits": target_hits,
                      "cancel": self._pv_cancel, "timeout": self._pv_timeout}
            self._pv_thread = threading.Thread(target=self._preview_worker, args=(params,),
                                               name="v76-preview", daemon=True)
            self._pv_thread.start()
        return {"ok": True, "started": True, "target_hits": target_hits,
                "deadline": PREVIEW_DEADLINE}

    def preview_status(self):
        with self._pv_lock:
            snap = dict(self._pv_state)
            snap["rows"] = list(self._pv_state.get("rows") or [])
            snap["failed_items"] = list(self._pv_state.get("failed_items") or [])
            snap["by_category"] = dict(self._pv_state.get("by_category") or {})
            if snap.get("running"):
                snap["elapsed"] = min(round(time.time() - self._pv_t0, 1),
                                      float(snap.get("deadline") or PREVIEW_DEADLINE))
                snap["remaining"] = max(0.0, round(
                    float(snap.get("deadline") or PREVIEW_DEADLINE) - snap["elapsed"], 1))
        snap["ok"] = True
        return snap

    def preview_stop(self):
        with self._pv_lock:
            ev = self._pv_cancel
            running = bool(self._pv_state.get("running"))
            if running:
                self._pv_stop_by_user = True
        if ev is not None and running:
            ev.set()
        return {"ok": True, "stopping": bool(ev is not None and running)}

    def preview(self, payload):
        """兼容旧同步接口：启动试采并等待结束（命中 10 家即停 / 超时返回部分结果）。"""
        r = self.preview_start(payload)
        if not r.get("ok"):
            return r
        deadline = time.time() + PREVIEW_DEADLINE + 3.0
        while time.time() < deadline:
            st = self.preview_status()
            if not st.get("running"):
                return st
            time.sleep(0.25)
        self.preview_stop()
        time.sleep(0.2)
        st = self.preview_status()
        st["partial"] = True
        return st

    def _preview_update(self, prov, categories, results, target_hits, elapsed,
                        final=False, reason=""):
        dedupe_on = bool(self.settings.get("enable_dedupe_priority", True))
        hit_recs = []
        failed_items = []
        for r in results:
            if r.get("queryError"):
                failed_items.append({
                    "entName": str(r.get("entName") or "—"),
                    "certNo": str(r.get("cerCode") or ""),
                    "reason": _friendly_err(r.get("queryError")),
                })
                continue
            cc = r.get("catCounts") or {}
            if self._org_hit(cc, r.get("abilityTotal", 0), categories):
                hit_recs.append(r)
        by_cat = {}
        for k in cat.CATEGORY_KEYS:
            by_cat[k] = sum(1 for r in results
                            if not r.get("queryError")
                            and int((r.get("catCounts") or {}).get(k, 0) or 0) > 0)
        scored = []
        for r in hit_recs:
            rr = dict(r)
            rr["province"] = prov
            rr["scope"] = cat.scope_text(r.get("catItems"), categories)
            sc_val = scoring.score_record(rr, prov) if dedupe_on else 0
            env_n = int((r.get("catCounts") or {}).get("env", 0) or 0)
            scored.append((sc_val, env_n, r, rr["scope"]))
        scored.sort(key=lambda x: (-x[0], -x[1], str(x[2].get("entName") or "")))
        rows = []
        for sc_val, env_n, r, scope in scored[:max(target_hits, 1)]:
            phones = scoring.split_phones(r.get("contactTel") or "")
            pri = scoring.priority_of(sc_val) if dedupe_on else ""
            rows.append({
                "entName": str(r.get("entName") or ""),
                "certNo": str(r.get("cerCode") or ""),
                "certValid": exporter76.format_date(r.get("valTo")),
                "province": prov,
                "city": str(r.get("city") or ""),
                "scope": scope,
                "contactName": str(r.get("contactName") or ""),
                "contact": " / ".join(phones),
                "tel2": "",
                "priority": pri,
                "result": "ok",
                "reason": "",
            })
        partial = reason in ("timeout", "stopped")
        advice = ""
        if reason == "timeout":
            advice = ("站点限流（HTTP 521）导致试采超时：已抽 %d 家、命中 %d 家；"
                      "可稍后重试或直接开始采集。" % (len(results), len(hit_recs)))
        elif reason == "stopped":
            advice = "试采已手动停止：已抽 %d 家、命中 %d 家。" % (len(results), len(hit_recs))
        elif reason == "exhausted":
            advice = "候选已抽完：共抽 %d 家、命中 %d 家（目标 %d 家）。" % (
                len(results), len(hit_recs), target_hits)
        with self._pv_lock:
            self._pv_state.update({
                "scanned": len(results), "hits": len(hit_recs), "failed": len(failed_items),
                "elapsed": round(elapsed, 1), "partial": partial,
                "reason": (reason if final else ""),
                "by_category": by_cat, "rows": rows, "failed_items": failed_items,
                "advice": advice, "running": (not final), "done": bool(final),
                "cancelled": (reason == "stopped"),
            })

    def _preview_worker(self, params):
        prov = params["province"]; city = params["city"]; county = params["county"]
        categories = params["categories"]; target_hits = params["target_hits"]
        cancel = params["cancel"]; timeout_ev = params["timeout"]
        task = None
        pool = None
        ex = None
        results = []
        hit_count = 0
        try:
            task = self._make_task(prov, city, county, max_count=0, cancel_event=cancel,
                                   log_cb=lambda s: None, record_cb=None,
                                   categories=categories)
            task.ckpt_dir = os.path.join(tempfile.gettempdir(),
                                         "kendu_v76_preview_" + uuid.uuid4().hex[:10])
            os.makedirs(task.ckpt_dir, exist_ok=True)
            # 等会话预热完成；期间可被停止/超时信号立即打断
            wait_until = time.time() + 15.0
            while (not self._pv_cm_ready.is_set()) and (not cancel.is_set()) \
                    and time.time() < wait_until:
                time.sleep(0.2)
            if cancel.is_set():
                raise CollectCancelled()
            shared_cm, shared = self._get_preview_cm()
            if not shared:
                try:
                    with self._pv_cm_lock:
                        if self._pv_cm is None:
                            self._pv_cm = shared_cm
                except Exception:
                    pass
            pool = HttpPool(lambda s: None, cancel, timeout=(4, 8), cm=shared_cm,
                            max_attempts=3, cooldown_base=1.5)
            task.pool = pool
            task._state_path = os.path.join(task.ckpt_dir, "state.json")
            task._scanned_path = os.path.join(task.ckpt_dir, "scanned.jsonl")
            task._results_path = os.path.join(task.ckpt_dir, "results.jsonl")
            # 试采快速抽样：省名 + 地市名（不读全国目录，避免超时）
            pv_terms = [prov] + [c for c in regions.PROVINCE_CITIES.get(prov, [])
                                if c != prov]
            task._fetch_list(terms=pv_terms, label="试采快速检索")
            total_orgs = len(task.candidates)
            with self._pv_lock:
                self._pv_state["total_orgs"] = total_orgs
            candidates = task.candidates[:PREVIEW_MAX_SCAN]
            if candidates:
                ex = ThreadPoolExecutor(max_workers=8, thread_name_prefix="v76-preview")
                it = iter(candidates)
                inflight = {}

                def _fill():
                    while len(inflight) < 8 and not cancel.is_set():
                        row = next(it, None)
                        if row is None:
                            break
                        f = ex.submit(task._process_one, row)
                        inflight[f] = row

                _fill()
                while inflight and not cancel.is_set():
                    done, _ = wait(list(inflight.keys()), timeout=0.4,
                                   return_when=FIRST_COMPLETED)
                    for f in done:
                        row = inflight.pop(f, None)
                        try:
                            rec = f.result()
                        except Exception as e:
                            if type(e).__name__ == "CollectCancelled":
                                rec = None
                            else:
                                rec = {"queryError": str(e)[:200],
                                       "entName": str((row or {}).get("entName") or ""),
                                       "cerCode": str((row or {}).get("cerCode") or ""),
                                       "catCounts": {}, "catItems": {}, "abilityTotal": 0}
                        if rec is not None:
                            results.append(rec)
                            if not rec.get("queryError"):
                                cc = rec.get("catCounts") or {}
                                if self._org_hit(cc, rec.get("abilityTotal", 0), categories):
                                    hit_count += 1
                            self._preview_update(prov, categories, results, target_hits,
                                                 time.time() - self._pv_t0, final=False)
                            if hit_count >= target_hits:
                                cancel.set()
                                break
                    if hit_count >= target_hits:
                        break
                    _fill()
                if ex is not None:
                    ex.shutdown(wait=False, cancel_futures=True)
                    ex = None
            if hit_count >= target_hits:
                reason = "target"
            elif timeout_ev.is_set():
                reason = "timeout"
            elif cancel.is_set():
                reason = "stopped" if getattr(self, "_pv_stop_by_user", False) else "timeout"
            else:
                reason = "exhausted"
            self._preview_update(prov, categories, results, target_hits,
                                 time.time() - self._pv_t0, final=True, reason=reason)
        except Exception as e:
            if type(e).__name__ == "CollectCancelled":
                self._preview_update(prov, categories, results, target_hits,
                                     time.time() - self._pv_t0, final=True,
                                     reason=("stopped" if getattr(self, "_pv_stop_by_user", False)
                                             else "timeout"))
            else:
                self._log("试采异常：%s" % str(e)[:160], "err")
                with self._pv_lock:
                    self._pv_state.update({"running": False, "done": True,
                                           "error": str(e)[:200],
                                           "elapsed": round(time.time() - self._pv_t0, 1)})
        finally:
            try:
                if getattr(self, "_pv_timer", None) is not None:
                    self._pv_timer.cancel()
            except Exception:
                pass
            try:
                if ex is not None:
                    ex.shutdown(wait=False, cancel_futures=True)
            except Exception:
                pass
            try:
                if pool is not None:
                    pool.close()
            except Exception:
                pass
            try:
                if task is not None:
                    shutil.rmtree(task.ckpt_dir, ignore_errors=True)
            except Exception:
                pass
            with self._pv_lock:
                if self._pv_state.get("running"):
                    self._pv_state.update({"running": False, "done": True})

    def probe(self):
        with self.lock:
            if self.phase == "running":
                return {"ok": False, "ok_conn": False, "message": "任务运行中，暂不执行连通性检测。"}
        cancel = threading.Event()
        pool = None
        t0 = time.time()
        try:
            pool = HttpPool(lambda s: None, cancel, timeout=(4, 8))
            prov = self.settings.get("province") or "山东省"
            if prov not in regions.PROVINCE_CITIES:
                prov = "山东省"
            task = self._make_task(prov, "", "", max_count=0, cancel_event=cancel)
            j = pool.request("POST", Q_ORG, data=task._list_query(1))
            total = int(j.get("total") or 0)
            elapsed = time.time() - t0
            msg = "检测通过：会话正常，%s 共 %d 家机构（耗时 %.1fs）" % (prov, total, elapsed)
            return {"ok": True, "ok_conn": True, "message": msg, "total": total,
                    "elapsed": round(elapsed, 1)}
        except Exception as e:
            return {"ok": False, "ok_conn": False,
                    "message": "检测失败：%s" % str(e)[:160]}
        finally:
            if pool is not None:
                try:
                    pool.close()
                except Exception:
                    pass

    # ------------------------------------------------------------------ 历史
    def history(self):
        items = []
        def _int(v):
            try:
                return max(0, int(float(v or 0)))
            except Exception:
                return 0
        for r in self._list_tasks():
            try:
                items.append({
                    "id": r.get("id"),
                    "started_at": r.get("started_at") or "",
                    "site": SITE_LABEL,
                    "region": r.get("region") or "",
                    "categories_label": r.get("categories_label") or "",
                    "scanned": _int(r.get("scanned")),
                    "hits": _int(r.get("hits")),
                    "failed": _int(r.get("failed")),
                    "status": r.get("status") or "",
                    "filename": r.get("filename") or "",
                    "path": r.get("path") or "",
                })
            except Exception:
                continue
        return {"ok": True, "items": items}

    def history_delete(self, payload):
        payload = payload or {}
        tid = payload.get("id")
        if tid is None:
            return {"ok": False, "error": "缺少记录 id"}
        try:
            con = self._connect()
            try:
                con.execute("DELETE FROM tasks WHERE id = ?", (int(tid),))
                con.commit()
            finally:
                con.close()
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)[:160]}

    def history_clear(self):
        try:
            con = self._connect()
            try:
                con.execute("DELETE FROM tasks")
                con.commit()
            finally:
                con.close()
            self._log("任务历史已清空（导出文件保留）", "warn")
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)[:160]}

    def rerun_history(self, payload):
        payload = payload or {}
        tid = payload.get("id")
        if tid is None:
            return {"ok": False, "error": "缺少任务记录 id"}
        row = self._get_task(tid)
        if not row:
            return {"ok": False, "error": "未找到该历史记录（可能已超过 30 天被清理）"}
        try:
            categories = json.loads(row.get("categories") or "[]")
        except Exception:
            categories = []
        if not categories:
            categories = list(cat.DEFAULT_CATEGORIES)
        prov = row.get("province") or ""
        if not prov:
            region = str(row.get("region") or "")
            for p in regions.PROVINCE_CITIES:
                if region.startswith(p):
                    prov = p
                    break
        if prov not in regions.PROVINCE_CITIES:
            prov = self.settings.get("province") or "山东省"
        req = {
            "province": prov,
            "city": row.get("city") or "全部",
            "county": row.get("county") or "全部",
            "categories": categories,
            "max_count": self.settings.get("max_count", 0),
            "resume": "fresh",
        }
        return self.start(req)

    # ------------------------------------------------------------------ 打开路径 / 选目录
    def open_path(self, payload):
        payload = payload or {}
        kind = payload.get("kind") or "export_dir"
        try:
            if kind == "export_dir":
                target = self.settings.get("export_dir") or os.path.join(self.settings["data_dir"], "exports")
                os.makedirs(target, exist_ok=True)
                os.startfile(target)
                return {"ok": True}
            if kind == "data_dir":
                target = self.settings["data_dir"]
                os.makedirs(target, exist_ok=True)
                os.startfile(target)
                return {"ok": True}
            path = str(payload.get("path") or "").strip()
            if not path:
                return {"ok": False, "error": "路径为空"}
            path = os.path.abspath(path)
            roots = [
                os.path.abspath(self.settings.get("export_dir") or ""),
                os.path.abspath(self.settings.get("data_dir") or ""),
            ]
            allowed = False
            for root in roots:
                if not root:
                    continue
                try:
                    if os.path.commonpath([root, path]) == root:
                        allowed = True
                        break
                except Exception:
                    pass
            if not allowed:
                return {"ok": False, "error": "路径不在允许的导出/数据目录范围内"}
            if not os.path.exists(path):
                return {"ok": False, "error": "文件不存在"}
            os.startfile(path)
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def pick_dir(self):
        cur = self.settings.get("data_dir") or ""
        try:
            import tkinter as tk
            from tkinter import filedialog
            root = tk.Tk()
            root.withdraw()
            try:
                root.attributes("-topmost", True)
            except Exception:
                pass
            d = filedialog.askdirectory(initialdir=cur or os.path.expanduser("~"), title="选择数据目录")
            root.destroy()
            if d:
                return {"ok": True, "path": os.path.abspath(d)}
            return {"ok": False, "path": cur, "error": "已取消"}
        except Exception as e:
            return {"ok": False, "path": cur, "error": str(e)}

    # ------------------------------------------------------------------ 诊断包
    def diagnostics(self):
        try:
            out_dir = self.settings.get("export_dir") or os.path.join(self.settings["data_dir"], "exports")
            os.makedirs(out_dir, exist_ok=True)
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            out, _ = unique_export_path(out_dir, "diag_v76_%s.zip" % ts)
            settings_pub = dict(self.settings)
            # 去掉可能敏感的 URL / 任何不确定项
            settings_pub.pop("update_url", None)
            fail_reasons = {}
            for r in self.acc_failed_raw:
                reason = str(r.get("queryError") or "")[:120]
                fail_reasons[reason] = fail_reasons.get(reason, 0) + 1
            tasks = self._list_tasks()
            with self.lock:
                state = {
                    "phase": self.phase,
                    "scanned": self.acc_scanned + self.local_scanned,
                    "total": self.acc_total + self.local_total,
                    "hits": len(self.acc_prepared_rows),
                    "failed": len(self.acc_failed_raw),
                }
                logs_lines = self._recent_log_lines(300)
            diag = {
                "app_name": APP_NAME,
                "version": VERSION,
                "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "python": sys.version.split()[0],
                "platform": sys.platform,
                "app_path": _program_dir(),
                "data_dir": self.settings.get("data_dir"),
                "export_dir": self.settings.get("export_dir"),
                "settings": settings_pub,
                "state": state,
                "failed_summary": {
                    "count": len(self.acc_failed_raw),
                    "reasons": [{"reason": k, "count": v} for k, v in
                                sorted(fail_reasons.items(), key=lambda kv: -kv[1])[:10]],
                },
                "tasks_db": {
                    "count_30d": len(tasks),
                    "latest": [{"started_at": t.get("started_at"), "region": t.get("region"),
                                "status": t.get("status"), "scanned": t.get("scanned"),
                                "hits": t.get("hits"), "failed": t.get("failed")}
                               for t in tasks[:5]],
                },
                "monitor": self.monitor_status(),
            }
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("diag.json", json.dumps(diag, ensure_ascii=False, indent=2))
                zf.writestr("logs.txt", "\n".join(logs_lines))
                zf.writestr("README.txt", "%s %s 诊断包\n不含 Cookie / 企业明细 / 手机号。\n" % (APP_NAME, VERSION))
            return {"ok": True, "path": out}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # ------------------------------------------------------------------ 手动重新导出
    def export_retry(self):
        """用最近一次任务的命中结果重新导出 Excel（导出失败/文件被占用时补救）。"""
        with self.lock:
            rows = list(self.acc_prepared_rows)
            categories = list(self.categories or cat.DEFAULT_CATEGORIES)
            prov = self.current_province or (self.settings.get("province") or "山东省")
        if not rows:
            return {"ok": False, "error": "当前没有可导出的命中结果，请先完成一次采集。"}
        try:
            fname = exporter76.build_filename(prov, categories)
            export_dir = self.settings.get("export_dir") or os.path.join(
                self.settings["data_dir"], "exports")
            os.makedirs(export_dir, exist_ok=True)
            path, fname = unique_export_path(export_dir, fname)
            exporter76.export_v76(path, rows, prov, categories,
                                  meta={"province": prov, "categories": categories})
            export = {"filename": fname, "path": path, "count": len(rows)}
            with self.lock:
                self.exports.append(export)
                self.export = export
            self._log("手动重新导出成功：%s（%d 条）" % (fname, len(rows)))
            return {"ok": True, "export": export}
        except Exception as e:
            self._log("手动重新导出失败：%s" % str(e)[:200], "err")
            return {"ok": False, "error": str(e)[:200]}

    # ------------------------------------------------------------------ 检查 / 下载 / 应用更新
    @staticmethod
    def _sha256_file(path):
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()

    def _update_base(self):
        return str(self.settings.get("update_url") or "").strip().rstrip("/")

    def _lan_base(self):
        return str(self.settings.get("lan_update_url") or "").strip().rstrip("/\\")

    @staticmethod
    def _is_local_dir(path):
        return bool(path) and (path.startswith("\\\\") or path.startswith("//") or
                               (len(path) > 1 and path[1] == ":"))

    def _fetch_bytes(self, url, timeout=(5, 30)):
        """读取 HTTP/HTTPS 或局域网 UNC 文件内容。"""
        if self._is_local_dir(url):
            with open(url, "rb") as f:
                return f.read()
        r = requests.get(url, timeout=timeout, headers={"Cache-Control": "no-cache"})
        r.raise_for_status()
        return r.content

    def _stream_to(self, url, dst):
        """下载 HTTP/HTTPS 或复制局域网 UNC 文件到目标路径。"""
        if self._is_local_dir(url):
            shutil.copyfile(url, dst)
            return
        with requests.get(url, stream=True, timeout=(5, 60)) as r:
            r.raise_for_status()
            with open(dst, "wb") as f:
                for chunk in r.iter_content(256 * 1024):
                    if chunk:
                        f.write(chunk)

    def _version_manifest(self, base):
        """多线更新清单：Gitee 主源 → GitHub/jsDelivr/API → 局域网备用源。"""
        ts = int(time.time())
        urls = []
        if base:
            if self._is_local_dir(base):
                urls.append(os.path.join(base, "version.json"))
            else:
                urls.append(base + "/version.json?t=%d" % ts)
        gitee = "https://gitee.com/kenduzhushou/kenduzhushou/raw/main"
        github = GITHUB_UPDATE_URL
        if base and "gitee.com" in base:
            urls += [github + "/version.json?t=%d" % ts,
                     "https://cdn.jsdelivr.net/gh/77EvenChan/kdzs@main/version.json?t=%d" % ts,
                     "https://api.github.com/repos/77EvenChan/kdzs/contents/version.json?t=%d" % ts]
        else:
            urls += [gitee + "/version.json?t=%d" % ts,
                     "https://cdn.jsdelivr.net/gh/77EvenChan/kdzs@main/version.json?t=%d" % ts,
                     "https://api.github.com/repos/77EvenChan/kdzs/contents/version.json?t=%d" % ts]
        lan = self._lan_base()
        if lan:
            urls.append(os.path.join(lan, "version.json") if self._is_local_dir(lan)
                        else lan + "/version.json?t=%d" % ts)
        last = ""
        for u in dict.fromkeys(urls):
            try:
                raw = self._fetch_bytes(u, timeout=(3, 8))
                data = json.loads(raw.decode("utf-8")) if raw else {}
                if "api.github.com" in u and isinstance(data, dict) and data.get("content"):
                    data = json.loads(base64.b64decode(data["content"]).decode("utf-8"))
                if isinstance(data, dict) and data.get("version"):
                    return data, ""
                last = "清单格式异常"
            except Exception as e:
                last = str(e)[:120]
        return None, last

    def check_update(self):
        base = self._update_base()
        if not base and not self._lan_base():
            return {"ok": True, "has_update": False, "configured": False,
                    "message": "未配置更新源，请在「设置 → 更新源」填写 Gitee 或局域网地址"}
        try:
            data, err = self._version_manifest(base)
            if data is None:
                return {"ok": False, "has_update": False, "configured": True,
                        "error": err, "message": "检查更新失败：%s" % str(err)[:80]}
            remote = str(data.get("version") or "").strip()
            u = str(data.get("url") or "").strip()
            if u and not u.lower().startswith(("http://", "https://")) and not self._is_local_dir(u):
                u = base + "/" + u.lstrip("/")
            info = {
                "ok": True, "configured": True, "version": remote,
                "notes": str(data.get("notes") or "")[:300],
                "url": u, "sha256": str(data.get("sha256") or "").strip().lower(),
                "size": int(data.get("size") or 0),
                "filename": str(data.get("filename") or os.path.basename(u) or "kdzs.exe"),
                "chunks": data.get("chunks") if isinstance(data.get("chunks"), list) else [],
                "force": bool(data.get("force")),
                "source": base,
            }
            if remote and _ver_tuple(remote) > _ver_tuple(VERSION):
                info["has_update"] = True
                info["message"] = "发现新版本 %s" % remote + (("：" + info["notes"][:80]) if info["notes"] else "")
            else:
                info["has_update"] = False
                info["message"] = "当前已是最新版本 %s" % VERSION
            return info
        except Exception as e:
            return {"ok": False, "has_update": False, "configured": True,
                    "error": str(e)[:160], "message": "检查更新失败：%s" % str(e)[:80]}

    def download_update(self, payload=None):
        """多线下载更新 exe：Gitee 分片 → 主源直连 → GitHub/LAN，逐项校验 SHA256。"""
        payload = payload or {}
        info = self.check_update()
        if not info.get("has_update"):
            return {"ok": False, "error": info.get("message") or "没有可用更新"}
        u = payload.get("url") or info.get("url") or ""
        expect = str(payload.get("sha256") or info.get("sha256") or "").strip().lower()
        name = os.path.basename(u.split("?")[0]) or "kdzs.exe"
        if not name.lower().endswith(".exe") or ".." in name:
            name = "kdzs.exe"
        out_dir = os.path.join(tempfile.gettempdir(), "kendu_updates")
        os.makedirs(out_dir, exist_ok=True)
        dst = os.path.join(out_dir, name)
        tmp = dst + ".part"
        cands = []
        chunks = info.get("chunks") or []
        if chunks and all(isinstance(x, str) and x.lower().startswith("https://") for x in chunks):
            cands.append(("chunks", chunks))
        if u and (u.lower().startswith(("http://", "https://")) or self._is_local_dir(u)):
            cands.append(("single", u))
        lan = self._lan_base()
        if lan:
            cands.append(("single", os.path.join(lan, name) if self._is_local_dir(lan)
                          else lan + "/" + name))
        for alt in (GITHUB_UPDATE_URL + "/release/kdzs.exe",
                    "https://github.com/77EvenChan/kdzs/raw/main/release/kdzs.exe"):
            if alt not in [c[1] for c in cands if c[0] == "single"]:
                cands.append(("single", alt))
        last_err = ""
        for kind, target in cands:
            try:
                if os.path.isfile(tmp):
                    os.remove(tmp)
                if kind == "chunks":
                    with open(tmp, "wb") as out:
                        for cu in chunks:
                            out.write(self._fetch_bytes(cu, timeout=(5, 45)))
                else:
                    self._stream_to(target, tmp)
                if expect and self._sha256_file(tmp) != expect:
                    last_err = "SHA256 不匹配"
                    continue
                os.replace(tmp, dst)
                self._log("更新包下载完成：%s（%d 字节，来源 %s）" % (
                    name, os.path.getsize(dst), "Gitee 分片" if kind == "chunks" else target[:80]))
                return {"ok": True, "path": dst, "version": info.get("version"),
                        "notes": info.get("notes", ""), "size": os.path.getsize(dst)}
            except Exception as e:
                last_err = str(e)[:120]
                try:
                    if os.path.isfile(tmp):
                        os.remove(tmp)
                except Exception:
                    pass
        return {"ok": False, "error": "下载更新包失败：%s" % last_err}

    def apply_update(self, payload=None):
        """单 exe 自更新：等待主进程退出 → 直接覆盖当前 exe → 重启，无需安装程序。"""
        payload = payload or {}
        path = str(payload.get("path") or "").strip()
        out_dir = os.path.join(tempfile.gettempdir(), "kendu_updates")
        try:
            full = os.path.abspath(path)
            if os.path.dirname(full).lower() != os.path.abspath(out_dir).lower():
                return {"ok": False, "error": "更新文件不在允许的临时目录"}
            if not full.lower().endswith(".exe") or not os.path.isfile(full):
                return {"ok": False, "error": "更新文件不存在或格式无效"}
            current = os.path.abspath(sys.executable if getattr(sys, "frozen", False) else sys.argv[0])
            if not current.lower().endswith(".exe"):
                return {"ok": False, "error": "当前不是独立 exe 运行，无法自动替换"}
            q = lambda s: str(s).replace("'", "''")
            log_path = os.path.join(out_dir, "updater.log")
            ps = (
                "$ErrorActionPreference='Stop'\r\n$log='%s'\r\n"
                "function W($m){Add-Content -LiteralPath $log -Value ((Get-Date).ToString('HH:mm:ss')+' '+$m)}\r\n"
                "W 'updater start'\r\n$p=%d\r\n$src='%s'\r\n$dst='%s'\r\n"
                "for($i=0;$i -lt 120;$i++){try{$h=[System.Diagnostics.Process]::GetProcessById($p);"
                "$h.WaitForExit(250)|Out-Null;if($h.HasExited){break}}catch{break}}\r\n"
                "W 'old process exited'\r\n"
                "$oldTemp=$env:TEMP\r\n"
                "$appName=-join([char]0x80AF,[char]0x5EA6,[char]0x52A9,[char]0x624B)\r\n"
                "$rt=Join-Path $env:LOCALAPPDATA (Join-Path $appName '_runtime')\r\n"
                "try{New-Item -ItemType Directory -Force -Path $rt | Out-Null;"
                "Get-ChildItem -LiteralPath $oldTemp -Directory -Filter '_MEI*' -ErrorAction SilentlyContinue |"
                "Where-Object {$_.LastWriteTime -lt (Get-Date).AddDays(-1)} |"
                "Remove-Item -Recurse -Force -ErrorAction SilentlyContinue}catch{W ('cleanup: '+$_.Exception.Message)}\r\n"
                "$env:TEMP=$rt;$env:TMP=$rt\r\n"
                "for($i=0;$i -lt 12;$i++){try{Copy-Item -LiteralPath $src -Destination $dst -Force -ErrorAction Stop;"
                "if((Get-Item -LiteralPath $dst).Length -ne (Get-Item -LiteralPath $src).Length){throw 'size mismatch'};"
                "break}catch{W ('copy retry '+$i+': '+$_.Exception.Message);Start-Sleep -Milliseconds 600}}\r\n"
                "W 'copied'\r\n"
                "for($i=0;$i -lt 4;$i++){try{$pr=Start-Process -FilePath $dst -WorkingDirectory (Split-Path -Parent $dst) -PassThru;"
                "Start-Sleep -Milliseconds 1800;if(-not $pr.HasExited){W ('relaunched pid='+$pr.Id);break};"
                "W ('relaunch exited early try='+$i)}catch{W ('launch retry '+$i+': '+$_.Exception.Message)};Start-Sleep -Milliseconds 1200}\r\n"
            ) % (q(log_path), os.getpid(), q(full), q(current))
            ps_path = os.path.join(out_dir, "kdzs_updater.ps1")
            with open(ps_path, "w", encoding="utf-8-sig") as f:
                f.write(ps)
            flags = 0x08000000  # CREATE_NO_WINDOW：无控制台闪窗，且能稳定执行脚本
            up = subprocess.Popen(
                ["powershell", "-NoProfile", "-NonInteractive",
                 "-ExecutionPolicy", "Bypass", "-File", ps_path],
                cwd=out_dir, creationflags=flags, close_fds=True,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            self._log("自更新进程已启动 pid=%s" % up.pid)
        except Exception as e:
            return {"ok": False, "error": "启动自更新失败：%s" % str(e)[:160]}

        def _quit():
            for fn in list(QUIT_HOOKS):
                try:
                    fn()
                except Exception:
                    pass
            os._exit(0)

        threading.Timer(1.2, _quit).start()
        return {"ok": True, "message": "正在更新，程序将自动重启…"}

    # ------------------------------------------------------------------ 定时增量监控
    def _monitor_config_path(self):
        return os.path.join(self.settings["data_dir"], "monitor.json")

    def _load_monitor_config(self):
        try:
            with open(self._monitor_config_path(), encoding="utf-8") as f:
                cfg = json.load(f)
            if isinstance(cfg, dict):
                self._mon_at = str(cfg.get("daily_at") or "09:00")
                params = cfg.get("params")
                if isinstance(params, dict):
                    self._mon_params = params
                # 进程重启后不自动恢复（仅保留 paused 配置）
                if cfg.get("enabled"):
                    self._mon_state = "paused"
                    self._mon_next = "点击启动后生效"
                else:
                    self._mon_state = "paused"
                    self._mon_next = ""
                return
        except Exception:
            pass
        self._mon_state = "paused"
        self._mon_next = ""

    def _save_monitor_config(self, enabled):
        try:
            os.makedirs(self.settings["data_dir"], exist_ok=True)
            p = self._monitor_config_path()
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({
                    "enabled": bool(enabled),
                    "daily_at": self._mon_at,
                    "params": self._mon_params,
                }, f, ensure_ascii=False, indent=1)
            os.replace(tmp, p)
        except Exception:
            pass

    def _schedule_monitor(self, daily_at):
        m = re.match(r"^([01]\d|2[0-3]):([0-5]\d)$", daily_at or "")
        if not m:
            raise ValueError("时间格式请填写 HH:MM，例如 09:00")
        hh, mm = int(m.group(1)), int(m.group(2))
        now = datetime.now()
        target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if target <= now:
            target = target + timedelta(days=1)
        seconds = max(1.0, (target - now).total_seconds())
        day_label = "今天" if target.date() == now.date() else "明天"
        self._mon_at = daily_at
        self._mon_next = "%s %02d:%02d" % (day_label, hh, mm)
        old = self._mon_timer
        if old is not None:
            try:
                old.cancel()
            except Exception:
                pass
        timer = threading.Timer(seconds, self._monitor_fire)
        timer.daemon = True
        self._mon_timer = timer
        self._mon_state = "running"
        timer.start()

    def _monitor_fire(self):
        try:
            with self.lock:
                params = dict(self._mon_params or {})
                at = self._mon_at or "09:00"
            if self.phase != "running":
                p = dict(params)
                p.setdefault("resume", "continue")
                res = self.start(p)
                if res.get("ok"):
                    self._log("定时监控已触发采集。", "warn")
                else:
                    self._log("定时监控未启动采集：%s" % (
                        res.get("error") or ("存在断点需确认" if res.get("needs_confirm") else "未知原因")), "warn")
            else:
                self._log("定时监控到点，但当前已有采集任务运行中，本次跳过。", "warn")
            self._schedule_monitor(at)
        except Exception as e:
            self._log("定时监控异常：%s" % str(e)[:160], "err")

    def monitor_start(self, payload=None):
        payload = payload or {}
        if not bool(self.settings.get("enable_batch", True)):
            return {"ok": False, "error": "「批量与监控」已在设置中关闭，无法启动定时增量监控。",
                    "monitor": self.monitor_status()}
        daily_at = str(payload.get("daily_at") or self._mon_at or "09:00").strip()
        if not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", daily_at):
            return {"ok": False, "error": "时间格式请填写 HH:MM，例如 09:00",
                    "monitor": self.monitor_status()}
        try:
            max_count = max(0, int(payload.get("max_count", self.settings.get("max_count", 0)) or 0))
        except Exception:
            max_count = 0
        prov = str(payload.get("province") or self.settings.get("province") or "山东省")
        if prov not in regions.PROVINCE_CITIES:
            prov = "山东省"
        params = {
            "province": prov,
            "city": payload.get("city") or self.settings.get("city") or "全部",
            "county": payload.get("county") or self.settings.get("county") or "全部",
            "categories": cat.normalize_categories(payload.get("categories") or self.settings.get("categories")) or list(cat.DEFAULT_CATEGORIES),
            "max_count": max_count,
        }
        with self.lock:
            self._mon_params = params
        self._schedule_monitor(daily_at)
        self._save_monitor_config(True)
        self._log("已启动定时增量监控：每日 %s。" % daily_at, "warn")
        return {"ok": True, "monitor": self.monitor_status()}

    def monitor_stop(self, payload=None):
        old = self._mon_timer
        if old is not None:
            try:
                old.cancel()
            except Exception:
                pass
        self._mon_timer = None
        with self.lock:
            self._mon_state = "stopped"
            self._mon_next = ""
        self._save_monitor_config(False)
        self._log("已停止定时增量监控。", "warn")
        return {"ok": True, "monitor": self.monitor_status()}

    def monitor_status(self):
        with self.lock:
            return {
                "state": self._mon_state,
                "next": self._mon_next,
                "daily_at": self._mon_at or "09:00",
            }


# 单例
_SERVICE = None
_SERVICE_LOCK = threading.Lock()


def get_service():
    global _SERVICE
    if _SERVICE is None:
        with _SERVICE_LOCK:
            if _SERVICE is None:
                _SERVICE = Service76()
    return _SERVICE
