# -*- coding: utf-8 -*-
"""发布更新源：把最新安装包复制到局域网发布目录并生成 version.json。

用法（在项目目录下）：
  python publish_release.py                         # 默认发布到 P:/工作专用/release
  python publish_release.py --out D:\\share\\kendu --notes "修复数量口径"
  python publish_release.py --base-url http://192.168.1.10:8765

然后把发布目录用 serve_release.py（或 python -m http.server 8765 --bind 0.0.0.0）共享出去，
在客户端「设置 → 更新源」填入 http://<本机局域网IP>:8765 即可自动检查并拉取更新。
"""
import argparse
import hashlib
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
try:
    from v76_service import VERSION
except Exception:
    VERSION = "v1.0.0"


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", default=os.path.join(HERE, "dist", "肯度助手_v1.0.0_安装程序.exe"))
    ap.add_argument("--out", default=r"P:\工作专用\release")
    ap.add_argument("--version", default=VERSION)
    ap.add_argument("--notes", default="功能优化与问题修复")
    ap.add_argument("--base-url", default="")
    args = ap.parse_args()

    if not os.path.isfile(args.exe):
        print("ERROR: 安装包不存在:", args.exe)
        sys.exit(1)
    os.makedirs(args.out, exist_ok=True)
    name = os.path.basename(args.exe)
    dst = os.path.join(args.out, name)
    shutil.copy2(args.exe, dst)
    digest = sha256_file(dst)
    size = os.path.getsize(dst)
    url = (args.base_url.rstrip("/") + "/" + name) if args.base_url else name
    manifest = {
        "version": args.version,
        "notes": args.notes,
        "url": url,
        "sha256": digest,
        "size": size,
        "filename": name,
        "published_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    mpath = os.path.join(args.out, "version.json")
    with open(mpath, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    bat = os.path.join(args.out, "启动局域网更新服务.bat")
    with open(bat, "w", encoding="gbk") as f:
        f.write("@echo off\r\nchcp 65001 >nul\r\n"
                "echo 局域网更新服务已启动，局域网内终端可访问本机 8765 端口\r\n"
                "python -m http.server 8765 --bind 0.0.0.0\r\npause\r\n")
    readme = os.path.join(args.out, "README.txt")
    with open(readme, "w", encoding="utf-8") as f:
        f.write("肯度助手 局域网更新源\n"
                "==========================\n"
                "1) 双击「启动局域网更新服务.bat」，或在命令行运行：\n"
                "   python -m http.server 8765 --bind 0.0.0.0\n"
                "2) 防火墙放行 8765 端口，告知局域网用户本机 IP，例如 http://192.168.1.10:8765\n"
                "3) 客户端：设置 → 更新源 → 填入该地址并保存 → 检查新版本 → 一键更新\n"
                "4) 每次发布新版本：提升源码 VERSION → 重新打包 → 运行 publish_release.py\n"
                "   客户端启动会自动检查；更新时只替换 exe，data 目录（话术/历史/词库）保留。\n")
    print("RELEASE_OK", json.dumps(manifest, ensure_ascii=False))
    print("FILES:", dst, mpath, bat, readme, sep="\n  ")


if __name__ == "__main__":
    main()
