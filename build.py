# -*- coding: utf-8 -*-
"""构建肯度助手单 exe、Gitee 分片与 GitHub/局域网更新清单（无安装程序）。"""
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
VERSION = "v1.3.2"
NOTES = "更新器运行时目录隔离与重启重试，修复找不到 python313.dll"
GITEE_BASE = "https://gitee.com/kenduzhushou/kenduzhushou/raw/main"
GITHUB_BASE = "https://raw.githubusercontent.com/77EvenChan/kdzs/main"
GITEE_RELEASE = "https://gitee.com/kenduzhushou/kenduzhushou/raw/release"
GITHUB_RELEASE = "https://raw.githubusercontent.com/77EvenChan/kdzs/release"
CHUNK_SIZE = 8 * 1024 * 1024  # Gitee 公开仓库单文件 9MB 以内可匿名下载


def pick_python():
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
    chunks_dir = os.path.join(rel, "chunks")
    os.makedirs(chunks_dir, exist_ok=True)
    for n in os.listdir(chunks_dir):
        os.remove(os.path.join(chunks_dir, n))
    dst = os.path.join(rel, "kdzs.exe")
    shutil.copyfile(exe_path, dst)
    # Gitee 公开仓库大文件匿名下载会 403，按 8MB 分片托管，客户端合并后校验 SHA256
    chunks = []
    with open(dst, "rb") as f:
        idx = 1
        while True:
            data = f.read(CHUNK_SIZE)
            if not data:
                break
            cname = "kdzs.exe.part%02d" % idx
            with open(os.path.join(chunks_dir, cname), "wb") as cf:
                cf.write(data)
            chunks.append(GITEE_RELEASE + "/release/chunks/" + cname)
            idx += 1
    info = {
        "version": VERSION,
        "force": True,
        "notes": NOTES,
        # 二进制只放在独立 release 分支（每次强制覆盖，不累积历史）；
        # main 仅保留轻量 version.json，老客户端照常读取 main/version.json 后跳到 release 分支下载
        "url": GITHUB_RELEASE + "/release/kdzs.exe",
        "gitee_url": GITEE_RELEASE + "/release/kdzs.exe",
        "chunks": chunks,
        "sha256": sha256_file(dst),
        "size": os.path.getsize(dst),
        "filename": "kdzs.exe",
        "published_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    with open(os.path.join(HERE, "version.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(info, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print("[build] version.json %s · %d bytes · %d chunks" % (VERSION, info["size"], len(chunks)), flush=True)


def sign_exe(path):
    """存在代码签名证书时自动做 Authenticode SHA256 签名（无证书则跳过）。

    2023-06 后新证书私钥必须存于硬件令牌/HSM/云签名，无法导出 .pfx：
    - 硬件令牌/云签名：设置 KDZS_SIGN_THUMB=<证书指纹> 后运行 build.py
    - 旧版 .pfx：放入 sign_cert.pfx 或设置 KDZS_SIGN_PFX
    """
    stamp = os.environ.get("KDZS_SIGN_TS", "http://timestamp.digicert.com")
    cmd = ["signtool", "sign", "/tr", stamp, "/td", "sha256", "/fd", "sha256"]
    thumb = os.environ.get("KDZS_SIGN_THUMB", "").strip()
    pfx = os.environ.get("KDZS_SIGN_PFX") or os.path.join(HERE, "sign_cert.pfx")
    if thumb:
        cmd += ["/sha1", thumb]
    elif os.path.isfile(pfx):
        cmd += ["/f", pfx]
        pwd = os.environ.get("KDZS_SIGN_PWD", "")
        if pwd:
            cmd += ["/p", pwd]
    else:
        print("[build] 未配置代码签名证书，跳过签名（需 OV/EV 证书或 360 白名单）", flush=True)
        return
    cmd.append(path)
    run(cmd, "Authenticode 数字签名")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-check", action="store_true")
    args = ap.parse_args()
    if not args.skip_check:
        run([PY, os.path.join(HERE, "check.py")], "质量门禁")
    run([PY, "-m", "PyInstaller", "--clean", "--noconfirm", "肯度网工作助手.spec"], "打包单 exe")
    exe = os.path.join(HERE, "dist", "肯度助手.exe")
    out = os.path.join(OUT_ROOT, "肯度助手.exe")
    sign_exe(exe)
    shutil.copyfile(exe, out)
    print("[build] OUT: %s" % out, flush=True)
    write_version(exe)


if __name__ == "__main__":
    main()
