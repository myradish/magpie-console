// All cross-node writes carry the target captured when the dialog opened.
const wb = (a, t, i = "", cls = "link") => button("ws-" + a, t, i, cls);
const hint = (t) => '<div class="pad muted">' + esc(t) + "</div>";
const tiles = (...rows) =>
  '<div class="summary">' + rows.map((r) => metric(...r)).join("") + "</div>";
const tabSet = (action, items, chosen) =>
  '<div class="tabs">' +
  items
    .map(([value, text]) =>
      wb(action, text, value, value === chosen ? "active" : ""),
    )
    .join("") +
  "</div>";
let wsData,
  costPeriod = "today",
  samples = [],
  sampleNode = "",
  paused = false;
function personalRemaining(profile, w) {
  const value = profile.remaining?.[w];
  if (!value) return "";
  return (
    sub(tr("剩余 ") + ruleText(value)) +
    (profile.recoverBy?.[w]
      ? sub(
          tr("无新增调用时，预计此窗口在 ") +
            when(profile.recoverBy[w] * 1000) +
            tr(" 恢复"),
        )
      : "")
  );
}
const ruleText = (rule) =>
  Object.entries(rule || {})
    .map(([k, v]) =>
      k === "cost"
        ? money(v)
        : fmt(v) + (k === "tokens" ? " Token" : tr(" 次")),
    )
    .join(" · ") || tr("不限");
function download(filename, body, type) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([body], { type }));
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 2000);
}
function costsPage(d) {
  const ranking = (label, rows) =>
    panel(
      label,
      table(
        [tr("名称"), tr("调用"), "Token", tr("估算 USD")],
        rows.map((r) => [
          esc(r.name),
          fmt(r.calls),
          short(r.tokens),
          money(r.cost),
        ]),
      ),
    );
  return (
    title(
      tr("成本分析"),
      tabSet(
        "period",
        [
          ["today", tr("今天")],
          ["7d", tr("近 7 天")],
          ["30d", tr("近 30 天")],
        ],
        costPeriod,
      ) + wb("export", tr("导出 CSV"), "", "primary"),
    ) +
    tiles(
      [
        tr("估算费用"),
        money(d.total.cost),
        "",
        tr("未定价 ") + fmt(d.unpriced) + tr(" 次"),
      ],
      [tr("调用"), fmt(d.total.calls), tr("次"), tr("当前节点")],
      ["Token", short(d.total.tokens), "", tr("含缓存读写")],
      [tr("活跃用户"), d.users.length, tr("人"), tr("已绑定密钥")],
    ) +
    panel(
      tr("费用趋势"),
      trends(
        d.series.map((r) => r.name),
        [[tr("估算 USD"), d.series.map((r) => r.cost)]],
        "$",
      ),
    ) +
    '<div class="pair">' +
    ranking(tr("用户费用排行"), d.users) +
    ranking(tr("模型费用排行"), d.models) +
    "</div>" +
    (d.missing
      ? hint(tr("网关没有返回订阅明细"))
      : ranking(tr("订阅费用排行"), d.subscriptions)) +
    hint(
      tr("按网关估算费用降序。未绑定用户流量及 API 上游可能未计入相应分榜。"),
    )
  );
}
function livePage(d) {
  if (sampleNode !== node) {
    samples = [];
    sampleNode = node;
  }
  samples.push(d);
  samples = samples.slice(-60);
  const c = d.concurrency;
  const rows = (rows) =>
    table(
      [tr("时间"), tr("用户 / 密钥"), tr("模型"), tr("状态"), tr("耗时")],
      rows.map((r) => [
        esc(time(r.t)),
        nameCell(r.user || tr("未分配"), r.callerKeyName),
        esc(r.model),
        tag(r.status || "—", r.error || r.status >= 400 ? "fail" : ""),
        fmt(r.ms) + " ms",
      ]),
    );
  return (
    title(
      tr("实时监控"),
      wb("pause", paused ? tr("继续刷新") : tr("暂停刷新"), "", ""),
    ) +
    tiles(
      [tr("当前并发"), fmt(c.requests), "", tr("排队 ") + fmt(c.waiting)],
      [tr("近 5 分钟"), fmt(d.calls), tr("次"), tr("已完成请求")],
      [tr("活跃用户"), d.active, tr("人"), tr("按已分配密钥统计")],
      [
        tr("异常请求"),
        fmt(d.errors),
        tr("次"),
        paused ? tr("已暂停") : tr("每 5 秒刷新"),
      ],
    ) +
    panel(
      tr("并发趋势 · 最近 60 次采样"),
      trends(
        samples.map((r) => time(r.at * 1000)),
        [
          [tr("处理中"), samples.map((r) => r.concurrency.requests || 0)],
          [tr("排队"), samples.map((r) => r.concurrency.waiting || 0)],
        ],
      ),
    ) +
    panel(
      tr("最近 50 条中的异常"),
      rows(d.rows.filter((r) => r.error || r.status >= 400)),
    ) +
    panel(tr("近期请求"), rows(d.rows))
  );
}
function poll(g) {
  if (g !== generation || paused || current !== "live") return;
  pollTimer = setTimeout(async () => {
    if (g !== generation) return;
    if (document.hidden || modal.open) return poll(g);
    try {
      const d = await call("live");
      if (g !== generation) return;
      page.innerHTML = livePage(d);
      charts();
      $("#sync").textContent = time(Date.now()) + tr(" 已同步");
    } catch (e) {
      if (g === generation) $("#sync").textContent = tr("读取失败，稍后重试");
    }
    poll(g);
  }, 5000);
}
const adviceName = (a) =>
  a.groupId
    ? a.name
    : a.name.replace(/ · 全部账号$/, () => " · " + tr("全部账号"));
const routeName = (v) =>
  getStrategies().find((s) => s[0] === v)?.[1] || v || "—";
function poolPage(d) {
  return (
    title(tr("资源池策略")) +
    (d.warning ? hint(localizedStatus(d.warning)) : "") +
    panel(
      tr("账号组共享配额"),
      table(
        [tr("账号组"), tr("滚动限额与用量"), tr("状态"), tr("设置")],
        d.groups.map((g, i) => [
          nameCell(g.name, (g.accounts || []).length + tr(" 个成员")),
          periods
            .map(([w, t]) =>
              g.budgets[w] ? progress(t, g.budgets[w], g.used?.[w]) : "",
            )
            .join("") || tr("未设置"),
          g.reason
            ? tag(localizedStatus(g.reason), "warn")
            : g.at
              ? tag(tr("正常")) + sub(when(g.at * 1000))
              : tag(
                  Object.keys(g.budgets).length ? tr("等待采样") : tr("不限"),
                  "off",
                ),
          periods.map(([w, t]) => wb("pool", t, i + ":" + w)).join(" "),
        ]),
      ) +
        hint(
          tr(
            "合计当前组成员的全部用量。任一项达限或成员数据不完整时，能调用组内账号的普通密钥将整把暂停，包括多组及不限范围的密钥。",
          ),
        ),
    ) +
    panel(
      tr("智能调度建议"),
      d.unavailable
        ? hint(d.unavailable)
        : table(
            [
              tr("供应商 · 建议依据范围"),
              tr("健康 / 总数"),
              tr("当前策略"),
              tr("建议策略"),
              tr("依据"),
              tr("操作"),
            ],
            d.advice.map((a, i) => [
              esc(adviceName(a)),
              a.healthy + " / " + a.total,
              esc(routeName(a.before)),
              a.after ? esc(routeName(a.after)) : "—",
              esc(localizedStatus(a.reason)),
              a.after && a.after !== a.before
                ? wb("route", tr("预览应用"), i)
                : "—",
            ]),
          ),
    ) +
    hint(
      tr(
        "可按组评估健康、余量和重置时间。同一供应商只有一个原生调度策略，应用任一建议都会影响该供应商的全部组，组内授权范围保持不变。",
      ),
    )
  );
}
function securityPage(d) {
  return (
    title(
      tr("登录安全"),
      viewer.id && !d.passwordDisabled ? wb("password", tr("修改密码"), "", "primary") : "",
    ) +
    panel(
      tr("本机登录方式"),
      '<div class="pad">' +
        `<div class="rule"><strong>${esc(tr("动态口令"))}</strong>` +
        tag(d.factor ? tr("已开启") : tr("未开启"), d.factor ? "" : "off") +
        (d.passwordDisabled
          ? sub(tr("已禁用密码登录，安全设置请联系管理员"))
          : wb(
              d.factor ? "disable" : "enable",
              d.factor ? tr("关闭双因素") : tr("开启双因素"),
            )) +
        "</div>" +
        (d.oidc ? "" : `<div class="rule"><strong>${esc(tr("单点登录 · OIDC"))}</strong>` +
          tag(d.sso ? tr("已配置") : tr("未配置"), d.sso ? "" : "off") + "</div>") +
        (d.networks
          ? `<div class="rule"><strong>${esc(tr("IP 白名单"))}</strong>` +
            esc(
              d.networks.join(languages.locale === "zh-CN" ? "、" : ", ") ||
                tr("未限制"),
            ) +
            sub(tr("由节点部署配置管理")) +
            "</div>"
          : "") +
        "</div>",
    ) +
    (d.oidc ? oidcPanel(d.oidc) : "") +
    panel(
      viewer.role === "admin" ? tr("本机登录会话") : tr("我的登录会话"),
      table(
        [tr("用户"), tr("方式"), tr("登录 IP"), tr("登录时间"), tr("操作")],
        d.sessions.map((s) => [
          esc(s.name),
          esc(localizedStatus(s.method)),
          esc(s.ip),
          esc(when(s.at * 1000)),
          s.current
            ? tag(tr("当前会话"))
            : wb("revoke", tr("撤销"), s.id, "link danger"),
        ]),
      ),
    )
  );
}
function backupPage() {
  return (
    title(tr("备份恢复")) +
    panel(
      tr("节点策略备份"),
      hint(
        tr(
          "导出用户与固定归属、用户和组限额、用户授权、告警设置和日报显示名。文件包含内部标识及备注，请保密保存。登录及网关凭据、节点令牌和投递权限不随文件迁移。",
        ),
      ) +
        '<div class="pad actions">' +
        wb("backup", tr("导出签名备份"), "", "primary") +
        wb("restore", tr("从文件恢复"), "", "") +
        "</div>",
    ) +
    panel(
      tr("恢复范围"),
      hint(
        tr(
          "仅支持原节点及匹配的网关和组成员。恢复会合并用户、替换所备份的策略。先保存当前备份，再预览文件。恢复过程中部分密钥会短暂停用。完整灾备请另行保存数据库、backup.key 和网关配置。",
        ),
      ),
    )
  );
}
function fleetPage(list) {
  const ok = list.filter((r) => r.value);
  const sum = (k) => ok.reduce((n, r) => n + r.value[k], 0);
  return (
    title(tr("统一管理"), wb("distribute", tr("分发用户策略"), "", "primary")) +
    tiles(
      [tr("可用节点"), ok.length, " / " + list.length, tr("仅汇总可读节点")],
      [
        tr("订阅"),
        sum("subscriptions"),
        tr("个"),
        tr("健康 ") + sum("healthy"),
      ],
      [tr("账号组"), sum("groups"), tr("个"), tr("按节点合计")],
      [tr("普通密钥"), sum("keys"), tr("把"), tr("不含管理密钥")],
    ) +
    panel(
      tr("各节点资源"),
      table(
        [tr("节点"), tr("订阅"), tr("账号组"), tr("用户"), tr("普通密钥")],
        list.map((r, i) => [
          esc(nodes[i].name),
          ...(r.value
            ? [
                r.value.subscriptions,
                r.value.groups,
                r.value.users.length,
                r.value.keys,
              ]
            : [
                tag(tr("不可用"), "warn") + sub(r.reason.message),
                "—",
                "—",
                "—",
              ]),
        ]),
      ),
    ) +
    panel(
      tr("节点用户"),
      table(
        [tr("用户"), tr("节点"), tr("状态"), tr("密钥"), tr("共享限额")],
        list.flatMap((r, i) =>
          (r.value?.users || []).map((u) => [
            nameCell(u.name, u.id),
            esc(nodes[i].name),
            tag(u.enabled ? tr("启用") : tr("停用"), u.enabled ? "" : "off"),
            u.keys.length,
            periods
              .map(([w, t]) =>
                u.budgets[w] ? sub(t + " " + ruleText(u.budgets[w])) : "",
              )
              .join("") || "—",
          ]),
        ),
      ),
    )
  );
}
async function workspacePage(g) {
  let d;
  const name = current;
  if (name === "backups") return backupPage();
  if (name === "fleet")
    d = await Promise.allSettled(nodes.map((n) => call("fleet", {}, n.id)));
  else if (name === "security") {
    const admin = viewer.role === "admin";
    d = await call("security", {}, "local");
    if (admin && g === generation) d.oidc = await call("oidc-settings", {}, "local");
  }
  else if (name === "pools") {
    const [p, a] = await Promise.all([
      call("pools"),
      call("advice")
        .then((advice) => ({ advice }))
        .catch((e) => ({ unavailable: e.message })),
    ]);
    d = { ...p, ...a };
  } else d = await call(name, name === "costs" ? { period: costPeriod } : {});
  if (g !== generation) return "";
  wsData = d;
  if (name === "live") poll(g);
  return {
    fleet: fleetPage,
    pools: poolPage,
    costs: costsPage,
    security: securityPage,
    live: livePage,
  }[name](d);
}

function csvExport(d) {
  const rows = [[tr("类型"), tr("名称"), tr("调用"), "Token", tr("估算 USD")]];
  for (const [key, title] of [
    ["series", tr("趋势")],
    ["users", tr("用户")],
    ["models", tr("模型")],
    ["subscriptions", tr("订阅")],
  ]) {
    for (const row of d[key])
      rows.push([title, row.name, row.calls, row.tokens, row.cost]);
  }
  const clean = (v) =>
    '"' +
    (/^[\s\uFEFF]*[=+@-]/.test(String(v)) ? "'" : "") +
    String(v).replaceAll('"', '""') +
    '"';
  download(
    "costs-" + costPeriod + ".csv",
    "\uFEFF" + rows.map((r) => r.map(clean).join(",")).join("\r\n"),
    "text/csv;charset=utf-8",
  );
}
function distributeDialog() {
  const options = nodes
    .map((n, i) => ({ ...n, disabled: !wsData[i].value }))
    .filter((n) => !n.disabled);
  const choices = [
    ["create", tr("创建用量用户")],
    ["limit", tr("设置共享限额")],
    ["enable", tr("启用用户")],
    ["disable", tr("停用用户")],
  ];
  show(
    tr("分发用户策略"),
    scopeBox(
      listPicker(tr("目标节点"), options) +
        field(tr("精确用户名"), "name") +
        selectField(tr("操作"), "action", choices, "create") +
        '<div id="policyLimits" hidden>' +
        selectField(tr("滚动窗口"), "window", periods, "5h") +
        budgetFields({}, true) +
        hint(tr("各项留空将清除此窗口的限额。")) +
        "</div>" +
        hint(tr("逐节点按名称匹配，请核对本地用户 ID。创建用户不会开通登录。")),
    ),
    async (d) => {
      const ids = picked();
      if (!ids.length) throw Error(tr("至少选择一个节点"));
      const targets = options.filter((n) => ids.includes(n.id));
      const preview = await Promise.allSettled(
        targets.map((n) => call("fleet-preview", d, n.id)),
      );
      const action = choices.find((c) => c[0] === d.action)[1];
      const explain = (v) =>
        d.action === "limit"
          ? ruleText(v.before.budgets[d.window]) +
            " → " +
            ruleText(v.after.rule)
          : d.action === "create"
            ? tr("新增")
            : tr("当前") + " · " + (v.before.enabled ? tr("启用") : tr("停用"));
      if (!modal.open) return false;
      const total = preview.filter((p) => p.value).length;
      show(
        tr("确认分发 · ") + d.name,
        scopeBox(
          hint(
            action +
              (d.action === "limit" ? " · " + d.window : "") +
              tr("，仅执行预览通过的 ") +
              total +
              tr(" 个节点。"),
          ) +
            table(
              [tr("节点"), tr("用户 ID"), tr("预览")],
              preview.map((r, i) => [
                esc(targets[i].name),
                esc(r.value?.before.id || "—"),
                esc(r.value ? explain(r.value) : r.reason.message),
              ]),
            ),
        ),
        total
          ? async () => {
              const results = await Promise.allSettled(
                targets.map((n, i) =>
                  preview[i].value
                    ? call(
                        "fleet-apply",
                        { ...d, expected: preview[i].value.expected },
                        n.id,
                      )
                    : Promise.reject(preview[i].reason),
                ),
              );
              if (!modal.open) return false;
              show(
                tr("分发结果"),
                table(
                  [tr("节点"), tr("结果")],
                  results.map((r, i) => [
                    esc(targets[i].name),
                    r.value
                      ? tag(
                          localizedStatus(r.value.warning) || tr("已执行"),
                          r.value.warning ? "warn" : "",
                        )
                      : tag(tr("未确认"), "warn") + sub(r.reason.message),
                  ]),
                ) +
                  hint(tr("分发按节点分别执行。重试前请刷新并核对失败节点。")),
              );
              await load();
              return false;
            }
          : null,
        tr("确认分发"),
      );
      return false;
    },
    tr("预览分发"),
  );
  const select = $("#modal [name=action]");
  select.onchange = () => {
    $("#policyLimits").hidden = select.value !== "limit";
  };
}
async function workspaceAction(op, index) {
  const target = node;
  const local = (name, args) => call(name, args, "local");
  const password = field(tr("当前密码"), "password", "", "password");
  const otp = field(tr("动态口令"), "otp");
  if (op.startsWith("oidc-")) return oidcAction(op, index, local);
  if (op === "sso") {
    try {
      const res = await local("oidc-start", {});
      sessionStorage.setItem("mc-proof", res.proof);
      location.assign(res.url);
    } catch (e) {
      $("#error").textContent = e.message;
    }
    return;
  }
  if (op === "pause") {
    paused = !paused;
    return load();
  }
  if (op === "period") {
    costPeriod = index;
    return load();
  }
  if (op === "export") return csvExport(wsData);
  if (op === "distribute") return distributeDialog();
  if (op === "revoke")
    return show(tr("撤销会话"), hint(tr("对方下次访问需要重新登录。")), () =>
      local("revoke-session", { id: index }),
    );
  if (op === "password")
    return show(
      tr("修改密码"),
      password +
        field(tr("新密码 · 至少 12 位"), "newPassword", "", "password") +
        field(tr("再次输入新密码"), "repeat", "", "password") +
        (wsData.factor ? otp : ""),
      async (d) => {
        if (d.newPassword !== d.repeat) throw Error(tr("两次密码不一致"));
        await local("password", d);
        loggedOut();
        $("#error").textContent = tr("密码已更新，请重新登录");
        return false;
      },
    );
  if (op === "disable")
    return show(tr("关闭双因素"), password + otp, (d) =>
      local("factor-disable", d),
    );
  if (op === "enable")
    return show(
      tr("开启双因素"),
      password,
      async (d) => {
        const res = await local("factor-start", d);
        if (!modal.open) return false;
        show(
          tr("绑定身份验证器"),
          hint(
            tr(
              "手动输入下方密钥，选择基于时间的六位验证码。请安全保存密钥，切勿分享。",
            ),
          ) +
            '<code class="otp-secret">' +
            esc(res.secret) +
            "</code>" +
            otp,
          (form) =>
            local("factor-enable", {
              password: d.password,
              ticket: res.ticket,
              otp: form.otp,
            }),
          tr("确认启用"),
        );
        return false;
      },
      tr("获取绑定密钥"),
    );
  if (op === "pool") {
    const [i, window] = index.split(":"),
      g = wsData.groups[i];
    return show(
      tr("组配额 · ") + g.name + " · " + window,
      budgetFields(g.budgets[window] || {}, true) +
        hint(
          tr(
            "留空或全为零将清除此周期的限制。达限会暂停所有可以访问该组的普通密钥。",
          ),
        ),
      (d) =>
        call(
          "pool-limit",
          { ...d, id: g.id, window, expected: g.budgets },
          target,
        ),
    );
  }
  if (op === "route") {
    const item = wsData.advice[index];
    return show(
      tr("应用调度 · ") + adviceName(item),
      hint(localizedStatus(item.reason)) +
        hint(routeName(item.before) + " → " + routeName(item.after)) +
        hint(tr("这将更改整个供应商的原生调度。")),
      () => call("apply-route", { id: item.id, expected: item }, target),
    );
  }
  if (op === "backup") {
    const res = await call("backup", {}, target);
    download(
      "magpie-policy-" + res.body.at + ".json",
      JSON.stringify(res),
      "application/json",
    );
    return;
  }
  if (op === "restore")
    return show(
      tr("选择备份文件"),
      field(tr("签名 JSON 文件"), "file", "", "file"),
      async (d) => {
        if (!d.file?.size || d.file.size > 1850000)
          throw Error(tr("请选择 1.8 MB 以内的签名备份"));
        const pkg = JSON.parse(await d.file.text());
        const preview = await call("restore-preview", { package: pkg }, target);
        if (!modal.open || node !== target) return false;
        const tables = {
          users: tr("用户"),
          ownership: tr("固定归属"),
          pool_limits: tr("组配额"),
          scope_keys: tr("密钥范围"),
          scope_users: tr("用户授权"),
          alert_config: tr("告警配置"),
          daily_name: tr("日报显示名"),
        };
        show(
          tr("确认恢复 · ") + nodes.find((n) => n.id === target).name,
          scopeBox(
            hint(
              tr("备份时间 ") +
                when(preview.at * 1000) +
                " · " +
                preview.keys +
                tr(" 把密钥的账号范围变化"),
            ) +
              hint(
                tr("配置变更 · ") +
                  (preview.tables
                    .map((k) => tables[k])
                    .join(languages.locale === "zh-CN" ? "、" : ", ") ||
                    tr("无")),
              ) +
              table(
                [tr("用户"), tr("变化"), tr("状态")],
                preview.users.map((u) => [
                  nameCell(u.name, u.id),
                  u.created ? tr("恢复") : tr("更新"),
                  u.enabled ? tr("启用") : tr("停用"),
                ]),
              ) +
              check(
                tr("已保存当前配置，确认应用备份中的策略"),
                "confirm",
                false,
              ),
          ),
          (form) => {
            if (!form.confirm) throw Error(tr("请先确认已保存当前配置"));
            return call(
              "restore",
              { package: pkg, expected: preview.expected },
              target,
            );
          },
          tr("恢复策略"),
        );
        return false;
      },
      tr("预览恢复"),
    );
}
async function workspaceStart() {
  const q = new URLSearchParams(location.search);
  const callback = q.has("state") && (q.has("code") || q.has("error"));
  if (callback) history.replaceState(null, "", location.pathname);
  const opts = await call("auth-options", {}, "local");
  renderSSO(opts);
  if (callback) {
    const proof = sessionStorage.getItem("mc-proof");
    sessionStorage.removeItem("mc-proof");
    if (!proof || !q.get("code")) throw Error(tr("单点登录已取消或会话过期"));
    const r = await call(
      "oidc-finish",
      { state: q.get("state"), code: q.get("code"), proof },
      "local",
    );
    if (r.ticket) {
      loggedOut();
      return show(
        tr("单点登录 · 双因素确认"),
        field(tr("动态口令"), "otp"),
        async (d) => {
          await call("oidc-otp", { ...d, proof, ticket: r.ticket }, "local");
          modal.close();
          await start();
          return false;
        },
      );
    }
  }
  return start();
}
