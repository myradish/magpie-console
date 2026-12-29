let alertSettings;
function eventFilters(data) {
  const options = (name, label, values) =>
    pick(name, [["", label], ...values.map((v) => [v, tr(v)])], query[name]);
  return (
    '<form class="search pad">' +
    queryField("q", tr("对象或详情")) +
    options("kind", tr("全部类型"), [
      "用户",
      "密钥",
      "订阅",
      "本期截止",
      "同步",
      "授权",
      ...(data.dailyEvents ? ["日报投递"] : []),
    ]) +
    pick(
      "active",
      [
        ["", tr("全部事件")],
        ["1", tr("告警")],
        ["0", tr("恢复")],
      ],
      query.active,
    ) +
    options("sent", tr("全部通知结果"), ["站内", "已通知", "通知未确认"]) +
    dateFilters() +
    submitSearch() +
    "</form>" +
    `<div class="hint">${esc(tr("匹配"))} ` +
    fmt(data.total) +
    tr(" 条 · 告警 ") +
    fmt(data.raised) +
    tr(" 条 · 恢复 ") +
    fmt(data.total - data.raised) +
    ` ${esc(tr("条 · 按事件发生时间统计"))}</div>`
  );
}
function alertPage(data) {
  alertSettings = data.config;
  const c = data.config;
  const searchable = Number.isInteger(data.total);
  return (
    title(tr("告警中心"), act("alert-config", tr("告警设置"), "", "primary")) +
    panel(
      tr("本节点规则"),
      '<div class="pad actions">' +
        tag(
          c.enabled ? tr("采样已启用") : tr("采样已关闭"),
          c.enabled ? "" : "off",
        ) +
        esc(
          tr("用户已用 ") +
            (c.user ? c.user + "%" : tr("关闭")) +
            tr(" · 密钥已用 ") +
            (c.key ? c.key + "%" : tr("关闭")) +
            tr(" · 订阅剩余 ") +
            (c.subscription ? c.subscription + "%" : tr("关闭")) +
            (c.deadlineDays
              ? tr(" · 本期截止提前 ") + c.deadlineDays + tr(" 天")
              : ""),
        ) +
        tag(c.notify ? tr("站内 + 飞书") : tr("仅站内"), "off") +
        `</div><div class="hint">${esc(tr("启用后约每分钟检查一次，同时监测配额同步异常。仅记录状态变化。"))}</div>`,
    ) +
    panel(
      searchable
        ? tr("事件记录 · 保留最近 1000 条")
        : tr("最近事件 · 旧节点最多 100 条"),
      (searchable ? eventFilters(data) : "") +
        table(
          [
            tr("时间"),
            tr("类型"),
            tr("对象"),
            tr("详情"),
            tr("状态"),
            tr("通知"),
          ],
          data.events.map((e) => [
            when(e.at * 1000),
            esc(localizedStatus(e.kind)),
            esc(e.kind === "同步" ? tr(e.label) : e.label),
            esc(localizedEvent(e)),
            e.active ? tag(tr("告警"), "warn") : tag(tr("恢复")),
            esc(localizedStatus(e.sent)),
          ]),
        ) +
        (searchable ? pager(data) : ""),
    )
  );
}
function alertDialog() {
  const c = alertSettings;
  show(
    tr("本节点告警"),
    check(tr("启用告警采样"), "enabled", c.enabled) +
      `<p>${esc(tr("填写 1 至 100 的百分比，0 关闭对应规则。"))}</p>` +
      amount(tr("用户共享额度已用 ≥"), "user", c.user) +
      amount(tr("密钥原生额度已用 ≥"), "key", c.key) +
      amount(tr("订阅窗口剩余 ≤"), "subscription", c.subscription) +
      (c.deadlineDays == null
        ? ""
        : amount(tr("订阅本期截止提前天数"), "deadlineDays", c.deadlineDays) +
          `<p>${esc(tr("1 至 30 天，0 关闭。按上游本期截止时间提醒，缺少时间时跳过。此提醒不代表续费失败。"))}</p>`) +
      check(tr("记录恢复事件"), "recovery", c.recovery) +
      check(tr("使用飞书日报的机器人发送告警卡片"), "notify", c.notify) +
      `<p>${esc(tr("无需启用定时日报。卡片显示触发原因、实际用量、阈值和可用的重置时间。开启日报明细后还会显示订阅账号名（可能是完整邮箱）和用户名，密钥始终使用匿名编号。"))}</p>`,
    (d) =>
      call("save-alerts", {
        ...d,
        enabled: !!d.enabled,
        recovery: !!d.recovery,
        notify: !!d.notify,
      }),
  );
}

async function advancedDialog(op, i) {
  const target = node,
    g = generation,
    a = accounts[i],
    p = providers[i],
    k = keys[i];
  const info = await call("info");
  if (target !== node || g !== generation) return;
  if (!info.features?.includes(op))
    return show(
      tr("当前功能不可用"),
      `<p>${esc(tr("请先核对目标节点的 Magpie 版本和控制台支持范围。"))}</p>`,
    );
  const preview = (name, args, before, after) => {
    show(
      tr("确认变更 · ") + name,
      "<p>" +
        esc(before) +
        " → " +
        esc(after) +
        `</p><p>${esc(tr("保存后将从网关重新读取并核对。"))}</p>`,
      () => call(op, args, target),
      tr("保存并核对"),
    );
    return false;
  };
  if (op === "windowcap") {
    const source = providers.find((r) => r.id === a.provider);
    if (!source || !a.windows.length)
      return show(
        tr("单窗口上限"),
        `<p>${esc(tr("当前账号没有可配置的额度窗口。"))}</p>`,
      );
    const items = a.windows.map((w) => [w.name, w.name]);
    const before = (w) => source.accountWindowCaps?.[a.user]?.[w] || 0;
    const desc = (v) => (v ? v + "%" : tr("继承账号上限"));
    show(
      tr("单窗口上限 · ") + (a.alias || a.user),
      selectField(tr("窗口"), "window", items) +
        amount(tr("使用上限 %"), "value", before(items[0][0]), 0.1) +
        `<p>${esc(tr("0 继承账号上限，100 表示此窗口不限。固定金额规则请到 Magpie 管理。"))}</p>`,
      (d) => {
        if (source.accountWindowAmounts?.[a.user]?.[d.window])
          throw Error(tr("该窗口已配置固定金额，暂不支持覆盖"));
        return preview(
          d.window,
          { ...d, pin: a.pin, expected: before(d.window) },
          desc(before(d.window)),
          desc(Number(d.value)),
        );
      },
    );
    $("#modal [name=window]").onchange = (e) =>
      ($("#modal [name=value]").value = before(e.target.value));
    return;
  }
  const object = op === "routing-key" ? k : p;
  const options = [
    ...getStrategies(),
    ["free", tr("优先免费")],
    ...(op === "routing-key"
      ? [
          ["smart", tr("智能调度")],
          ["cheap", tr("优先低价")],
          ["expiring", tr("优先即将过期的免费额度")],
          ["free-cheap", tr("免费后优先低价")],
          ["fit", tr("优先合适的小窗口")],
        ]
      : []),
  ];
  const label = (v) => options.find(([key]) => key === v)?.[1] || v;
  const old = object.routing || "";
  show(
    (op === "routing-key" ? tr("密钥路由组策略") : tr("供应商路由")) +
      " · " +
      object.name,
    `<p>${esc(tr("当前策略为"))} ` +
      esc(label(old)) +
      "</p>" +
      selectField(tr("新策略"), "routing", options, old),
    (d) =>
      preview(
        object.name,
        { ...d, id: object.id, expected: old },
        label(old),
        label(d.routing),
      ),
    tr("预览"),
  );
}

function batchDialog() {
  const assigning = current === "keys",
    target = node;
  const name = nodes.find((n) => n.id === node)?.name || target;
  const choices = (assigning ? keys : accounts).map((r) => ({
    id: assigning ? r.id : r.pin,
    label: assigning ? r.name + " · " + r.masked : r.alias || r.label || r.user,
    skip: assigning
      ? r.admin
        ? tr("管理密钥")
        : r.userId
          ? tr("已有固定归属")
          : ""
      : !r.pin
        ? tr("缺少账号标识")
        : "",
  }));
  const available = choices.filter((r) => !r.skip);
  const skipped = choices.filter((r) => r.skip);
  const note = skipped.length
    ? `<details><summary>${esc(tr("跳过"))} ` +
      skipped.length +
      ` ${esc(tr("项"))}</summary>` +
      skipped.map((r) => sub(r.label + " · " + r.skip)).join("") +
      "</details>"
    : "";
  if (!available.length || (assigning && !users.length))
    return show(
      tr("批量管理"),
      "<p>" +
        (assigning && !users.length
          ? tr("请先创建用户")
          : tr("当前节点没有可操作的对象")) +
        "</p>" +
        note,
    );
  const actions = assigning
    ? [["assign-key", tr("首次分配")]]
    : [
        ["enable", tr("启用订阅")],
        ["disable", tr("停用订阅")],
        ...groups.map((g) => ["group:" + g.id, tr("加入分组 · ") + g.name]),
      ];
  const form = assigning
    ? selectField(tr("永久归属用户"), "userId", userOptions())
    : selectField(tr("执行操作"), "action", actions);
  const id = crypto.randomUUID().replaceAll("-", "");
  function preview(items, data) {
    const action = assigning
      ? "assign-key"
      : data.action.startsWith("group:")
        ? "join-group"
        : data.action;
    const changes = assigning
      ? tr("固定归属至 ") + users.find((u) => u.id === data.userId).name
      : actions.find(([v]) => v === data.action)[1];
    const summary = name + " · " + changes + " · " + items.length + tr(" 项");
    show(
      tr("批量预览"),
      "<p>" +
        esc(summary) +
        "</p>" +
        (assigning
          ? `<p>${esc(tr("分配后不可解绑或改绑。每把密钥的窗口用量都将计入所属用户。"))}</p>`
          : "") +
        '<div class="choices">' +
        items.map((x) => sub(x.label)).join("") +
        "</div>" +
        note,
      async () => {
        const result = [],
          failed = [];
        const closeButtons = modal.querySelectorAll("[data-action=close]");
        closeButtons.forEach((b) => (b.disabled = true));
        modal.oncancel = (e) => e.preventDefault();
        try {
          for (const item of items) {
            $("#modal h2").textContent =
              tr("提交中 ") + (result.length + 1) + " / " + items.length;
            try {
              const r = await call(
                "batch",
                {
                  batchId: id,
                  action,
                  id: item.id,
                  userId: data.userId,
                  group: data.action?.slice(6),
                },
                target,
              );
              result.push([
                esc(item.label),
                r.warning
                  ? tag(localizedStatus(r.warning), "warn")
                  : tag(tr("成功")),
              ]);
            } catch (e) {
              failed.push(item);
              result.push([esc(item.label), tag(e.message, "fail")]);
              if (!modal.open) return false;
            }
          }
        } finally {
          modal.oncancel = null;
          closeButtons.forEach((b) => (b.disabled = false));
        }
        if (node !== target || !modal.open) return false;
        show(
          tr("执行结果 · ") +
            (items.length - failed.length) +
            " / " +
            items.length,
          `<p>${esc(tr("审计批次"))} ` +
            esc(id) +
            "</p>" +
            table([tr("对象"), tr("结果")], result) +
            (failed.length
              ? `<button type="button" id="retryItems">${esc(tr("仅重试失败项"))}</button>`
              : ""),
        );
        if (failed.length)
          $("#retryItems").onclick = () => preview(failed, data);
        await load();
        return false;
      },
      tr("确认执行"),
    );
  }
  show(
    tr("批量管理 · ") + name,
    form +
      listPicker(
        tr("选择本节点对象（包含筛选范围外的可用项）"),
        available.map((x) => ({ id: x.id, name: x.label })),
      ) +
      note,
    (d) => {
      const selected = new Set(picked());
      if (!selected.size || (assigning && !d.userId))
        throw Error(tr("请选择操作对象和目标"));
      preview(
        available.filter((x) => selected.has(x.id)),
        d,
      );
      return false;
    },
    tr("预览变更"),
  );
}
