# -*- coding: utf-8 -*-
"""多网站数据源适配基类。"""


class SiteAdapter:
    site_id = ""
    site_name = ""
    description = ""
    default_province = "山东省"

    def list_provinces(self):
        return []

    def list_cities(self, province):
        return ["全部"]

    def list_counties(self, province, city):
        return ["全部"]

    def create_task(self, **kwargs):
        raise NotImplementedError
