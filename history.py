# -*- coding: utf-8 -*-
"""任务历史记录存储。"""
import json
import os
import time
import uuid

MAX_RECORDS = 200


def data_dir():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "肯度网工作助手")


def history_path():
    return os.path.join(data_dir(), "history.json")


def load_history():
    try:
        with open(history_path(), encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, list):
                return data
    except Exception:
        pass
    return []


def save_history(records):
    p = history_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(records[:MAX_RECORDS], f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def add_history(record):
    rec = dict(record)
    rec.setdefault("id", uuid.uuid4().hex[:12])
    rec.setdefault("time", time.strftime("%Y-%m-%d %H:%M:%S"))
    rec.setdefault("site", "cnca")
    recs = load_history()
    recs.insert(0, rec)
    save_history(recs)
    return rec


def delete_history(rec_id):
    recs = [r for r in load_history() if r.get("id") != rec_id]
    save_history(recs)


def clear_history():
    save_history([])


def update_history_output(rec_id, output):
    recs = load_history()
    changed = False
    for r in recs:
        if r.get("id") == rec_id:
            r["output"] = output
            changed = True
            break
    if changed:
        save_history(recs)
