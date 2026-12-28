# 安全报告

Use **Security → Report a vulnerability** when available. Keep sensitive details out of public issues. If private reporting is unavailable, request a private contact channel without disclosing the issue.

发现越权、登录绕过、凭据泄露或升级包问题时，请通过仓库启用的私密漏洞报告入口联系维护者。入口尚未开放时，请使用维护者已确认的私下渠道。请勿在公开 Issue、PR 或构建日志中提交敏感细节。

请提供受影响版本、安装方式、预期和实际行为、最小化的虚构复现数据。不要提交真实账号、授权码、完整 URL 查询串、密钥、会话、备份、数据库或网关日志。如有凭据泄露，先隔离访问并轮换受影响的凭据。

部署时使用独立 HTTPS 源，限制管理网络和代理来源。将状态卷、环境文件、备份密钥及节点令牌按敏感数据管理。仅信任自己核验过的升级公钥。发现异常时先保留脱敏审计记录，并核对网关授权和密钥开关。
