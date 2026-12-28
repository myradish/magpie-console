# 独立源码与 GitHub 发布

## 发布前置事项

- 目标仓库为 [myradish/magpie-console](https://github.com/myradish/magpie-console)，采用 [MIT](../LICENSE)。保留含原地址的版权声明。仓库已公开。推送前核对仓库所有者、目标分支与提交历史。仅从独立的公开源码副本提交经审核的变更，按 main 分支规则完成 secrets 和 test 检查。推送后核对提交 ID、README 图片和文档链接。发布版本与标签需另外确认。
- 逐张检查演示截图，禁止使用真实节点数据。图片放在 `docs/screenshots/`，仅允许经人工审查并列入 SHA256SUMS 的 PNG。修改截图后在该目录运行 `sha256sum *.png > SHA256SUMS`，核对清单差异并同步[截图导览](screenshots.md)。应用包不包含截图。
- 面向使用者的版本摘要见 [CHANGELOG](../CHANGELOG.md)。内部需求、部署操作记录、浏览器原始输出和其他工作资料不纳入发布文件。赞助入口仅在确认收款人和可用链接后添加，避免误导捐赠者。
- 核对代码和示例的来源，检查所有文档、截图、测试数据和提交作者信息。开通私密漏洞报告并确认可用。确认公开范围和发布时间。
- 生产签名私钥、PEER_TOKEN、backup.key、console.env、节点数据库、网关凭据、OIDC 密钥与 Webhook 留在受控环境中。不要将生产签名私钥放入 CI。

## 生成独立包

在项目根目录执行测试和打包。清单涵盖独立源码包与 console.pyz。脚本检查文件清单、符号链接、部分凭据及本机路径，核对截图摘要，并逐个核对应用包内容。扫描只能发现部分泄露风险，发布前另做人工审查。

```sh
python3 -B -m unittest discover -s tests
python3 -I scripts/package.py
(cd dist && sha256sum -c SHA256SUMS)
unzip -l "dist/magpie-console-$(cat app/VERSION)-source.zip"
```

macOS 可用 `shasum -a 256 -c SHA256SUMS`。将源码包解压到现有仓库之外的空目录，在解压后的项目根目录重复构建和测试。核对应用摘要及文件清单。只在审核完的独立目录初始化新 Git 仓库，逐项检查暂存内容和远端地址。禁止推送原工作区、父仓库、其历史或本地 dist 目录。创建仓库、推送与公开需所有者授权。

## 草稿与签名

- 工作流对每次推送和 PR 运行测试、前端语法检查、打包和 Docker 构建。推送与 app/VERSION 匹配的版本标签且存在非空 LICENSE 后才创建 GitHub Release 草稿。附件为源码、console.pyz、SHA256SUMS。草稿发布前复核附件、许可、升级风险和说明。
- 校验和用于比对文件。支持在线安装的节点另外要求受信公钥对应的签名。维护者在受控环境使用 `python3 -I build.py --key "$SIGNING_KEY_PATH"` 生成 dist/update.json，核对签名、版本及 payload 与已审核的程序完全相同。该文件单独分发给信任此公钥的节点。
- Docker 用户重建镜像，独立 systemd 用户替换应用。发布后先在隔离节点检查健康、登录、权限和回退，再安排受管节点升级。

## 安全扫描与赞助资料

每次推送、PR 和手动运行都会先扫描 Git 历史与检出文件。扫描器经 SHA-256 校验，启用内置规则和项目配置、机器人凭据规则。命中或扫描失败会阻止同一次工作流的构建和草稿生成。禁止把真实凭据用作测试样本。CI 在推送后运行，提交前仍应检查暂存内容并执行 `gitleaks git --pre-commit --staged --redact`。误提交真实凭据时优先撤销和轮换，再评估历史清理。

两个 README、控制台与默认分支的 `.github/FUNDING.yml` 共同提供个人赞助入口。仅使用维护者授权公开的静态收款码。核对 `app/wxpay.png` 和 `app/alipay.png` 与来源图片的扫码内容及收款人，确保无额外个人资料。替换时同步更新 `scripts/package.py` 的 SHA-256 清单。原图、付款授权码和交易截图不进入仓库。请注意公开分发后的图片可以被下载和复制。

在仓库设置中启用 Sponsorships，核对 Sponsor 菜单中的 Patreon、爱发电和 README 收款码入口。以访客身份打开 [Patreon](https://www.patreon.com/c/myradish)，确认三个付费档位及自选金额说明。访客可能看到本地货币价格。页面可访问仅代表入口可用，收款和提现需另行核实。

变更时同步检查 `.github/FUNDING.yml` 的 `patreon` 用户名、中英文 README 和 `app/app.js` 的 `patreonPublished` 与链接。确认隐藏本机赞助入口时不会展示链接。重新测试并独立打包，保留已发布标签和附件。
