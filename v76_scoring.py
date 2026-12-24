# -*- coding: utf-8 -*-
"""v7.6 优先级打分、企业去重、电话去重（对外只显示 高/中/低，不暴露分数）。

打分公式（0-100，可微调但有单测覆盖）：
  1. 环境检测类条目数 envN：min(envN, 8) * 5            → 0-40
  2. 环境占比 envN / abilityTotal * 20（abilityTotal>0） → 0-20
  3. 名称/范围包含 环境·环保·检测·监测·第三方，每个 +5，封顶 20
  4. 证书状态有效（cerState == "01"） +10
  5. 目标省份匹配 +10
  合计封顶 100。
分档：>=60 高，>=30 中，<30 低。
"""
from __future__ import annotations

import re
import unicodedata

import v76_categories as cat

PRIORITY_HIGH = "高"
PRIORITY_MID = "中"
PRIORITY_LOW = "低"
PRIORITY_LEVELS = (PRIORITY_HIGH, PRIORITY_MID, PRIORITY_LOW)

_NAME_BONUS_WORDS = ("环境", "环保", "检测", "监测", "第三方")
_COMPANY_SUFFIXES = ("有限责任公司", "股份有限公司", "集团有限公司", "有限公司")


def score_record(rec, target_province=""):
    """内部 0-100 打分（不对外暴露）。"""
    cc = rec.get("catCounts") or {}
    env_n = int(cc.get("env", 0) or 0)
    score = min(env_n, 8) * 5.0

    total = int(rec.get("abilityTotal", 0) or 0)
    if total > 0:
        score += (env_n / float(total)) * 20.0

    blob = " ".join([
        str(rec.get("entName") or ""),
        str(rec.get("scope") or ""),
        str(rec.get("scopeText") or ""),
        str(rec.get("hitSummary") or ""),
    ])
    bonus_hits = sum(1 for w in _NAME_BONUS_WORDS if w in blob)
    score += min(bonus_hits * 5, 20)

    if str(rec.get("cerState") or "") == "01":
        score += 10

    prov = (target_province or "").strip()
    if prov:
        rec_prov = str(rec.get("province") or "")
        addr = str(rec.get("addr") or "")
        if rec_prov == prov or prov in addr:
            score += 10

    return int(round(max(0.0, min(100.0, score))))


def priority_of(score):
    s = int(score or 0)
    if s >= 60:
        return PRIORITY_HIGH
    if s >= 30:
        return PRIORITY_MID
    return PRIORITY_LOW


def normalize_company(name):
    """企业名称归一：全半角、去空格与括号、去掉「有限公司/有限责任公司」等后缀。"""
    s = unicodedata.normalize("NFKC", str(name or ""))
    s = re.sub(r"\s+", "", s)
    s = re.sub(r"[()（）\[\]【】{}·・.,，、\"'“”‘’]", "", s)
    changed = True
    while changed:
        changed = False
        for suf in _COMPANY_SUFFIXES:
            if s.endswith(suf) and len(s) > len(suf):
                s = s[: -len(suf)]
                changed = True
    return s


def normalize_phone(phone):
    """电话归一：只留数字，去掉 +86 / 0086 前缀。"""
    s = unicodedata.normalize("NFKC", str(phone or ""))
    digits = re.sub(r"\D", "", s)
    if digits.startswith("0086"):
        digits = digits[4:]
    elif digits.startswith("86") and len(digits) >= 13:
        digits = digits[2:]
    return digits


_PHONE_SPLIT_RE = re.compile(r"[\s,，;；/、|\\]+")


def split_phones(text):
    """拆分并清理电话号码文本，返回去重后的展示串列表（保持原顺序）。"""
    if text is None:
        return []
    s = unicodedata.normalize("NFKC", str(text)).strip()
    if not s:
        return []
    out = []
    seen = set()
    for part in _PHONE_SPLIT_RE.split(s):
        p = part.strip().strip("()（）[]【】.。:：")
        if not p or not re.search(r"\d", p):
            continue
        p = re.sub(r"\s+", "", p)
        norm = normalize_phone(p)
        if not norm or norm in seen:
            continue
        seen.add(norm)
        out.append(p)
    return out


def format_contact(text):
    """联系方式展示：清理后多个号用 ' / ' 连接。"""
    return " / ".join(split_phones(text))


def _row_phones(row):
    phones = row.get("phones")
    if isinstance(phones, list):
        return [str(p) for p in phones if p]
    return split_phones(row.get("contactTel") or row.get("contact") or "")


def prepare_hits(records, categories, target_province="", enable_dedupe=True,
                 min_env_items=None, min_env_ratio=None):
    """从全量记录中筛选所选业务范围命中企业，并做打分/去重/排序。

    返回列表（顺序即导出顺序），每项：
      entName, province, city, county, addr, certId, cerCode, cerState, valTo,
      contactName, contact, phones(list), scope, priority
    不含分数字段。
    """
    selected = list(categories or [])
    hits = []
    for rec in records or []:
        if rec.get("queryError"):
            continue
        cc = rec.get("catCounts") or {}
        if min_env_items is not None or min_env_ratio is not None:
            ok_cat = cat.org_match(cc, rec.get("abilityTotal", 0), selected,
                                   min_env_items or cat.DEFAULT_ENV_MIN_ITEMS,
                                   min_env_ratio or cat.DEFAULT_ENV_MIN_RATIO)
        else:
            ok_cat = any(int(cc.get(k, 0) or 0) > 0 for k in selected)
        if not ok_cat:
            continue
        row = {
            "entName": str(rec.get("entName") or ""),
            "province": str(rec.get("province") or target_province or ""),
            "city": str(rec.get("city") or ""),
            "county": str(rec.get("county") or ""),
            "addr": str(rec.get("addr") or ""),
            "certId": str(rec.get("certId") or ""),
            "cerCode": str(rec.get("cerCode") or ""),
            "cerState": str(rec.get("cerState") or ""),
            "valTo": rec.get("valTo") or "",
            "contactName": str(rec.get("contactName") or ""),
            "contactTel": str(rec.get("contactTel") or ""),
            "scope": cat.scope_text(rec.get("catItems"), selected),
            "catCounts": dict(cc),
            "abilityTotal": int(rec.get("abilityTotal", 0) or 0),
            "_envN": int(cc.get("env", 0) or 0),
            "_idx": len(hits),
        }
        phones = split_phones(row["contactTel"])
        row["phones"] = phones
        row["contact"] = " / ".join(phones)
        row["priority"] = ""
        row["_score"] = score_record(dict(row, province=row["province"]), target_province) if enable_dedupe else 0
        hits.append(row)

    if not enable_dedupe:
        return [_strip_internal(r) for r in hits]

    # 1) 企业去重：统一名保留分数最高的一条
    best = {}
    for row in hits:
        key = normalize_company(row["entName"]) or row["certId"] or ("idx%d" % row["_idx"])
        cur = best.get(key)
        if cur is None:
            best[key] = row
            continue
        if (row["_score"], row["_envN"]) > (cur["_score"], cur["_envN"]):
            best[key] = row
    deduped = list(best.values())

    # 2) 排序：分数降序 → envN 降序 → 企业名
    deduped.sort(key=lambda r: (-r["_score"], -r["_envN"], r["entName"]))

    # 3) 电话去重：同号只保留在分数最高的企业
    used_numbers = set()
    for row in deduped:
        kept = []
        for p in row["phones"]:
            norm = normalize_phone(p)
            if not norm or norm in used_numbers:
                continue
            used_numbers.add(norm)
            kept.append(p)
        row["phones"] = kept
        row["contact"] = " / ".join(kept)
        row["priority"] = priority_of(row["_score"])

    return [_strip_internal(r) for r in deduped]


def _strip_internal(row):
    out = dict(row)
    for k in ("_score", "_envN", "_idx", "catCounts", "abilityTotal", "contactTel"):
        out.pop(k, None)
    return out
