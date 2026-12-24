# -*- coding: utf-8 -*-
"""构建风格 A（白蓝小圆角）与风格 B（macOS 原生）两个独立 exe，以及风格 A 安装程序。"""
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
WEBUI = os.path.join(HERE, "webui")


def run(cmd):
    r = subprocess.run(cmd, cwd=HERE)
    if r.returncode:
        raise SystemExit("build failed: %s" % " ".join(cmd))


def main():
    for style, out in (
        ("a", r"P:\工作专用\肯度助手_风格A.exe"),
        ("b", r"P:\工作专用\肯度助手_风格B_macOS.exe"),
    ):
        shutil.copyfile(os.path.join(WEBUI, "style_%s.css" % style), os.path.join(WEBUI, "app7.css"))
        run([PY, "-m", "PyInstaller", "--clean", "--noconfirm", "肯度网工作助手.spec"])
        shutil.copyfile(os.path.join(HERE, "dist", "肯度助手.exe"), out)
        print("BUILT:", out)
    shutil.copyfile(os.path.join(WEBUI, "style_a.css"), os.path.join(WEBUI, "app7.css"))
    run([PY, "-m", "PyInstaller", "--clean", "--noconfirm", "installer.spec"])
    shutil.copyfile(os.path.join(HERE, "dist", "肯度助手_v1.0.0_安装程序.exe"),
                    r"P:\工作专用\肯度助手_v1.0.0_安装程序.exe")
    print("BUILT: installer (style A)")


if __name__ == "__main__":
    main()
