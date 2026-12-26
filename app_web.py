# -*- coding: utf-8 -*-
"""肯度助手 v1.3.1 · Web UI 后端与桌面窗口启动器。

界面采用本地 Flask + Edge 应用模式（无地址栏窗口），后端复用既有采集核心。
"""
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import uuid
from datetime import datetime

from flask import Flask, jsonify, request, send_file, send_from_directory
import requests

import exporter
import generic_crawler
import history as history_mod
import monitor
import regions
from datasources import get_site
from presets import PRESETS
from scraper import CollectTask, find_browser, DETAIL_URL, HttpPool, Q_ORG, preview_collect, retry_failed_records

APP_NAME = "肯度助手"
VERSION = "v1.3.1"
MIN_WIN_W = 1020
MIN_WIN_H = 680
STARTUP_LOG = os.path.join(tempfile.gettempdir(), "kdzs_startup.log")


def boot_log(msg):
    """启动诊断日志：单 exe 静默失败时可用于定位原因。"""
    try:
        with open(STARTUP_LOG, "a", encoding="utf-8") as f:
            f.write("[%s] pid=%d %s\n" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), os.getpid(), msg))
    except Exception:
        pass


def boot_alert(title, msg):
    boot_log("ALERT %s: %s" % (title, str(msg)[:800]))
    try:
        if os.name == "nt":
            ctypes.windll.user32.MessageBoxW(0, str(msg)[:1200], title, 0x00000010)
    except Exception:
        pass


def _thread_excepthook(args):
    boot_log("THREAD_ERR %s: %r" % (getattr(args.thread, "name", "?"), args.exc_value))


boot_log("boot %s exe=%s" % (VERSION, sys.executable))
try:
    threading.excepthook = _thread_excepthook
except Exception:
    pass
DATA_DIR_NAME = "肯度网工作助手"
LEGACY_DATA_DIR_NAME = "检测机构采集助手"
BASE_URL = "https://cx.cnca.cn/CertECloud/dm/qtsOrgInfo/list"
BROWSER_PROC = None
HTTP_SERVER = None


def app_data_dir():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, DATA_DIR_NAME)


def migrate_legacy_data():
    """从旧版数据目录一次性迁移设置、历史、断点与监控配置。"""
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    old = os.path.join(base, LEGACY_DATA_DIR_NAME)
    new = app_data_dir()
    if not os.path.isdir(old) or os.path.abspath(old) == os.path.abspath(new):
        return
    try:
        os.makedirs(new, exist_ok=True)
        for name in os.listdir(old):
            src = os.path.join(old, name)
            dst = os.path.join(new, name)
            if os.path.exists(dst):
                continue
            try:
                if os.path.isdir(src):
                    shutil.move(src, dst)
                else:
                    shutil.copy2(src, dst)
            except Exception:
                pass
    except Exception:
        pass


migrate_legacy_data()


def desktop_dir():
    base = os.path.join(os.path.expanduser("~"), "Desktop")
    return base if os.path.isdir(base) else os.path.expanduser("~")


def default_export_dir():
    return os.path.join(desktop_dir(), "肯度助手采集结果")


def resource_path(rel):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel)


def short_region_name(province):
    return province.replace("省", "").replace("市", "").replace("自治区", "").replace("壮族", "").replace("回族", "").replace("维吾尔", "")


def parse_list_text(text):
    if isinstance(text, list):
        arr = text
    else:
        arr = re.split(r"[,，、;；\n\r\t]+", text or "")
    out = []
    for x in arr:
        s = str(x).strip()
        if s and s not in out:
            out.append(s)
    return out


DEFAULT_SETTINGS = {
    "province": "山东省", "city": "全部", "county": "全部",
    "preset": "环境检测（默认）", "keywords": "",
    "and_keywords": [], "not_keywords": [],
    "only_valid": True, "max_count": "10",
    "auto_export": True, "export_dir": default_export_dir(),
    "export_columns": list(exporter.OPTIONAL_COLUMN_KEYS), "split_city": False,
    "batch_provinces": [], "site_id": "cnca",
}


def load_settings():
    st = dict(DEFAULT_SETTINGS)
    try:
        p = os.path.join(app_data_dir(), "settings.json")
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            for k in st:
                if k in data and data[k] is not None:
                    st[k] = data[k]
    except Exception:
        pass
    if not st.get("export_dir"):
        st["export_dir"] = default_export_dir()
    if st.get("preset") not in PRESETS:
        st["preset"] = "环境检测（默认）"
    st["max_count"] = str(st.get("max_count", "10"))
    if not isinstance(st.get("export_columns"), list):
        st["export_columns"] = list(exporter.OPTIONAL_COLUMN_KEYS)
    if not isinstance(st.get("batch_provinces"), list):
        st["batch_provinces"] = []
    return st


def save_settings(st):
    try:
        os.makedirs(app_data_dir(), exist_ok=True)
        p = os.path.join(app_data_dir(), "settings.json")
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=1)
        os.replace(tmp, p)
    except Exception:
        pass


def custom_sites_path():
    return os.path.join(app_data_dir(), "custom_sites.json")


def load_custom_sites():
    try:
        with open(custom_sites_path(), encoding="utf-8") as f:
            d = json.load(f)
            if isinstance(d, list):
                return d
    except Exception:
        pass
    return []


def save_custom_sites(sites):
    os.makedirs(app_data_dir(), exist_ok=True)
    tmp = custom_sites_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(sites, f, ensure_ascii=False, indent=1)
    os.replace(tmp, custom_sites_path())


class Service:
    def __init__(self):
        self.lock = threading.RLock()
        self.settings = load_settings()
        self.site = get_site("cnca")
        self.logs = []
        self.hits = []
        self.hits_by = {}
        self.live = {
            "phase": "idle", "local_scanned": 0, "local_total": 0, "local_hits": 0,
            "base_scanned": 0, "base_hits": 0, "current": "", "quota": 0,
            "batch_idx": 0, "batch_n": 1, "batch_province": "",
            "job_start": 0.0, "start": 0.0,
        }
        self.running = False
        self.cancel_event = None
        self.jobs = []
        self.worker = None
        self.finish = None
        self.finish_seq = 0
        self.last_meta = {}
        self.failed_items = []
        self.retry_running = False
        # custom crawler state
        self.custom_running = False
        self.custom_cancel = None
        self.custom_logs = []
        self.custom_items = []
        self.custom_live = {"page": 0, "pages": 0, "count": 0, "phase": "idle", "detail_done": 0, "detail_total": 0}
        self.custom_finish = None
        self.custom_finish_seq = 0
        self.custom_cfg = {}
        self.custom_worker = None

    # ---------- logs / state ----------
    def log(self, msg, level="info"):
        with self.lock:
            self.logs.append({"i": len(self.logs) + 1, "t": time.strftime("%H:%M:%S"),
                              "msg": str(msg), "level": level})

    def add_hit(self, rec):
        with self.lock:
            cid = str(rec.get("certId") or "")
            if not cid or cid in self.hits_by:
                return
            self.hits_by[cid] = rec
            rec["_seq"] = len(self.hits) + 1
            self.hits.append(rec)

    def _reset_run(self):
        with self.lock:
            self.logs = []
            self.hits = []
            self.hits_by = {}
            self.failed_items = []
            self.finish = None
            self.live = {
                "phase": "starting", "local_scanned": 0, "local_total": 0, "local_hits": 0,
                "base_scanned": 0, "base_hits": 0, "current": "", "quota": 0,
                "batch_idx": 0, "batch_n": 1, "batch_province": "",
                "job_start": time.time(), "start": time.time(),
            }

    def _public_settings(self):
        return dict(self.settings)

    def health(self):
        return {"ok": True, "version": VERSION, "app_name": APP_NAME,
                "running": self.running, "retry_running": self.retry_running}

    def clear_checkpoints(self, payload):
        try:
            spec = self.build_spec(payload)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        n = 0
        single = len(spec["provinces"]) == 1
        for prov in spec["provinces"]:
            task = self.site.create_task(
                province=prov, keywords=spec["keywords"], exclude_keywords=spec["exclude"],
                filtering=spec["filtering"], preset_name=spec["preset"],
                only_valid=spec["only_valid"], output_path="", max_count=spec["max_count"],
                city=spec["city"] if single else "", county=spec["county"] if single else "",
                and_keywords=spec["and_keywords"], not_keywords=spec["not_keywords"],
                auto_export=False, site_id=spec["site_id"],
            )
            if os.path.isdir(task.ckpt_dir):
                n += 1
            task.clear_checkpoint()
        return {"ok": True, "count": n}

    def bootstrap(self):
        st = self._public_settings()
        return {
            "app_name": APP_NAME, "version": VERSION, "data_dir": app_data_dir(),
            "provinces": list(regions.PROVINCE_CITIES.keys()),
            "presets": {k: {"keywords": v.get("keywords", []), "filtering": bool(v.get("filtering", True))}
                        for k, v in PRESETS.items()},
            "settings": st,
            "cities": self.site_cities(st.get("province", "山东省")),
            "counties": regions.get_counties(st.get("province", "山东省"), st.get("city", "全部")),
            "optional_columns": exporter.OPTIONAL_COLUMN_KEYS,
            "column_labels": {k: h for k, h, _, _ in exporter.COLUMN_DEFS},
            "export_dir": st.get("export_dir") or default_export_dir(),
        }

    def site_cities(self, province):
        return regions.get_cities(province)

    def site_counties(self, province, city):
        return regions.get_counties(province, city)

    # ---------- validation / start ----------
    def build_spec(self, payload):
        province = (payload.get("province") or "山东省").strip()
        provinces = payload.get("provinces") or []
        if not isinstance(provinces, list):
            provinces = []
        provinces = [p.strip() for p in provinces if isinstance(p, str) and p.strip()]
        if provinces:
            provinces = [p for p in provinces if p in regions.PROVINCE_CITIES]
        if not provinces:
            provinces = [province]
        if not provinces:
            raise ValueError("请选择省份")
        preset = (payload.get("preset") or "环境检测（默认）").strip()
        if preset not in PRESETS:
            preset = "环境检测（默认）"
        cfg = PRESETS[preset]
        filtering = bool(cfg.get("filtering", True))
        keywords = parse_list_text(payload.get("keywords", "")) if filtering else []
        and_kw = parse_list_text(payload.get("and_keywords", "")) if filtering else []
        not_kw = parse_list_text(payload.get("not_keywords", "")) if filtering else []
        if filtering and not keywords and not and_kw:
            raise ValueError("当前筛选类型需要至少填写一个关键词（或设置“同时具备”条件）。")
        try:
            max_count = max(0, int(str(payload.get("max_count", "0")).strip() or "0"))
        except Exception:
            raise ValueError("“最多采集”请填写不小于 0 的整数。")
        single = len(provinces) == 1
        city = (payload.get("city") or "全部").strip() if single else "全部"
        county = (payload.get("county") or "全部").strip() if single else "全部"
        if city == regions.ALL:
            city = ""
        if county == regions.ALL:
            county = ""
        only_valid = bool(payload.get("only_valid", True))
        return {
            "province": provinces[0], "provinces": provinces, "city": city, "county": county,
            "preset": preset, "filtering": filtering, "keywords": keywords,
            "exclude": list(cfg.get("exclude_keywords", [])),
            "and_keywords": and_kw, "not_keywords": not_kw,
            "only_valid": only_valid, "max_count": max_count,
            "site_id": self.settings.get("site_id") or "cnca",
        }

    def start(self, payload):
        with self.lock:
            if self.running:
                return {"ok": False, "error": "已有任务正在运行，请先等待完成或点击停止。"}
            if self.custom_running:
                return {"ok": False, "error": "自定义网站采集正在运行，请先停止。"}
        try:
            spec = self.build_spec(payload)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        # persist form settings
        st = self.settings
        st.update({
            "province": spec["province"], "city": spec["city"] or "全部",
            "county": spec["county"] or "全部", "preset": spec["preset"],
            "keywords": payload.get("keywords", ""),
            "and_keywords": spec["and_keywords"], "not_keywords": spec["not_keywords"],
            "only_valid": spec["only_valid"], "max_count": str(spec["max_count"]),
            "batch_provinces": spec["provinces"] if len(spec["provinces"]) > 1 else [],
        })
        save_settings(st)
        self._reset_run()
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        preset_short = spec["preset"].replace("（默认）", "").replace("（不筛选）", "").replace("（", "_").replace("）", "")
        n = len(spec["provinces"])
        jobs = []
        for i, prov in enumerate(spec["provinces"]):
            city = spec["city"] if n == 1 else ""
            county = spec["county"] if n == 1 else ""
            out_path = ""
            if st.get("auto_export"):
                out_path = os.path.join(st.get("export_dir") or default_export_dir(),
                                        "%s_%s_%s.xlsx" % (short_region_name(prov), preset_short, ts))
            ctx = {"idx": i, "n": n, "province": prov, "base_scanned": 0, "base_hits": 0, "quota": spec["max_count"]}

            def make_cb(c):
                def log_cb(s):
                    prefix = "[%d/%d %s] " % (c["idx"] + 1, c["n"], short_region_name(c["province"])) if c["n"] > 1 else ""
                    self.log(prefix + str(s))
                def prog_cb(phase, sc, tot, h, ex):
                    with self.lock:
                        self.live.update({
                            "phase": phase, "local_scanned": sc, "local_total": tot, "local_hits": h,
                            "base_scanned": c["base_scanned"], "base_hits": c["base_hits"],
                            "current": (ex or {}).get("current", ""),
                            "batch_idx": c["idx"], "batch_n": c["n"], "batch_province": c["province"],
                            "quota": c["quota"],
                        })
                def hit_cb(rec):
                    self.add_hit(rec)
                return log_cb, prog_cb, hit_cb

            log_cb, prog_cb, hit_cb = make_cb(ctx)
            task = self.site.create_task(
                province=prov, keywords=spec["keywords"], exclude_keywords=spec["exclude"],
                filtering=spec["filtering"], preset_name=spec["preset"],
                only_valid=spec["only_valid"], output_path=out_path, max_count=spec["max_count"],
                workers=12, log_cb=log_cb, progress_cb=prog_cb, hit_cb=hit_cb,
                cancel_event=threading.Event(),
                city=city, county=county, and_keywords=spec["and_keywords"],
                not_keywords=spec["not_keywords"], auto_export=bool(st.get("auto_export", True)),
                export_columns=list(st.get("export_columns") or exporter.OPTIONAL_COLUMN_KEYS),
                split_city=bool(st.get("split_city", False)), site_id=spec["site_id"],
            )
            jobs.append({"province": prov, "city": city, "county": county, "task": task, "ctx": ctx,
                         "output_path": out_path, "meta": spec})
        existing = []
        for job in jobs:
            ex, sc, tot, hits = job["task"].checkpoint_status()
            if ex:
                existing.append({"province": job["province"], "scanned": sc, "total": tot, "hits": hits})
        decision = payload.get("resume")
        if existing and decision not in ("continue", "fresh"):
            return {"ok": False, "needs_confirm": True, "existing": existing}
        if decision == "fresh":
            for job in jobs:
                job["task"].clear_checkpoint()
        elif decision == "continue":
            for job in jobs:
                ex, sc, tot, hits = job["task"].checkpoint_status()
                if ex:
                    ck = os.path.join(job["task"].ckpt_dir, "results.jsonl")
                    if os.path.isfile(ck):
                        try:
                            with open(ck, encoding="utf-8", errors="ignore") as f:
                                for line in f:
                                    line = line.strip()
                                    if not line:
                                        continue
                                    try:
                                        self.add_hit(json.loads(line))
                                    except Exception:
                                        pass
                        except Exception:
                            pass
        cancel_event = threading.Event()
        self.cancel_event = cancel_event
        for job in jobs:
            job["task"].cancel_event = cancel_event
        self.jobs = jobs
        self.last_meta = dict(spec)
        self.finish = None
        with self.lock:
            self.running = True
            self.live.update({"start": time.time(), "job_start": time.time()})
        self.worker = threading.Thread(target=self._worker_batch, name="web-collector", daemon=True)
        self.worker.start()
        return {"ok": True, "started": True}

    def _worker_batch(self):
        jobs = self.jobs
        n = len(jobs)
        summary = []
        cancelled = False
        error = None
        base_scanned = 0
        base_hits = 0
        st = self.settings
        for i, job in enumerate(jobs):
            if self.cancel_event.is_set():
                cancelled = True
                break
            ctx = job["ctx"]
            ctx.update({"idx": i, "n": n, "base_scanned": base_scanned, "base_hits": base_hits})
            with self.lock:
                self.live.update({"phase": "starting", "job_start": time.time(),
                                  "batch_idx": i, "batch_n": n, "batch_province": job["province"]})
            self.log("开始 %s 的采集任务…" % job["province"])
            try:
                res = job["task"].run()
            except Exception as e:
                error = str(e)
                self.log("采集异常：%s" % str(e)[:200], "err")
                break
            base_scanned += int(res.get("scanned", 0) or 0)
            base_hits += int(res.get("hits", 0) or 0)
            try:
                for rec in job["task"].scanned:
                    if rec.get("queryError"):
                        self.failed_items.append({
                            "province": job["province"], "certId": rec.get("certId", ""),
                            "entName": rec.get("entName", ""), "cerCode": rec.get("cerCode", ""),
                            "city": rec.get("city", ""), "county": rec.get("county", ""),
                            "addr": rec.get("addr", ""), "cerState": rec.get("cerState", ""),
                            "contactName": rec.get("contactName", ""), "contactTel": rec.get("contactTel", ""),
                            "queryError": rec.get("queryError", ""),
                        })
            except Exception:
                pass
            with self.lock:
                self.live["failed"] = len(self.failed_items)
            summary.append({"province": job["province"], "res": res})
            try:
                history_mod.add_history({
                    "type": "多省批量" if n > 1 else "常规", "site": self.settings.get("site_id", "cnca"),
                    "province": job["province"], "city": job.get("city", ""), "county": job.get("county", ""),
                    "preset": job["meta"].get("preset", ""),
                    "keywords": job["meta"].get("keywords", []),
                    "and_keywords": job["meta"].get("and_keywords", []),
                    "not_keywords": job["meta"].get("not_keywords", []),
                    "only_valid": job["meta"].get("only_valid", True),
                    "filtering": job["meta"].get("filtering", True),
                    "max_count": job["meta"].get("max_count", 0),
                    "auto_export": bool(st.get("auto_export", True)),
                    "scanned": res.get("scanned", 0), "hits": res.get("hits", 0),
                    "failed": res.get("failed", 0),
                    "status": "已停止" if res.get("cancelled") else "已完成",
                    "output": res.get("output", ""),
                    "duration": "",
                })
            except Exception:
                pass
            if res.get("cancelled"):
                cancelled = True
                break
        failed = sum(int(r.get("res", {}).get("failed", 0) or 0) for r in summary)
        outputs = [r["res"].get("output") for r in summary if r.get("res", {}).get("output")]
        quota_reached = any(r.get("res", {}).get("quota_reached") for r in summary)
        if error:
            ftype = "error"
        elif cancelled:
            ftype = "cancelled"
        else:
            ftype = "done"
        finish = {
            "seq": 0, "type": ftype, "error": error or "",
            "scanned": base_scanned, "hits": len(self.hits), "failed": failed,
            "outputs": outputs, "auto_export": bool(self.settings.get("auto_export", True)),
            "quota_reached": quota_reached, "quota_target": self.last_meta.get("max_count", 0),
            "batch_n": n, "provinces": [j["province"] for j in jobs],
        }
        with self.lock:
            self.running = False
            self.finish_seq += 1
            finish["seq"] = self.finish_seq
            self.finish = finish
            self.live["phase"] = "done" if ftype == "done" else "idle"
        if error:
            self.log("任务失败：%s" % str(error)[:220], "err")

    def stop(self):
        with self.lock:
            for job in getattr(self, "jobs", None) or []:
                pool = getattr(job.get("task"), "pool", None)
                if pool is not None and hasattr(pool, "cancel_now"):
                    try:
                        pool.cancel_now()
                    except Exception:
                        pass
            if self.cancel_event is not None:
                self.cancel_event.set()
            if self.custom_cancel is not None:
                self.custom_cancel.set()
        self.log("收到停止指令，正在中断在途请求并保存进度…", "warn")
        return {"ok": True}

    def status(self, log_from=0, hits_from=0):
        with self.lock:
            logs = self.logs[log_from:] if log_from < len(self.logs) else []
            hits = self.hits[hits_from:] if hits_from < len(self.hits) else []
            live = dict(self.live)
            running = self.running
            finish = dict(self.finish) if self.finish else None
            failed_items = list(self.failed_items)
            retry_running = self.retry_running
        scanned = int(live.get("base_scanned", 0) or 0) + int(live.get("local_scanned", 0) or 0)
        elapsed = max(0.1, time.time() - float(live.get("job_start") or time.time())) if running else 0
        live["speed"] = round(scanned / elapsed, 2) if running and scanned > 0 else 0
        live["failed"] = len(failed_items)
        if finish:
            finish["failed_items"] = len(failed_items)
        return {
            "running": running, "live": live, "logs": logs, "new_logs_total": len(self.logs),
            "hits": hits, "hits_total": len(self.hits),
            "finish": finish, "finish_seq": self.finish_seq,
            "failed_items": failed_items[:100], "failed_total": len(failed_items),
            "retry_running": retry_running,
        }

    # ---------- CNCA 检测采集强化：连通性自检 / 条件试跑 / 失败重跑 ----------
    def probe(self):
        """轻量检测官网连通性与候选总数，不启动正式任务。"""
        if self.running:
            return {"ok": False, "error": "任务运行中，暂不执行连通性自检。"}
        cancel = threading.Event()
        pool = None
        t0 = time.time()
        try:
            pool = HttpPool(lambda s: None, cancel, timeout=(4, 8))
            prov = self.settings.get("province", "山东省")
            if prov not in regions.PROVINCE_CITIES:
                prov = "山东省"
            task = self.site.create_task(
                province=prov, keywords=[], exclude_keywords=[],
                filtering=False, preset_name="连通性自检", only_valid=True,
                output_path="", max_count=0, log_cb=lambda s: None, cancel_event=cancel,
                site_id=self.settings.get("site_id") or "cnca",
            )
            j = pool.request("POST", Q_ORG, data=task._list_query(1))
            return {"ok": True, "total": int(j.get("total") or 0),
                    "page_count": int(j.get("pageCount") or 0),
                    "elapsed": round(time.time() - t0, 1)}
        except Exception as e:
            return {"ok": False, "error": str(e)[:180], "elapsed": round(time.time() - t0, 1)}
        finally:
            if pool is not None:
                try:
                    pool.close()
                except Exception:
                    pass

    def preview(self, payload):
        """采集前试跑前 N 家候选机构，验证筛选条件命中率与速度。"""
        with self.lock:
            if self.running:
                return {"ok": False, "error": "任务运行中，不能执行条件试跑。"}
        try:
            spec = self.build_spec(payload)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        try:
            sample = max(5, min(50, int(payload.get("sample") or 20)))
        except Exception:
            sample = 20
        return preview_collect(spec, sample_size=sample, log_cb=lambda s: self.log(s))

    def retry_failed(self):
        """对上次采集中仍查询失败的机构手动重跑一次，并合并新命中的结果。"""
        with self.lock:
            if self.running:
                return {"ok": False, "error": "请先停止当前采集任务。"}
            if self.retry_running:
                return {"ok": False, "error": "已有失败机构重跑正在进行。"}
            items = list(self.failed_items)
            spec = dict(self.last_meta)
        if not items:
            return {"ok": False, "error": "当前没有需要重跑的异常机构。"}
        self.retry_running = True
        self.log("开始手动重跑 %d 家异常机构…" % len(items), "warn")

        def _work():
            try:
                recovered, still = retry_failed_records(
                    items, spec, log_cb=lambda s: self.log(s),
                    hit_cb=lambda rec: self.add_hit(rec),
                )
                rec_ids = {str(r.get("certId")) for r in recovered}
                with self.lock:
                    self.failed_items = still
                    self.live["failed"] = len(still)
                    if self.finish:
                        self.finish["hits"] = len(self.hits)
                        self.finish["failed"] = len(still)
                        self.finish["failed_items"] = len(still)
            except Exception as e:
                self.log("失败机构重跑异常：%s" % str(e)[:160], "err")
            finally:
                with self.lock:
                    self.retry_running = False

        threading.Thread(target=_work, name="failed-retry", daemon=True).start()
        return {"ok": True, "count": len(items)}

    # ---------- export / open / history ----------
    def export_selected(self, cert_ids, fmt="xlsx"):
        rows = []
        with self.lock:
            for cid in cert_ids or []:
                rec = self.hits_by.get(str(cid))
                if rec:
                    rows.append(rec)
        if not rows:
            return {"ok": False, "error": "请先勾选需要导出的机构。"}
        st = self.settings
        spec = self.last_meta or {
            "province": st.get("province", "山东省"), "city": st.get("city", ""),
            "county": st.get("county", ""), "preset": st.get("preset", DEFAULT_PRESET),
            "keywords": parse_list_text(st.get("keywords", "")), "only_valid": bool(st.get("only_valid", True)),
        }
        export_dir = st.get("export_dir") or default_export_dir()
        os.makedirs(export_dir, exist_ok=True)
        fmt = "csv" if str(fmt).lower() == "csv" else "xlsx"
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out = os.path.join(export_dir, "手动导出_%s_%s.%s" % (short_region_name(spec.get("province", "山东")), stamp, fmt))
        try:
            out = exporter.export_selected(
                out, spec.get("province", ""), spec.get("preset", ""), spec.get("keywords", []), rows,
                columns=list(st.get("export_columns") or exporter.OPTIONAL_COLUMN_KEYS),
                split_city=bool(st.get("split_city", False)), title="手动导出所选机构",
                region_text="/".join([x for x in (spec.get("city"), spec.get("county")) if x]),
                only_valid=bool(spec.get("only_valid", True)),
            )
            history_mod.add_history({
                "type": "手动导出", "province": spec.get("province", ""), "city": spec.get("city", ""),
                "county": spec.get("county", ""), "preset": spec.get("preset", ""),
                "keywords": spec.get("keywords", []), "only_valid": bool(spec.get("only_valid", True)),
                "max_count": spec.get("max_count", 0), "auto_export": False,
                "scanned": 0, "hits": len(rows), "failed": 0,
                "status": "已导出", "output": out, "duration": "",
            })
            return {"ok": True, "path": out, "count": len(rows)}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def open_path(self, path, kind="file"):
        if not path:
            return {"ok": False, "error": "路径为空"}
        path = os.path.abspath(path)
        roots = [os.path.abspath(self.settings.get("export_dir") or default_export_dir()), os.path.abspath(app_data_dir())]
        allowed = False
        for root in roots:
            try:
                if os.path.commonpath([root, path]) == root:
                    allowed = True
                    break
            except Exception:
                pass
        if not allowed:
            for rec in history_mod.load_history():
                p = rec.get("output", "")
                if p and os.path.abspath(p) == path:
                    allowed = True
                    break
        if not allowed:
            return {"ok": False, "error": "路径不在允许的导出/数据目录范围内"}
        if kind == "folder":
            folder = path if os.path.isdir(path) else os.path.dirname(path)
            try:
                os.makedirs(folder, exist_ok=True)
                os.startfile(folder)
                return {"ok": True}
            except Exception as e:
                return {"ok": False, "error": str(e)}
        if os.path.exists(path):
            try:
                os.startfile(path)
                return {"ok": True}
            except Exception as e:
                return {"ok": False, "error": str(e)}
        return {"ok": False, "error": "文件不存在"}

    def pick_folder(self, initial=""):
        try:
            import tkinter as tk
            from tkinter import filedialog
            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            d = filedialog.askdirectory(initialdir=initial or desktop_dir(), title="选择导出文件夹")
            root.destroy()
            return {"ok": bool(d), "path": d or ""}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def save_settings_from_payload(self, payload):
        st = self.settings
        allowed = ("auto_export", "export_dir", "export_columns", "split_city")
        for k in allowed:
            if k in payload:
                st[k] = payload[k]
        if not st.get("export_dir"):
            st["export_dir"] = default_export_dir()
        st["export_dir"] = os.path.abspath(st["export_dir"])
        if not isinstance(st.get("export_columns"), list):
            st["export_columns"] = list(exporter.OPTIONAL_COLUMN_KEYS)
        st["export_columns"] = [c for c in st["export_columns"] if c in exporter.OPTIONAL_COLUMN_KEYS]
        save_settings(st)
        return st

    # ---------- monitor ----------
    def create_monitor(self, payload):
        try:
            spec = self.build_spec(payload)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        t = (payload.get("time") or "08:00").strip()
        if not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", t):
            return {"ok": False, "error": "时间格式请填写 HH:MM，例如 08:00"}
        st = self.settings
        jobs_cfg = []
        for p in spec["provinces"]:
            jobs_cfg.append({
                "province": p, "city": spec["city"] if len(spec["provinces"]) == 1 else "",
                "county": spec["county"] if len(spec["provinces"]) == 1 else "",
                "preset": spec["preset"], "keywords": spec["keywords"], "exclude": spec["exclude"],
                "and_keywords": spec["and_keywords"], "not_keywords": spec["not_keywords"],
                "filtering": spec["filtering"], "only_valid": spec["only_valid"], "max_count": 0,
                "site_id": spec["site_id"],
            })
        cfg = {
            "time": t, "export_dir": st.get("export_dir") or default_export_dir(),
            "export_columns": list(st.get("export_columns") or exporter.OPTIONAL_COLUMN_KEYS),
            "split_city": bool(st.get("split_city", False)), "site_id": st.get("site_id", "cnca"),
            "jobs": jobs_cfg,
        }
        monitor.save_config(cfg)
        if getattr(sys, "frozen", False):
            cmd = '"%s" --scheduled' % sys.executable
        else:
            cmd = '"%s" "%s" --scheduled' % (sys.executable, os.path.abspath(__file__))
        ok, msg = monitor.create_task(t, cmd)
        return {"ok": ok, "message": msg, "time": t}

    def delete_monitor(self):
        ok, msg = monitor.delete_task()
        return {"ok": ok, "message": msg}

    # ---------- custom crawler ----------
    def _reset_custom(self):
        with self.lock:
            self.custom_logs = []
            self.custom_items = []
            self.custom_finish = None
            self.custom_live = {"page": 0, "pages": 0, "count": 0, "phase": "starting",
                                "detail_done": 0, "detail_total": 0}

    def custom_log(self, msg, level="info"):
        with self.lock:
            self.custom_logs.append({"i": len(self.custom_logs) + 1, "t": time.strftime("%H:%M:%S"),
                                     "msg": str(msg), "level": level})

    def custom_test(self, cfg):
        try:
            template = (cfg.get("url_template") or "").strip()
            if not template:
                return {"ok": False, "error": "请填写列表页 URL 模板"}
            page_start = max(1, int(cfg.get("page_start") or 1))
            url = template.replace("{page}", str(page_start)) if "{page}" in template else template
            session = requests.Session()
            session.headers.update({
                "User-Agent": generic_crawler.UA,
                "Accept-Language": "zh-CN,zh;q=0.9",
            })
            html = generic_crawler.fetch_page(session, url, cfg.get("encoding") or "auto")
            items = generic_crawler.parse_list_page(html, url, cfg)
            return {"ok": True, "count": len(items), "items": items[:8], "url": url}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def custom_start(self, cfg):
        with self.lock:
            if self.running:
                return {"ok": False, "error": "正式采集任务正在运行，请先等待完成或停止。"}
            if self.custom_running:
                return {"ok": False, "error": "已有自定义采集任务正在运行。"}
        if not (cfg.get("url_template") or "").strip():
            return {"ok": False, "error": "请填写列表页 URL 模板"}
        if not (cfg.get("list_selector") or "").strip():
            return {"ok": False, "error": "请填写列表项 CSS 选择器"}
        self._reset_custom()
        cancel = threading.Event()
        with self.lock:
            self.custom_running = True
            self.custom_cancel = cancel
            self.custom_cfg = dict(cfg)
            self.custom_live["phase"] = "starting"
        threading.Thread(target=self._worker_custom, args=(cfg, cancel), daemon=True).start()
        return {"ok": True}

    def _worker_custom(self, cfg, cancel):
        def log(s):
            self.custom_log(s)

        def prog(phase, a, b, c):
            with self.lock:
                self.custom_live["phase"] = phase
                if phase == "list":
                    self.custom_live.update({"page": a, "pages": b, "count": c})
                elif phase == "detail":
                    self.custom_live.update({"detail_done": a, "detail_total": b, "count": c})

        def item_cb(rows, mode="append"):
            with self.lock:
                if mode == "sync":
                    index = {(it.get("url") or it.get("title")): it for it in rows}
                    for existing in self.custom_items:
                        key = existing.get("url") or existing.get("title")
                        if key in index:
                            existing["summary"] = index[key].get("summary", "")
                else:
                    self.custom_items.extend(rows)

        finish_type = "done"
        err = ""
        try:
            items = generic_crawler.run_custom_crawl(
                cfg, log_cb=log, progress_cb=prog, cancel_event=cancel, item_cb=item_cb)
            with self.lock:
                self.custom_items = list(items)
        except RuntimeError as e:
            if str(e) == "CANCELLED":
                finish_type = "cancelled"
            else:
                finish_type = "error"
                err = str(e)
        except Exception as e:
            finish_type = "error"
            err = str(e)
        if finish_type == "error":
            log("自定义采集失败：%s" % err, "err")
        with self.lock:
            self.custom_running = False
            self.custom_live["phase"] = "done" if finish_type == "done" else "idle"
            self.custom_finish_seq += 1
            self.custom_finish = {
                "seq": self.custom_finish_seq, "type": finish_type, "error": err,
                "count": len(self.custom_items), "site": cfg.get("name") or "",
            }

    def custom_status(self, log_from=0, item_from=0):
        with self.lock:
            logs = self.custom_logs[log_from:] if log_from < len(self.custom_logs) else []
            items = self.custom_items[item_from:] if item_from < len(self.custom_items) else []
            return {
                "running": self.custom_running, "live": dict(self.custom_live),
                "logs": logs, "logs_total": len(self.custom_logs),
                "items": items, "items_total": len(self.custom_items),
                "finish": dict(self.custom_finish) if self.custom_finish else None,
                "finish_seq": self.custom_finish_seq,
            }

    def custom_export(self, fmt="xlsx"):
        with self.lock:
            cfg = dict(self.custom_cfg)
            items = list(self.custom_items)
        if not items:
            return {"ok": False, "error": "暂无可导出的采集结果。"}
        st = self.settings
        export_dir = st.get("export_dir") or default_export_dir()
        os.makedirs(export_dir, exist_ok=True)
        site_name = cfg.get("name") or "自定义网站"
        safe_name = re.sub(r'[\\/:*?"<>|]+', "_", site_name)[:30]
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        fmt = "csv" if str(fmt).lower() == "csv" else "xlsx"
        out = os.path.join(export_dir, "自定义采集_%s_%s.%s" % (safe_name, stamp, fmt))
        try:
            out = generic_crawler.export_custom(out, site_name, items, fmt=fmt)
            history_mod.add_history({
                "type": "自定义网站", "province": site_name, "city": "", "county": "",
                "preset": "自定义网站", "keywords": [], "only_valid": True, "max_count": 0,
                "auto_export": True, "scanned": 0, "hits": len(items), "failed": 0,
                "status": "已完成", "output": out, "duration": "",
            })
            return {"ok": True, "path": out, "count": len(items)}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # ---------- custom sites ----------
    def save_custom_site(self, cfg):
        name = (cfg.get("name") or "").strip()
        if not name:
            return {"ok": False, "error": "请填写站点名称"}
        if not (cfg.get("url_template") or "").strip():
            return {"ok": False, "error": "请填写列表页 URL 模板"}
        sites = load_custom_sites()
        sid = cfg.get("id") or uuid.uuid4().hex[:10]
        cfg = dict(cfg, id=sid, name=name)
        found = False
        for i, s in enumerate(sites):
            if s.get("id") == sid or s.get("name") == name:
                cfg["id"] = s.get("id") or sid
                sites[i] = cfg
                found = True
                break
        if not found:
            sites.insert(0, cfg)
        save_custom_sites(sites)
        return {"ok": True, "site": cfg, "sites": sites}

    def delete_custom_site(self, sid):
        sites = [s for s in load_custom_sites() if s.get("id") != sid]
        save_custom_sites(sites)
        return {"ok": True, "sites": sites}


DEFAULT_PRESET = "环境检测（默认）"
svc = Service()
svc.site = get_site("cnca")


def create_app():
    app = Flask(__name__, static_folder=None)
    app.config["JSON_AS_ASCII"] = False

    @app.route("/")
    def index():
        return send_file(os.path.join(resource_path("webui"), "index.html"))

    @app.route("/assets/<path:fn>")
    def assets(fn):
        return send_from_directory(resource_path("webui"), fn)

    @app.route("/favicon.ico")
    def favicon():
        return send_file(resource_path("app_icon.ico"))

    @app.route("/api/health")
    def api_health():
        return jsonify(svc.health())

    @app.route("/api/probe", methods=["POST"])
    def api_probe():
        return jsonify(svc.probe())

    @app.route("/api/preview", methods=["POST"])
    def api_preview():
        data = request.get_json(silent=True) or {}
        return jsonify(svc.preview(data))

    @app.route("/api/retry_failed", methods=["POST"])
    def api_retry_failed():
        return jsonify(svc.retry_failed())

    @app.route("/api/quit", methods=["POST"])
    def api_quit():
        def _shutdown():
            time.sleep(0.35)
            _shutdown_desktop(globals().get("BROWSER_PROC"), globals().get("HTTP_SERVER"))
        threading.Thread(target=_shutdown, daemon=True).start()
        return jsonify({"ok": True})

    @app.route("/api/bootstrap")
    def api_bootstrap():
        return jsonify(svc.bootstrap())

    @app.route("/api/regions")
    def api_regions():
        prov = request.args.get("province", "山东省")
        city = request.args.get("city", "全部")
        return jsonify({"cities": svc.site_cities(prov), "counties": svc.site_counties(prov, city)})

    @app.route("/api/settings", methods=["POST"])
    def api_settings():
        data = request.get_json(silent=True) or {}
        st = svc.save_settings_from_payload(data)
        return jsonify({"ok": True, "settings": st, "export_dir": st.get("export_dir")})

    @app.route("/api/pick_folder", methods=["POST"])
    def api_pick_folder():
        data = request.get_json(silent=True) or {}
        return jsonify(svc.pick_folder(data.get("initial") or ""))

    @app.route("/api/checkpoints/clear", methods=["POST"])
    def api_checkpoints_clear():
        data = request.get_json(silent=True) or {}
        return jsonify(svc.clear_checkpoints(data))

    @app.route("/api/start", methods=["POST"])
    def api_start():
        data = request.get_json(silent=True) or {}
        return jsonify(svc.start(data))

    @app.route("/api/stop", methods=["POST"])
    def api_stop():
        return jsonify(svc.stop())

    @app.route("/api/status")
    def api_status():
        try:
            lf = int(request.args.get("log_from", 0))
            hf = int(request.args.get("hits_from", 0))
        except Exception:
            lf, hf = 0, 0
        return jsonify(svc.status(lf, hf))

    @app.route("/api/export_selected", methods=["POST"])
    def api_export_selected():
        data = request.get_json(silent=True) or {}
        return jsonify(svc.export_selected(data.get("cert_ids") or [], data.get("format", "xlsx")))

    @app.route("/api/open_path", methods=["POST"])
    def api_open_path():
        data = request.get_json(silent=True) or {}
        return jsonify(svc.open_path(data.get("path", ""), data.get("kind", "file")))

    @app.route("/api/history")
    def api_history():
        return jsonify({"records": history_mod.load_history()})

    @app.route("/api/history/delete", methods=["POST"])
    def api_history_delete():
        data = request.get_json(silent=True) or {}
        if data.get("id"):
            history_mod.delete_history(data.get("id"))
        return jsonify({"ok": True})

    @app.route("/api/history/clear", methods=["POST"])
    def api_history_clear():
        history_mod.clear_history()
        return jsonify({"ok": True})

    @app.route("/api/monitor/create", methods=["POST"])
    def api_monitor_create():
        data = request.get_json(silent=True) or {}
        return jsonify(svc.create_monitor(data))

    @app.route("/api/monitor/delete", methods=["POST"])
    def api_monitor_delete():
        return jsonify(svc.delete_monitor())

    @app.route("/api/custom/sites", methods=["GET"])
    def api_custom_sites():
        return jsonify({"sites": load_custom_sites()})

    @app.route("/api/custom/save", methods=["POST"])
    def api_custom_save():
        data = request.get_json(silent=True) or {}
        return jsonify(svc.save_custom_site(data))

    @app.route("/api/custom/delete", methods=["POST"])
    def api_custom_delete():
        data = request.get_json(silent=True) or {}
        return jsonify(svc.delete_custom_site(data.get("id", "")))

    @app.route("/api/custom/test", methods=["POST"])
    def api_custom_test():
        data = request.get_json(silent=True) or {}
        return jsonify(svc.custom_test(data))

    @app.route("/api/custom/start", methods=["POST"])
    def api_custom_start():
        data = request.get_json(silent=True) or {}
        return jsonify(svc.custom_start(data))

    @app.route("/api/custom/status")
    def api_custom_status():
        try:
            lf = int(request.args.get("log_from", 0))
            it = int(request.args.get("item_from", 0))
        except Exception:
            lf, it = 0, 0
        return jsonify(svc.custom_status(lf, it))

    @app.route("/api/custom/export", methods=["POST"])
    def api_custom_export():
        data = request.get_json(silent=True) or {}
        return jsonify(svc.custom_export(data.get("format", "xlsx")))

    # v7.6 新接口（Blueprint：/api/v76/*），旧 /api/* 路由保持不变
    try:
        import v76_routes
        v76_routes.register(app)
    except Exception as _e:  # pragma: no cover
        print("[v76] register blueprint failed:", _e)

    import v76_service
    v76_service.register_quit_hook(lambda: _shutdown_desktop(globals().get("BROWSER_PROC"), globals().get("HTTP_SERVER")))
    return app


def _work_area():
    sw, sh = 1920, 1080
    try:
        import ctypes
        from ctypes import wintypes
        sw = ctypes.windll.user32.GetSystemMetrics(0)
        sh = ctypes.windll.user32.GetSystemMetrics(1)
        rc = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rc), 0):
            return rc.left, rc.top, rc.right - rc.left, rc.bottom - rc.top
    except Exception:
        pass
    return 0, 0, sw, sh


def _shutdown_desktop(proc=None, server=None):
    """统一清理 Edge 进程树与本地服务，避免残留与控制台闪窗。"""
    if proc is not None:
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000), timeout=8)
            else:
                proc.kill()
        except Exception:
            pass
    if server is not None:
        try:
            server.shutdown()
        except Exception:
            pass


def _set_window_icon(proc, ico_path):
    """Edge 应用模式窗口刚创建时即设为程序图标与程序标题，消除 Edge 图标/127.0.0.1 跳变。"""
    try:
        import ctypes
        import time
        u32 = ctypes.windll.user32
        hicon = u32.LoadImageW(0, ico_path, 1, 32, 32, 0x00000010)
        if not hicon:
            return
        EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        deadline = time.time() + 8
        stable_until = 0.0
        while time.time() < deadline:
            found = []

            def cb(hwnd, _lparam):
                pid = ctypes.c_ulong()
                u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value == proc.pid and u32.IsWindowVisible(hwnd):
                    found.append(hwnd)
                return True

            u32.EnumWindows(EnumProc(cb), 0)
            for hwnd in found:
                u32.SetWindowTextW(hwnd, APP_NAME)
                u32.SendMessageW(hwnd, 0x0080, 1, hicon)  # WM_SETICON ICON_BIG
                u32.SendMessageW(hwnd, 0x0080, 0, hicon)  # WM_SETICON ICON_SMALL
            if found:
                if not stable_until:
                    stable_until = time.time() + 2.0
                elif time.time() >= stable_until:
                    return
            time.sleep(0.08)
    except Exception:
        pass


def _enforce_min_window(proc, stop_event):
    """持续守住窗口最小尺寸，避免被拖得过小导致界面错乱。"""
    try:
        import ctypes
        from ctypes import wintypes
        u32 = ctypes.windll.user32
        u32.GetDpiForSystem.restype = wintypes.UINT
        scale = max(1.0, int(u32.GetDpiForSystem() or 96) / 96.0)
        min_w, min_h = int(round(MIN_WIN_W * scale)), int(round(MIN_WIN_H * scale))
        EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        while not (stop_event and stop_event.is_set()) and proc.poll() is None:
            found = []

            def cb(hwnd, _lparam):
                pid = ctypes.c_ulong()
                u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value == proc.pid and u32.IsWindowVisible(hwnd):
                    found.append(hwnd)
                return True

            u32.EnumWindows(EnumProc(cb), 0)
            for hwnd in found:
                rect = wintypes.RECT()
                if u32.GetWindowRect(hwnd, ctypes.byref(rect)):
                    w, h = rect.right - rect.left, rect.bottom - rect.top
                    if w < min_w or h < min_h:
                        u32.SetWindowPos(hwnd, 0, rect.left, rect.top,
                                         max(w, min_w), max(h, min_h), 0x0004 | 0x0010)
            stop_event.wait(0.7) if stop_event else time.sleep(0.7)
    except Exception:
        pass


def _show_app_window(proc):
    """唤出已存在的 Edge 应用窗口。"""
    try:
        import ctypes
        u32 = ctypes.windll.user32
        EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        found = []

        def cb(hwnd, _lparam):
            pid = ctypes.c_ulong()
            u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == proc.pid and u32.IsWindowVisible(hwnd):
                found.append(hwnd)
            return True

        u32.EnumWindows(EnumProc(cb), 0)
        for hwnd in found:
            u32.ShowWindow(hwnd, 9)  # SW_RESTORE
            u32.SetForegroundWindow(hwnd)
            return True
    except Exception:
        pass
    return False


def _device_profile():
    """识别笔记本/台式与显示器等级，返回 (is_laptop, monitor_tier, ww_dip, wh_dip, scale, wx, wy, ww, wh)。"""
    wx, wy, ww, wh = _work_area()
    try:
        import ctypes
        dpi = int(ctypes.windll.user32.GetDpiForSystem() or 96)
    except Exception:
        dpi = 96
    scale = max(1.0, dpi / 96.0)
    ww_dip, wh_dip = int(round(ww / scale)), int(round(wh / scale))

    is_laptop = False
    try:
        import win32com.client
        cs = win32com.client.GetObject("winmgmts:\\\\.\\root\\cimv2").Win32_ComputerSystem
        is_laptop = int(cs.PCSystemType) in (2, 3, 8)  # Mobile / Tablet / Maximum
    except Exception:
        pass
    # 显示器等级：逻辑分辨率 >=1600x900 或物理 >=2560x1440 视为高级显示器
    monitor = "high" if (ww_dip >= 1600 and wh_dip >= 900) or (ww >= 2560 and wh >= 1440) else "standard"
    return is_laptop, monitor, ww_dip, wh_dip, scale, wx, wy, ww, wh


def _default_window_size(prof):
    """笔记本默认 1120px；台式按显示器等级放大；始终不低于最小尺寸。"""
    is_laptop, monitor, ww_dip, wh_dip, _scale, *_rest = prof
    avail_w = max(MIN_WIN_W, ww_dip - 32)
    avail_h = max(MIN_WIN_H, wh_dip - 72)
    if is_laptop:
        target_w, target_h = 1120, 700
    elif monitor == "high":
        target_w, target_h = 1480, 920
    else:
        target_w, target_h = 1280, 820
    return int(min(avail_w, max(MIN_WIN_W, target_w))), int(min(avail_h, max(MIN_WIN_H, target_h)))


def launch_desktop():
    """本地服务 + 单窗口常驻托盘：关窗只收起窗口，右键退出才结束进程。"""
    global BROWSER_PROC, HTTP_SERVER
    boot_log("launch_desktop start")
    from werkzeug.serving import make_server
    app = create_app()
    server = make_server("127.0.0.1", 0, app, threaded=True)
    HTTP_SERVER = server
    port = server.server_port
    threading.Thread(target=server.serve_forever, name="flask", daemon=True).start()
    url = "http://127.0.0.1:%d/" % port
    boot_log("local service ready: %s" % url)
    try:
        browser = find_browser()
        boot_log("browser found: %s" % browser)
    except Exception as e:
        boot_log("browser not found: %s" % e)
        try:
            server.shutdown()
        except Exception:
            pass
        raise SystemExit(str(e))
    ico_path = resource_path("app_icon.ico")
    tray_stop = threading.Event()
    win_stop = threading.Event()
    proc_box = [None]
    profile_box = [None]

    def open_window():
        global BROWSER_PROC
        if proc_box[0] is not None and proc_box[0].poll() is None:
            if _show_app_window(proc_box[0]):
                return
        import v76_service
        prof = _device_profile()
        is_laptop, monitor, ww_dip, wh_dip, scale, wx, wy, ww, wh = prof
        avail_w = max(MIN_WIN_W, ww_dip - 32)
        avail_h = max(MIN_WIN_H, wh_dip - 72)
        win_w, win_h = _default_window_size(prof)
        try:
            ws = (v76_service.get_service().get_ui_state().get("state") or {}).get("win_size")
            if isinstance(ws, list) and len(ws) == 2:
                w0, h0 = int(ws[0]), int(ws[1])
                if w0 >= MIN_WIN_W and h0 >= MIN_WIN_H:
                    win_w = max(MIN_WIN_W, min(avail_w, w0))
                    win_h = max(MIN_WIN_H, min(avail_h, h0))
        except Exception:
            pass
        boot_log("window profile laptop=%s monitor=%s screen=%dx%d size=%dx%d" % (
            is_laptop, monitor, ww_dip, wh_dip, win_w, win_h))
        px = wx + max(0, (ww - int(round(win_w * scale))) // 2)
        py = wy + max(0, (wh - int(round(win_h * scale))) // 2)
        profile = tempfile.mkdtemp(prefix="kendu_ui_")
        profile_box[0] = profile
        args = [
            browser, "--app=" + url, "--user-data-dir=" + profile,
            "--no-first-run", "--no-default-browser-check", "--disable-extensions",
            "--disable-background-networking", "--disable-sync",
            "--high-dpi-support=1", "--force-color-profile=srgb",
            "--window-size=%d,%d" % (win_w, win_h),
            "--window-position=%d,%d" % (px, py),
            "--lang=zh-CN",
        ]
        if abs(scale - 1.0) > 0.01:
            args.insert(1, "--force-device-scale-factor=%s" % ("%.2f" % scale).rstrip("0").rstrip("."))
        try:
            v76_service.get_service()
            with app.test_client() as _c:
                _c.get("/")
                _c.get("/assets/app7.css")
                _c.get("/assets/logo-app.svg")
        except Exception:
            pass
        proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        proc_box[0] = proc
        BROWSER_PROC = proc
        win_stop.clear()
        boot_log("window launched pid=%d size=%dx%d" % (proc.pid, win_w, win_h))
        threading.Thread(target=_set_window_icon, args=(proc, ico_path), daemon=True).start()
        threading.Thread(target=_enforce_min_window, args=(proc, win_stop), daemon=True).start()

    def quit_app():
        tray_stop.set()
        win_stop.set()
        _shutdown_desktop(proc_box[0], server)
        if profile_box[0]:
            shutil.rmtree(profile_box[0], ignore_errors=True)

    try:
        import tray
        tray.start_tray(None, ico_path, tray_stop, on_exit=quit_app, on_show=open_window)
    except Exception:
        pass
    open_window()
    try:
        while not tray_stop.is_set():
            p = proc_box[0]
            if p is not None and p.poll() is not None:
                boot_log("window closed -> stay in tray")
                win_stop.set()
                proc_box[0] = None
                BROWSER_PROC = None
                if profile_box[0]:
                    shutil.rmtree(profile_box[0], ignore_errors=True)
                    profile_box[0] = None
                continue
            tray_stop.wait(0.3)
    except KeyboardInterrupt:
        pass
    finally:
        quit_app()


def run_selftest(out_dir, max_count=2):
    os.makedirs(out_dir, exist_ok=True)
    cfg = PRESETS[DEFAULT_PRESET]
    out = os.path.join(out_dir, "selftest_山东环境检测.xlsx")
    logs = []

    def log(s):
        logs.append(str(s))
        print(s, flush=True)
    t0 = time.time()
    task = CollectTask("山东省", cfg["keywords"], cfg["exclude_keywords"], True, DEFAULT_PRESET,
                       only_valid=True, output_path=out, max_count=max_count, workers=12, log_cb=log)
    res = {"ok": False}
    try:
        res = task.run()
    except Exception as e:
        res = {"ok": False, "error": str(e), "trace": traceback.format_exc()}
    res["seconds"] = round(time.time() - t0, 1)
    res["logs"] = logs
    res["output_exists"] = os.path.isfile(out)
    with open(os.path.join(out_dir, "selftest_result.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    return 0 if res.get("ok") and not res.get("cancelled") and res.get("output_exists") else 2


def main():
    if "--scheduled" in sys.argv:
        sys.exit(monitor.run_scheduled())
    if "--serve" in sys.argv:
        port = 8765
        for i, a in enumerate(sys.argv):
            if a == "--port" and i + 1 < len(sys.argv):
                port = int(sys.argv[i + 1])
        app = create_app()
        app.run(host="127.0.0.1", port=port, threaded=True, debug=False)
        return
    if "--selftest" in sys.argv:
        i = sys.argv.index("--selftest")
        out_dir = sys.argv[i + 1] if len(sys.argv) > i + 1 else os.path.join(os.getcwd(), "_selftest")
        n = 2
        if "--max" in sys.argv:
            try:
                n = int(sys.argv[sys.argv.index("--max") + 1])
            except Exception:
                pass
        sys.exit(run_selftest(out_dir, n))
    launch_desktop()


if __name__ == "__main__":
    try:
        if "--diag" in sys.argv:
            import platform
            boot_alert("肯度助手 · 启动诊断",
                       "版本：%s\n系统：%s\n程序：%s\n临时目录：%s\n启动日志：%s\n\n"
                       "若程序无法启动，请将以上信息、启动日志末段与杀毒软件拦截记录一并反馈。"
                       % (VERSION, platform.platform(), sys.executable, tempfile.gettempdir(), STARTUP_LOG))
        else:
            main()
    except SystemExit:
        raise
    except Exception:
        import traceback
        boot_alert("肯度助手启动失败", traceback.format_exc())
        raise
