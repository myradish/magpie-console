# Magpie Console

[![源码版本](https://img.shields.io/badge/main-0.17.0-1557B9)](app/VERSION)
[![最新正式版](https://img.shields.io/github/v/release/myradish/magpie-console?label=release)](https://github.com/myradish/magpie-console/releases/latest)
[![Build](https://github.com/myradish/magpie-console/actions/workflows/release.yml/badge.svg?branch=main)](https://github.com/myradish/magpie-console/actions/workflows/release.yml)
[![Python](https://img.shields.io/badge/python-3.10%2B-3776AB)](https://www.python.org/)
[![MIT](https://img.shields.io/badge/license-MIT-27805C)](LICENSE)
[![Sponsor](https://img.shields.io/badge/sponsor-myradish-B33669)](#支持项目)

[English](README.md) · [安装](docs/deployment.zh-CN.md) · [使用指南](docs/user-guide.zh-CN.md) · [全部截图](docs/screenshots.md) · [API](docs/api-guide.md) · [更新记录](CHANGELOG.md) · [♡ 支持项目](#支持项目) · [爱发电](https://afdian.com/a/myradish) · [Patreon](https://www.patreon.com/c/myradish) · [路线图](ROADMAP.md) · [社区准则](CODE_OF_CONDUCT.md)

**为自托管 [Magpie](https://github.com/yetone/magpie) 提供的独立 Web 管理控制台。** 在一个页面查看多台网关的订阅余量，为团队分配账号组和调用密钥，按人追踪用量与费用。

![运行概览，展示调用量、模型分布、Token 趋势和缓存命中率](docs/screenshots/overview.png)

当前 [main 源码](app/VERSION) 为 **v0.17.0**。如需已发布的安装包，请前往 [GitHub Releases](https://github.com/myradish/magpie-console/releases/latest)。从旧版本升级前，先核对[备份、日报保留期和回退说明](docs/deployment.zh-CN.md)。仅使用密码登录时无需安装 OIDC 依赖。

## 可以用它做什么

| 场景 | 操作 |
| --- | --- |
| 如何接入公司的单点登录？ | 打开[系统 → 系统配置 → 登录安全](docs/user-guide.zh-CN.md#v0170-单点登录)，[配置 OIDC](docs/screenshots/oidc.png)、测试连接并绑定用户。验证真实登录后再按需关闭该用户的密码登录。 |
| 没收到飞书日报怎么办？ | 在[系统 → 通知告警 → 飞书日报 → 历史日报](docs/user-guide.zh-CN.md#v0160-通知与系统设置)查看[投递记录](docs/screenshots/report-history.png)、诊断和已保存的日报。先核对群内消息，再决定是否补发。 |
| 哪个订阅快用完了？ | 按组查看额度窗口、重置时间、余额和到期日。上游提供可用次数时，管理员可以确认使用重置。 |
| 怎么让研发团队只用指定订阅？ | 建立账号组，预览并保存用户授权。组管理员可以为自己创建固定到所管组的 Key。 |
| 一个人用了好几把 Key，如何控制总量？ | 给用户设定 5H、24H 或 7D 滚动限额。同一节点上该用户的 Key 合并计量，还能叠加单 Key 原生限额和资源池配额。 |
| 如何排查费用和失败请求？ | 按用户、Key、模型和时间筛选请求，查看实时并发、响应耗时、费用排行及 CSV。管理操作单独记入审计。 |
| 多台网关怎么管？ | 每台安装一个控制台，选一台通过 HTTPS 接入其他节点。集中查看状态，批量分发用户和规则，按节点核对结果。 |

| 订阅账号 | 组管理员视图 |
| --- | --- |
| [![额度窗口、套餐和重置](docs/screenshots/accounts.png)](docs/screenshots/accounts.png) | [![我的账号组与固定组密钥](docs/screenshots/managed.png)](docs/screenshots/managed.png) |
| **用量分析** | **成本分析** |
| [![按密钥分析用量](docs/screenshots/usage.png)](docs/screenshots/usage.png) | [![费用趋势与排行](docs/screenshots/costs.png)](docs/screenshots/costs.png) |

截图来自本地演示环境，均使用虚构数据。[浏览全部 28 张截图](docs/screenshots.md)，包括普通用户、英文深色模式与移动端。

## 一键安装

准备已运行的 Magpie、专用管理密钥及其 ID、Python 3.10+ 和 Docker Compose。在可信源码目录中执行以下命令。

```sh
bash install.sh --lang zh
```

同一 Docker 网络上的 Magpie 可直接使用默认服务地址。按提示填写管理密钥、ID 和新密码。完成后用 `madmin` 登录 [本机控制台](http://localhost:18425/magpie-console/)。远程服务器可用 SSH 隧道访问。Linux 宿主机也可用 `sudo bash install.sh --systemd --lang zh`。

[下载与安装步骤](docs/deployment.zh-CN.md) · [分配第一把密钥](docs/user-guide.zh-CN.md) · [运维参考](docs/operations.zh-CN.md)

## 运行方式与边界

- 控制台调用 Magpie 管理 API，复用其订阅和用量记录。客户端仍连接 Magpie 推理地址。控制台的管理 Key 只交给后端。
- 基础服务使用 Python 标准库、SQLite、原生 JavaScript 和 Canvas。无需前端构建。仓库的 Compose 和 systemd 配置均设置 96 MiB 内存、0.3 CPU 上限，网关资源另计。
- 支持普通用户、组管理员、管理员，提供动态口令、会话撤销、来源网段限制和可选 OIDC 单点登录。内置简体中文和英文，可导入 [JSON 语言包](docs/language-packs.md)。
- 用户与组配额由后台周期同步，可能有延迟。即使控制台停机，网关也会维持当前开关状态。金额来自网关估算。启用飞书告警或日报前请核对接收范围。
- 独立安装默认由运维人员升级。网页升级 Magpie、安装签名更新包需要额外的[宿主机升级服务](docs/operations.zh-CN.md#受管升级服务初装)。

## 参与项目

欢迎[提交改进和翻译](CONTRIBUTING.md)。反馈问题请附版本、部署方式和脱敏复现步骤。漏洞与凭据问题请按[安全报告](SECURITY.md)处理。维护者可参考[发布检查](docs/releasing.md)。

## 支持项目

如果 Magpie Console 帮你节省了管理网关的时间，欢迎通过 [爱发电](https://afdian.com/a/myradish)、[Patreon](https://www.patreon.com/c/myradish) 或下方收款码支持维护者 **myradish**。赞助完全自愿，所有功能均可免费使用。在 GitHub 上加星、反馈问题或改进文档也很有帮助。

扫码前请确认来自 [项目原仓库](https://github.com/myradish/magpie-console)，付款前请核对收款人。点击图片可查看大图。

| 微信支付 | 支付宝 |
| :---: | :---: |
| <a href="app/wxpay.png"><img src="app/wxpay.png" width="192" alt="微信个人收款码"></a> | <a href="app/alipay.png"><img src="app/alipay.png" width="192" alt="支付宝个人收款码"></a> |

## 许可与来源

采用 [MIT 许可](LICENSE)，允许使用、修改、商用与再分发。分发软件副本或其重要部分时，请保留完整的版权声明和许可声明，版权声明已包含原项目地址。

> 来源为 [Magpie Console · myradish/magpie-console](https://github.com/myradish/magpie-console)

这是独立社区项目。感谢 [yetone/magpie](https://github.com/yetone/magpie) 提供网关及[管理接口](https://github.com/yetone/magpie/blob/main/docs/reference.md)。本仓库不分发网关、订阅或上游凭据。使用时请遵守相应服务条款。
