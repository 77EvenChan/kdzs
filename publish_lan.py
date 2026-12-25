# -*- coding: utf-8 -*-
"""把最新版单 exe 与 version.json 推送到公司局域网共享文件夹（备用更新源）。"""
import argparse
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
EXE = r"P:\工作专用\肯度助手.exe"
VERSION_JSON = os.path.join(HERE, "version.json")


def main():
    ap = argparse.ArgumentParser(description="发布局域网备用更新源")
    ap.add_argument("--dir", required=True, help=r"共享文件夹，如 \\192.168.1.10\share\kdzs")
    args = ap.parse_args()
    target = args.dir.strip().rstrip("/\\")
    if not target or not os.path.isdir(target):
        raise SystemExit("目录不可访问：%s" % target)
    exe = EXE if os.path.isfile(EXE) else os.path.join(HERE, "dist", "肯度助手.exe")
    if not os.path.isfile(exe):
        raise SystemExit("未找到主程序：%s" % exe)
    os.makedirs(target, exist_ok=True)
    shutil.copyfile(exe, os.path.join(target, "kdzs.exe"))
    shutil.copyfile(VERSION_JSON, os.path.join(target, "version.json"))
    info = json.load(open(VERSION_JSON, encoding="utf-8"))
    print("[lan] 已推送 %s 到 %s（%s, %d bytes）" % (
        info.get("version"), target, time.strftime("%Y-%m-%d %H:%M:%S"), os.path.getsize(exe)))


if __name__ == "__main__":
    main()
