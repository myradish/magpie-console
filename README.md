# Magpie Console

[English](README.en.md) · [安装](docs/deployment.md) · [使用指南](docs/user-guide.md) · [全部截图](docs/screenshots.md) · [API](docs/api-guide.md) · [更新记录](CHANGELOG.md)

**为自托管 [Magpie](https://github.com/yetone/magpie) 提供的独立 Web 管理控制台。** 在一个页面查看多台网关的订阅余量，为团队分配账号组和调用密钥，按人追踪用量与费用。

![运行概览，展示调用量、模型分布、Token 趋势和缓存命中率](docs/screenshots/overview.png)

## 可以用它做什么

| 场景 | 操作 |
| --- | --- |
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

截图来自本地演示环境，均使用虚构数据。[浏览全部 26 张截图](docs/screenshots.md)，包括普通用户、英文深色模式与移动端。

## 快速安装

已有运行中的 Magpie、独立管理 Key 及 ID、HTTPS 域名和反向代理后，在 Linux 上获取源码。配置向导需要 Python 3.10+。

```sh
git clone https://github.com/myradish/magpie-console.git
cd magpie-console
python3 -I deploy/configure.py
```

选择一种运行方式。首次配置时设置 `madmin` 密码，至少 16 位。请妥善保管生成的 `console.env`。

| 运行方式 | 启动命令 | 网关地址示例 |
| --- | --- | --- |
| systemd | `sudo bash deploy/standalone.sh` | 同机网关可用 `http://127.0.0.1:3425` |
| Docker Compose | `docker compose up -d --build` | 先[加入网关所在网络](docs/deployment.md#docker-compose)，再通过服务名访问 `http://magpie:3425` |

用 `curl -fsS http://127.0.0.1:18425/magpie-console/health` 检查版本。按[安装指南](docs/deployment.md)配置 HTTPS，再访问 `https://console.example.org/magpie-console/`，域名替换成自己的。登录后按[首次使用流程](docs/user-guide.md#首次使用)为第一位用户分配密钥。

## 运行方式与边界

- 控制台调用 Magpie 管理 API，复用其订阅和用量记录。客户端仍连接 Magpie 推理地址。控制台的管理 Key 只交给后端。
- 基础服务使用 Python 标准库、SQLite、原生 JavaScript 和 Canvas。无需前端构建。仓库的 Compose 和 systemd 配置均设置 96 MiB 内存、0.3 CPU 上限，网关资源另计。
- 支持普通用户、组管理员、管理员，提供动态口令、会话撤销、来源网段限制和可选 OIDC 单点登录。内置简体中文和英文，可导入 [JSON 语言包](docs/language-packs.md)。
- 用户与组配额由后台周期同步，可能有延迟。即使控制台停机，网关也会维持当前开关状态。金额来自网关估算。启用飞书告警或日报前请核对接收范围。
- 独立安装默认由运维人员升级。网页升级 Magpie、安装签名更新包需要额外的[宿主机升级服务](docs/deployment.md#受管升级服务初装)。

## 参与项目

欢迎[提交改进和翻译](CONTRIBUTING.md)。反馈问题请附版本、部署方式和脱敏复现步骤。漏洞与凭据问题请按[安全报告](SECURITY.md)处理。维护者可参考[发布检查](docs/releasing.md)。

## 许可与来源

采用 [MIT 许可](LICENSE)，允许使用、修改、商用与再分发。分发软件副本或其重要部分时，请保留完整的版权声明和许可声明，版权声明已包含原项目地址。

> 来源为 [Magpie Console · myradish/magpie-console](https://github.com/myradish/magpie-console)

这是独立社区项目。感谢 [yetone/magpie](https://github.com/yetone/magpie) 提供网关及[管理接口](https://github.com/yetone/magpie/blob/main/docs/reference.md)。本仓库不分发网关、订阅或上游凭据。使用时请遵守相应服务条款。
