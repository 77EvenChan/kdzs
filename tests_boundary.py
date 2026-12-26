# -*- coding: utf-8 -*-
"""肯度助手边界测试：输入 / 数值 / 目录 / 网络 / 状态 / 并发 / 前端视口。"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
DATA = tempfile.mkdtemp(prefix="kdzs_boundary_")
os.environ["KDZS_DATA_DIR"] = DATA

from werkzeug.serving import make_server  # noqa: E402
from app_web import create_app  # noqa: E402

RESULTS = []
BASE = ""


def check(name, cond, extra=""):
    ok = bool(cond)
    RESULTS.append((name, ok, str(extra)[:260]))
    print(("[PASS] " if ok else "[FAIL] ") + name + (("  << " + str(extra)[:240]) if not ok else ""), flush=True)
    return ok


def post(path, payload=None, timeout=15):
    import requests
    return requests.post(BASE + path, json=payload or {}, timeout=timeout)


def get(path, timeout=15):
    import requests
    return requests.get(BASE + path, timeout=timeout)


def test_api_boundary():
    import requests
    cfg = get("/api/v76/bootstrap").json()["settings"]
    orig = {k: cfg.get(k) for k in ("workers", "interval", "retry", "max_count", "sound",
                                    "auto_clean", "auto_copy", "storage_configured",
                                    "data_dir", "export_dir", "update_url", "lan_update_url")}

    # --- 数值边界 ---
    for val, expect in ((-1, 1), (0, 1), (33, 32), (999, 32)):
        r = post("/api/v76/settings", {"workers": val})
        check("num.workers=%s" % val, r.json().get("ok") and r.json()["settings"]["workers"] == expect,
              r.json().get("settings", {}).get("workers"))
    for val in ("abc", None, 3.7):
        r = post("/api/v76/settings", {"workers": val})
        check("num.workers非法=%s" % val, r.json().get("ok") is False)

    for val, expect in ((-1, 0.0), (0, 0.0), (10, 10.0), (11, 10.0)):
        r = post("/api/v76/settings", {"interval": val})
        check("num.interval=%s" % val, r.json().get("ok") and r.json()["settings"]["interval"] == expect)
    check("num.interval非法", post("/api/v76/settings", {"interval": "x"}).json().get("ok") is False)

    for val, expect in ((-1, 0), (0, 0), (10, 10), (11, 10)):
        r = post("/api/v76/settings", {"retry": val})
        check("num.retry=%s" % val, r.json().get("ok") and r.json()["settings"]["retry"] == expect)
    check("num.retry非法", post("/api/v76/settings", {"retry": "x"}).json().get("ok") is False)

    for val in (-1, 0, 99999999):
        r = post("/api/v76/settings", {"max_count": val})
        check("num.max_count=%s" % val, r.json().get("ok") is True)
    check("num.max_count非法=abc", post("/api/v76/settings", {"max_count": "abc"}).json().get("ok") is False)

    # --- 目录边界 ---
    for d in ("Z:\\__no_such_drive__\\data", "", os.path.join(DATA, "settings.json")):
        r = post("/api/v76/settings", {"data_dir": d})
        check("dir.非法数据目录=%s" % (d[:24]), r.json().get("ok") is False, r.json())
    r = post("/api/v76/storage_setup", {"data_dir": "Z:\\__no_such_drive__\\data",
                                        "export_dir": orig["export_dir"]})
    check("dir.storage_setup拒绝不可写", r.json().get("ok") is False)
    r = post("/api/v76/storage_setup", {"data_dir": DATA, "export_dir": os.path.join(DATA, "exports")})
    check("dir.storage_setup合法目录", r.json().get("ok") is True and
          r.json()["settings"]["storage_configured"] is True)

    # --- 输入边界 ---
    r = post("/api/v76/vault/save", {"site": "   ", "url": "https://a.cn", "username": "u",
                                     "password": "p", "note": "n"})
    check("input.vault空白站名拒绝", r.json().get("ok") is False)
    for field in ("url", "username", "password", "note"):
        payload = {"site": "边界", "url": "https://a.cn", "username": "u", "password": "p", "note": "n"}
        payload[field] = "   "
        check("input.vault空字段=%s" % field,
              post("/api/v76/vault/save", payload).json().get("ok") is False)
    long_site = "站" * 200
    r = post("/api/v76/vault/save", {"site": long_site, "url": "https://" + "a" * 500,
                                     "username": "u" * 300, "password": "p" * 300, "note": "n" * 800})
    check("input.vault超长截断", r.json().get("ok") is True, r.json())
    vid = r.json().get("id")
    items = get("/api/v76/vault").json().get("items") or []
    item = next((x for x in items if x.get("id") == vid), None)
    check("input.vault截断长度", item and len(item["site"]) == 120 and len(item["url"]) <= 300
          and len(item["username"]) <= 160 and len(item["note"]) <= 500, item)
    post("/api/v76/vault/delete", {"id": vid})

    # 特殊字符 / HTML
    special = '<script>alert(1)</script> & "引号" 中文 🚀'
    r = post("/api/v76/vault/save", {"site": special, "url": "https://a.cn", "username": special,
                                     "password": special, "note": special})
    check("input.vault特殊字符", r.json().get("ok") is True)
    post("/api/v76/vault/delete", {"id": r.json().get("id")})

    # 词库边界
    r = post("/api/v76/ui_state", {"words": ["   ", "", "词" * 60] + ["w%d" % i for i in range(100)]})
    ws = get("/api/v76/ui_state").json()["state"].get("words") or []
    check("input.词库去重与截断", len(ws) <= 80 and all(w.strip() and len(w) <= 40 for w in ws), len(ws))

    # 关键词边界
    r = post("/api/v76/settings", {"env_keywords": ["  ", "水", "水", "废" * 40] + ["k%d" % i for i in range(120)]})
    kws = r.json().get("settings", {}).get("env_keywords") or []
    check("input.关键词规范化", len(kws) <= 100 and len(set(kws)) == len(kws) and all(len(k) <= 30 for k in kws),
          len(kws))

    # --- 状态边界 ---
    valid = get("/api/v76/ui_state").json()["state"]
    for bad in ([100, 100], [900, 700], [10001, 10001], ["a", "b"], [1020], None):
        post("/api/v76/ui_state", {"win_size": [1366, 820]})
        post("/api/v76/ui_state", {"win_size": bad})
        got = get("/api/v76/ui_state").json()["state"].get("win_size")
        check("state.win_size拒绝=%s" % str(bad)[:24], got == [1366, 820], got)
    post("/api/v76/ui_state", {"win_size": [1020, 680]})
    check("state.win_size允许下限", get("/api/v76/ui_state").json()["state"].get("win_size") == [1020, 680])

    p = os.path.join(DATA, "ui_state.json")
    with open(p, "w", encoding="utf-8") as f:
        f.write("{broken json")
    check("state.ui_state损坏可恢复", get("/api/v76/ui_state").json().get("ok") is True and
          get("/api/v76/ui_state").json()["state"] == {})

    p = os.path.join(DATA, "settings.json")
    with open(p, "w", encoding="utf-8") as f:
        f.write("{broken json")
    check("state.settings损坏可恢复", get("/api/v76/bootstrap").json().get("ok") is True)

    # --- 网络 / 更新边界 ---
    post("/api/v76/settings", {"update_url": "http://127.0.0.1:1"})
    r = post("/api/v76/check_update", {})
    j = r.json()
    check("net.不可达主源自动回退", j.get("configured") is True and ("message" in j) and
          (j.get("ok") is False or j.get("version")), j)
    r = post("/api/v76/update/download", {})
    check("net.无更新时拒绝下载", r.json().get("ok") is False)
    r = post("/api/v76/update/apply", {"path": r"C:\Windows\notepad.exe"})
    check("net.非法更新路径拒绝", r.json().get("ok") is False and "临时目录" in r.json().get("error", ""))

    # --- 数据目录迁移边界 ---
    old = os.path.join(DATA, "mig_old")
    new = os.path.join(DATA, "mig_new")
    post("/api/v76/settings", {"data_dir": old, "export_dir": os.path.join(old, "exports")})
    os.makedirs(os.path.join(old, "db"), exist_ok=True)
    with open(os.path.join(old, "db", "probe.dat"), "wb") as f:
        f.write(b"sqlite-probe")
    with open(os.path.join(old, "marker.txt"), "w", encoding="utf-8") as f:
        f.write("keep")
    with open(os.path.join(old, "settings.json"), "w", encoding="utf-8") as f:
        json.dump({"data_dir": old, "export_dir": os.path.join(old, "exports"),
                   "storage_configured": True, "sound": True}, f)
    post("/api/v76/settings", {"sound": True})
    r = post("/api/v76/storage_setup", {"data_dir": new, "export_dir": os.path.join(new, "exports")})
    check("mig.切换目录成功", r.json().get("ok") is True and r.json()["settings"]["data_dir"] == new)
    check("mig.文件与数据库完整迁移", os.path.isfile(os.path.join(new, "marker.txt")) and
          os.path.isfile(os.path.join(new, "db", "probe.dat")) and
          open(os.path.join(new, "marker.txt"), encoding="utf-8").read() == "keep")
    ns = json.load(open(os.path.join(new, "settings.json"), encoding="utf-8"))
    check("mig.迁移后设置与路径修正", ns.get("data_dir") == new and ns.get("sound") is True and
          ns.get("export_dir") == os.path.join(new, "exports"), ns)
    r = post("/api/v76/storage_setup", {"data_dir": new, "export_dir": os.path.join(new, "exports")})
    check("mig.同目录重复切换幂等", r.json().get("ok") is True)
    r = post("/api/v76/storage_setup", {"data_dir": "Z:////__no_such__////data", "export_dir": os.path.join(new, "exports")})
    check("mig.不可写目标拒绝", r.json().get("ok") is False)
    post("/api/v76/settings", {"data_dir": DATA, "export_dir": os.path.join(DATA, "exports")})

    # --- 历史脏数据边界 ---
    import sqlite3
    con = sqlite3.connect(os.path.join(DATA, "db", "app.db"))
    try:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        con.execute("INSERT INTO tasks (started_at, region, categories_label, scanned, hits, failed, status) "
                    "VALUES (?, '山东省', '环境检测', 'bad', NULL, 'x', '已完成')", (now,))
        con.commit()
    finally:
        con.close()
    hr = get("/api/v76/history")
    check("state.历史脏数据不崩溃", hr.json().get("ok") is True and len(hr.json().get("items", [])) >= 1,
          hr.json())

    # --- 并发 / 幂等 ---
    check("ops.未启动时停止幂等", post("/api/v76/stop").json().get("ok") is True)
    check("ops.连续停止幂等", post("/api/v76/stop").json().get("ok") is True)
    check("ops.空结果重新导出友好提示", post("/api/v76/export_retry").json().get("ok") is False)
    check("ops.无效历史删除", post("/api/v76/history/delete", {"id": -999}).json().get("ok") is True)

    # 恢复设置
    post("/api/v76/settings", orig)


def test_export_boundary():
    import v76_export as ex
    import v76_scoring as sc
    tmp = tempfile.mkdtemp(prefix="kdzs_exp_")
    try:
        for n, name in ((0, "空"), (1, "单条"), (50, "批量")):
            rows = [{"entName": "企业" * 30 + str(i), "addr": "山东省 青岛市", "contact": "联系人",
                     "phone": "13800138000", "catCounts": {"env": 3}, "catItems": {"env": ["环境空气"]},
                     "abilityTotal": 3, "cerCode": "CMA-%d" % i, "valid": "2030年5月1日"} for i in range(n)]
            prepared = sc.prepare_hits(rows, ["env"])
            path = os.path.join(tmp, "b%d.xlsx" % n)
            ex.export_v76(path, prepared, "山东省", ["env"])
            import openpyxl
            wb = openpyxl.load_workbook(path)
            ws = wb.active
            last = ws.max_row
            check("export.%s行表头与预留" % name, ws.max_column == 10 and ws.max_row >= 301 and
                  ws.cell(last, 10).number_format == '00"月"00"日"', ws.max_row)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_frontend_boundary():
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        check("front.import", False, e)
        return
    with sync_playwright() as p:
        try:
            b = p.chromium.launch(headless=True, args=["--no-proxy-server"])
        except Exception:
            b = p.chromium.launch(channel="msedge", headless=True, args=["--no-proxy-server"])
        pg = b.new_page(viewport={"width": 1440, "height": 900})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(BASE + "/", wait_until="networkidle")
        pg.wait_for_timeout(600)
        if pg.is_visible("#mStorageFirst"):
            pg.evaluate("([d,e])=>{document.getElementById('sfDataDir').value=d;document.getElementById('sfExportDir').value=e;}",
                        [DATA, os.path.join(DATA, "exports")])
            pg.click("#btnSfConfirm")
            pg.wait_for_timeout(600)

        # 视口边界
        for w, h in ((1020, 680), (1120, 800), (1280, 800), (1440, 900)):
            pg.set_viewport_size({"width": w, "height": h})
            pg.wait_for_timeout(350)
            d = pg.evaluate("()=>({sw:document.documentElement.scrollWidth,iw:innerWidth,sh:document.documentElement.scrollHeight,ih:innerHeight})")
            check("viewport.%dx%d无页级滚动" % (w, h), d["sw"] <= d["iw"] and d["sh"] <= d["ih"], d)

        pg.set_viewport_size({"width": 1440, "height": 900})
        pg.wait_for_timeout(200)

        # 超长文本边界
        pg.click('.rail-item[data-module="clean"]')
        pg.wait_for_timeout(150)
        pg.evaluate("()=>{document.getElementById('cleanInput').innerHTML='<p>'+'长'.repeat(3000)+'</p>';}")
        pg.click("#btnRunClean")
        pg.wait_for_timeout(400)
        check("front.超长文本清洗不崩溃", pg.locator("#cleanOutput").inner_text().count("长") >= 3000
              and len(errs) == 0, len(errs))

        # 空输入清洗
        pg.evaluate("()=>{document.getElementById('cleanInput').innerHTML='';}")
        pg.click("#btnRunClean")
        pg.wait_for_timeout(150)
        check("front.空输入清洗提示", "请先粘贴" in pg.inner_text("#toast"))

        # 词库超长 / 重复
        pg.fill("#wordQuickAdd", "词" * 60)
        pg.click("#btnWordQuickAdd")
        pg.wait_for_timeout(200)
        check("front.词库超长截断", pg.locator("#wordList").inner_text().count("词") <= 40,
              pg.locator("#wordList").inner_text()[:60])

        # 密码表单校验边界
        pg.click('.rail-item[data-module="vault"]')
        pg.click("#btnVaultNew")
        pg.wait_for_timeout(150)
        pg.click("#btnVaultSave")
        pg.wait_for_timeout(150)
        check("front.密码空表单拦截", pg.is_visible("#mVault") and "请填写" in pg.inner_text("#toast"))
        pg.keyboard.press("Escape")

        # 删除二次点击超时复原
        post("/api/v76/vault/save", {"site": "边界站点", "url": "https://a.cn", "username": "u",
                                     "password": "p", "note": "n"})
        pg.reload(wait_until="domcontentloaded")
        pg.wait_for_timeout(500)
        pg.click('.rail-item[data-module="vault"]')
        pg.wait_for_timeout(150)
        btn = pg.locator('#vaultBody [data-vact="del"]').first
        w0 = btn.bounding_box()["width"]
        btn.click()
        pg.wait_for_timeout(100)
        check("front.删除图标尺寸不变", btn.locator("svg").count() == 1 and
              abs(btn.bounding_box()["width"] - w0) < 0.5)
        pg.wait_for_timeout(3200)
        check("front.删除图标超时复原", btn.locator("svg").count() == 0 and btn.inner_text() == "删除")
        post("/api/v76/vault/delete", {"id": get("/api/v76/vault").json()["items"][0]["id"]})

        # 任务历史「全部状态」无大片空白
        import sqlite3 as _sq
        from datetime import datetime as _dt
        con = _sq.connect(os.path.join(DATA, "db", "app.db"))
        try:
            con.execute("CREATE TABLE IF NOT EXISTS tasks (id INTEGER PRIMARY KEY, started_at TEXT, region TEXT, "
                        "categories_label TEXT, scanned INT, hits INT, failed INT, status TEXT, filename TEXT, path TEXT)")
            now = _dt.now().strftime("%Y-%m-%d %H:%M:%S")
            for i in range(6):
                con.execute("INSERT INTO tasks (started_at,region,categories_label,scanned,hits,failed,status,filename,path) "
                            "VALUES (?,?,?,?,?,?,?,?,?)",
                            (now, "山东省", "环境检测", 100 + i, 5, 0, "已完成" if i % 2 else "已停止", "a.xlsx", ""))
            con.commit()
        finally:
            con.close()
        pg.click('button[data-menu="other"]'); pg.wait_for_timeout(120)
        pg.click('[data-other="history"]'); pg.wait_for_timeout(300)
        pg.select_option("#histStatus", ""); pg.wait_for_timeout(150)
        hh = pg.evaluate("()=>({h:document.querySelector('.modal-history').getBoundingClientRect().height,"
                         "rows:document.querySelectorAll('#histBody tr').length})")
        check("hist.全部状态无大片空白", hh["rows"] >= 6 and hh["h"] <= 520, hh)
        pg.keyboard.press("Escape"); pg.wait_for_timeout(120)

        # 深色模式全模块巡检
        pg.click("#btnTheme")
        pg.wait_for_timeout(150)
        for mod in ("collect", "clean", "scripts", "vault", "keys", "plugins"):
            pg.click('.rail-item[data-module="%s"]' % mod)
            pg.wait_for_timeout(100)
            bad = pg.evaluate("""()=>{
              var light=0;
              document.querySelectorAll('.panel,.modal,.tbl,.btn-l2,.pbtn,.keys-nav,.kbd,.ab-plate').forEach(e=>{
                if(!e.offsetParent) return;
                var c=getComputedStyle(e),m=c.backgroundColor.match(/[\\d.]+/g);
                if(m && m.length>=3 && m[0]>235 && m[1]>235 && m[2]>235 && (m.length<4||m[3]>0.5)) light++;
              });return light;}""")
            check("dark.%s无高亮白块" % mod, bad == 0, bad)
        check("front.边界测试无JS报错", len(errs) == 0, errs[:3])
        b.close()


def main():
    global BASE
    t0 = time.time()
    srv = make_server("127.0.0.1", 0, create_app(), threaded=True)
    BASE = "http://127.0.0.1:%d" % srv.server_port
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        test_api_boundary()
        test_export_boundary()
        test_frontend_boundary()
    finally:
        srv.shutdown()
        shutil.rmtree(DATA, ignore_errors=True)
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    failed = [(n, e) for n, ok, e in RESULTS if not ok]
    lines = [
        "# 肯度助手 v1.0.8 边界测试报告",
        "",
        "- 执行时间：%s" % datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "- 用例总数：%d · 通过：%d · 失败：%d · 耗时：%.1fs" % (len(RESULTS), passed, len(failed), time.time() - t0),
        "- 运行环境：Windows / Python 3.13 / Edge 应用模式 / 独立临时数据目录",
        "",
        "## 失败明细",
        "",
    ]
    lines += ["- %s：%s" % (n, e) for n, e in failed] if failed else ["- 无"]
    lines += ["", "## 全部用例", ""]
    lines += ["| # | 用例 | 结果 | 备注 |", "|---|---|---|---|"]
    lines += ["| %d | %s | %s | %s |" % (i, n, "PASS" if ok else "FAIL", e.replace("|", "\\|"))
              for i, (n, ok, e) in enumerate(RESULTS, 1)]
    with open(os.path.join(HERE, "测试报告_边界.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    print("\n==== 边界测试：%d / %d 通过，耗时 %.1fs ====" % (passed, len(RESULTS), time.time() - t0))
    if failed:
        print("FAILED:", [n for n, _ in failed])
        sys.exit(1)


if __name__ == "__main__":
    main()
