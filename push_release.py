# -*- coding: utf-8 -*-
"""把最新 exe 与切片发布到独立 release 分支（每次强制覆盖，git 历史不累积二进制）。"""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REMOTES = [
    "https://gitee.com/kenduzhushou/kenduzhushou.git",
    "https://github.com/77EvenChan/kdzs.git",
]
ENV = os.environ.copy()
ENV["GIT_TERMINAL_PROMPT"] = "0"


def run(cmd, cwd=HERE):
    print("[release] %s" % " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=cwd, env=ENV, check=True)


def main():
    rel = os.path.join(HERE, "release")
    exe = os.path.join(rel, "kdzs.exe")
    ver = os.path.join(HERE, "version.json")
    if not os.path.isfile(exe) or not os.path.isfile(ver):
        raise SystemExit("请先运行 build.py 生成 release/kdzs.exe 与 version.json")
    tmp = tempfile.mkdtemp(prefix="kdzs_release_")
    try:
        run(["git", "worktree", "add", "--detach", tmp, "HEAD"])
        subprocess.run(["git", "branch", "-D", "release"], cwd=HERE,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        run(["git", "checkout", "--orphan", "release"], cwd=tmp)
        run(["git", "rm", "-rf", "."], cwd=tmp)
        # 清空后再复制，保证发布分支只有当前版本的 exe / 切片 / version.json
        dst = os.path.join(tmp, "release")
        os.makedirs(os.path.join(dst, "chunks"), exist_ok=True)
        shutil.copyfile(exe, os.path.join(dst, "kdzs.exe"))
        for n in os.listdir(os.path.join(rel, "chunks")):
            shutil.copyfile(os.path.join(rel, "chunks", n), os.path.join(dst, "chunks", n))
        shutil.copyfile(ver, os.path.join(tmp, "version.json"))
        with open(ver, encoding="utf-8") as f:
            version = f.read().split('"version": "')[1].split('"')[0]
        run(["git", "add", "-A"], cwd=tmp)
        run(["git", "-c", "credential.helper=manager", "commit", "-q", "-m", "release: " + version], cwd=tmp)
        for remote in REMOTES:
            run(["git", "-c", "http.proxy=", "-c", "https.proxy=",
                 "-c", "credential.helper=manager", "push", "--force", remote, "release"], cwd=tmp)
        print("[release] 已发布 %s 到独立 release 分支" % version, flush=True)
    finally:
        subprocess.run(["git", "worktree", "remove", "--force", tmp], cwd=HERE,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
