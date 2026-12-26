# -*- coding: utf-8 -*-
"""肯度助手一键质量门禁：语法编译 → 静态检查 → 前端语法 → 全量回归。"""
import argparse
import os
import py_compile
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable


def run(cmd, label, cwd=HERE):
    print("[check] %s ..." % label, flush=True)
    r = subprocess.run(cmd, cwd=cwd)
    if r.returncode:
        raise SystemExit("[check] FAILED: %s (exit %d)" % (label, r.returncode))
    print("[check] OK: %s" % label, flush=True)


def compile_all():
    files = []
    for root, dirs, names in os.walk(HERE):
        dirs[:] = [d for d in dirs if d not in (".git", "dist", "build", "__pycache__", "_backups")]
        for n in names:
            if n.endswith(".py"):
                files.append(os.path.join(root, n))
    for p in sorted(files):
        py_compile.compile(p, doraise=True)
    print("[check] OK: py_compile (%d files)" % len(files), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-tests", action="store_true", help="跳过 Playwright 全量回归")
    ap.add_argument("--boundary", action="store_true", help="追加执行边界测试套件")
    args = ap.parse_args()
    t0 = time.time()
    compile_all()
    run([PY, "-m", "ruff", "check"], "ruff 静态检查")
    node = shutil.which("node")
    if node:
        run([node, "--check", os.path.join(HERE, "webui", "app7.js")], "前端 JS 语法")
    if not args.skip_tests:
        # 回归使用独立临时数据目录，避免污染用户真实配置与历史
        test_data = tempfile.mkdtemp(prefix="kdzs_regress_data_")
        env = os.environ.copy()
        env["KDZS_DATA_DIR"] = test_data
        os.environ["KDZS_DATA_DIR"] = test_data
        srv = None
        if not env.get("BASE"):
            # 自动起本地服务，保证一键全量回归无需手工预启动
            from werkzeug.serving import make_server
            sys.path.insert(0, HERE)
            from app_web import create_app
            srv = make_server("127.0.0.1", 0, create_app(), threaded=True)
            env["BASE"] = "http://127.0.0.1:%d" % srv.server_port
            import threading
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            print("[check] 临时回归服务: %s" % env["BASE"], flush=True)
        print("[check] 全量回归测试 ...", flush=True)
        r = subprocess.run([PY, os.path.join(HERE, "tests_v76_regression.py")], cwd=HERE, env=env)
        try:
            srv.shutdown()
        except Exception:
            pass
        os.environ.pop("KDZS_DATA_DIR", None)
        shutil.rmtree(test_data, ignore_errors=True)
        if r.returncode:
            raise SystemExit("[check] FAILED: 全量回归测试 (exit %d)" % r.returncode)
        print("[check] OK: 全量回归测试", flush=True)
    if args.boundary:
        run([PY, os.path.join(HERE, "tests_boundary.py")], "边界测试套件")
        run([PY, os.path.join(HERE, "tests_force_update.py")], "覆盖脚本边界测试")
    print("[check] 全部通过，耗时 %.1fs" % (time.time() - t0), flush=True)


if __name__ == "__main__":
    main()
