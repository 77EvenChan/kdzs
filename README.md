# 肯度助手

本机桌面效率工具：检验检测机构数据采集、公告文本清洗、电话话术管理、密码管理与快捷键速查。

- 开源协议：[MIT](LICENSE)
- 代码仓库：GitHub `https://github.com/77EvenChan/kdzs` · Gitee `https://gitee.com/kenduzhushou/kenduzhushou`
- 单 exe 分发、数据留在本机、多线自更新（Gitee / GitHub / 局域网）
- 开源项目可免费申请 [SignPath](https://signpath.org/) 代码签名，消除 360/Defender 误报。完整步骤见 [`免费可信签名教程_SignPath.md`](免费可信签名教程_SignPath.md)。

## Code signing policy

Free code signing for open-source releases is provided by [SignPath.io](https://signpath.io), certificate by [SignPath Foundation](https://signpath.org).

- Committers and reviewers: repository maintainers (`77EvenChan`)
- Approvers: repository owner (`77EvenChan`)
- Each release requires manual approval in the SignPath dashboard.
- This program does not transfer any information to other networked systems unless specifically requested by the user; check-for-updates only fetches the public version manifest.

## 运行

```bash
pip install -r requirements.txt
python app_web.py
```

或直接运行单文件 `肯度助手.exe`（无安装程序，首次启动会引导设置存储与数据文件夹）。

## 自动更新（多线推送）

默认从 Gitee 主仓库 `https://gitee.com/kenduzhushou/kenduzhushou/raw/main` 拉取 `version.json`；大文件按 8MB 分片托管，客户端合并后校验 SHA256。主源失败时自动切换 GitHub、jsDelivr 镜像，最后尝试「设置 → 更新源 → 局域网备用更新源」指定的共享文件夹。

局域网发布：`python publish_lan.py --dir="\\公司电脑\共享目录\kdzs"`（复制 `kdzs.exe` 与 `version.json`）。

## 质量门禁与备份

```bash
python check.py                 # 编译 + 静态检查 + JS 语法 + 全量回归（自动起临时服务）
python backup.py                # 备份设置/话术/词库/历史/密码库到 _backups/
python backup.py --restore <目录>  # 回滚到指定备份（回滚前自动再备份一次）
```

## 发布新版本

1. 统一提升 `app_web.py`、`v76_service.py`、`version_info.txt`、`build.py` 中的版本号。
2. 运行 `python build.py`：自动执行质量门禁，生成单文件 `肯度助手.exe`、`release/kdzs.exe`、8MB 分片 `release/chunks/` 与 `version.json`（含 SHA256）。
3. 运行 `python push_release.py` 把最新 exe/分片强制覆盖到独立 `release` 分支（历史不累积二进制），再把 `main` 推送到 Gitee / GitHub；`main` 只保留轻量 `version.json`。需局域网兜底时再运行 `publish_lan.py`。

## 目录

- `app_web.py` / `v76_service.py`：本地服务与业务逻辑
- `scraper.py` / `v76_categories.py`：CNCA 采集与生态环境监测 13 类精准筛选
- `tray.py`：系统托盘（双击唤出 / 右键退出）
- `webui/`：前端界面与唯一样式 `app7.css`
- `check.py` / `backup.py` / `build.py`：质量门禁、数据备份回滚、一键构建
