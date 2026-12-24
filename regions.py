# -*- coding: utf-8 -*-
"""省市县联动数据与地区匹配（全国省-地市-区县，区县来自内置行政区划数据）。"""
try:
    from regions_data import CITY_COUNTIES
except Exception:  # pragma: no cover
    CITY_COUNTIES = {}

ALL = "全部"

PROVINCE_CITIES = {
    "北京市": ["北京市"], "天津市": ["天津市"], "上海市": ["上海市"], "重庆市": ["重庆市"],
    "河北省": ["石家庄市", "唐山市", "秦皇岛市", "邯郸市", "邢台市", "保定市", "张家口市", "承德市", "沧州市", "廊坊市", "衡水市"],
    "山西省": ["太原市", "大同市", "阳泉市", "长治市", "晋城市", "朔州市", "晋中市", "运城市", "忻州市", "临汾市", "吕梁市"],
    "内蒙古自治区": ["呼和浩特市", "包头市", "乌海市", "赤峰市", "通辽市", "鄂尔多斯市", "呼伦贝尔市", "巴彦淖尔市", "乌兰察布市", "兴安盟", "锡林郭勒盟", "阿拉善盟"],
    "辽宁省": ["沈阳市", "大连市", "鞍山市", "抚顺市", "本溪市", "丹东市", "锦州市", "营口市", "阜新市", "辽阳市", "盘锦市", "铁岭市", "朝阳市", "葫芦岛市"],
    "吉林省": ["长春市", "吉林市", "四平市", "辽源市", "通化市", "白山市", "松原市", "白城市", "延边朝鲜族自治州"],
    "黑龙江省": ["哈尔滨市", "齐齐哈尔市", "鸡西市", "鹤岗市", "双鸭山市", "大庆市", "伊春市", "佳木斯市", "七台河市", "牡丹江市", "黑河市", "绥化市", "大兴安岭地区"],
    "江苏省": ["南京市", "无锡市", "徐州市", "常州市", "苏州市", "南通市", "连云港市", "淮安市", "盐城市", "扬州市", "镇江市", "泰州市", "宿迁市"],
    "浙江省": ["杭州市", "宁波市", "温州市", "嘉兴市", "湖州市", "绍兴市", "金华市", "衢州市", "舟山市", "台州市", "丽水市"],
    "安徽省": ["合肥市", "芜湖市", "蚌埠市", "淮南市", "马鞍山市", "淮北市", "铜陵市", "安庆市", "黄山市", "滁州市", "阜阳市", "宿州市", "六安市", "亳州市", "池州市", "宣城市"],
    "福建省": ["福州市", "厦门市", "莆田市", "三明市", "泉州市", "漳州市", "南平市", "龙岩市", "宁德市"],
    "江西省": ["南昌市", "景德镇市", "萍乡市", "九江市", "新余市", "鹰潭市", "赣州市", "吉安市", "宜春市", "抚州市", "上饶市"],
    "山东省": ["济南市", "青岛市", "淄博市", "枣庄市", "东营市", "烟台市", "潍坊市", "济宁市", "泰安市", "威海市", "日照市", "临沂市", "德州市", "聊城市", "滨州市", "菏泽市"],
    "河南省": ["郑州市", "开封市", "洛阳市", "平顶山市", "安阳市", "鹤壁市", "新乡市", "焦作市", "濮阳市", "许昌市", "漯河市", "三门峡市", "南阳市", "商丘市", "信阳市", "周口市", "驻马店市", "济源市"],
    "湖北省": ["武汉市", "黄石市", "十堰市", "宜昌市", "襄阳市", "鄂州市", "荆门市", "孝感市", "荆州市", "黄冈市", "咸宁市", "随州市", "恩施土家族苗族自治州", "仙桃市", "潜江市", "天门市", "神农架林区"],
    "湖南省": ["长沙市", "株洲市", "湘潭市", "衡阳市", "邵阳市", "岳阳市", "常德市", "张家界市", "益阳市", "郴州市", "永州市", "怀化市", "娄底市", "湘西土家族苗族自治州"],
    "广东省": ["广州市", "韶关市", "深圳市", "珠海市", "汕头市", "佛山市", "江门市", "湛江市", "茂名市", "肇庆市", "惠州市", "梅州市", "汕尾市", "河源市", "阳江市", "清远市", "东莞市", "中山市", "潮州市", "揭阳市", "云浮市"],
    "广西壮族自治区": ["南宁市", "柳州市", "桂林市", "梧州市", "北海市", "防城港市", "钦州市", "贵港市", "玉林市", "百色市", "贺州市", "河池市", "来宾市", "崇左市"],
    "海南省": ["海口市", "三亚市", "三沙市", "儋州市", "五指山市", "琼海市", "文昌市", "万宁市", "东方市", "定安县", "屯昌县", "澄迈县", "临高县", "白沙黎族自治县", "昌江黎族自治县", "乐东黎族自治县", "陵水黎族自治县", "保亭黎族苗族自治县", "琼中黎族苗族自治县"],
    "四川省": ["成都市", "自贡市", "攀枝花市", "泸州市", "德阳市", "绵阳市", "广元市", "遂宁市", "内江市", "乐山市", "南充市", "眉山市", "宜宾市", "广安市", "达州市", "雅安市", "巴中市", "资阳市", "阿坝藏族羌族自治州", "甘孜藏族自治州", "凉山彝族自治州"],
    "贵州省": ["贵阳市", "六盘水市", "遵义市", "安顺市", "毕节市", "铜仁市", "黔西南布依族苗族自治州", "黔东南苗族侗族自治州", "黔南布依族苗族自治州"],
    "云南省": ["昆明市", "曲靖市", "玉溪市", "保山市", "昭通市", "丽江市", "普洱市", "临沧市", "楚雄彝族自治州", "红河哈尼族彝族自治州", "文山壮族苗族自治州", "西双版纳傣族自治州", "大理白族自治州", "德宏傣族景颇族自治州", "怒江傈僳族自治州", "迪庆藏族自治州"],
    "西藏自治区": ["拉萨市", "日喀则市", "昌都市", "林芝市", "山南市", "那曲市", "阿里地区"],
    "陕西省": ["西安市", "铜川市", "宝鸡市", "咸阳市", "渭南市", "延安市", "汉中市", "榆林市", "安康市", "商洛市"],
    "甘肃省": ["兰州市", "嘉峪关市", "金昌市", "白银市", "天水市", "武威市", "张掖市", "平凉市", "酒泉市", "庆阳市", "定西市", "陇南市", "临夏回族自治州", "甘南藏族自治州"],
    "青海省": ["西宁市", "海东市", "海北藏族自治州", "黄南藏族自治州", "海南藏族自治州", "果洛藏族自治州", "玉树藏族自治州", "海西蒙古族藏族自治州"],
    "宁夏回族自治区": ["银川市", "石嘴山市", "吴忠市", "固原市", "中卫市"],
    "新疆维吾尔自治区": ["乌鲁木齐市", "克拉玛依市", "吐鲁番市", "哈密市", "昌吉回族自治州", "博尔塔拉蒙古自治州", "巴音郭楞蒙古自治州", "阿克苏地区", "克孜勒苏柯尔克孜自治州", "喀什地区", "和田地区", "伊犁哈萨克自治州", "塔城地区", "阿勒泰地区", "石河子市", "阿拉尔市", "图木舒克市", "五家渠市", "北屯市", "铁门关市", "双河市", "可克达拉市", "昆玉市", "胡杨河市", "新星市", "白杨市"],
}

SD_COUNTIES = {
    "济南市": ["历下区", "市中区", "槐荫区", "天桥区", "历城区", "长清区", "章丘区", "济阳区", "莱芜区", "钢城区", "平阴县", "商河县", "高新区", "南部山区"],
    "青岛市": ["市南区", "市北区", "黄岛区", "崂山区", "李沧区", "城阳区", "即墨区", "胶州市", "平度市", "莱西市", "高新区"],
    "淄博市": ["淄川区", "张店区", "博山区", "临淄区", "周村区", "桓台县", "高青县", "沂源县", "高新区", "经济开发区"],
    "枣庄市": ["市中区", "薛城区", "峄城区", "台儿庄区", "山亭区", "滕州市", "高新区"],
    "东营市": ["东营区", "河口区", "垦利区", "利津县", "广饶县", "经济开发区"],
    "烟台市": ["芝罘区", "福山区", "牟平区", "莱山区", "蓬莱区", "龙口市", "莱阳市", "莱州市", "招远市", "栖霞市", "海阳市", "开发区", "高新区"],
    "潍坊市": ["潍城区", "寒亭区", "坊子区", "奎文区", "临朐县", "昌乐县", "青州市", "诸城市", "寿光市", "安丘市", "高密市", "昌邑市", "高新区", "滨海区"],
    "济宁市": ["任城区", "兖州区", "微山县", "鱼台县", "金乡县", "嘉祥县", "汶上县", "泗水县", "梁山县", "曲阜市", "邹城市", "高新区"],
    "泰安市": ["泰山区", "岱岳区", "宁阳县", "东平县", "新泰市", "肥城市", "高新区"],
    "威海市": ["环翠区", "文登区", "荣成市", "乳山市", "火炬高技术产业开发区", "经济技术开发区", "临港经济技术开发区"],
    "日照市": ["东港区", "岚山区", "五莲县", "莒县", "经济开发区"],
    "临沂市": ["兰山区", "罗庄区", "河东区", "沂南县", "郯城县", "沂水县", "兰陵县", "费县", "平邑县", "莒南县", "蒙阴县", "临沭县", "高新区"],
    "德州市": ["德城区", "陵城区", "宁津县", "庆云县", "临邑县", "齐河县", "平原县", "夏津县", "武城县", "乐陵市", "禹城市", "天衢新区", "经济开发区"],
    "聊城市": ["东昌府区", "茌平区", "阳谷县", "莘县", "东阿县", "冠县", "高唐县", "临清市", "高新区"],
    "滨州市": ["滨城区", "沾化区", "惠民县", "阳信县", "无棣县", "博兴县", "邹平市", "经济开发区"],
    "菏泽市": ["牡丹区", "定陶区", "曹县", "单县", "成武县", "巨野县", "郓城县", "鄄城县", "东明县", "高新区"],
}


def get_cities(province):
    return [ALL] + PROVINCE_CITIES.get(province, [])


def get_counties(province, city):
    if not city or city == ALL:
        return [ALL]
    full = (CITY_COUNTIES.get(province) or {}).get(city)
    if full:
        out = [ALL]
        for x in full:
            if x not in out:
                out.append(x)
        return out
    if province == "山东省":
        return [ALL] + SD_COUNTIES.get(city, [])
    return [ALL]


def province_units(province):
    """该省全部地市名 + 区县名（含直辖市/省直辖县），用于按地区检索机构列表。"""
    cmap = CITY_COUNTIES.get(province) or {}
    out = []
    seen = set()
    for city in (PROVINCE_CITIES.get(province) or list(cmap.keys())):
        for name in [city] + list(cmap.get(city) or []):
            name = (name or "").strip()
            if name and len(name) >= 2 and name not in seen:
                seen.add(name)
                out.append(name)
    for city, names in cmap.items():
        if city not in seen and len(city) >= 2:
            seen.add(city)
            out.append(city)
        for name in names:
            name = (name or "").strip()
            if name and len(name) >= 2 and name not in seen:
                seen.add(name)
                out.append(name)
    return out


def list_queries(province):
    """省级机构列表检索词：省名 + 全部地市/区县名（接口 addr 为模糊匹配，需分区县补全）。"""
    out = []
    seen = set()
    for name in [province] + province_units(province):
        name = (name or "").strip()
        if name and name not in seen:
            seen.add(name)
            out.append(name)
    return out


_ADMIN_TAIL = "省市州县区盟旗"
_PROV_SHORT_CACHE = {}


def _province_short(province):
    short = _PROV_SHORT_CACHE.get(province)
    if short is not None:
        return short
    short = province
    for suffix in ("维吾尔自治区", "壮族自治区", "回族自治区", "自治区", "特别行政区", "省", "市"):
        if short.endswith(suffix):
            short = short[: -len(suffix)]
            break
    _PROV_SHORT_CACHE[province] = short
    return short


_PROVINCE_UNIT_INDEX = {}


def _province_unit_index():
    """(地市->省, 区县->省, 短省名列表) —— 用于从地址快速判断所属省份。"""
    if _PROVINCE_UNIT_INDEX:
        return _PROVINCE_UNIT_INDEX
    city_to_prov = {}
    unit_to_provs = {}
    for prov, cities in PROVINCE_CITIES.items():
        cmap = CITY_COUNTIES.get(prov) or {}
        for c in cities:
            city_to_prov.setdefault(c, set()).add(prov)
        for c, names in cmap.items():
            city_to_prov.setdefault(c, set()).add(prov)
            for n in names or []:
                unit_to_provs.setdefault(n, set()).add(prov)
    city_by2 = {}
    unit_by2 = {}
    for name, provs in city_to_prov.items():
        if len(name) >= 2:
            city_by2.setdefault(name[:2], []).append((name, provs))
    for name, provs in unit_to_provs.items():
        if len(name) >= 2:
            unit_by2.setdefault(name[:2], []).append((name, provs))
    for d in (city_by2, unit_by2):
        for k in d:
            d[k].sort(key=lambda x: -len(x[0]))
    _PROVINCE_UNIT_INDEX["city_by2"] = city_by2
    _PROVINCE_UNIT_INDEX["unit_by2"] = unit_by2
    return _PROVINCE_UNIT_INDEX


def infer_province(addr):
    """从注册地址判断所属省份（用于全国机构目录按省归集）。无法判断返回空串。"""
    s = (addr or "").replace(" ", "").replace("\u3000", "")
    if not s:
        return ""
    # 1) 省全称前缀
    for prov in PROVINCE_CITIES:
        if s.startswith(prov):
            return prov
    idx = _province_unit_index()
    # 2) 省简称前缀（如“内蒙古呼和浩特…”“广西南宁…”）
    for prov in PROVINCE_CITIES:
        short = _province_short(prov)
        if short and s.startswith(short):
            rest = s[len(short):]
            if not rest:
                return prov
            if rest[0] in _ADMIN_TAIL:
                return prov
            for c in (PROVINCE_CITIES.get(prov) or []):
                if rest.startswith(c):
                    return prov
            head = rest[:14]
            for c, names in (CITY_COUNTIES.get(prov) or {}).items():
                if head.startswith(c) or any(head.startswith(n) for n in (names or [])):
                    return prov
    key2 = s[:2]
    # 3) 地市前缀
    for city, provs in idx["city_by2"].get(key2, ()):
        if s.startswith(city):
            return next(iter(provs)) if len(provs) == 1 else ""
    # 4) 区县前缀
    for unit, provs in idx["unit_by2"].get(key2, ()):
        if s.startswith(unit):
            return next(iter(provs)) if len(provs) == 1 else ""
    # 5) 地址前12字含省名
    head = s[:12]
    for prov in PROVINCE_CITIES:
        if prov in head:
            return prov
    return ""


def addr_in_province(addr, province):
    """地址是否属于指定省份（避免“朝阳区/市中区”等同名区县跨省误收）。"""
    s = (addr or "").replace(" ", "").replace("\u3000", "")
    province = (province or "").strip()
    if not s:
        return False
    if province and s.startswith(province):
        return True
    units = []
    cmap = CITY_COUNTIES.get(province) or {}
    for city in (PROVINCE_CITIES.get(province) or []):
        units.append(city)
    for city, names in cmap.items():
        units.append(city)
        units.extend(names or [])
    units = [u for u in units if u]
    if province and province in s[:12]:
        return True
    short = province
    for suffix in ("维吾尔自治区", "壮族自治区", "回族自治区", "自治区", "特别行政区", "省", "市"):
        if short.endswith(suffix):
            short = short[: -len(suffix)]
            break
    if short and s.startswith(short):
        rest = s[len(short):]
        if not rest:
            return True
        if rest[0] in "省市州县区盟旗":
            return True
        for u in units:
            if rest.startswith(u):
                return True
    for u in units:
        if s.startswith(u):
            return True
    return False


def region_ok(addr, province, city="", county=""):
    """按地市/区县过滤地址（优先使用行政区解析，避免路名如“济南东路”误命中）。"""
    city = (city or "").strip()
    county = (county or "").strip()
    if city in ("", ALL) and county in ("", ALL):
        return True
    addr = (addr or "").replace(" ", "")
    try:
        from presets import split_city_county
        parsed_city, parsed_county = split_city_county(addr, province)
    except Exception:
        parsed_city, parsed_county = "", ""
    if city not in ("", ALL):
        city_core = city.rstrip("市")
        if parsed_city:
            pc = parsed_city.rstrip("市")
            if not (parsed_city == city or pc == city_core or (city_core and pc.startswith(city_core)) or (pc and city_core.startswith(pc))):
                return False
        else:
            # 解析不出地市时，仅在地址开头部分匹配，避免路名误命中
            head = addr[:12]
            if not (city in head or (city_core and city_core in head)):
                return False
    if county not in ("", ALL):
        if parsed_county:
            if not (parsed_county == county or county in parsed_county or parsed_county in county):
                return False
        else:
            if county not in addr[6:]:
                return False
    return True
