# 手动部署与历史版本迁移

[English](deployment.md) · [中文一键安装](deployment.zh-CN.md) · [使用说明](user-guide.zh-CN.md)

## v0.16.0 日报调度与存档

先按[部署说明](deployment.zh-CN.md)备份及升级。每 15 秒检查一次北京时间计划。此前已启用且缺少当日执行记录的任务在计划后 30 分钟内补查，按实际生成时间回看近 24 小时。已预留但结果未知的请求不自动重发。明确限流或连接前失败才使用已存卡片重试。超过预定重试时间 30 分钟的任务取消。每天 00:30 后清理过期记录，保留待重试任务。告警和审计使用各自的保留规则。

在「系统 → 通知告警 → 飞书日报 → 历史日报」核对每次诊断。审计 502 是控制台状态，不能当作飞书返回码。优先核对诊断中的 HTTP 或飞书代码、出口网络、签名、关键词与群权限。未确认先核对群消息。签名、上游原始报错和地址均不写入投递诊断。

## 手动安装

已有实例请先阅读[当前版本的升级与回退说明](deployment.zh-CN.md#排障与升级)。首次安装从下列两种方式选择一种。两者共用同一端口，默认关闭网页升级。只有需要网页升级且符合[固定布局](#环境与边界)时才使用[受管升级服务初装](#受管升级服务初装)。

### 准备工作

1. 确认 Magpie 已独立运行。准备一个仅供控制台后端使用的管理 Key 和对应 ID。可通过 Magpie 的网关密钥管理功能创建。已有客户端的普通调用 Key 没有管理权限。若使用官方容器，创建和授权示例见[受管升级服务初装](#受管升级服务初装)中的 `gateway-key` 命令。只在隔离的可信网络内开放管理访问。
2. 准备独立域名和可信 TLS 证书，使用同机 Nginx 或 OpenResty 反向代理。确保宿主机有 Git、curl、Python 3.10+。systemd 模式还需确认 `/usr/bin/python3` 满足版本要求。容器模式需要 Docker 和 Compose 插件。
3. 已有源码可直接进入根目录。私有仓库需使用有读取权限的账号。下列命令使用 SSH 克隆。以下手动部署以 HTTPS 为例，向导默认使用英文。

```sh
git clone git@github.com:myradish/magpie-console.git
cd magpie-console
python3 --version
python3 -I deploy/configure.py
```

向导按下表顺序提问。先确定运行方式再填写地址。已有 `console.env` 时向导会停止，请勿覆盖原有配置。

|输入|示例或要求|
|---|---|
|控制台 HTTPS 源| `https://console.example.org`，不含路径和末尾斜杠，非标准端口需保留|
|Magpie 地址|从控制台进程访问的网关根地址，不加推理路径或控制台路径|
|节点名称|例如 `studio-01`，不同节点使用容易辨认的名字|
|网关管理 Key ID|填写网关列出的 ID，不能用显示名称代替|
|网关管理 Key|输入上一步 ID 对应的完整管理密钥|
|管理员密码及确认|为 `madmin` 设置独立随机密码，16 至 256 个字符。无预设密码|

向导生成权限为 0600 的 `console.env`，包含网关管理密钥、密码摘要和随机节点令牌。不要提交、截图或在工单粘贴其内容。每台节点分别运行向导。

向导生成的必填字段包括 NODE_NAME、ORIGIN、PASSWORD_HASH、PEER_TOKEN、GATEWAY、GATEWAY_KEY、CONTROL_ID。可选 MAGPIE_VERSION 填实际三段数字版本，供没有升级服务的环境识别原生能力。网关升级后同步核对版本。见 [配置样例](../deploy/console.env.example)。

### 独立 systemd 服务

适用 Linux、Python 3.10+、systemd、curl。完成向导后在源码根目录执行以下命令。

```sh
sudo bash deploy/standalone.sh
```

脚本遇到已有安装目录或服务文件会停止，请先备份并检查。服务监听 127.0.0.1:18425，配置保存在 /etc/magpie-console/console.env。将 /opt/magpie-console/console.inc 引入 HTTPS server，检查配置后重载代理。后续升级时备份状态，重新构建，以 root 属主和 0644 权限替换 /opt/magpie-console/console.pyz 并重启服务。需要签名在线升级时，先检查下文固定布局，再使用 deploy/install.sh。

### Docker Compose

完成向导后，若网关在现有私有 Docker 网络且服务名为 magpie，GATEWAY 填 `http://magpie:3425`。容器中的 127.0.0.1 指向控制台自身。用实际网关网络名在源码目录创建本地 compose.override.yaml，例如

```yaml
services:
  console:
    networks: [default, gateway]
networks:
  gateway:
    external: true
    name: magpie_default
```

执行 `docker compose up -d --build`，用 `curl -fsS http://127.0.0.1:18425/magpie-console/health` 检查版本。在宿主机 HTTPS 代理中引入 deploy/console.inc 的绝对路径。服务以 UID 10001 运行，根文件系统只读，/state 使用命名卷。仅与可信服务共享网络，限制其他容器对 18425 的访问。保留状态卷，更新时重新构建镜像。两种独立安装都设置 DISABLE_UPDATES=1，无需挂载 Docker socket。

### HTTPS 和首次检查

先在宿主机确认本地服务可用。预期 JSON 中的 `version` 与 `app/VERSION` 一致。

```sh
curl -fsS http://127.0.0.1:18425/magpie-console/health
```

systemd 安装已复制代理片段。使用 Compose 时，先在宿主机安装同一份片段。

```sh
sudo install -D -m 0644 deploy/console.inc /opt/magpie-console/console.inc
```

在**已有 TLS 配置的站点**的 `server` 块内加入以下一行。片段会保留请求路径、传递主机与真实客户端地址，并关闭该路径的访问日志。若使用容器化代理，请先调整上游地址和网络，使代理能访问控制台。

```nginx
include /opt/magpie-console/console.inc;
```

```sh
sudo nginx -t && sudo systemctl reload nginx
curl -fsS https://console.example.org/magpie-console/health
```

将域名替换为实际域名。OpenResty 对应使用 `sudo openresty -t && sudo systemctl reload openresty`。在浏览器打开 `https://console.example.org/magpie-console/`，用 `madmin` 和安装时设置的密码登录。检查节点、订阅和用量，再退出并确认重新访问需要登录。健康检查仅说明控制台可用，网关访问还需登录检查。详见[首次使用](user-guide.zh-CN.md)。

### 常见安装问题

|现象|检查方法|
|---|---|
|本地 health 连接失败|检查 `sudo systemctl status magpie-console` 或 `docker compose ps`，再查看 `sudo journalctl -u magpie-console -n 60` 或 `docker compose logs --tail=60 console`|
|外部 404 或 502|确认代理片段引入正确的 HTTPS 站点，保留 `/magpie-console/` 前缀，且代理能连接 18425|
|页面能打开但登录被拒绝|逐字核对浏览器源与 ORIGIN，包括端口。检查允许网段、客户端 IP 和代理信任范围|
|控制台正常但读取订阅失败|检查 GATEWAY 在服务所在网络内可达，管理 Key、ID、访问级别匹配，容器中不要用回环地址访问另一个容器|

修改配置后，systemd 使用 `sudo systemctl restart magpie-console`，Compose 使用 `docker compose up -d --force-recreate console`。分享日志前清除凭据和个人信息。

### 可选 OIDC 单点登录

1. 在登录节点创建实名用户并设置登录角色及强密码。通过管理员 users 接口确认本地用户 id。保留内置管理员用于应急登录。
2. 在身份提供方注册授权码客户端，开启 PKCE S256 和 openid。回调地址严格填写 `https://console.example.org/magpie-console/`，替换为实际 ORIGIN。需支持 HTTPS Discovery、JWKS 和带 kid 的 RS256 ID Token。服务端须能直连发现文档、令牌和公钥端点。
3. v0.17.0 起可跳过环境变量，在完成第 4 步并重启后通过「系统配置 → 登录安全」配置。沿用旧方式时，在受限环境文件中配置以下变量。示例中的稳定 sub 和本节点用户 ID 要替换为实际值。机密客户端使用 client_secret_basic，另填 OIDC_CLIENT_SECRET。公共客户端不填密钥。

```dotenv
OIDC_ISSUER=https://id.example.org
OIDC_CLIENT_ID=console
OIDC_USERS='{"opaque-subject":"local-user-id"}'
```

4. Docker 使用 `WITH_SSO=1 docker compose up -d --build`。systemd 可在 /opt/magpie-console/venv 创建独立 Python 虚拟环境，通过其 pip 安装 requirements-sso.txt，再使用 `systemctl edit magpie-console.service` 覆盖启动命令，保留其他加固选项。

```ini
[Service]
ExecStart=
ExecStart=/opt/magpie-console/venv/bin/python -I /opt/magpie-console/console.pyz
```

5. 重新创建容器或重载 systemd 配置并重启服务。先用低权限账号在同一标签页核对身份、角色、动态口令、注销和未映射拒绝。会话及待登录状态在单进程内存中，重启会失效。已通过网页保存的节点直接在网页关闭。仅使用旧配置的节点移除环境变量并重启。旧版代理需同步调整，避免在各层日志中记录回调查询串、请求体和 Cookie。新版代理样例关闭控制台路径的访问日志，保留应用操作审计。

#### v0.17.0 身份限制和恢复

- 运行环境须满足 requirements-sso.txt。使用受信任的 HTTPS Issuer，允许服务直连发现文档、JWKS 和令牌端点。Web 配置下默认拒绝非公网目标。内网身份平台可在服务环境中用 OIDC_PRIVATE_HOSTS 明确允许所需主机名，逗号分隔，不写协议或端口。重新创建容器或重启服务。仍须验证系统信任链，禁止 HTTP 和重定向。环境方式在首次网页保存前沿用原网络访问方式。
- 保留原 Issuer 和 Client ID 时，首次保存会沿用原密钥和一对一映射。先清理重复的本地用户映射。保存后由数据库管理，即使关闭也忽略旧配置。验证后安全移除旧环境密钥。更换客户端时，旧绑定和匹配邮箱会清空，已禁用密码的用户需重新安排登录方式。内置管理员不进入绑定列表。
- 身份使用当前平台及客户端下的 sub。域名按完整值匹配，组织按签名 ID Token 中指定的顶层字符串声明精确匹配，默认 org_id。两者均设置时须同时满足。组织声明应由身份平台维护，避免使用用户可编辑的属性。匹配仅接受明确登记的邮箱和布尔型 email_verified=true。首次开户生成 sso- 前缀用户名。绑定后不会根据新邮箱改绑已有身份。
- 客户端密钥通过 Fernet 加密，密钥文件为状态目录下的 oidc.key。服务用户独占且权限 0600。完整恢复时同时恢复匹配的数据库和密钥。文件丢失时可重新填写客户端密钥。文件权限或属主不正确时先修复。仅启用密码的用户可用密码确认安全变更，建议保留应急入口。
- 检查失败先看页面依赖、证书、元数据和公钥提示。已通过测试但登录失败时，检查实际 Client Secret、回调、请求范围、身份声明和节点时间。审计中 discovery 表示发现阶段，state 表示回调状态，token 包含令牌交换和签名验证，identity 包含用户映射和访问限制，configuration 表示配置失效，otp 表示动态口令步骤。禁止在反向代理记录回调查询串或请求正文。

### 网络和应急访问

- ALLOWED_NETWORKS 使用逗号分隔 CIDR，空值不限制。它覆盖浏览器 API、登录和节点间 peer 请求，静态资源及 health 仍可访问。纳入中央节点出口和应急管理地址，保留主机控制台访问。
- TRUSTED_PROXIES 未设置时仅信任 127.0.0.1/32 和 ::1/128，显式置空则忽略转发头。可信代理必须用真实客户端地址覆写 X-Real-IP。容器部署需确认容器看到的直接代理地址，仅信任具体代理。变更后重启，分别核对允许及拒绝来源。
- 启用动态口令前同步时钟，离线保管绑定密钥。数据库包含动态口令种子和通知凭据，按敏感数据保护。内置管理员启用动态口令后也必须提供验证码。

## 升级至 v0.12.1

沿用签名升级流程，无新增配置或数据库迁移。已启用飞书明细的节点会在后续订阅告警和恢复通知中显示账号名称，可能包含完整邮箱。升级前核对接收群范围。关闭明细可继续匿名。保留原告警状态，升级无需重放通知。回退到 v0.12.0 可恢复旧应用，已记录的事件保留当时名称。

## 升级至 v0.12.0

1. 沿用当前部署的备份和升级流程。保留旧程序与节点状态，跨版本升级前先完成下方对应版本的权限核对。相对 v0.11.0 无数据库迁移、新环境变量、新端口或运行时依赖。语言文件随应用打包，各节点可独立升级。
2. 使用签名更新包，或按独立安装方式替换程序或重建镜像。反向代理如使用静态资源白名单，需允许控制台路径下的 en.js 和 i18n.js。同步更新页面与脚本，清除代理旧缓存。
3. 检查 health 返回 0.12.0，确认登录页可切换英文、刷新能记住选择、二次验证可用。用[示例包](ja.example.json)核对导入、回退和移除。语言资源保存在浏览器站点存储，不进入节点策略备份。限制本地存储时只在当前页面生效。
4. 仅从 v0.12.0 回退到 v0.11.0 可恢复上一版应用并刷新页面。旧版忽略语言偏好。如需退到更早版本，另执行固定组与登录权限回退步骤。

## 升级至 v0.11.0

1. 复核各节点的组管理员及所管理的组。**原有组管理员升级后可以为本人创建固定组密钥**。仅允许查看的人员应先调整角色。核对用户授权、组配额、服务器时钟及反向代理传递的客户端 IP。确保 Magpie 管理接口支持只读创建、暂停、账号组限制和调用权限切换。
2. 在维护窗口停止写入，备份同一时点的应用、节点状态目录（含 SQLite、backup.key）、服务配置和网关配置。网页策略包只校验固定组关系，不能还原登录和固定组映射。
3. 使用现有签名升级或独立部署流程，先受管节点后中央节点，混合版本期间避免修改组管理员和密钥。启动自动创建 group_keys 表，既有密钥不自动关联组。无新增依赖、端口或环境变量。刷新浏览器并重新登录，旧版 login 接口保留。
4. 检查 health 返回 0.11.0，用测试账号核对两种登录分支及本组创建、固定范围、配额、撤权和审计。分步登录要求两次请求到达同一进程，客户端 IP 保持一致。撤权会立即尝试同步，网关不可达时后台约每 15 秒重试。遇到同步异常应核对网关并按需手动停用，避免仍可调用。
5. 回退前限制访问，停止创建密钥，在当前版本核对并撤销或删除升级后创建的组密钥。旧版无法保护固定组和自动撤权，不能只回退应用。若升级失败，停服后按同一快照恢复应用、数据库、服务及网关，核对快照后的变更和实际可用的密钥，再开放访问。

## 升级至 v0.10.0

1. 核对升级服务状态、管理员凭据和签名公钥。备份应用、环境、节点状态、网关配置及 SQLite 一致性快照，记录当前登录角色与账号组。原布局使用受信签名包，独立服务或 Docker 按下文方式替换应用或重建镜像。没有新增端口、依赖、环境变量或常驻任务。
2. 首次启动自动创建 managed_groups(uid, gid) 表和组索引。原有登录、SSO 映射、Key 归属及调用授权保持不变，不会根据原有组权限自动提升角色。浏览器策略备份不包含登录权限和管理组关系，完整灾备需保留 management.db。
3. 先升级受管节点，再升级中央节点，刷新页面。混合版本期间先不要修改组管理员登录权限。旧界面不识别新角色，新界面仅对声明支持的节点开放配置。组管理员需登录授权所在节点。身份平台仍映射本地用户 ID。
4. 检查 health、管理员登录和现有授权。使用测试用户绑定一个组，核对其只能看本组订阅及本人的用量和安全信息，撤权后原会话失效。该功能只读现有额度缓存，无需试用真实重置次数。
5. 回退前限制管理访问，记录并撤销组管理员权限，改回普通用户或关闭登录。旧版不支持此角色。若升级失败，停服后恢复匹配的应用与数据库快照，核对属主、用户权限、Key 开关及策略同步后恢复访问，注意快照后新增的本地更改。

## 升级至 v0.9.0 与回退

- 备份应用、环境配置、状态目录、网关配置和 SQLite 一致性快照，记录密钥归属、权限及开关。先升级受管节点再升级中央节点，检查 health、审计和策略同步。旧节点不支持新操作。原布局可使用签名包，安装应用包不会替换代理配置、Python 环境或 systemd 单元。
- 首次启动新增 pool_limits 和 factors 表，未配置时不启用组配额、动态口令和 SSO。首次导出在状态目录创建 0600 的 backup.key，请单独安全备份。策略文件使用 HMAC 校验，内容未加密。完整恢复仍需同节点同一时点的状态、密钥、服务及网关配置。
- 组配额复用 15 秒策略循环，同一窗口共享组用量查询。同步存在延迟，控制台离线时不会自动更新。账本不可读时保留已有暂停，等待重试。监测同步异常和手动停用项。
- 旧版无法执行动态口令及组配额。回退前限制控制台访问，暂停受影响的调用，核对 holds、用户和组规则、网关权限与开关，按需恢复同一快照的程序、配置、状态和网关。确认身份验证和限制仍符合要求后再恢复访问。

## 环境与边界

基础服务需要 Python 3.10+。容器方式使用 Docker Compose，独立服务使用 Linux 和 systemd。签名更新需要 OpenSSL，HTTPS 代理可选用 Nginx 或 OpenResty。Web 进程监听 127.0.0.1:18425，限制 96 MiB、0.3 CPU 和 32 个任务。升级工作进程按需运行，Docker 拉取镜像、备份和容器本身的开销独立计算。

每台受管主机运行一份控制台，中央节点通过 HTTPS 连接其他节点。管理应用使用 Magpie 原生管理接口。生产反向代理仅发布必要的推理端点和独立的控制台路径。控制台路径与同源下的其他 Web 应用共享浏览器信任边界。

升级工作进程适用于以下固定布局。其他布局请先适配 deploy/update.py，并在隔离环境验证。

- /opt/magpie/compose.yaml 由 root 管理，单个服务 magpie，容器名 magpie，独立一行的 image 为 ghcr.io/yetone/magpie 的标签或 sha256 摘要，无引号。容器内有 magpie 命令。
- /var/lib/docker/volumes/magpie_config/_data 挂载至 /config，网关端口只发布在 127.0.0.1:3425。
- /etc/magpie-console 存放 console.env 与 release.pem，仅 root 可读。/opt/magpie-console 存放应用、前一版、升级脚本及网关备份。/var/lib/magpie-console 存放节点令牌、状态和待处理任务，目录权限 0700。

## 升级至 v0.8.2

- 核对每台节点的 Magpie 版本、签名公钥及任务空闲状态。备份当前应用、节点 SQLite 和网关配置，记录 Key 归属、账号范围、模型和开关。先升级受管节点，再使用中央控制台的授权入口。在线安装只重启控制台，无新端口、环境变量、进程或依赖。
- 首次启动在本机 management.db 创建 scope_users（用户规则）、scope_keys（Key 自身范围）和 scope_errors（待处理异常）。首次升级三表为空，不回写既有授权。授权快照包含内部标识，保护好数据库和备份。
- 复用原策略循环及 holds，未配置规则且无待还原快照时跳过网关授权巡检。有规则时每轮读取 Key、组和账号目录，差异才写入。管理 Key 例外，普通请求由 Magpie 原生权限执行。请限制网关管理入口，避免直接变更造成巡检间隙。控制台离线时已写入的权限保留，自动修复会中断。
- 升级后验证 health、授权预览、用户和组详情、原有 Key 开关和权限、网关健康及数据库完整性。不要用生产账号试写授权。
- 回退到旧控制台不会撤销 Magpie 已保存的范围。旧版缺少授权校验，可能在增发和自动恢复时造成越权。已配置规则时先冻结管理写入和受影响的调用，保存应用、数据库及网关快照，核对原生权限、手动停用项和 holds。按目标策略显式解除用户授权或恢复对应时点的网关配置及节点数据库，排除未完成的同步后再恢复访问。未经核对不要直接清空规则表或批量启用密钥。仅升级且未配置过规则时可保留空表回退。


## v0.9.2 飞书卡片兼容性

使用现有签名升级流程，保留日报设置，无需迁移数据库或重启网关。飞书表格 Markdown 列需客户端 7.14 或以上。升级后在「通知 → 飞书日报」预览，核对大数、账号第二行和余额表头，旧节点使用自身版本的卡片。回退到 v0.9.1 会恢复原始数值和独立套餐列。

## 从 v0.7.1 升级至 v0.8.0 或 v0.8.1

备份应用与 SQLite，核对机器人目标群、日报明细权限及告警开关。使用原有签名升级流程，不增加服务、端口、依赖和数据表。既有告警阈值、去重和定时记录继续使用。告警会显示额度数值，授权明细的群还可见用户名、订阅备注。表格需飞书 7.4 或以上。节点升级后核对 health、明细及汇总两种预览、告警历史和网关健康。回退上一版可保留数据库，v0.7.1 恢复文本告警及旧榜单。

## 从 v0.7.0 升级至 v0.7.1

- 升级前核对目标节点的版本和验签公钥，确认没有待处理任务。检查用户名列表是否已有 madmin（忽略大小写），若有先在旧版给该用户更名。备份当前应用及 management.db 并检查备份完整性。
- 通过现有签名更新流程安装。无需改变环境变量、原管理密码摘要、端口或数据库结构。控制台重启使旧会话失效，Magpie 网关无需重启。
- 刷新登录页，用 `madmin` 和原管理密码登录，核对 me、用户列表、操作审计、退出及网关健康。登录脚本和密码管理器也要填入用户名。v0.7.0 及更早节点继续使用原登录方式。
- 如需回退，恢复上一版签名应用。回退至 v0.7.0 后内置管理员仍按旧方式留空用户名，数据库可沿用。

## 从 v0.5.0 或 v0.6.0 升级至 v0.7.0

- 先备份当前应用包和节点数据库，记录原日报和告警开关。可从 v0.5.0 直接安装签名包，同时获得下节导航、主题和日报卡片功能。无需新端口、服务或依赖。
- 启动时按需创建 daily_name 和 daily_details 表。原有定时开关、机器人和投递标记保留。日报明细默认关闭，仅汇总和模型榜随原定时任务发送。订阅本期截止提醒默认关闭，使用已有告警线程及原生订阅快照。事件查询复用本机 SQLite。
- 检查 health 版本、告警查询、批次审计和日报明细开关。旧节点未支持筛选时展示原事件列表。回退到 v0.5.0 会恢复原文本日报。v0.6.0 快照会自动展示明细，回退到该版前应暂停日报并核对披露范围。若恢复旧库，先停止服务，使用同节点匹配快照，检查当日投递标记及密钥启停后再启动。

## 从 v0.5.0 升级至 v0.6.0

- 升级前核对日报开关、机器人目标群和订阅备注，备份应用包及 management.db。已启用的定时任务会保留开关，新卡片会显示上榜用户名、模型和订阅备注。若需先核对群成员范围，可暂停日报并在升级后预览。
- 逐节点安装签名版本，重启后自动创建 daily_name 表，保留旧版 daily 和 deliveries 数据。不新增运行时依赖、端口或外部服务。首次默认隐藏卡片节点名。主题偏好仅存于浏览器。
- 核对 health、明暗切换和「通知 → 飞书日报」预览。旧受管节点仍使用文本日报，可能显示原节点名。卡片内容由目标节点生成。未配置或未启用的日报不会因升级自动开启。
- 回退至 v0.5.0 可切回旧应用，旧版忽略新增表，按旧版规则发送文本并显示原节点名。若需恢复数据库，停服务后使用对应备份并核对当日投递记录，避免重复发送。

## 从 v0.3.x 或 v0.4.x 升级至 v0.5.0

**预检和备份**。在维护窗口暂停管理写入，记录网关密钥 ID、管理标志、启停和手动停用状态。以 root 在受控终端运行以下只读预检，核对每条现存归属。输出含内部 ID 和限额配置，请保护终端记录。个人可查范围从 personal from 开始，migration 代表本次首次初始化。更早记录归属无法确认，只供管理员查看。shared windows 列出的共享限额仍计入窗口内所有可查用量，旧调用随窗口自然滚出。若发现归属错误、缺失用户或时间异常，先核实数据再升级。

```sh
python3 -I - /var/lib/magpie-console/management.db <<'PY'
import datetime, json, sqlite3, sys
db = sqlite3.connect("file:" + sys.argv[1] + "?mode=ro", uri=True)
db.execute("BEGIN")
if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
    raise SystemExit("integrity_check failed")
has_start = db.execute("SELECT 1 FROM sqlite_master WHERE name='personal_since'").fetchone()
for uid, key, budget in db.execute("""
    SELECT u.id, o.key_id, u.budgets FROM ownership o
    LEFT JOIN users u ON u.id=o.user_id ORDER BY u.id, o.key_id"""):
    if not uid:
        raise SystemExit("Review missing user before upgrading")
    start = has_start and db.execute(
        "SELECT since_ns FROM personal_since WHERE key_id=? AND uid=?", (key,uid)).fetchone()
    since = datetime.datetime.fromtimestamp(start[0]/1e9, datetime.timezone.utc).isoformat() if start else "migration"
    print("user", uid, "key", key, "personal from", since, "unknown before", since,
          "shared windows including earlier usage", json.loads(budget))
print("auto holds", db.execute("SELECT count(*) FROM holds").fetchone()[0])
PY
```

按下文备份配置、网关数据和节点文件。以 root 创建本机应用与数据库的配套快照，确认完整性检查通过后再安装。

```sh
set -eu
umask 077
snapshot=$(mktemp -d /opt/magpie-console/backup-console-XXXXXXXX)
cp /opt/magpie-console/console.pyz "$snapshot/"
python3 -I - "$snapshot/management.db" <<'PY'
import sqlite3, sys
source = sqlite3.connect("file:/var/lib/magpie-console/management.db?mode=ro", uri=True)
dest = sqlite3.connect(sys.argv[1])
source.backup(dest)
if dest.execute("PRAGMA integrity_check").fetchone() != ("ok",):
    raise SystemExit("backup integrity check failed")
dest.close()
source.close()
PY
echo "$snapshot"
```

**切换和验证**。通过版本升级页逐节点安装签名包，先升级受管节点。没有新增端口、依赖或环境变量。首次运行补齐下节所列登录和日报表，并创建 issued_keys、retired_keys、alert_config、alert_state、events。ownership 增加防改绑、防替换、防删除触发器。已有个人查询起点保留。告警线程每轮等待 60 秒，默认不采样。飞书告警和日报分别授权，任一外发功能启用时需允许访问飞书。

检查 health 版本、info.fixedOwners、登录及审计，重新运行预检。核对用户、归属、限额、自动暂停与网关启停状态。策略同步会按实际用量调整密钥。中心控制台拒绝向不声明固定归属的旧节点转发创建、分配、删除密钥、用户限额与批量写入，旧节点本机仍受其原版本约束。高级设置按目标 Magpie 版本开放，当前识别 0.1.x 且补丁号至少 7042，其他版本先核对兼容性。已验证版本见开发记录。

**跨版本回退**。在线回退应用不会撤销 SQLite 触发器，旧版本的解绑和删除可能失败。跨越 v0.5.0 时请按以下顺序操作。

1. 暂停管理写入和消息投递，保留当前数据库、应用和网关状态的新备份。确认无升级任务后停止 magpie-console.service。保留数据库和对应的 WAL、SHM 或 journal 文件在独立的受限目录，不与恢复的库混用。
2. 核对升级后新增、删除、暂停的密钥及登录权限变化。恢复旧快照会丢失快照后的控制台记录，网关配置不随之回滚。先处理新增密钥的归属与访问风险，避免误启手动停用项，检查当日投递标记。
3. 从同一节点同一快照恢复 console.pyz 到 /opt/magpie-console（root，0644），management.db 到 /var/lib/magpie-console（magpie-console 用户及组，0600）。核对完整性后启动服务，检查版本、登录、用户归属、限额和网关健康，再恢复管理访问。回退到旧版后固定归属保护随之失效。

## v0.4.0 登录、概览与日报

1. 先核对内置管理员登录、数据库属主与权限、网关健康及系统时钟。个人页使用本机时间计算日历窗口，建议控制台与 Magpie 采用一致的时区并同步系统时间。按下节备份节点数据库和配置，保留原应用包。
2. 各节点分别安装已签名的版本并重启。无需新增端口或运行时依赖。首次启动自动创建 logins、user_created、personal_since、daily、deliveries 表。已有用户默认未开通登录，存量绑定的个人可查起点为此次初始化时间，重启保留。原管理密码继续有效。旧节点需要升级后才能使用新增接口。
3. 验证 health、内置管理员、普通用户数据隔离、概览和日报预览。新建或轮换网关密钥时，在 HTTPS 页面允许剪贴板写入，也可手动复制。避免记录 API 请求体或响应体。登录密码使用独立随机盐和 PBKDF2-HMAC-SHA256 迭代 600000 次。节点数据库以可读取形式保存 Webhook 和可选签名密钥，限服务账号访问，文件权限 0600，目录 0700，备份同样受限。
4. 启用日报或飞书告警的节点需放通到 open.feishu.cn 的出站 HTTPS，确认 DNS、系统 CA、机器人安全设置和出口 IP。控制台内置调度，无需 cron。默认关闭，按固定 UTC+8 每 15 秒检查一次。v0.16.0 以前，22:00 这一分钟未运行会错过当日报告。检查「最近投递」和审计，统计失败或超时不自动重发。
5. 回退前暂停日报并核对最近投递，停服务后恢复匹配的旧应用及数据库备份，检查节点和网关状态后启动。旧版没有实名登录和日报，恢复早期备份会丢失之后的本地变更及当日投递标记。再次升级时先核对群消息，避免重复投递。

## v0.3.0 节点状态与恢复

- 依赖 Python 自带的 sqlite3。安装前可用 `python3 -c "import sqlite3; print(sqlite3.sqlite_version)"` 验证。旧版直接上传签名包，首次启动自动创建 /var/lib/magpie-console/management.db，服务用户持有，权限 0600。无需新端口、数据库服务或 Docker 权限。每个受管节点分别升级，旧节点缺少新接口。
- SQLite 保存用户、绑定、自动暂停标记、重置保护时间和审计。订阅、原生密钥、原生限额、供应商、模型、分组与用量仍保存在 Magpie。无共享策略时，后台检查无需拉取用量。启用后每个已配置窗口每轮读取一次网关汇总，再核对密钥状态。
- 升级和迁移前备份节点配置、网关配置及数据库。可停服务复制数据库，或以有权限的账号用 Python sqlite3 的 Connection.backup 做在线备份。恢复时停止控制台，恢复与网关状态对应的数据库文件，核对属主和 0600 权限后启动。不要用另一节点的数据库覆盖本机。
- 回退到 v0.2.x 前，在 v0.3.0 先清除共享限额、恢复需要启用的用户，确认自动暂停标记已清空。旧版不会处理这些标记。已经写入 Magpie 的原生设置会保留，控制台回退不会回滚网关数据。若无法进入新版，按实际策略核对被暂停的密钥后逐项恢复。
- 启动后检查 health、用户页、审计与原有网关健康。保持反向代理覆盖 X-Real-IP，只允许受信任的本地代理访问控制台监听端口。数据库备份包含用户与来源信息，请按敏感数据保护。

## 受管升级服务初装

在受信任的构建机生成一次签名密钥，私钥留在源码目录外的受限目录。多个节点可以共用发布公钥。构建服务端仅使用公钥验签。

```sh
umask 077
openssl ecparam -name prime256v1 -genkey -noout -out ../signing.pem
openssl pkey -in ../signing.pem -pubout -out ../release.pem
python3 build.py
```

在目标机准备受信源码树、dist/console.pyz 和公钥 release.pem。在源码根目录以 root 完成初装。配置文件先保留一行空值 `PASSWORD_HASH=`，写好其他字段后，执行 `python3 -I deploy/configure.py --reset-admin /etc/magpie-console/console.env --lang zh` 设置密码，再启动安装。迁移与回退见[重置内置管理员密码](deployment.zh-CN.md#重置内置管理员密码)。每个节点使用独立的高熵随机密码。以下命令创建独立管理密钥，执行前确认 mc-control 名称可用。

```sh
umask 077
install -d -m 700 /etc/magpie-console
install -m 600 release.pem /etc/magpie-console/release.pem
docker exec magpie magpie gateway-key add mc-control > /etc/magpie-console/initial
docker exec magpie magpie gateway-key list
```

列出密钥后将 mc-control 的 ID 设为 CONTROL_ID。在仅发布到回环地址的 Docker 桥接环境，Magpie 将来自宿主机的连接识别为网络访问，需使用 any 级别。网关凭据具备管理权限，仅供该节点后端使用。

```sh
docker exec magpie magpie gateway-key admin "$CONTROL_ID" any
```

创建 /etc/magpie-console/console.env，每行 NAME=value，权限 0600。全部字段必填。

|字段|值|
|---|---|
|NODE_NAME|列表中的本机名称|
|ORIGIN|外部 HTTPS 源，例如 https://console.example.org，不带路径和尾斜线|
|PASSWORD_HASH|由配置工具生成的带盐密码记录，兼容旧版 SHA-256 摘要|
|PEER_TOKEN|节点间管理令牌，可用 python3 -c 'import secrets; print(secrets.token_urlsafe(36))' 生成|
|GATEWAY|http://127.0.0.1:3425|
|GATEWAY_KEY|initial 文件中的原生管理密钥，配置后清理临时副本|
|CONTROL_ID|前述密钥 ID|

```sh
bash deploy/install.sh
systemctl is-active magpie-console.service magpie-console-update.path
curl -f http://127.0.0.1:18425/magpie-console/health
```

备份虚拟主机配置，在对应 HTTPS server 块中加入 `include /opt/magpie-console/console.inc;`。运行 `openresty -t` 通过后运行 `systemctl reload openresty`。用浏览器登录，检查节点名称与订阅，退出后验证访问需重新登录。更换密码摘要或其他环境变量后重启 magpie-console.service，会话随之失效。

## 发布、升级与恢复

- 升级前确认没有处理中的请求，检查磁盘容量，将配置、卷、节点文件及密钥加密备份。活动卷的在线归档可能不一致，需要完整恢复点时在维护窗口做停写备份。
- 控制台应用版本由 app/VERSION 定义。修改后执行 `python3 build.py --key ../signing.pem`。将 dist/update.json 通过后台上传，或提供能直接返回 JSON 的 HTTPS 链接，最大 2 MiB。下载端不跟随重定向。签名覆盖整个 zipapp。安装只接受更高的三段数字版本，并校验重启后的版本。更新脚本和 systemd 单元属于宿主机部署文件，变化时单独评审和安装。
- 网关按官方版本拉取镜像，读取仓库摘要，先备份 compose.yaml 与配置卷到 /opt/magpie-console/backup-*，再替换镜像并仅重建 magpie。检查容器健康和目标版本。备份含凭据，仅供 root 使用，按存储策略定期清理。升级前确认两个版本兼容当前数据格式。
- 检查版本升级页、`systemctl status magpie-console-update.service`、`journalctl -u magpie-console-update.service` 及网关健康。升级失败时工作进程尝试恢复原应用或 Compose 文件。升级成功后保留上一版本，仅数据格式兼容时可在控制台直接回退。网关回退复用当前数据卷。若新版本执行了不兼容的迁移，应停服务，备份故障现场，再从匹配的完整备份还原卷与 Compose 文件。
- 控制台无法启动且数据库兼容时，将 /opt/magpie-console/previous.pyz 以 0644 权限恢复为 console.pyz 再重启 magpie-console.service。撤销整个部署时移除反代 include，测试并重载，停止并禁用 magpie-console-update.path 和 magpie-console.service，撤销专用管理密钥。
