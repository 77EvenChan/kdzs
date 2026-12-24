# 肯度助手

面向肯度内部的本机桌面效率工具：检验检测机构数据采集、公告文本清洗、电话话术管理、密码管理与快捷键速查。

## 运行

```bash
pip install -r requirements.txt
python app_web.py
```

或运行已打包的 `肯度助手.exe`（见 GitHub Releases）。

## 自动更新

客户端启动后自动读取本仓库 `version.json` 检查版本，发现新版本时弹窗提示并下载校验 SHA256 后静默升级（默认更新源：`https://raw.githubusercontent.com/77EvenChan/kdzs/main`）。

## 质量门禁与备份

```bash
python check.py                 # 编译 + 静态检查 + JS 语法 + 全量回归（自动起临时服务）
python backup.py                # 备份设置/话术/词库/历史/密码库到 _backups/
python backup.py --restore <目录>  # 回滚到指定备份（回滚前自动再备份一次）
```

## 发布新版本

1. 统一提升 `app_web.py`、`v76_service.py`、`installer_main.py`、`version_info.txt`、`build.py` 中的版本号。
2. 运行 `python build.py`：自动执行质量门禁，生成 `肯度助手.exe`、`肯度助手_安装程序.exe`、`release/kdzs_setup.exe` 与 `version.json`（含 SHA256）。
3. 提交推送到 main，客户端自动拉取更新。

## 目录

- `app_web.py` / `v76_service.py`：本地服务与业务逻辑
- `scraper.py` / `v76_categories.py`：CNCA 采集与生态环境监测 13 类精准筛选
- `tray.py`：系统托盘（双击唤出 / 右键退出）
- `webui/`：前端界面与唯一样式 `app7.css`
- `check.py` / `backup.py` / `build.py`：质量门禁、数据备份回滚、一键构建
