# 肯度助手

面向肯度内部的本机桌面效率工具：检验检测机构数据采集、公告文本清洗、电话话术管理、密码管理与快捷键速查。

## 运行

```bash
python -m venv .venv
.venv\Scripts\pip install flask requests pillow websocket-client openpyxl
python app_web.py
```

或运行已打包的 `肯度助手.exe`（见 GitHub Releases）。

## 自动更新

客户端启动后自动读取本仓库 `version.json` 检查版本，发现新版本时弹窗提示并下载校验 SHA256 后静默升级（默认更新源：`https://raw.githubusercontent.com/77EvenChan/kdzs/main`）。可在「设置 → 更新源」改为局域网地址。

## 发布新版本

1. 提升 `v76_service.py` / `app_web.py` 中的 `VERSION`。
2. 重新打包 exe 与安装程序（两套风格 A / B）。
3. 将安装包上传到 GitHub Releases，命名 `kdzs_setup.exe`。
4. 更新根目录 `version.json` 中的 `version`、`notes`、`sha256`、`size` 后提交推送。

## 目录

- `app_web.py` / `v76_service.py`：本地服务与业务逻辑
- `scraper.py` / `v76_categories.py`：CNCA 采集与生态环境监测 13 类精准筛选
- `webui/`：前端界面与两套风格样式（`style_a.css` 白蓝小圆角、`style_b.css` macOS 原生风）
- `publish_release.py`：局域网发布脚本
