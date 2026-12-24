# -*- coding: utf-8 -*-
"""通用自定义网站采集器：按 CSS 选择器配置抓取列表页/详情摘要，支持分页与导出。"""
import csv
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36 Edg/147.0.0.0")

FONT = "微软雅黑"


def norm_text(s):
    return re.sub(r"\s+", " ", (s or "")).strip()


def fetch_page(session, url, encoding="auto", timeout=(6, 20)):
    r = session.get(url, timeout=timeout)
    r.raise_for_status()
    if encoding and encoding != "auto":
        r.encoding = encoding
    elif not r.encoding or r.encoding.lower() == "iso-8859-1":
        r.encoding = r.apparent_encoding or "utf-8"
    return r.text


def parse_list_page(html, base_url, cfg):
    soup = BeautifulSoup(html, "html.parser")
    list_sel = (cfg.get("list_selector") or "").strip()
    if not list_sel:
        raise ValueError("请填写列表项 CSS 选择器（例如 ul.list li）")
    try:
        nodes = soup.select(list_sel)
    except Exception as e:
        raise ValueError("列表项 CSS 选择器无效：%s" % e)
    out = []
    t_sel = (cfg.get("title_selector") or "").strip()
    l_sel = (cfg.get("link_selector") or "").strip()
    d_sel = (cfg.get("date_selector") or "").strip()
    for node in nodes:
        try:
            t_el = node.select_one(t_sel) if t_sel else node
        except Exception as e:
            raise ValueError("标题 CSS 选择器无效：%s" % e)
        if t_el is None:
            continue
        title = norm_text(t_el.get_text(" ", strip=True))
        if not title:
            title = norm_text(node.get_text(" ", strip=True))[:120]
        if not title:
            continue
        href = ""
        try:
            if l_sel:
                l_el = node.select_one(l_sel)
            else:
                l_el = t_el if getattr(t_el, "name", "") == "a" else node.find("a")
            if l_el is not None and l_el.get("href"):
                href = urljoin(base_url, l_el.get("href").strip())
        except Exception as e:
            raise ValueError("链接 CSS 选择器无效：%s" % e)
        date = ""
        if d_sel:
            try:
                d_el = node.select_one(d_sel)
                if d_el is not None:
                    date = norm_text(d_el.get_text(" ", strip=True))
            except Exception as e:
                raise ValueError("日期 CSS 选择器无效：%s" % e)
        if not date:
            m = re.search(r"(20\d{2}[-/年.]\d{1,2}[-/月.]\d{1,2})", norm_text(node.get_text(" ", strip=True)))
            if m:
                date = m.group(1)
        out.append({"title": title, "date": date, "url": href, "summary": "", "site": cfg.get("name") or ""})
    return out


def run_custom_crawl(cfg, log_cb=None, progress_cb=None, cancel_event=None, item_cb=None):
    log = log_cb or (lambda s: None)
    progress = progress_cb or (lambda *a: None)
    cancel_event = cancel_event
    template = (cfg.get("url_template") or "").strip()
    if not template:
        raise ValueError("请填写列表页 URL 模板")
    try:
        start_page = max(1, int(cfg.get("page_start") or 1))
        end_page = max(start_page, int(cfg.get("page_end") or start_page))
    except Exception:
        raise ValueError("页码需为整数")
    if end_page - start_page > 200:
        raise ValueError("单次最多抓取 200 页，请缩小页码范围")
    session = requests.Session()
    session.headers.update({
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
    })
    items = []
    seen = set()

    def check_cancel():
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("CANCELLED")

    total_pages = end_page - start_page + 1
    for idx, page in enumerate(range(start_page, end_page + 1), 1):
        check_cancel()
        if "{page}" in template:
            url = template.replace("{page}", str(page))
        else:
            url = template
        log("正在抓取第 %d 页（%d/%d）：%s" % (page, idx, total_pages, url))
        try:
            html = fetch_page(session, url, cfg.get("encoding") or "auto")
        except Exception as e:
            log("第 %d 页抓取失败：%s" % (page, str(e)[:120]))
            if page == start_page and total_pages == 1:
                raise ValueError("页面抓取失败：%s" % str(e)[:160])
            continue
        page_items = parse_list_page(html, url, cfg)
        new_items = []
        for it in page_items:
            key = it.get("url") or it.get("title")
            if key and key in seen:
                continue
            if key:
                seen.add(key)
            items.append(it)
            new_items.append(it)
        log("第 %d 页解析到 %d 条（新增 %d 条，累计 %d 条）。" % (page, len(page_items), len(new_items), len(items)))
        if item_cb and new_items:
            try:
                item_cb(new_items, "append")
            except Exception:
                pass
        progress("list", idx, total_pages, len(items))
        if page < end_page:
            time.sleep(0.25)

    detail_sel = (cfg.get("detail_selector") or "").strip()
    if detail_sel and items:
        log("开始抓取详情摘要（共 %d 条，线程 4）..." % len(items))
        check_cancel()

        local = __import__("threading").local()

        def detail_session():
            s = getattr(local, "s", None)
            if s is None:
                s = requests.Session()
                s.headers.update({"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"})
                local.s = s
            return s

        def fetch_item(it):
            # 停止信号：直接跳过剩余条目（不能抛异常，否则会被下面的 except 吞掉导致停不掉）
            if cancel_event is not None and cancel_event.is_set():
                return
            u = it.get("url")
            if not u:
                return
            try:
                html = fetch_page(detail_session(), u, cfg.get("encoding") or "auto")
                soup = BeautifulSoup(html, "html.parser")
                el = soup.select_one(detail_sel)
                if el is not None:
                    txt = norm_text(el.get_text(" ", strip=True))
                    it["summary"] = txt[:400]
            except Exception:
                pass

        done = 0
        cancelled_detail = False
        ex = ThreadPoolExecutor(max_workers=4)
        try:
            futs = [ex.submit(fetch_item, it) for it in items]
            for f in as_completed(futs):
                done += 1
                if done % 5 == 0 or done == len(items):
                    progress("detail", done, len(items), len(items))
                    try:
                        log("详情摘要进度 %d/%d" % (done, len(items)))
                    except Exception:
                        pass
                if cancel_event is not None and cancel_event.is_set() and not cancelled_detail:
                    cancelled_detail = True
                    log("已停止：剩余详情页不再抓取。")
                    break
        finally:
            ex.shutdown(wait=False, cancel_futures=True)
        if item_cb:
            try:
                item_cb(items, "sync")
            except Exception:
                pass
    return items


def export_custom(path, site_name, items, fmt="xlsx"):
    if fmt == "csv" or str(path).lower().endswith(".csv"):
        if not str(path).lower().endswith(".csv"):
            path += ".csv"
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["序号", "标题", "发布日期", "链接", "摘要", "来源网站"])
            for i, it in enumerate(items, 1):
                w.writerow([i, it.get("title", ""), it.get("date", ""), it.get("url", ""), it.get("summary", ""), site_name])
        return os.path.abspath(path)
    if not str(path).lower().endswith(".xlsx"):
        path += ".xlsx"
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "采集结果"
    ws.sheet_view.showGridLines = False
    thin = Side(style="thin", color="D9E2F3")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    headers = ["序号", "标题", "发布日期", "链接", "摘要", "来源网站"]
    for j, h in enumerate(headers, 1):
        c = ws.cell(row=1, column=j, value=h)
        c.font = Font(name=FONT, size=10, bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F4E79")
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = border
    ws.row_dimensions[1].height = 26
    for i, it in enumerate(items, 2):
        vals = [i - 1, it.get("title", ""), it.get("date", ""), it.get("url", ""), it.get("summary", ""), site_name]
        for j, v in enumerate(vals, 1):
            c = ws.cell(row=i, column=j, value=str(v)[:32000])
            c.font = Font(name=FONT, size=10)
            c.border = border
            c.alignment = Alignment(vertical="center", wrap_text=True, horizontal="center" if j in (1, 3) else "left")
            if j == 4 and v:
                c.hyperlink = str(v)
                c.font = Font(name=FONT, size=10, color="2563EB", underline="single")
    for j, w in enumerate([6, 52, 14, 46, 60, 18], 1):
        ws.column_dimensions[get_column_letter(j)].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = "A1:F%d" % (len(items) + 1)
    wb.save(path)
    return os.path.abspath(path)
