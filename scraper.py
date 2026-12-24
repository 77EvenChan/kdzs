# -*- coding: utf-8 -*-
"""全国认证认可信息公共服务平台（cx.cnca.cn）采集核心 v2。

相比 v1：
- 用无头浏览器只为“领取会话 Cookie”，随后用 requests 直连接口并并发核验，
  全量 3500 家由 20-40 分钟缩短到约 2-6 分钟（视网络情况）；
- 每约 1200 次请求 / 异常时自动轮换新会话（独立临时 profile），仍保持礼貌请求；
- 所有请求均带短超时并频繁检查取消事件，点击停止可快速结束并保存断点。
"""
import hashlib
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed, wait, FIRST_COMPLETED

import requests
import websocket

from presets import classify_subcats, split_city_county
import regions as _regions

try:  # v7.6：业务范围分类（仅追加字段，不影响旧字段与旧行为）
    import v76_categories as _v76cats
except Exception:  # pragma: no cover
    _v76cats = None

BASE = "https://cx.cnca.cn/CertECloud/dm/qtsOrgInfo"
LIST_URL = BASE + "/list"
Q_ORG = "/CertECloud/dm/qtsOrgInfo/queryOrgInfo"
Q_PLACE = "/CertECloud/dm/qtsOrgInfo/queryCmaPlace"
Q_ABILITY = "/CertECloud/dm/qtsOrgInfo/queryCmaAbility"
DETAIL_URL = BASE + "/detail?certId="

CERT_STATUS = {
    "01": "有效",
    "02": "暂停",
    "03": "撤销",
    "04": "注销",
    "05": "过期失效",
}

BROWSER_CANDIDATES = [
    os.path.join(os.environ.get("PROGRAMFILES(X86)", ""), "Microsoft", "Edge", "Application", "msedge.exe"),
    os.path.join(os.environ.get("PROGRAMFILES", ""), "Microsoft", "Edge", "Application", "msedge.exe"),
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Edge", "Application", "msedge.exe"),
    os.path.join(os.environ.get("PROGRAMFILES", ""), "Google", "Chrome", "Application", "chrome.exe"),
    os.path.join(os.environ.get("PROGRAMFILES(X86)", ""), "Google", "Chrome", "Application", "chrome.exe"),
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google", "Chrome", "Application", "chrome.exe"),
]


class CollectCancelled(Exception):
    pass


class BrowserError(Exception):
    pass


def find_browser():
    for p in BROWSER_CANDIDATES:
        if p and os.path.isfile(p):
            return p
    for name in ("msedge", "msedge.exe", "chrome", "chrome.exe"):
        p = shutil.which(name)
        if p:
            return p
    raise BrowserError("未找到 Microsoft Edge 或 Chrome 浏览器，请先安装后再运行。")


def _free_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _http_json(port, path, method="GET", timeout=2.0):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "ignore"))


def _clean(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v).replace("\u3000", " ").strip()
    return "" if s in ("/", "无", "-", "null", "None") else s


class BrowserSession:
    """无头 Edge/Chrome，仅用于通过官网页面 JS 校验并领取会话 Cookie。"""

    def __init__(self, headless=True, no_proxy=False, cancel_event=None):
        self.headless = headless
        self.no_proxy = bool(no_proxy)
        self.cancel_event = cancel_event
        self.proc = None
        self.ws = None
        self.tempdir = None
        self.port = None
        self._id = 0
        self.browser_path = find_browser()
        self._start()

    def _check_cancel(self):
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise CollectCancelled()

    def _start(self):
        self.tempdir = tempfile.mkdtemp(prefix="jcjc_edge_")
        self.port = _free_port()
        args = [
            self.browser_path,
            "--headless=new" if self.headless else "--start-maximized",
            "--disable-gpu",
            "--no-sandbox",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--disable-background-networking",
            "--disable-sync",
            "--disable-features=Translate,msEdgeEnhancedSecurity",
            "--remote-debugging-port=%d" % self.port,
            "--remote-allow-origins=*",
            "--user-data-dir=%s" % self.tempdir,
            "--window-size=1366,900",
            "--lang=zh-CN",
        ]
        if self.no_proxy:
            args.append("--no-proxy-server")
        args += [
            "--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36 Edg/147.0.0.0",
            "about:blank",
        ]
        flags = 0x08000000 if os.name == "nt" else 0
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)

        deadline = time.time() + 20
        last_err = None
        while time.time() < deadline:
            self._check_cancel()
            if self.proc.poll() is not None:
                raise BrowserError("浏览器启动后立即退出，可能被安全软件拦截。")
            try:
                _http_json(self.port, "/json/version", timeout=1.5)
                last_err = None
                break
            except Exception as e:  # noqa
                last_err = e
                time.sleep(0.25)
        if last_err is not None:
            self.close()
            raise BrowserError("无法连接浏览器调试端口：%s" % last_err)

        ws_url = None
        try:
            tab = _http_json(self.port, "/json/new?about:blank", method="PUT", timeout=5)
            ws_url = tab.get("webSocketDebuggerUrl")
        except Exception:
            try:
                info = _http_json(self.port, "/json/list", timeout=5)
                targets = [t for t in info if t.get("type") == "page"]
                if targets:
                    ws_url = targets[0].get("webSocketDebuggerUrl")
            except Exception as e:
                self.close()
                raise BrowserError("无法创建浏览器页面：%s" % e)
        if not ws_url:
            self.close()
            raise BrowserError("浏览器页面创建失败。")

        self.ws = websocket.create_connection(ws_url, timeout=600)
        self._msg_lock = threading.Lock()
        self._pending = {}
        self._pending_lock = threading.Lock()
        self._reader = threading.Thread(target=self._read_loop, name="browser-cdp", daemon=True)
        self._reader.start()
        self.call("Page.enable")
        self.call("Runtime.enable")
        self.call("Network.enable")
        self.navigate(LIST_URL)

    def _read_loop(self):
        """后台读取 CDP 消息并按 id 分发给并发调用方（支持多线程同时 evaluate/fetch）。"""
        while True:
            ws = self.ws
            if ws is None:
                break
            try:
                raw = ws.recv()
            except websocket.WebSocketTimeoutException:
                continue
            except Exception:
                break
            if not raw:
                break
            try:
                msg = json.loads(raw)
            except Exception:
                continue
            mid = msg.get("id")
            if mid is None:
                continue
            with self._pending_lock:
                item = self._pending.pop(mid, None)
            if item is None:
                continue
            ev, holder = item
            if "error" in msg:
                holder["error"] = msg["error"]
            else:
                holder["result"] = msg.get("result", {})
            ev.set()
        # 连接断开时唤醒所有等待者
        with self._pending_lock:
            items = list(self._pending.values())
            self._pending.clear()
        for ev, holder in items:
            holder["error"] = {"message": "浏览器连接已断开"}
            ev.set()

    def call(self, method, params=None, timeout=30):
        with self._msg_lock:
            self._id += 1
            mid = self._id
            ev = threading.Event()
            holder = {}
            with self._pending_lock:
                self._pending[mid] = (ev, holder)
            ws = self.ws
            if ws is None:
                with self._pending_lock:
                    self._pending.pop(mid, None)
                raise BrowserError("浏览器连接已断开")
            try:
                ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
            except Exception:
                with self._pending_lock:
                    self._pending.pop(mid, None)
                raise BrowserError("浏览器发送失败")
        end = time.monotonic() + max(0.1, float(timeout or 30))
        while True:
            self._check_cancel()
            remain = end - time.monotonic()
            if remain <= 0:
                with self._pending_lock:
                    self._pending.pop(mid, None)
                raise BrowserError("浏览器响应超时")
            if ev.wait(min(0.05, remain)):
                break
        if "error" in holder:
            raise BrowserError("浏览器调用失败：%s" % holder["error"])
        return holder.get("result", {})

    def abort(self):
        """停止时立即断开 CDP 连接并唤醒所有等待者，避免等待长超时。"""
        with self._pending_lock:
            items = list(self._pending.values())
            self._pending.clear()
        for ev, holder in items:
            holder["error"] = {"message": "采集已停止"}
            ev.set()
        ws, self.ws = self.ws, None
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass
        if self.proc is not None:
            try:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=0x08000000, timeout=4)
                else:
                    self.proc.kill()
            except Exception:
                pass

    def evaluate(self, expr, timeout_s=30):
        r = self.call("Runtime.evaluate", {
            "expression": expr,
            "awaitPromise": True,
            "returnByValue": True,
        }, timeout=timeout_s)
        if r.get("exceptionDetails"):
            d = r["exceptionDetails"].get("exception", {}).get("description") or r["exceptionDetails"].get("text", "")
            raise BrowserError("页面脚本执行失败：%s" % str(d)[:200])
        return r.get("result", {}).get("value")

    def api_json(self, method, path, params=None, data=None, timeout_s=45):
        """在真实浏览器页面内用 fetch 调用接口，绕过 Python 请求层的 TLS/521 拦截。"""
        payload = {"method": method, "path": path, "params": params or {}, "data": data or {}}
        expr = """(async (a) => {
            let u = a.path;
            const q = new URLSearchParams();
            for (const [k, v] of Object.entries(a.params || {})) q.append(k, String(v));
            if (a.method === 'GET' && Array.from(q).length) u += '?' + q.toString();
            const opt = {method: a.method, credentials: 'include', headers: {
                'Accept': 'application/json, text/javascript, */*; q=0.01',
                'X-Requested-With': 'XMLHttpRequest',
                'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8'
            }};
            if (a.method === 'POST') { const b = new URLSearchParams(); for (const [k, v] of Object.entries(a.data || {})) b.append(k, String(v)); opt.body = b.toString(); }
            const r = await fetch(u, opt);
            const t = await r.text();
            return JSON.stringify({status: r.status, text: t});
        })(%s)""" % json.dumps(payload, ensure_ascii=False)
        val = self.evaluate(expr, timeout_s=timeout_s)
        try:
            obj = json.loads(val or "{}")
        except Exception:
            raise BrowserError("接口返回格式异常")
        text = obj.get("text") or ""
        if obj.get("status") != 200 or not text.lstrip().startswith("{"):
            raise BrowserError("HTTP %s" % obj.get("status"))
        try:
            return json.loads(text)
        except Exception:
            raise BrowserError("返回非 JSON")

    def navigate(self, url):
        self.call("Page.navigate", {"url": url})
        deadline = time.time() + 20
        ready = False
        while time.time() < deadline:
            self._check_cancel()
            try:
                state = self.evaluate("document.readyState")
                title = self.evaluate("document.title") or ""
                if state == "complete" and ("检验检测" in title or "认证认可" in title or "公共服务" in title):
                    ready = True
                    break
            except CollectCancelled:
                raise
            except Exception:
                pass
            end = min(deadline, time.time() + 0.35)
            while time.time() < end:
                self._check_cancel()
                time.sleep(min(0.05, max(0.0, end - time.time())))
        self._check_cancel()
        end = time.time() + (0.7 if ready else 1.2)
        while time.time() < end:
            self._check_cancel()
            time.sleep(min(0.05, max(0.0, end - time.time())))

    def seed_cookies(self):
        ua = self.evaluate("navigator.userAgent") or ""
        data = self.call("Network.getAllCookies")
        cookies = {}
        for c in data.get("cookies", []):
            if c.get("domain", "").endswith("cnca.cn"):
                cookies[c["name"]] = c["value"]
        if not any(k.startswith("__jsl_clearance") for k in cookies):
            raise BrowserError("会话初始化失败：未取得页面校验 Cookie")
        return ua, cookies

    def close(self):
        # 先结束浏览器进程，让阻塞在 recv 的读取线程立刻退出，再关闭 websocket，避免偶发卡死
        if self.proc is not None:
            try:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=0x08000000, timeout=8)
                else:
                    self.proc.kill()
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            self.proc = None
        ws = self.ws
        self.ws = None
        try:
            if ws is not None:
                ws.close()
        except Exception:
            pass
        time.sleep(0.15)
        if self.tempdir:
            shutil.rmtree(self.tempdir, ignore_errors=True)
            self.tempdir = None


class CookieManager:
    """负责领取与轮换官网会话 Cookie（多线程安全，同一时间只启动一个无头浏览器）。

    启动优化：有效会话写入本地缓存（默认 2 小时），下次启动直接复用，
    省去无头 Edge 冷启动（约 3~8 秒）；请求失败时强制重建并刷新缓存。
    """

    DEFAULT_TTL = 2 * 3600

    def __init__(self, log_cb=None, cache_path=None, ttl=None):
        self.log_cb = log_cb or (lambda s: None)
        self.cond = threading.Condition(threading.RLock())
        self.cookies = {}
        self.ua = ""
        self.gen = 0
        self.refreshing = False
        self.seed_count = 0
        self.cache_path = cache_path or os.path.join(
            os.environ.get("LOCALAPPDATA") or tempfile.gettempdir(),
            "肯度网工作助手", "session_cache.json")
        self.ttl = max(60, int(ttl or self.DEFAULT_TTL))
        self.refresh(stale_gen=None, reason="初始化")

    def _load_cache(self):
        try:
            if not os.path.isfile(self.cache_path):
                return None
            if time.time() - os.path.getmtime(self.cache_path) > self.ttl:
                return None
            with open(self.cache_path, encoding="utf-8") as f:
                d = json.load(f)
            cks = d.get("cookies") or {}
            ua = str(d.get("ua") or "")
            if ua and ("__jsl_clearance_s" in cks) and ("JSESSIONID" in cks):
                return ua, cks
        except Exception:
            pass
        return None

    def _save_cache(self, ua, cks):
        try:
            os.makedirs(os.path.dirname(self.cache_path), exist_ok=True)
            tmp = self.cache_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"ua": ua, "cookies": cks, "saved_at": time.time()}, f)
            os.replace(tmp, self.cache_path)
        except Exception:
            pass

    def _drop_cache(self):
        try:
            if os.path.isfile(self.cache_path):
                os.remove(self.cache_path)
        except Exception:
            pass

    def refresh(self, stale_gen=None, reason=""):
        with self.cond:
            if stale_gen is not None and self.gen != stale_gen:
                return self.gen
            if self.refreshing:
                while self.refreshing:
                    self.cond.wait(0.5)
                return self.gen
            self.refreshing = True
        try:
            cached = self._load_cache() if stale_gen is None else None
            if cached:
                ua, cks = cached
                self.log_cb("复用已缓存官网会话，跳过浏览器启动。")
            else:
                if stale_gen is not None:
                    self._drop_cache()
                first = self.seed_count == 0
                if not first:
                    self.log_cb("正在轮换新会话（%s）..." % (reason or "自动"))
                bs = BrowserSession()
                try:
                    try:
                        ua, cks = bs.seed_cookies()
                    except BrowserError:
                        # 系统代理不可用时回退直连（如本机代理软件未启动）
                        try:
                            bs.close()
                        except Exception:
                            pass
                        self.log_cb("系统代理不可用，改用直连重建会话…")
                        bs = BrowserSession(no_proxy=True)
                        ua, cks = bs.seed_cookies()
                finally:
                    bs.close()
                self._save_cache(ua, cks)
            with self.cond:
                self.ua = ua
                self.cookies = cks
                self.gen += 1
                self.seed_count += 1
                self.cond.notify_all()
        except Exception:
            with self.cond:
                self.refreshing = False
                self.cond.notify_all()
            raise
        else:
            with self.cond:
                self.refreshing = False
                self.cond.notify_all()
        return self.gen

    def snapshot(self):
        with self.cond:
            return self.gen, self.ua, dict(self.cookies)


class HttpPool:
    """并发安全的 HTTP 客户端：线程本地 requests.Session + 自动重试/会话轮换。"""

    def __init__(self, log_cb, cancel_event, rotate_every=1000, timeout=(3, 6), cm=None,
                 max_attempts=7, cooldown_base=3.0, min_interval=0.04, max_concurrent=8):
        self.log = log_cb or (lambda s: None)
        self.cancel_event = cancel_event or threading.Event()
        self.rotate_every = rotate_every
        self.timeout = timeout
        self.max_attempts = max(1, int(max_attempts or 7))
        self.cooldown_base = max(0.2, float(cooldown_base or 3.0))
        self._base_interval = max(0.0, float(min_interval or 0.0))
        self.min_interval = self._base_interval
        self._ok_streak = 0
        self._pace_lock = threading.Lock()
        self._next_allowed = 0.0
        self._sem = threading.BoundedSemaphore(max(1, int(max_concurrent or 8)))
        self._own_cm = cm is None
        self.cm = cm or CookieManager(log_cb=self.log)
        self.tls = threading.local()
        self._sessions = []
        self._sess_lock = threading.Lock()
        self._count = 0
        self._next_rotate = rotate_every
        self._count_lock = threading.Lock()
        self._blocked_until = 0.0
        self._fail_streak = 0
        self._last_err_log = 0.0
        # 浏览器通道：当 Python requests 被官网 521/非 JSON 拦截时自动切换为页面内 fetch
        # 实测官网对并发请求敏感、顺序请求稳定，因此浏览器通道必须串行执行
        self._browser = None
        self._browser_req_lock = threading.Lock()
        self._browser_dead = False
        self._force_browser = False
        self._browser_logged = False
        self._closed = False

    def check_cancel(self):
        if self.cancel_event.is_set():
            raise CollectCancelled()

    def _pace(self):
        with self._pace_lock:
            interval = self.min_interval
            if interval <= 0:
                return
            now = time.monotonic()
            start = max(now, self._next_allowed)
            self._next_allowed = start + interval
        while True:
            remain = start - time.monotonic()
            if remain <= 0:
                return
            self.check_cancel()
            time.sleep(min(0.05, remain))

    def _on_success_rate(self):
        with self._pace_lock:
            self._ok_streak += 1
            # 每 80 次成功逐步提速（不低于基线），做过限流后能自动恢复速度
            if self._ok_streak >= 80 and self.min_interval > self._base_interval:
                self._ok_streak = 0
                self.min_interval = max(self._base_interval, self.min_interval * 0.85)

    def _on_blocked_rate(self):
        with self._pace_lock:
            self._ok_streak = 0
            # 遇 521/限流自动降速，避免并发继续撞墙
            self.min_interval = min(0.6, max(self._base_interval, self.min_interval * 1.6, 0.08))

    def _pause(self, sec):
        end = time.time() + sec
        while time.time() < end:
            self.check_cancel()
            time.sleep(min(0.08, max(0.0, end - time.time())))

    def _cooldown(self, sec):
        with self._count_lock:
            self._blocked_until = max(self._blocked_until, time.time() + sec)
        self._wait_blocked()

    def _wait_blocked(self):
        while True:
            with self._count_lock:
                until = self._blocked_until
            remain = until - time.time()
            if remain <= 0:
                return
            self.check_cancel()
            time.sleep(min(0.1, remain))

    def _cooldown_for_fail(self):
        with self._count_lock:
            self._fail_streak = min(self._fail_streak + 1, 4)
            wait = min(15.0, self.cooldown_base * (2 ** (self._fail_streak - 1)))
            self._blocked_until = max(self._blocked_until, time.time() + wait)
        return wait

    def _session(self):
        self.check_cancel()
        if self._closed:
            raise RuntimeError("连接池已关闭")
        gen, ua, cks = self.cm.snapshot()
        s = getattr(self.tls, "s", None)
        if s is None:
            s = requests.Session()
            self.tls.s = s
            self.tls.gen = -1
            with self._sess_lock:
                self._sessions.append(s)
        if self.tls.gen != gen:
            s.headers.clear()
            s.headers.update({
                "User-Agent": ua,
                "Accept": "application/json, text/javascript, */*; q=0.01",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "Referer": LIST_URL,
                "Origin": "https://cx.cnca.cn",
                "X-Requested-With": "XMLHttpRequest",
                "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            })
            s.cookies.clear()
            s.cookies.update(cks)
            self.tls.gen = gen
        return s, gen

    def _tick_rotate(self, gen):
        do = False
        with self._count_lock:
            self._count += 1
            if self.rotate_every and self._count >= self._next_rotate:
                self._next_rotate += self.rotate_every
                do = True
        if do:
            try:
                self.cm.refresh(gen, "已处理约 %d 次请求，主动轮换" % self._count)
            except Exception as e:
                self.log("定期轮换会话失败：%s" % str(e)[:80])

    def _session_gen(self):
        with self.cm.cond:
            return self.cm.gen

    def _browser_request(self, method, path, params=None, data=None):
        self.check_cancel()
        if self._browser_dead or self._closed:
            return None
        with self._browser_req_lock:
            self.check_cancel()
            if self._browser_dead or self._closed:
                return None
            if self._browser is None:
                try:
                    self._browser = BrowserSession(cancel_event=self.cancel_event)
                except CollectCancelled:
                    raise
                except Exception as e:
                    self._browser_dead = True
                    self.log("浏览器通道启动失败：%s" % str(e)[:80])
                    return None
            for attempt in range(2):
                self.check_cancel()
                try:
                    j = self._browser.api_json(method, path, params=params, data=data)
                    if not self._browser_logged:
                        self._browser_logged = True
                        self.log("检测到官网接口要求浏览器会话，已切换浏览器通道采集。")
                    return j
                except CollectCancelled:
                    raise
                except Exception:
                    if attempt == 0:
                        # 页面校验 Cookie 过期时重新加载页面后再试一次
                        try:
                            self._browser.navigate(LIST_URL)
                        except Exception:
                            break
            return None

    def cancel_now(self):
        """停止时立即中断在途 HTTP 请求与浏览器通道，使停止响应控制在 2-3 秒。"""
        self.cancel_event.set()
        self._closed = True
        browser = self._browser
        if browser is not None:
            try:
                browser.abort()
            except Exception:
                pass
        with self._sess_lock:
            for s in self._sessions:
                try:
                    s.close()
                except Exception:
                    pass
            self._sessions = []

    def request(self, method, path, params=None, data=None):
        self.check_cancel()
        if self._closed:
            raise CollectCancelled()
        url = "https://cx.cnca.cn" + path
        last = None
        for attempt in range(self.max_attempts):
            if self._closed:
                raise RuntimeError("连接池已关闭")
            self.check_cancel()
            self._wait_blocked()
            if self._force_browser:
                self._pace()
                j = self._browser_request(method, path, params=params, data=data)
                if j is not None:
                    self._on_success_rate()
                    return j
                if self._browser_dead:
                    self._force_browser = False
                else:
                    self._pause(0.4)
                    continue
            s, gen = self._session()
            try:
                self._pace()
                self._sem.acquire()
                try:
                    if method == "POST":
                        r = s.post(url, data=data, timeout=self.timeout)
                    else:
                        r = s.get(url, params=params, timeout=self.timeout)
                finally:
                    self._sem.release()
                txt = r.text
                if r.status_code != 200 or not txt.lstrip().startswith("{"):
                    raise BrowserError("HTTP %s" % r.status_code)
                try:
                    j = r.json()
                except Exception:
                    raise BrowserError("返回非 JSON")
                if not isinstance(j, dict):
                    raise BrowserError("返回格式异常")
                with self._count_lock:
                    self._fail_streak = 0
                self._on_success_rate()
                self._tick_rotate(gen)
                return j
            except CollectCancelled:
                raise
            except Exception as e:
                last = e
                self.check_cancel()
                # requests 被拦截（常见：HTTP 521 / 返回校验页）→ 直接改走真实浏览器页面 fetch
                if isinstance(e, BrowserError):
                    j = self._browser_request(method, path, params=params, data=data)
                    if j is not None:
                        self._force_browser = True
                        with self._count_lock:
                            self._fail_streak = 0
                        self._on_success_rate()
                        return j
                # 其他线程已轮换出新会话：直接短暂停顿后用新会话重试，不再叠加长冷却
                if gen != self._session_gen():
                    self._pause(0.25)
                    continue
                self._on_blocked_rate()
                wait = self._cooldown_for_fail()
                if time.time() - self._last_err_log > 2.5:
                    self._last_err_log = time.time()
                    kind = "网络异常" if isinstance(e, requests.RequestException) else "接口会话异常"
                    self.log("%s（%s），等待 %.0fs 后切换会话重试…" % (kind, str(e)[:50], wait))
                self._wait_blocked()
                try:
                    self.cm.refresh(gen, "网络异常" if isinstance(e, requests.RequestException) else "接口异常")
                except Exception as e2:
                    if time.time() - self._last_err_log > 2.5:
                        self._last_err_log = time.time()
                        self.log("重建会话失败：%s" % str(e2)[:80])
                    self._pause(1.0)
                self._pause(0.3)
        raise RuntimeError("接口连续请求失败：%s" % last)

    def close(self):
        self._closed = True
        if self._browser is not None:
            try:
                self._browser.close()
            except Exception:
                pass
            self._browser = None
        with self._sess_lock:
            for s in self._sessions:
                try:
                    s.close()
                except Exception:
                    pass
            self._sessions = []


def _atomic_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _append_jsonl(path, obj):
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def _read_jsonl(path):
    out = []
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except Exception:
                    pass
    return out


class CollectTask:
    def __init__(self, province, keywords, exclude_keywords, filtering, preset_name,
                 only_valid=True, output_path="", max_count=0, workers=12,
                 log_cb=None, progress_cb=None, hit_cb=None, cancel_event=None,
                 rotate_requests=1200, city="", county="", and_keywords=None,
                 not_keywords=None, auto_export=True, export_columns=None,
                 split_city=False, site_id="cnca", env_keywords=None,
                 category_filter=None, env_min_items=None, env_min_ratio=None):
        self.province = province
        # v7.6 业务范围分类过滤（如 ["env"]）：给出时以分类计数作为命中判定，
        # 使「最多采集 N 家」与「命中」日志同最终导出口径一致。
        self.category_filter = [str(k) for k in (category_filter or []) if str(k)]
        self.env_min_items = env_min_items
        self.env_min_ratio = env_min_ratio
        self.keywords = [k.strip() for k in keywords if k and k.strip()]
        self.exclude_keywords = [k.strip() for k in exclude_keywords if k and k.strip()]
        self.and_keywords = [k.strip() for k in (and_keywords or []) if k and k.strip()]
        self.not_keywords = [k.strip() for k in (not_keywords or []) if k and k.strip()]
        self.filtering = filtering
        self.preset_name = preset_name
        self.only_valid = only_valid
        self.output_path = output_path
        self.max_count = max(0, int(max_count or 0))
        self.workers = max(2, min(32, int(workers or 12)))
        self.city = (city or "").strip().replace("全部", "")
        self.county = (county or "").strip().replace("全部", "")
        self.auto_export = bool(auto_export)
        self.export_columns = list(export_columns) if export_columns is not None else None
        self.split_city = bool(split_city)
        self.site_id = site_id or "cnca"
        self.env_keywords = [str(x).strip() for x in (env_keywords or []) if str(x).strip()] or None
        self.log_cb = log_cb or (lambda s: None)
        self.progress_cb = progress_cb or (lambda *a: None)
        self.hit_cb = hit_cb or (lambda rec: None)
        self.cancel_event = cancel_event or threading.Event()
        self.rotate_requests = rotate_requests

        self.pool = None
        self.scanned = []
        self.results = []
        self.candidates = []
        self.state = {}
        self._scanned_path = ""
        self._results_path = ""
        self._state_path = ""
        self.ckpt_dir = self._ckpt_dir()

    # ---------- checkpoint ----------
    def _key(self):
        raw = "|".join([
            "v6", self.site_id, self.province, self.city, self.county,
            "1" if self.filtering else "0",
            ",".join(self.keywords), "|".join(self.exclude_keywords),
            "&".join(self.and_keywords), "!".join(self.not_keywords),
            "1" if self.only_valid else "0",
            "cat:" + ",".join(self.category_filter or []),
            "mi:%s" % (self.env_min_items or ""),
            "mr:%s" % (self.env_min_ratio or ""),
        ])
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:14]

    def _ckpt_root(self):
        base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
        return os.path.join(base, "肯度网工作助手", "checkpoints_v3")

    def _ckpt_dir(self):
        return os.path.join(self._ckpt_root(), self._key())

    def checkpoint_status(self):
        """返回 (是否存在, 已扫描数, 候选总数, 命中数)"""
        if not (os.path.isfile(os.path.join(self.ckpt_dir, "state.json")) and
                os.path.isfile(os.path.join(self.ckpt_dir, "candidates.json"))):
            return False, 0, 0, 0
        try:
            st = json.load(open(os.path.join(self.ckpt_dir, "state.json"), encoding="utf-8"))
            cands = json.load(open(os.path.join(self.ckpt_dir, "candidates.json"), encoding="utf-8"))
            scanned = _read_jsonl(os.path.join(self.ckpt_dir, "scanned.jsonl"))
            results = _read_jsonl(os.path.join(self.ckpt_dir, "results.jsonl"))
            total = len(cands) if st.get("list_done") else int(st.get("total") or 0)
            return True, len(scanned), total, len(results)
        except Exception:
            return False, 0, 0, 0

    def clear_checkpoint(self):
        shutil.rmtree(self.ckpt_dir, ignore_errors=True)

    # ---------- callbacks ----------
    def _notice(self, msg):
        self.log_cb(msg)

    def _progress(self, phase, scanned, total, hits, extra=None):
        self.progress_cb(phase, scanned, total, hits, extra or {})

    def _check_cancel(self):
        if self.cancel_event.is_set():
            raise CollectCancelled()

    def _region_ok(self, row):
        if not self.city and not self.county:
            return True
        return _regions.region_ok(_clean(row.get("addr")), self.province, self.city, self.county)

    def _region_text(self):
        parts = [x for x in (self.city, self.county) if x]
        return "/".join(parts)

    # ---------- run ----------
    def run(self):
        try:
            return self._run()
        except CollectCancelled:
            self._notice("已停止：已扫描 %d 家，命中 %d 家；进度已保存，下次可继续。" % (
                len(self.scanned), len(self.results)))
            return {
                "ok": True, "cancelled": True, "output": "",
                "scanned": len(self.scanned), "hits": len(self.results),
            }
        finally:
            if self.pool is not None:
                try:
                    self.pool.close()
                except Exception:
                    pass
                self.pool = None

    def _run(self):
        os.makedirs(self.ckpt_dir, exist_ok=True)
        self._state_path = os.path.join(self.ckpt_dir, "state.json")
        cand_path = os.path.join(self.ckpt_dir, "candidates.json")
        self._scanned_path = os.path.join(self.ckpt_dir, "scanned.jsonl")
        self._results_path = os.path.join(self.ckpt_dir, "results.jsonl")

        resumed = False
        if os.path.isfile(self._state_path) and os.path.isfile(cand_path):
            try:
                self.state = json.load(open(self._state_path, encoding="utf-8"))
                self.candidates = json.load(open(cand_path, encoding="utf-8"))
                self.scanned = _read_jsonl(self._scanned_path)
                self.results = _read_jsonl(self._results_path)
                resumed = True
            except Exception:
                self.state = {}
                self.candidates = []
                self.scanned = []
                self.results = []
                shutil.rmtree(self.ckpt_dir, ignore_errors=True)
                os.makedirs(self.ckpt_dir, exist_ok=True)
        if not resumed:
            self.state = {
                "province": self.province, "city": self.city, "county": self.county,
                "site": self.site_id, "preset": self.preset_name,
                "keywords": self.keywords, "exclude": self.exclude_keywords,
                "and_keywords": self.and_keywords, "not_keywords": self.not_keywords,
                "filtering": self.filtering, "only_valid": self.only_valid,
                "total": 0, "page_count": 0, "page_fetched": 0, "list_done": False,
            }
            _atomic_json(self._state_path, self.state)

        if resumed:
            self._notice("检测到未完成任务：已扫描 %d 家，已命中 %d 家，自动继续。" % (
                len(self.scanned), len(self.results)))

        self._notice("正在建立采集会话（后台无头浏览器）...")
        t0 = time.time()
        w = max(2, min(32, int(self.workers or 8)))
        self.pool = HttpPool(self._notice, self.cancel_event, rotate_every=self.rotate_requests,
                             min_interval=0.02, max_concurrent=min(48, max(w, w * 2)))
        self._check_cancel()
        self._notice("会话已就绪（用时 %.1fs），开始采集..." % (time.time() - t0))

        # Phase 1 / Phase 2
        quota = self.max_count
        quota_reached = False
        if quota > 0:
            # 上限模式：完整候选列表（相关度优先排序），并行核验，采满 N 家立即停止
            if not self.state.get("list_done") or not self.candidates:
                self._fetch_list()
            total_orgs = len(self.candidates)
            if total_orgs == 0:
                return self._finish(total=0)
            need = quota - len(self.results)
            if need <= 0:
                self._notice("已采集满 %d 家符合条件机构，停止后续扫描。" % quota)
                return self._finish(total=total_orgs, quota_reached=True)
            self._notice("本次上限：%d 家符合条件机构（还需 %d 家）；候选共 %d 家，按环境相关度优先并行核验，采满即停。" % (
                quota, need, total_orgs))
            done_ids = {_clean(x.get("certId")) for x in self.scanned}
            pending = [r for r in self.candidates if _clean(r.get("certId")) not in done_ids]
            workers = self.workers
            cancelled = False
            stop_submit = threading.Event()
            ex = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="collect")
            inflight = {}
            it = iter(pending)

            def _fill():
                while (len(inflight) < workers and not self.cancel_event.is_set()
                       and not stop_submit.is_set()):
                    row = next(it, None)
                    if row is None:
                        break
                    inflight[ex.submit(self._process_one, row)] = row

            try:
                _fill()
                while inflight:
                    if self.cancel_event.is_set():
                        cancelled = True
                        break
                    done, _ = wait(list(inflight.keys()), timeout=0.4,
                                   return_when=FIRST_COMPLETED)
                    for f in done:
                        row = inflight.pop(f, None)
                        try:
                            rec = f.result()
                        except CollectCancelled:
                            cancelled = True
                            break
                        self._record(rec)
                        self._progress("detail", len(self.scanned), total_orgs, len(self.results),
                                       {"current": rec.get("entName", "")})
                        self._log_result(rec)
                        if rec.get("matched"):
                            self.hit_cb(rec)
                        if len(self.results) >= quota:
                            quota_reached = True
                            stop_submit.set()
                            break
                    if quota_reached or cancelled:
                        break
                    _fill()
                if quota_reached:
                    for f in list(inflight):
                        f.cancel()
            finally:
                # 采满立即返回；仍未完成的大机构尾任务在连接池关闭后会自行结束，不再阻塞整批
                ex.shutdown(wait=not quota_reached and not self.cancel_event.is_set(), cancel_futures=True)
            if cancelled or self.cancel_event.is_set():
                raise CollectCancelled()
            self._retry_failed_once()
            if len(self.results) >= quota:
                quota_reached = True
            if quota_reached:
                self._notice("已采集满 %d 家符合条件机构，停止后续扫描（共扫描 %d 家）。" % (
                    quota, len(self.scanned)))
            else:
                self._notice("已扫描到列表末尾，共扫描 %d 家，符合条件 %d 家。" % (
                    len(self.scanned), len(self.results)))
            return self._finish(total=total_orgs, quota_reached=quota_reached)

        # 全部模式：一次性拉取全量列表，按并发批次核验全部机构
        if not self.state.get("list_done"):
            self._fetch_list()
        total = len(self.candidates)
        if total == 0:
            return self._finish(total=0)
        done_ids = {_clean(x.get("certId")) for x in self.scanned}
        pending = [r for r in self.candidates if _clean(r.get("certId")) not in done_ids]
        self._notice("未设置采集上限，将核验全部候选机构（共 %d 家）。" % len(pending))
        workers = self.workers
        batch_size = max(workers * 4, 24)
        cancelled = False
        ex = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="collect")
        try:
            for bstart in range(0, len(pending), batch_size):
                self._check_cancel()
                batch = pending[bstart:bstart + batch_size]
                futs = {ex.submit(self._process_one, row): row for row in batch}
                for f in as_completed(futs):
                    if self.cancel_event.is_set():
                        cancelled = True
                        break
                    rec = f.result()
                    self._record(rec)
                    self._progress("detail", len(self.scanned), total, len(self.results),
                                   {"current": rec.get("entName", "")})
                    self._log_result(rec)
                    if rec.get("matched"):
                        self.hit_cb(rec)
                if cancelled:
                    break
        finally:
            ex.shutdown(wait=False, cancel_futures=True)
        if cancelled or self.cancel_event.is_set():
            raise CollectCancelled()
        self._retry_failed_once()
        return self._finish(total=total)

    def _log_result(self, rec):
        if rec.get("queryError"):
            self._notice("查询失败：%s（%s），已标记待复核" % (
                rec.get("entName", ""), rec.get("queryError", "")[:80]))
        elif rec.get("matched"):
            items = rec.get("hitSummary") or ""
            self._notice("命中 [%d] %s（%s）｜能力 %d/%d 项：%s" % (
                len(self.results), rec.get("entName", ""), rec.get("cerCode", ""),
                rec.get("hitCount", 0), rec.get("abilityTotal", 0), items or "—"))

    def _list_query(self, page, addr=None, page_size="100"):
        return {
            "pageNum": str(page), "pageSize": str(page_size),
            "entName": "", "addr": self.province if addr is None else addr,
            "issAuthName": "",
            "cerCode": "", "standardName": "", "standardCode": "",
            "parentName": "", "typeName": "", "itemName": "",
            # 平台限制（实测 2026-12）：列表接口仅接受 isValidate=01，
            # 传空/其他值一律返回 0 行，故候选清单天然只含有效证书机构。
            # only_valid=False 仅影响明细核验阶段是否跳过非 01 证书。
            "isValidate": "01",
        }

    def _list_term_rows_ex(self, pool, term, cancel_event=None, page_size="1000"):
        """按单个地址检索词拉取全部页，返回 (rows, api_total)。

        官网列表接口可能忽略 pageSize=1000 而按 100 条分页，因此按首页实际
        返回行数推算所需页数，确保取回行数与官网 total 一致；空页允许重试一次，
        避免偶发空响应造成静默少采、与人工查询数量不符。
        """
        first = pool.request("POST", Q_ORG, data=self._list_query(1, addr=term, page_size=page_size))
        first_rows = first.get("rows") or []
        rows = list(first_rows)
        api_total = int(first.get("total") or 0)
        page_count = min(80, max(1, int(first.get("pageCount") or 1)))
        actual_size = len(first_rows)
        if actual_size > 0 and api_total > actual_size:
            page_count = max(page_count, min(200, (api_total + actual_size - 1) // actual_size))
        empty = 0
        for p in range(2, page_count + 1):
            if cancel_event is not None and cancel_event.is_set():
                raise CollectCancelled()
            if api_total and len(rows) >= api_total:
                break
            pj = pool.request("POST", Q_ORG, data=self._list_query(p, addr=term, page_size=page_size))
            got = pj.get("rows") or []
            if not got:
                empty += 1
                if empty >= 2:
                    break
                continue
            empty = 0
            rows.extend(got)
        if api_total and len(rows) < api_total:
            self._notice("提示：地区“%s”官网总数 %d，实际取回 %d 行，请复核网络或列表分页。" % (
                term, api_total, len(rows)))
        return rows, api_total

    def _list_term_rows(self, pool, term, cancel_event=None, page_size="1000"):
        """按单个地址检索词拉取全部页（接口 addr 为模糊匹配，用词需够具体）。"""
        rows, _total = self._list_term_rows_ex(pool, term, cancel_event, page_size)
        return rows

    _NAT_CACHE_TTL = 8 * 3600
    _NAT_PAGE_SIZE = 1000
    _ROW_KEYS = ("certId", "entName", "addr", "cerCode", "cerState", "issAuthName",
                 "issBlicDate", "valTo", "contactName", "contactTel")

    def _national_cache_path(self):
        base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
        d = os.path.join(base, "肯度网工作助手", "cache")
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, "national_orgs_v1.json")

    def _fetch_national_rows(self):
        """读取全国有效证书机构目录（分页 1000，一次读取后各省共用并落盘缓存）。

        官网列表 interface 只支持地址模糊查询，按省/市名逐词查会漏掉省名写法不规范的机构；
        全国目录一次取回后按地址行政区划判断归属，候选完整且各省共享缓存。
        """
        path = self._national_cache_path()
        try:
            if os.path.isfile(path) and time.time() - os.path.getmtime(path) < self._NAT_CACHE_TTL:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
                rows = data.get("rows") if isinstance(data, dict) else data
                if isinstance(rows, list) and len(rows) > 0:
                    self._notice("已读取全国机构目录缓存（%d 家有效证书机构）。" % len(rows))
                    return rows
        except Exception:
            pass
        t0 = time.time()
        self._notice("正在读取全国检验检测机构目录（约 6 万家，一次读取各省共用）...")
        first = self.pool.request("POST", Q_ORG, data=self._list_query(1, addr="",
                                                                     page_size=str(self._NAT_PAGE_SIZE)))
        total = int(first.get("total") or 0)
        page_count = int(first.get("pageCount") or 0)
        rows_by_page = {1: first.get("rows") or []}
        if total <= 0:
            return []
        if page_count <= 1:
            page_count = max(1, (total + self._NAT_PAGE_SIZE - 1) // self._NAT_PAGE_SIZE)
        if page_count > 1:
            ex = ThreadPoolExecutor(max_workers=4, thread_name_prefix="nat-list")
            try:
                futs = {}
                for p in range(2, page_count + 1):
                    data = self._list_query(p, addr="", page_size=str(self._NAT_PAGE_SIZE))
                    futs[ex.submit(self.pool.request, "POST", Q_ORG, None, data)] = p
                done = 1
                for f in as_completed(futs):
                    if self.cancel_event.is_set():
                        raise CollectCancelled()
                    p = futs[f]
                    j = f.result()
                    rows_by_page[p] = j.get("rows") or []
                    done += 1
                    if done % 10 == 0:
                        self.progress_cb("list", done, page_count, 0, {"total": len(rows_by_page)})
            finally:
                ex.shutdown(wait=not self.cancel_event.is_set(), cancel_futures=True)
        if self.cancel_event.is_set():
            raise CollectCancelled()
        raw = []
        for p in range(1, page_count + 1):
            raw.extend(rows_by_page.get(p) or [])
        if not raw or (total and len(raw) < int(total * 0.9)):
            raise RuntimeError("全国机构目录读取不完整（%d/%d）" % (len(raw), total))
        rows = [{k: r.get(k) for k in self._ROW_KEYS if r.get(k) is not None} for r in raw]
        try:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"ts": time.time(), "total": len(rows), "rows": rows}, f,
                          ensure_ascii=False, separators=(",", ":"))
            os.replace(tmp, path)
        except Exception as e:
            self._notice("机构目录缓存写入失败：%s" % str(e)[:60])
        self._notice("全国机构目录读取完成：%d 家，用时 %.1fs。" % (len(rows), time.time() - t0))
        self.progress_cb("list", page_count, page_count, 0, {"total": len(rows)})
        return rows

    def _fetch_list(self, terms=None, label="按省检索"):
        """构建候选机构列表。

        口径（2026-12-24 修复）：
        1) 官方列表：与人工在官网「机构地址」输入省份全称查询完全一致，直接采用官网
           返回的全部行与总数（不再二次过滤），保证列表数量与人工查询逐一相等；
        2) 补充候选：再按地市词检索，把地址未写省名但确属本省的机构补入（避免漏采），
           补充数量单独记录（supplement_total），官网列表数（official_total）保持与官网一致；
        3) 返回前按环境相关名称优先排序，仅影响上限模式的核验顺序，不改变命中判定。
        """
        t0 = time.time()
        self._notice("正在读取【%s】检验检测机构列表（%s）..." % (self.province, label))
        rows_by_id = {}
        official_ids = set()
        official_total = 0
        official_unique = 0
        supplement_total = 0
        alias_total = 0
        alias_in_province = 0
        alias_out_of_province = 0
        supplement_terms = []
        lock = threading.Lock()
        order = {"n": 0}
        total_terms = 1
        done_terms = 0

        def _add(rows, official=False, require_province=False):
            added = 0
            for r in rows or []:
                cid = _clean(r.get("certId"))
                if not cid:
                    continue
                if require_province and not _regions.addr_in_province(_clean(r.get("addr")), self.province):
                    continue
                if not self._region_ok(r):
                    continue
                with lock:
                    if cid in rows_by_id:
                        continue
                    rows_by_id[cid] = (order["n"], r)
                    order["n"] += 1
                    if official:
                        official_ids.add(cid)
                    added += 1
            if official:
                for r in rows or []:
                    cid = _clean(r.get("certId"))
                    if cid:
                        official_ids.add(cid)
            return added

        workers = max(2, min(8, int(self.workers or 8)))

        def _run_terms(term_list, official=False, require_province=True, track=False):
            nonlocal total_terms, done_terms
            terms_uniq = [t for t in dict.fromkeys(term_list) if t]
            if not terms_uniq:
                return
            total_terms = max(total_terms, done_terms + len(terms_uniq))
            ex = ThreadPoolExecutor(max_workers=max(2, min(workers, len(terms_uniq))),
                                    thread_name_prefix="list-q")
            try:
                futs = {ex.submit(self._list_term_rows, self.pool, t, self.cancel_event): t
                        for t in terms_uniq}
                for f in as_completed(futs):
                    if self.cancel_event.is_set():
                        raise CollectCancelled()
                    term = futs[f]
                    try:
                        rows = f.result()
                    except CollectCancelled:
                        raise
                    except Exception as e:
                        self._notice("地区检索（%s）失败：%s" % (term, str(e)[:60]))
                        rows = []
                    added = _add(rows, official=official, require_province=require_province)
                    if track:
                        supplement_terms.append({"term": term, "rows": len(rows), "added": added})
                    done_terms += 1
                    self.progress_cb("list", done_terms, max(total_terms, done_terms), 0,
                                     {"total": len(rows_by_id), "current": term})
                    if done_terms % 15 == 0:
                        self._notice("已检索地区 %d/%d，候选 %d 家…" % (
                            done_terms, max(total_terms, done_terms), len(rows_by_id)))
            finally:
                ex.shutdown(wait=not self.cancel_event.is_set(), cancel_futures=True)

        if terms is not None:
            # 试采快速抽样：仅使用传入的省/地市词
            _run_terms(list(terms), official=True, require_province=True)
        else:
            province = self.province
            short = _regions._province_short(province)
            # 0) 人工口径对照：官网「机构地址」输入省份简称（如“山东”）的模糊查询总数。
            #    该结果含地址中出现“山东路/洪山东桥”等外省机构，仅用于与人工数量对齐，
            #    不直接作为候选，避免采集到外省机构。
            if short and short != province:
                try:
                    alias_rows, alias_api_total = self._list_term_rows_ex(
                        self.pool, short, self.cancel_event)
                    alias_total = alias_api_total if alias_api_total > 0 else len(alias_rows)
                    alias_in_province = sum(1 for r in alias_rows
                                            if _regions.addr_in_province(_clean(r.get("addr")), province))
                    alias_out_of_province = max(0, len(alias_rows) - alias_in_province)
                    self._notice("【%s】官网输入“%s”（人工常用口径）共 %d 家，其中本省 %d 家、"
                                 "地址含“%s”字样但属外省 %d 家（已自动剔除）。" % (
                                     province, short, alias_total, alias_in_province,
                                     short, alias_out_of_province))
                except Exception as e:
                    self._notice("官网简称对照查询失败（不影响候选）：%s" % str(e)[:60])
            # 1) 官方纯净口径：地址含省份全称的全部机构（与官网输入省份全称查询一致）
            official_rows, official_api_total = self._list_term_rows_ex(
                self.pool, province, self.cancel_event)
            _add(official_rows, official=True, require_province=False)
            official_unique = len(official_ids)
            official_total = official_api_total if official_api_total > 0 else official_unique
            self._notice("【%s】官网输入“%s”共 %d 家（有效证书，去重后 %d 家）。" % (
                province, province, official_total, official_unique))
            self.progress_cb("list", max(1, done_terms), max(1, done_terms), 0,
                             {"total": len(rows_by_id), "official_total": official_total,
                              "official_unique": official_unique, "alias_total": alias_total,
                              "alias_in_province": alias_in_province,
                              "alias_out_of_province": alias_out_of_province,
                              "supplement_total": 0, "current": province})
            # 2) 补充：按地市检索地址未写省名但确属本省的机构（防止漏采）
            cities = [c for c in (_regions.PROVINCE_CITIES.get(province) or []) if c != province]
            if cities:
                _run_terms(cities, official=False, require_province=True, track=True)
            # 简称对照里确属本省、但地市词未覆盖的机构兜底并入（零额外请求，提升召回）
            if short and short != province and alias_rows:
                alias_added = _add([r for r in alias_rows
                                    if _regions.addr_in_province(_clean(r.get("addr")), province)],
                                   official=False, require_province=True)
                if alias_added:
                    supplement_terms.append({"term": "简称对照补充", "rows": alias_in_province,
                                             "added": alias_added})
            supplement_total = max(0, len(rows_by_id) - official_unique)
            if cities:
                self._notice("【%s】地市补充 %d 家（%d 个地市词，均为地址未写省名的本省机构；"
                             "来源明细见“口径说明”）。" % (
                                 province, supplement_total, len(cities)))
        if self.cancel_event.is_set():
            raise CollectCancelled()

        # 排序：名称明显偏环境检测/环保的机构优先，其余保持顺序（仍全部核验，仅影响命中上限时的取样顺序）
        env_words = ("环境", "环保", "生态", "环检", "环测", "环科", "监测")

        def _rank(item):
            idx, r = item
            name = _clean(r.get("entName"))
            prio = 0 if any(w in name for w in env_words) else 1
            return (prio, idx)

        ordered = [r for _, r in sorted(rows_by_id.values(), key=_rank)]
        self.candidates = ordered
        self.state.update({
            "total": len(ordered), "official_total": official_total,
            "official_unique": official_unique if terms is None else len(ordered),
            "alias_total": alias_total, "alias_in_province": alias_in_province,
            "alias_out_of_province": alias_out_of_province,
            "supplement_total": supplement_total,
            "supplement_terms": sorted(supplement_terms, key=lambda x: -x["added"]),
            "page_count": max(total_terms, done_terms),
            "page_fetched": max(total_terms, done_terms), "list_done": True,
        })
        _atomic_json(os.path.join(self.ckpt_dir, "candidates.json"), self.candidates)
        _atomic_json(self._state_path, self.state)
        if terms is None:
            self._notice("【%s】候选整理完成：官网列表 %d 家 + 补充 %d 家 = 共核验 %d 家，用时 %.1fs。" % (
                self.province, official_total, supplement_total, len(ordered), time.time() - t0))
        else:
            self._notice("【%s】候选整理完成：%d 家，用时 %.1fs。" % (
                self.province, len(ordered), time.time() - t0))
        self.progress_cb("list", max(total_terms, done_terms, 1), max(total_terms, done_terms, 1),
                         0, {"total": len(ordered), "official_total": official_total,
                             "official_unique": self.state.get("official_unique", 0),
                             "alias_total": alias_total, "alias_in_province": alias_in_province,
                             "alias_out_of_province": alias_out_of_province,
                             "supplement_total": supplement_total,
                             "supplement_terms": self.state.get("supplement_terms", [])})

    def _fetch_site_abilities(self, site_id):
        """拉取一个场所的全部能力明细；页数多时并发翻页，避免数万条能力的大机构拖慢整轮采集。"""
        params0 = {
            "pageNum": "1", "pageSize": "500", "siteId": site_id,
            "parentName": "", "typeName": "", "itemName": "",
            "standardName": "", "standardCode": "",
        }
        first = self.pool.request("GET", Q_ABILITY, params=params0)
        rows0 = first.get("rows") or []
        pc = min(400, max(1, int(first.get("pageCount") or 1)))
        total = int(first.get("total") or 0)
        if not rows0 or pc <= 1:
            return list(rows0)
        # 小机构顺序翻页；大机构（>=6 页）并发翻页
        if pc < 6:
            out = list(rows0)
            got = len(rows0)
            for pn in range(2, pc + 1):
                self._check_cancel()
                ab = self.pool.request("GET", Q_ABILITY, params=dict(params0, pageNum=str(pn)))
                rows = ab.get("rows") or []
                if not rows:
                    break
                out.extend(rows)
                got += len(rows)
                if total > 0 and got >= total:
                    break
            return out
        pages = {1: rows0}
        ex = ThreadPoolExecutor(max_workers=3, thread_name_prefix="ability")
        try:
            futs = {ex.submit(self.pool.request, "GET", Q_ABILITY,
                              dict(params0, pageNum=str(pn))): pn
                    for pn in range(2, pc + 1)}
            for f in as_completed(futs):
                if self.cancel_event.is_set():
                    raise CollectCancelled()
                pn = futs[f]
                try:
                    ab = f.result()
                except CollectCancelled:
                    raise
                pages[pn] = ab.get("rows") or []
        finally:
            ex.shutdown(wait=not self.cancel_event.is_set(), cancel_futures=True)
        out = []
        for pn in range(1, pc + 1):
            out.extend(pages.get(pn) or [])
        return out

    def _check_places(self, cert_id, rec_city, places):
        """校验官网返回的场所数据是否与当前机构一致（官网偶发返回别家场所/能力）。

        注意：早期版本用全局 siteId->certId 归属表拦截“场所编号与其他机构重复”，
        但官网 siteId 允许被不同证书/机构复用，且归属表随扫描进度单调膨胀，
        导致越往后误杀越多（精准度随进度下降）。现仅保留单机构内的地址一致性
        软警告，由 _process_one 记录到 placeWarn，不再因此跳过能力核验。
        """
        warns = []
        for pl in (places or []):
            if not isinstance(pl, dict):
                continue
            paddr = _clean(pl.get("addr"))
            ptype = _clean(pl.get("placeType"))
            if paddr and (ptype in ("", "主场所") or len(places) == 1):
                pcity, _pc = split_city_county(paddr, self.province)
                if pcity and rec_city and pcity != rec_city:
                    warns.append("场所地址(%s)与注册地(%s)不一致" % (pcity, rec_city))
        out = []
        for w in warns:
            if w not in out:
                out.append(w)
        return out

    def _process_one(self, row):
        """单家机构核验（工作线程执行，不修改共享列表）。"""
        if self.cancel_event.is_set():
            raise CollectCancelled()
        cert_id = _clean(row.get("certId"))
        ent_name = _clean(row.get("entName"))
        cert_state = _clean(row.get("cerState"))
        state_text = CERT_STATUS.get(cert_state, cert_state or "未知")
        addr = _clean(row.get("addr"))
        cer_code = _clean(row.get("cerCode"))
        city, county = split_city_county(addr, self.province)
        base = {
            "certId": cert_id, "entName": ent_name, "addr": addr,
            "cerCode": cer_code, "cerState": cert_state, "cerStateText": state_text,
            "issAuthName": _clean(row.get("issAuthName")),
            "issBlicDate": _clean(row.get("issBlicDate")),
            "valTo": _clean(row.get("valTo")),
            "contactName": _clean(row.get("contactName")),
            "contactTel": _clean(row.get("contactTel")),
            "sourceUrl": DETAIL_URL + cert_id,
            "city": city, "county": county,
        }
        if self.only_valid and cert_state != "01":
            return dict(base, matched=False, hitSummary="", scopeText="", subcats=[],
                        basis="证书%s，按“仅有效证书”排除" % state_text,
                        abilityTotal=0, hitCount=0, catCounts={}, catItems={})
        try:
            pj = self.pool.request("POST", Q_PLACE,
                                   data={"certId": cert_id, "pageNum": "1", "pageSize": "50"})
            places = pj.get("rows") or []
            warns = self._check_places(cert_id, city, places)
            if warns:
                # 软警告：保留核验，避免因跨机构 siteId 复用或地址写法差异误杀
                base["placeWarn"] = "；".join(warns)
            abilities = []
            for pl in places:
                if self.cancel_event.is_set():
                    raise CollectCancelled()
                site_id = _clean(pl.get("siteId"))
                if not site_id:
                    continue
                abilities.extend(self._fetch_site_abilities(site_id))
            matched, hit_rows, hit_blobs = self._match(abilities)
            if _v76cats is not None:
                cat_counts, cat_items = _v76cats.classify_abilities(abilities, env_keywords=self.env_keywords)
            else:
                cat_counts, cat_items = {}, {}
            items = []
            for ar in hit_rows:
                it = _clean(ar.get("itemName")) or _clean(ar.get("standardName"))
                if it and it not in items:
                    items.append(it)
            subcats = classify_subcats(hit_blobs) if self.filtering and matched else []
            ability_total = len(abilities)
            basis = ""
            hit_summary = ""
            hit_count = len(hit_rows)
            if self.category_filter and _v76cats is not None:
                # 业务范围分类口径：只把所选分类命中的机构视为命中
                sel_items = []
                for key in self.category_filter:
                    for it in (cat_items.get(key) or []):
                        if it and it not in sel_items:
                            sel_items.append(it)
                hit_count = sum(int(cat_counts.get(k, 0) or 0) for k in self.category_filter)
                if _v76cats is not None:
                    matched = _v76cats.org_match(
                        cat_counts, ability_total, self.category_filter,
                        self.env_min_items or _v76cats.DEFAULT_ENV_MIN_ITEMS,
                        self.env_min_ratio or _v76cats.DEFAULT_ENV_MIN_RATIO)
                else:
                    matched = hit_count > 0
                hit_summary = "、".join(sel_items[:4])
                items = sel_items
                basis = "证书%s；场所能力明细共 %d 项，%s命中 %d 项" % (
                    state_text, ability_total,
                    "+".join(_v76cats.CATEGORY_LABELS.get(k, k) for k in self.category_filter),
                    hit_count)
            elif self.filtering:
                basis = "证书%s；场所能力明细共 %d 项，命中 %d 项" % (
                    state_text, ability_total, len(hit_rows))
                hit_summary = "、".join(items[:4])
            else:
                basis = "证书%s；场所能力明细共 %d 项（未筛选）" % (state_text, ability_total)
                hit_summary = ""
            if base.get("placeWarn"):
                basis += "（场所提示：%s，建议复核）" % base["placeWarn"]
            return dict(base, matched=bool(matched), hitSummary=hit_summary,
                        scopeText="；".join(items[:20]), subcats=subcats, basis=basis,
                        abilityTotal=ability_total, hitCount=hit_count,
                        catCounts=cat_counts, catItems=cat_items)
        except CollectCancelled:
            raise
        except Exception as e:
            return dict(base, matched=False, hitSummary="", scopeText="", subcats=[],
                        basis="能力明细查询失败：%s" % str(e)[:120], abilityTotal=0,
                        hitCount=0, queryError=str(e)[:200], catCounts={}, catItems={})

    def _match(self, ability_rows):
        ok = []
        for ar in ability_rows:
            item = _clean(ar.get("itemName"))
            core = [_clean(ar.get(k)) for k in ("parentName", "typeName", "itemName")]
            if item and item not in ("/", "无"):
                # 有明确能力项目名时，只按能力项目/类别匹配，避免标准名中的通用词造成误命中
                blob = " ".join(x for x in core if x)
            else:
                blob = " ".join(_clean(ar.get(k)) for k in (
                    "parentName", "typeName", "itemName", "standardName", "standardCode"))
            if self.filtering:
                if any(ex and ex in blob for ex in self.exclude_keywords):
                    continue
                if any(ex and ex in blob for ex in self.not_keywords):
                    continue
            ok.append((ar, blob))
        if not self.filtering:
            return True, [ar for ar, _ in ok], [b for _, b in ok]
        if self.keywords:
            hits = [(ar, b) for ar, b in ok if any(kw in b for kw in self.keywords)]
        else:
            hits = list(ok)
        if self.and_keywords:
            all_blob = " ".join(b for _, b in ok)
            if not all(ak in all_blob for ak in self.and_keywords):
                return False, [], []
        if not hits:
            return False, [], []
        return True, [ar for ar, _ in hits], [b for _, b in hits]

    def _record(self, rec):
        self.scanned.append(rec)
        _append_jsonl(self._scanned_path, rec)
        if rec.get("matched"):
            self.results.append(rec)
            _append_jsonl(self._results_path, rec)

    @staticmethod
    def _rewrite_jsonl(path, records):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            for r in records:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        os.replace(tmp, path)

    def _retry_failed_once(self):
        """任务收尾前，把本轮查询失败（queryError）的机构自动再重跑一遍。"""
        failed_items = [(i, rec) for i, rec in enumerate(self.scanned) if rec.get("queryError")]
        if not failed_items:
            return
        self._notice("发现 %d 家能力明细查询失败，自动重跑一遍…" % len(failed_items))
        cand_map = {_clean(r.get("certId")): r for r in self.candidates}
        tasks = []
        for i, old in failed_items:
            row = cand_map.get(_clean(old.get("certId")))
            if row is not None:
                tasks.append((i, old, row))
        if not tasks:
            return
        recovered = 0
        still_fail = 0
        ex = ThreadPoolExecutor(max_workers=min(self.workers, len(tasks)), thread_name_prefix="retry")
        try:
            futs = {ex.submit(self._process_one, row): (i, old) for i, old, row in tasks}
            for f in as_completed(futs):
                if self.cancel_event.is_set():
                    raise CollectCancelled()
                i, old = futs[f]
                try:
                    rec = f.result()
                except CollectCancelled:
                    raise
                except Exception as e:
                    rec = dict(old, queryError=str(e)[:200], basis="能力明细查询失败：%s" % str(e)[:120])
                self.scanned[i] = rec
                if rec.get("queryError"):
                    still_fail += 1
                    self._notice("重试仍失败：%s（%s）" % (rec.get("entName", ""), str(rec.get("queryError"))[:60]))
                    continue
                recovered += 1
                if rec.get("matched") and not old.get("matched"):
                    if not any(_clean(x.get("certId")) == _clean(rec.get("certId")) for x in self.results):
                        self.results.append(rec)
                        self._log_result(rec)
                        self.hit_cb(rec)
                elif not rec.get("matched"):
                    self._notice("重试成功但未命中：%s" % rec.get("entName", ""))
        finally:
            ex.shutdown(wait=not self.cancel_event.is_set(), cancel_futures=True)
        if self.max_count > 0 and len(self.results) >= self.max_count:
            order = {_clean(r.get("certId")): i for i, r in enumerate(self.candidates)}
            self.results.sort(key=lambda x: order.get(_clean(x.get("certId")), 10 ** 9))
            self.results = self.results[:self.max_count]
        if self._scanned_path:
            self._rewrite_jsonl(self._scanned_path, self.scanned)
        if self._results_path:
            self._rewrite_jsonl(self._results_path, self.results)
        self._notice("失败项自动重跑完成：恢复 %d 家，仍失败 %d 家。" % (recovered, still_fail))

    def _finish(self, total, quota_reached=False):
        from exporter import export_report
        failed = sum(1 for x in self.scanned if x.get("queryError"))
        note = ""
        if failed:
            note = "其中 %d 家能力明细查询失败，未纳入命中，请复核“全部扫描明细”。" % failed
        out = ""
        if self.auto_export:
            self._notice("采集结束：共扫描 %d 家，符合条件 %d 家%s。正在生成 Excel..." % (
                len(self.scanned), len(self.results), ("，查询失败 %d 家" % failed) if failed else ""))
            out = export_report(
                self.output_path, self.province, self.preset_name, self.keywords,
                self.filtering, self.only_valid, self.scanned, self.results, note=note,
                columns=self.export_columns, split_city=self.split_city,
                region_text=self._region_text(), and_keywords=self.and_keywords,
                not_keywords=self.not_keywords,
            )
            self._notice("Excel 已生成：%s" % out)
        else:
            self._notice("采集结束：共扫描 %d 家，符合条件 %d 家%s。未开启自动导出，请在结果页勾选后点击“导出所选”。" % (
                len(self.scanned), len(self.results), ("，查询失败 %d 家" % failed) if failed else ""))
        shutil.rmtree(self.ckpt_dir, ignore_errors=True)
        self._progress("done", len(self.scanned), total or len(self.scanned), len(self.results))
        return {
            "ok": True, "cancelled": False, "output": out,
            "scanned": len(self.scanned), "hits": len(self.results), "failed": failed,
            "quota_reached": bool(quota_reached), "auto_export": self.auto_export,
        }


def _make_ephemeral_task(spec, workers=8, log_cb=None, cancel_event=None):
    """构造不落盘断点、不触发自动导出的临时 CollectTask，用于试跑与失败重跑。"""
    single = len(spec.get("provinces") or [spec.get("province")]) == 1
    task = CollectTask(
        province=spec.get("province", ""),
        keywords=spec.get("keywords", []),
        exclude_keywords=spec.get("exclude", []),
        filtering=bool(spec.get("filtering", True)),
        preset_name=spec.get("preset", ""),
        only_valid=bool(spec.get("only_valid", True)),
        output_path="", max_count=0, workers=workers,
        log_cb=log_cb or (lambda s: None), cancel_event=cancel_event or threading.Event(),
        city=spec.get("city", "") if single else "",
        county=spec.get("county", "") if single else "",
        and_keywords=spec.get("and_keywords", []),
        not_keywords=spec.get("not_keywords", []),
        auto_export=False, site_id=spec.get("site_id", "cnca"),
    )
    task.ckpt_dir = os.path.join(tempfile.gettempdir(), "kendu_ephemeral_" + uuid.uuid4().hex[:10])
    return task


def preview_collect(spec, sample_size=20, log_cb=None, cancel_event=None):
    """采集前条件试跑：按当前规则核验前 N 家候选机构，返回命中率、速率与样例，不写正式进度。"""
    sample_size = max(5, min(50, int(sample_size or 20)))
    cancel_event = cancel_event or threading.Event()
    logs = log_cb or (lambda s: None)
    task = _make_ephemeral_task(spec, workers=8, log_cb=logs, cancel_event=cancel_event)
    pool = None
    t0 = time.time()
    try:
        logs("试跑：正在建立会话并加载候选列表…")
        pool = HttpPool(logs, cancel_event)
        task.pool = pool
        candidates = []
        total_orgs = 0
        for page in range(1, 4):
            task._check_cancel()
            j = pool.request("POST", Q_ORG, data=task._list_query(page))
            rows = j.get("rows") or []
            if page == 1:
                total_orgs = int(j.get("total") or 0)
            candidates.extend(r for r in rows if task._region_ok(r))
            if len(candidates) >= sample_size or len(rows) < 100:
                break
        candidates = candidates[:sample_size]
        if not candidates:
            return {"ok": True, "scanned": 0, "hits": 0, "failed": 0, "total": total_orgs,
                    "elapsed": round(time.time() - t0, 1), "rate": 0, "samples": [],
                    "advice": "当前区域未取到候选机构，请检查省份 / 地市 / 区县条件。"}
        logs("试跑：已取 %d 家候选，开始按当前筛选规则核验…" % len(candidates))
        results = []
        ex = ThreadPoolExecutor(max_workers=8, thread_name_prefix="preview")
        try:
            futs = [ex.submit(task._process_one, row) for row in candidates]
            for f in as_completed(futs):
                task._check_cancel()
                results.append(f.result())
        finally:
            ex.shutdown(wait=not (cancel_event is not None and cancel_event.is_set()), cancel_futures=True)
        order = {_clean(r.get("certId")): i for i, r in enumerate(candidates)}
        results.sort(key=lambda r: order.get(_clean(r.get("certId")), 10 ** 9))
        hits = [r for r in results if r.get("matched")]
        failed = sum(1 for r in results if r.get("queryError"))
        elapsed = max(0.1, time.time() - t0)
        samples = [{"entName": r.get("entName", ""), "cerCode": r.get("cerCode", ""),
                    "city": r.get("city", ""), "hitCount": r.get("hitCount", 0),
                    "hitSummary": r.get("hitSummary", "")} for r in hits[:5]]
        advice = ""
        if failed:
            advice = "其中 %d 家查询失败，正式采集结束后可在“异常机构”页签重跑。" % failed
        elif not hits:
            advice = "前 %d 家未命中，建议放宽关键词或减少“同时具备 / 排除词”后再正式采集。" % len(results)
        logs("试跑完成：核验 %d 家，命中 %d 家，失败 %d 家，用时 %.1fs。" % (
            len(results), len(hits), failed, elapsed))
        return {"ok": True, "scanned": len(results), "hits": len(hits), "failed": failed,
                "total": total_orgs, "elapsed": round(elapsed, 1),
                "rate": round(len(results) / elapsed, 2), "samples": samples, "advice": advice}
    except CollectCancelled:
        return {"ok": False, "cancelled": True, "error": "试跑已停止"}
    except Exception as e:
        return {"ok": False, "error": str(e)[:200]}
    finally:
        if pool is not None:
            try:
                pool.close()
            except Exception:
                pass
        shutil.rmtree(task.ckpt_dir, ignore_errors=True)


def retry_failed_records(records, spec, log_cb=None, hit_cb=None, cancel_event=None):
    """仅对指定失败机构重新核验能力明细。返回 (恢复命中列表, 仍失败列表)。"""
    records = list(records or [])
    if not records:
        return [], []
    cancel_event = cancel_event or threading.Event()
    logs = log_cb or (lambda s: None)
    task = _make_ephemeral_task(spec, workers=8, log_cb=logs, cancel_event=cancel_event)
    task.hit_cb = hit_cb or (lambda rec: None)
    pool = None
    try:
        logs("手动重跑：正在建立会话…")
        pool = HttpPool(logs, cancel_event)
        task.pool = pool
        recovered = []
        still_failed = []
        ex = ThreadPoolExecutor(max_workers=8, thread_name_prefix="failed-retry")
        try:
            futs = {ex.submit(task._process_one, row): row for row in records}
            for f in as_completed(futs):
                if cancel_event.is_set():
                    raise CollectCancelled()
                row = futs[f]
                try:
                    rec = f.result()
                except CollectCancelled:
                    raise
                except Exception as e:
                    rec = dict(row, queryError=str(e)[:200], basis="能力明细查询失败：%s" % str(e)[:120])
                if rec.get("queryError"):
                    still_failed.append(rec)
                elif rec.get("matched"):
                    recovered.append(rec)
                    task.hit_cb(rec)
        finally:
            ex.shutdown(wait=not (cancel_event is not None and cancel_event.is_set()), cancel_futures=True)
        logs("手动重跑完成：恢复命中 %d 家，仍失败 %d 家。" % (len(recovered), len(still_failed)))
        return recovered, still_failed
    except CollectCancelled:
        logs("手动重跑已停止。")
        return [], list(records)
    except Exception as e:
        logs("手动重跑异常：%s" % str(e)[:160])
        return [], list(records)
    finally:
        if pool is not None:
            try:
                pool.close()
            except Exception:
                pass
        shutil.rmtree(task.ckpt_dir, ignore_errors=True)
