# -*- coding: utf-8 -*-
"""v7.6 自动导出：恰好 10 列 xlsx。

列顺序固定：
  企业名称 | 企业注册地址 | 联系人 | 联系方式 | 业务范围 | 证书编号 |
  证书有效期 | 优先级 | 备注 | 最后一次拨打时间

- 备注、最后一次拨打时间为空列（只写表头）；
- 第 10 列预设数字格式 00"月"00"日"（输入 1206 显示 12月06日），并加输入提示；
- 表头加粗、冻结首行、自动筛选、列宽预设、无合并单元格、无公式/宏。
"""
from __future__ import annotations

import os
import re
from datetime import date, datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

import v76_categories as cat
import v76_scoring as scoring

HEADERS = [
    "企业名称", "企业注册地址", "联系人", "联系方式", "业务范围",
    "证书编号", "证书有效期", "优先级", "备注", "最后一次拨打时间",
]
COLUMN_WIDTHS = [34, 18, 12, 26, 46, 20, 14, 8, 30, 18]
RESERVE_BLANK_ROWS = 300
TEL_DATE_FORMAT = '00"月"00"日"'
TEL_INPUT_PROMPT = "输入4位数字，如 1206 = 12月06日"
TEL_COLUMN_INDEX = 10  # J

HEADER_FONT = Font(name="微软雅黑", size=10, bold=True, color="1F3B4D")
HEADER_FILL = PatternFill("solid", fgColor="E8EEF3")
BODY_FONT = Font(name="微软雅黑", size=10)
THIN = Side(style="thin", color="DDE4EA")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
LEFT_CENTER = Alignment(horizontal="left", vertical="center")
CENTER = Alignment(horizontal="center", vertical="center")
WRAP_LEFT = Alignment(horizontal="left", vertical="center", wrap_text=True)


def format_date(value):
    """证书有效期解析为 YYYY-MM-DD；失败保留原文。"""
    if value is None:
        return ""
    text = str(value).strip()
    if not text:
        return ""
    m = re.match(r"^\s*((?:19|20)\d{2})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})", text)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).strftime("%Y-%m-%d")
        except ValueError:
            return text
    m = re.search(r"((?:19|20)\d{2})(\d{2})(\d{2})", text)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).strftime("%Y-%m-%d")
        except ValueError:
            return text
    if re.fullmatch(r"\d{10,13}", text):
        try:
            ts = int(text)
            if ts > 10 ** 12:
                ts = ts / 1000.0
            return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
        except Exception:
            return text
    return text


def format_region(rec, province_fallback=""):
    """企业注册地址：只保留 省 + 市（如「山东省 青岛市」；无市则省）。"""
    prov = str(rec.get("province") or province_fallback or "").strip()
    city = str(rec.get("city") or "").strip()
    if not city:
        addr = str(rec.get("addr") or "").strip()
        if addr:
            try:
                from presets import split_city_county
                city = split_city_county(addr, prov)[0] or ""
            except Exception:
                city = ""
    parts = [p for p in (prov, city) if p]
    return " ".join(parts)


def _scope_of(rec, categories):
    scope = rec.get("scope")
    if isinstance(scope, str) and scope:
        return scope
    return cat.scope_text(rec.get("catItems") or {}, categories)


def _contact_of(rec):
    contact = rec.get("contact")
    if isinstance(contact, str) and contact:
        return contact
    return scoring.format_contact(rec.get("contactTel") or "")


def build_row(rec, categories, province_fallback=""):
    """单条记录 → 10 列值（备注与最后一次拨打时间留空）。"""
    priority = rec.get("priority") or ""
    if priority not in scoring.PRIORITY_LEVELS:
        priority = ""
    return [
        str(rec.get("entName") or ""),
        format_region(rec, province_fallback),
        str(rec.get("contactName") or ""),
        _contact_of(rec),
        _scope_of(rec, categories),
        str(rec.get("cerCode") or ""),
        format_date(rec.get("valTo")),
        priority,
        "",
        "",
    ]


def build_filename(province_label, categories, now=None):
    """{省份}_{业务范围简称}_{YYYYMMDD}_{HHMM}.xlsx"""
    now = now or datetime.now()
    biz = cat.categories_label(categories)
    prov = province_label or ""
    safe_prov = re.sub(r'[\\/:*?"<>|]+', "_", prov).strip() or "未命名"
    safe_biz = re.sub(r'[\\/:*?"<>|]+', "_", biz).strip() or "全部"
    return "%s_%s_%s.xlsx" % (safe_prov, safe_biz, now.strftime("%Y%m%d_%H%M"))


def export_v76(path, records, provinces_label, categories, meta=None):
    """写入 10 列 Excel 并返回路径。"""
    path = os.path.abspath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)

    wb = Workbook()
    ws = wb.active
    ws.title = "采集结果"

    # 表头
    for col, header in enumerate(HEADERS, 1):
        cell = ws.cell(row=1, column=col, value=header)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = CENTER
        cell.border = BORDER
    ws.row_dimensions[1].height = 22

    rows = [build_row(rec, categories, provinces_label) for rec in (records or [])]
    for r_idx, values in enumerate(rows, 2):
        for c_idx, val in enumerate(values, 1):
            cell = ws.cell(row=r_idx, column=c_idx, value=val)
            cell.font = BODY_FONT
            cell.border = BORDER
            if c_idx in (2, 4, 7, 8):
                cell.alignment = CENTER
            elif c_idx == 5:
                cell.alignment = WRAP_LEFT
            else:
                cell.alignment = LEFT_CENTER

    last_row = len(rows) + 1
    # 列宽
    for idx, width in enumerate(COLUMN_WIDTHS, 1):
        ws.column_dimensions[get_column_letter(idx)].width = width

    # 冻结首行 + 自动筛选
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = "A1:%s%d" % (get_column_letter(len(HEADERS)), max(1, last_row))

    # 最后一次拨打时间列：数据行 + 预留 300 空行的数字格式与输入提示
    tel_letter = get_column_letter(TEL_COLUMN_INDEX)
    tel_max_row = max(last_row, 1) + RESERVE_BLANK_ROWS
    for r in range(2, tel_max_row + 1):
        cell = ws.cell(row=r, column=TEL_COLUMN_INDEX)
        cell.number_format = TEL_DATE_FORMAT
        cell.alignment = CENTER
    dv = DataValidation(
        type="whole",
        operator="between",
        formula1="1",
        formula2="1231",
        allow_blank=True,
        showInputMessage=True,
        showErrorMessage=False,
        promptTitle="最后一次拨打时间",
        prompt=TEL_INPUT_PROMPT,
    )
    ws.add_data_validation(dv)
    dv.add("%s2:%s%d" % (tel_letter, tel_letter, tel_max_row))

    wb.save(path)
    return path
