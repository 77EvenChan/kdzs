# -*- coding: utf-8 -*-
"""全国认证认可信息公共服务平台（cx.cnca.cn）适配器。"""
from datasources.base import SiteAdapter
from presets import PROVINCES
import regions as _regions
import scraper as _scraper


class CncaAdapter(SiteAdapter):
    site_id = "cnca"
    site_name = "全国认证认可信息公共服务平台"
    description = "cx.cnca.cn · 省级资质认定获证检验检测机构"
    default_province = "山东省"

    def list_provinces(self):
        return list(PROVINCES)

    def list_cities(self, province):
        return _regions.get_cities(province)

    def list_counties(self, province, city):
        return _regions.get_counties(province, city)

    def create_task(self, **kwargs):
        return _scraper.CollectTask(**kwargs)
