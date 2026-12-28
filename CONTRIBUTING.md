# 贡献说明

请先阅读[社区准则](CODE_OF_CONDUCT.md)和[路线图](ROADMAP.md)。

贡献目标为 [myradish/magpie-console](https://github.com/myradish/magpie-console)。提交前请确认有权按本项目的 [MIT 许可](LICENSE) 提供代码、文档和图片，保留第三方要求的署名。

请用虚构数据描述问题、版本和预期行为。涉及安全问题时遵循 [安全报告](SECURITY.md)。不在测试中请求真实订阅、触发付费推理或向群聊发送消息。

1. 使用独立源码目录，阅读[版本说明](CHANGELOG.md)与[使用指南](docs/user-guide.md)。修改行为时同步使用、部署及 API 文档。
2. 运行 Python 3.10+ 测试与浏览器脚本语法检查。SSO 依赖限测试虚拟环境或启用单点登录的部署。
3. 在提交中说明变更范围、复现方式、已验证结果，以及对旧节点、权限和回退的影响。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-sso.txt
.venv/bin/python -B -m unittest discover -s tests
for f in app/*.js; do node --check "$f" || exit 1; done
python3 scripts/package.py
```

界面变更请同步内置中英文，参见[语言包指南](docs/language-packs.md)。贡献其他语言时可使用模板并附上语言代码和覆盖范围。

请检查变更清单。不要提交运行状态、配置、签名材料、真实通知、录屏中的账户信息或其他项目文件。
