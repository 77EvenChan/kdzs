# -*- coding: utf-8 -*-
"""v7.6 业务范围（场所能力）分类。

7 类按固定优先级匹配（命中即归类，互斥）：
env 环境检测 → vehicle 机动车检测 → build 建筑工程·建材 → food 食品·农产品
→ health 职业卫生 → material 材料·化工 → other 其他。

classify_abilities(ability_rows) -> (counts, items)
  counts: {key: int} 按行计数
  items:  {key: [str]} 取 itemName（或 standardName）去重，每类最多 30 条
"""
from __future__ import annotations

import re

# 顺序即 UI 顺序
CATEGORIES = [
    ("env", "环境检测"),
    ("vehicle", "机动车检测"),
    ("build", "建筑工程·建材"),
    ("food", "食品·农产品"),
    ("health", "职业卫生"),
    ("material", "材料·化工"),
    ("other", "其他"),
]
CATEGORY_KEYS = [k for k, _ in CATEGORIES]
CATEGORY_LABELS = {k: v for k, v in CATEGORIES}
CATEGORY_DEFAULT = "env"
DEFAULT_CATEGORIES = [CATEGORY_DEFAULT]
MAX_ITEMS_PER_CATEGORY = 30

# 优先级从高到低
_RULES = [
    ("env", [
        "环境", "环保", "水质", "废水", "污水", "饮用水", "空气", "废气", "噪声", "振动",
        "土壤", "固废", "危废", "辐射", "室内空气", "油烟", "大气", "降水", "生物", "生态",
        "地表水", "地下水", "海水", "臭气", "异味", "挥发性有机物", "VOCs", "颗粒物",
        "沉积物", "固体废物", "危险废物", "非甲烷总烃", "化学需氧量", "氨氮",
    ]),
    ("vehicle", ["机动车", "汽车", "车辆", "排放"]),
    ("build", ["建筑", "建材", "工程", "地基", "主体结构", "钢结构", "节能", "幕墙", "市政"]),
    ("food", ["食品", "农产品", "粮油", "农残", "饲料"]),
    ("health", ["职业卫生", "职业病", "工作场所"]),
    ("material", ["金属", "材料", "化工", "塑料", "橡胶", "纺织", "轻工", "电气", "机械"]),
]

# 旧版权默认关键词（宽泛词）：仅用于设置迁移识别
LEGACY_ENV_KEYWORDS = list(_RULES[0][1])

# 默认环境检测关键词（精准化）：去掉容易误伤的 "空气/环境/生物/大气" 等宽泛词，
# 改为行业常见项目名。用户仍可在「设置 → 检测关键词」中自行增删。
# 口径依据：2026-01-01 施行《检验检测机构资质认定生态环境监测机构评审补充要求(2025年)》
# 第二十三条 13 个监测类别 + 2026-06-01 施行市场监管总局第 14 号公告「一单一库」。
# 策略：保持 13 类大类口径（噪声、辐射、油气回收等均属正规生态环境监测，不能收窄掉），
# 靠下方 _NON_ENV_CONTEXTS 与 classify_blob 精准排除职业卫生/机动车/室内空气/建材等非环境领域。
DEFAULT_ENV_KEYWORDS = [
    # 1 水（含大气降水）和废水 / 5 海水 / 6 海洋沉积物
    "水和废水", "水质", "废水", "污水", "地表水", "地下水", "海水", "降水",
    "海洋沉积物", "海洋环境", "水生生物", "生物毒性",
    # 2 环境空气和废气 / 13 油气回收
    "环境空气", "空气和废气", "空气质", "空气污染", "空气检测", "空气监测",
    "废气", "油烟", "臭气", "臭气浓度", "异味", "恶臭", "挥发性有机物", "VOCs",
    "非甲烷总烃", "颗粒物", "油气回收", "二噁英", "林格曼黑度",
    # 9 噪声 / 10 振动
    "环境噪声", "厂界环境噪声", "社会生活环境噪声", "噪声",
    "环境振动", "城市区域环境振动", "振动",
    # 3 土壤和水系沉积物 / 4 固体废物
    "土壤", "水系沉积物", "固废", "固体废物", "危险废物", "危废", "沉积物", "污泥",
    # 7 生物 / 8 生物体残留 / 11 电磁辐射 / 12 电离辐射
    "生物体残留", "海洋生物", "海洋气象", "生物监测", "生态",
    "电磁辐射", "电离辐射", "总α放射性", "总β放射性", "辐射",
    # 大类名称
    "环境检测", "环境监测", "环境质量", "环境影响", "环境保护", "生态环境",
    # 常见环境检测项目/参数（避免场所能力只写参数名时漏判）
    "化学需氧量", "氨氮", "总磷", "总氮", "粪大肠菌群", "二氧化硫", "氮氧化物", "烟尘",
    "pH值", "溶解氧", "高锰酸盐指数", "五日生化需氧量", "悬浮物", "苯系物", "多环芳烃",
    "有机磷农药", "有机氯农药", "甲醛", "重金属",
    # 水和废水 / 土壤常用参数
    "石油类", "挥发酚", "氰化物", "总硬度", "浊度", "电导率", "总有机碳", "叶绿素a",
    "硫酸盐", "氯化物", "硝酸盐", "氟化物", "硫化物", "苯胺类", "阴离子表面活性剂",
    "六六六", "滴滴涕", "有机质", "阳离子交换量", "总大肠菌群", "透明度",
    # 环境空气和废气 / 油气回收常用参数
    "总悬浮颗粒物", "可吸入颗粒物", "细颗粒物", "PM2.5", "PM10", "TSP",
    "一氧化碳", "臭氧", "硫化氢", "氨气", "甲苯", "二甲苯", "苯乙烯", "氯乙烯",
    "烟气黑度", "加油站油气回收", "恶臭污染物",
    # 声 / 振动 / 辐射常用表述
    "声环境", "功能区噪声", "道路交通噪声", "厂界噪声", "敏感点噪声", "环境噪声监测",
]

# 含这些语境词时不判为环境检测（避免“消防空气呼吸器 / 工作场所空气 / 机房环境 / 生物安全柜”等误伤）
_NON_ENV_CONTEXTS = (
    # 职业卫生 / 场所
    "工作场所", "工作环境", "职业卫生", "职业病", "职业健康",
    # 消防 / 防护 / 设备
    "机房", "消防", "呼吸器", "防护用品", "安全帽", "生物安全柜", "洁净室",
    "防爆", "家用电器", "玩具", "食品", "农产品", "粮食",
    # 材料 / 制品 / 管件 / 零部件等“产品标准”类（常带 污水/废气/噪声/VOCs 等词但并非环境检测）
    "橡胶", "密封件", "密封圈", "密封垫", "管材", "管件", "管道", "给水", "排水管", "给、排水",
    "接口密封", "垫片", "阀门", "水泵", "水表", "塑料", "塑胶", "薄膜", "编织", "纺织", "织物",
    "服装", "皮革", "鞋类", "家具", "木材", "人造板", "地板", "门窗", "玻璃", "陶瓷", "水泥",
    "混凝土", "砂浆", "钢筋", "钢材", "型材", "板材", "焊接", "焊条", "焊丝", "紧固件", "五金",
    "螺栓", "螺母", "轴承", "齿轮", "链条", "弹簧", "涂料", "油漆", "胶粘剂", "防水材料",
    "保温材料", "耐火", "防火门", "电缆", "电线", "光缆", "插座", "断路器", "变压器", "电池",
    "灯具", "灯泡", "电机", "汽车内饰", "内饰件", "汽车零部件", "零部件", "工程机械",
    "调理剂", "肥料", "农药", "化妆品", "药品", "医疗器械", "饲料", "兽药", "辐射防护",
    # 2026「一单一库」已划出或非生态环境监测领域
    "室内空气", "除甲醛", "公共场所", "集中空调", "卫生许可证",
    "生活饮用水", "二次供水", "机动车检验", "安检站", "检测线", "环检站", "综检",
    "见证取样", "建设工程质量检测", "特种设备", "消防设施", "防雷装置", "无损检测", "司法鉴定",
)

# 环境检测的“标准类别名”：场所能力条目若与这些名称一致，直接认定（不依赖关键词）
_ENV_CANON_ITEMS = {
    "水和废水", "水(含大气降水)和废水", "环境空气和废气", "空气和废气", "环境空气",
    "土壤", "土壤和水系沉积物", "水系沉积物", "沉积物",
    "噪声", "环境噪声", "振动", "环境振动",
    "固体废物", "危险废物", "海洋沉积物", "生物体残留", "水生生物",
    "厂界环境噪声", "社会生活环境噪声", "城市区域环境振动",
    "电离辐射", "电磁辐射", "生物", "生态", "油气回收",
}
_NON_ENV_CONTEXTS_EXTRA = ("生物安全柜",)


def _norm_item(name):
    t = str(name or "")
    for ch in ("\u3000", " "):
        t = t.replace(ch, "")
    return t.replace("（", "(").replace("）", ")")


_ENV_CANON_NORM = set(_norm_item(x) for x in _ENV_CANON_ITEMS)

_BLANK_VALUES = ("/", "无", "-", "null", "None", "N/A")


def migrate_env_keywords(value):
    """旧版默认词表自动迁移到精准版；用户自定义词表原样保留。"""
    kw = normalize_env_keywords(value)
    if [w for w in kw] == LEGACY_ENV_KEYWORDS:
        return list(DEFAULT_ENV_KEYWORDS)
    return kw


def normalize_env_keywords(value):
    """规范化环境检测关键词列表；空则回落默认词表。支持列表或按行/逗号/顿号分隔的文本。"""
    if isinstance(value, str):
        value = [x.strip() for x in re.split(r"[\n,，、;；]+", value)]
    if isinstance(value, (list, tuple)):
        out = []
        seen = set()
        for x in value:
            w = str(x or "").strip()
            if w and w not in seen and len(w) <= 30:
                seen.add(w)
                out.append(w)
            if len(out) >= 100:
                break
        if out:
            return out
    return list(DEFAULT_ENV_KEYWORDS)


def _clean(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v).replace("\u3000", " ").strip()
    if "<" in s and ">" in s:
        s = re.sub(r"<[^>]+>", "", s).strip()
    import html
    if "&" in s:
        s = html.unescape(s).strip()
    return "" if s in _BLANK_VALUES else s


# 机动车检测的强特征词：先于 env 判断，避免「（环保1号线）」这类排放检测线被误归环境检测
_VEHICLE_STRONG = ("机动车", "汽油车", "柴油车", "汽车检测", "车辆检测", "尾气", "汽车", "车辆")


def classify_blob(blob, env_keywords=None):
    """按优先级关键字将一段文本归类，无命中归 other。env 分类可用自定义关键词。"""
    text = (blob or "").strip()
    if not text:
        return "other"
    if any(w in text for w in _VEHICLE_STRONG):
        return "vehicle"
    if _norm_item(text) in _ENV_CANON_NORM:
        return "env"
    # 命中排除语境时跳过环境关键词匹配，继续按其他类别判断
    if not any(w in text for w in _NON_ENV_CONTEXTS):
        env_words = env_keywords if env_keywords else DEFAULT_ENV_KEYWORDS
        for w in env_words:
            if w and w in text:
                return "env"
    for key, words in _RULES[1:]:
        for w in words:
            if w in text:
                return key
    return "other"


def classify_abilities(ability_rows, env_keywords=None):
    """对场所能力行列表分类计数与收集条目名（按行的业务领域语境判定）。"""
    counts = {k: 0 for k in CATEGORY_KEYS}
    items = {k: [] for k in CATEGORY_KEYS}
    seen = {k: set() for k in CATEGORY_KEYS}
    for row in ability_rows or []:
        if not isinstance(row, dict):
            continue
        blob = " ".join(
            _clean(row.get(f)) for f in ("parentName", "typeName", "itemName", "standardName")
        ).strip()
        if not blob:
            continue
        key = classify_row(row, env_keywords)
        counts[key] += 1
        item = _clean(row.get("itemName")) or _clean(row.get("standardName"))
        if item and item not in seen[key] and len(items[key]) < MAX_ITEMS_PER_CATEGORY:
            seen[key].add(item)
            items[key].append(item)
    return counts, items


# ---------------------------------------------------------------- 行级领域判定 + 机构主业门槛
# 背景（2026-12-23 实测）：CNCA 能力数据里同一关键词在不同 parentName 下含义完全不同。
#   电器产品/吸油烟机 的「分类」、电气产品通用环境及安全 的「绝缘电阻」、环保设备 的除尘器参数、
#   生活饮用水 的微生物指标都会被宽泛关键词误判成环境检测。
# 因此行级判定优先看 parentName/typeName 的业务领域，关键词只在语境不冲突时兜底。

# 明确的环境业务领域（parent 归一化后精确相等）
ENV_PARENT_NAMES = {
    "环境与环保", "环境检测", "环境监测", "生态环境", "环境保护", "环境",
    "水和废水", "水(含大气降水)和废水", "水（含大气降水）和废水",
    "环境空气和废气", "空气和废气", "环境空气",
    "土壤和沉积物", "土壤和水系沉积物", "土壤", "水系沉积物", "沉积物",
    "固体废物", "危险废物", "固废", "危废", "环境噪声", "环境振动",
    "油气回收",
}
# 明确的环境要素 type 类别名（归一化后）
ENV_TYPE_NAMES = {
    "水和废水", "水(含大气降水)和废水", "水（含大气降水）和废水", "环境空气和废气", "空气和废气",
    "环境空气", "土壤和沉积物", "土壤和水系沉积物", "土壤", "水系沉积物", "沉积物", "固体废物",
    "危险废物", "固废", "危废", "环境噪声", "环境振动", "噪声", "振动", "油气回收",
    "地表水", "地下水",
}
_ENV_PARENT_NORM = {_norm_item(x) for x in ENV_PARENT_NAMES}
_ENV_TYPE_NORM = {_norm_item(x) for x in ENV_TYPE_NAMES}

# 非环境业务领域（parent 或 type 命中即不判 env；这些领域的噪声/振动/辐射/水质多为产品或卫生指标）
NON_ENV_FIELDS = (
    "电器", "家电", "电气", "产品质量", "机械", "零部件", "机器人", "体育", "玩具", "家具", "建材", "建筑",
    "管材", "防水", "水泥", "混凝土", "金属", "塑料", "橡胶", "纺织", "服装", "皮革", "造纸", "纸制", "印刷",
    "包装", "食品", "农产品", "粮油", "饮料", "酒类", "饲料", "医疗器械", "药品", "化妆品", "消毒", "卫生",
    "职业", "电子", "通信", "汽车", "机动车", "车辆", "航空", "船舶", "铁路", "石油", "煤炭", "化工", "设备",
    "仪器", "仪表", "装置", "配件", "消防", "安防", "肥料", "农药", "饮用水", "矿泉水", "门窗", "灯具", "照明", "电池",
    # 工程/岩土/水利类（其“地下水位/化学需氧量”等多为工程材料、施工用水指标，并非环境检测）
    "工程材料", "工程测量", "工程用水", "水工", "岩土", "测绘", "量测", "止水带", "隧道", "桥梁", "道路", "水利水电",
)
# 非环境语境短语（出现在 type/item/std 组合文本中直接排除 env；产品环境试验≠环境检测）
NON_ENV_PHRASES = (
    "生活饮用水", "饮用水", "矿泉水", "食品安全", "生物安全柜", "消毒", "环保设备", "环境保护产品",
    "室内空气", "室内环境空气",
    "环境保护技术", "家用和类似用途电器", "家用电器", "电工电子产品", "环境试验",
)
# 泛关键词：只有在上下文有环境领域提示时才生效，避免「紫外线灯辐射照度」「振动」等误命中
_GENERIC_ENV_WORDS = {"噪声", "振动", "辐射", "颗粒物", "水质", "空气", "水", "生态", "生物"}
_ENV_CTX_HINTS = ("环境", "废水", "污水", "废气", "土壤", "固废", "危险废物", "地表水", "地下水", "油气回收")


def classify_row(row, env_keywords=None):
    """按一行的完整字段（parent/type/item/standard）判定类别；优先用业务领域语境，减少误判。"""
    item = _clean(row.get("itemName"))
    type_ = _clean(row.get("typeName"))
    parent = _clean(row.get("parentName"))
    std = _clean(row.get("standardName"))
    it_n = _norm_item(item)
    ty_n = _norm_item(type_)
    pa_n = _norm_item(parent)
    ctx = " ".join(x for x in (parent, type_) if x)
    combo = " ".join(x for x in (parent, type_, item, std) if x)
    kws = env_keywords if env_keywords else DEFAULT_ENV_KEYWORDS

    def non_env():
        for key, words in _RULES[1:]:
            for w in words:
                if w in combo:
                    return key
        return "other"

    # 1. 机动车强特征（尾气/机动车排放等虽与环保相关，但归机动车检测）
    if any(w in combo for w in _VEHICLE_STRONG):
        return "vehicle"
    # 2. 明确环境业务领域直通（仍排除生活饮用水/食品安全等混挂项）
    if pa_n in _ENV_PARENT_NORM and not any(p in combo for p in ("生活饮用水", "食品安全", "生物安全柜")):
        return "env"
    # 3. 非环境业务领域 / 非环境语境 → 不给 env
    if any(w in ctx for w in NON_ENV_FIELDS) or any(p in combo for p in NON_ENV_PHRASES):
        return non_env()
    # 4. 环境要素 type 类别 / item 标准类别名精确匹配
    if ty_n in _ENV_TYPE_NORM:
        return "env"
    if it_n and it_n in _ENV_CANON_NORM:
        return "env"
    # 5. 关键词兜底（排除"饮用水"，泛词需上下文环境提示）
    if not any(w in ctx for w in _NON_ENV_CONTEXTS):
        env_hint = any(h in ctx for h in _ENV_CTX_HINTS) or ty_n in _ENV_TYPE_NORM
        for w in kws:
            if not w or w == "饮用水":
                continue
            if w in _GENERIC_ENV_WORDS and ctx and not env_hint:
                continue
            if w in item or (ctx and w in ctx) or (env_hint and w in std):
                return "env"
    return non_env()


# 环境检测命中口径（2026-12-24 调整）：只要机构场所能力中存在任一环境检测类条目即视为能够做环境检测。
# 旧版“最少 5 项且占比 40%”门槛会漏掉综合检测院/环境项目占比较低但确实具备环境检测能力的机构，
# 按业务反馈“宁可慢、不可漏”取消该门槛；min_env_items / min_env_ratio 参数保留仅为兼容旧调用。
DEFAULT_ENV_MIN_ITEMS = 1
DEFAULT_ENV_MIN_RATIO = 0.0


def env_main_ok(cat_counts, ability_total, min_items=None, min_ratio=None):
    """机构是否具备环境检测能力：任一环境检测场所能力条目即命中（不做占比/项数门槛）。"""
    env = int((cat_counts or {}).get("env", 0) or 0)
    return env > 0


def org_match(cat_counts, ability_total, categories, min_env_items=None,
              min_env_ratio=None):
    """机构是否命中所选业务范围（env：任一环境条目；其余类别：命中项数>0）。"""
    for k in (list(categories) if categories else list(DEFAULT_CATEGORIES)):
        if k == "env":
            if env_main_ok(cat_counts, ability_total):
                return True
        elif int((cat_counts or {}).get(k, 0) or 0) > 0:
            return True
    return False


def scope_text(cat_items, categories, limit=MAX_ITEMS_PER_CATEGORY):
    """把所选分类的命中条目按分类顺序用顿号连接，总量截断 limit 条。"""
    out = []
    seen = set()
    for key in categories or []:
        for item in (cat_items or {}).get(key) or []:
            if not item or item in seen:
                continue
            seen.add(item)
            out.append(str(item))
            if len(out) >= limit:
                return "、".join(out)
    return "、".join(out)


def categories_label(categories):
    return "+".join(CATEGORY_LABELS.get(k, k) for k in (categories or [])) or "全部"


def normalize_categories(value):
    """规范化分类 key 列表（去重、按固定顺序、过滤未知值）。"""
    if isinstance(value, str):
        value = [x.strip() for x in value.replace("，", ",").split(",") if x.strip()]
    if not isinstance(value, (list, tuple)):
        return []
    wanted = set(str(x).strip() for x in value if str(x).strip() in CATEGORY_LABELS)
    return [k for k in CATEGORY_KEYS if k in wanted]


def category_defaults():
    return [{"key": k, "label": v, "default": k == CATEGORY_DEFAULT} for k, v in CATEGORIES]
