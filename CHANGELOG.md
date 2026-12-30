# 版本说明

[当前源码版本](app/VERSION) · [正式版下载 / Published releases](https://github.com/myradish/magpie-console/releases/latest)

## v0.18.0 · 2026-12-30

This release includes all changes since v0.13.1. The intermediate versions below were source milestones. Upgrade every console that accepts personal sign-ins to pick up the **My usage** privacy fix. [Back up each node and check upgrade order](docs/deployment.md#troubleshooting-and-upgrades) before updating.

本版包含 v0.13.1 之后的全部变更。以下中间版本为源码里程碑。请升级所有允许个人登录的控制台，以修复「我的用量」的隐私问题。升级前请[逐节点备份并核对更新顺序](docs/deployment.zh-CN.md)，检查共享密钥、飞书日报存档和可选 OIDC 依赖。

### Routing groups and gateway notices · 路由组与网关提示

- 路由组标明仅按规则、已停用和规则引用成员。受保护成员不能移除，复杂组只读。编辑与删除需要最新的节点快照。升级页新增网关安全及额度修复提示。请先阅读[多节点升级说明](docs/deployment.zh-CN.md)。
- Routing groups now mark rule-only, disabled and referenced members. Protected members stay selected. Complex groups are read-only. Updates and deletions require a current node snapshot. Review new gateway security and quota notices and the [multi-node upgrade guide](docs/deployment.md).

### v0.17.0

- 管理员可在「系统配置 → 登录安全」配置本机 OIDC、检查连接、管理用户绑定和密码登录。默认关闭自动开户，支持已验证邮箱及组织限制。升级前请阅读[依赖与回退说明](docs/deployment.zh-CN.md)。
- Configure node-local OIDC in **System settings → Sign-in security**. Test discovery, manage user bindings and restrict password sign-in. Registration is opt-in. Check [dependencies and rollback](docs/deployment.md) before upgrading.

### v0.16.0

- 「系统」新增「通知告警」和「系统配置」两个入口。飞书日报支持按节点查询历史、查看投递诊断、下载与确认补发。保留旧配置 22:00，新配置默认 22:05。存档默认 90 天，升级前请阅读[数据保留和回退说明](docs/deployment.zh-CN.md)。
- System now groups notifications and settings into tabs. Feishu reports add per-node snapshots, delivery diagnostics, exports and confirmed resends. Existing schedules stay at 22:00 Beijing time. New ones default to 22:05. Review [90-day retention and rollback](docs/deployment.md) before upgrading.

### v0.15.0

- 修复「我的用量」接口可能向普通用户和组管理员返回原生限额中的订阅账号、邮箱和模型清单的问题。请更新每台接受个人登录的控制台。管理员可在升级页查看节点适用的修复说明，在轮换前查看临时密钥与实时连接的影响。
- Fixed a privacy issue in **My usage**. Native limits could expose subscription identifiers, email addresses and model lists to users and group administrators. Update every console that accepts personal sign-ins. Administrators can review fixes by node and check the impact of rotation on temporary keys and live streams.

### v0.14.0

- 单 Key 费用上限按 0.0001 美元校验，新增和修改后自动核对网关结果。高级规则显示模型范围和订阅窗口，避免普通编辑覆盖。原生密钥组共享设置交由 Magpie 管理，授权不一致时尝试暂停受影响密钥。多节点请先阅读[升级说明](docs/deployment.zh-CN.md)。
- Per-key costs use USD 0.0001 increments. The console verifies saved limits and protects model and subscription rules. Manage shared native key settings in Magpie. Review the [upgrade notes](docs/deployment.md) for multi-node installations.

### v0.13.2

- 控制台「支持项目」、中英文 README 和 GitHub 赞助菜单新增 Patreon。已有的本机赞助显示设置继续生效。
- Patreon is now available in the support dialog, both READMEs and the GitHub Sponsor menu. The console respects the existing visibility setting.

## v0.13.1

- 内置管理员新密码使用独立随机盐和 PBKDF2-HMAC-SHA256。兼容旧记录。升级后按[密码迁移说明](docs/deployment.zh-CN.md#重置内置管理员密码)重置，降级时一并恢复旧配置。
- 新增中英文问题模板、贡献检查、社区准则、路线图和每周依赖更新检查。应用接口和数据库结构不变。
- New installations and password resets use salted PBKDF2. Existing passwords remain valid. Read the [migration and rollback guide](docs/deployment.md#reset-the-built-in-password) before resetting the built-in account.

## v0.13.0

- 新增中英文赞助入口和关于项目页面，支持爱发电及微信、支付宝个人收款码。管理员可在「关于项目」中对所有用户隐藏本机入口。支持项目完全自愿。
- 增加本机赞助显示设置与审计，详见 [API 指南](docs/api-guide.md)。无需迁移数据库。

- 新增一键安装、默认英文的中英文安装与使用指南，保留中文运维及功能参考。
- 扩展敏感文件忽略规则。每次推送与拉取请求进行密钥扫描。已安装的服务无需迁移。

## v0.12.1

订阅额度、恢复和截止告警使用订阅列表中的账号名。开启明细的飞书群可见完整账号邮箱，关闭明细仍匿名。日报展示和去重规则不变。

## v0.12.0

- 登录、二次验证和控制台内置简体中文、英语。支持在浏览器中预览、导入、更新和删除 JSON 语言包，缺失译文回退至英文。
- 从 v0.11.0 升级无需迁移数据库。代理如限制静态资源，请允许 `en.js` 和 `i18n.js`。语言偏好与导入包保存于浏览器。
- 首次使用请阅读[安装指南](docs/deployment.zh-CN.md)。从早期版本升级请逐项核对下面的权限变化。

## v0.11.0

密码通过后按需显示动态口令输入框。组管理员可为本人创建固定到所管组的调用密钥。升级前请复核原有组管理员名单。回退前需处理新增的固定组密钥。

## v0.10.0

增加组管理员角色，可查看指定账号组的订阅额度和重置信息。创建、轮换网关密钥后可复制一次完整值。

## v0.9.x

加入实时监控、成本报表、资源池共享配额、跨节点管理、策略备份与恢复、动态口令和可选 OIDC。完善飞书日报的套餐、余额和缓存命中率展示。

## v0.8.x 及更早版本

提供独立多节点控制台、订阅与供应商管理、密钥固定归属、用户限额、请求日志、告警和操作审计。可将用户限制到指定账号组或订阅，并预览批量授权变更。

[部署、升级及回退](docs/deployment.zh-CN.md) · [使用说明](docs/user-guide.zh-CN.md)
