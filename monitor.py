# -*- coding: utf-8 -*-
"""定时增量监控：保存监控配置、后台执行、维护基线、通过 Windows 计划任务每日运行。"""
import json
import os
import subprocess
import time
from datetime import datetime

import exporter
import history as history_mod
from datasources import get_site

TASK_NAME = "肯度网工作助手-每日增量监控"
LEGACY_TASK_NAME = "检测机构采集助手-每日增量监控"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def _base_dir():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "肯度网工作助手")


def config_path():
    return os.path.join(_base_dir(), "monitor_config.json")


def baseline_path():
    return os.path.join(_base_dir(), "monitor_baseline.json")


def monitor_log_path():
    return os.path.join(_base_dir(), "monitor_log.txt")


def load_config():
    try:
        with open(config_path(), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def save_config(cfg):
    os.makedirs(_base_dir(), exist_ok=True)
    tmp = config_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=1)
    os.replace(tmp, config_path())


def load_baseline():
    try:
        with open(baseline_path(), encoding="utf-8") as f:
            d = json.load(f)
            if isinstance(d, dict):
                return d
    except Exception:
        pass
    return {}


def save_baseline(d):
    os.makedirs(_base_dir(), exist_ok=True)
    tmp = baseline_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, baseline_path())


def _log(msg):
    line = "[%s] %s" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        os.makedirs(_base_dir(), exist_ok=True)
        with open(monitor_log_path(), "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    try:
        print(line, flush=True)
    except Exception:
        pass


def run_scheduled():
    """由 `exe --scheduled` 调用：按配置逐省采集，只导出新增符合条件机构。"""
    cfg = load_config()
    if not cfg or not cfg.get("jobs"):
        _log("定时监控未配置任务，跳过。")
        return 2
    export_dir = cfg.get("export_dir") or os.path.join(os.path.expanduser("~"), "Desktop", "肯度网工作助手采集结果")
    os.makedirs(export_dir, exist_ok=True)
    baseline = load_baseline()
    _log("定时增量监控开始：%d 个省份任务。" % len(cfg["jobs"]))
    new_files = []
    for idx, job in enumerate(cfg["jobs"], 1):
        province = job.get("province", "")
        if not province:
            continue
        _log("(%d/%d) 采集 %s%s ..." % (idx, len(cfg["jobs"]), province,
                                       (" / " + job.get("city", "")) if job.get("city") else ""))
        site = get_site(job.get("site_id") or cfg.get("site_id") or "cnca")
        try:
            task = site.create_task(
                province=province,
                keywords=job.get("keywords") or [],
                exclude_keywords=job.get("exclude") or [],
                filtering=bool(job.get("filtering", True)),
                preset_name=job.get("preset") or "环境检测（默认）",
                only_valid=bool(job.get("only_valid", True)),
                output_path="",
                max_count=0,
                workers=12,
                log_cb=lambda s: _log("    " + str(s)),
                auto_export=False,
                export_columns=cfg.get("export_columns"),
                split_city=bool(cfg.get("split_city", False)),
                city=job.get("city") or "",
                county=job.get("county") or "",
                and_keywords=job.get("and_keywords") or [],
                not_keywords=job.get("not_keywords") or [],
                site_id=job.get("site_id") or cfg.get("site_id") or "cnca",
            )
            res = task.run()
            if res.get("cancelled"):
                _log("采集被中断，跳过。")
                continue
            results = list(task.results)
            prev = set(baseline.get(province) or [])
            cur_ids = {str(r.get("certId", "")) for r in results}
            new_rows = [r for r in results if str(r.get("certId", "")) not in prev]
            if new_rows:
                stamp = datetime.now().strftime("%Y%m%d_%H%M")
                out = os.path.join(export_dir, "增量监控_%s_%s.xlsx" % (province.replace("省", ""), stamp))
                try:
                    exporter.export_selected(
                        out, province, job.get("preset") or "环境检测（默认）",
                        job.get("keywords") or [], new_rows,
                        columns=cfg.get("export_columns"),
                        split_city=bool(cfg.get("split_city", False)),
                        title="定时增量监控 · 新增符合条件机构",
                        region_text="/".join([x for x in (job.get("city"), job.get("county")) if x]),
                        only_valid=bool(job.get("only_valid", True)),
                    )
                except Exception as e:
                    # 导出失败时不推进基线，下次监控仍会重试导出这批新增
                    _log("增量导出失败，保留基线待下次重试：%s" % str(e)[:160])
                    continue
                baseline[province] = sorted(prev | cur_ids)
                new_files.append(out)
                _log("发现新增 %d 家，已导出：%s" % (len(new_rows), out))
                try:
                    history_mod.add_history({
                        "type": "定时增量监控",
                        "site": job.get("site_id") or "cnca",
                        "province": province,
                        "city": job.get("city") or "",
                        "county": job.get("county") or "",
                        "preset": job.get("preset") or "",
                        "keywords": job.get("keywords") or [],
                        "and_keywords": job.get("and_keywords") or [],
                        "not_keywords": job.get("not_keywords") or [],
                        "only_valid": bool(job.get("only_valid", True)),
                        "max_count": 0,
                        "auto_export": True,
                        "scanned": res.get("scanned", 0),
                        "hits": len(new_rows),
                        "failed": res.get("failed", 0),
                        "status": "定时增量",
                        "output": out,
                        "duration": "",
                    })
                except Exception:
                    pass
            else:
                baseline[province] = sorted(prev | cur_ids)
                _log("无新增符合条件机构（当前符合条件共 %d 家）。" % len(results))
        except Exception as e:
            _log("任务异常：%s" % str(e)[:200])
    save_baseline(baseline)
    _log("定时增量监控结束，新增文件 %d 个。" % len(new_files))
    return 0


def create_task(time_str, exe_cmd):
    """创建/更新 Windows 每日计划任务。返回 (成功, 输出信息)。"""
    try:
        subprocess.run(["schtasks", "/Delete", "/TN", LEGACY_TASK_NAME, "/F"],
                       capture_output=True, timeout=15, creationflags=NO_WINDOW)
    except Exception:
        pass
    try:
        p = subprocess.run(
            ["schtasks", "/Create", "/F", "/SC", "DAILY", "/ST", time_str, "/TN", TASK_NAME, "/TR", exe_cmd],
            capture_output=True, timeout=30, creationflags=NO_WINDOW,
        )
        out = (p.stdout or b"") + (p.stderr or b"")
        text = out.decode("gbk", errors="ignore") or out.decode("utf-8", errors="ignore")
        return p.returncode == 0, text.strip()
    except Exception as e:
        return False, str(e)


def delete_task():
    try:
        p = subprocess.run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"],
                           capture_output=True, timeout=20, creationflags=NO_WINDOW)
        out = (p.stdout or b"") + (p.stderr or b"")
        text = out.decode("gbk", errors="ignore") or out.decode("utf-8", errors="ignore")
        return p.returncode == 0, text.strip()
    except Exception as e:
        return False, str(e)


def query_task():
    for name in (TASK_NAME, LEGACY_TASK_NAME):
        try:
            p = subprocess.run(["schtasks", "/Query", "/TN", name],
                               capture_output=True, timeout=15, creationflags=NO_WINDOW)
            if p.returncode == 0:
                return True
        except Exception:
            return False
    return False
