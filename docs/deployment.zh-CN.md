# 安装 Magpie Console

[English](deployment.md) · 简体中文 · [使用说明](user-guide.zh-CN.md) · [中文首页](../README.zh-CN.md)

## 1. 准备

先运行 Magpie，在网关的密钥管理页面或命令行准备一把**专用管理密钥和对应 ID**。普通调用密钥无法管理网关。宿主机需有 Python 3.10+。请在可信源码目录的交互式终端运行安装器。

以下命令默认下载 main 分支。如需已发布版本，请从 [GitHub Releases](https://github.com/myradish/magpie-console/releases/latest) 下载。安装前核对 `app/VERSION`，main 文档可能包含正式版尚未提供的功能。

```sh
git clone https://github.com/myradish/magpie-console.git
cd magpie-console
```

## 2. 选择一条命令

| 环境 | 命令 |
| --- | --- |
| Docker 和 Compose 插件 | `bash install.sh --lang zh` |
| Linux、systemd、curl 和位于 `/usr/bin/python3` 的 Python 3.10+ | `sudo bash install.sh --systemd --lang zh` |

去掉 `--lang zh` 即使用英文提示。默认值与实际环境一致时，直接按回车即可。

| 提示 | 填写方式 |
| --- | --- |
| Docker 网络 | 选择 Magpie 所在的可信网络，默认 `magpie_default`。用 `docker network ls` 查看。远程 HTTPS 网关填 `-`。 |
| 控制台地址 | 本机或 SSH 访问直接回车。已有 HTTPS 代理时填小写地址，例如 `https://console.example.org`，省略路径、末尾斜杠和默认端口。 |
| 网关地址 | Docker 默认 `http://magpie:3425`，systemd 默认 `http://127.0.0.1:3425`。远程网关使用可信 HTTPS 地址。都不加 `/v1`。 |
| 节点名称 | 默认 `local`，多台机器建议分别命名。 |
| 管理密钥 | 先填 ID，再粘贴完整密钥。密钥不会显示。 |
| 管理员密码 | 为 `madmin` 设置 16 至 256 位独立随机密码，输入两次。 |

安装器会构建并启动服务，检查版本，通过只读接口核对网关管理权限和 ID，不打印密钥列表。请保护自动生成的 `console.env`，权限保持 600。同网络中的其他容器可访问控制台，请只接入可信网络。

## 3. 打开控制台

- **本机使用**。用 Chrome 等浏览器打开 [本机控制台](http://localhost:18425/magpie-console/)，保留地址中的 `localhost`。用 `madmin` 和刚设置的密码[登录](user-guide.zh-CN.md)。
- **远程服务器**。在自己的电脑运行下方命令，替换 SSH 用户和主机名。保持终端开启，访问上面的本机链接。不要把 18425 直接开放到公网。
- **已有 HTTPS 域名**。按下方代理步骤访问。安装器保留现有 DNS、证书、防火墙和代理配置。

```sh
ssh -N -L 127.0.0.1:18425:127.0.0.1:18425 user@server
```

### 使用已有 HTTPS 代理

为控制台准备独立 TLS 站点。Compose 部署先执行 `sudo install -D -m 0644 deploy/console.inc /opt/magpie-console/console.inc`。systemd 已自动复制片段。在同机 Nginx 的 HTTPS 站点 server 块中加入以下一行。

```nginx
include /opt/magpie-console/console.inc;
```

执行 `sudo nginx -t && sudo systemctl reload nginx`，然后用实际域名打开 `https://console.example.org/magpie-console/`。

## OIDC 部署

仅启用单点登录时需要此步骤。先确认密码登录正常，备份配置和状态，核对 HTTPS 站点与 ORIGIN 一致，保留内置管理员 madmin 应急入口。重启控制台后需重新登录。

**Compose** 在原项目目录执行 `WITH_SSO=1 docker compose up -d --build console`。后续重建也要保留此参数。

**systemd** 在可信源码目录执行以下命令。第一条需要系统 Python 提供 venv 和 ensurepip。已有专用虚拟环境时先确认该环境内有 pip，再跳过第一条。编辑前先核对已有的服务覆盖配置。

```sh
sudo /usr/bin/python3 -m venv /opt/magpie-console/venv
sudo /opt/magpie-console/venv/bin/python -m pip install -r requirements-sso.txt
sudo /opt/magpie-console/venv/bin/python -I -c 'import jwt, cryptography; print(jwt.__version__, cryptography.__version__)'
sudo systemctl edit magpie-console.service
```

标准安装使用以下服务覆盖配置。保留其他服务设置，自定义安装请核对路径。保存退出后执行下方命令。

```ini
[Service]
ExecStart=
ExecStart=/opt/magpie-console/venv/bin/python -I /opt/magpie-console/console.pyz
```

```sh
sudo systemctl daemon-reload
sudo systemctl restart magpie-console.service
sudo systemctl is-active magpie-console.service
curl -fsS http://127.0.0.1:18425/magpie-console/health
```

进入当前登录节点的[登录安全](user-guide.zh-CN.md#v0170-单点登录)。若仍提示依赖缺失，用 `systemctl show magpie-console.service -p ExecStart` 核对服务实际使用的 Python 和包版本。复制完整回调地址，测试连接后在另一个浏览器会话验证普通用户登录。验证成功前请保留管理员的密码登录方式。

## 排障与升级

| 现象 | 处理 |
| --- | --- |
| 找不到网络 | 核对 Magpie 服务名和实际网络名，容器中的回环地址指向容器自身。 |
| 服务未启动 | 检查 18425 是否被占用。使用 `docker compose ps`、`docker compose logs --tail=50 console` 或 `sudo journalctl -u magpie-console -n 50`。分享日志前脱敏。 |
| 网关检查失败 | 控制台可能已经启动。核对地址、管理密钥和 ID，应用配置后到「订阅账号」验证。 |
| 登录后退回登录页 | 核对地址、端口和 ORIGIN 是否一致。使用 SSH 隧道的 localhost 或独立 HTTPS 站点。 |
| 需要重试 | 重跑安装器会保留已生成配置。Compose 保留已有容器，systemd 检测到已有服务文件或安装目录会停止。请先备份并检查残留文件再重试。 |

**改配置**时，Compose 修改 `console.env` 后运行 `docker compose up -d --force-recreate console`。systemd 修改 `/etc/magpie-console/console.env` 后运行 `sudo systemctl restart magpie-console`。安装完成后将 systemd 的源码目录配置副本移到安全位置。

**升级前**停止写入，成套备份环境配置、网关、程序与状态。保留 Compose 的 `console-state` 卷或 systemd 的 `/var/lib/magpie-console`，包含 SQLite 和已有的 `backup.key`、`oidc.key`。禁止使用 `down -v` 升级。

- Compose 在原项目目录保留配置及网络，更新可信源码后执行 `docker compose up -d --build`。使用 OIDC 时按[上述步骤](#oidc-部署)保留构建参数。
- systemd 执行 `python3 -I build.py`，再用 `sudo install -m 0644 dist/console.pyz /opt/magpie-console/console.pyz` 替换程序并重启服务。
- 用 `curl -fsS http://127.0.0.1:18425/magpie-console/health` 核对版本，再验证登录、授权和密钥状态。失败时先限制访问，恢复同一快照后再开放。独立安装默认关闭网页升级。

更多内容见[手动部署、OIDC、签名升级及历史版本迁移](operations.zh-CN.md)。

**升级到 v0.18.0** 前暂停路由组写入并按上述步骤备份。先更新被管理节点的控制台，再更新入口。核实网关实际版本及状态文件或 `MAGPIE_VERSION` 的上报值。支持保护的目标控制台在网关上报正式版 0.1.7819 及以上的 0.1.x 且无待处理升级时开放基础路由组写入。旧节点或版本不明时仅查看。登录后逐节点核对路由成员状态、只读提示和操作入口。旧客户端编辑与删除须按 [API 指南](api-guide.md) 携带版本快照。无新增依赖或数据库迁移。回退按原快照恢复并暂停控制台路由编辑，旧版缺少保护。

**升级到 v0.17.0** 前备份配置、应用和节点状态。启动自动创建 oidc_settings、oidc_links、oidc_blocked 三张表。未使用 OIDC 时无需安装额外组件。启用前需在实际运行控制台的 Python 环境中安装 requirements-sso.txt，要求 PyJWT[crypto] 版本至少 2.10.1 且低于 3。参见 [Compose 和 systemd 部署步骤](#oidc-部署)。内网白名单和旧配置迁移见[运维说明](operations.zh-CN.md#v0170-身份限制和恢复)。

密钥文件 oidc.key 首次保存客户端密钥时生成，属主为服务用户，权限 0600。分开保护密钥和同一恢复点的数据库。网页策略备份不含 OIDC 设置、绑定或密码策略。回退旧代码可能恢复原环境配置和已禁用的密码登录。回退前限制外部访问，恢复配套快照并重新核对权限。

**升级到 v0.16.0** 前核对系统时钟、磁盘空间和飞书配置，避开发送和重试窗口。逐节点备份旧应用、配置、状态及 SQLite 一致性快照。先升级受管节点，再升级中心。启动自动补建 daily_options、daily_reports、daily_attempts 及索引，保留 deliveries。无新依赖。已有配置保留 22:00，新配置默认 22:05。已启用的日报默认将后续卡片明文保存在节点数据库，历史和诊断默认保留 90 天。长于保留期的历史会清理，请按敏感数据保护数据库和备份。旧节点不提供历史页。

核对 health、配置、历史及预览。暂停自动发送会取消待重试任务。回退前先暂停并核实群内投递，旧版忽略新增表且固定 22:00。保持数据库可保留当日去重记录。若需还原快照，停止服务并恢复同一时间点的程序、配置和数据库，核对之后的变更与投递记录，再启动并确认是否重新启用。参见[运维说明](operations.zh-CN.md)。

**升级到 v0.15.0** 时请逐台更新接受个人登录的控制台。个人限额由登录所在实例在服务端过滤。旧实例或回退版本仍可能在高级限额中返回上游账号标识，回退期间应限制个人访问。升级后逐台核对版本，并用模拟规则检查个人响应。无数据库迁移、新权限或后台联网任务。

**升级到 v0.14.0** 前核对 Magpie 原生密钥组和账号授权。沿用上述备份及升级步骤，所有节点的 Console 都更新后再修改共享设置，旧节点不具备这些保护。重启后核对密钥列表和授权异常。本次无数据库迁移。回退时保持暂停共享设置写入，按上述流程恢复原快照。

## 项目赞助显示

v0.13.0 随应用提供两张静态收款码，无额外依赖、迁移或服务器出站请求。默认显示。可在「关于项目」关闭，设置保存在状态目录的 `support-visible.json`，整机备份时一并保留。界面隐藏不能撤回源码或分发包中的公开图片。回退至旧版时该文件不生效。

## 重置内置管理员密码

从 v0.13.1 起，新装和重置使用 PBKDF2-HMAC-SHA256，每次随机生成 16 字节盐并迭代 60 万次。旧版 64 位小写十六进制 SHA-256 摘要仍可登录，升级不会自动更新配置。建议逐节点先升级程序，验证登录后再主动重置密码，完成迁移。

1. 保留运维终端，确认正在使用的配置路径。把旧程序和配置备份到项目目录之外的私有位置。配置权限保持 0600，不要同时编辑文件。
2. 在可信的新版源码目录，以文件所有者身份按部署方式选择一组命令。按提示输入两次新的独立随机密码。工具只替换唯一的 PASSWORD_HASH 配置项。不要把密码写入命令行。

   **Compose**

   ```sh
   python3 -I deploy/configure.py --reset-admin console.env --lang zh
   docker compose up -d --build --force-recreate console
   ```

   **systemd**

   ```sh
   sudo python3 -I deploy/configure.py --reset-admin /etc/magpie-console/console.env --lang zh
   sudo systemctl restart magpie-console.service
   ```

3. 检查 `/magpie-console/health`，用隐私窗口验证 `madmin` 新密码。重启会结束旧会话，原有二次验证仍生效。失败时恢复备份配置并重建容器或重启服务。降级到 v0.13.1 之前的版本时，必须同时恢复旧程序和兼容旧版的配置，尽快轮换恢复使用的旧密码。
