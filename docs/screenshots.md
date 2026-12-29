# 界面导览

[返回首页](../README.zh-CN.md) · [使用说明](user-guide.zh-CN.md) · [安装指南](deployment.zh-CN.md)

截图来自本地演示环境，使用虚构的节点、账号和请求数据。点击图片可查看原图。新增两张截图展示管理员的系统菜单。其余截图取自 v0.12.0，旧版侧栏与当前版本有差异。

## 新版系统菜单

| v0.17.0 · 单点登录 | v0.16.0 · 历史日报 |
| --- | --- |
| [![OIDC 配置表单与连接检查](screenshots/oidc.png)](screenshots/oidc.png) | [![飞书日报的投递记录和历史快照](screenshots/report-history.png)](screenshots/report-history.png) |
| 在「系统配置 → 登录安全」[配置 OIDC 和绑定账号](user-guide.zh-CN.md#v0170-单点登录)。 | 在「通知告警 → 飞书日报」[核对投递状态和原文](user-guide.zh-CN.md#v0160-通知与系统设置)。 |

## 登录与偏好

<details>
<summary><strong>登录</strong> · 使用本地账号登录，按部署配置提供单点登录。</summary>

[![登录](screenshots/login.png)](screenshots/login.png)

</details>

<details>
<summary><strong>二次验证</strong> · 仅已开启动态口令的账号需要此步骤。</summary>

[![二次验证](screenshots/two-factor.png)](screenshots/two-factor.png)

</details>

<details>
<summary><strong>语言设置</strong> · 切换语言，下载模板或预览导入的 JSON。</summary>

[![语言设置](screenshots/languages.png)](screenshots/languages.png)

</details>

<details>
<summary><strong>English</strong> · 英文深色模式下的运行概览。</summary>

[![English](screenshots/english.png)](screenshots/english.png)

</details>

<details>
<summary><strong>移动端</strong> · 在窄屏上查看用户列表与可用操作。</summary>

[![移动端](screenshots/mobile.png)](screenshots/mobile.png)

</details>

## 工作台

<details>
<summary><strong>运行概览</strong> · 查看调用、Token、缓存命中率及模型分布。</summary>

[![运行概览](screenshots/overview.png)](screenshots/overview.png)

</details>

<details>
<summary><strong>实时监控</strong> · 查看并发、排队、近五分钟请求和异常。</summary>

[![实时监控](screenshots/live.png)](screenshots/live.png)

</details>

<details>
<summary><strong>成本分析</strong> · 对照费用趋势与用户、订阅及模型排行，导出 CSV。</summary>

[![成本分析](screenshots/costs.png)](screenshots/costs.png)

</details>

<details>
<summary><strong>用量分析</strong> · 按用户、密钥和时间窗口查看请求汇总。</summary>

[![用量分析](screenshots/usage.png)](screenshots/usage.png)

</details>

<details>
<summary><strong>请求日志</strong> · 按模型、账号和状态定位单次请求。</summary>

[![请求日志](screenshots/logs.png)](screenshots/logs.png)

</details>

## 资源接入

<details>
<summary><strong>订阅账号</strong> · 查看套餐、额度、重置时间和剩余次数。</summary>

[![订阅账号](screenshots/accounts.png)](screenshots/accounts.png)

</details>

<details>
<summary><strong>供应商与模型</strong> · 查看订阅供应商或添加自定义 API。</summary>

[![供应商与模型](screenshots/providers.png)](screenshots/providers.png)

</details>

<details>
<summary><strong>分组与路由</strong> · 将账号编组，管理模型路由。</summary>

[![分组与路由](screenshots/groups.png)](screenshots/groups.png)

</details>

<details>
<summary><strong>资源池策略</strong> · 关注组内可用量、共享配额和调度策略。</summary>

[![资源池策略](screenshots/pools.png)](screenshots/pools.png)

</details>

## 用户与权限

<details>
<summary><strong>用户管理</strong> · 为成员设置登录角色、限额与可用订阅。</summary>

[![用户管理](screenshots/users.png)](screenshots/users.png)

</details>

<details>
<summary><strong>网关密钥</strong> · 核对归属与访问范围，管理密钥状态。</summary>

[![网关密钥](screenshots/keys.png)](screenshots/keys.png)

</details>

<details>
<summary><strong>我的账号组</strong> · 组管理员查看所管组的订阅，并为自己创建固定组密钥。</summary>

[![我的账号组](screenshots/managed.png)](screenshots/managed.png)

</details>

<details>
<summary><strong>我的用量</strong> · 普通用户核对个人密钥与用量。</summary>

[![我的用量](screenshots/personal.png)](screenshots/personal.png)

</details>

## 通知

<details>
<summary><strong>告警中心</strong> · 筛选异常事件，查看告警规则。</summary>

[![告警中心](screenshots/alerts.png)](screenshots/alerts.png)

</details>

<details>
<summary><strong>飞书日报</strong> · 设置日报展示范围和接收渠道。</summary>

[![飞书日报](screenshots/daily.png)](screenshots/daily.png)

</details>

## 系统

<details>
<summary><strong>节点管理</strong> · 汇总已接入节点的健康状态与订阅。</summary>

[![节点管理](screenshots/nodes.png)](screenshots/nodes.png)

</details>

<details>
<summary><strong>统一管理</strong> · 按节点查看用户和资源，预览批量操作。</summary>

[![统一管理](screenshots/fleet.png)](screenshots/fleet.png)

</details>

<details>
<summary><strong>登录安全</strong> · 查看当前会话，管理二次验证。</summary>

[![登录安全](screenshots/security.png)](screenshots/security.png)

</details>

<details>
<summary><strong>备份恢复</strong> · 导出当前策略，恢复前预览影响。</summary>

[![备份恢复](screenshots/backups.png)](screenshots/backups.png)

</details>

<details>
<summary><strong>操作审计</strong> · 按操作者、时间或对象核对变更记录。</summary>

[![操作审计](screenshots/audit.png)](screenshots/audit.png)

</details>

<details>
<summary><strong>版本升级</strong> · 已配置宿主机升级服务时可检查和安装更新。</summary>

[![版本升级](screenshots/updates.png)](screenshots/updates.png)

</details>
