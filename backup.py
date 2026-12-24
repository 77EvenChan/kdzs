# -*- coding: utf-8 -*-
"""肯度助手用户数据备份与回滚（设置、话术、词库、历史、密码库）。"""
import argparse
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import v76_service  # noqa: E402

BACKUP_ROOT = os.path.join(HERE, "_backups")
KEEP = 10


def data_dirs():
    out = []
    d1 = v76_service.default_data_dir()
    if os.path.isdir(d1):
        out.append(d1)
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    d2 = os.path.join(base, "肯度网工作助手")
    if os.path.isdir(d2) and os.path.abspath(d2) != os.path.abspath(d1):
        out.append(d2)
    return out


def prune():
    if not os.path.isdir(BACKUP_ROOT):
        return
    items = sorted((os.path.join(BACKUP_ROOT, n) for n in os.listdir(BACKUP_ROOT)), key=os.path.getmtime)
    for p in items[:-KEEP]:
        shutil.rmtree(p, ignore_errors=True)


def do_backup():
    dirs = data_dirs()
    if not dirs:
        print("[backup] 未找到用户数据目录，无需备份")
        return
    stamp = time.strftime("%Y%m%d_%H%M%S")
    target = os.path.join(BACKUP_ROOT, stamp)
    os.makedirs(target, exist_ok=True)
    for i, d in enumerate(dirs):
        name = "data" if i == 0 else "legacy_%d" % i
        shutil.copytree(d, os.path.join(target, name), dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", "*.tmp"))
    prune()
    print("[backup] 已备份到 %s" % target)
    return target


def do_restore(src):
    src = os.path.abspath(src)
    if not os.path.isdir(src):
        raise SystemExit("[backup] 备份目录不存在: %s" % src)
    dirs = data_dirs()
    if not dirs:
        raise SystemExit("[backup] 未找到当前用户数据目录")
    do_backup()
    mapping = [(os.path.join(src, "data"), dirs[0])]
    if len(dirs) > 1 and os.path.isdir(os.path.join(src, "legacy_1")):
        mapping.append((os.path.join(src, "legacy_1"), dirs[1]))
    for s, d in mapping:
        if os.path.isdir(s):
            shutil.copytree(s, d, dirs_exist_ok=True)
            print("[backup] 已回滚 %s -> %s" % (s, d))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--restore", metavar="BACKUP_DIR", help="从指定备份目录回滚")
    args = ap.parse_args()
    if args.restore:
        do_restore(args.restore)
    else:
        do_backup()


if __name__ == "__main__":
    main()
