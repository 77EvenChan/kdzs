# -*- coding: utf-8 -*-
"""Excel / CSV 报告导出（openpyxl）。

支持：
- 自动汇总报告（统计汇总 + 符合条件机构 + 全部扫描明细，可选按地市拆分 Sheet）；
- 导出所选机构（xlsx，可选按地市拆分）；
- 导出所选机构（csv）；
- 可配置导出列。
"""
import csv
import os
from collections import Counter
from datetime import datetime

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

FONT_NAME = "微软雅黑"
HEADER_FILL = PatternFill("solid", fgColor="1F4E79")
HEADER_FONT = Font(name=FONT_NAME, size=10, bold=True, color="FFFFFF")
TITLE_FONT = Font(name=FONT_NAME, size=16, bold=True, color="1F4E79")
SUBTITLE_FONT = Font(name=FONT_NAME, size=10, color="64748B")
BODY_FONT = Font(name=FONT_NAME, size=10)
BOLD_FONT = Font(name=FONT_NAME, size=10, bold=True)
LINK_FONT = Font(name=FONT_NAME, size=10, color="2563EB", underline="single")
THIN = Side(style="thin", color="D9E2F3")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
LEFT_WRAP = Alignment(horizontal="left", vertical="center", wrap_text=True)
ALT_FILL = PatternFill("solid", fgColor="F4F8FD")

# (key, header, core(always exported), width)
COLUMN_DEFS = [
    ("idx", "序号", True, 6),
    ("entName", "企业名称", True, 32),
    ("city", "所在地市", True, 12),
    ("county", "所在区县", True, 14),
    ("addr", "注册地址", False, 40),
    ("cerCode", "资质证书编号", True, 17),
    ("issAuthName", "发证机关", False, 22),
    ("issBlicDate", "发证日期", False, 12),
    ("valTo", "有效期至", False, 12),
    ("cerStateText", "证书状态", False, 10),
    ("scopeText", "检测范围/项目", True, 48),
    ("subcats", "细分类别", False, 16),
    ("contactName", "联系人", False, 10),
    ("contactTel", "联系电话", False, 15),
    ("sourceUrl", "来源链接", False, 52),
    ("basis", "筛选依据", False, 34),
]


def default_columns():
    return list(ALL_COLUMN_KEYS)


ALL_COLUMN_KEYS = [k for k, _, _, _ in COLUMN_DEFS]
OPTIONAL_COLUMN_KEYS = [k for k, _, core, _ in COLUMN_DEFS if not core]


def _selected_columns(columns, preset_name):
    chosen = set(columns) if columns is not None else set(ALL_COLUMN_KEYS)
    out = []
    scope_header = "环境检测范围/项目" if "环境" in (preset_name or "") else "检测范围/项目"
    for key, header, core, width in COLUMN_DEFS:
        if not core and key not in chosen:
            continue
        if key == "scopeText":
            header = scope_header
        out.append((key, header, width))
    return out


def _norm_phone(v):
    if v is None:
        return ""
    s = str(v).strip()
    out = []
    for ch in s:
        o = ord(ch)
        if 0xFF10 <= o <= 0xFF19:
            out.append(chr(o - 0xFEE0))
        else:
            out.append(ch)
    return "".join(out)


def _safe(v):
    if v is None:
        return ""
    s = str(v)
    for ch in ("\x00", "\x01", "\x02", "\x03", "\x04", "\x05", "\x06", "\x07", "\x08",
               "\x0b", "\x0c", "\x0e", "\x0f"):
        s = s.replace(ch, "")
    return s[:32000]


def _cell_value(key, idx, rec):
    if key == "idx":
        return idx
    if key == "subcats":
        return "、".join(rec.get("subcats") or [])
    if key == "contactTel":
        return _norm_phone(rec.get(key, ""))
    return rec.get(key, "")


def _write_table(ws, start_row, headers, rows, widths=None, center_cols=None, link_col=None):
    center_cols = center_cols or set()
    link_col = link_col or set()
    for j, h in enumerate(headers, 1):
        ws.cell(row=start_row, column=j, value=h)
    for j in range(1, len(headers) + 1):
        cell = ws.cell(row=start_row, column=j)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = CENTER
        cell.border = BORDER
    ws.row_dimensions[start_row].height = 28
    for i, row in enumerate(rows, 1):
        r = start_row + i
        for j, v in enumerate(row, 1):
            cell = ws.cell(row=r, column=j, value=_safe(v))
            cell.font = BODY_FONT
            cell.border = BORDER
            cell.alignment = CENTER if j in center_cols else LEFT_WRAP
            if i % 2 == 0:
                cell.fill = ALT_FILL
            if j in link_col and cell.value:
                cell.hyperlink = cell.value
                cell.font = LINK_FONT
    if widths:
        for j, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(j)].width = w
    return start_row + len(rows)


def _safe_sheet_name(name, used):
    s = "".join(c for c in str(name) if c not in r"[]:*?/\\")[:28] or "Sheet"
    base = s
    n = 2
    while s in used:
        suffix = "_%d" % n
        s = base[:28 - len(suffix)] + suffix
        n += 1
    used.add(s)
    return s


def _write_detail_sheet(ws, start_row, rows, cols, preset_name):
    headers = [h for _, h, _ in cols]
    widths = [w for _, _, w in cols]
    keys = [k for k, _, _ in cols]
    center_keys = {"idx", "city", "county", "cerCode", "issBlicDate", "valTo",
                   "cerStateText", "contactName", "contactTel", "cnt"}
    rows_out = []
    for i, rec in enumerate(rows, 1):
        rows_out.append([_cell_value(k, i, rec) for k in keys])
    center_cols = {i + 1 for i, k in enumerate(keys) if k in center_keys}
    link_cols = {i + 1 for i, k in enumerate(keys) if k == "sourceUrl"}
    end = _write_table(ws, start_row, headers, rows_out, widths, center_cols, link_cols)
    ws.freeze_panes = ws.cell(row=start_row + 1, column=1).coordinate
    if rows_out:
        ws.auto_filter.ref = "A%d:%s%d" % (start_row, get_column_letter(len(headers)), end)
    return end


def _info_rows(ws, start_row, info, merge_to=5):
    r = start_row
    for k, v in info:
        ws.cell(row=r, column=1, value=k).font = BOLD_FONT
        ws.cell(row=r, column=1).fill = PatternFill("solid", fgColor="E8F0FE")
        ws.cell(row=r, column=1).alignment = Alignment(horizontal="left", vertical="center", indent=1)
        ws.cell(row=r, column=1).border = BORDER
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=merge_to)
        c = ws.cell(row=r, column=2, value=_safe(v))
        c.font = BODY_FONT
        c.alignment = LEFT_WRAP
        c.border = BORDER
        ws.row_dimensions[r].height = 34 if len(str(v)) > 60 else 22
        r += 1
    return r


def export_report(output_path, province, preset_name, keywords, filtering, only_valid,
                  scanned, results, note="", columns=None, split_city=False,
                  region_text="", and_keywords=None, not_keywords=None):
    """自动导出：统计汇总 + 符合条件机构 + 全部扫描明细。"""
    if not output_path:
        raise ValueError("输出路径不能为空")
    if not output_path.lower().endswith(".xlsx"):
        output_path += ".xlsx"
    out_dir = os.path.dirname(os.path.abspath(output_path))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    now = datetime.now()
    cols = _selected_columns(columns, preset_name)

    wb = Workbook()
    ws = wb.active
    ws.title = "统计汇总"
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 20
    ws.column_dimensions["B"].width = 52
    ws.column_dimensions["C"].width = 3
    ws.column_dimensions["D"].width = 22
    ws.column_dimensions["E"].width = 14

    ws.merge_cells("A1:E1")
    ws["A1"] = "检验检测机构采集汇总报告"
    ws["A1"].font = TITLE_FONT
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 34
    ws.merge_cells("A2:E2")
    ws["A2"] = "数据来源：全国认证认可信息公共服务平台（cx.cnca.cn） · 生成时间：%s" % now.strftime("%Y-%m-%d %H:%M:%S")
    ws["A2"].font = SUBTITLE_FONT
    ws["A2"].alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[2].height = 20

    hit_rate = (len(results) / len(scanned) * 100.0) if scanned else 0.0
    kw_text = "、".join(keywords) if keywords else ("（全部，不筛选）" if not filtering else "（未填写）")
    extra_cond = []
    if and_keywords:
        extra_cond.append("同时具备：" + "、".join(and_keywords))
    if not_keywords:
        extra_cond.append("排除词：" + "、".join(not_keywords))
    info = [
        ("采集范围", province + ((" / " + region_text) if region_text else "")),
        ("筛选预设", preset_name),
        ("命中关键词", kw_text),
        ("组合条件", "；".join(extra_cond) if extra_cond else "无"),
        ("证书范围", "仅有效证书" if only_valid else "全部证书状态"),
        ("扫描机构数", "%d 家" % len(scanned)),
        ("符合条件机构数", "%d 家" % len(results)),
        ("命中率", "%.1f%%" % hit_rate),
        ("数据说明", "符合条件机构见第 2 个工作表；全部扫描明细见后续工作表，可逐条复核。" + (("　" + note) if note else "")),
    ]
    r = _info_rows(ws, 4, info, 5)

    city_counter = Counter(x.get("city") or "未识别" for x in results)
    sub_counter = Counter()
    for x in results:
        for s in (x.get("subcats") or []):
            sub_counter[s] += 1
    top_row = r + 2
    ws.cell(row=top_row, column=1, value="按地市分布").font = Font(name=FONT_NAME, size=12, bold=True, color="1F4E79")
    ws.cell(row=top_row, column=4, value="按检测类别分布").font = Font(name=FONT_NAME, size=12, bold=True, color="1F4E79")
    city_rows = city_counter.most_common() or [("（无符合条件机构）", 0)]
    for j, h in enumerate(["地市", "符合条件机构数"], 1):
        ws.cell(row=top_row + 1, column=j, value=h)
    for j, h in enumerate(["检测类别", "涉及机构数"], 4):
        ws.cell(row=top_row + 1, column=j, value=h)
    _style_header_pair(ws, top_row + 1, 2)
    _style_header_pair(ws, top_row + 1, 4, start_col=4)
    r2 = top_row + 2
    for city, cnt in city_rows:
        _simple_pair(ws, r2, 1, city, cnt)
        r2 += 1
    r3 = top_row + 2
    for cat, cnt in (sub_counter.most_common() or [("（无）", 0)]):
        _simple_pair(ws, r3, 4, cat, cnt)
        r3 += 1
    if results:
        try:
            chart = BarChart()
            chart.type = "bar"
            chart.style = 10
            chart.title = "符合条件机构地市分布"
            chart.y_axis.title = "机构数"
            chart.x_axis.title = "地市"
            data = Reference(ws, min_col=2, min_row=top_row + 1, max_row=top_row + len(city_rows) + 1)
            cats = Reference(ws, min_col=1, min_row=top_row + 2, max_row=top_row + len(city_rows) + 1)
            chart.add_data(data, titles_from_data=True)
            chart.set_categories(cats)
            chart.height = 8.5
            chart.width = 16
            chart.legend = None
            ws.add_chart(chart, "G4")
        except Exception:
            pass

    # 符合条件机构
    ws2 = wb.create_sheet("符合条件机构")
    ws2.sheet_view.showGridLines = False
    _write_detail_sheet(ws2, 1, results, cols, preset_name)
    if not results:
        ws2.cell(row=2, column=1, value="未筛选到符合条件的机构").font = Font(name=FONT_NAME, size=11, color="94A3B8")
    ws2.sheet_properties.tabColor = "2563EB"

    used_names = {"统计汇总", "符合条件机构", "全部扫描明细"}
    if split_city and results:
        by_city = {}
        for x in results:
            by_city.setdefault(x.get("city") or "未识别", []).append(x)
        for city, rows_c in by_city.items():
            sname = _safe_sheet_name(city, used_names)
            wsc = wb.create_sheet(sname)
            wsc.sheet_view.showGridLines = False
            _write_detail_sheet(wsc, 1, rows_c, cols, preset_name)
            wsc.sheet_properties.tabColor = "60A5FA"

    # 全部扫描明细
    ws3 = wb.create_sheet("全部扫描明细")
    ws3.sheet_view.showGridLines = False
    headers3 = ["序号", "企业名称", "所在地市", "所在区县", "注册地址", "资质证书编号", "证书状态",
                "联系人", "联系电话", "是否命中", "命中项目/说明", "来源链接"]
    rows3 = []
    for i, x in enumerate(scanned, 1):
        matched = bool(x.get("matched"))
        note3 = ("命中 %d 项：%s" % (x.get("hitCount", 0), x.get("hitSummary", ""))) if matched else x.get("basis", "")
        rows3.append([
            i, x.get("entName", ""), x.get("city", ""), x.get("county", ""), x.get("addr", ""),
            x.get("cerCode", ""), x.get("cerStateText", ""), x.get("contactName", ""),
            _norm_phone(x.get("contactTel", "")), "是" if matched else "否", note3, x.get("sourceUrl", ""),
        ])
    _write_table(ws3, 1, headers3, rows3, [6, 32, 12, 14, 40, 17, 10, 10, 15, 9, 46, 52],
                 center_cols={1, 3, 4, 6, 7, 10}, link_col={12})
    ws3.freeze_panes = "A2"
    if rows3:
        ws3.auto_filter.ref = "A1:L%d" % (len(rows3) + 1)
        for r_i in range(2, len(rows3) + 2):
            if ws3.cell(row=r_i, column=10).value == "是":
                ws3.cell(row=r_i, column=10).font = Font(name=FONT_NAME, size=10, bold=True, color="15803D")
    ws3.sheet_properties.tabColor = "94A3B8"

    wb.save(output_path)
    return os.path.abspath(output_path)


def _style_header_pair(ws, row, ncols, start_col=1):
    for c in range(start_col, start_col + ncols):
        cell = ws.cell(row=row, column=c)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = CENTER
        cell.border = BORDER


def _simple_pair(ws, row, start_col, label, value):
    c1 = ws.cell(row=row, column=start_col, value=_safe(label))
    c2 = ws.cell(row=row, column=start_col + 1, value=value)
    for c in (c1, c2):
        c.font = BODY_FONT
        c.border = BORDER
        c.alignment = CENTER if c is c2 else Alignment(horizontal="left", vertical="center", indent=1)


def export_selected(output_path, province, preset_name, keywords, rows,
                    columns=None, split_city=False, title="导出所选机构",
                    region_text="", only_valid=True):
    """手动导出所选机构（xlsx 或 csv，按扩展名判断）。"""
    if not output_path:
        raise ValueError("输出路径不能为空")
    if output_path.lower().endswith(".csv"):
        return export_csv(output_path, preset_name, rows, columns)
    if not output_path.lower().endswith(".xlsx"):
        output_path += ".xlsx"
    out_dir = os.path.dirname(os.path.abspath(output_path))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    cols = _selected_columns(columns, preset_name)
    wb = Workbook()
    ws = wb.active
    ws.title = "导出所选"
    ws.sheet_view.showGridLines = False
    ws.merge_cells("A1:F1")
    ws["A1"] = title
    ws["A1"].font = TITLE_FONT
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 32
    ws.merge_cells("A2:F2")
    ws["A2"] = "范围：%s%s ｜ 筛选：%s ｜ 数量：%d 家 ｜ 导出时间：%s" % (
        province, (" / " + region_text) if region_text else "", preset_name,
        len(rows), datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    ws["A2"].font = SUBTITLE_FONT
    ws["A2"].alignment = Alignment(horizontal="left", vertical="center")
    end = _write_detail_sheet(ws, 4, rows, cols, preset_name)
    ws.sheet_properties.tabColor = "16A34A"
    used_names = {"导出所选"}
    if split_city and rows:
        by_city = {}
        for x in rows:
            by_city.setdefault(x.get("city") or "未识别", []).append(x)
        for city, rows_c in by_city.items():
            sname = _safe_sheet_name(city, used_names)
            wsc = wb.create_sheet(sname)
            wsc.sheet_view.showGridLines = False
            _write_detail_sheet(wsc, 1, rows_c, cols, preset_name)
            wsc.sheet_properties.tabColor = "60A5FA"
    wb.save(output_path)
    return os.path.abspath(output_path)


def export_csv(output_path, preset_name, rows, columns=None):
    if not output_path.lower().endswith(".csv"):
        output_path += ".csv"
    out_dir = os.path.dirname(os.path.abspath(output_path))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    cols = _selected_columns(columns, preset_name)
    headers = [h for _, h, _ in cols]
    keys = [k for k, _, _ in cols]
    with open(output_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(headers)
        for i, rec in enumerate(rows, 1):
            w.writerow([_cell_value(k, i, rec) for k in keys])
    return os.path.abspath(output_path)
