# -*- coding: utf-8 -*-
"""Contact enrichment (best effort): Tavily search API (3 key pool) + official site + Baidu fallback.

Keys are read from ~/.workbuddy/mcp.json (never stored in app data or written to logs).
"""
from __future__ import annotations

import html
import json
import os
import re
from urllib.parse import urlparse

import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36")
HEADERS = {"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"}
TAVILY_URL = "https://api.tavily.com/search"

_LANDLINE = re.compile(r"(?<!\d)0\d{2,3}[-\s]?\d{7,8}(?!\d)")
_MOBILE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_DOMAIN = re.compile(r"(?<![@\w.])((?:www\.)?[a-z0-9-]+\.(?:com\.cn|cn|com|net))", re.I)
_BAD_DOMAINS = {
    "baidu.com", "bdstatic.com", "qq.com", "weixin.qq.com", "sina.com.cn", "163.com", "126.com",
    "zhihu.com", "sohu.com", "bilibili.com", "58.com", "zhaopin.com", "qcc.com", "riskbird.com",
    "aiqicha.baidu.com", "gov.cn", "chinatax.gov.cn", "yellowurl.cn", "weibo.com", "douyin.com",
    "xiaohongshu.com", "kuaishou.com", "1688.com", "taobao.com", "jd.com", "alibaba.com",
    "qianlima.com", "chinabidding.com", "ccgp.gov.cn", "creditchina.gov.cn", "gsxt.gov.cn",
    "tavily.com", "bing.com", "google.com", "sogou.com", "so.com", "360.cn", "cn.bing.com",
}
_AD_WORDS = ("招聘", "贷款", "保险", "代理记账", "商标", "专利", "培训", "广告", "加盟", "彩票", "装修")
_KEY_IDX = 0


def visible_text(raw):
    t = re.sub(r"<script.*?</script>|<style.*?</style>", " ", raw or "", flags=re.S | re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t)
    return re.sub(r"\s+", " ", t)


def name_tokens(name):
    core = re.sub(r"(有限责任公司|股份有限公司|有限公司|集团|公司)$", "", (name or "").strip())
    toks = [core]
    if len(core) >= 4:
        toks.append(core[:4])
        toks.append(core[2:4])
        toks.append(core[-4:])
    if len(core) >= 2:
        toks.append(core[:2])
    return [x for x in dict.fromkeys(toks) if x]


def _ctx_ok(text, s, e, tokens):
    win = text[max(0, s - 55): min(len(text), e + 45)]
    if any(w in win for w in _AD_WORDS):
        return False
    near_name = any(t and t in win for t in tokens)
    near_word = any(w in win for w in ("电话", "手机", "联系", "总机", "热线"))
    return (near_name and near_word) or ("联系电话" in win) or ("公司电话" in win)


def extract_phones(text, tokens, limit=6):
    out = []
    for m in _LANDLINE.finditer(text):
        if _ctx_ok(text, m.start(), m.end(), tokens):
            out.append(re.sub(r"[\s]+", "-", m.group(0)))
    for m in _MOBILE.finditer(text):
        if _ctx_ok(text, m.start(), m.end(), tokens):
            out.append(m.group(0))
    seen, keys = [], set()
    for p in out:
        k = p.replace("-", "")
        if k in keys:
            continue
        keys.add(k)
        seen.append(p)
        if len(seen) >= limit:
            break
    return seen


def _domain_ok(d):
    d = (d or "").lower()
    if not d or "." not in d:
        return False
    if d.startswith("www."):
        d = d[4:]
    if d in _BAD_DOMAINS or any(d.endswith("." + b) for b in _BAD_DOMAINS):
        return False
    return True


def _url_domain(url):
    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return ""
    return host if _domain_ok(host) else ""


def _domains_in(text, tokens):
    res = []
    for m in _DOMAIN.finditer(text or ""):
        d = m.group(1).lower()
        if _domain_ok(d) and d not in res:
            res.append(d)
    return res[:3]


def load_tavily_keys():
    """Read the 3 pooled API keys from WorkBuddy mcp.json; never log their values."""
    out = []
    try:
        home = os.path.expanduser("~")
        p = os.path.join(home, ".workbuddy", "mcp.json")
        if os.path.isfile(p):
            cfg = json.load(open(p, encoding="utf-8"))
            servers = cfg.get("mcpServers") or {}
            for name in ("tavily-pool-1", "tavily-pool-2", "tavily-v2", "tavily"):
                srv = servers.get(name) or {}
                k = str((srv.get("env") or {}).get("TAVILY_API_KEY") or "").strip()
                if k.startswith("tvly-") and k not in out:
                    out.append(k)
    except Exception:
        pass
    env_k = str(os.environ.get("TAVILY_API_KEY") or "").strip()
    if env_k.startswith("tvly-") and env_k not in out:
        out.append(env_k)
    return out


def tavily_search(query, max_results=5):
    """Search using rotating local Tavily keys. Returns a list of result dicts."""
    global _KEY_IDX
    keys = load_tavily_keys()
    if not keys:
        return []
    n = len(keys)
    for attempt in range(min(n, 3)):
        key = keys[(_KEY_IDX + attempt) % n]
        try:
            r = requests.post(
                TAVILY_URL,
                json={"api_key": key, "query": query, "search_depth": "basic",
                      "max_results": max_results, "include_answer": False},
                headers={"User-Agent": UA}, timeout=12,
            )
            if r.status_code == 200:
                _KEY_IDX = (_KEY_IDX + attempt) % n
                return (r.json() or {}).get("results") or []
            if r.status_code in (401, 403, 429):
                continue
        except Exception:
            continue
    return []


def _fetch(url, timeout=8):
    try:
        r = requests.get(url, headers=HEADERS, timeout=timeout, allow_redirects=True)
        if r.status_code == 200 and len(r.content) < 3_000_000:
            return r.text or ""
    except Exception:
        pass
    return ""


def _visit_site(domain, tokens, res, add_phones):
    for scheme in ("http://", "https://"):
        site_html = _fetch(scheme + domain, timeout=8)
        if site_html:
            break
    else:
        return
    stext = visible_text(site_html)
    if not any(t in stext for t in tokens):
        return
    res["website"] = domain
    add_phones(extract_phones(stext, tokens), "官网")
    if "官网" not in res["sources"]:
        res["sources"].append("官网")
    m = re.search(r"联系人[：:\s]*([\u4e00-\u9fa5]{2,4})", stext)
    if m and not res["contact_name"]:
        cand = m.group(1)
        if cand not in ("先生", "女士", "经理", "电话", "手机"):
            res["contact_name"] = cand


def enrich_contact(name, city=""):
    """Return {'phones': [...], 'contact_name': '', 'website': '', 'sources': [...]}."""
    name = (name or "").strip()
    res = {"phones": [], "contact_name": "", "website": "", "sources": []}
    if not name:
        return res
    tokens = name_tokens(name)
    ranked = []
    seen = set()

    def add_phones(phones, source):
        for p in phones:
            k = p.replace("-", "")
            if k not in seen:
                seen.add(k)
                ranked.append((p, source))

    # 1) Tavily search API: general (Baidu / official website) + QCC / RiskBird query
    if load_tavily_keys():
        queries = [
            ('"%s" 联系电话 官网' % name, "百度·搜索"),
            ('site:qcc.com OR site:riskbird.com "%s" 电话' % name, "企查查·风鸟"),
        ]
        if city:
            queries.append(('"%s" %s 电话' % (name, city), "百度·搜索"))
        dom_cands = []
        for q, label in queries:
            items = tavily_search(q, max_results=5)
            if not items:
                continue
            blob = " ".join(((x.get("content") or "") + " " + (x.get("url") or "")) for x in items)
            phones = []
            for x in items:
                content = (x.get("content") or "") + " " + (x.get("url") or "")
                if any(t in content for t in tokens):
                    # 该条结果明确属于目标公司：短语内不再强制重复公司名，只要求电话语境
                    phones.extend(extract_phones(content, [], limit=4))
            if not phones:
                phones = extract_phones(blob, tokens)
            if phones:
                add_phones(phones, label)
                if label not in res["sources"]:
                    res["sources"].append(label)
            for x in items:
                d = _url_domain(x.get("url") or "")
                if d and d not in dom_cands:
                    dom_cands.append(d)
            for d in _domains_in(blob, tokens):
                if d not in dom_cands:
                    dom_cands.append(d)
            if seen and dom_cands:
                break
        for d in dom_cands[:2]:
            _visit_site(d, tokens, res, add_phones)
            if res["website"]:
                break

    # 2) Baidu direct fallback when Tavily unavailable / no result
    if not seen:
        serp_text = ""
        try:
            r = requests.get("https://www.baidu.com/s",
                             params={"wd": "%s %s 联系电话 官网" % (name, city or "")},
                             headers=HEADERS, timeout=10)
            if r.status_code == 200:
                serp_text = visible_text(r.text)
                add_phones(extract_phones(serp_text, tokens), "百度")
                if "百度" not in res["sources"]:
                    res["sources"].append("百度")
        except Exception:
            pass
        if serp_text and not res["website"]:
            for d in _domains_in(serp_text, tokens)[:2]:
                _visit_site(d, tokens, res, add_phones)
                if res["website"]:
                    break

    res["phones"] = [p for p, _ in ranked[:3]]
    return res
