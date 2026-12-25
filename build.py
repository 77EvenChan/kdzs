# -*- coding: utf-8 -*-
"""构建肯度助手单 exe 与 GitHub 更新清单（无安装程序，唯一风格与命名）。"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_ROOT = r"P:\工作专用"
VERSION = "v1.0.3"
NOTES = "超链接与网址拆分、浅色拨打提示修复、Win10启动加固、密码校验与按钮间距、开关与窗口记忆、设置页对齐"
UPDATE_URL = "https://raw.githubusercontent.com/77EvenChan/kdzs/main"


def pick_python():
    """优先使用安装了 PyInstaller 的解释器，避免误用精简版运行时。"""
    try:
        import PyInstaller  # noqa: F401
        return sys.executable
    except Exception:
        pass
    cand = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Python", "Python313", "python.exe")
    return cand if os.path.isfile(cand) else sys.executable


PY = pick_python()


def run(cmd, label=None):
    print("[build] %s" % (label or " ".join(cmd)), flush=True)
    r = subprocess.run(cmd, cwd=HERE)
    if r.returncode:
        raise SystemExit("[build] FAILED: %s (exit %d)" % (label or " ".join(cmd), r.returncode))


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def write_version(exe_path):
    rel = os.path.join(HERE, "release")
    os.makedirs(rel, exist_ok=True)
    dst = os.path.join(rel, "kdzs.exe")
    shutil.copyfile(exe_path, dst)
    info = {
        "version": VERSION,
        "notes": NOTES,
        "url": UPDATE_URL + "/release/kdzs.exe",
        "sha256": sha256_file(dst),
        "size": os.path.getsize(dst),
        "filename": "kdzs.exe",
        "published_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    p = os.path.join(HERE, "version.json")
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        json.dump(info, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print("[build] release/kdzs.exe + version.json (%s, %d bytes)" % (VERSION, info["size"]), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-check", action="store_true")
    args = ap.parse_args()
    if not args.skip_check:
        run([PY, os.path.join(HERE, "check.py")], "质量门禁")
    run([PY, "-m", "PyInstaller", "--clean", "--noconfirm", "肯度网工作助手.spec"], "打包单 exe")
    exe = os.path.join(HERE, "dist", "肯度助手.exe")
    out = os.path.join(OUT_ROOT, "肯度助手.exe")
    shutil.copyfile(exe, out)
    print("[build] OUT: %s" % out, flush=True)
    write_version(exe)


if __name__ == "__main__":
    main()
