let query = {},
  users = [],
  providers = [],
  presets = [],
  groups = [],
  routes = [],
  catalog = {};
function clearManagement() {
  query = {};
  users = [];
  providers = [];
  presets = [];
  groups = [];
  routes = [];
  catalog = {};
}
const periods = [
  ["5h", "5H"],
  ["24h", "24H"],
  ["7d", "7D"],
];
const getStrategies = () => [
  ["", tr("继承默认")],
  ["order", tr("按顺序")],
  ["rotate", tr("轮询")],
  ["usage", tr("按用量")],
  ["pace", tr("按消耗速度")],
  ["weight", tr("按权重")],
  ["fast", tr("优先低延迟")],
  ["drain", tr("优先用尽")],
  ["pace-drain", tr("按速度用尽")],
];
const money = (n) =>
  n == null
    ? "—"
    : "$" +
      Number(n).toLocaleString(languages.locale, { maximumFractionDigits: 6 });
const sub = (s) => "<small>" + esc(s) + "</small>";
const nameCell = (s, n) =>
  '<span class="name" title="' + esc(s) + '">' + esc(s) + "</span>" + sub(n);
const act = (a, t, i = "", css = "link") => button("m-" + a, t, i, css);
const pick = (name, options, value = "", label = "") =>
  `<select name="${name}" aria-label="${esc(label || options[0]?.[1])}">${options.map(([v, t]) => `<option value="${esc(v)}" ${v === value ? "selected" : ""}>${esc(t)}</option>`).join("")}</select>`;
const selectField = (label, ...args) =>
  "<label>" + esc(label) + pick(...args) + "</label>";
const check = (label, name, value) =>
  `<label class="check"><input type="checkbox" name="${name}" ${value ? "checked" : ""}>${esc(label)}</label>`;
const amount = (title, key, value = "", step = 1) =>
  `<label>${esc(title)}<input name="${key}" type="number" min="0" step="${step}" value="${esc(value)}" placeholder="0"></label>`;
const lines = (name, label, items = []) =>
  `<label>${esc(label)}<textarea name="${name}" rows="4">${esc(items.join("\n"))}</textarea></label>`;
const split = (s) =>
  s
    .split(/[\n,，]/)
    .map((x) => x.trim())
    .filter(Boolean);
const userOptions = (label = tr("请选择用户")) => [
  ["", label],
  ...users.map((u) => [u.id, u.name]),
];
const keyOptions = (uid) => [
  ["", tr("全部密钥")],
  ...keys
    .filter((k) => !uid || k.userId === uid)
    .map((k) => [k.id, k.name + " · " + k.masked]),
];
const pager = (d) =>
  `<div class="row"><small>${esc(tr("共"))} ${fmt(d.total)} ${esc(tr("条 · 第"))} ${offset / 25 + 1} ${esc(tr("页"))}</small><div>${offset ? button("prev", tr("上一页")) : ""}${offset + 25 < d.total ? button("next", tr("下一页")) : ""}</div></div>`;
const queryField = (name, label, type = "text") =>
  `<input type="${type}" aria-label="${esc(label)}" placeholder="${esc(label)}" name="${name}" value="${esc(query[name])}">`;
const submitSearch = () =>
  `<button class="primary">${esc(tr("查询"))}</button>` +
  act("clear", tr("清空"));
const resultFilter = () =>
  pick(
    "status",
    [
      ["", tr("全部结果")],
      ["1", tr("仅失败")],
    ],
    status,
  );
function usageFilters(d) {
  return panel(
    "",
    `<form class="search pad" id="usageFilter">${pick("userId", userOptions(tr("全部用户")), query.userId)}${pick("callerKey", keyOptions(query.userId), query.callerKey)}${queryField("model", tr("模型 ID"))}${queryField("account", tr("上游账号"))}${queryField("q", tr("搜索请求"))}${resultFilter()}${submitSearch()}</form><div class="hint">${esc(tr("按固定归属汇总 · 调用"))} ${fmt(d.calls)} ${esc(tr("次，含重试等共"))} ${fmt(d.total)} ${esc(tr("条记录 · 估算费用"))} ${money(d.cost)} ${esc(tr("· 未定价"))} ${fmt(d.unpriced)} ${esc(tr("次"))}</div>`,
  );
}
page.addEventListener("input", (e) => {
  if (current !== "audit" || !e.target.value) return;
  const fields = e.target.form?.elements;
  if (e.target.name === "username") fields.actor.value = "";
  if (e.target.name === "actor") fields.username.value = "";
});
page.addEventListener("change", (e) => {
  if (e.target.name === "userId" && e.target.form?.id === "usageFilter")
    e.target.form.elements.callerKey.outerHTML = pick(
      "callerKey",
      keyOptions(e.target.value),
    );
});
function logs(d) {
  return (
    title(tr("请求日志"), tabs()) +
    usageFilters(d) +
    panel(
      tr("调用记录"),
      table(
        [
          tr("时间"),
          tr("用户 / 密钥"),
          tr("模型 / 客户端"),
          tr("供应商 / 账号"),
          tr("输入 / 输出"),
          tr("缓存读 / 写"),
          tr("费用"),
          tr("首字 / 总耗时"),
          tr("状态"),
        ],
        d.rows.map((r) => [
          when(r.t),
          nameCell(
            r.userName || tr("未绑定"),
            r.callerKeyName || r.callerKeyId || "—",
          ),
          nameCell(r.model, [r.agent, r.effort].filter(Boolean).join(" · ")),
          nameCell(r.provider, r.providerAccount || "—"),
          fmt(r.in) + " / " + fmt(r.out) + sub(tr("推理 ") + fmt(r.reasoning)),
          fmt(r.cache_read) + " / " + fmt(r.cache_write),
          r.priced ? money(r.cost) : "—",
          (r.ttft_ms ? fmt(r.ttft_ms) : "—") + " / " + fmt(r.ms) + " ms",
          tag(r.status || "—", r.error || r.status >= 400 ? "fail" : ""),
        ]),
      ) + pager(d),
    )
  );
}
const actions = {
  "support-visibility": "调整赞助入口",
  "pool-limit": "组共享限额",
  "apply-route": "应用调度建议",
  "fleet-apply": "分发用户策略",
  backup: "导出策略备份",
  "restore-preview": "预览策略恢复",
  restore: "恢复策略",
  "sso-login": "单点登录",
  "oidc-save": "保存 OIDC 配置",
  "oidc-test": "测试 OIDC 连接",
  "oidc-bind": "调整 OIDC 绑定",
  "oidc-match": "OIDC 邮箱匹配",
  "oidc-create": "OIDC 自动开户",
  "factor-start": "申请动态口令绑定",
  "factor-enable": "启用动态口令",
  "factor-disable": "关闭动态口令",
  "revoke-session": "撤销登录会话",
  password: "修改登录密码",
  "scope-save": "保存订阅授权",
  "scope-sync": "同步订阅授权",
  "scope-change": "用户授权变更",
  "scope-applied": "密钥授权同步",
  "scope-error": "授权异常",
  "scope-recovered": "授权恢复",
  batch: "批量管理",
  "save-alerts": "配置告警",
  "provider-route": "供应商路由",
  "routing-key": "密钥路由",
  windowcap: "单窗口上限",
  "configure-login": "配置登录权限",
  "save-daily": "配置飞书日报",
  "daily-delivery": "飞书日报投递",
  "daily-resend": "补发飞书日报",
  "daily-test": "测试飞书机器人",
  "daily-regenerate": "重新生成日报",
  denied: "权限拒绝",
  "create-user": "新建用户",
  "edit-user": "编辑用户",
  "delete-user": "删除用户",
  "enable-user": "启用用户",
  "disable-user": "停用用户",
  "assign-key": "密钥归属",
  "add-key": "新建密钥",
  "user-limit": "用户限额",
  "limit-key": "密钥限额",
  "reset-limit-key": "重置密钥用量",
  "codex-reset": "使用订阅重置",
  "auto-pause": "自动暂停",
  "auto-resume": "自动恢复",
  "policy-error": "策略同步异常",
  login: "登录",
  "login-start": "密码验证",
  "login-otp": "动态口令登录",
  "managed-add-key": "组管理员创建密钥",
  "managed-key-cleanup": "组密钥清理异常",
  logout: "退出",
  refresh: "刷新额度",
  signin: "发起授权",
  callback: "回调授权",
  install: "更新控制台",
  upgrade: "更新网关",
  rollback: "回退版本",
  "add-provider": "新增供应商",
  "save-route": "保存路由组",
  "remove-route": "删除路由组",
  "save-group": "保存账号组",
};
function dateFilters() {
  return (
    `<label class="range-filter">${esc(tr("从"))}` +
    queryField("from", tr("开始时间"), "datetime-local") +
    `</label><label class="range-filter">${esc(tr("到"))}` +
    queryField("to", tr("结束时间"), "datetime-local") +
    "</label>"
  );
}
function timedQuery(params) {
  for (const k of ["from", "to"])
    if (params[k])
      params[k] =
        Math.floor(Date.parse(params[k]) / 1000) + (k === "to" ? 59 : 0);
  return params;
}
function auditTarget(row, supported) {
  const batch =
    ["batch", "scope-save", "scope-change"].includes(row.action) &&
    /^([0-9a-f]{16,32}) (.*)$/.exec(row.target);
  if (!supported || !batch) return esc(row.target || "—");
  return (
    esc(
      row.action === "scope-change"
        ? batch[2].replace(
            / · 独享 ([01]) · 继承 ([01]) · /,
            (_, x, y) =>
              " · " + tr("独享 ") + x + " · " + tr("继承 ") + y + " · ",
          )
        : batch[2],
    ) +
    sub(batch[1]) +
    act("batch-history", tr("查看同批次"), batch[1])
  );
}
function auditPage(d) {
  return (
    title(tr("操作审计")) +
    panel(
      tr("管理操作 · 最近约 2 万条"),
      `<form class="search pad">${queryField("q", tr("操作者、操作、对象、IP 或节点"))}${queryField("action", tr("精确操作代码"))}${pick(
        "actor",
        [
          ["", tr("全部操作者")],
          ["admin", tr("内置管理员 · madmin")],
          ["peer", tr("远程节点")],
          ["system", tr("系统")],
        ],
        query.actor,
      )}${queryField("username", tr("精确用户名"))}${queryField("ip", tr("来源 IP"))}${d.batchFilter ? queryField("batchId", tr("批次 ID")) : ""}${resultFilter()}${dateFilters()}${submitSearch()}</form>` +
        table(
          [
            tr("时间"),
            tr("操作者 / 来源 IP"),
            tr("操作"),
            tr("对象"),
            tr("节点"),
            tr("结果"),
          ],
          d.rows.map((r) => [
            when(r.at * 1000),
            nameCell(
              {
                admin: tr("内置管理员 · madmin"),
                peer: tr("远程节点"),
                system: tr("系统"),
              }[r.actor] || r.actor,
              r.ip || "—",
            ),
            actions[r.action]
              ? nameCell(tr(actions[r.action]), r.action)
              : esc(r.action),
            auditTarget(r, d.batchFilter),
            esc(
              nodes.find((n) => n.id === r.node && n.id !== "local")?.name ||
                r.node,
            ),
            tag(r.status, r.status >= 400 ? "fail" : ""),
          ]),
        ) +
        pager(d),
    )
  );
}
function progress(label, rule, used = {}) {
  const parts = ["tokens", "cost", "calls"].filter((k) => rule[k]);
  const pct = Math.max(
    0,
    ...parts.map((k) => (100 * (used[k] || 0)) / rule[k]),
  );
  return `<div class="budget"><b>${esc(label)}</b> ${fmt(Math.floor(pct))}% ${meter(pct)}${parts
    .map((k) => {
      const f = k === "cost" ? money : fmt;
      return sub(
        f(used[k] || 0) +
          " / " +
          f(rule[k]) +
          { tokens: " Token", calls: tr(" 次"), cost: "" }[k],
      );
    })
    .join("")}</div>`;
}
function usersPage(d) {
  const rows = users.flatMap((u, i) => {
    if (
      ![u.name, u.note, u.id]
        .join(" ")
        .toLowerCase()
        .includes(filter.toLowerCase()) ||
      (status && +status !== u.enabled)
    )
      return [];
    return [
      [
        nameCell(u.name, u.note || u.id) +
          (d.scopeSupport ? act("scope-detail", tr("用户详情"), i) : ""),
        tag(
          {
            disabled: tr("未开通"),
            user: tr("普通用户"),
            group_admin: tr("组管理员"),
            admin: tr("管理员"),
          }[u.role] || tr("未开通"),
          ["admin", "group_admin"].includes(u.role) ? "" : "off",
        ) +
          (u.role === "group_admin"
            ? sub(
                (u.managedGroups || [])
                  .map(
                    (gid) =>
                      catalog.groups.find((g) => g.id === gid)?.name ||
                      tr("失效组"),
                  )
                  .join(languages.locale === "zh-CN" ? "、" : ", ") ||
                  tr("未分配"),
              )
            : ""),
        u.enabled
          ? u.holds.length
            ? tag(tr("策略暂停"), "warn")
            : tag(tr("启用"))
          : tag(tr("停用"), "off"),
        button("m-userlogs", u.keys.length + tr(" 把 · 查记录"), i) +
          sub(tr("已管控 ") + u.holds.length + tr(" 把")),
        ...(d.scopeSupport
          ? [scopeSummary(u.scope) + act("scope-user", tr("订阅授权"), i)]
          : []),
        periods
          .map(([k, t]) =>
            u.budgets[k] ? progress(t, u.budgets[k], u.used[k]) : "",
          )
          .join("") || tr("未设置"),
        '<div class="ops">' +
          button("p-role", tr("登录权限"), i) +
          act("user-limit", tr("限额"), i) +
          act("edit-user", tr("编辑"), i) +
          act("userkeys", tr("分配密钥"), i) +
          act(
            u.enabled ? "disable-user" : "enable-user",
            u.enabled ? tr("停用") : tr("启用"),
            i,
          ) +
          act("delete-user", tr("删除"), i, "link danger") +
          "</div>",
      ],
    ];
  });
  return (
    title(
      tr("用户管理"),
      (d.scopeSupport ? act("scope-batch", tr("批量授权"), "", "") : "") +
        act("create-user", tr("＋ 新建用户"), "", "primary"),
    ) +
    scopeIssues(d.scopeErrors) +
    panel(
      tr("用量用户 · ") + users.length,
      table(
        [
          tr("名称 / 备注"),
          tr("登录角色"),
          tr("状态"),
          tr("所属密钥"),
          ...(d.scopeSupport ? [tr("订阅范围")] : []),
          tr("共享限额 · 滚动窗口"),
          tr("操作"),
        ],
        rows,
      ) +
        `<div class="pad muted">${esc(tr("新建用户后，可通过「登录权限」设置密码和角色。每 15 秒检查共享限额，可能短时超额。"))}${d.error ? tag(localizedStatus(d.error), "fail") : d.checked ? tr("最近检查 ") + when(d.checked * 1000) : ""}</div>`,
      search(tr("搜索用户或备注"), [
        ["", tr("全部状态")],
        ["1", tr("启用")],
        ["0", tr("停用")],
      ]),
    )
  );
}
const limits = (k) => [...(k.limit ? [k.limit] : []), ...(k.moreLimits || [])];
const cycle = (l) =>
  l.period === "hours"
    ? l.hours + "H"
    : l.period === "days"
      ? l.days + "D"
      : l.period || tr("总额");
function simpleLimit(l) {
  const fields = [
    "period", "days", "hours", "cost", "tokens", "cacheReads", "since",
  ];
  return (
    Object.keys(l).every((k) => fields.includes(k)) &&
    ((l.period === "hours" && [5, 24].includes(l.hours)) ||
      (l.period === "days" && l.days === 7))
  );
}
function limitSummary(l, used) {
  let detail = "";
  if (Array.isArray(l.models) && l.models.length)
    detail += sub(tr("限定模型") + " · " + l.models.join(", "));
  if (l.accountWindow) detail += sub(tr("订阅窗口") + " · " + l.accountWindow);
  if (l.usedPct) detail += sub(tr("订阅用量达到此比例后暂停") + " · " + l.usedPct + "%");
  const summary = l.cost || l.tokens ? progress(cycle(l), l, used) : sub(cycle(l));
  return summary + detail;
}
function keyPage() {
  return (
    title(
      tr("网关密钥"),
      act("batch", tr("批量分配"), "", "") +
        act("add-key", tr("＋ 新建密钥"), "", "primary"),
    ) +
    panel(
      tr("访问凭据"),
      table(
        [
          tr("名称 / 密钥"),
          tr("用户"),
          tr("权限"),
          tr("状态"),
          tr("原生限额"),
          tr("操作"),
        ],
        keys.flatMap((k, i) => {
          if (
            ![k.name, k.masked, k.userName, k.id]
              .join(" ")
              .toLowerCase()
              .includes(filter.toLowerCase()) ||
            (status &&
              (status === "unbound"
                ? k.userId || k.admin
                : status !== k.userId))
          )
            return [];
          return [
            [
              nameCell(k.name, k.masked),
              k.admin
                ? "—"
                : k.userId
                  ? nameCell(k.userName || tr("已归档用户"), tr("固定归属")) +
                    (k.fixedGroup
                      ? sub(tr("固定组 · ") + k.fixedGroup)
                      : k.scope
                        ? sub(
                            k.ownAccounts?.length
                              ? tr("单独收紧")
                              : tr("继承授权"),
                          )
                        : "") +
                    sub(localizedStatus(k.scopeError) || "")
                  : act("assign-key", tr("首次分配"), i),
              k.admin ? tr("管理") : k.readOnly ? tr("只读") : tr("调用"),
              k.hold
                ? tag(localizedStatus(k.hold), "warn")
                : k.off
                  ? tag(tr("已停用"), "off")
                  : tag(tr("已启用")),
              limits(k)
                .map((l, j) => limitSummary(l, k.usedAll?.[j]))
                .join("") || tr("未设置"),
              k.admin
                ? tr("受保护")
                : '<div class="ops">' +
                  act("limits", tr("限额"), i) +
                  act("settings", tr("权限"), i) +
                  act("keylogs", tr("记录"), i) +
                  button("rename-key", tr("改名"), i) +
                  (k.hold
                    ? button("off-key", tr("保持停用"), i)
                    : button(
                        k.off ? "on-key" : "off-key",
                        k.off ? tr("启用") : tr("停用"),
                        i,
                      )) +
                  button("rotate-key", tr("轮换后复制"), i) +
                  button("remove-key", tr("删除"), i, "link danger") +
                  "</div>",
            ],
          ];
        }),
      ),
      search(tr("搜索密钥或用户"), [
        ["", tr("全部用户")],
        ["unbound", tr("未绑定")],
        ...users.map((u) => [u.id, esc(u.name)]),
      ]),
    )
  );
}
const groupNames = (a) =>
  groups.filter((g) => g.accounts?.includes(a.pin)).map((g) => g.name);
function subscriptionTable(rows) {
  return table(
    [
      tr("账号 / 平台"),
      tr("调度 / 分组"),
      tr("剩余额度"),
      tr("余额 / 可用重置"),
      tr("本期截止 / 最近采样"),
      tr("操作"),
    ],
    rows.map((a) => {
      const i = accounts.indexOf(a),
        p = providers.find((p) => p.id === a.provider),
        r = a.resets,
        cap = p?.accountCaps?.[a.user];
      const canReset =
        a.provider === "codex" &&
        a.pin &&
        r?.count > 0 &&
        !r.byWindow &&
        !a.issue;
      return [
        nameCell(
          a.alias || a.label || a.user || a.provider,
          (a.providerName || a.provider) +
            " · " +
            (a.plan?.toUpperCase() || "—"),
        ) +
          sub(
            tr("并发 ") +
              (p?.accountConcurrency?.[a.user] ?? tr("继承")) +
              tr(" · 使用上限 ") +
              (cap ? cap + "%" : tr("不限")),
          ),
        tag(...state(a)) +
          (a.pin
            ? button(
                a.on === false ? "enable" : "disable",
                a.on === false ? tr("启用") : tr("停用"),
                i,
              )
            : "") +
          sub(
            groupNames(a).join(languages.locale === "zh-CN" ? "、" : ", ") ||
              tr("未分组"),
          ),
        windows(a),
        esc(a.balance || "—") +
          (r
            ? sub(tr("重置 ") + fmt(r.count) + resetUnit(r.count)) +
              (canReset ? act("reset", tr("使用重置"), i) : "") +
              (r.until ? sub(when(r.until) + tr(" 到期")) : "")
            : ""),
        when(a.until) + sub(when(a.readAt)),
        '<div class="ops">' +
          button("detail", tr("详情"), i) +
          (a.pin
            ? act("stats", tr("用量"), i) +
              button("alias", tr("备注"), i) +
              act("schedule", tr("调度"), i)
            : "") +
          "</div>",
      ];
    }),
  );
}
function providersPage() {
  return (
    title(
      tr("供应商与模型"),
      act("signin", tr("添加订阅"), "", "") +
        act("add-provider", tr("＋ 添加 API"), "", "primary"),
    ) +
    panel(
      tr("上游供应商 · ") + providers.length,
      table(
        [
          tr("供应商"),
          tr("来源"),
          tr("可用模型"),
          tr("路由"),
          tr("状态"),
          tr("操作"),
        ],
        providers.flatMap((p, i) => {
          if (
            ![p.name, p.id, ...p.models.map((m) => m.id)]
              .join(" ")
              .toLowerCase()
              .includes(filter.toLowerCase()) ||
            (status && (p.subscription ? "sub" : "api") !== status)
          )
            return [];
          return [
            [
              nameCell(p.name || p.id, p.id),
              p.subscription
                ? tr("订阅")
                : act("up-list", p.keyCount + tr(" 把 API Key"), i),
              act(
                "models",
                p.models.filter((m) => m.on !== false).length +
                  " / " +
                  p.models.length +
                  tr(" 查看"),
                i,
              ),
              esc(
                getStrategies().find(([k]) => k === (p.routing || ""))?.[1] ||
                  p.routing,
              ),
              p.off
                ? tag(tr("停用"), "off")
                : p.ready
                  ? tag(tr("就绪"))
                  : tag(tr("待配置"), "warn"),
              act("provider-route", tr("路由"), i) +
                (p.subscription
                  ? button("go", tr("账号"), "accounts")
                  : act("provider-add-key", tr("追加 Key"), i) +
                    act("provider-models", tr("刷新模型"), i)) +
                act(
                  p.off ? "provider-on" : "provider-off",
                  p.off ? tr("启用") : tr("停用"),
                  i,
                ),
            ],
          ];
        }),
      ),
      search(tr("搜索供应商或模型"), [
        ["", tr("全部来源")],
        ["sub", tr("订阅")],
        ["api", "API"],
      ]),
    )
  );
}
let scopeAvailable = false;
function routeMembers(r) {
  const off = new Set(r.off), only = new Set(r.ruleOnly), targets = new Set(r.ruleTargets);
  const known = catalog.routeGuard && Array.isArray(r.ruleOnly) && Array.isArray(r.off);
  const rows = (r.members || []).map((id) => {
    const status = !known ? tag(tr("未知"), "off")
      : off.has(id) ? tag(tr("已停用"), "off")
      : only.has(id) && r.routing !== "manual" ? tag(tr("仅按规则"), "warn")
      : tag(tr("常规成员"), "off");
    const target = targets.has(id) ? tag(tr("规则引用")) : "";
    return '<div class="route-member">' + status + target + "<span>" + esc(id) + "</span></div>";
  });
  if (r.routing === "manual") rows.push(sub(tr("手动调度时不应用仅按规则限制。")));
  return '<div class="wrap">' + rows.join("") + "</div>";
}
function routeActions(r, i) {
  if (!catalog.routeGuard || !r.editable || !r.revision)
    return tag(tr("只读"), "off") + (catalog.routeGuard ? sub(tr("请在 Magpie 中管理此路由组")) : "");
  return act("route", tr("编辑"), i) +
    (r.deletable ? act("remove-route", tr("删除"), i, "link danger") : "");
}
function groupsPage() {
  return (
    title(tr("分组与路由")) +
    panel(
      tr("账号分组"),
      table(
        [tr("分组"), tr("账号或上游密钥"), tr("操作")],
        groups.map((g, i) => [
          nameCell(g.name, g.id),
          '<div class="wrap">' +
            esc(
              (g.accounts || [])
                .map((k) => catalog.accounts.find((a) => a.id === k)?.name || k)
                .join(languages.locale === "zh-CN" ? "、" : ", "),
            ) +
            "</div>",
          (scopeAvailable ? act("scope-group", tr("详情与用量"), i) : "") +
            act("group", tr("编辑"), i) +
            act("remove-group", tr("删除"), i, "link danger"),
        ]),
      ),
      act("group", tr("＋ 账号组"), "", "primary"),
    ) +
    panel(
      tr("模型路由组"),
      (catalog.routeGuard ? "" : '<p class="hint">' +
        esc(tr("路由组只读。请核对节点版本、升级任务和控制台兼容性。")) + "</p>") +
        table(
          [tr("组名 / 调用 ID"), tr("成员"), tr("状态"), tr("操作")],
          routes.map((r, i) => [
            nameCell(r.name, r.ref || "group/" + r.id),
            routeMembers(r),
            r.disabled ? tag(tr("已停用"), "off")
              : r.ready ? tag(tr("就绪")) : tag(tr("不可用"), "warn"),
            routeActions(r, i),
          ]),
        ),
      catalog.routeGuard ? act("route", tr("＋ 路由组"), "", "primary") : "",
    )
  );
}
async function managementPage(g) {
  const operations = {
    accounts: ["subscriptions", "groups", "providers"],
    keys: ["keys", "users"],
    users: ["users", "keys", "catalog"],
    providers: ["providers"],
    groups: ["groups", "routes", "catalog", "users", "info"],
    usage: ["usage", "keys", "users"],
    logs: ["usage", "keys", "users"],
    audit: ["audit"],
  };
  const params = { ...query, q: filter, period, offset, failed: status };
  if (current === "audit") {
    delete params.status;
    if (params.username?.trim())
      params.actor =
        params.username.trim().toLowerCase() === "madmin"
          ? "admin"
          : "user:" + params.username.trim();
    delete params.username;
    for (const name of ["batchId", "ip", "action"])
      if (params[name]) params[name] = params[name].trim();
    timedQuery(params);
  }
  const ops = operations[current];
  const values = await Promise.all(
    ops.map((op) => op === "info"
      ? call(op).catch(() => ({}))
      : call(op, ["usage", "audit"].includes(op) ? params : {})),
  );
  if (g !== generation) return;
  const d = Object.fromEntries(ops.map((op, i) => [op, values[i]]));
  scopeAvailable = !!d.users?.scopeSupport;
  users = d.users?.users || [];
  keys = d.keys || [];
  providers = d.providers?.providers || [];
  presets = d.providers?.presets || [];
  groups = d.groups || [];
  accounts = d.subscriptions || [];
  catalog = d.catalog || {};
  catalog.routeGuard = d.info?.routeGuard === true;
  catalog.groupAdminSupport = !!d.users?.groupAdminSupport;
  routes = d.routes || [];
  return {
    accounts: accountPage,
    keys: keyPage,
    users: () => usersPage(d.users),
    providers: providersPage,
    groups: groupsPage,
    usage: () => dashboard(d.usage, {}),
    logs: () => logs(d.usage),
    audit: () => auditPage(d.audit),
  }[current]();
}
const budgetFields = (rule, user) =>
  amount(tr("Token 上限"), "tokens", rule.tokens) +
  amount(tr("费用上限 · USD"), "cost", rule.cost, user ? "any" : "0.0001") +
  (user
    ? amount(tr("请求次数"), "calls", rule.calls)
    : check(tr("计入缓存读取"), "cacheReads", rule.cacheReads));
function keyBudget(k, i, j, op) {
  const expected = limits(k),
    l = expected[j],
    args = { id: k.id, index: j, expected };
  if (op === "reset-limit-key" || op === "remove-limit") {
    const remove = op === "remove-limit";
    return show(
      (remove ? tr("删除限额") : tr("重置本期用量")) + " · " + cycle(l),
      "<p>" +
        esc(k.name) +
        (remove
          ? tr(" 将解除这条限制。")
          : tr(" 将重新开始计算该密钥的这条限额。此操作不消耗订阅重置次数。")) +
        "</p>",
      () => call(remove ? "limit-key" : op, { ...args, remove }),
    );
  }
  return show(
    (l ? tr("编辑") : tr("新增")) + " · " + tr("密钥限额 · ") + k.name,
    selectField(
      tr("固定周期"),
      "window",
      periods,
      l ? cycle(l).toLowerCase() : "5h",
    ) +
      budgetFields(l || {}, false) +
      sub(tr("费用以 0.0001 美元为单位。填 0 或留空表示不限制费用。")) +
      `<p>${esc(tr("至少填写一项正数。Magpie 在网关执行，任一限额用尽即限制调用。修改周期可能改变起算时间。"))}</p>`,
    (data) =>
      call("limit-key", { ...args, ...data, cacheReads: !!data.cacheReads }),
  );
}
const listPicker = (label, items, values = [], locked = []) => {
  const selected = new Set(values), protectedIds = new Set(locked);
  const all = new Map(values.map((k) => [k, k]));
  for (const r of items)
    all.set(
      r.id,
      [r.providerName, r.name, r.id]
        .filter((s, i, arr) => s && arr.indexOf(s) === i)
        .join(" · "),
    );
  return (
    "<p>" +
    esc(label) +
    '</p><div class="choices">' +
    ([...all]
      .map(
        ([id, n]) =>
          `<label class="check"><input name="choice" type="checkbox" value="${esc(id)}" ${selected.has(id) ? "checked" : ""}${protectedIds.has(id) ? " disabled" : ""}>${esc(n)}</label>`,
      )
      .join("") || empty(tr("暂无可选项"))) +
    "</div>"
  );
};
const picked = () =>
  Array.from(modal.querySelectorAll("[name=choice]:checked"), (el) => el.value);
const confirmOp = (name, msg, op, args) =>
  show(name, "<p>" + esc(msg) + "</p>", () => call(op, args));
const getSettings = () => ({
  "routing-key": tr("路由组策略"),
  "models-key": tr("模型范围"),
  "accounts-key": tr("账号范围"),
  "mcp-key": tr("MCP 范围"),
  "concurrency-key": tr("并发与排队"),
  "sessions-key": tr("会话上限"),
  "access-key": tr("只读权限"),
  "quotas-key": tr("查看上游额度"),
});
const getSchedules = () => ({
  windowcap: tr("单窗口上限"),
  accountcap: tr("使用上限"),
  accountweight: tr("调度权重"),
  accountconcurrency: tr("并发限制"),
  accountmodels: tr("允许模型"),
});
function menu(name, items, i) {
  show(
    name,
    '<div class="menu">' +
      Object.entries(items)
        .map(([op, t]) => act(op, t, i, ""))
        .join("") +
      "</div>",
  );
}
async function managementAction(op, index) {
  const [i, j] = index.split(":"),
    u = users[i],
    k = keys[i],
    a = accounts[i],
    p = providers[i],
    g = generation;
  if (op.startsWith("scope-")) return scopeAction(op, index);
  if (op === "batch-history") {
    query = { batchId: i };
    filter = status = "";
    offset = 0;
    return load();
  }
  if (op === "batch") return batchDialog();
  if (op === "alert-config") return alertDialog();
  if (["provider-route", "routing-key", "windowcap"].includes(op))
    return advancedDialog(op, i);
  if (op === "clear") return go(current);
  if (op === "userlogs" || op === "keylogs") {
    query = op === "userlogs" ? { userId: u.id } : { callerKey: k.id };
    current = "logs";
    offset = 0;
    filter = status = "";
    return load();
  }
  if (["create-user", "edit-user"].includes(op))
    return show(
      tr(actions[op]),
      field(tr("用户名称"), "name", u?.name) +
        field(tr("备注"), "note", u?.note, "text", false),
      (data) => call(op, { ...data, id: u?.id }),
    );
  if (["enable-user", "disable-user", "delete-user"].includes(op))
    return confirmOp(
      tr(actions[op]),
      u.name +
        " · " +
        {
          "enable-user": tr("仅恢复由控制台暂停且未超额的密钥。"),
          "disable-user": tr("暂停此用户的所有调用密钥。"),
          "delete-user": tr(
            "有密钥时请优先停用账号。删除用户前需先删除其网关密钥。",
          ),
        }[op],
      op,
      { id: u.id },
    );
  if (op === "userkeys") {
    const choices = keys.filter((k) => !k.admin && !k.userId);
    if (!choices.length)
      return show(
        tr("分配密钥"),
        `<p>${esc(tr("没有待分配密钥。可在网关密钥页为该用户新建密钥。"))}</p>`,
      );
    return show(
      tr("首次分配 · ") + u.name,
      selectField(tr("选择待分配密钥"), "id", [
        ["", tr("请选择密钥")],
        ...choices.map((k) => [k.id, k.name + " · " + k.masked]),
      ]) +
        `<p>${esc(tr("确认后永久归属该用户，无法解绑或转交。现有窗口用量也会计入共享限额。"))}</p>`,
      ({ id }) => call("assign-key", { id, userId: u.id }),
      tr("确认固定归属"),
    );
  }
  if (op === "user-limit")
    return show(
      tr("共享限额 · ") + u.name,
      `<p>${esc(tr("该用户所有密钥共享一份额度。每个滚动窗口独立设置。任一项达到上限，暂停该用户的密钥。Token 不含缓存读取，未定价请求不计费用。"))}</p>` +
        periods
          .map(
            ([w, t]) =>
              '<div class="rule">' +
              (u.budgets[w]
                ? progress(t, u.budgets[w], u.used[w])
                : t + tr(" · 未限制")) +
              act("budget", tr("设置"), i + ":" + w) +
              "</div>",
          )
          .join(""),
    );
  if (op === "budget")
    return show(
      tr("滚动 ") + j.toUpperCase() + " · " + u.name,
      budgetFields(u.budgets[j] || {}, true) +
        `<p>${esc(tr("空值或 0 表示不限。全部为 0 可移除此窗口。"))}</p>`,
      (d) => call("user-limit", { ...d, id: u.id, window: j }),
    );
  if (["add-key", "assign-key"].includes(op)) {
    if (!users.length)
      return show(
        tr("请先新建用户"),
        `<p>${esc(tr("每把网关密钥必须归属一个用户。"))}</p>` +
          act("go-users", tr("前往用户管理")),
      );
    if (k?.userId) throw Error(tr("密钥已固定归属"));
    show(
      k ? tr("首次分配密钥") : tr(actions[op]),
      (k
        ? nameCell(k.name, k.masked)
        : field(tr("密钥名称"), "name") +
          check(tr("只读，仅用于读取统计"), "readOnly", false)) +
        selectField(tr("所属用户（必选）"), "userId", userOptions()) +
        `<p>${esc(tr("确认后无法解绑或转交。用户名下全部密钥共享用户配额。"))}` +
        (k ? tr("本窗口已有用量也计入限额。") : "") +
        "</p>",
      (d) => call(op, { ...d, id: k?.id, readOnly: !!d.readOnly }),
      k ? tr("确认固定归属") : tr("创建并固定归属"),
    );
    $("#modal [name=userId]").required = true;
    return;
  }
  if (op === "go-users") {
    modal.close();
    return go("users");
  }
  if (op === "limits") {
    const rows = limits(k);
    return show(
      tr("原生限额 · ") + k.name,
      (k.group
        ? sub(tr("原生密钥组共享限额设置，请在 Magpie 管理") + " · " + k.group)
        : "") +
        rows
          .map((l, n) => {
            const index = i + ":" + n;
            const edit = simpleLimit(l)
              ? act("limit-key", tr("编辑"), index)
              : sub(tr("高级限额请在 Magpie 编辑"));
            return (
              '<div class="rule">' +
              limitSummary(l, k.usedAll?.[n]) +
              "<div>" +
              sub(tr("下次重置 ") + when(k.usedAll?.[n]?.reset)) +
              (k.group ? "" : edit) +
              act("reset-limit-key", tr("重置用量"), index) +
              (k.group
                ? ""
                : act("remove-limit", tr("删除"), index, "link danger")) +
              "</div></div>"
            );
          })
          .join("") +
        `<p>${esc(tr("可同时设置多条规则，最多五条。"))}</p>` +
        (!k.group && rows.length < 5
          ? act(
              "limit-key",
              tr("＋ 新增限额"),
              i + ":" + rows.length,
              "primary",
            )
          : ""),
    );
  }
  if (["limit-key", "reset-limit-key", "remove-limit"].includes(op))
    return keyBudget(k, i, Number(j), op);
  if (op === "settings") {
    const allowed = { ...getSettings() };
    if (k.group)
      return show(
        tr("访问控制 · ") + k.name,
        sub(tr("原生密钥组会联动其他密钥，请在 Magpie 解除密钥分组后重试")),
      );
    if (k.fixedGroup) delete allowed["accounts-key"];
    return menu(tr("访问控制 · ") + k.name, allowed, i);
  }
  if (op in getSettings()) {
    const save = (data) => call(op, { id: k.id, ...data }),
      name = getSettings()[op] + " · " + k.name;
    if (["models-key", "accounts-key"].includes(op)) {
      const c = await call("catalog");
      if (g !== generation || !modal.open) return;
      const items = op === "models-key" ? c.models : scopeRefOptions(c);
      return show(
        name,
        listPicker(
          op === "accounts-key" && k.scope
            ? tr("用户授权为 ") +
                scopeLabel(k.scope.refs, c) +
                tr("。留空继承，仅可进一步收紧。")
            : tr("不选表示不限。"),
          items,
          op === "accounts-key" && k.scope
            ? k.ownAccounts
            : k[op.split("-")[0]],
        ),
        () => save({ values: picked() }),
      );
    }
    if (op === "mcp-key")
      return show(
        name,
        lines("values", tr("每行一个服务器或 服务器/工具，留空不限"), k.mcp),
        (d) => save({ values: split(d.values) }),
      );
    if (op === "concurrency-key" || op === "sessions-key")
      return show(
        name,
        amount(
          tr("上限，0 表示不限"),
          "limit",
          op === "concurrency-key" ? k.maxConcurrency : k.maxSessions,
        ) +
          (op === "concurrency-key"
            ? check(tr("满载时直接拒绝，不排队"), "noQueue", k.noQueue)
            : ""),
        (d) => save({ ...d, noQueue: !!d.noQueue }),
      );
    return show(
      name,
      check(
        getSettings()[op],
        "enabled",
        op === "access-key" ? k.readOnly : k.quotas,
      ),
      (d) => save({ enabled: !!d.enabled }),
    );
  }
  if (op === "signin")
    return show(
      tr("添加订阅"),
      selectField(tr("授权平台"), "agent", [
        ["codex", "OpenAI Codex"],
        ["claude", "Claude"],
        ["copilot", "GitHub Copilot"],
        ["gemini", "Gemini"],
        ["antigravity", "Antigravity"],
      ]) + `<p>${esc(tr("通过 Magpie 发起授权。请在官方页面完成登录。"))}</p>`,
      async (data) => {
        const r = await call("signin", data);
        if (g === generation && modal.open) oauth(r);
        return false;
      },
      tr("开始授权"),
    );
  if (op === "stats") {
    const d = await call("subscription-stats", { pin: a.pin });
    if (g !== generation) return;
    return show(
      tr("账号用量 · ") + (a.alias || a.user),
      table(
        [tr("近"), tr("请求 / 错误"), "Token", tr("估算费用")],
        Object.entries(d).map(([w, s]) => [
          esc(w),
          fmt(s.calls) + " / " + fmt(s.errors),
          fmt(count(s)),
          money(s.cost),
        ]),
      ) +
        `<p>${esc(tr("按最近 5 小时、7 天请求计算，含缓存。平台额度窗口单独计时。"))}</p>` +
        windows(a),
    );
  }
  if (op === "reset")
    return show(
      tr("使用一次 Codex 订阅重置"),
      "<p>" +
        esc(a.user) +
        tr(" · 剩余 ") +
        fmt(a.resets.count) +
        ` ${esc(tr("次。优先消耗最早到期的一次，提交后无法撤销。"))}</p>` +
        windows(a) +
        `<label class="check"><input type="checkbox" required>${esc(tr("我确认消耗一次订阅重置"))}</label>`,
      () => call("codex-reset", { pin: a.pin, confirm: a.pin, stamp: a.stamp }),
      tr("确认消耗 1 次"),
    );
  if (op === "schedule")
    return menu(tr("账号调度 · ") + (a.alias || a.user), getSchedules(), i);
  if (op in getSchedules()) {
    const source = providers.find((p) => p.id === a.provider);
    if (!source) throw Error(tr("供应商不存在"));
    const name = getSchedules()[op] + " · " + a.user;
    if (op === "accountmodels")
      return show(
        name,
        listPicker(
          tr("不选表示允许全部模型。"),
          source.models,
          source.accountModels?.[a.user],
        ),
        () => call(op, { pin: a.pin, values: picked() }),
      );
    const [key, desc] = {
      accountweight: [
        "accountWeights",
        tr("按权重路由时生效，0 恢复默认，最大 1000"),
      ],
      accountcap: [
        "accountCaps",
        tr("最多使用额度的百分比，0 不限，最大 99.9"),
      ],
      accountconcurrency: [
        "accountConcurrency",
        tr("0 不限，留空继承供应商，最大 1000"),
      ],
    }[op];
    return show(
      name,
      amount(
        desc,
        "value",
        source[key]?.[a.user],
        op === "accountcap" ? 0.1 : 1,
      ),
      (d) => call(op, { pin: a.pin, ...d }),
    );
  }
  if (op === "models")
    return show(
      p.name + tr(" · 模型"),
      table(
        [tr("模型 ID"), tr("状态"), tr("操作")],
        p.models.map((m, n) => [
          nameCell(m.id, m.name === m.id ? "" : m.name),
          m.on === false ? tag(tr("关闭"), "off") : tag(tr("启用")),
          act("model-name", tr("改名"), i + ":" + n),
        ]),
      ),
    );
  if (op === "model-name") {
    const m = p.models[j];
    return show(
      tr("模型显示名称"),
      field(m.id + tr(" · 留空恢复默认"), "name", m.name, "text", false),
      (d) => call(op, { ...d, id: p.id, model: m.id }),
    );
  }
  if (op === "up-list")
    return show(
      p.name + tr(" · 上游密钥"),
      table(
        [tr("名称 / 掩码"), tr("状态"), tr("管理")],
        p.keyList.map((r, n) => {
          const idx = i + ":" + n;
          return [
            nameCell(r.name || r.masked, tr("权重 ") + (r.weight || 1)),
            r.on === false
              ? tag(tr("停用"), "off")
              : tag(r.active ? tr("首选") : tr("启用")),
            '<div class="ops">' +
              act("up-rename", tr("改名"), idx) +
              act("up-weight", tr("权重"), idx) +
              act(
                r.on === false ? "up-on" : "up-off",
                r.on === false ? tr("启用") : tr("停用"),
                idx,
              ) +
              act("up-use", tr("首选"), idx) +
              act("up-remove", tr("删除"), idx, "link danger") +
              "</div>",
          ];
        }),
      ) + act("provider-add-key", tr("追加 Key"), i),
    );
  if (op.startsWith("up-")) {
    const r = p.keyList[j],
      args = { id: p.id, ref: r.id };
    if (op === "up-rename")
      return show(tr("上游密钥改名"), field(tr("名称"), "name", r.name), (d) =>
        call(op, { ...args, ...d }),
      );
    if (op === "up-weight")
      return show(
        tr("上游密钥权重"),
        amount(tr("权重，1 至 1000"), "weight", r.weight || 1),
        (d) => call(op, { ...args, ...d }),
      );
    return confirmOp(
      {
        "up-on": tr("启用"),
        "up-off": tr("停用"),
        "up-use": tr("设为首选"),
        "up-remove": tr("删除上游密钥"),
      }[op],
      (r.name || r.masked) + tr(" · 变更将影响这个供应商的路由。"),
      op,
      args,
    );
  }
  if (op === "add-provider") {
    show(
      tr("添加 API 供应商"),
      field(tr("供应商 ID · 小写英文开头"), "id") +
        field(tr("显示名称"), "name") +
        selectField(tr("配置方式"), "preset", [
          ["", tr("自定义接口")],
          ...presets.map((s) => [s.id, s.name || s.id]),
        ]) +
        '<div id="custom">' +
        selectField(tr("接口协议"), "protocol", [
          ["chat", "OpenAI Chat Completions"],
          ["responses", "OpenAI Responses"],
          ["anthropic", "Anthropic Messages"],
          ["gemini", "Gemini"],
        ]) +
        field(tr("HTTPS 基础地址，含版本路径"), "base", "", "url") +
        "</div>" +
        field(tr("上游 API Key"), "key", "", "password", false) +
        lines("models", tr("模型 ID，每行一个，预设可留空")),
      (d) => call(op, { ...d, models: split(d.models) }),
    );
    $("#modal [name=preset]").onchange = (e) => {
      $("#custom").hidden = !!e.target.value;
      $("#custom input").disabled = !!e.target.value;
    };
    return;
  }
  if (op === "provider-add-key")
    return show(
      tr("追加上游 Key · ") + p.name,
      field(tr("名称"), "name") + field("API Key", "key", "", "password"),
      (d) => call(op, { ...d, id: p.id }),
    );
  if (op.startsWith("provider-"))
    return confirmOp(
      {
        "provider-models": tr("重新拉取模型"),
        "provider-on": tr("启用供应商"),
        "provider-off": tr("停用供应商"),
      }[op],
      p.name + tr(" · 此操作将影响模型目录和调度。"),
      op,
      { id: p.id },
    );
  if (op === "route" || op === "remove-route") {
    const r = routes[i], target = node;
    if (!catalog.routeGuard || (i !== "" && (!r?.editable || !r.revision)))
      throw Error(tr("请先核对目标节点的网关与控制台版本"));
    if (op === "remove-route") {
      if (!r?.deletable) throw Error(tr("请在 Magpie 中管理此路由组"));
      return show(
        tr("删除路由组"),
        nameCell(r.name, r.ref || r.id) + sub(tr(" · 请先检查使用此组的密钥和客户端。")),
        () => submitOnNode(g, target, op, { id: r.id, expected: r.revision }),
      );
    }
    return show(
      (r ? tr("编辑") : tr("新建")) + " · " + tr("路由组"),
      (r ? "" : field(tr("组 ID · 小写英文开头"), "id")) +
        field(tr("名称"), "name", r?.name) +
        (r?.protectedMembers?.length
          ? sub(tr("规则引用、仅按规则和已停用的成员已锁定。请在 Magpie 中调整。"))
          : "") +
        listPicker(
          tr("至少选择一个成员"),
          catalog.models.filter((m) => !/^(group|auto)\//.test(m.id)),
          r?.members, r?.protectedMembers,
        ),
      (d) => submitOnNode(g, target, "save-route", {
        name: d.name, id: r?.id || d.id, create: !r,
        expected: r?.revision, members: picked(),
      }),
    );
  }
  if (op === "group") {
    const r = groups[i];
    return show(
      (r ? tr("编辑") : tr("新建")) + " · " + tr("账号组"),
      field(tr("名称"), "name", r?.name) +
        listPicker(tr("至少选择一个成员"), catalog.accounts, r?.accounts),
      (d) => call("save-group", { ...d, id: r?.id || d.id, create: !r, accounts: picked() }),
    );
  }
  if (op === "remove-group") {
    const r = groups[i];
    return confirmOp(
      tr("删除分组"),
      r.name + tr(" · 请先检查使用此组的密钥和客户端。"),
      op,
      { id: r.id },
    );
  }
}
