# 免费可信代码签名教程（SignPath Foundation · 开源项目）

目标：不花钱拿到 Windows 受信任的 Authenticode 签名，解决 360 / SmartScreen 拦截 `肯度助手.exe`。

## 0. 先确认资格（已满足大部分）

| 条件 | 本项目状态 |
|---|---|
| 公开仓库 + OSI 许可（MIT） | ✅ GitHub `77EvenChan/kdzs`、Gitee `kenduzhushou/kenduzhushou` 均公开，已有 `LICENSE` |
| README 含功能说明、下载/运行方式 | ✅ |
| README 含 `Code signing policy` 章节（列 Authors/Reviewers/Approvers + 隐私声明） | ✅ 已加 |
| 只签自己源码构建的产物、无闭源组件/恶意行为 | ✅ |
| 不擅自向外部传输用户数据 | ✅ 仅更新检查拉取公开清单 |
| GitHub 与 SignPath 账号开启 MFA | ⬜ 需你确认开启 |
| 每个 Release 人工批准 | ⬜ 条款强制，不能全自动 |

**说明**：自签名证书（OpenSSL/makecert）系统不信任，360 照样拦；SignPath 是目前对开源项目最正规且免费的受信任签名渠道。

## 1. 提交申请

1. 打开 `https://signpath.org/apply.html`（或 `https://about.signpath.io/product/open-source` → Apply for Open Source signing）。
2. 用 GitHub 账号登录并授权，填表：
   - Repository：`https://github.com/77EvenChan/kdzs`
   - License：`MIT`
   - Download page：`https://github.com/77EvenChan/kdzs`（或 Gitee 仓库页）
   - Platform：`Windows PE / Authenticode`
   - 用途说明（可直接用）：「本机桌面效率工具，供内部同事处理检验检测机构公告数据；未签名 exe 被 360 与 SmartScreen 拦截，影响同事正常使用。」
3. 等待人工审核，通常 **1–5 个工作日**（官方对项目声誉有裁量权，材料写清楚可提高通过率）。
4. 审核通过后收到两封邮件：OSS 组织邀请 + CI 用户邮箱确认。**先注册 SignPath 账号并开 MFA → 接受组织邀请 → 再确认 CI 用户邮箱**（顺序错了会卡住）。

## 2. 控制台一次性配置

1. **Organization ID**：用户菜单 → Organizations 记下。
2. **Trusted Build System**：组织里确认 `GitHub.com` 已存在并关联本仓库；建议安装 SignPath GitHub App 并只授权本仓库（审计日志需要）。
3. **Project slug**：如 `kendu-assistant`（基金会会预建项目并挂好证书，证书 CN = SignPath Foundation，发布者显示为它）。
4. **Artifact Configuration**（Projects → 本项目 → Artifact Configurations → Add → Custom）：

```xml
<artifact-configuration xmlns="http://signpath.io/artifact-configuration/v1">
  <zip-file>
    <pe-file path="肯度助手.exe" product-name="肯度助手" product-version="${version}">
      <authenticode-sign/>
    </pe-file>
  </zip-file>
</artifact-configuration>
```

- 上传给 SignPath 的必须是 **ZIP**，根元素就是 `肯度助手.exe`（解压后的单 exe，不要放进子目录）。
- `product-name` / `product-version` 会与 exe 的 VERSIONINFO 强校验；本项目 `version_info.txt` 中 `ProductName` 需与 XML 一致，`version` 参数由 CI 传入（如 `1.3.2`）。若中文 ProductName 校验不稳定，可统一改 ASCII `KenduAssistant` 并同步 `version_info.txt` 与 XML。
- 时间戳（`/tr`）由 SignPath 自动附加，证书过期不影响已签文件验证。

5. **Signing Policy**：先用 `test-signing`（自动批准，调试用），跑通后建 `release-signing`（限本仓库、GitHub 托管 Runner、要求人工批准）。
6. **API Token**：用户菜单 → API tokens → 建一个仅 `Submitter` 权限的 token，给 CI 用，**不要把批准权限交给 CI**。

## 3. GitHub 仓库配置

Settings → Secrets and variables → Actions：

| 类型 | 名称 | 值 |
|---|---|---|
| Secret | `SIGNPATH_API_TOKEN` | 上一步的 Submitter token |
| Variable | `SIGNPATH_ORGANIZATION_ID` | Organization ID |
| Variable | `SIGNPATH_PROJECT_SLUG` | 项目 slug |
| Variable | `SIGNPATH_POLICY_SLUG` | `release-signing`（联调先 `test-signing`） |
| Variable | `SIGNPATH_ARTIFACT_CONFIG_SLUG` | 如 `windows-exe` |

## 4. 签名流水线（GitHub Actions）

在 `.github/workflows/sign.yml` 加：

```yaml
name: Sign Windows exe
on:
  workflow_dispatch:
  push:
    tags: ['v*']
jobs:
  sign:
    runs-on: windows-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: '3.13' }
      - run: pip install -r requirements.txt
      - run: python build.py --skip-check
      - run: Compress-Archive -Path dist/肯度助手.exe -DestinationPath unsigned.zip
      - name: Submit SignPath request
        uses: signpath/github-action-submit-signing-request@v1
        with:
          api-token: ${{ secrets.SIGNPATH_API_TOKEN }}
          organization-id: ${{ vars.SIGNPATH_ORGANIZATION_ID }}
          project-slug: ${{ vars.SIGNPATH_PROJECT_SLUG }}
          signing-policy-slug: ${{ vars.SIGNPATH_POLICY_SLUG }}
          artifact-configuration-slug: ${{ vars.SIGNPATH_ARTIFACT_CONFIG_SLUG }}
          input-artifact-path: unsigned.zip
          output-artifact-path: signed.zip
      - run: Expand-Archive signed.zip -DestinationPath signed
      - run: python push_release.py   # 发布签名后的 exe 与切片，重算 version.json SHA256
```

关键：**签名会改变 exe 的 SHA256**，所以必须先签名、再生成 `version.json` 和发布 `release` 分支，否则客户端校验会失败。

## 5. 用测试证书先试签

- 不设置 `SIGNPATH_ENABLED` 或先用 `test-signing` 策略跑一次 `workflow_dispatch`。
- 下载签名产物，本地验证：

```powershell
Get-AuthenticodeSignature .\肯度助手.exe | Format-List Status, SignerCertificate, TimeStamperCertificate
```

- 测试证书状态为 `UnknownError` 属正常（根不受信任），主要确认签名流程通、元数据一致。
- 通过后回复 SignPath 支持邮件，请基金会复核并订购生产证书。

## 6. 正式发布与验证

1. 切到 `release-signing` 策略，推 `v*` 标签触发流水线。
2. 去 SignPath 控制台 → Signing requests → 批准本次请求（条款要求每次人工批）。
3. 签名完成后流水线自动 `push_release.py`，`version.json` 里的 SHA256 已是签名后 exe 的哈希。
4. 本地验证应为 `Status : Valid`，`SignerCertificate.Subject` 显示 `SignPath Foundation`。
5. 首次发布仍可能需要累计 SmartScreen 信誉；同时把 exe 提交到 **360 开放平台**白名单/误报申诉可立即缓解国内拦截。

## 7. 若 SignPath 未通过 · 免费替代

| 途径 | 费用 | 说明 |
|---|---|---|
| 360 开放平台误报申诉 / 白名单 | 免费 | 国内最直接，需企业信息，1–3 工作日 |
| Microsoft SmartScreen 文件提交 | 免费 | `https://www.microsoft.com/en-us/wdsi/filesubmission`，数周后降低警告 |
| VirusTotal 报告 + README 公示 SHA256 | 免费 | 提升可信度，不替代签名 |
| Certum Open Source Developer | €25–69/年 | 极低价备选，发布者名带 `Open Source Developer` |
| 自签名 | 免费 | 仅内部测试可用，不能消除 360 拦截 |
