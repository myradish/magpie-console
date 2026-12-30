# 控制台 API 接入指南

适用于 v0.13.0 至 v0.18.0。HTTPS 基础路径为 /magpie-console/，接口与应用一起发布。本文为接入契约。控制台调用的上游协议见 [Magpie 管理接口](https://github.com/yetone/magpie/blob/main/docs/reference.md)。

v0.12.0 在浏览器本地切换界面语言。管理 API 的请求字段、状态码、返回值和错误原文保持不变。告警筛选等操作仍提交原始值。语言包通过浏览器导入，无需向 API 上传文件。文件格式见[语言包指南](language-packs.md)。

v0.12.1 的 alerts 返回中，新增的订阅及本期截止事件使用备注、账号标签、登录名依次填充 label，允许完整邮箱，缺失时退回编号。q 可按该名称查询。飞书仅在 includeDetails 开启时显示此名称，关闭时仍使用匿名引用。历史事件保持原值。

## 协议与身份

|方法与路径|身份|用途|
|---|---|---|
|GET /magpie-console/health|匿名|返回 version 字符串|
|POST /magpie-console/api|X-MC: 1 + mc_session|登录、本机、转发和节点管理|
|POST /magpie-console/api/peer|Authorization: Bearer 加目标节点 PEER_TOKEN|服务器间调用目标本机操作，拒绝携带 Origin 的请求|

请求 Body 为 application/json 对象，op 为必填字符串，args 为参数对象，node 为可选节点 ID，默认 local。分步密码登录使用 login-start，同时传 args.name 和 args.password。v0.7.1 起内置管理员传 `madmin` 和原密码，省略或留空用户名返回 401。新建或修改实名用户时占用该保留名返回 409，名称不区分英文大小写。浏览器提交的 Origin 必须与配置相同。完成全部验证后返回 Secure、HttpOnly、SameSite=Strict 的 8 小时会话 cookie，退出使用 logout。重启后重新登录。节点令牌仅保存在受信任的服务端。

```sh
MC_BASE=https://console.example.org/magpie-console
curl -fsS "$MC_BASE/health"
curl -fsS -H "Authorization: Bearer $PEER_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"op":"subscriptions"}' "$MC_BASE/api/peer"
curl -fsS -H "Authorization: Bearer $PEER_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"op":"usage","args":{"period":"7d","offset":0}}' "$MC_BASE/api/peer"
```

## v0.13.0 本机赞助入口

- 登录后调用 `me` 新增布尔字段 `supportVisible`，缺省配置为开启。旧节点可能不返回此字段。
- 管理员通过本机 `POST /magpie-console/api` 发送 `{"op":"support-visibility","node":"local","args":{"visible":false}}`，返回 `{"supportVisible":false}`。改为 `true` 可重新显示。操作幂等并写入审计，只影响当前实例。需要与其他管理操作相同的会话和来源校验，不能经节点令牌操作。
- 未登录返回 401，用户、组管理员和非本机目标返回 403，缺少字段、非布尔值或多余参数返回 400。
- `GET /magpie-console/wxpay.png` 和 `GET /magpie-console/alipay.png` 为随应用打包的公开静态图片，启用时返回 `image/png`，关闭时返回 404。控制台仅在登录后主动打开赞助对话框时加载图片。

## v0.11.0 分步登录与组内密钥

### 密码登录

以下请求发送到本机 /api。先提交用户名和密码。

```json
{"op":"login-start","args":{"name":"example-user","password":"<本地密码>"}}
```

- HTTP 200 且正文为 `{}` 表示登录完成，同时设置 mc_session。若正文为 `{"ticket":"<临时票据>"}`，仅密码通过，未签发会话。此时才显示动态口令输入框。
- 在同一节点和来源 IP 下于 120 秒内提交以下请求。otp 为六位数字字符串，保留前导零。成功时设置会话并消费票据，正文为 `{}`。

```json
{"op":"login-otp","args":{"ticket":"<临时票据>","otp":"012345"}}
```

- 401 表示密码错误、账号停用或口令无效。口令错误可以在原票据有效期内重试。403 表示票据无效、过期、已消费、来源或账号安全设置变化，需重新开始。429 表示限流。票据仅存于内存，不可作为会话或 OIDC 票据。不要记录请求正文或返回票据。
- 原 login 继续支持同时提交密码及必要的 otp。SSO 沿用 oidc-finish 和 oidc-otp。

### 组管理员创建调用密钥

```json
{"op":"managed-add-key","node":"local","args":{"name":"Dev CLI","groupId":"group-a"}}
```

- 仅本节点 group_admin 浏览器会话可用。name 为 1 至 64 个可见字符。groupId 取自 managed-groups 的 groups[].id，不加 @。仅管理一个组时可省略。禁止传 userId、accounts、models、权限等额外字段。管理员仍使用 add-key。
- 成功返回 `{"id":"<密钥ID>","groupId":"group-a","off":false,"secret":"<仅本次返回>"}`。off 为 true 表示策略暂停。服务端固定所属用户和单个账号组，校验用户范围、独享及配额。管理员 keys 返回 fixedGroup 原生组 ID，个人 personal 的 keys[].scope 标注固定组。accounts-key 不能修改此类密钥。
- 400 表示名称等参数无效，401 表示会话失效，403 表示权限不足、组选择不合法或附带额外字段，409 表示空组、组失效或授权冲突。网关写入或回读失败时不返回 secret。遇到 502 或超时，先核对网关与审计，禁止自动重发创建请求。无法辨认新增项时可能留有未交付的只读密钥，请管理员核对后清理。
- 成功审计 managed-add-key 记录密钥 ID、所属用户 ID 和组 ID。清理异常另记 managed-key-cleanup。撤权触发同步暂停，恢复同组授权后仍执行原有配额和手动停用限制。

## v0.10.0 组管理员

- users 新增顶层 groupAdminSupport 和每位用户的 managedGroups，后者为原生账号组 ID 数组。me.role 新增 group_admin。访问管理界面前必须按角色判定权限。
- 管理员使用 configure-login 设置角色。group_admin 必须提交非空 managedGroups，使用 groups 接口返回的原生 ID，不加 @。重复项去重，格式错误或空组列表返回 400，已失效的组返回 409。其余角色不接受非空管理组列表。新角色、密码和组列表在同一事务中保存，旧会话失效。本人修改密码保留原组，降级、升级为管理员、关闭登录和删除用户均移除关联。仍有管理授权时 remove-group 返回 409。
- managed-groups 仅供组管理员在登录节点通过浏览器会话调用。args 必须为空，不允许指定目标用户、组或远端节点。普通用户和跨节点请求返回 403，过期会话返回 401。管理员沿用原有 groups 和 subscriptions。未新增 peer 查询个人管理范围的能力。

```json
{"op":"configure-login","args":{"id":"existing-user-id","role":"group_admin","managedGroups":["group-a","group-b"]}}
```

上述示例用于已有密码的用户。组管理员的查询为

```json
{"op":"managed-groups","node":"local","args":{}}
```

响应顶层 groups 为授权组数组，subscriptions 为跨组去重订阅数量，missing 为失效管理组数。每个组包含 id（自 v0.11.0 起）、name、members、budgets 和 subscriptions 数组。成员数包含非订阅上游。订阅按成员 pin 在服务端精确匹配，只返回脱敏名称、供应商、套餐、开关、读取状态、余额、采样和截止时间、windows 与可选 resets。窗口含 name、used、remaining、resetsAt，重置信息可含 count、until、byWindow、weekly、fiveHour。未返回的次数不能作为零处理。

该接口不返回原始账号、pin、管理员备注、重置凭据、其他用户或 Key。组管理员仍可访问本人的 personal 和安全接口，无权调用 codex-reset、refresh、group-usage、subscriptions 等管理接口。

## v0.9.0 新增与变更

单次 JSON 请求不超过 2 MiB。IP 白名单覆盖两种 POST 入口。登录凭据和安全操作只提交给本机 /api，避免在日志中保存请求、凭据或返回的绑定密钥。

|本机 op|args 与返回|
|---|---|
|auth-options|免登录，返回 sso 布尔值。v0.17.0 启用时额外返回 label，留空用默认文案。缺少可选依赖时 oidc-start 返回 503|
|login|name、password，已绑定时加六位字符串 otp。凭据校验同一 IP 在 300 秒内失败 8 次后限流，登录成功清零|
|oidc-start|免登录，返回 url、proof。当前标签页保留 proof 后跳转。授权码使用 PKCE S256|
|oidc-finish|传回调中的 code、state 和原 proof。state 五分钟内一次有效。验证通过签发会话，已绑定动态口令则仅返回 ticket|
|oidc-otp|传 ticket、proof、otp，票据两分钟内一次有效。通过后签发本地会话|
|security|返回 factor、sso、sessions，v0.17.0 增加 passwordDisabled。管理角色额外返回 networks，可查看全节点会话。会话 id 仅用于撤销|
|revoke-session|传可见的其他会话 id。当前会话使用 logout|
|password|实名用户传 password、newPassword，已绑定时加 otp。新密码至少 12 位，成功后全端重新登录|
|factor-start|传 password，返回 secret、ticket。只在绑定时显示密钥|
|factor-enable / factor-disable|传 password 和 otp，开启时额外传同一会话的 ticket。TOTP 为 6 位、30 秒周期，允许相邻一步且拒绝重放，变更后撤销其他会话|
|personal|profile 增加 scope、remaining、recoverBy，按窗口返回剩余指标和预计恢复 Unix 秒数。keys 可含 scope、hold、counters。无法安全归属时省略计数|

首次网页保存之前，SSO 根据 OIDC_USERS 映射稳定 sub。已有用户须启用并具有登录权限，角色以本地记录为准。安全设置连续确认失败五次后需重新登录。

### v0.18.0 路由组保护

- 仅管理员及受信任的节点端可用。先查目标节点 `info.routeGuard`。只有明确为 true 才启用路由写入。旧节点、未知版本、预发布、低于 0.1.7819 或非 0.1.x、升级中按只读处理。通过入口写旧节点会被拒绝，旧节点本身需独立更新。
- `routes` 返回的每个对象保留 `id / name / ref / ready / routing / members` 等字段，新增可选 `disabled` 和数组 `off / ruleOnly / ruleTargets / protectedMembers`，依次表示停用、规则限定、规则引用和不可移除的成员。手动模式不执行规则限定。另含布尔 `editable / deletable` 和节点相关的不透明字符串 `revision`。旧响应缺失字段时不推断可写。规则条件、密钥及账号绑定内容不下发。
- `save-route` 新建传 `{"create":true,"id":"demo","name":"Demo","members":["provider/model"]}`。新 ID 为小写字母开头，后续小写字母、数字、下划线或短横线，最多 64 个字符。新增成员须属于该节点模型目录，不接受嵌套组。更新要求 editable，传 id、name、完整 members 和 `expected`，其值原样取自同节点本组最新的 revision。保留受保护成员、现有相对顺序与至少一个常规成员，新成员放在末尾。仅改名时控制台省略上游 members。删除要求 deletable，`remove-route` 传 id 和 expected。
- 成功返回空对象。参数错误为 400。能力不足、快照冲突、保护限制或提交后核对失败为 409。上游读取失败可返回 502，跨节点转发可能将目标错误包装为 502。超时或结果不明时重新读取并核对，不自动重试。快照检查与写后核对不能消除 Magpie 原生编辑器并发写入的风险。

### v0.17.0 OIDC 管理

四个接口只接受本机管理员浏览器会话，node 为 local。拒绝 peer 或跨节点操作。写入时提供当前管理员 password。不要记录凭据、票据、授权码、身份声明或请求正文。

|op|输入和返回|
|---|---|
|oidc-settings|无参数。返回当前设置、revision、hasSecret、redirect、discovery、diagnostic 和 users。revision 为 env 表示还未使用网页配置。用户条目带 id、name、enabled、role、loginRevision、subject、email、hasPassword、passwordDisabled。无客户端密钥原文|
|oidc-test|传完整候选配置与 revision。无需 password 或 secret。仅读取发现文档与 JWKS。成功返回 keyCount 和 redirect。不会校验真实登录、保存配置或改动用户|
|oidc-save|传完整候选配置、revision、password。替换密钥时增加 secret。更换旧 Issuer 或客户端时需 confirmReset=true 并重新设置密钥策略。启用前强制执行连接检查。成功结束本机 SSO 会话|
|oidc-bind|传 revision、id、loginRevision、subject、email、布尔型 passwordDisabled 和 password。清空 subject 解除绑定，清空 email 取消邮箱登记。绑定变更撤销该用户全部会话。恢复密码登录需已有密码|

候选配置包含布尔型 enabled、matchEmail、createUser，字符串 label、issuer、client、scopes、domains、orgClaim、organizations 和 secretMode。secretMode 取 keep、replace 或 clear。scopes 以空格分隔且必须含 openid。domains 和 organizations 使用逗号分隔。启用邮箱策略或自动开户需要 email 范围。只有已验证邮箱可以自动绑定普通用户，自动开户还需域名或组织限制。首次保存采用相同平台和客户端时导入原环境映射。

写入成功返回空对象，当前会话被撤销时返回 relogin=true。版本冲突返回 409，先重新读取再核对。依赖缺失返回 503，证书、发现文档和公钥获取失败返回 502。审计记录 oidc-test、oidc-save、oidc-bind、oidc-match、oidc-create 和 sso-login。登录失败只记录所处阶段。

### 节点管理操作

以下操作要求管理员会话或目标节点 peer 凭据。

|管理 op|args 与返回|
|---|---|
|live|返回 at、concurrency、active、calls、errors 和近 5 分钟最多 50 行 rows|
|costs|period 为 today、7d 或 30d。返回 total、series、users、subscriptions、models、unpriced、missing。CSV 在浏览器生成|
|pools|返回 groups 和 warning，各项含 budgets，可含 used、reason、at|
|pool-limit|传组 id、window、calls、tokens、cost 和 expected。expected 为原组完整 budgets。窗口用 5h、24h、7d。省略或零值移除该指标。返回 errors、warning|
|advice / apply-route|advice 返回含 id、groupId、before、after、reason 的建议列表。提交供应商 id 和完整建议作为 expected。按供应商写入并回读，支持能力不足时拒绝|
|fleet|返回单节点 users 和资源数量，前端汇总|
|fleet-preview / fleet-apply|按节点传 name 和 action，支持 create、enable、disable、limit。limit 另传 window 及指标。预览返回 before、after、expected。执行须附该节点预览摘要，节点或用户变化时返回 409|
|backup|返回 body、signature。网页导出检查 1,800,000 字节上限。签名使用节点 backup.key|
|restore-preview / restore|传 package 为完整导出对象。预览返回 at、users、keys、tables、expected。确认时追加 expected。冲突返回 409，成功检查 errors 和 warning|

info 新增 externalUpdates，启用外部维护的部署拒绝 upgrade、rollback 和 install。策略同步警告表示需要核对实际网关状态，勿盲目重放写请求。

## 操作

以下操作名称区分大小写。成功返回 HTTP 200 的 JSON，写入操作通常返回空对象。可选的上游字段可能缺失。

|op|args 与含义|返回|
|---|---|---|
|nodes|仅会话|节点数组，id、name、url|
|add-node / remove-node|仅会话。新增需 name、url、token，移除需 id|空对象|
|info|无|version、magpie、identity、pending、message、updated 秒级时间戳及可回退标志 previousConsole、previousMagpie|
|subscriptions / refresh|读取缓存 / 要求刷新|账号数组，含 provider、pin、user、plan、on、balance、until、readAt、lastServedAt、issue、windows。窗口含 name、used、remaining 百分比和 resetsAt。时间为 RFC 3339|
|history|provider、user|每条含 name 和 points，点含 at 和 left|
|enable / disable / alias|pin，设置备注另传 name，空串清除|空对象|
|signin|agent 可选 codex、claude、copilot、gemini、antigravity，默认 codex|id、state、url、code、pasteCallback、pasteCode|
|check-signin / callback / cancel|id，回调另传 url|检查返回授权状态，其他返回空对象。等待 done、failed 或 canceled|
|keys|无|密钥数组，含 id、name、masked 和可选 off、admin、readOnly|
|add-key / rename-key|新建需 name、userId，改名需 id、name|新建返回一次性 secret|
|on-key / off-key / rotate-key / remove-key|id|轮换返回一次性 secret|
|concurrency|无|requests、waiting、tools|
|usage|period 可为 today、7d、30d，offset 从 0 起，每页 25，q、account、model、callerKey、failed 可选，failed 使用字符串 1 筛选失败|total、calls、errors、input、output、cache_read、cache_write、series、rows、model、callerKey、agent。明细含 t、model、in、out、ms、status 等|
|latest|无|官方 Magpie version|
|upgrade|version 三段数字，可带 v|pending 为真，轮询 info|
|install|url 为 HTTPS 直链或 package 为含 Base64 payload 和 signature 的签名对象|同上|
|rollback|target 为 magpie 或 console|同上|

## v0.3.0 管理接口

所有功能按 node 选择目标节点。需要管理员会话或目标节点的 peer 令牌。v0.4.0 起用量用户可单独开通登录。涉及用户的写入若附带 warning，表示配置已经保存，网关同步需重试。除特别注明外，变更成功返回空对象或对象 ID。

|op|args 与返回|
|---|---|
|users|返回 users、checked 秒级时间戳、error。每位用户含 id、name、note、enabled、keys、budgets、used、holds|
|create-user / edit-user|name、可选 note，编辑另需 id，返回 id|
|delete-user / disable-user / enable-user|id，删除用户时仍有网关密钥则返回 409，可改用停用|
|user-limit|id、window 为 5h / 24h / 7d、calls、tokens、cost。覆盖此滚动窗口，0 或省略清除该项|
|keys / add-key / assign-key|查询新增字段 userId、userName、hold、limit、moreLimits、usedAll 等。新建必传 name 和 userId，选传布尔 readOnly，返回 id 和 secret。首次分配传 id 和 userId，空值或无效用户返回 400，禁止改绑|
|limit-key / reset-limit-key|id、index 从 0 起、expected 为当前 limit（存在时）和 moreLimits 顺序组成的数组。设置另传 window、tokens、cost、布尔 cacheReads，index 等于数组长度表示追加。删除传 remove=true。重置只作用于所选规则。旧快照返回 409|
|models-key / accounts-key / mcp-key|id、values 字符串数组，账号范围传空数组时继承用户规则，其余空数组解除对应限制。模型、账号及组的 ID 见 catalog，账号组写入须加 @ 前缀，MCP 填服务或服务/工具|
|access-key / quotas-key|id、布尔 enabled，分别控制只读和上游额度查询|
|concurrency-key / sessions-key|id、limit，0 不限，并发另可传布尔 noQueue|
|usage|另支持 period 为 last:5h、last:24h、last:168h，userId、callerKey、provider、agent 等可组合。管理侧按固定归属汇总网关历史，行按时间倒序，total 为明细条数，calls 为计量调用数，重试可能产生多行。cost 为估算美元，unpriced 为未定价数量。rows 增加 userName、callerKeyId、cost、priced、reasoning、ttft_ms 等|
|audit|可选 q、action、ip、actor（admin / user:用户名 / peer / system）、status、failed 字符串 1、from / to 秒级时间戳、offset。返回 total 和按 seq 倒序的 rows，每页 25 条，含 seq、at、actor、ip、node、action、target、status|
|subscription-stats|pin。返回 5H、7D 两个滚动统计对象|
|codex-reset|先读 subscriptions 的 resets.count、pin、stamp，明确确认后提交 pin、confirm（同 pin）、stamp。仅支持有可用次数的 Codex，重新核对，成功返回 code=reset 和 windows。每账号 60 秒内拒绝重复提交，超时先核对，禁止自动重试|
|accountcap / accountweight / accountconcurrency|pin、value。使用百分比为 0 至 99.9，权重和并发为 0 至 1000，并发空串继承|
|accountmodels|pin、values 为本供应商模型 ID 数组，空数组恢复全部|
|providers / catalog|前者返回 providers、presets，含模型和脱敏 keyList。后者返回 models、accounts、groups 三个可授权目录|
|add-provider|id、name、key、models 数组，另选 preset 或 protocol 与 HTTPS base。协议为 chat、responses、anthropic、gemini|
|provider-add-key / provider-route|id，追加传 name、key。路由传 routing，支持空串、order、rotate、usage、pace、weight、fast、drain、pace-drain、free，另见 v0.5.0 能力检查|
|provider-on / provider-off / provider-models|id，启用、停用、重新拉取模型|
|model-name|供应商 id、model、name，空名恢复默认|
|up-on / up-off / up-use / up-remove / up-rename / up-weight|供应商 id、ref 为 keyList 中的 id，改名另传 name，权重另传 weight|
|groups / save-group / remove-group|查询返回账号组数组。保存传 name、accounts 数组，更新或删除传 id|
|routes / save-route / remove-route|查询返回路由组数组。保存传 id、name、members 模型 ID 数组，新建加 create=true，v0.18.0 起修改与删除须传 id 和 expected，见路由组保护|

查询目标用户的滚动统计示例。先向 users 查询 id 后设置 MC_USER，MC_BASE 和 PEER_TOKEN 见上文。

```sh
curl -fsS -H "Authorization: Bearer $PEER_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"op":"users"}' "$MC_BASE/api/peer"
curl -fsS -H "Authorization: Bearer $PEER_TOKEN" \
  -H 'Content-Type: application/json' \
  -d "{\"op\":\"usage\",\"args\":{\"userId\":\"$MC_USER\",\"period\":\"last:24h\"}}" "$MC_BASE/api/peer"
```

共享限额按同节点固定归属汇总全部密钥，含已删除密钥在滚动窗口内仍可查的历史，Token 含输入、输出和缓存写入，费用不含未定价调用。设置后立即尝试同步，后台每次检查后等待 15 秒。同步失败、请求在途或服务停机时可能超额。密钥限额由网关按原生固定周期执行。

### v0.16.0 日报历史与投递

沿用 POST /magpie-console/api 的管理员会话、同源校验及节点选择，受信任的 peer 可调用。普通用户和组管理员禁止访问。旧节点没有 daily.options，沿用原配置和预览。所有 day、from、to 为北京时间 YYYY-MM-DD。时间戳按 Unix 秒，elapsed 为毫秒。

|op|args 与返回|
|---|---|
|daily / save-daily|daily 增加 options。保存时与 enabled 同层传 sendAt（HH:mm）、keepDays（整数 1 至 365）、archive 和 retry（布尔）、intervals（1 至 5 个 1 至 60 的整数分钟，每项一次重试）及 revision（建议回传，过期 409）。省略选项沿用原值。存量 22:00，新配置 22:05，默认存档及重试开启、90 天、间隔 [1,3,10]。保存取消待重试任务|
|daily-history|可选 from、to（均含边界）、status（空、sent、issue、retry、stats）、offset（默认 0）。issue 匹配全部未成功。返回 total、recent 的近 30 天 total 和 sent、rows 每页最多 25 项，按日期倒序。每行含 day、at、status、attempts、archived、due。旧记录 attempts 为空|
|daily-detail|必填 day。返回该行及 card（未保存为 null）、log（at、source、status、code、reason、elapsed）、canResend、canRegenerate、revision。原文可能包含敏感用量，仅供管理员下载。未知日期 404|
|daily-test|传最新 revision、confirm=true。发送固定测试文本，不占用日报日期|
|daily-resend / daily-regenerate|传 day、详情的 attempts、revision、confirm=true。按 canResend 补发原文或在统计失败后 30 分钟内按当前时间重新生成并发送。配置、尝试次数、明细授权或目标不匹配时返回 409。人工补发不自动重试|

发送成功返回 status，补发和重新生成还返回 code 和 reason。无效字段 400，未确认或失败 502。不要因 502 或超时直接重放请求，先查详情。仅明确限流、DNS 及连接拒绝可按存档重试。dashboard 新增 dailyWarning（最近异常的 day、status 或 null）。alerts 新增 dailyEvents 标志及「日报投递」类型，通知只在站内记录。历史查询示例使用当前登录节点。

```json
{"op":"daily-history","node":"local","args":{"status":"issue","offset":0}}
```

### v0.15.0 个人限额与节点提示

- `personal` 的 `keys[].limit` 和 `keys[].moreLimits[]` 仅保留有效的 `period`、数值字段 `hours / days / tokens / cost / usedPct` 及布尔字段 `cacheReads`。原生模型限定非空时增加 `modelScoped: true`。不返回原始模型清单、订阅标识、窗口名、月重置对象及其他元数据。读取方应容忍空对象，按主规则再附加规则的原顺序与可用的 `counters` 对齐。缺少周期或计数表示未知。
- 管理员 `keys` 仍使用完整规则。升级页复用目标节点 `info.magpie` 与管理员手动发起的 `latest`。轮换对话框先读取 `info`，确认后才向同一节点提交 `rotate-key`。这三个操作的参数、权限和响应格式不变。

### v0.14.0 原生密钥保护

- 管理员查询 `keys` 可收到可选字段 `group`，表示 Magpie 原生密钥组，和固定账号组 fixedGroup 无关。非空时，limit-key（包括删除）、models-key、accounts-key、mcp-key、concurrency-key、sessions-key、quotas-key、access-key 和 routing-key 返回 409。reset-limit-key 保留。scope-preview 和 scope-save 对需要改写组内密钥账号范围的请求返回 409。检测到与期望账号范围不一致时后台暂停受影响的密钥，管理员应检查授权错误。
- limit-key 的 cost 为非负美元金额，正数最小 0.0001，最多四位有效小数。小于最小单位或精度不符返回 400。零或留空表示不限制费用，须另有正数 tokens。此精度要求不影响 user-limit 或 pool-limit。替换现有规则仅支持普通 5h、24h、7d。模型限定、跟随账号窗口及其他高级字段受保护，替换返回 409。独立密钥仍支持按原快照删除或重置。
- 新建或修改规则时写后重新读取 keys。提交后若回读值不同返回 409，无法回读或规则缺失返回 502，消息中包含“已提交”。刷新确认后再操作，不能自动重发。写前快照冲突仍返回 409。成功返回空对象。多节点以执行操作的目标 Console 版本为准。

## v0.4.0 个人账户与统计

登录、退出、me 和 personal 使用当前控制台的浏览器会话。普通用户可查看本人身份及用量、管理本人登录安全、退出。组管理员可额外查询 managed-groups 及调用 managed-add-key。其他管理操作要求管理员权限，节点级管理操作也可通过受信任的 peer 令牌调用。管理员可管理远端节点，个人查询只访问登录所在节点。

|op|参数|响应与限制|
|---|---|---|
|me|无|id、name、role、version。内置管理员 id 为空，name 为 madmin，role 为 admin，审计 actor 保持 admin|
|users|无|role 取 disabled、user、group_admin 或 admin，managedGroups 为管理组列表|
|configure-login|id、role、可选 password，组管理员另传 managedGroups|成功返回空对象，若附带 warning 请检查组密钥暂停或恢复结果。首次开通登录需 12 至 256 位密码，已有密码可留空保留。disabled 删除登录凭据并保留用量用户。变更登录、资料或启停状态后旧会话失效|
|personal|可选 period 同 usage，默认 today。可选 callerKey、model、failed、offset，偏移 0 至 10000|profile 含 name、budgets、可安全展示的 used。keys 只含本人非管理密钥、掩码、权限与规则等信息，since 为可查起点的毫秒时间戳。usage 含每页 25 条的 rows、模型、密钥、趋势及统计。请求他人 Key、远端节点或传 userId 返回 403。查询期间绑定变化返回 409|
|dashboard|period 默认 last:24h，另支持 last:1h、today、7d、30d、last:5h、last:168h|today、lifetime、selected、series、models、ranking、active、users、added、keys、enabled、rpm、tpm、sample。累计缓存 60 秒，读取失败为 null。延迟与错误码来自最近至多 100 条样本。完整概览另读 subscriptions 和 concurrency|
|daily|无|configured、enabled、signed 和 last。last 为空或含 day、at 秒级时间戳、status。不回传 Webhook 或签名密钥|
|save-daily|enabled 布尔值、首次必填 hook、可选 secret。clearSecret 为 true 且不传新密钥时清除签名。remove 为 true 删除配置|空对象。只允许飞书自定义机器人 HTTPS 地址。地址留空保留，地址不变时密钥留空沿用。换地址需重新提供签名密钥|
|preview-daily|无|text 为当前节点近 24 小时日报，不触发发送|

个人用量在网关查询时逐把限制时间范围，然后合并分页。只读可确认的绑定期，存量绑定从升级时算起。共享限额若没有安全可用的计数，used 会省略该周期，不能将缺失解释为零。网关密钥完整值仍只随 add-key 或 rotate-key 的 secret 返回。复制由浏览器在一次性弹窗内完成，不新增读取凭据的接口。

日报按节点和北京时间日期去重，默认关闭。v0.16.0 前固定 22:00 且无自动重试。新版规则见本页日报历史一节。审计动作名为 daily-delivery。下例为浏览器已登录并打开控制台时的同源请求，普通用户可执行。

```js
const response = await fetch("api", {
  method: "POST",
  headers: {"Content-Type": "application/json", "X-MC": "1"},
  body: JSON.stringify({op: "personal", args: {period: "last:24h", offset: 0}})
})
const data = await response.json()
if (!response.ok) throw new Error(data.error)
console.log(data.usage.calls ?? 0)
```

## v0.8.x 飞书告警和日报

- 管理员调用 `daily` 增加数值 `userTop=5`。旧节点可能缺失。`preview-daily` 仍返回 `{card,text}`，卡片新增 `table` 元素，按 `columns[].name` 读取 `rows[]`。字段按节点数据生成，请勿依赖列位置。v0.8.1 起订阅表按可见账号窗口动态生成列，如 5H 剩余、5H 重置、7D 剩余和 7D 重置。详细模式将账号调用统计与订阅快照合并，用户按费用、模型按 Token 取前五。
- 告警与恢复通过与日报相同的 `msg_type=interactive` 结构投递。保留原签名、独立通知及恢复开关。显示名和明细权限沿用日报设置。告警可能分卡，每张卡单独判定投递结果，超时不自动重发。旧版文本告警说明仅适用于此前版本。
- `alerts` 中 `detail` 可能包含换行。订阅对象优先展示备注，否则使用编号。历史数据保持原样。

## v0.8.2 用户订阅授权

仅管理员及已认证的 peer 可调用，本机与远程节点的用户、账号组和 Key ID 分别独立。以 users 返回的 scopeSupport 判断支持情况。users 新增用户级 scope 和顶层 scopeErrors，keys 视情况返回 scope、ownAccounts、scopeError。模型范围和账号范围同时生效。

|操作|args|返回及行为|
|---|---|---|
|scope-view|空对象|revision、users、keys、rules、overrides、errors、groups、accounts 和 subscriptions。keys 仅含普通 Key 的脱敏数据|
|scope-preview|users 为用户 ID 数组，mode 为 allow 或 all，refs 为数组。可选 revision、布尔值 inherit 和 exclusive|只读，返回 expected、users、previous、changes、pins、exclusive。changes 给出每把 Key 的 before、after 和 off|
|scope-save|原样提交预览参数并加上 expected|提交目标规则并同步，返回预览及 errors、warning。需检查部分失败。expected 前 16 位为审计 batchId|
|scope-sync|空对象|立即重试授权和配额同步，返回 errors 和 warning|
|group-usage|id 为原生组 ID，period 默认 last:24h，也可用 last:5h 和 last:168h|按当前成员汇总所有来源。accounts 按账号 ID 索引，未知为 null。totals 仅含能匹配的数据，missing 为缺失数|

allow 要求非空 refs。账号从 accounts 取完整 id，引用组时将 groups 的 id 加上 @ 前缀。all 必须传空数组，恢复单 Key 自身范围。inherit=true 明确清除单 Key 的额外限制，仅可用于 allow。exclusive=true 限一个用户、一个指定订阅。预览过期、引用失效、模型不兼容或独享冲突返回 409。模型白名单仅接受范围内的已知供应商模型或同供应商的通配形式。已有更窄的 Key 范围默认保留。alerts 可按 kind=授权 查询站内变更异常和恢复。

以下请求仅预览。调用方需用目标节点的实际 ID 替换示例值，建议同时传入 scope-view 的 revision。

```json
{"op":"scope-preview","node":"local","args":{"users":["uid1","uid2"],"mode":"allow","refs":["@groupId","provider/accountId"],"inherit":false,"exclusive":false}}
```


## v0.7.0 告警历史、批次和日报范围

以下操作仅供管理员或受信任节点使用。分页偏移从 0 开始，时间为 Unix 秒，起止均包含。旧节点可能忽略扩展字段，按下表的响应判断能力。

|操作|新增参数|返回和行为|
|---|---|---|
|alerts|可选 q 匹配对象或详情，kind 为用户、密钥、订阅、本期截止或同步，active 为 1 告警或 0 恢复，sent 为站内、已通知或通知未确认，from、to、offset、limit（1 至 100，默认 100）|在保留的 1000 条中按 seq 倒序筛选。新增 total 为匹配条数，raised 为其中告警条数，total 减 raised 为恢复条数。旧节点没有 total|
|save-alerts|完整配置另可传 deadlineDays 整数 0 至 30，省略保留|默认 0 关闭。启用后按订阅 until 时间提前指定天数提醒，独立于 subscription。时间缺失或无时区跳过。alerts.config.deadlineDays 返回设置|
|audit|可选 batchId，16 至 32 位小写十六进制，匹配完整批次。可叠加 actor、ip、failed 等原条件|支持的节点返回 batchFilter=true。v0.8.2 起批次筛选还包括 scope-change、scope-save。无效 ID 返回 400|
|daily / save-daily / preview-daily|daily 返回 includeDetails 布尔值，另两项可传同名布尔值。省略使用已保存配置|默认 false 只含汇总及模型榜。true 加入订阅明细和用户榜。预览不保存。更换机器人会清除授权，同时要求开启明细返回 400。删除机器人时清除明细设置|

在已登录的同源管理员页面检索最近一天的截止告警，不会触发采样和通知。

```js
const result = await fetch("api", {
  method: "POST",
  headers: {"Content-Type":"application/json", "X-MC":"1"},
  body: JSON.stringify({op:"alerts", args:{
    kind:"本期截止", active:1, from:Math.floor(Date.now()/1000)-86400, limit:25
  }})
})
const historyData = await result.json()
if (!result.ok) throw new Error(historyData.error)
if (historyData.total == null) throw new Error("目标节点不支持历史筛选")
console.log(historyData.total)
```

## v0.6.0 飞书卡片

- 管理员调用 `daily` 新增返回 `displayName`。空字符串表示隐藏节点名，旧版节点不返回此字段。登录、权限与原有 Webhook 字段不变。
- `save-daily` 可加 `displayName`，最多 32 个可见字符。省略保留，空串清除。删除配置同时删除显示名。该值只影响卡片标题，不修改节点名和告警内容。
- `preview-daily` 可传临时 `displayName`。返回 `{card, text}`，card 是投递时使用的飞书卡片对象，text 保留纯文本兼容预览。此调用不会保存设置、发送或占用当日投递记录。旧节点继续返回原始 text。
- 定时任务以 `msg_type=interactive` 和 `card` 发送日报，签名按既有配置添加。完整卡片依次展示近 24 小时汇总、订阅快照、按 Token 降序的用户前十和模型前五。上榜用户名及订阅备注对群成员可见。独立的异常告警继续使用文本。

管理员预览请求示例（POST /magpie-console/api）

```json
{"op":"preview-daily","node":"local","args":{"displayName":"研发团队"}}
```

菜单分组和主题切换均在浏览器内处理，无新增服务端接口。

## v0.5.0 固定归属与管理操作

需要目标节点管理权限。先读取 info。fixedOwners 为 true 表示启用固定归属，features 为当前支持的高级操作名数组。新控制台向缺少 fixedOwners 的旧节点转发 add-key、assign-key、remove-key、user-limit、batch 时返回 409。普通用户仍通过 personal 查询。

- assign-key 给原用户重复分配可安全重试，改绑返回 409。禁止通过改名、轮换、启停等操作附带 userId 更改归属。删除密钥后其 ID 保留原归属。管理密钥和失效密钥不可分配。
- user-limit 的 calls、tokens、cost 各自对同一用户的全部 Key 求和，任一窗口的任一指标达到上限就暂停该用户所有可用的非管理密钥。新建 Key 也会触发同步。个人查询不展示首次分配前的明细。若某窗口可能含不可确认的历史，personal.profile.used 中省略该窗口。
- 下表后三项需要 info.features 包含对应操作。客户端应传 expected，取自最近一次读取的原始值，提供时服务器在写入前检查。若返回 409，先核对实际值，写后回读不一致时变更可能已生效。

|op|args|结果与约束|
|---|---|---|
|alerts|可省略，扩展筛选见 v0.7.0|config 和 events。默认最新 100 条按 seq 倒序，含 seq、at 秒、kind、label、detail、active（1 告警、0 恢复）、sent|
|save-alerts|完整配置。enabled、recovery、notify 为布尔值。user、key、subscription 为 0 至 100 的整数百分比|返回空对象。前两项已用达到阈值、订阅剩余不超过阈值时告警。0 关闭该项。notify 需已配置日报机器人，换地址或移除时自动关闭|
|batch|每次一项，同批共用 batchId（16 至 32 位小写十六进制）、action、id。assign-key 传密钥 id 和 userId，enable、disable、join-group 传订阅 pin 作为 id，join-group 另传 group 为账号组 ID|逐项返回结果或错误。已分配密钥返回 409。batchId 用于审计，不保证幂等。跳过成功项，超时后先核对再重试|
|provider-route|供应商 id、routing、expected 取 providers 中 routing 或空串|返回 value 为回读的路由。可选值见前表，空串恢复默认|
|routing-key|密钥 id、routing、expected 取 keys 中 routing 或空串|返回 value。支持供应商路由值及 smart、cheap、expiring、free-cheap、fit|
|windowcap|订阅 pin、window 为当前窗口名、value 百分比 0 至 100，最多一位小数。expected 取供应商 accountWindowCaps[user][window] 或 0|返回 value。0 继承，100 不限。若存在固定金额限制返回 409|

例如管理员在同源已登录页面执行以下代码，可查看每位用户的密钥数量、共享上限与最近同步的已用量。未设置的窗口没有计数，若 error 非空，已用量可能过期。

```js
const res = await fetch("api", {
  method: "POST",
  headers: {"Content-Type":"application/json", "X-MC":"1"},
  body: JSON.stringify({op:"users", node:"local", args:{}})
})
const result = await res.json()
if (!res.ok || result.error) throw new Error(result.error)
console.table(result.users.map(u => ({
  id: u.id, keys: u.keys.length, cap: u.budgets["5h"]?.calls, used: u.used["5h"]?.calls
})))
```

## 错误与重试

错误体为包含 error 的对象。400 参数或数据错误，401 需要登录，403 无权限、来源或令牌无效，404 未知操作，409 归属冲突、配置变化、不支持的节点能力或任务并发，429 登录失败限流，502 上游异常，503 文件读写异常。登录连续失败 8 次后按 IP 在首个失败起算的 5 分钟内限制重试。请求体上限 2 MiB，网关超时 12 秒，节点转发 20 秒。读取可退避重试，写入无幂等键，超时后先核对实际状态。升级提交后用 info 检查 pending 与 message，控制台重启时会话会失效。

## v0.9.2 飞书订阅明细

`preview-daily` 与定时卡片使用同一份显示数据。汇总与表格字段可能为带「万」「亿」的字符串，避免直接转成数值参与计算。账号列有套餐时可使用 markdown，第二行是 neutral 类型的 text_tag。含特殊符号时整列回退为纯文本换行。兼容预览字段 text 不含标签。解析列时使用 columns 里的 name 和 display_name，不再提供单独套餐列。

开启日报明细后，每个订阅在用量表中占一行，套餐在账号下方，估算费用右侧显示各窗口的剩余与重置时间。按实际窗口展示，最多展开六种窗口，超出时提示其余数量。有余额时增加「余额(.credits)」列，行内去掉积分单位。预览不发送消息。

## v0.9.3 飞书日报缓存命中率

`preview-daily` 的 `card`、`text` 和定时 Webhook 卡片均在汇总中展示近 24 小时缓存命中率。卡片末行左侧显示命中率，右侧合并显示「错误 / 未定价」次数。请求参数和返回外层结构不变。

优先使用 Magpie 汇总的 `cache_hit_rate`（0 到 1）。缺失时使用同一时段的 `cache_read / (input + cache_read + cache_write - cache_unknown)`，缺失的 `cache_unknown` 按 0 处理。百分比保留一位小数，无法计算时显示「暂无数据」。
