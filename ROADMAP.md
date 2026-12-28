# Roadmap / 路线图

The current priorities are listed below. Dates depend on testing and upstream support. See the [changelog](CHANGELOG.md) for shipped work.

| Area / 方向 | Next check / 验证目标 |
| --- | --- |
| Routing / 路由 | Identify rule-only models and protect their references when editing a routing group. 标明仅按规则调度的模型并保护规则引用。 |
| Key rotation / 密钥轮换 | Explain effects on temporary keys and streams for the selected gateway version. 按节点提示临时密钥和现有连接的影响。 |
| Updates / 升级 | Highlight security updates per node before manual upgrades. 手动升级前按节点提示安全更新。 |
| Installation / 安装 | Verify startup, recovery and service permissions after a systemd host reboot. 在独立主机重启后核对自启动、权限和失败恢复。 |
| Multiple nodes / 多节点 | Exercise mixed gateway versions and restoration on a second node. 核实跨版本节点的同步与恢复。 |
| Providers / 上游服务 | Confirm account authorization, quota windows and resets with dedicated test accounts. 使用授权测试账号核对订阅授权、额度窗口和重置行为。 |
| Notifications / 通知 | Verify scheduled reports and redaction in an authorized group. 在获准群组核对定时送达和隐私显示。 |

To propose work, describe a workflow and expected outcome in a [feature request](https://github.com/myradish/magpie-console/issues/new/choose). Please use sample data. 计划会随验证结果调整，欢迎通过功能建议提供脱敏示例。
