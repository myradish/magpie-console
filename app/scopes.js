// All grant controls are admin-only and scoped to the selected node.
function scopeRefOptions(c) {
  return [
    ...c.groups.map((g) => ({
      id: "@" + g.id,
      name: tr("账号组 · ") + g.name,
    })),
    ...c.accounts,
  ];
}
function scopeLabel(refs, c) {
  const names = new Map(
    scopeRefOptions(c).map((a) => [
      a.id,
      [a.providerName, a.name].filter(Boolean).join(" · "),
    ]),
  );
  return refs?.length
    ? refs
        .map((r) => names.get(r) || r)
        .join(languages.locale === "zh-CN" ? "、" : ", ")
    : tr("不限制");
}
function scopePins(refs, data) {
  return [
    ...new Set(
      (refs || []).flatMap((r) =>
        r.startsWith("@")
          ? data.groups.find((g) => "@" + g.id === r)?.accounts || []
          : [r],
      ),
    ),
  ];
}
function scopeSummary(rule) {
  if (!rule) return tag(tr("沿用密钥"), "off");
  const groupCount = rule.refs.filter((r) => r.startsWith("@")).length;
  return (
    tag(
      rule.exclusive
        ? tr("独享订阅")
        : [
            groupCount && groupCount + tr(" 组"),
            rule.refs.length - groupCount &&
              rule.refs.length - groupCount + tr(" 账号"),
          ]
            .filter(Boolean)
            .join(" + "),
    ) + sub(scopeLabel(rule.refs, catalog))
  );
}
function scopeIssues(issues) {
  const list = Object.entries(issues || {});
  if (!list.length) return "";
  return panel(
    tr("授权异常 · ") + list.length,
    '<div class="pad">' +
      list
        .map(([id, reason]) => nameCell(id, localizedStatus(reason)))
        .join("") +
      "</div>",
    act("scope-sync", tr("重试同步")),
  );
}
function scopeInventory(data, pins, usage) {
  const shared = new Map();
  for (const g of data.groups)
    for (const pin of g.accounts || [])
      shared.set(pin, [...(shared.get(pin) || []), g.name]);
  const resources = new Map(data.subscriptions.map((a) => [a.pin, a]));
  const rows = pins.map((pin) => {
    const a = resources.get(pin),
      other = shared.get(pin) || [];
    const locked = Object.entries(data.rules).find(
      ([, rule]) => rule.exclusive && rule.refs.includes(pin),
    );
    const person = locked && data.users.find((u) => u.id === locked[0]);
    const stats = usage?.accounts[pin];
    const state = !a
      ? tag(tr("无订阅快照"), "off")
      : a.issue
        ? tag(tr("读取异常"), "warn")
        : a.on === false
          ? tag(tr("已停用"), "off")
          : tag(tr("已启用"));
    return [
      nameCell(a?.alias || scopeLabel([pin], data), pin) +
        (person
          ? tag(tr("独享 · ") + person.name)
          : other.length > 1
            ? tag(tr("跨组共享"), "warn") +
              sub(other.join(languages.locale === "zh-CN" ? "、" : ", "))
            : ""),
      state,
      a?.windows?.length ? windows(a) : "—",
      ...(usage
        ? [
            stats
              ? fmt(stats.calls) +
                sub(fmt(count(stats)) + " Token · " + money(stats.cost))
              : tr("未知"),
          ]
        : []),
    ];
  });
  return table(
    [
      tr("账号"),
      tr("状态"),
      tr("剩余额度 / 重置"),
      ...(usage ? [tr("调用及用量")] : []),
    ],
    rows,
  );
}
function scopeKeys(data, list) {
  return table(
    [tr("密钥"), tr("用户"), tr("网关实际账号范围"), tr("状态")],
    list.map((k) => [
      nameCell(k.name, k.masked),
      esc(data.users.find((u) => u.id === k.userId)?.name || tr("未分配")),
      esc(scopeLabel(k.accounts, data)) +
        (data.rules[k.userId]
          ? sub(data.overrides[k.id]?.length ? tr("单独收紧") : tr("继承用户"))
          : ""),
      data.errors[k.id]
        ? tag(tr("授权异常"), "fail") + sub(localizedStatus(data.errors[k.id]))
        : k.off
          ? tag(tr("停用"), "off")
          : tag(tr("启用")),
    ]),
  );
}
const scopeBox = (body) => '<div class="scope-box">' + body + "</div>";
function userScope(data, u, i) {
  const rule = data.rules[u.id],
    pins = scopePins(rule?.refs, data);
  const currentKeys = data.keys.filter((k) => k.userId === u.id);
  const items = rule
    ? pins
    : [
        ...new Set(
          currentKeys.flatMap((k) =>
            k.accounts?.length
              ? scopePins(k.accounts, data)
              : data.accounts.map((a) => a.id),
          ),
        ),
      ];
  show(
    tr("用户详情 · ") + u.name,
    scopeBox(
      '<div class="rule">' +
        (rule
          ? esc(scopeLabel(rule.refs, data)) +
            (rule.exclusive ? tag(tr("独享")) : "")
          : tr("沿用每把密钥的账号权限")) +
        act("scope-user", tr("编辑订阅授权"), i) +
        "</div>" +
        `<h3>${esc(tr("共享配额"))}</h3>` +
        (periods
          .map(([w, t]) =>
            u.budgets[w] ? progress(t, u.budgets[w], u.used[w]) : "",
          )
          .join("") || `<p>${esc(tr("未设置"))}</p>`) +
        `<h3>${esc(tr("密钥 ·"))} ` +
        currentKeys.length +
        "</h3>" +
        scopeKeys(data, currentKeys) +
        `<h3>${esc(tr("账号范围 ·"))} ` +
        items.length +
        "</h3>" +
        scopeInventory(data, items) +
        `<p>${esc(tr("订阅额度由同账号的所有调用共享。单把密钥还受其模型、状态及限额限制。"))}</p>`,
    ),
  );
}
function groupScope(data, group, usage, i) {
  const ref = "@" + group.id,
    pins = group.accounts || [];
  const granted = data.users.filter((u) =>
    data.rules[u.id]?.refs.includes(ref),
  );
  const linked = data.keys.filter(
    (k) =>
      (k.accounts || []).includes(ref) ||
      granted.some((u) => u.id === k.userId),
  );
  const all = usage.totals;
  const timeLinks = [
    ["last:5h", "5H"],
    ["last:24h", "24H"],
    ["last:168h", "7D"],
  ]
    .map(([w, title]) =>
      act(
        "scope-group",
        title,
        i + ":" + w,
        w === usage.period ? "primary" : "",
      ),
    )
    .join("");
  const stats =
    usage.missing === pins.length
      ? tr("暂无可确认用量")
      : fmt(all.calls) +
        tr(" 次 · ") +
        fmt(count(all)) +
        " Token · " +
        money(all.cost);
  const enabled = data.subscriptions.filter(
    (a) => pins.includes(a.pin) && a.on !== false && !a.issue,
  ).length;
  show(
    tr("账号组 · ") + group.name,
    scopeBox(
      '<div class="rule"><strong>' +
        esc(stats) +
        '</strong><div class="tabs">' +
        timeLinks +
        "</div></div>" +
        `<p>${esc(tr("当前成员"))} ` +
        pins.length +
        tr(" 个，订阅启用且读取正常 ") +
        enabled +
        tr(
          " 个。按成员汇总全部来源，跨组共享会重复计入不同组，请勿跨组相加。",
        ) +
        (usage.missing ? usage.missing + tr(" 个账号缺少用量，已排除。") : "") +
        "</p>" +
        scopeInventory(data, pins, usage) +
        `<h3>${esc(tr("直接授权用户 ·"))} ` +
        granted.length +
        "</h3>" +
        (granted.map((u) => tag(u.name)).join(" ") ||
          `<p>${esc(tr("暂无直接授权"))}</p>`) +
        `<h3>${esc(tr("关联密钥 ·"))} ` +
        linked.length +
        "</h3>" +
        scopeKeys(data, linked) +
        `<p>${esc(tr("列出引用本组的密钥及获授权用户的所有密钥。另有全局不限范围的密钥或直接账号授权时，也可能使用组内账号。"))}</p>`,
    ),
  );
}
function editScope(data, one, target, generationAtOpen) {
  const rule = one && data.rules[one.id];
  const current = rule?.refs || [];
  const picker = (label, options, selected, key) =>
    listPicker(label, options, selected).replaceAll(
      'name="choice"',
      'name="' + key + '"',
    );
  const checked = (key) =>
    Array.from(
      modal.querySelectorAll('[name="' + key + '"]:checked'),
      (el) => el.value,
    );

  const items = scopeRefOptions(data);
  const options = items.map((a) => {
    const group = data.groups.find((g) => "@" + g.id === a.id);
    if (group)
      return {
        ...a,
        name: a.name + "（" + (group.accounts || []).length + tr(" 个成员）"),
      };
    const member = data.groups.filter((g) => g.accounts?.includes(a.id));
    return {
      ...a,
      name: a.name + (member.length > 1 ? tr(" · 跨组共享") : ""),
    };
  });
  show(
    one ? tr("订阅授权 · ") + one.name : tr("批量订阅授权"),
    scopeBox(
      (one ? "" : picker(tr("选择用户"), data.users, [], "scopeUser")) +
        selectField(
          tr("授权模式"),
          "mode",
          [
            ["allow", tr("指定账号组或账号")],
            ["all", tr("不限制 · 沿用密钥自身权限")],
          ],
          "allow",
        ) +
        '<div id="scopeOptions">' +
        picker(
          tr("账号组和单个账号可组合，组内成员动态生效"),
          options,
          current,
          "scopeRef",
        ) +
        check(
          tr("独享指定订阅（仅单用户、单订阅）"),
          "exclusive",
          rule?.exclusive,
        ) +
        check(
          tr("清除这些密钥原有的单独账号限制，统一继承用户授权"),
          "inherit",
          false,
        ) +
        `<p>${esc(tr("默认保留更窄的密钥权限。授权范围外的模型或账号会阻止保存。独享前请先收紧其他普通密钥的范围。"))}</p></div>` +
        `<p id="scopeClear" hidden>${esc(tr("解除用户级限制后，未单独设限的密钥可访问所有符合模型权限的账号。"))}</p>`,
    ),
    async (d) => {
      const ids = one ? [one.id] : checked("scopeUser");
      const limited = d.mode === "allow";
      const args = {
        users: ids,
        revision: data.revision,
        mode: d.mode,
        refs: limited ? checked("scopeRef") : [],
        exclusive: limited && !!d.exclusive,
        inherit: limited && !!d.inherit,
      };
      if (!ids.length || (limited && !args.refs.length))
        throw Error(tr("请选择用户和授权范围"));
      const preview = await call("scope-preview", args, target);
      if (!modal.open || node !== target || generationAtOpen !== generation)
        return false;
      const username = (id) => data.users.find((u) => u.id === id)?.name || id;
      show(
        tr("确认订阅授权"),
        scopeBox(
          "<p>" +
            esc(nodes.find((n) => n.id === target)?.name || target) +
            " · " +
            ids.length +
            tr(" 位用户 · ") +
            preview.changes.length +
            ` ${esc(tr("把密钥"))}</p>` +
            table(
              [tr("用户"), tr("原授权"), tr("新授权")],
              ids.map((id) => [
                esc(username(id)),
                esc(scopeLabel(preview.previous[id]?.refs, data)) +
                  (preview.previous[id]?.exclusive ? tag(tr("独享")) : ""),
                esc(scopeLabel(args.refs, data)) +
                  (args.exclusive ? tag(tr("独享")) : ""),
              ]),
            ) +
            (args.inherit
              ? `<p class="bad">${esc(tr("将清除所选用户密钥原有的单独账号限制。"))}</p>`
              : "") +
            (preview.changes.length
              ? table(
                  [tr("密钥"), tr("原范围"), tr("生效范围")],
                  preview.changes.map((k) => [
                    nameCell(k.name, username(k.userId)),
                    esc(scopeLabel(k.before, data)),
                    esc(scopeLabel(k.after, data)),
                  ]),
                )
              : "") +
            (limited ? scopeInventory(data, preview.pins) : "") +
            `<p>${esc(tr("范围变化的密钥将短暂停用，回读通过后恢复。手动停用及配额暂停保持生效。后续新密钥自动继承。"))}</p>`,
        ),
        async () => {
          if (node !== target || generation !== generationAtOpen)
            throw Error(tr("节点已切换，请重新预览"));
          const result = await call(
            "scope-save",
            { ...args, expected: preview.expected },
            target,
          );
          if (!modal.open || node !== target) return false;
          show(
            tr("授权结果"),
            scopeBox(
              "<p>" +
                esc(
                  localizedStatus(result.warning) ||
                    tr("授权已保存，密钥已同步"),
                ) +
                " · " +
                ids.length +
                ` ${esc(tr("位用户"))}</p>` +
                table(
                  [tr("用户"), tr("密钥"), tr("同步结果")],
                  result.changes.map((k) => [
                    esc(username(k.userId)),
                    esc(k.name),
                    result.errors[k.id]
                      ? tag(tr("异常"), "warn") +
                        sub(localizedStatus(result.errors[k.id]))
                      : result.warning
                        ? tag(tr("请核对"), "warn")
                        : tag(tr("已同步")),
                  ]),
                ) +
                sub(tr("审计编号 ") + result.expected.slice(0, 16)),
            ),
          );
          await load();
          return false;
        },
        tr("确认保存"),
      );
      return false;
    },
    tr("预览变更"),
  );
  const mode = $("#modal [name=mode]");
  mode.onchange = () => {
    $("#scopeOptions").hidden = mode.value === "all";
    $("#scopeClear").hidden = mode.value !== "all";
  };
}
async function scopeAction(op, index) {
  const target = node,
    g = generation;
  if (op === "scope-sync") {
    const d = await call("scope-sync", {}, target);
    if (g === generation) {
      toast(localizedStatus(d.warning) || tr("授权同步完成"));
      await load();
    }
    return;
  }
  const [i, ...tail] = index.split(":");
  const user = users[i],
    group = groups[i];
  const [data, usage] = await Promise.all([
    call("scope-view", {}, target),
    op === "scope-group"
      ? call(
          "group-usage",
          { id: group.id, period: tail.join(":") || "last:24h" },
          target,
        )
      : null,
  ]);
  if (g !== generation || node !== target) return;
  if (op === "scope-group") {
    const fresh = data.groups.find((r) => r.id === group.id);
    if (!fresh) throw Error(tr("账号组已变化，请刷新"));
    return groupScope(data, fresh, usage, i);
  }
  if (op === "scope-batch") return editScope(data, null, target, g);
  const fresh = data.users.find((r) => r.id === user.id);
  if (!fresh) throw Error(tr("用户已变化，请刷新"));
  if (op === "scope-detail") return userScope(data, fresh, i);
  return editScope(data, fresh, target, g);
}
