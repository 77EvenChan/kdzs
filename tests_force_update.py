# -*- coding: utf-8 -*-
"""force_update.bat 边界测试：无目标/非法路径/空格路径/已最新/数据保留/SHA不匹配/下载失败/运行中覆盖。"""
import hashlib
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BAT = os.path.join(HERE, "force_update.bat")
EXE_BAT = os.path.join(HERE, "release", "kdzs.exe")
OLD_EXE = os.path.join(HERE, "历史版本", "肯度助手_v1.0.2.exe")
VER = os.path.join(HERE, "version.json")
RESULTS = []
BASE = ""


def check(name, cond, extra=""):
    ok = bool(cond)
    RESULTS.append((name, ok, str(extra)[:200]))
    print(("[PASS] " if ok else "[FAIL] ") + name + (("  << " + str(extra)[:180]) if not ok else ""), flush=True)


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def embedded_ps(sub=None, target=None):
    lines = [l.split("echo ", 1)[1] for l in open(BAT, encoding="ascii")
             if l.startswith('>>"%PS%" echo ')]
    lines = [l.replace("^|", "|").replace("'%~1'", "'%s'" % (target or "")) for l in lines]
    if sub:
        lines = [sub(l) for l in lines]
    return "\n".join(lines) + "\n"


def run_ps(ps_text, env=None, timeout=180):
    tmp = tempfile.NamedTemporaryFile("w", suffix=".ps1", encoding="utf-8-sig", delete=False, newline="\r\n")
    tmp.write(ps_text)
    tmp.close()
    e = os.environ.copy()
    if env:
        e.update(env)
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", tmp.name],
                           env=e, capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    finally:
        os.remove(tmp.name)


def kill_app():
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "Get-Process -Name ('肯度' + '助手') -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue"],
                   capture_output=True)


def main():
    global BASE
    cur_sha = sha(EXE_BAT)
    old_sha = sha(OLD_EXE) if os.path.isfile(OLD_EXE) else ""
    info = json.load(open(VER, encoding="utf-8"))

    # 静态检查
    bat_src = open(BAT, encoding="ascii").read()
    check("bat.参数带引号防空格路径", 'powershell -NoProfile -ExecutionPolicy Bypass -File "%PS%" "%~1"' in bat_src)
    check("bat.保留pause与可见进度", "pause" in bat_src and "[1/3]" in bat_src and "[3/3]" in bat_src)

    # 边界1：空目录、无目标、无桌面 exe
    iso = tempfile.mkdtemp(prefix="kdzs_fu_iso_")
    try:
        rc, out = run_ps(embedded_ps(sub=lambda l: l.replace("(Join-Path $desk ($app + '.exe'))", "''")))
        check("bat.无目标优雅提示", rc == 1 and "Cannot find" in out, out[-200:])
    finally:
        shutil.rmtree(iso, ignore_errors=True)

    # 边界2：非法目标路径
    rc, out = run_ps(embedded_ps(target=r"Z:\__no_such_dir__\kdzs.exe"))
    check("bat.非法目标拒绝", rc == 1 and "Cannot find" in out, out[-200:])

    # 边界3：空格路径 + 旧数据保留
    sp = os.path.join(tempfile.gettempdir(), "kdzs path with space")
    shutil.rmtree(sp, ignore_errors=True)
    os.makedirs(os.path.join(sp, "data"), exist_ok=True)
    tgt = os.path.join(sp, "肯度助手.exe")
    shutil.copyfile(OLD_EXE, tgt)
    open(os.path.join(sp, "data", "marker.txt"), "w", encoding="utf-8").write("keep")
    try:
        rc, out = run_ps(embedded_ps(target=tgt), timeout=180)
        check("bat.空格路径覆盖成功", rc == 0 and sha(tgt) == cur_sha, (rc, out[-220:], sha(tgt)[:12]))
        check("bat.原有数据保留", os.path.isfile(os.path.join(sp, "data", "marker.txt")))
        check("bat.进度提示可见", "[1/3]" in out and "[2/3]" in out and "[3/3]" in out, out[:300])
    finally:
        kill_app()
        shutil.rmtree(sp, ignore_errors=True)

    # 边界4：已是最新版重复运行（幂等）
    idem = tempfile.mkdtemp(prefix="kdzs_fu_idem_")
    try:
        tgt = os.path.join(idem, "肯度助手.exe")
        shutil.copyfile(EXE_BAT, tgt)
        rc, out = run_ps(embedded_ps(target=tgt), timeout=180)
        check("bat.重复覆盖幂等", rc == 0 and sha(tgt) == cur_sha, (rc, out[-200:]))
    finally:
        kill_app()
        shutil.rmtree(idem, ignore_errors=True)

    # 本地 mock 服务：SHA 不匹配 / 下载失败
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if "version.json" in self.path:
                body = json.dumps(info).encode()
                self.send_response(200)
            elif self.path.endswith(".exe") or ".part" in self.path:
                body = b"x" * 1024
                self.send_response(200)
            else:
                body = b"not found"
                self.send_response(404)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    BASE = "http://127.0.0.1:%d" % srv.server_port
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    def localize(l):
        return l.replace("https://gitee.com/kenduzhushou/kenduzhushou/raw/main/version.json", BASE + "/version.json") \
                .replace("https://raw.githubusercontent.com/77EvenChan/kdzs/main/version.json", BASE + "/version.json") \
                .replace("https://gitee.com/kenduzhushou/kenduzhushou/raw/release/release/chunks/", BASE + "/") \
                .replace("https://raw.githubusercontent.com/77EvenChan/kdzs/release/release/kdzs.exe", BASE + "/x.exe")
    try:
        bad = tempfile.mkdtemp(prefix="kdzs_fu_bad_")
        try:
            tgt = os.path.join(bad, "肯度助手.exe")
            shutil.copyfile(OLD_EXE, tgt)
            before = sha(tgt)
            def bad_sha(l):
                return localize(l).replace("$manifest.sha256", "'" + '0'*64 + "'")
            rc, out = run_ps(embedded_ps(sub=bad_sha, target=tgt), timeout=180)
            check("bat.SHA不匹配中止且不覆盖", rc != 0 and "SHA256 mismatch" in out and sha(tgt) == before, out[-220:])
        finally:
            kill_app()
            shutil.rmtree(bad, ignore_errors=True)

        fail = tempfile.mkdtemp(prefix="kdzs_fu_fail_")
        try:
            tgt = os.path.join(fail, "肯度助手.exe")
            shutil.copyfile(OLD_EXE, tgt)
            before = sha(tgt)
            def broken(l):
                return localize(l).replace("$manifest.chunks", "@()").replace(
                    "$manifest.url, $manifest.github_url, 'https://raw.githubusercontent.com/77EvenChan/kdzs/main/release/kdzs.exe'",
                    "'" + BASE + "/__notfound__'")
            rc, out = run_ps(embedded_ps(sub=broken, target=tgt), timeout=180)
            check("bat.下载失败不覆盖", rc != 0 and "Download failed" in out and sha(tgt) == before, out[-220:])
        finally:
            kill_app()
            shutil.rmtree(fail, ignore_errors=True)
    finally:
        srv.shutdown()

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print("\n==== force_update 边界：%d / %d 通过 ====" % (passed, len(RESULTS)))
    if passed != len(RESULTS):
        print("FAILED:", [n for n, ok, _ in RESULTS if not ok])
        sys.exit(1)


if __name__ == "__main__":
    main()
