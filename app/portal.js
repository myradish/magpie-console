let viewer = null;
const palette = [
  "#3369ed",
  "#00a88a",
  "#e79424",
  "#8866ea",
  "#e75876",
  "#099dc6",
  "#9c704d",
  "#628349",
  "#cb53b5",
  "#436294",
  "#87b627",
  "#677681",
];
function trends(labels, series, unit = "") {
  if (!labels.length || !series.length) return empty(tr("暂无趋势数据"));
  const key = series
    .map(
      ([name], j) =>
        `<span><i style="background:${palette[j]}"></i>${esc(name)}</span>`,
    )
    .join("");
  return `<div class="legend">${key}</div><div class="plot"><canvas aria-label="${esc(series.map((s) => s[0]).join(languages.locale === "zh-CN" ? "、" : ", "))}" data-lines="${esc(JSON.stringify({ labels, series, unit }))}"></canvas><div class="tip" hidden></div></div>`;
}
function drawLines(el) {
  const { labels, series, unit } = JSON.parse(el.dataset.lines);
  const w = el.clientWidth,
    h = el.clientHeight,
    dpr = window.devicePixelRatio || 1;
  if (!w) return;
  el.width = w * dpr;
  el.height = h * dpr;
  const ctx = el.getContext("2d");
  ctx.scale(dpr, dpr);
  const high = Math.max(
    unit === "$" ? 0.001 : 1,
    ...series.filter((s) => !s[2]).flatMap((s) => s[1]),
  );
  const left = 52,
    right = series.some((s) => s[2]) ? 40 : 16,
    span = Math.max(1, w - left - right),
    step = span / Math.max(1, labels.length - 1);
  ctx.font = "11px system-ui";
  const color = chartColors();
  ctx.fillStyle = color("dim");
  ctx.strokeStyle = color("edge");
  for (let n = 0; n <= 4; n++) {
    const y = h - 26 - ((h - 38) * n) / 4;
    ctx.textAlign = "right";
    ctx.fillText(unit + short((high * n) / 4), left - 7, y + 4);
    if (right === 40) {
      ctx.textAlign = "left";
      ctx.fillText(n * 25 + "%", w - right + 5, y + 4);
    }
    ctx.beginPath();
    ctx.moveTo(left, y);
    ctx.lineTo(w - right, y);
    ctx.stroke();
  }
  ctx.textAlign = "center";
  labels.forEach((v, i) => {
    if (i % Math.max(1, Math.ceil(64 / step)) === 0)
      ctx.fillText(v, Math.min(w - 26, left + i * step), h - 5);
  });
  series.forEach(([, data, pct], j) => {
    ctx.beginPath();
    ctx.strokeStyle = ctx.fillStyle = palette[j];
    ctx.lineWidth = 2;
    ctx.setLineDash(pct ? [4, 3] : []);
    data.forEach((v, i) => {
      const x = left + i * step,
        y = h - 26 - ((h - 38) * v) / (pct ? 100 : high);
      ctx.lineTo(x, y);
      if (data.length < 40) ctx.fillRect(x - 1.6, y - 1.6, 3.2, 3.2);
    });
    ctx.stroke();
  });
  const tip = el.nextElementSibling;
  el.onpointermove = (e) => {
    const i = Math.min(
      labels.length - 1,
      Math.max(0, Math.round((e.offsetX - left) / step)),
    );
    tip.textContent = [
      labels[i],
      ...series.map(
        ([label, a, pct]) =>
          label +
          "  " +
          (pct
            ? a[i].toFixed(1) + "%"
            : unit === "$"
              ? money(a[i])
              : fmt(a[i])),
      ),
    ].join("\n");
    tip.hidden = false;
    tip.style.left =
      Math.max(0, Math.min(e.offsetX + 14, w - tip.offsetWidth)) + "px";
  };
  el.onpointerleave = () => (tip.hidden = true);
}
function labelsFor(d) {
  return d.series.map((p) => {
    const label = String(p.label || "");
    if (d.bucket === "hour")
      return /^\d{1,2}$/.test(label) ? label.padStart(2, "0") + ":00" : label;
    return label.length === 10 ? label.slice(5) : label;
  });
}
function tokenChart(d) {
  const list = [
    [tr("输入"), "input"],
    [tr("输出"), "output"],
    [tr("缓存写入"), "cache_write"],
    [tr("缓存读取"), "cache_read"],
  ];
  return trends(labelsFor(d), [
    ...list.map(([label, k]) => [label, d.series.map((p) => p[k] || 0)]),
    [
      tr("命中率"),
      d.series.map(
        (p) =>
          100 *
          (p.cache_hit_rate ??
            (p.cache_read || 0) /
              Math.max(
                1,
                (p.cache_read || 0) +
                  (p.input || 0) +
                  (p.cache_write || 0) -
                  (p.cache_unknown || 0),
              )),
      ),
      true,
    ],
  ]);
}
const switcher = (id, labels) =>
  '<div class="tabs">' +
  labels
    .map((label, j) =>
      button("p-switch", label, id + ":" + j, j ? "" : "active"),
    )
    .join("") +
  "</div>";
function distribution(rows, byModel) {
  if (!rows.length)
    return empty(byModel ? tr("暂无模型调用") : tr("暂无已绑定用户的调用"));
  const totals = rows.map((r) => (byModel ? count(r) : r.tokens)),
    total = totals.reduce((a, b) => a + b, 0);
  let start = 0;
  const stops = totals.slice(0, 8).map((v, j) => {
    const last = start;
    start += (100 * v) / (total || 1);
    return palette[j] + " " + last + "% " + start + "%";
  });
  const wheel = `<div class="wheel" style="background:conic-gradient(${stops.join(",")},var(--track) 0)"><div><b>${short(total)}</b><small>Token</small></div></div>`;
  return (
    '<div class="sharebox">' +
    wheel +
    table(
      [byModel ? tr("模型") : tr("用户"), tr("请求"), "Token", tr("估算费用")],
      rows.map((r, j) => [
        `<span class="series-name" title="${esc(r.id || r.name)}"><i style="background:${j < 8 ? palette[j] : "var(--track)"}"></i>${esc(r.name || r.id)}</span>`,
        fmt(r.calls),
        short(totals[j]),
        money(r.cost),
      ]),
    ) +
    "</div>"
  );
}
function monitoring(d, c) {
  const s = d.sample,
    v = d.selected;
  const ms = (t) => (t == null ? "—" : fmt(t) + " ms");
  const latency = (label, x) =>
    `<div><small>${label} · ${x.n} ${esc(x.n === 1 ? tr("一条", "条") : tr("条"))}</small><strong>${ms(x.p99)} <em>P99</em></strong>${sub("P50 " + ms(x.p50) + " · P90 " + ms(x.p90) + " · P95 " + ms(x.p95))}${sub(tr("平均 ") + ms(x.avg) + tr(" · 最大 ") + ms(x.maximum))}</div>`;
  const dist = table(
    [tr("请求时长"), tr("分布"), tr("样本")],
    [
      "< 100 ms",
      "100–199 ms",
      "200–499 ms",
      "500–999 ms",
      "1–2 s",
      "≥ 2 s",
    ].map((label, j) => [
      esc(label),
      meter((100 * s.bins[j]) / (s.time.n || 1)),
      fmt(s.bins[j]),
    ]),
  );
  const errors = Object.entries(s.codes).map(([code, n]) => [
    tag(code, "fail"),
    fmt(n),
  ]);
  return (
    panel(
      tr("运行监控"),
      `<div class="health">
 <div><small>${esc(tr("当前并发"))}</small><strong>${fmt(c.requests)}</strong>${sub(tr("排队 ") + fmt(c.waiting) + tr(" 个"))}</div>
 <div><small>${esc(tr("区间错误率"))}</small><strong>${v.calls ? ((100 * (v.errors || 0)) / v.calls).toFixed(2) + "%" : "—"}</strong>${sub(fmt(v.errors) + (v.errors === 1 ? tr(" 一次错误 · ", " 次错误 · ") : tr(" 次错误 · ")) + fmt(v.canceled) + tr(" 次取消"))}</div>
 <div><small>${esc(tr("平均输出速度"))}</small><strong>${v.decode_ms ? ((1000 * v.decode_out) / v.decode_ms).toFixed(1) : "—"} <em>tok/s</em></strong>${sub(tr("区间加权平均"))}</div>
 ${latency(tr("请求时长"), s.time)}${latency(tr("首字延迟"), s.first)}</div>`,
      sub(
        tr("时延和状态码取所选区间最近 ") +
          s.size +
          (s.size === 1 ? tr("一条记录", " 条记录") : tr(" 条记录")),
      ),
    ) +
    `<div class="pair">${panel(tr("请求时长分布"), dist)}${panel(tr("错误分布"), errors.length ? table([tr("HTTP 状态"), tr("数量")], errors) : empty(tr("样本中暂无错误状态码")))}</div>`
  );
}
function overviewPage(d, c) {
  const t = d.today,
    l = d.lifetime,
    v = d.selected,
    online = accounts.filter((a) => a.on !== false).length;
  const tiles = [
    [
      tr("网关密钥"),
      fmt(d.keys),
      tr("启用 ") + fmt(d.enabled) + tr(" 把"),
      "keys",
    ],
    [
      tr("订阅账号"),
      fmt(accounts.length),
      tr("启用 ") + online + tr(" 个"),
      "accounts",
    ],
    [
      tr("今日调用"),
      fmt(t.calls),
      tr("累计 ") + (l ? fmt(l.calls) : tr("暂不可用")),
      "updates",
    ],
    [
      tr("用户数", "用户"),
      fmt(d.users),
      tr("今日新增 ") + d.added + tr(" · 区间活跃 ") + d.active,
      "users",
    ],
    [tr("今日 Token"), short(count(t)), tr("估算 ") + money(t.cost), "usage"],
    [
      tr("累计 Token"),
      l ? short(count(l)) : "—",
      tr("估算 ") + money(l?.cost),
      "logs",
    ],
    [tr("近一分钟"), fmt(d.rpm) + " RPM", short(d.tpm) + " TPM", "pulse"],
    [
      tr("平均响应"),
      d.sample.time.n ? fmt(d.sample.time.avg) + " ms" : "—",
      tr("最近 ") +
        d.sample.time.n +
        (d.sample.time.n === 1
          ? tr("一条有效样本", " 条有效样本")
          : tr(" 条有效样本")),
      "clock",
    ],
  ];
  const cards = tiles
    .map(
      ([label, value, note, glyph]) =>
        `<div class="tile"><i>${icon(glyph)}</i><div><small>${label}</small><strong>${value}</strong>${sub(note)}</div></div>`,
    )
    .join("");
  const rows = labelsFor(d);
  const lines = (j) =>
    trends(
      rows,
      d.ranking.map((u) => [u.name, (u.trend || []).map((p) => p[j])]),
      j ? "$" : "",
    );
  const views = (id, a, b) =>
    `<div id="${id}"><div>${a}</div><div hidden>${b}</div></div>`;
  return (
    title(
      tr("运行概览"),
      button("go", tr("管理用户"), "users", "") +
        button("go", tr("飞书日报"), "daily", "primary"),
    ) +
    (d.dailyWarning ? '<div class="row panel pad daily-warning" role="status">' +
      tag(tr("日报投递异常"), "warn") + '<span>' + esc(d.dailyWarning.day) + " · " +
      esc(localizedStatus(d.dailyWarning.status)) + '</span>' +
      button("go", tr("历史日报"), "dailyHistory") + '</div>' : "") +
    `<div class="tiles">${cards}</div><div class="range row">${tabs()}${sub(fmt(v.calls) + tr(" 次调用 · ") + short(count(v)) + tr(" Token · 估算 ") + money(v.cost) + tr(" · 未定价 ") + fmt(v.unpriced) + tr(" 次"))}</div>` +
    `<div class="pair">${panel(tr("用量分布"), views("shares", distribution(d.models, true), distribution(d.ranking, false)), switcher("shares", [tr("模型"), tr("用户 Top 12")]))}${panel(tr("Token 使用趋势"), tokenChart(d), sub(tr("缓存命中率 · 右轴")))}</div>` +
    panel(
      tr("用户用量趋势 · Top 12"),
      views("leaders", lines(0), lines(1)) +
        `<div class="hint">${esc(tr("按区间 Token 排名，仅含前 12 位已绑定用户。未绑定流量和榜外用户计入总量。趋势仅汇总网关时间序列提供的密钥。"))}</div>`,
      switcher("leaders", ["Token", tr("估算费用")]),
    ) +
    panel(
      tr("调用与错误趋势"),
      trends(rows, [
        [tr("调用"), d.series.map((p) => p.calls || 0)],
        [tr("错误"), d.series.map((p) => p.errors || 0)],
      ]),
    ) +
    monitoring(d, c) +
    panel(
      tr("订阅额度"),
      accountTable(accounts.slice(0, 8), false),
      button("go", tr("全部账号 →"), "accounts"),
    )
  );
}
function personalLimit(title, rule, used) {
  if (used) return progress(title, rule, used);
  const amount = [
    rule.tokens && fmt(rule.tokens) + " Token",
    rule.calls && fmt(rule.calls) + tr(" 次"),
    rule.cost && money(rule.cost),
  ];
  return (
    '<div class="budget"><b>' +
    esc(title) +
    "</b>" +
    sub(amount.filter(Boolean).join(" · ")) +
    "</div>"
  );
}
function personalKeyLimit(l, counter) {
  const title = l.period === "account"
    ? tr("订阅窗口")
    : l.period ? cycle(l) : tr("未知周期");
  let html = l.cost || l.tokens
    ? personalLimit(title, l, counter)
    : "<b>" + esc(title) + "</b>";
  if (l.modelScoped || l.models?.length) html += sub(tr("仅适用于部分模型"));
  if (l.usedPct)
    html += sub(tr("订阅用量达到此比例后暂停") + " · " + l.usedPct + "%");
  if (counter?.reset) html += sub(tr("重置 ") + when(counter.reset));
  return html;
}
function personalPage(data) {
  const { profile: u, usage: d } = data;
  keys = data.keys;
  const byId = new Map(keys.map((k) => [k.id, k.name]));
  const limitsView = periods
    .map(([w, t]) =>
      u.budgets[w]
        ? personalLimit(t, u.budgets[w], u.used[w]) + personalRemaining(u, w)
        : "",
    )
    .join("");
  const owned = table(
    [
      tr("名称 / 掩码"),
      tr("状态"),
      tr("调用"),
      "Token",
      tr("估算费用"),
      tr("密钥限额"),
    ],
    keys.map((k) => {
      const stat = d.callerKey.find((r) => r.id === k.id) || {};
      return [
        nameCell(k.name, k.masked) +
          sub(localizedScope(k.scope)) +
          sub(tr("可查起点 ") + when(k.since)),
        k.hold
          ? tag(localizedStatus(k.hold), "warn")
          : k.off
            ? tag(tr("停用"), "off")
            : tag(tr("启用")),
        fmt(stat.calls),
        short(count(stat)),
        money(stat.cost || 0),
        limits(k)
          .map((l, i) => personalKeyLimit(l, k.counters?.[i]))
          .join("") || tr("未设置"),
      ];
    }),
  );
  const form = `<form class="search pad">${pick("callerKey", keyOptions(), query.callerKey)}${queryField("model", tr("模型 ID"))}${resultFilter()}${submitSearch()}</form>`;
  return (
    title(tr("我的用量"), tabs()) +
    (u.scope ? hint(tr("我的授权 · ") + localizedScope(u.scope)) : "") +
    panel("", form) +
    '<div class="summary">' +
    metric(
      tr("调用次数"),
      fmt(d.calls),
      tr("次"),
      tr("错误 ") + fmt(d.errors) + tr(" 次"),
    ) +
    metric(tr("Token 总量"), short(count(d)), "", tr("含缓存读写")) +
    metric(
      tr("估算费用"),
      money(d.cost || 0),
      "",
      tr("未定价 ") + fmt(d.unpriced) + tr(" 次"),
    ) +
    metric(
      tr("所属密钥"),
      keys.length,
      tr("把"),
      tr("启用 ") + keys.filter((k) => !k.off).length + tr(" 把"),
    ) +
    "</div>" +
    panel(
      tr("我的密钥"),
      owned +
        `<div class="pad muted">${esc(tr("个人明细仅含首次分配以来可核实的记录。全部密钥共享用户配额。限额可能包含绑定前用量，无法区分时仅展示上限。"))}</div>`,
    ) +
    (limitsView
      ? panel(
          tr("共享限额"),
          '<div class="pad actions">' + limitsView + "</div>",
        )
      : "") +
    '<div class="pair">' +
    panel(tr("Token 使用趋势"), tokenChart(d)) +
    panel(tr("模型调用"), ranks(d.model, d.calls, current)) +
    "</div>" +
    panel(
      tr("我的请求记录"),
      table(
        [
          tr("时间"),
          tr("密钥"),
          tr("模型"),
          tr("输入 / 输出"),
          tr("缓存读 / 写"),
          tr("费用"),
          tr("耗时"),
          tr("状态"),
        ],
        d.rows.map((r) => [
          when(r.t),
          esc(byId.get(r.callerKeyId)),
          esc(r.model),
          fmt(r.in) + " / " + fmt(r.out),
          fmt(r.cache_read) + " / " + fmt(r.cache_write),
          r.priced ? money(r.cost) : "—",
          fmt(r.ms) + " ms",
          tag(r.status || "—", r.error || r.status >= 400 ? "fail" : ""),
        ]),
      ) + pager(d),
    )
  );
}
function dailyPreview(d) {
  if (!d.card?.elements)
    return '<pre class="preview">' + esc(d.text) + "</pre>";
  const body = d.card.elements
    .map((element) => {
      if (element.tag === "hr") return "<hr>";
      if (element.tag === "table")
        return table(
          element.columns.map((column) => esc(column.display_name)),
          element.rows.map((row) =>
            element.columns.map((column) => {
              const value = row[column.name];
              if (column.display_name !== "账号" || !value?.includes("\n"))
                return esc(value);
              const [account, plan] = value.split("\n");
              const tag = plan.match(
                /^<text_tag color='neutral'>([^<>]+)<\/text_tag>$/,
              );
              return (
                esc(account) + "<small>" + esc(tag?.[1] ?? plan) + "</small>"
              );
            }),
          ),
        );
      if (element.fields)
        return (
          '<div class="report-grid">' +
          element.fields
            .map((field) => {
              const [key, value] = field.text.content.split("\n");
              return (
                "<div>" + sub(key) + "<strong>" + esc(value) + "</strong></div>"
              );
            })
            .join("") +
          "</div>"
        );
      const text = element.text?.content || "";
      if (element.text?.tag === "lark_md")
        return "<h3>" + esc(text.replace(/^\*\*|\*\*$/g, "")) + "</h3>";
      return (
        '<div class="report-body">' +
        text
          .split("\n\n")
          .map((row) => {
            const [first, ...rest] = row.split("\n");
            return (
              "<div>" +
              esc(first) +
              (rest.length ? sub(rest.join("\n")) : "") +
              "</div>"
            );
          })
          .join("") +
        "</div>"
      );
    })
    .join("");
  return (
    '<article class="report-card"><h2>' +
    esc(d.card.header.title.content) +
    "</h2>" +
    body +
    "</article>"
  );
}
function dailyPage(d) {
  const cardReady = typeof d.displayName === "string";
  const optionalDetails = typeof d.includeDetails === "boolean";
  const detailed = d.userTop === 5;
  return (
    title(tr("飞书日报"), (d.options && d.configured ? button("p-test", tr("测试发送"), d.options.revision, "") : "") +
      button("p-preview", tr("预览日报"), "", "primary")) +
    (d.options ? dailyTabs() : "") +
    panel(
      tr("每日用量汇总"),
      `<div class="daily pad"><div><h2>${d.options ? esc(d.options.sendAt + " · " + tr("北京时间")) : esc(tr("22:00 · 北京时间"))}</h2>${detailed ? `<p>${esc(tr("默认展示近 24 小时汇总、平台用量和模型 Top 5。开启明细后，日报增加订阅账号用量与剩余额度，以及按费用排序的用户 Top 5。飞书告警也会显示订阅账号名（可能是完整邮箱）和用户名。"))}</p><p>${esc(tr("可先勾选明细并预览，无需保存。更换机器人时请先关闭明细，保存新地址后再单独开启。"))}</p>` : optionalDetails ? `<p>${esc(tr("旧版节点可选订阅明细和用户榜，请预览确认群内可见范围。"))}</p>` : cardReady ? `<p>${esc(tr("以飞书卡片发送过去 24 小时的用量汇总、当前订阅额度、用户榜和模型 Top 5。"))}</p><p>${esc(tr("榜单按 Token 用量排序。群成员可看到上榜用户名和订阅备注，请先预览再启用。"))}</p>` : `<p>${esc(tr("该节点使用旧版文本日报，可能显示节点原名。升级目标节点后可配置卡片和显示名。"))}</p>`}
 <dl><dt>${esc(tr("机器人"))}</dt><dd>${d.configured ? tr("已配置") : tr("未配置")}</dd><dt>${esc(tr("签名校验"))}</dt><dd>${d.signed ? tr("已设置") : tr("未设置")}</dd><dt>${esc(tr("最近投递"))}</dt><dd>${d.last ? esc(localizedStatus(d.last.status)) + " · " + dailyTime(d.last.at) : tr("暂无投递记录")}</dd></dl></div>
 <form id="dailyForm">${d.options ? dailyOptions(d.options) : ""}<label ${cardReady ? "" : "hidden"}>${esc(tr("日报显示名（可选）"))}<input ${cardReady ? "" : "disabled"} name="displayName" value="${esc(d.displayName)}" maxlength="32" placeholder="${esc(tr("留空隐藏节点名称"))}" autocomplete="off"></label>${field(d.configured ? tr("Webhook 地址 · 留空保留原地址") : tr("飞书群机器人 Webhook 地址"), "hook", "", "password", !d.configured)}
 ${field(tr("签名密钥 · 更换地址时需重新填写"), "secret", "", "password", false)}
 ${d.signed ? check(tr("移除原签名密钥"), "clearSecret", false) : ""}${optionalDetails ? check(detailed ? tr("包含账号明细和用户 Top 5") : tr("包含订阅明细和用户榜"), "includeDetails", d.includeDetails) : ""}${check(tr("启用每日自动发送"), "enabled", d.enabled)}
 <div class="actions"><button class="primary">${esc(tr("保存配置"))}</button>${d.configured ? button("p-remove", tr("删除配置"), "", "link danger") : ""}</div></form></div>`,
      d.enabled ? tag(tr("已启用")) : tag(tr("未启用"), "off"),
    )
  );
}
async function portalAction(action, index) {
  if (action === "p-switch") {
    const [id, n] = index.split(":");
    const panel = $("#" + id);
    Array.from(panel.children).forEach(
      (el, i) => (el.hidden = i !== Number(n)),
    );
    panel
      .closest("section")
      .querySelectorAll(".tabs button")
      .forEach((b, i) => b.classList.toggle("active", i === Number(n)));
    charts();
    return;
  }
  if (action === "p-group-key") {
    const group = managedKeyGroups[Number(index)];
    if (!group || viewer.role !== "group_admin") return;
    return show(
      tr("创建网关密钥"),
      field(tr("密钥名称"), "name") +
        `<div class="rule"><span>${esc(tr("所属用户"))}</span><strong>` +
        esc(viewer.name) +
        "</strong></div>" +
        `<div class="rule"><span>${esc(tr("固定账号组"))}</span><strong>` +
        esc(group.name) +
        "</strong></div>" +
        `<p>${esc(tr("仅能调用该组的资源，不能改绑。用量计入你的用户配额和组配额，撤销本组管理权限后暂停。"))}</p>` +
        `<p>${esc(tr("完整密钥只显示一次，请妥善保存。"))}</p>`,
      (d) =>
        call("managed-add-key", { name: d.name, groupId: group.id }, "local"),
      tr("创建并固定到此组"),
    );
  }
  if (action === "p-role") {
    const u = users[index],
      target = node;
    const choices = catalog.groups || [];
    const ids = u.managedGroups || [];
    const stale = ids.filter((gid) => !choices.some((g) => g.id === gid));
    const managed =
      `<div id="managedChoices" hidden><strong>${esc(tr("管理的账号组"))}</strong>` +
      `<p>${esc(tr("可查看订阅额度和重置信息，并为本人创建固定到所选组的网关密钥。现有用户调用限制仍有效。撤销组权限将暂停对应的组密钥。"))}</p>` +
      (stale.length
        ? `<p class="bad">${esc(tr("有"))} ` +
          stale.length +
          ` ${esc(tr("个组已失效，保存后将移除。"))}</p>`
        : "") +
      (choices.length
        ? '<div class="choices">' +
          choices
            .map(
              (g) =>
                '<label class="check"><input type="checkbox" name="managedGroup" value="' +
                esc(g.id) +
                '"' +
                (ids.includes(g.id) ? " checked" : "") +
                ">" +
                esc(g.name) +
                "</label>",
            )
            .join("") +
          "</div>"
        : hint(tr("暂无账号组，请先在「分组与路由」中创建。"))) +
      "</div>";
    show(
      tr("登录权限 · ") + u.name,
      selectField(
        tr("角色"),
        "role",
        [
          ["user", tr("普通用户")],
          ...(catalog.groupAdminSupport
            ? [["group_admin", tr("组管理员")]]
            : []),
          ["admin", tr("管理员")],
          ["disabled", tr("关闭登录")],
        ],
        u.role === "disabled" ? "user" : u.role,
      ) +
        managed +
        field(
          u.role === "disabled"
            ? tr("登录密码 · 至少 12 位")
            : tr("新密码 · 留空保留现有密码"),
          "password",
          "",
          "password",
          u.role === "disabled",
        ) +
        `<p>${esc(tr("用户名与用户名称一致。管理员拥有完整控制台权限，包括节点管理和升级。保存后旧会话失效。关闭登录将清除密码，保留密钥绑定。"))}</p>` +
        `<label id="promote" class="check"><input type="checkbox">${esc(tr("确认授予完整管理权限"))}</label>`,
      (d) => {
        const args = { id: u.id, role: d.role, password: d.password || "" };
        if (d.role === "group_admin") {
          args.managedGroups = new FormData(modal.querySelector("form")).getAll(
            "managedGroup",
          );
          if (!args.managedGroups.length)
            throw Error(tr("请至少选择一个账号组"));
        }
        return call("configure-login", args, target);
      },
      tr("保存权限"),
    );
    const role = $("#modal [name=role]"),
      pw = $("#modal [name=password]"),
      promote = $("#promote");
    pw.autocomplete = "new-password";
    role.onchange = () => {
      $("#managedChoices").hidden = role.value !== "group_admin";
      pw.disabled = role.value === "disabled";
      promote.hidden = role.value !== "admin" || u.role === "admin";
      promote.querySelector("input").required = !promote.hidden;
    };
    role.onchange();
    return;
  }
  if (action === "p-test" || action.startsWith("p-report-"))
    return reportAction(action, index);
  if (action === "p-preview") {
    const g = generation;
    const d = await call("preview-daily", {
      displayName: $("#dailyForm [name=displayName]").value,
      includeDetails: $("#dailyForm [name=includeDetails]")?.checked,
    });
    if (g === generation) show(tr("日报预览 · 不发送"), dailyPreview(d));
    return;
  }
  if (action === "p-remove")
    return confirmOp(
      tr("删除飞书配置"),
      tr("删除 Webhook 与签名密钥并停止发送。"),
      "save-daily",
      { remove: true },
    );
}
async function saveDaily(form) {
  const data = Object.fromEntries(new FormData(form)),
    g = generation;
  const submit = form.querySelector(".primary");
  submit.disabled = true;
  try {
    await call("save-daily", {
      ...data,
      enabled: !!data.enabled,
      ...(data.revision ? {
        archive: !!data.archive, retry: !!data.retry,
        keepDays: Number(data.keepDays),
        intervals: data.intervals.split(/[,，]/).map(Number),
      } : {}),
      clearSecret: !!data.clearSecret,
      includeDetails: form.elements.includeDetails?.checked,
    });
    if (g === generation) {
      form.reset();
      await load();
      toast(tr("日报设置已保存"));
    }
  } catch (e) {
    toast(e.message);
  } finally {
    submit.disabled = false;
  }
}

let managedKeyGroups = [];
function managedPage(data) {
  managedKeyGroups = data.groups.map(({ id, name }) => ({ id, name }));
  const seen = new Map();
  for (const group of data.groups)
    for (const a of group.subscriptions) seen.set(a.name, a);
  const subs = [...seen.values()];
  const counts = subs.filter(
    (a) => !a.issue && Number.isFinite(a.resets?.count),
  );
  const credits = counts.reduce((n, a) => n + a.resets.count, 0);
  const resets = (r) => {
    if (!r) return "—";
    return (
      (r.count == null ? tr("未知") : fmt(r.count) + resetUnit(r.count)) +
      (r.byWindow
        ? sub(
            tr("5 小时 ") +
              fmt(r.fiveHour) +
              tr(" 次 · 每周 ") +
              fmt(r.weekly) +
              resetUnit(r.weekly),
          )
        : "") +
      (r.until ? sub(tr("最早到期 ") + when(r.until)) : "")
    );
  };
  const renderGroup = (g, index) => {
    const rules = periods
      .filter(([w]) => g.budgets[w])
      .map(([w, label]) => label + " " + ruleText(g.budgets[w]));
    const other = g.members - g.subscriptions.length;
    return panel(
      g.name,
      (rules.length ? hint(tr("组共享上限 · ") + rules.join(" / ")) : "") +
        (g.subscriptions.length
          ? table(
              [
                tr("订阅 / 套餐"),
                tr("状态"),
                tr("窗口剩余 / 自动重置"),
                tr("剩余重置次数"),
                tr("余额 / 本期截止"),
                tr("最近采样"),
              ],
              g.subscriptions.map((a) => [
                nameCell(
                  a.name.replace(/^订阅 /, () => tr("订阅") + " "),
                  [a.providerName || a.provider, a.plan]
                    .filter(Boolean)
                    .join(" · "),
                ),
                tag(...state(a)),
                windows(a, true),
                resets(a.resets),
                esc(a.balance ?? "—") + sub(when(a.until)),
                when(a.readAt),
              ]),
            )
          : empty(tr("暂无可显示的订阅"))) +
        (other
          ? hint(
              tr("另有 ") +
                other +
                tr(" 个成员为 API 上游或暂无匹配的订阅记录。"),
            )
          : ""),
      '<div class="actions">' +
        tag(
          fmt(g.members) +
            (g.members === 1 ? tr("一个成员", " 个成员") : tr(" 个成员")),
          "off",
        ) +
        (g.members
          ? button("p-group-key", tr("＋ 创建网关密钥"), index, "primary")
          : "") +
        "</div>",
    );
  };
  return (
    title(tr("我的账号组")) +
    tiles(
      [
        tr("管理组"),
        fmt(data.groups.length),
        data.groups.length === 1 ? tr("一组", "组") : tr("组"),
        tr("当前登录节点"),
      ],
      [tr("订阅账号"), fmt(data.subscriptions), tr("个"), tr("跨组去重")],
      [
        tr("读取异常"),
        fmt(subs.filter((a) => a.issue).length),
        tr("个"),
        tr("请联系管理员核查"),
      ],
      [
        tr("剩余重置次数"),
        counts.length ? fmt(credits) : "—",
        resetUnit(credits),
        tr("已知额度 · 跨组去重"),
      ],
    ) +
    (data.missing
      ? hint(tr("部分授权组已失效，请联系管理员更新登录权限。"))
      : "") +
    data.groups.map(renderGroup).join("") +
    hint(
      tr(
        "窗口会在到期时自动重置。手动使用重置次数需联系管理员。页面显示最近采样，刷新不会消耗次数。",
      ),
    )
  );
}

function dailyTabs() {
  return horizontalTabs([["daily", tr("日报配置")], ["dailyHistory", tr("历史日报")]], current, tr("飞书日报"));
}
function dailyOptions(o) {
  return '<input type="hidden" name="revision" value="' + esc(o.revision) + '">' +
    '<div class="daily-pair">' + field(tr("发送时间（北京时间）"), "sendAt", o.sendAt, "time") +
    '<label>' + esc(tr("保留天数")) + '<input required type="number" min="1" max="365" name="keepDays" value="' +
    esc(o.keepDays) + '"></label></div>' +
    check(tr("保存日报原文"), "archive", o.archive) +
    check(tr("明确限流或未连接时自动重试"), "retry", o.retry) +
    field(tr("重试间隔（分钟，最多 5 次）"), "intervals", o.intervals.join(", ")) +
    sub(tr("每个间隔为 1 至 60 分钟，用逗号分隔。自动重试需要保存原文。未确认接收时不会自动重发。")) +
    sub(tr("缩短保留期会清理过期日报及投递记录。修改配置会取消等待中的重试。"));
}
function dailyTime(at) {
  return at ? new Date(at * 1000).toLocaleString(languages.locale, {
    timeZone: "Asia/Shanghai", hourCycle: "h23",
  }) : "—";
}
function reportStatus(s) {
  const label = s === "发送未确认，请检查飞书群与机器人配置" ? tr("未确认") : localizedStatus(s);
  return tag(label, s === "已发送" ? "" : s === "等待重试" ? "warn" : "fail");
}
function historyPage(d) {
  const { total, sent } = d.recent;
  const filters = '<form class="search pad">' +
    queryField("from", tr("开始日期"), "date") + queryField("to", tr("结束日期"), "date") +
    pick("status", [["", tr("全部状态")], ["sent", tr("已发送")], ["issue", tr("未成功")],
      ["retry", tr("等待重试")], ["stats", tr("统计失败")]], query.status) +
    submitSearch() + '</form>';
  return title(tr("飞书日报")) + dailyTabs() +
    tiles([tr("近 30 天日报"), fmt(total), "", tr("当前节点")],
      [tr("投递成功"), fmt(sent), "", ""],
      [tr("未成功"), fmt(total-sent), "", tr("含未确认和重试中")],
      [tr("投递成功率"), total ? (sent*100/total).toFixed(2) + "%" : "—", "", ""]) +
    panel(tr("投递记录"), filters + table(
      [tr("日报日期"), tr("首次执行（北京时间）"), tr("投递状态"), tr("尝试次数"), tr("日报原文"), tr("操作")],
      d.rows.map(row => [esc(row.day), esc(dailyTime(row.at)),
        reportStatus(row.status) + (row.due ? sub(tr("下次重试") + " · " + dailyTime(row.due)) : ""),
        row.attempts ?? "—", row.archived ? button("p-report-view", tr("查看日报"), row.day) : sub(tr("未留存")),
        button("p-report-log", tr("投递详情"), row.day)])) + pager(d),
      button("reload", tr("刷新")));
}
function reportLog(d) {
  return '<div class="row">' + reportStatus(d.status) + sub(dailyTime(d.at) + " · " + tr("北京时间")) + '</div>' +
    (d.log.length ? table([tr("时间"), tr("触发方式"), tr("状态"), tr("耗时"), tr("诊断")],
      d.log.map(a => [esc(dailyTime(a.at)), esc(localizedStatus(a.source)), reportStatus(a.status),
        a.elapsed == null ? "—" : fmt(a.elapsed) + " ms",
        esc(a.code || "—") + sub(localizedStatus(a.reason) || "")])) :
      hint(tr("旧版仅记录了时间和结果，未保存原文或响应码。"))) +
    (d.due ? hint(tr("下次重试") + " · " + dailyTime(d.due)) : "") +
    (d.card || !d.log.length ? "" : hint(tr("此日报没有可用的原文。"))) +
    (d.card && !d.canResend && !d.due ? hint(tr("机器人或明细授权已变化，禁止补发。")) : "");
}
async function reportAction(action, id) {
  const g = generation, target = node;
  if (action === "p-test") {
    return show(tr("测试发送"), hint(tr("向已保存的机器人发送一条不含业务数据的测试消息。")),
      () => submitOnNode(g, target, "daily-test", { revision: id, confirm: true }), tr("确认发送"));
  }
  const d = await call("daily-detail", { day: id }, target);
  if (g !== generation || target !== node) return;
  const name = "magpie-" + d.day;
  if (action === "p-report-json" && d.card)
    return download(name + ".json", JSON.stringify(d.card, null, 2), "application/json");
  if (action === "p-report-html" && d.card)
    return download(name + ".html", '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">' +
      '<title>' + esc(name) + '</title><style>body{font:15px/1.6 system-ui;margin:3%;color:#203149}' +
      'td,th{padding:8px;border:1px solid #ccd6e0;text-align:left}table{border-collapse:collapse}' +
      '.scroller{overflow:auto}small{display:block;color:#586881}.report-grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}</style>' +
      dailyPreview(d), "text/html;charset=utf-8");
  const view = action === "p-report-view" && d.card;
  const tools = '<div class="actions report-tools">' +
    (view ? button("p-report-log", tr("投递详情"), id) +
      button("p-report-html", tr("下载 HTML"), id, "") + button("p-report-json", tr("下载 JSON"), id, "") :
      d.card ? button("p-report-view", tr("查看日报"), id) : "") + '</div>';
  const canSend = d.canResend || d.canRegenerate;
  const caution = d.canRegenerate
    ? tr("将重新统计当前近 24 小时并发送，统计窗口会改变。")
    : tr("将把原文再次发送到已保存的机器人。请先确认群内未收到，避免重复。");
  show((view ? tr("历史日报") : tr("投递详情")) + " · " + d.day,
    (view ? dailyPreview(d) : reportLog(d)) + tools + (canSend ? hint(caution) : ""),
    canSend ? () => submitOnNode(g, target, d.canResend ? "daily-resend" : "daily-regenerate",
      { day: id, attempts: d.attempts, revision: d.revision, confirm: true }) : null,
    d.canResend ? tr("确认补发原文") : tr("重新生成并发送"));
}
