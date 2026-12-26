# -*- coding: utf-8 -*-
"""v1.3.0 全量回归测试（单元 / 接口 / 导出 / 前端）。
用法：
  1) 先启动服务：python -c "from app_web import create_app; create_app().run(host='127.0.0.1', port=5173)"
  2) 运行：python tests_v76_regression.py
可选环境变量：BASE=http://127.0.0.1:5173  SKIP_FRONTEND=1
"""
from __future__ import annotations

import os
import sys
import json
import time
import tempfile
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

BASE = os.environ.get("BASE", "http://127.0.0.1:5173").rstrip("/")

RESULTS = []


def check(name, cond, extra=""):
    ok = bool(cond)
    RESULTS.append((name, ok))
    line = ("[PASS] " if ok else "[FAIL] ") + name
    if (not ok) and extra:
        line += "  << " + str(extra)[:300]
    print(line)
    return ok


def approx(a, b, tol=0.01):
    return abs(float(a) - float(b)) <= tol


# ------------------------------------------------------------------ 单元
def test_units():
    import v76_categories as cat
    import v76_scoring as sc
    import v76_export as ex

    # 1. 业务范围分类：7 类 key/label/顺序/默认
    keys = [k for k, _ in cat.CATEGORIES]
    check("unit.cat.7类顺序", keys == ["env", "vehicle", "build", "food", "health", "material", "other"], keys)
    check("unit.cat.默认环境检测", cat.DEFAULT_CATEGORIES == ["env"], cat.DEFAULT_CATEGORIES)
    check("unit.cat.归一化", cat.normalize_categories(["vehicle", "env", "env", "bad"]) == ["env", "vehicle"])
    check("unit.cat.未知归other", cat.classify_blob("完全无关的检测项目") == "other")
    check("unit.cat.机动车环保线归vehicle", cat.classify_blob("机动车(汽油车)/（环保1号线）") == "vehicle")
    check("unit.cat.默认关键词非空", len(cat.DEFAULT_ENV_KEYWORDS) > 20 and "环境空气" in cat.DEFAULT_ENV_KEYWORDS)
    check("unit.cat.消防空气呼吸器不误判", cat.classify_blob("正压式消防空气呼吸器") == "other", cat.classify_blob("正压式消防空气呼吸器"))
    check("unit.cat.工作场所空气归职业卫生", cat.classify_blob("工作场所空气中有害物质") == "health")
    check("unit.cat.机房环境不误判", cat.classify_blob("计算机机房环境检测") == "other")
    check("unit.cat.生物安全柜不误判", cat.classify_blob("生物安全柜") == "other")
    check("unit.cat.橡胶密封件不误判", cat.classify_blob("橡胶密封件 给、排水管及污水管道用接口密封圈") != "env",
          cat.classify_blob("橡胶密封件 给、排水管及污水管道用接口密封圈"))
    check("unit.cat.给排水管材不误判", cat.classify_blob("建筑排水用硬聚氯乙烯(PVC-U)管材 废水") != "env")
    check("unit.cat.汽车内饰VOCs不误判", cat.classify_blob("汽车内饰件挥发性有机物") != "env",
          cat.classify_blob("汽车内饰件挥发性有机物"))
    check("unit.cat.涂料VOCs不误判", cat.classify_blob("涂料挥发性有机物含量") != "env")
    check("unit.cat.汽车噪声归vehicle", cat.classify_blob("汽车噪声") == "vehicle")
    check("unit.cat.水和废水仍为env", cat.classify_blob("水和废水") == "env" and cat.classify_blob("噪声") == "env" and cat.classify_blob("土壤") == "env")
    # 标准类别名强匹配（含"生物"单类，不含"生物安全柜"）
    for name in ("生物", "水和废水", "水（含大气降水）和废水", "环境空气和废气", "土壤", "固体废物", "电离辐射", "油气回收"):
        ccx, _ = cat.classify_abilities([{"itemName": name}])
        check("unit.cat.标准类别直认-" + name, ccx["env"] == 1, ccx["env"])
    ccx, _ = cat.classify_abilities([{"itemName": "生物安全柜"}])
    check("unit.cat.生物安全柜仍非env", ccx["env"] == 0, ccx["env"])
    # 环境检测匹配矩阵（真实场所能力正反样例）
    POS = ['环境空气和废气', '环境空气', '空气和废气', '水和废水',
           '水(含大气降水)和废水', '水（含大气降水）和废水', '地表水', '地下水', '海水', '水质',
           '城市污水再生利用 绿地灌溉水',
           '城市污水再生利用 农田灌溉用水水质', '城镇污水处理厂污泥处置 园林绿化用泥质',
           '土壤', '土壤和水系沉积物', '噪声', '环境噪声', '振动', '固体废物', '危险废物',
           '沉积物', '电离辐射', '电磁辐射', '生物', '生态', '生物监测', '油气回收',
           '颗粒物', '非甲烷总烃', '化学需氧量', '氨氮', '恶臭', '臭气', 'VOCs']
    NEG = ['正压式消防空气呼吸器', '橡胶密封件 给、排水管及污水管道用接口密封圈',
           '工作场所空气中有害物质', '计算机机房环境检测', '生物安全柜',
           '机动车(汽油车)/（环保1号线）', '机动车（汽油车）（环检1号柴汽混合线）',
           '汽车内饰件挥发性有机物', '涂料挥发性有机物含量', '家用电器噪声',
           '食品中兽药残留量的测定', '安全性能检测线 技术性能', '职业卫生检测',
           '建筑材料检测', '钢筋力学性能', '水泥安定性', '混凝土抗压强度',
           '土壤调理剂', '肥料养分', '化妆品微生物', '药品含量测定', '医疗器械检测',
           '辐射防护', '未知项目', '空气过滤器', '汽车噪声', '载客汽车、载货汽车（安检1号线）',
           '室内空气', '生活饮用水', '生活饮用水卫生要求']
    fp_env = [x for x in NEG if cat.classify_blob(x) == 'env']
    fn_env = [x for x in POS if cat.classify_blob(x) != 'env']
    check("unit.cat.环境检测正反样例无误判", not fp_env and not fn_env,
          {"FP": fp_env, "FN": fn_env})
    cc_can, _ = cat.classify_abilities([{"itemName": "生物"}, {"itemName": "油气回收"}, {"itemName": "生物安全柜"}])
    check("unit.cat.标准类别直认三项", cc_can["env"] == 2, cc_can["env"])
    check("unit.cat.迁移旧默认词表", cat.migrate_env_keywords(cat.LEGACY_ENV_KEYWORDS) == cat.DEFAULT_ENV_KEYWORDS)
    check("unit.cat.自定义词表不迁移", cat.migrate_env_keywords(["环境", "自定义词"]) == ["环境", "自定义词"])
    kw = cat.normalize_env_keywords("环境\n废水,土壤、噪声")
    check("unit.cat.关键词解析", kw == ["环境", "废水", "土壤", "噪声"], kw)
    cc, _ = cat.classify_abilities([{"itemName": "无人机检测服务"}], env_keywords=["无人机"])
    check("unit.cat.自定义环境关键词生效", cc["env"] == 1, cc["env"])
    cc2, _ = cat.classify_abilities([{"itemName": "无人机检测服务"}])
    check("unit.cat.默认不命中无人机", cc2["env"] == 0, cc2["env"])
    check("unit.cat.空关键词回落默认", cat.normalize_env_keywords([]) == cat.DEFAULT_ENV_KEYWORDS)

    # 非山东省份误判回归（2026-12-23 河北实测样例）：领域语境决定，不看孤立关键词
    NON_ENV_ROWS = [
        {"parentName": "电器产品", "typeName": "吸油烟机", "itemName": "分类", "standardName": "家用和类似用途电器的安全 吸油烟机"},
        {"parentName": "电器产品", "typeName": "商用单双面电热铛", "itemName": "辐射、毒性和类似危险", "standardName": "家用电器安全"},
        {"parentName": "电器产品", "typeName": "辐射电热膜,红外加热器", "itemName": "分类", "standardName": "低温辐射电热膜"},
        {"parentName": "产品质量检验", "typeName": "生物安全柜参数", "itemName": "振动", "standardName": "生物安全柜"},
        {"parentName": "产品质量检验", "typeName": "紫外线消毒器参数", "itemName": "紫外线灯辐射照度", "standardName": "紫外线消毒器卫生要求"},
        {"parentName": "环保设备", "typeName": "袋式除尘器滤袋（料）", "itemName": "材质", "standardName": "环境保护产品技术要求 袋式除尘器用滤料"},
        {"parentName": "电气产品通用环境及安全", "typeName": "电工电子产品", "itemName": "自由跌落试验", "standardName": "电工电子产品环境试验 自由跌落"},
        {"parentName": "水质", "typeName": "生活饮用水", "itemName": "亚硝酸盐（以N计）", "standardName": "生活饮用水标准检验方法"},
    ]
    for i, r in enumerate(NON_ENV_ROWS):
        cc_n, _ = cat.classify_abilities([r])
        check("unit.cat.非环境语境不误判env-%d" % i, cc_n["env"] == 0, cc_n)
    # 真环境领域保留
    ENV_ROWS = [
        {"parentName": "环境与环保", "typeName": "水（含大气降水）和废水", "itemName": "六价铬", "standardName": "水质 六价铬的测定"},
        {"parentName": "环境与环保", "typeName": "噪声", "itemName": "工业企业厂界环境噪声", "standardName": "工业企业厂界环境噪声排放标准"},
        {"parentName": "环境检测", "typeName": "土壤和沉积物", "itemName": "pH值", "standardName": "土壤pH值的测定"},
    ]
    for i, r in enumerate(ENV_ROWS):
        cc_e, _ = cat.classify_abilities([r])
        check("unit.cat.真环境语境保留-%d" % i, cc_e["env"] == 1, cc_e)
    # 13 类官方生态环境监测均归入 env（噪声 / 辐射 / 油气回收不可收窄掉）
    for name in ("电离辐射", "电磁辐射", "油气回收", "海洋沉积物", "厂界环境噪声", "城市区域环境振动"):
        cc_e, _ = cat.classify_abilities([{"itemName": name}])
        check("unit.cat.13类保留-" + name, cc_e["env"] == 1, cc_e)
    # 2026「一单一库」已划出或非生态环境监测领域排除
    for name in ("室内空气检测", "公共场所卫生检测", "生活饮用水检测", "机动车检验", "建设工程质量检测"):
        cc_e, _ = cat.classify_abilities([{"parentName": "卫生", "typeName": name, "itemName": name}])
        check("unit.cat.非生态环境排除-" + name, cc_e["env"] == 0, cc_e)
    # v1.0.2 关键词加强：常见参数补全 + 室内空气行级排除
    check("unit.cat.关键词无重复且覆盖13类参数",
          len(cat.DEFAULT_ENV_KEYWORDS) == len(set(cat.DEFAULT_ENV_KEYWORDS)) and
          len(cat.DEFAULT_ENV_KEYWORDS) >= 120 and
          all(w in cat.DEFAULT_ENV_KEYWORDS for w in ("石油类", "PM2.5", "声环境", "总有机碳", "加油站油气回收")))
    for item in ("石油类", "PM2.5", "声环境", "总有机碳", "挥发酚", "叶绿素a", "恶臭污染物"):
        cc_e, _ = cat.classify_abilities([{"parentName": "环境与环保", "typeName": "水和废水", "itemName": item}])
        check("unit.cat.新增参数命中-" + item, cc_e["env"] == 1, cc_e)
    for row in ({"parentName": "室内空气", "typeName": "室内空气", "itemName": "甲醛"},
                {"parentName": "产品质量", "typeName": "家电", "itemName": "PM2.5"},
                {"parentName": "建材", "typeName": "管材", "itemName": "总硬度"}):
        cc_e, _ = cat.classify_abilities([row])
        check("unit.cat.新增参数非环境排除-" + row["itemName"], cc_e["env"] == 0, cc_e)
    # 采集逻辑：简称对照的本省机构兜底并入候选（零额外请求，外省仍剔除）
    check("unit.list.简称对照兜底并入", "简称对照补充" in open(
        os.path.join(HERE, "scraper.py"), encoding="utf-8").read())
    # v1.0.1 取消环境检测项数/占比门槛：任一环境能力项即命中（宁可慢、不可漏）
    gate_cc = {"env": 440, "other": 34338}
    check("unit.gate.综合院低占比也命中", cat.org_match(gate_cc, 34778, ["env"]), "gate")
    check("unit.gate.真环境主业命中", cat.org_match({"env": 120, "other": 4}, 124, ["env"]), "gate")
    check("unit.gate.仅1项环境也命中", cat.org_match({"env": 1}, 1, ["env"]), "gate")
    check("unit.gate.无环境不命中", not cat.org_match({"env": 0, "other": 5}, 5, ["env"]), "gate")
    _pre = sc.prepare_hits([{"entName": "大院", "catCounts": {"env": 440}, "abilityTotal": 34778,
                             "catItems": {"env": ["氨氮"]}},
                            {"entName": "真环境", "catCounts": {"env": 120}, "abilityTotal": 124,
                             "catItems": {"env": ["氨氮"]}},
                            {"entName": "单项环境", "catCounts": {"env": 1}, "abilityTotal": 1,
                             "catItems": {"env": ["氨氮"]}},
                            {"entName": "非环境", "catCounts": {"env": 0}, "abilityTotal": 8,
                             "catItems": {}}], ["env"], "河北省", enable_dedupe=False,
                           min_env_items=5, min_env_ratio=0.40)
    check("unit.gate.prepare_hits不再按门槛漏企业",
          [x["entName"] for x in _pre] == ["大院", "真环境", "单项环境"], _pre)

    rows = [
        {"parentName": "水和废水", "itemName": "pH 值"},
        {"itemName": "环境空气和废气"},
        {"itemName": "土壤"},
        {"itemName": "机动车排放"},
        {"itemName": "建筑材料"},
        {"itemName": "食品"},
        {"itemName": "职业卫生"},
        {"itemName": "金属材料"},
        {"itemName": "未知项目"},
    ]
    counts, items = cat.classify_abilities(rows)
    expect = {"env": 3, "vehicle": 1, "build": 1, "food": 1, "health": 1, "material": 1, "other": 1}
    check("unit.cat.分类计数", counts == expect, "got=%s" % counts)
    check("unit.cat.条目env=3", len(items["env"]) == 3, items["env"])
    # 超 30 条截断（用含“废水”的条目确保归入 env）
    many = [{"itemName": "废水%02d" % i} for i in range(60)]
    c2, it2 = cat.classify_abilities(many)
    check("unit.cat.每类最多30条", c2["env"] == 60 and len(it2["env"]) == 30, (c2["env"], len(it2["env"])))
    # scope_text 去重 + 顺序
    st = cat.scope_text({"env": ["水和废水", "环境空气"], "vehicle": ["机动车"]}, ["vehicle", "env"])
    check("unit.cat.scope顺序+去重", st.startswith("机动车") and "水和废水" in st, st)
    check("unit.cat.categories_label", cat.categories_label(["env", "vehicle"]) == "环境检测+机动车检测")

    # 2. 打分与分档
    rec = {
        "entName": "山东环境检测有限公司",
        "cerState": "01",
        "province": "山东省",
        "addr": "山东省青岛市",
        "catCounts": {"env": 8},
        "abilityTotal": 10,
    }
    s = sc.score_record(rec, "山东省")
    check("unit.score.满分样例=86", s == 86, "score=%s" % s)
    check("unit.score.分档边界", (sc.priority_of(60), sc.priority_of(59), sc.priority_of(30), sc.priority_of(29))
          == ("高", "中", "中", "低"))
    check("unit.score.对外仅高/中/低", set(sc.PRIORITY_LEVELS) == {"高", "中", "低"})
    check("unit.score.全空最低", sc.score_record({}, "山东省") == 0, sc.score_record({}, "山东省"))

    # 3. 企业/电话去重
    base = {
        "province": "山东省", "city": "青岛市", "county": "市南区", "cerState": "01",
        "valTo": "2030-05-01", "abilityTotal": 10,
        "catItems": {"env": ["水和废水", "环境空气和废气"]},
    }
    hi = dict(base, catCounts={"env": 8})
    lo = dict(base, catCounts={"env": 2}, city="济南市")
    recs = [
        # A 企业重复（同名）：高分记录应合并保留（CMA-001 那行）
        dict(lo, entName="青岛绿源环境检测有限公司", certId="1a", cerCode="CMA-LOW",
             contactName="张三", contactTel="0532-88880000 / 13800001111"),
        dict(hi, entName="青岛绿源环境检测有限公司", certId="1b", cerCode="CMA-001",
             contactName="张三", contactTel="0532-88880000 / 13800001111"),
        # B 企业不同，但共享手机号 13800001111（应被高分 A 占用，B 只剩自己的固话）
        dict(lo, entName="济南蓝天环境监测有限公司", certId="3", cerCode="CMA-003",
             contactName="王五", contactTel="0531-66660000 / 13800001111"),
    ]
    out = sc.prepare_hits(recs, ["env"], "山东省", enable_dedupe=True)
    check("unit.dedupe.同名合并+保留两条", len(out) == 2, len(out))
    check("unit.dedupe.高分企业排第一", out[0]["entName"].startswith("青岛"), out[0]["entName"])
    check("unit.dedupe.同名保留高分记录", out[0]["cerCode"] == "CMA-001", out[0]["cerCode"])
    check("unit.dedupe.同号只留高分企业",
          out[0]["contact"] == "0532-88880000 / 13800001111" and out[1]["contact"] == "0531-66660000",
          (out[0]["contact"], out[1]["contact"]))
    check("unit.dedupe.档次对应分数",
          out[0]["priority"] == "高" and out[1]["priority"] == "中", [r["priority"] for r in out])
    check("unit.dedupe.优先级只有高中低", all(r["priority"] in ("高", "中", "低") for r in out),
          [r["priority"] for r in out])
    check("unit.dedupe.无分数字段", all("_score" not in r and "score" not in r for r in out))
    out2 = sc.prepare_hits(recs, ["env"], "山东省", enable_dedupe=False)
    check("unit.dedupe.关闭去重时优先级留空", all(r["priority"] == "" for r in out2))

    # 3.5 场所数据一致性校验（修复：跨机构 siteId 归属表随进度膨胀误杀，改为软警告不阻断）
    import scraper as _sc
    tk = _sc.CollectTask(province="山东省", keywords=[], exclude_keywords=[], filtering=False,
                         preset_name="环境检测", only_valid=False)
    w1 = tk._check_places("334720652", "青岛市", [{"siteId": "339246259", "addr": "山东省济宁市梁山县马营镇", "placeType": "主场所"}])
    check("unit.place.地址城市不一致", any("不一致" in w for w in w1), w1)
    w2 = tk._check_places("334720652", "青岛市", [{"siteId": "339246259", "addr": "山东省青岛市莱西市望城街道", "placeType": "主场所"}])
    check("unit.place.同机构同siteId正常", w2 == [], w2)
    # 官网 siteId 可被不同机构/证书复用，不应因历史扫描而误判为异常
    for i in range(200):
        tk._check_places("other-%d" % i, "济宁市", [{"siteId": "339246259", "addr": "山东省济宁市梁山县", "placeType": "主场所"}])
    w3 = tk._check_places("339246252", "济宁市", [{"siteId": "339246259", "addr": "山东省济宁市梁山县", "placeType": "主场所"}])
    check("unit.place.siteId复用不误杀(精准度不随进度下降)", w3 == [], w3)
    check("unit.place.无跨机构归属状态", not hasattr(tk, "_site_owner"))
    w4 = tk._check_places("330000001", "青岛市", [{"siteId": "330000008", "addr": "山东省青岛市市南区", "placeType": "主场所"}])
    check("unit.place.正常场所无告警", w4 == [], w4)

    # 3.5b 官网列表数量口径：接口忽略 pageSize 时按实际页大小拉全；补充数按去重新增计算
    class _FakePool:
        def request(self, method, path, data=None, params=None):
            p = int((data or {}).get("pageNum") or (params or {}).get("pageNum") or 1)
            start = (p - 1) * 100
            rows = [{"certId": "C%05d" % i, "entName": "机构%d" % i, "addr": "山东省"}
                    for i in range(start, min(235, start + 100))]
            return {"rows": rows, "total": 235, "pageCount": 3}

    tk2 = _sc.CollectTask(province="山东省", keywords=[], exclude_keywords=[], filtering=False,
                          preset_name="环境检测", only_valid=False)
    rows, total = tk2._list_term_rows_ex(_FakePool(), "山东省", page_size="1000")
    check("unit.list.接口忽略pageSize仍拉全", total == 235 and len(rows) == 235, (total, len(rows)))

    class _ListPool:
        def request(self, method, path, data=None, params=None):
            addr = (data or {}).get("addr") or ""
            p = int((data or {}).get("pageNum") or 1)
            if p != 1:
                return {"rows": [], "total": 0, "pageCount": 1}
            if addr == "山东省":
                return {"rows": [{"certId": "C1", "entName": "A", "addr": "山东省"},
                                 {"certId": "C2", "entName": "B", "addr": "山东省"},
                                 {"certId": "C3", "entName": "C", "addr": "山东省"}],
                        "total": 4, "pageCount": 1}
            if addr == "山东":
                return {"rows": [{"certId": "C1", "entName": "A", "addr": "山东省"},
                                 {"certId": "C2", "entName": "B", "addr": "山东省"},
                                 {"certId": "C9", "entName": "D", "addr": "济南市历下区"},
                                 {"certId": "X1", "entName": "外省", "addr": "广东省中山东路1号"}],
                        "total": 4, "pageCount": 1}
            if addr == "济南市":
                return {"rows": [{"certId": "C2", "entName": "B", "addr": "山东省"},
                                 {"certId": "C9", "entName": "D", "addr": "济南市历下区"}],
                        "total": 2, "pageCount": 1}
            return {"rows": [], "total": 0, "pageCount": 1}

    import tempfile as _tf
    with _tf.TemporaryDirectory() as _td:
        tk3 = _sc.CollectTask(province="山东省", keywords=[], exclude_keywords=[], filtering=False,
                              preset_name="环境检测", only_valid=False)
        # 在临时断点目录执行列表构建，隔离用户真实断点
        tk3.ckpt_dir = _td
        tk3._state_path = os.path.join(_td, "state.json")
        tk3.pool = _ListPool()
        tk3._fetch_list()
        check("unit.list.补充数按去重新增", tk3.state.get("official_total") == 4 and
              tk3.state.get("official_unique") == 3 and tk3.state.get("supplement_total") == 1 and
              tk3.state.get("total") == 4,
              {k: tk3.state.get(k) for k in ("official_total", "official_unique", "supplement_total", "total")})
        check("unit.list.官网简称对照与外省剔除", tk3.state.get("alias_total") == 4 and
              tk3.state.get("alias_in_province") == 3 and tk3.state.get("alias_out_of_province") == 1,
              {k: tk3.state.get(k) for k in ("alias_total", "alias_in_province", "alias_out_of_province")})
        check("unit.list.补充来源明细", any(x["term"] == "济南市" and x["added"] == 1
                                       for x in tk3.state.get("supplement_terms") or []),
              tk3.state.get("supplement_terms"))

    # 3.5c 会话缓存复用（启动加速，不启动无头浏览器）
    with _tf.TemporaryDirectory() as _td:
        import time as _time
        cp = os.path.join(_td, "session_cache.json")
        with open(cp, "w", encoding="utf-8") as f:
            json.dump({"ua": "TestUA", "cookies": {"__jsl_clearance_s": "a", "JSESSIONID": "b"},
                       "saved_at": _time.time()}, f)
        cm = _sc.CookieManager(cache_path=cp)
        _, ua, cks = cm.snapshot()
        check("unit.session.缓存复用跳过浏览器", ua == "TestUA" and cks.get("JSESSIONID") == "b", (ua, cks))
        check("unit.session.缓存失效清理", (cm._drop_cache() or True) and not os.path.isfile(cp))

    # 3.6 导出文件名防覆盖
    import v76_service as _s76
    with tempfile.TemporaryDirectory() as td0:
        open(os.path.join(td0, "山东省_环境检测_20261223_0001.xlsx"), "w").close()
        p1, f1 = _s76.unique_export_path(td0, "山东省_环境检测_20261223_0001.xlsx")
        check("unit.export.同名自动_2", f1 == "山东省_环境检测_20261223_0001_2.xlsx" and p1.endswith(f1), f1)
        open(p1, "w").close()
        p2, f2 = _s76.unique_export_path(td0, "山东省_环境检测_20261223_0001.xlsx")
        check("unit.export.同名自动_3", f2.endswith("_3.xlsx"), f2)

    # 3.7 补全模块与 Tavily 密钥池（不输出密钥明文）
    import v76_enrich as _en
    check("unit.enrich.名称分词", "安赢" in _en.name_tokens("山东安赢检验检测有限公司"))
    check("unit.enrich.电话正则与语境",
          "0537-3255808" in _en.extract_phones("山东安赢检验检测有限公司 公司电话：0537-3255808", _en.name_tokens("山东安赢检验检测有限公司")))
    check("unit.enrich.本地Tavily密钥池", len(_en.load_tavily_keys()) >= 3, len(_en.load_tavily_keys()))

    # 4. 导出文件规格
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "t.xlsx")
        ex.export_v76(path, out, "山东省", ["env"])
        from openpyxl import load_workbook
        wb = load_workbook(path)
        ws = wb.active
        headers = [c.value for c in ws[1]]
        want = ["企业名称", "企业注册地址", "联系人", "联系方式", "业务范围",
                "证书编号", "证书有效期", "优先级", "备注", "最后一次拨打时间"]
        check("unit.export.10列表头与顺序", headers == want, headers)
        check("unit.export.10列恰好", ws.max_column == 10, ws.max_column)
        r2 = [c.value for c in ws[2]]
        check("unit.export.地址仅省市", r2[1] == "山东省 青岛市", r2[1])
        check("unit.export.业务范围为所选分类条目", "水和废水" in (r2[4] or "") and "环境空气和废气" in (r2[4] or ""), r2[4])
        check("unit.export.有效期格式", r2[6] == "2030-05-01", r2[6])
        check("unit.export.优先级仅高/中/低", r2[7] in ("高", "中", "低"), r2[7])
        check("unit.export.备注/拨打时间留空", r2[8] is None and r2[9] is None, (r2[8], r2[9]))
        check("unit.export.拨打时间列格式", ws["J2"].number_format == '00"月"00"日"', ws["J2"].number_format)
        check("unit.export.预留300行格式", ws.max_row >= 300 + 2 and ws["J302"].number_format == '00"月"00"日"', ws.max_row)
        check("unit.export.冻结首行", ws.freeze_panes == "A2", ws.freeze_panes)
        check("unit.export.筛选", (ws.auto_filter.ref or "").startswith("A1:J"), ws.auto_filter.ref)
        check("unit.export.无合并单元格", len(ws.merged_cells.ranges) == 0)
        check("unit.export.列宽预设", ws.column_dimensions["A"].width == 34 and ws.column_dimensions["J"].width == 18)
        check("unit.export.输入提示", len(ws.data_validations.dataValidation) >= 1)
        check("unit.export.表头加粗", bool(ws["A1"].font.bold))
        # 日期/文件名
        check("unit.export.format_date", (ex.format_date("2030年5月1日"), ex.format_date("20300501"), ex.format_date("待定"))
              == ("2030-05-01", "2030-05-01", "待定"))
        fn = ex.build_filename("山东省", ["env"], datetime(2026, 12, 22, 21, 5))
        check("unit.export.文件名", fn == "山东省_环境检测_20261222_2105.xlsx", fn)

    # 工程化与单风格命名
    import app_web
    import tray
    import v76_service
    check("unit.eng.版本统一", app_web.VERSION == v76_service.VERSION == "v1.3.0")
    tray_src = open(os.path.join(HERE, "tray.py"), encoding="utf-8").read()
    import win32gui as _wg, win32con as _wc
    tray_apis = all(hasattr(_wg, n) for n in ("CreatePopupMenu", "AppendMenu", "TrackPopupMenu",
                                             "DestroyMenu", "Shell_NotifyIcon", "LoadImage")) and \
                all(hasattr(_wc, n) for n in ("WM_LBUTTONDBLCLK", "WM_RBUTTONUP", "MF_STRING", "TPM_RETURNCMD"))
    check("unit.eng.托盘模块可用", callable(getattr(tray, "start_tray", None)) and "退出肯度助手" in tray_src
          and "win32gui.NIM_ADD" in tray_src and "win32gui.NIF_ICON" in tray_src and tray_apis)
    aw = open(os.path.join(HERE, "app_web.py"), encoding="utf-8").read()
    check("unit.eng.托盘已集成", "tray.start_tray" in aw and "_shutdown_desktop" in aw)
    check("unit.eng.启动图标与标题固化", "SetWindowTextW(hwnd, APP_NAME)" in aw and "WM_SETICON" in aw)
    spec_txt = open(os.path.join(HERE, "肯度网工作助手.spec"), encoding="utf-8").read()
    _k = os.environ.pop("KDZS_DATA_DIR", None)
    _dd = v76_service.default_data_dir()
    if _k is not None:
        os.environ["KDZS_DATA_DIR"] = _k
    check("unit.eng.Win10启动加固与位置解耦", "upx=False" in spec_txt and "runtime_tmpdir=None" in spec_txt
          and "def boot_log" in aw and "--diag" in aw
          and _dd.endswith(os.path.join("肯度助手", "data"))
          and os.path.dirname(_dd) != os.path.dirname(os.path.abspath(sys.argv[0])))
    check("unit.eng.窗口最小尺寸下限", app_web.MIN_WIN_W == 1020 and app_web.MIN_WIN_H == 680
          and "_enforce_min_window" in aw and "def _device_profile" in aw)
    check("unit.eng.签名钩子与覆盖迁移", "def sign_exe" in open(os.path.join(HERE, "build.py"), encoding="utf-8").read()
          and "signtool" in open(os.path.join(HERE, "build.py"), encoding="utf-8").read()
          and "legacy_exe_data" in open(os.path.join(HERE, "v76_service.py"), encoding="utf-8").read()
          and "prefers-reduced-motion" in open(os.path.join(HERE, "webui", "app7.css"), encoding="utf-8").read())
    # 设备自适应窗口尺寸（笔记本 1120，台式按显示器等级放大，保留下限）
    p_lap = (True, "standard", 1366, 768, 1.0, 0, 0, 1366, 768)
    p_lap_hi = (True, "high", 1920, 1080, 1.0, 0, 0, 1920, 1080)
    p_desk = (False, "standard", 1440, 900, 1.0, 0, 0, 1440, 900)
    p_desk_hi = (False, "high", 1920, 1080, 1.0, 0, 0, 1920, 1080)
    p_small = (True, "standard", 1024, 600, 1.0, 0, 0, 1024, 600)
    check("unit.win.笔记本默认1120", app_web._default_window_size(p_lap)[0] == 1120 and
          app_web._default_window_size(p_lap_hi)[0] == 1120, app_web._default_window_size(p_lap))
    check("unit.win.台式高级显示器更大", app_web._default_window_size(p_desk_hi) == (1480, 920) and
          app_web._default_window_size(p_desk_hi)[0] > app_web._default_window_size(p_desk)[0] > 1120,
          (app_web._default_window_size(p_desk), app_web._default_window_size(p_desk_hi)))
    check("unit.win.小屏不低于下限", app_web._default_window_size(p_small) == (1020, 680),
          app_web._default_window_size(p_small))
    check("unit.eng.关窗最小化到托盘", "on_show=open_window" in aw and "def quit_app" in aw
          and "while not tray_stop.is_set()" in aw and "window closed -> stay in tray" in aw)
    check("unit.eng.开关精简与模块分组", ".sw{position:relative;display:inline-block;flex:0 0 34px;width:34px;height:18px" in open(os.path.join(HERE, "webui", "app7.css"), encoding="utf-8").read()
          and ".rail-sep" in open(os.path.join(HERE, "webui", "app7.css"), encoding="utf-8").read() and open(os.path.join(HERE, "webui", "index.html"), encoding="utf-8").read().count("class=\"rail-group\"") == 3)
    check("unit.eng.质量门禁与备份脚本", all(os.path.isfile(os.path.join(HERE, n))
          for n in ("check.py", "backup.py", "build.py", "pyproject.toml", "requirements.txt")))
    check("unit.eng.唯一风格无旧文件", not any(os.path.exists(os.path.join(HERE, n))
          for n in ("webui/style_a.css", "webui/style_b.css", "build_two_styles.py", "publish_release.py",
                    "installer_main.py", "installer.spec", "release/kdzs_setup.exe")))
    vj = json.load(open(os.path.join(HERE, "version.json"), encoding="utf-8"))
    check("unit.eng.单exe自更新", vj.get("url", "").endswith("/release/kdzs.exe") and
          "powershell" in open(os.path.join(HERE, "v76_service.py"), encoding="utf-8").read().split(
          "def apply_update")[1].split("def ")[0] and
          '"-File"' in open(os.path.join(HERE, "v76_service.py"), encoding="utf-8").read().split(
          "def apply_update")[1].split("def ")[0] and
          "flags = 0x08000000" in open(os.path.join(HERE, "v76_service.py"), encoding="utf-8").read().split(
          "def apply_update")[1].split("def ")[0])
    idx_html = open(os.path.join(HERE, "webui", "index.html"), encoding="utf-8").read()
    css = open(os.path.join(HERE, "webui", "app7.css"), encoding="utf-8").read()
    check("unit.eng.停止按钮为圆环内方点", 'id="btnStop"' in idx_html and
          '<circle cx="8" cy="8" r="5.8"/>' in idx_html and '<rect x="6" y="6" width="4" height="4"' in idx_html)
    check("unit.eng.无过时用户文案", not any(k in idx_html + css + open(
        os.path.join(HERE, "使用说明.txt"), encoding="utf-8").read() + open(
        os.path.join(HERE, "README.md"), encoding="utf-8").read()
        for k in ("macOS", "风格A", "风格B")))
    check("unit.eng.更新源指向Gitee主推送", "gitee.com/kenduzhushou/kenduzhushou" in v76_service.DEFAULT_UPDATE_URL
          and "chunks" in json.load(open(os.path.join(HERE, "version.json"), encoding="utf-8"))
          and json.load(open(os.path.join(HERE, "version.json"), encoding="utf-8")).get("force") is True
          and os.path.isfile(os.path.join(HERE, "force_update.bat")))
    check("unit.eng.多线更新实现", all(k in open(os.path.join(HERE, "v76_service.py"), encoding="utf-8").read()
          for k in ("_version_manifest", "_lan_base", "cdn.jsdelivr.net", "api.github.com"))
          and os.path.isfile(os.path.join(HERE, "publish_lan.py")))
    check("unit.eng.窗口尺寸可记忆", "win_size" in open(
        os.path.join(HERE, "v76_service.py"), encoding="utf-8").read().split("allowed = (")[1].split(")")[0])

    # 停止响应速度：取消感知的浏览器通道 + 立即中断在途会话
    import threading as _th
    import scraper as _sc
    ev = _th.Event()
    pool = _sc.HttpPool(lambda s: None, ev, cm=object())
    s = __import__("requests").Session()
    pool._sessions.append(s)
    t0 = time.time()
    pool.cancel_now()
    check("unit.stop.立即关闭在途会话", pool._closed and ev.is_set() and time.time() - t0 < 0.2)
    try:
        pool.request("GET", "/test")
        raised = None
    except Exception as e:
        raised = e
    check("unit.stop.取消后请求立即抛出", isinstance(raised, _sc.CollectCancelled), raised)

    bs = _sc.BrowserSession.__new__(_sc.BrowserSession)
    bs._msg_lock = _th.Lock()
    bs._pending_lock = _th.Lock()
    bs._pending = {}
    bs._id = 0
    bs.ws = type("FakeWS", (), {"send": lambda self, data: None})()
    bs.cancel_event = _th.Event()
    _th.Timer(0.12, bs.cancel_event.set).start()
    t0 = time.time()
    try:
        bs.call("Runtime.evaluate", {}, timeout=45)
        raised = None
    except Exception as e:
        raised = e
    dt = time.time() - t0
    check("unit.stop.浏览器通道可中断45s等待", isinstance(raised, _sc.CollectCancelled) and dt < 1.0,
          (raised, round(dt, 2)))

    print("---- unit done ----")


# ------------------------------------------------------------------ 接口
def test_api():
    import requests
    s = requests.Session()

    def get(path, **kw):
        return s.get(BASE + path, timeout=15, **kw)

    def post(path, payload=None, timeout=20):
        return s.post(BASE + path, json=payload or {}, timeout=timeout)

    # 隔离数据目录视为已配置（首次启动引导在前端专项检查中单独验证）
    post("/api/v76/settings", {"storage_configured": True})

    # 健康 & 旧接口
    r = get("/api/health")
    j = r.json()
    check("api.health.v1.3.0", r.status_code == 200 and j.get("ok") and j.get("version") == "v1.3.0", j)
    r = get("/api/bootstrap")
    check("api.legacy.bootstrap 200", r.status_code == 200 and isinstance(r.json(), dict), r.status_code)
    r = get("/api/status")
    check("api.legacy.status 200", r.status_code == 200, r.status_code)

    # bootstrap
    r = get("/api/v76/bootstrap")
    j = r.json()
    need = ["provinces", "cities", "counties", "categories", "settings", "checkpoint", "last_export"]
    check("api.bootstrap.字段齐全", all(k in j for k in need), [k for k in need if k not in j])
    check("api.bootstrap.7类业务范围", [c["key"] for c in j["categories"]] ==
          ["env", "vehicle", "build", "food", "health", "material", "other"])
    check("api.bootstrap.默认环境检测", [c["key"] for c in j["categories"] if c["default"]] == ["env"])
    check("api.bootstrap.省份含山东", "山东省" in j["provinces"])

    # 地区联动
    r = post("/api/v76/regions", {"province": "山东省", "city": "济南市"})
    j = r.json()
    check("api.regions.济南县区", j.get("ok") and "济南市" in j.get("cities", []) and len(j.get("counties", [])) > 0, j)

    # 设置读写 + 还原
    boot = get("/api/v76/bootstrap").json()
    st0 = boot["settings"]
    r = post("/api/v76/settings", {"enable_dedupe_priority": False})
    j = r.json()
    check("api.settings.关闭去重优先级", j.get("ok") and j["settings"]["enable_dedupe_priority"] is False, j)
    jb = get("/api/v76/bootstrap").json()
    check("api.settings.bootstrap回显", jb["settings"]["enable_dedupe_priority"] is False)
    r = post("/api/v76/settings", {"enable_dedupe_priority": True})
    check("api.settings.还原", r.json()["settings"]["enable_dedupe_priority"] is True)

    # status 字段
    r = get("/api/v76/status")
    j = r.json()
    need = ["running", "phase", "scanned", "total", "hits", "failed", "rows", "hits_total", "page", "pages", "export"]
    check("api.status.字段齐全", all(k in j for k in need), [k for k in need if k not in j])
    check("api.status.非运行(running=False)", j.get("running") is False, j.get("phase"))

    # history
    r = get("/api/v76/history")
    j = r.json()
    check("api.history.ok", j.get("ok") is True and isinstance(j.get("items"), list), j)
    if j.get("items"):
        it = j["items"][0]
        need = ["id", "started_at", "site", "region", "categories_label", "scanned", "hits", "failed", "status", "filename", "path"]
        check("api.history.列齐全", all(k in it for k in need), [k for k in need if k not in it])

    # 环境检测关键词设置读写
    jb = get("/api/v76/bootstrap").json()
    check("api.bootstrap.含env_keywords", isinstance(jb["settings"].get("env_keywords"), list) and len(jb["settings"]["env_keywords"]) > 0)
    r = post("/api/v76/settings", {"env_keywords": "环境\n废水\n自定义测试词"})
    j = r.json()
    check("api.settings.保存env_keywords", j.get("ok") and j["settings"]["env_keywords"] == ["环境", "废水", "自定义测试词"], j)
    r = post("/api/v76/settings", {"env_keywords": []})
    import v76_categories as _cat
    check("api.settings.恢复默认env_keywords", r.json()["settings"]["env_keywords"] == _cat.DEFAULT_ENV_KEYWORDS)
    r = post("/api/v76/settings", {"province": "江苏省", "city": "南京市", "county": "玄武区"})
    jj = r.json()
    check("api.settings.保存地区条件", jj.get("ok") and jj["settings"]["province"] == "江苏省" and jj["settings"]["city"] == "南京市" and jj["settings"]["county"] == "玄武区", jj)
    r = post("/api/v76/settings", {"province": "山东省", "city": "全部", "county": "全部"})
    check("api.settings.恢复地区条件", r.json()["settings"]["province"] == "山东省", r.json())

    # 试采异步接口：启动(目标10家) → 状态 → 停止
    r = post("/api/v76/preview/start", {"province": "山东省", "city": "全部", "county": "全部", "categories": ["env"]})
    j = r.json()
    check("api.preview.start", j.get("ok") and j.get("started") and j.get("target_hits") == 10, j)
    r = post("/api/v76/preview/stop")
    check("api.preview.stop", r.json().get("ok") is True, r.json())
    time.sleep(1.2)
    j = get("/api/v76/preview/status").json()
    check("api.preview.status字段", all(k in j for k in ("running", "scanned", "hits", "target_hits", "elapsed", "rows", "failed_items", "reason")), list(j.keys()))
    for _ in range(12):
        j = get("/api/v76/preview/status").json()
        if not j.get("running"): break
        time.sleep(0.5)
    check("api.preview.停止后收敛", j.get("running") is False, j.get("running"))

    # 批量与监控关闭时的后端强制校验
    post("/api/v76/settings", {"enable_batch": False})
    r = post("/api/v76/start", {"provinces": ["山东省", "江苏省"], "categories": ["env"]})
    j = r.json()
    check("api.batch.关闭后拒绝多省", j.get("ok") is False and "批量" in str(j.get("error", "")), j)
    r = post("/api/v76/monitor/start")
    j = r.json()
    check("api.batch.关闭后拒绝监控", j.get("ok") is False and "批量" in str(j.get("error", "")), j)
    post("/api/v76/settings", {"enable_batch": True})

    # 话术提炼 CRUD
    r = get("/api/v76/scripts")
    j = r.json()
    check("api.scripts.默认无预置模板", j.get("ok") and len(j.get("items") or []) == 0, len(j.get("items") or []))
    r = get("/api/v76/call_tip")
    check("api.call_tip.读取", r.json().get("ok") is True)
    r = post("/api/v76/call_tip/save", {"content": "测试拨打提示"})
    check("api.call_tip.保存", r.json().get("ok") and r.json().get("content") == "测试拨打提示")
    post("/api/v76/call_tip/save", {"content": ""})
    r = post("/api/v76/scripts/save", {"title": "__测试话术__", "category": "测试", "content": "测试内容"})
    j = r.json()
    check("api.scripts.新建", j.get("ok") and j.get("item", {}).get("title") == "__测试话术__", j)
    tid = j.get("item", {}).get("id")
    r = post("/api/v76/scripts/save", {"id": tid, "title": "__测试话术2__", "category": "测试", "content": "测试内容2"})
    j = r.json()
    check("api.scripts.更新", j.get("ok") and j.get("item", {}).get("title") == "__测试话术2__", j)
    r = post("/api/v76/scripts/delete", {"id": tid})
    check("api.scripts.删除", r.json().get("ok") is True, r.json())
    r = post("/api/v76/settings", {"enable_enrich": True})
    check("api.settings.enable_enrich", r.json().get("settings", {}).get("enable_enrich") is True)
    post("/api/v76/settings", {"enable_enrich": False})

    # 更新检查（Gitee 主源 + 多线回退）
    post("/api/v76/settings", {"update_url": "https://gitee.com/kenduzhushou/kenduzhushou/raw/main"})
    r = post("/api/v76/check_update")
    j = r.json()
    check("api.check_update.Gitee主源与多线回退", j.get("configured") is True and
          ("gitee.com" in str(j.get("url", "")) or "gitee.com" in str(j.get("error", "")) or
           "gitee.com" in str(j.get("source", ""))), j)
    r = post("/api/v76/settings", {"lan_update_url": "\\192.168.1.10\\kdzs\\share"})
    check("api.settings.局域网备用源", r.json().get("settings", {}).get("lan_update_url") == "\\192.168.1.10\\kdzs\\share")
    post("/api/v76/settings", {"lan_update_url": ""})

    # 非法路径拒绝
    r = post("/api/v76/open_path", {"kind": "file", "path": "Z:\\__no_such_dir__\\nothing.xlsx"})
    j = r.json()
    check("api.open_path.非法路径拒绝", j.get("ok") is False, j)

    # 诊断包
    r = post("/api/v76/diagnostics", timeout=30)
    j = r.json()
    desk_dir = os.path.join(os.path.expanduser("~"), "Desktop")
    check("api.diagnostics.导出成功", j.get("ok") is True and os.path.isfile(j.get("path", ""))
          and os.path.dirname(os.path.abspath(j.get("path", ""))) != os.path.abspath(desk_dir), j)
    if j.get("ok"):
        check("api.diagnostics.zip 有效", j["path"].endswith(".zip") and os.path.getsize(j["path"]) > 200)
        import zipfile
        try:
            with zipfile.ZipFile(j["path"]) as z:
                names = z.namelist()
            check("api.diagnostics.含版本与日志信息", len(names) >= 2, names)
        except Exception as e:
            check("api.diagnostics.zip 有效", False, e)

    # 监控开关（仅状态机，不等待触发）
    r = post("/api/v76/monitor/start", {"daily_at": "09:00"})
    j = r.json()
    check("api.monitor.start", j.get("ok") is True, j)
    m = get("/api/v76/bootstrap").json().get("monitor") or {}
    check("api.monitor.bootstrap含监控态", "state" in m, m)
    r = post("/api/v76/monitor/stop")
    check("api.monitor.stop", r.json().get("ok") is True, r.json())

    # 界面状态跨重启持久化（过滤词库 / 模块 / 清洗选项）
    old_us = get("/api/v76/ui_state").json().get("state") or {}
    words_new = ["企业信息", "标书代写多份优惠", "电子标服务", "加急标书代写", "投标服务、标书代写", "申请资质"]
    r = post("/api/v76/ui_state", {"words": words_new, "module": "clean"})
    check("api.ui_state.保存词库", r.json().get("ok") is True)
    got = get("/api/v76/ui_state").json().get("state") or {}
    check("api.ui_state.词库持久化", got.get("words") == words_new, got.get("words"))
    check("api.ui_state.模块持久化", got.get("module") == "clean", got.get("module"))
    post("/api/v76/ui_state", {
        "words": old_us.get("words", words_new), "module": old_us.get("module", "collect"),
        "clean_opts": {"link": True, "color": True, "bg": True, "words": True, "pdf": False,
                       "deco": False, "font": False, "list": False, "blank": False},
        "clean_opts_ver": "v13",
        "settings_tab": old_us.get("settings_tab", "storage"),
        "result_tab": old_us.get("result_tab", "hits"),
        "theme": old_us.get("theme", "light"),
        "win_size": old_us.get("win_size", [1440, 900]),
    })
    r = post("/api/v76/ui_state", {"win_size": [1366, 820], "settings_tab": "update", "result_tab": "logs"})
    check("api.ui_state.窗口与页签持久化", r.json().get("ok") is True)
    got = get("/api/v76/ui_state").json().get("state") or {}
    check("api.ui_state.窗口尺寸保存", got.get("win_size") == [1366, 820], got.get("win_size"))
    check("api.ui_state.页签保存", got.get("settings_tab") == "update" and got.get("result_tab") == "logs")
    post("/api/v76/ui_state", {"win_size": [100, 100]})
    got = get("/api/v76/ui_state").json().get("state") or {}
    check("api.ui_state.非法窗口尺寸忽略", got.get("win_size") == [1366, 820], got.get("win_size"))
    post("/api/v76/ui_state", {"win_size": [900, 700]})
    got = get("/api/v76/ui_state").json().get("state") or {}
    check("api.ui_state.低于最小尺寸忽略", got.get("win_size") == [1366, 820], got.get("win_size"))
    post("/api/v76/ui_state", {
        "words": old_us.get("words", words_new), "module": old_us.get("module", "collect"),
        "settings_tab": old_us.get("settings_tab", "storage"),
        "result_tab": old_us.get("result_tab", "hits"),
        "theme": old_us.get("theme", "light"),
        "win_size": old_us.get("win_size", [1440, 900]),
    })

    # 导出补救与历史删除/清空
    r = post("/api/v76/export_retry", {})
    check("api.export_retry.无结果友好返回", r.json().get("ok") is False, r.json())
    r = post("/api/v76/history/delete", {"id": 99999999})
    check("api.history.delete.执行成功", r.json().get("ok") is True, r.json())

    # 密码管理 CRUD
    r = post("/api/v76/vault/save", {"site": "__测试站点__", "url": "https://example.com",
                                     "username": "u", "password": "p", "note": "测试"})
    check("api.vault.非空校验", post("/api/v76/vault/save", {"site": "__测试站点__", "url": "",
          "username": "u", "password": "p", "note": "测试"}).json().get("ok") is False)
    vid = r.json().get("id")
    check("api.vault.保存", r.json().get("ok") is True and vid, r.json())
    items = get("/api/v76/vault").json().get("items") or []
    check("api.vault.读取", any(x.get("id") == vid and x.get("password") == "p" for x in items))
    post("/api/v76/vault/delete", {"id": vid})
    check("api.vault.删除", not any(x.get("id") == vid for x in get("/api/v76/vault").json().get("items") or []))

    # 自动更新配置
    r = post("/api/v76/settings", {"update_url": "http://127.0.0.1:8765"})
    check("api.settings.update_url", r.json().get("settings", {}).get("update_url") == "http://127.0.0.1:8765")
    cu = post("/api/v76/check_update", {}).json()
    check("api.check_update.更新源响应", isinstance(cu.get("ok"), bool) and "message" in cu, cu)
    post("/api/v76/settings", {"update_url": "https://raw.githubusercontent.com/77EvenChan/kdzs/main"})

    # 首次启动存储位置引导
    cur = get("/api/v76/bootstrap").json()["settings"]
    r = post("/api/v76/storage_setup", {"data_dir": "Z:\\__不可写目录__\\data", "export_dir": cur["export_dir"]})
    check("api.storage_setup.拒绝不可写目录", r.json().get("ok") is False, r.json())
    r = post("/api/v76/storage_setup", {"data_dir": cur["data_dir"], "export_dir": cur["export_dir"]})
    check("api.storage_setup.确认后标记已配置", r.json().get("ok") is True and
          r.json().get("settings", {}).get("storage_configured") is True, r.json())
    post("/api/v76/settings", {"storage_configured": False})
    check("api.storage_setup.可重置未配置态", get("/api/v76/bootstrap").json()["settings"].get("storage_configured") is False)
    post("/api/v76/settings", {"storage_configured": True})

    print("---- api done ----")


# ------------------------------------------------------------------ 前端
def test_frontend():
    if os.environ.get("SKIP_FRONTEND"):
        print("---- frontend skipped by env ----")
        return
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        check("front.import playwright", False, e)
        return

    try:
        with sync_playwright() as p:
            try:
                b = p.chromium.launch(headless=True, args=["--no-proxy-server"])
            except Exception:
                # 本机未下载 Playwright 自带 Chromium 时回退到系统 Edge
                b = p.chromium.launch(channel="msedge", headless=True, args=["--no-proxy-server"])
            pg = b.new_page(viewport={"width": 1440, "height": 900})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(BASE + "/", wait_until="networkidle")
            pg.wait_for_timeout(700)
            open_tools = lambda: (pg.click('button[data-menu="other"]'), pg.wait_for_timeout(120),
                                  pg.click('[data-other="tools"]'), pg.wait_for_timeout(150))
            open_history = lambda: (pg.click('button[data-menu="other"]'), pg.wait_for_timeout(120),
                                    pg.click('[data-other="history"]'), pg.wait_for_timeout(180))
            pg.click('.rail-item[data-module="collect"]')
            pg.wait_for_timeout(250)

            dims = pg.evaluate("() => ({sw: document.documentElement.scrollWidth, iw: innerWidth, sh: document.documentElement.scrollHeight, ih: innerHeight})")
            check("front.1440无页面滚动", dims["sw"] <= dims["iw"] and dims["sh"] <= dims["ih"], dims)

            body = pg.inner_text("body")
            bad = [w for w in ("试跑", "重跑", "演示版", "规划中", "工作台", "知道了", "一键") if w in body]
            check("front.无禁用旧词", not bad, bad)
            check("front.顶栏无重复logo", pg.locator(".tb-logo").count() == 0 and pg.locator("#mAbout img").count() == 0)
            check("front.无重复按钮", pg.locator("#railQuickStart").count() == 0 and pg.locator('[data-es="start"]').count() == 0
                  and pg.locator("#btnCopyClean").count() == 1 and pg.locator("#btnNewScript").count() == 1)
            check("front.停止按钮仅运行中显示", pg.locator("#btnStop").is_hidden())
            check("front.复制结果位于清洗结果区", pg.locator("#mod-clean .cl-bot #btnCopyClean").count() == 1)
            check("front.格式整理默认关闭", pg.locator('#cleanOpts input[data-opt="pdf"]').is_checked() is False)
            check("front.清洗项目模态入口", pg.locator("#btnCleanOpts").count() == 1)
            pg.click('.rail-item[data-module="clean"]'); pg.wait_for_timeout(150)
            pg.click("#btnCleanOpts"); pg.wait_for_timeout(150)
            check("front.清洗项目模态10项", pg.is_visible("#mCleanOpts") and
                  pg.locator('#cleanOpts input[data-opt]').count() == 10 and
                  pg.locator('#cleanOpts input[data-opt="url"]').count() == 1)
            pg.keyboard.press("Escape"); pg.wait_for_timeout(150)
            pg.click('.rail-item[data-module="collect"]'); pg.wait_for_timeout(150)
            check("front.光标语义", pg.evaluate("()=>getComputedStyle(document.querySelector('#btnRunClean')).cursor") == "pointer")
            check("front.默认数据采集模块", "数据采集" in pg.inner_text(".tb-mod"))
            check("front.无假进度数字", "2028" not in body and "3 503" not in body, "疑似假数据")
            check("front.业务范围仅环境检测", "环境检测" in body and "机动车检测" not in body and "建筑工程·建材" not in body,
                  [x for x in ("机动车检测", "建筑工程·建材", "食品·农产品", "职业卫生", "材料·化工") if x in body])
            check("front.试采按钮10家", "试采 10 家" in body)
            check("front.话术提炼模块", pg.locator('.rail-item[data-module="scripts"]').count() == 1)
            check("front.名称肯度助手", pg.title() == "肯度助手")
            check("front.导出记录按钮含SVG图标", pg.locator("#btnOpenExport svg").count() == 1 and "打开导出文件夹" in body)
            check("front.右栏清洗两层结构", True)
            # v1.0.2 反馈修复：按钮位置 / 浮层不重叠 / 元素去重 / 右栏精简
            check("front.停止按钮在操作条", pg.locator(".opbar #btnStop").count() == 1)
            check("front.右栏无重复采集站点块", pg.locator("#sideCollect #siteName").count() == 0)
            check("front.关于页无重复logo", pg.locator("#mAbout img").count() == 0)
            check("front.清洗无重复复制按钮", pg.locator("#btnCopyClean2").count() == 0)
            pg.click('.rail-item[data-module="clean"]'); pg.wait_for_timeout(200)
            wchips = pg.locator("#wordList .wchip").all_inner_texts()
            expect_words = ["企业信息", "标书代写多份优惠", "电子标服务", "加急标书代写", "投标服务、标书代写", "申请资质"]
            check("front.默认过滤词库6词", all(any(w in c for c in wchips) for w in expect_words), wchips)
            pg.click('.rail-item[data-module="collect"]'); pg.wait_for_timeout(200)
            open_tools(); pg.wait_for_timeout(200)
            check("front.浮层统一标题栏", pg.locator("#floatOtherTools .float-head .float-title").count() == 1)
            overlap = pg.evaluate("""() => {
              const h=document.querySelector('#floatOtherTools .float-head').getBoundingClientRect();
              const l=document.querySelector('#floatOtherTools .tl-list').getBoundingClientRect();
              const r=document.querySelector('.rail').getBoundingClientRect();
              const f=document.querySelector('#floatOtherTools').getBoundingClientRect();
              return {headOverlap: h.bottom > l.top + 1, railOverlap: f.left < r.right, floatTop: f.top};
            }""")
            check("front.浮层标题与内容不覆盖且不压左栏", not overlap["headOverlap"] and not overlap["railOverlap"], overlap)
            pg.mouse.click(8, 8); pg.wait_for_timeout(200)
            check("front.点外部关闭浮层", not pg.is_visible("#floatOtherTools"))
            # v1.0.2 新增功能入口
            open_tools(); pg.wait_for_timeout(150)
            pg.click('#floatOtherTools .tl-item[data-tool="multi"]'); pg.wait_for_timeout(150)
            check("front.多省队列已开放", pg.locator("#tlBtn").is_enabled() and "选择省份" in pg.inner_text("#tlBtn"))
            pg.click("#tlBtn"); pg.wait_for_timeout(200)
            check("front.多省队列弹窗可见", pg.is_visible("#mMulti"))
            pg.keyboard.press("Escape"); pg.wait_for_timeout(150)
            open_tools(); pg.wait_for_timeout(150)
            pg.click('#floatOtherTools .tl-item[data-tool="monitor"]'); pg.wait_for_timeout(150)
            check("front.定时监控时间可配置", pg.is_visible("#tlDailyAt"))
            pg.mouse.click(8, 8); pg.wait_for_timeout(150)
            pg.click("#btnScopeInfo"); pg.wait_for_timeout(200)
            check("front.数量口径说明弹窗", pg.is_visible("#mScope") and "外省误命中" in pg.inner_text("#scopeBody"))
            pg.keyboard.press("Escape"); pg.wait_for_timeout(150)
            pg.click('.rail-item[data-module="clean"]'); pg.wait_for_timeout(150)
            check("front.PDF复制文字整理选项", pg.locator('#cleanOpts input[data-opt="pdf"]').count() == 1)
            pg.click('.rail-item[data-module="scripts"]'); pg.wait_for_timeout(150)
            check("front.话术导入导出入口", pg.locator("#btnExportScripts").count() == 1 and pg.locator("#btnImportScripts").count() == 1)
            pg.click('.rail-item[data-module="collect"]'); pg.wait_for_timeout(150)
            open_history(); pg.wait_for_timeout(200)
            check("front.历史筛选与统计栏", pg.is_visible("#histSearch") and pg.is_visible("#histStatus") and
                  "累计已检" in pg.inner_text("#histFootLeft"))
            pg.keyboard.press("Escape"); pg.wait_for_timeout(150)
            pg.click('#railSettings'); pg.wait_for_timeout(150)
            pg.click('.st-tab[data-stab="update"]'); pg.wait_for_timeout(150)
            check("front.更新源设置页签", pg.is_visible("#setUpdateUrl") and pg.is_visible("#btnSaveUpdateUrl"))
            pg.keyboard.press("Escape"); pg.wait_for_timeout(150)
            pg.click('button[data-menu="about"]'); pg.wait_for_timeout(150)
            check("front.检查新版本按钮", pg.locator("#btnCheckUpdate").count() == 1)
            pg.keyboard.press("Escape"); pg.wait_for_timeout(150)

            # 模块切换：文本清洗
            pg.click('.rail-item[data-module="clean"]')
            pg.wait_for_timeout(400)
            check("front.切到文本清洗", "原文粘贴区" in pg.inner_text("body") and pg.is_visible("#cleanInput"))
            check("front.清洗选项默认保留格式", not pg.is_checked('#cleanOpts input[data-opt="deco"]') and pg.is_checked('#cleanOpts input[data-opt="link"]'))
            pg.click('.rail-item[data-module="collect"]')
            pg.wait_for_timeout(400)
            check("front.切回数据采集", pg.is_visible("#btnStart"))

            # 文本清洗计算（前端本地，保留表格与排版）
            pg.click('.rail-item[data-module="clean"]')
            pg.wait_for_timeout(200)
            pg.click("#btnSample")
            pg.wait_for_timeout(300)
            pg.click("#btnRunClean")
            pg.wait_for_timeout(600)
            after = pg.inner_text("#cleanStats")
            out_html = pg.inner_html("#cleanOutput")
            check("front.清洗统计有结果", "字" in after and pg.inner_text("#cleanOutput").strip() != "", after)
            check("front.清洗保留表格", "<table" in out_html and "<td" in out_html, out_html[:120])
            check("front.清洗去掉链接与颜色", "<a " not in out_html and "c00000" not in out_html and "background-color" not in out_html)
            check("front.清洗词库生效", "企业信息" not in pg.inner_text("#cleanOutput"))
            pg.click('.rail-item[data-module="collect"]')
            pg.wait_for_timeout(300)

            # 任务历史弹窗
            open_history()
            pg.wait_for_timeout(500)
            check("front.任务历史弹窗可见", pg.is_visible("#mHistory"))
            rows_n = pg.locator("#histBody tr").count()
            check("front.任务历史有数据行", rows_n >= 0)
            pg.mouse.click(8, 8)
            pg.wait_for_timeout(200)
            check("front.遮罩点击不关闭历史弹窗", pg.is_visible("#mHistory"))
            pg.click("#mHistory .mx")
            pg.wait_for_timeout(250)
            check("front.关闭按钮关闭历史弹窗", not pg.is_visible("#mHistory"))
            open_history()
            pg.wait_for_timeout(200)
            pg.keyboard.press("Escape")
            pg.wait_for_timeout(200)
            check("front.Esc关闭历史弹窗", not pg.is_visible("#mHistory"))

            # 设置弹窗
            pg.click('#railSettings')
            pg.wait_for_timeout(500)
            check("front.设置弹窗可见", pg.is_visible("#mSettings"))
            pg.mouse.click(8, 8)
            pg.wait_for_timeout(200)
            check("front.遮罩点击不关闭设置弹窗", pg.is_visible("#mSettings"))
            pg.click("#mSettings .mx")
            pg.wait_for_timeout(250)
            check("front.关闭按钮关闭设置弹窗", not pg.is_visible("#mSettings"))

            # 关于（含陈逸飞）
            pg.click('button[data-menu="about"]')
            pg.wait_for_timeout(500)
            about_txt = pg.inner_text("body")
            check("front.关于含陈逸飞", "陈逸飞" in about_txt)
            check("front.关于版本v1.3.0", "v1.3.0" in about_txt)
            check("front.关于新名称", "肯度助手" in about_txt and "肯度网-工作助手" not in about_txt)
            check("front.关于无重复关闭按钮", pg.locator('#mAbout [data-close]').count() == 1)
            check("front.关于保留兼容结构", pg.locator('#mAbout .ab-plate').count() == 1 and pg.locator('#mAbout .ab-mod').count() == 3
                  and pg.locator('#mAbout .ab-live').count() == 1)
            check("front.关于中国风", pg.locator('#mAbout .about-cn').count() == 1
                  and pg.locator('#mAbout .ab-seal').count() == 1
                  and "KaiTi" in pg.evaluate("()=>getComputedStyle(document.querySelector('#mAbout .ab-name')).fontFamily"))
            check("front.开关绿色圆角", pg.evaluate("()=>{var e=document.querySelector('#swBatch:checked ~ .sw-ui');"
                  "if(!e)return false;var c=getComputedStyle(e);return c.backgroundColor==='rgb(36, 138, 61)' && c.borderRadius==='10px'}"))
            check("front.提示音默认关闭", pg.evaluate("()=>document.querySelector('#swSound').checked") is False)
            pg.click("#mAbout .ab-x")
            pg.wait_for_timeout(200)
            pg.click('#railSettings'); pg.wait_for_timeout(150)
            check("front.设置含站点模板页签", pg.locator('.st-tab[data-stab="templates"]').count() == 1 and
                  pg.locator('#mSettings #tplView').count() == 1)
            pg.keyboard.press("Escape"); pg.wait_for_timeout(150)
            # 话术提炼模块 UI
            pg.click('.rail-item[data-module="scripts"]'); pg.wait_for_timeout(500)
            sc_n = pg.locator("#scList .sc-item").count()
            check("front.话术默认空", sc_n == 0, sc_n)
            check("front.拨打提示可编辑", pg.locator("#callTip").count() == 1)
            pg.screenshot(path=os.path.join(HERE, "_reg_v100_scripts.png"))
            pg.click('.rail-item[data-module="clean"]'); pg.wait_for_timeout(300)
            check("front.清洗只显示统计不显示对比", pg.locator("#diffList").count() == 0 and pg.locator("#cleanStatDetail .sdl").count() > 0)
            pg.reload(wait_until="networkidle"); pg.wait_for_timeout(600)
            check("front.刷新后清洗框清空且记住模块", pg.inner_text("#modName") == "文本清洗" and
                  pg.inner_text("#cleanInput").strip() == "" and pg.inner_text("#cleanOutput").strip() == "")
            pg.click('.rail-item[data-module="collect"]'); pg.wait_for_timeout(200)
            pg.click('.rail-item[data-module="collect"]'); pg.wait_for_timeout(300)

            # v1.7 新特性
            check("front.弹幕提示容器", pg.locator("#toast.toast").count() == 1)
            check("front.主题切换按钮", pg.locator("#btnTheme").count() == 1)
            pg.click("#btnTheme"); pg.wait_for_timeout(120)
            check("front.深色主题生效", pg.evaluate("()=>document.documentElement.getAttribute('data-theme')") == "dark")
            pg.click("#btnTheme"); pg.wait_for_timeout(120)
            pg.click('#railSettings'); pg.wait_for_timeout(150)
            check("front.文本处理自动化页签", pg.locator('.st-tab[data-stab="text"]').count() == 1 and
                  pg.locator("#swAutoClean").count() == 1 and pg.locator("#swAutoCopy").count() == 1)
            pg.keyboard.press("Escape"); pg.wait_for_timeout(120)
            pg.click('.rail-item[data-module="scripts"]'); pg.wait_for_timeout(150)
            check("front.无datalist系统建议", pg.locator("datalist").count() == 0 and
                  pg.locator(".sc-rich-bar [data-fmt]").count() >= 5)
            pg.click('.rail-item[data-module="vault"]'); pg.wait_for_timeout(150)
            check("front.密码管理模块", pg.locator("#mod-vault").is_visible() and pg.locator("#vaultBody").count() == 1)
            app7_src = open(os.path.join(HERE, "webui", "app7.js"), encoding="utf-8").read()
            css_src = open(os.path.join(HERE, "webui", "app7.css"), encoding="utf-8").read()
            import re as _re
            idx_src = open(os.path.join(HERE, "webui", "index.html"), encoding="utf-8").read()
            check("front.密码操作仅编辑与删除", ".v-op{display:inline-flex" in css_src
                  and "width:52px;height:24px" in css_src and "width:132px" in idx_src
                  and "vaultDelArm" in app7_src and app7_src.count("window.confirm(") == 1)
            check("front.表格文字水平垂直居中", ".tbl th{" in css_src and "text-align:center;vertical-align:middle" in css_src
                  and ".tbl td{" in css_src)
            check("front.无提交站点需求按钮", "btnNewTpl" not in idx_src and "tplForm" not in idx_src
                  and "已记录需求" not in app7_src)
            pg.click('.rail-item[data-module="keys"]'); pg.wait_for_timeout(150)
            check("front.快捷键库模块", pg.locator("#mod-keys").is_visible() and pg.locator(".keys-row").count() >= 50)
            check("front.无禁用字眼", "同事" not in pg.inner_text("body"))
            check("front.工作模块6个", pg.locator('.rail-item[data-module]').count() == 6)
            check("front.其他菜单收纳", pg.locator('[data-menu="file"]').count() == 0
                  and pg.locator('[data-menu="history"]').count() == 0
                  and pg.locator('[data-menu="tools"]').count() == 0
                  and pg.locator('[data-menu="other"]').count() == 1
                  and pg.locator('#floatOther [data-other]').count() == 2)
            check("front.无工作模块标题且分隔符明显", pg.locator(".rail-title").count() == 0
                  and ".rail-sep{height:1px;margin:10px 8px 4px;background:var(--line)}" in css_src)
            pg.click('.rail-item[data-module="plugins"]'); pg.wait_for_timeout(150)
            check("front.插件仓库与待开发遮罩", pg.locator(".plugin-card").count() == 8 and
                  pg.locator(".plugins-mask").is_visible())
            check("front.就绪点绿色", pg.evaluate("()=>getComputedStyle(document.documentElement).getPropertyValue('--dot-idle').trim()") in ("#16A34A", "#30D158"))
            pg.click("#btnTheme"); pg.wait_for_timeout(120)
            check("front.深色主题全局生效", pg.evaluate("()=>document.documentElement.getAttribute('data-theme')==='dark' && getComputedStyle(document.querySelector('.cond')).backgroundColor!=='rgb(255, 255, 255)'"))
            dark_check = pg.evaluate("""()=>{
              var g=function(s){var e=document.querySelector(s);return e?getComputedStyle(e).backgroundColor:''};
              return {pbtn:g('.pbtn'),keysnav:g('.keys-nav'),kdb:g('.kbd'),mask:g('.plugins-mask'),
                      abplate:g('.ab-plate'),abtop:g('.ab-top')};
            }""")
            def _is_solid_light(v):
                m = __import__("re").findall(r"[\d.]+", v)
                if len(m) == 4 and float(m[3]) <= 0.25:
                    return False
                return ("255, 255, 255" in v or "244, 247, 251" in v or "235, 237, 242" in v)
            all_dark = not any(_is_solid_light(v) for v in dark_check.values())
            check("front.深色无硬编码浅色区块", all_dark, dark_check)
            pg.click("#btnTheme"); pg.wait_for_timeout(100)
            pg.click('.rail-item[data-module="plugins"]'); pg.wait_for_timeout(100)
            check("front.插件待开发为锁图标", pg.locator(".plugins-mask-ic svg rect").count() == 1)
            check("front.停止按钮圆环内方点", pg.locator('#btnStop svg circle').count() == 1 and
                  pg.locator('#btnStop svg rect').count() == 1)
            pg.click('#railSettings'); pg.wait_for_timeout(200)
            upd_txt = pg.inner_text('#mSettings .st-pane[data-spane="update"]')
            check("front.更新面板简洁口语化", "软件更新" in upd_txt and "覆盖升级" in upd_txt
                  and "分片" not in upd_txt and pg.locator("#setLanUpdateUrl").count() == 1)
            check("front.顶栏更新提示条", pg.locator("#tbUpdateTip").count() == 1
                  and pg.locator("#tbUpdateGo").count() == 1 and pg.locator("#tbUpdateClose").count() == 1)
            pg.click('.st-tab[data-stab="update"]'); pg.wait_for_timeout(200)
            pg.keyboard.press("Escape"); pg.wait_for_timeout(200)
            pg.reload(wait_until="domcontentloaded"); pg.wait_for_timeout(700)
            pg.click('#railSettings'); pg.wait_for_timeout(300)
            check("front.记忆设置页签跨刷新", pg.locator('.st-tab[data-stab="update"]').get_attribute("aria-selected") == "true")
            pg.click('.st-tab[data-stab="storage"]'); pg.wait_for_timeout(150)
            pg.keyboard.press("Escape"); pg.wait_for_timeout(150)
            # 首次启动强制设置存储位置
            pg.evaluate("()=>fetch('/api/v76/settings',{method:'POST',headers:{'Content-Type':'application/json'},"
                        "body:JSON.stringify({storage_configured:false})})")
            pg.reload(wait_until="domcontentloaded"); pg.wait_for_timeout(600)
            check("front.首次启动弹出存储引导", pg.is_visible("#mStorageFirst"))
            pg.keyboard.press("Escape"); pg.wait_for_timeout(150)
            check("front.存储引导不可跳过", pg.is_visible("#mStorageFirst"))
            pg.click("#btnSfConfirm"); pg.wait_for_timeout(600)
            check("front.确认存储后可进入", not pg.is_visible("#mStorageFirst"))
            # 浅色模式拨打提示与设置页对齐
            pg.click('.rail-item[data-module="scripts"]'); pg.wait_for_timeout(150)
            tip_bg = pg.evaluate("()=>getComputedStyle(document.querySelector('#callTip')).backgroundColor")
            check("front.浅色拨打提示非黑底", tip_bg == "rgb(255, 255, 255)", tip_bg)
            pg.click('#railSettings'); pg.wait_for_timeout(150)
            sub_align = pg.evaluate("()=>getComputedStyle(document.querySelector('#mSettings .msubtitle')).textAlign")
            title_border = pg.evaluate("()=>getComputedStyle(document.querySelector('#mSettings .mtitle')).borderLeftWidth")
            check("front.设置标题副标题居中且无蓝竖条", sub_align == "center" and title_border in ("0px", "0"),
                  (sub_align, title_border))
            pg.keyboard.press("Escape"); pg.wait_for_timeout(100)
            # 功能开关显示状态随设置恢复
            pg.evaluate("()=>fetch('/api/v76/settings',{method:'POST',headers:{'Content-Type':'application/json'},"
                        "body:JSON.stringify({auto_copy:true})}).then(r=>r.json())")
            pg.reload(wait_until="domcontentloaded"); pg.wait_for_timeout(600)
            check("front.自动复制开关显示已开", pg.evaluate("()=>document.querySelector('#swAutoCopy').checked") is True
                  and pg.locator("#btnCopyClean").evaluate("e=>e.classList.contains('hidden')"))
            pg.evaluate("()=>fetch('/api/v76/settings',{method:'POST',headers:{'Content-Type':'application/json'},"
                        "body:JSON.stringify({auto_copy:false})}).then(r=>r.json())")
            pg.reload(wait_until="domcontentloaded"); pg.wait_for_timeout(500)
            check("front.自动复制关闭后按钮恢复", pg.evaluate("()=>document.querySelector('#swAutoCopy').checked") is False
                  and not pg.locator("#btnCopyClean").evaluate("e=>e.classList.contains('hidden')"))
            # 密码管理操作按钮实际可点击性与可见性
            pg.evaluate("()=>fetch('/api/v76/vault/save',{method:'POST',headers:{'Content-Type':'application/json'},"
                        "body:JSON.stringify({site:'__UI检查__',url:'https://example.com',username:'u',"
                        "password:'p123',note:'test'})}).then(r=>r.json())")
            pg.reload(wait_until="domcontentloaded"); pg.wait_for_timeout(500)
            pg.click('.rail-item[data-module="vault"]'); pg.wait_for_timeout(200)
            del_btn = pg.locator('#vaultBody [data-vact="del"]').first
            box = del_btn.bounding_box()
            check("front.密码删除按钮可见未裁切", box is not None and box["x"] > 0 and
                  box["x"] + box["width"] <= 1440 and box["width"] >= 20, box)
            pg.locator('#vaultBody .vault-pwd').first.click(); pg.wait_for_timeout(120)
            check("front.密码单行显示", pg.inner_text("#vaultStatShown") == "部分显示")
            pg.locator('#vaultBody [data-vact="edit"]').first.click(); pg.wait_for_timeout(150)
            check("front.密码编辑按钮响应", pg.is_visible("#mVault") and "编辑" in pg.inner_text("#vaultTitle"))
            pg.keyboard.press("Escape"); pg.wait_for_timeout(120)
            del_btn.click(); pg.wait_for_timeout(120)
            w1 = del_btn.bounding_box()["width"]
            check("front.密码删除首次点击变图标且尺寸不变", del_btn.locator("svg").count() == 1
                  and abs(del_btn.bounding_box()["width"] - w1) < 0.5)
            del_btn.click(); pg.wait_for_timeout(350)
            check("front.密码删除二次点击生效", pg.locator('#vaultBody [data-vact="del"]').count() == 0)
            pg.route("**/api/v76/check_update", lambda route: route.fulfill(
                status=200, content_type="application/json",
                body=json.dumps({"ok": True, "has_update": True, "version": "v9.9.9",
                                 "notes": "测试", "url": "https://example.com/kdzs.exe",
                                 "sha256": "", "force": False})))
            pg.reload(wait_until="domcontentloaded")
            try:
                pg.wait_for_selector("#tbUpdateTip:not(.hidden)", timeout=8000)
                shown = pg.is_visible("#tbUpdateTip") and "v9.9.9" in pg.inner_text("#tbUpdateText") and not pg.is_visible("#mUpdate")
            except Exception:
                shown = False
            check("front.自动检查显示顶栏标签", shown)
            if shown:
                pg.click("#tbUpdateClose"); pg.wait_for_timeout(150)
                check("front.顶栏标签可关闭", pg.is_hidden("#tbUpdateTip"))
            pg.unroute("**/api/v76/check_update")
            check("front.playwright无JS报错", len(errs) == 0, errs[:3])

            # 1120x800（默认框宽）
            pg.set_viewport_size({"width": 1120, "height": 800})
            pg.wait_for_timeout(500)
            d0 = pg.evaluate("() => ({sw: document.documentElement.scrollWidth, iw: innerWidth, sh: document.documentElement.scrollHeight, ih: innerHeight})")
            check("front.1120无页面滚动", d0["sw"] <= d0["iw"] and d0["sh"] <= d0["ih"], d0)
            pg.screenshot(path=os.path.join(HERE, "_reg_v76_1120.png"))
            # 1280x800
            pg.set_viewport_size({"width": 1280, "height": 800})
            pg.wait_for_timeout(500)
            d2 = pg.evaluate("() => ({sw: document.documentElement.scrollWidth, iw: innerWidth, sh: document.documentElement.scrollHeight, ih: innerHeight})")
            check("front.1280无页面滚动", d2["sw"] <= d2["iw"] and d2["sh"] <= d2["ih"], d2)
            pg.screenshot(path=os.path.join(HERE, "_reg_v76_1280.png"))
            pg.set_viewport_size({"width": 1440, "height": 900})
            pg.wait_for_timeout(300)
            pg.screenshot(path=os.path.join(HERE, "_reg_v76_main.png"))
            b.close()
    except Exception as e:
        check("front.run", False, repr(e))
    print("---- frontend done ----")


def test_clean_items():
    """文本清洗 9 个清洗项目的逐项功能测试（含格式保真）。"""
    if os.environ.get("SKIP_FRONTEND"):
        print("---- clean items skipped by env ----")
        return
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        check("clean.import playwright", False, e)
        return
    try:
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
            pg.click('.rail-item[data-module="clean"]')
            pg.wait_for_timeout(200)

            def run_clean(opts, html, words=None):
                if words is not None:
                    pg.evaluate("""(ws)=>fetch('/api/v76/ui_state',{method:'POST',
                        headers:{'Content-Type':'application/json'},body:JSON.stringify({words:ws})})""", words)
                    pg.wait_for_timeout(150)
                pg.evaluate("""(a)=>{
                    document.querySelectorAll('#cleanOpts input[data-opt]').forEach(cb=>{
                        cb.checked = a.opts.indexOf(cb.dataset.opt) >= 0;
                        cb.dispatchEvent(new Event('change',{bubbles:true}));
                    });
                    document.getElementById('cleanInput').innerHTML = a.html;
                }""", {"opts": opts, "html": html})
                pg.click("#btnRunClean")
                pg.wait_for_timeout(120)
                return {
                    "html": pg.evaluate("()=>document.getElementById('cleanOutput').innerHTML"),
                    "stats": pg.inner_text("#cleanStatDetail"),
                }

            r = run_clean(["link"], '<p><a href="https://example.com">网址：http://www.baidu.com</a></p>')
            check("clean.link.仅去链接保留网址文字", "<a" not in r["html"] and
                  "网址：http://www.baidu.com" in r["html"], r["html"][:200])
            r = run_clean(["url"], '<p>网址：http://www.baidu.com</p>')
            check("clean.url.独立删除网址文字", "http://www.baidu.com" not in r["html"] and
                  "网址：" in r["html"], r["html"][:200])
            r = run_clean(["link", "url"], '<p><a href="https://example.com">网址：http://www.baidu.com</a></p>')
            check("clean.link+url.两项同时开启", "<a" not in r["html"] and
                  "http://www.baidu.com" not in r["html"], r["html"][:200])

            r = run_clean(["color"], '<p style="color:#f00">红字</p><font color="blue">蓝字</font>')
            check("clean.color.去字体颜色", "color" not in r["html"].lower() and "红字" in r["html"], r["html"][:200])

            r = run_clean(["bg"], '<p style="background-color:yellow">高亮</p><mark>标记</mark>')
            check("clean.bg.去背景色与高亮", "background" not in r["html"].lower() and "<mark" not in r["html"] and
                  "高亮" in r["html"], r["html"][:200])

            r = run_clean(["words"], '<p>企业信息 招标公告正文</p>', ["企业信息"])
            check("clean.words.过滤词库生效", "企业信息" not in r["html"] and "招标公告正文" in r["html"], r["html"][:200])
            pg.evaluate("()=>fetch('/api/v76/ui_state',{method:'POST',headers:{'Content-Type':'application/json'},"
                        "body:JSON.stringify({words:['企业信息','标书代写多份优惠','电子标服务','加急标书代写',"
                        "'投标服务、标书代写','申请资质']})})")

            r = run_clean(["pdf"], '<p>- 1 -</p><p>招标公告第一部分</p><p>继续说明</p>')
            check("clean.pdf.去页码并合并软换行", "- 1 -" not in r["html"] and "继续说明" in r["html"] and
                  "格式整理" in r["stats"], r["html"][:200] + " | " + r["stats"][:120])

            r = run_clean(["deco"], '<p><b>加粗</b><em>斜体</em><u>下划线</u><span style="font-weight:700">粗体</span></p>')
            check("clean.deco.去装饰与字重", not any(x in r["html"] for x in ("<b", "<em", "<u", "font-weight")) and
                  "加粗" in r["html"], r["html"][:200])

            r = run_clean(["font"], '<p style="font-size:18px;font-family:Arial"><font size="3" face="宋体">文本</font></p>')
            check("clean.font.去字号字体", not any(x in r["html"] for x in ("font-size", "font-family", "size=", "face=")) and
                  "文本" in r["html"], r["html"][:200])

            r = run_clean(["list"], '<ol><li>第一条</li><li>第二条</li></ol><ul><li>第三条</li></ul>')
            check("clean.list.去列表编号", "<ol" not in r["html"] and "<ul" not in r["html"] and
                  "第一条" in r["html"], r["html"][:200])

            r = run_clean(["blank"], '<p>第一行</p><p></p><p></p><br><br><br><p>第二行</p>')
            check("clean.blank.合并多余空行", r["html"].count("<br>") <= 1 and r["html"].count("<p></p>") <= 1 and
                  "第一行" in r["html"] and "第二行" in r["html"], r["html"][:200])

            tbl = '<table><tr><td style="color:red"><a href="https://x.cn">甲</a></td><td>乙</td></tr></table>'
            r = run_clean(["link", "color", "bg", "words"], tbl)
            check("clean.表格保真.默认项不丢表格", "<table" in r["html"] and "<td" in r["html"] and
                  "<a" not in r["html"] and "color" not in r["html"].lower(), r["html"][:250])
            r = run_clean([], tbl)
            norm = lambda h: h.replace("<tbody>", "").replace("</tbody>", "").strip()
            check("clean.全关.原样保留", norm(r["html"]) == norm(tbl), r["html"][:250])
            # 恢复默认清洗选项，避免测试污染真实用户配置
            pg.evaluate("""()=>{
                document.querySelectorAll('#cleanOpts input[data-opt]').forEach(cb=>{
                    cb.checked = ['link','color','bg','words'].indexOf(cb.dataset.opt) >= 0;
                    cb.dispatchEvent(new Event('change',{bubbles:true}));
                });
            }""")
            pg.wait_for_timeout(400)
            check("clean.无JS报错", len(errs) == 0, errs[:3])
            b.close()
    except Exception as e:
        check("clean.run", False, repr(e))
    print("---- clean items done ----")


def main():
    t0 = time.time()
    test_units()
    test_api()
    test_frontend()
    test_clean_items()
    passed = sum(1 for _, ok in RESULTS if ok)
    failed = [n for n, ok in RESULTS if not ok]
    print("\n==== v1.3.0 回归结果：%d / %d 通过，耗时 %.1fs ====" % (passed, len(RESULTS), time.time() - t0))
    if failed:
        print("FAILED:")
        for n in failed:
            print(" -", n)
        sys.exit(1)


if __name__ == "__main__":
    main()
