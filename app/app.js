const $ = (s) => document.querySelector(s);
const getPages = () => ({
  overview: tr("运行概览"),
  live: tr("实时监控"),
  costs: tr("成本分析"),
  pools: tr("资源池策略"),
  fleet: tr("统一管理"),
  backups: tr("备份恢复"),
  security: tr("登录安全"),
  accounts: tr("订阅账号"),
  providers: tr("供应商与模型"),
  groups: tr("分组与路由"),
  users: tr("用户管理"),
  keys: tr("网关密钥"),
  usage: tr("用量分析"),
  logs: tr("请求日志"),
  alerts: tr("告警中心"),
  daily: tr("飞书日报"),
  audit: tr("操作审计"),
  nodes: tr("节点管理"),
  updates: tr("版本升级"),
});
const esc = (v) =>
  String(v ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const fmt = (v) => Number(v || 0).toLocaleString(languages.locale);
const short = (v) =>
  v >= 1e9
    ? (v / 1e9).toFixed(2) + "B"
    : v >= 1e6
      ? (v / 1e6).toFixed(2) + "M"
      : v >= 1e3
        ? (v / 1e3).toFixed(1) + "K"
        : fmt(v);
const when = (t) =>
  t ? new Date(t).toLocaleString(languages.locale, { hour12: false }) : "—";
const time = (t) =>
  t ? new Date(t).toLocaleTimeString(languages.locale, { hour12: false }) : "—";
const count = (d) =>
  (d.input || 0) + (d.output || 0) + (d.cache_read || 0) + (d.cache_write || 0);
const clamp = (n) => Math.min(100, Math.max(0, Number(n) || 0));
const tag = (s, c = "") => `<span class="tag ${c}">${esc(s)}</span>`;
const button = (a, t, i = "", c = "link") =>
  `<button type="button" class="${c}" data-action="${a}" data-i="${esc(i)}">${esc(t)}</button>`;
const empty = (t) => `<div class="empty">${esc(t)}</div>`;
const meter = (n, quota = false) =>
  `<div class="meter"><i class="${quota && n < 20 ? "low" : ""}" style="width:${clamp(n)}%"></i></div>`;
const title = (s, action = "") =>
  `<div class="title"><h1>${esc(s)}</h1><div class="actions">${action}</div></div>`;
const panel = (s, body, act = "") =>
  `<section class="panel">${s ? `<div class="row"><h2>${esc(s)}</h2>${act}</div>` : ""}${body}</section>`;
const table = (heads, rows) =>
  rows.length
    ? `<div class="scroller"><table><thead><tr>${heads.map((t) => `<th>${t}</th>`).join("")}</tr></thead><tbody>${rows.map((cells) => `<tr>${cells.map((v, j) => `<td data-label="${esc(heads[j])}">${v}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`
    : empty(tr("暂无匹配记录"));
const metric = (name, n, unit, info) =>
  `<div class="metric"><small>${name}</small><strong>${n}<em>${unit}</em></strong><small>${info}</small></div>`;
const modal = $("#modal");
const page = $("#page");
let current = "overview",
  node = "local",
  period = "last:24h",
  nodes = [],
  accounts = [],
  keys = [],
  offset = 0,
  filter = "",
  status = "",
  generation = 0,
  toastTimer,
  pollTimer;
function toast(s) {
  const box = modal.open ? $("#notice") : $("#toast");
  box.textContent = s;
  box.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    box.hidden = true;
  }, 4200);
}
function loggedOut() {
  resetChallenge();
  modal.close();
  samples = [];
  managedKeyGroups = [];
  wsData = null;
  accounts = [];
  keys = [];
  nodes = [];
  clearManagement();
  current = "overview";
  node = "local";
  period = "last:24h";
  offset = 0;
  filter = status = "";
  viewer = null;
  clearTimeout(toastTimer);
  $("#toast").hidden = true;
  $("#toast").textContent = "";
  $("nav").innerHTML = "";
  $("#identity").textContent = "";
  $("#node").innerHTML = "";
  $("#shell").hidden = true;
  $("#login").hidden = false;
  page.innerHTML = "";
  clearTimeout(pollTimer);
  generation++;
}
async function call(op, args = {}, target = node) {
  const res = await fetch("api", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-MC": "1" },
    body: JSON.stringify({ op, args, node: target }),
  });
  if (res.status === 401 && op !== "login-otp") loggedOut();
  if (!res.headers.get("content-type")?.includes("application/json"))
    throw Error(tr("控制台暂时无法连接"));
  const data = await res.json();
  if (!res.ok)
    throw Object.assign(Error(localizedStatus(data.error || "请求失败")), {
      status: res.status,
      source: data.error,
    });
  return data;
}
function go(target) {
  if (
    (period === "last:1h" && target !== "overview") ||
    (target === "overview" && ["last:5h", "last:168h"].includes(period))
  )
    period = "last:24h";
  if (target === "personal") {
    node = "local";
    $("#node").value = node;
  }
  query = {};
  current = target;
  offset = 0;
  status = "";
  filter = "";
  load();
}
function tabs() {
  return (
    '<div class="tabs">' +
    Object.entries({
      ...(current === "overview"
        ? { "last:1h": tr("近 1 小时"), "last:24h": tr("近 24 小时") }
        : { "last:5h": "5H", "last:24h": "24H", "last:168h": "7D" }),
      today: tr("今天"),
      "7d": tr("7 天"),
      "30d": tr("30 天"),
    })
      .map(([k, v]) => button("period", v, k, k === period ? "active" : ""))
      .join("") +
    "</div>"
  );
}
function plot(points, quota = false) {
  return points.length
    ? `<div class="plot"><canvas data-series="${esc(JSON.stringify(points))}" data-quota="${quota}" aria-label="${esc(quota ? tr("剩余额度") : tr("请求量"))}"></canvas><div class="tip" hidden></div></div>`
    : empty(tr("暂无历史数据"));
}
function draw(c) {
  const points = JSON.parse(c.dataset.series),
    quota = c.dataset.quota === "true";
  const w = c.clientWidth,
    h = c.clientHeight,
    d = window.devicePixelRatio || 1;
  if (!w) return;
  c.width = w * d;
  c.height = h * d;
  const color = chartColors();
  const g = c.getContext("2d");
  g.scale(d, d);
  g.font = "11px system-ui";
  const max = quota
    ? 100
    : Math.max(4, Math.ceil(Math.max(...points.map((p) => p[1])) / 4) * 4);
  const left = 42,
    bottom = h - 24,
    step = (w - left - 8) / points.length;
  const x = (i) => left + step * (i + 0.5),
    y = (n) => bottom - ((bottom - 12) * n) / max;
  for (let i = 0; i <= 4; i++) {
    const n = (i * max) / 4;
    g.fillStyle = color("dim");
    g.textAlign = "right";
    g.fillText(short(n) + (quota ? "%" : ""), left - 7, y(n) + 4);
    g.strokeStyle = color("edge");
    g.beginPath();
    g.moveTo(left, y(n));
    g.lineTo(w - 4, y(n));
    g.stroke();
  }
  const spacing = Math.max(1, Math.ceil(62 / step));
  points.forEach(([s, n], i) => {
    if (i % spacing === 0) {
      g.fillStyle = color("dim");
      g.textAlign = "center";
      g.fillText(s, Math.max(32, Math.min(w - 24, x(i))), h - 5);
    }
    if (!quota && n) {
      g.fillStyle = color("blue");
      const width = Math.min(36, step * 0.66);
      g.beginPath();
      g.roundRect(x(i) - width / 2, y(n), width, bottom - y(n), [4, 4, 0, 0]);
      g.fill();
    }
  });
  if (quota) {
    g.lineWidth = 2;
    g.strokeStyle = color("green");
    g.beginPath();
    points.forEach((p, i) => g.lineTo(x(i), y(p[1])));
    g.stroke();
    g.fillStyle = g.strokeStyle;
    g.beginPath();
    g.arc(x(points.length - 1), y(points.at(-1)[1]), 3, 0, Math.PI * 2);
    g.fill();
  }
  const tt = c.nextElementSibling;
  c.onpointermove = (e) => {
    const p =
      points[
        Math.max(
          0,
          Math.min(points.length - 1, Math.floor((e.offsetX - left) / step)),
        )
      ];
    tt.textContent =
      (p[2] || p[0]) + " · " + fmt(p[1]) + (quota ? "%" : tr(" 次"));
    tt.hidden = false;
    tt.style.left = Math.max(0, Math.min(e.offsetX, w - tt.offsetWidth)) + "px";
  };
  c.onpointerleave = () => (tt.hidden = true);
}
function charts() {
  document.querySelectorAll("canvas[data-series]").forEach(draw);
  document.querySelectorAll("canvas[data-lines]").forEach(drawLines);
}
window.onresize = charts;
function remaining(t) {
  const mins = Math.ceil((Date.parse(t) - Date.now()) / 60000);
  if (!Number.isFinite(mins)) return "—";
  if (mins <= 0) return tr("等待更新");
  const days = Math.floor(mins / 1440),
    hours = Math.floor(mins / 60) % 24;
  return (
    (days ? days + tr("天 ") : "") +
    (hours ? hours + tr("小时 ") : "") +
    (days ? "" : (mins % 60) + tr("分")) +
    tr("后重置")
  );
}
function windows(a, showTime = false) {
  return (
    a.windows
      .map((w) => {
        const n = w.remaining ?? (w.used != null ? 100 - w.used : null);
        const title =
          { "7 days": tr("每周"), Weekly: tr("每周"), "5 hours": tr("5 小时") }[
            w.name
          ] || w.name;
        return `<div class="window"><div class="row"><span>${esc(title)}</span><strong>${n === null ? "—" : clamp(n) + "%"}</strong></div>${meter(n, true)}<small title="${when(w.resetsAt)}" data-until="${esc(w.resetsAt)}">${remaining(w.resetsAt)}</small>${showTime && w.resetsAt ? sub(when(w.resetsAt)) : ""}</div>`;
      })
      .join("") || "—"
  );
}
function state(a) {
  if (a.on === false) return [tr("已停用"), "off"];
  if (a.issue) return [tr("读取异常"), "fail"];
  if (a.windows.some((w) => w.remaining === 0 || w.used === 100))
    return [tr("额度耗尽"), "fail"];
  if (
    a.windows.some(
      (w) => (w.remaining != null && w.remaining <= 20) || w.used >= 80,
    )
  )
    return [tr("额度偏低"), "warn"];
  if (!a.windows.length && !a.balance) return [tr("待同步"), "off"];
  return [tr("正常"), ""];
}
function accountTable(rows, full) {
  const headers = [
    tr("订阅账号"),
    tr("状态"),
    tr("剩余额度"),
    tr("积分 / 余额"),
    tr("本期截止"),
  ];
  if (full) headers.push(tr("最近调用"));
  return table(
    [...headers, tr("操作")],
    rows.map((a) => {
      const i = accounts.indexOf(a);
      const cells = [
        `<span class="name" title="${esc(a.user)}">${esc(a.alias || a.label || a.user || a.provider)}</span><small>${esc(a.providerName || a.provider)} · ${esc(a.plan?.toUpperCase() || "—")}</small>`,
        tag(...state(a)),
        windows(a),
        esc(a.balance || "—"),
        a.until ? new Date(a.until).toLocaleDateString(languages.locale) : "—",
      ];
      if (full) cells.push(when(a.lastServedAt));
      cells.push(
        button("detail", tr("详情"), i) +
          (full && a.pin
            ? button("alias", tr("备注"), i) +
              button(
                a.on === false ? "enable" : "disable",
                a.on === false ? tr("启用") : tr("停用"),
                i,
              )
            : ""),
      );
      return cells;
    }),
  );
}
function search(placeholder, options) {
  return `<form class="search" id="search"><input name="q" placeholder="${esc(placeholder)}" value="${esc(filter)}"><select name="status">${options.map(([v, t]) => `<option value="${v}" ${v === status ? "selected" : ""}>${t}</option>`).join("")}</select><button>${esc(tr("查询"))}</button></form>`;
}
function accountPage() {
  const rows = accounts.filter(
    (a) =>
      (!status || state(a)[0] === status) &&
      [
        a.provider,
        a.providerName,
        a.label,
        a.alias,
        a.user,
        a.plan,
        ...groupNames(a),
      ]
        .join(" ")
        .toLowerCase()
        .includes(filter.toLowerCase()),
  );
  return (
    title(
      tr("订阅账号"),
      button("refresh", tr("刷新额度"), "", "") +
        button("m-batch", tr("批量管理"), "", "") +
        button("m-signin", tr("＋ 添加订阅"), "", "primary"),
    ) +
    panel(
      tr("账号列表 · ") + rows.length,
      subscriptionTable(rows),
      search(tr("搜索账号、套餐或分组"), [
        ["", tr("全部状态")],
        ...Array.from(new Set(accounts.map((a) => state(a)[0])), (s) => [s, s]),
      ]),
    )
  );
}
function ranks(rows, total, mode) {
  const sorted = rows
    .slice()
    .sort((a, b) => b.calls - a.calls)
    .slice(0, mode === "overview" ? 4 : 10);
  return sorted.length
    ? '<div class="rank">' +
        sorted
          .map(
            (r) =>
              `<div><div class="row"><span class="name">${esc(r.callerKeyName || r.name || r.id || tr("未命名"))}</span><span>${fmt(r.calls)} ${esc(tr("次"))}</span></div>${meter((r.calls / Math.max(total, 1)) * 100)}</div>`,
          )
          .join("") +
        "</div>"
    : empty(tr("暂无调用"));
}
function dashboard(d) {
  const summary =
    metric(
      tr("缓存读取"),
      short(d.cache_read),
      "Token",
      tr("命中率 ") + ((d.cache_hit_rate || 0) * 100).toFixed(1) + "%",
    ) +
    metric(
      tr("调用次数"),
      fmt(d.calls),
      tr("次"),
      tr("错误 ") +
        fmt(d.errors) +
        tr(" 次 · 取消 ") +
        fmt(d.canceled) +
        tr(" 次"),
    ) +
    metric(
      tr("Token 总量"),
      short(count(d)),
      "",
      tr("含缓存 ") + short((d.cache_read || 0) + (d.cache_write || 0)),
    ) +
    metric(
      tr("输出量"),
      short(d.output),
      "Token",
      tr("输入 ") + short(d.input),
    );
  const plotData = d.series.map((p) => [
    d.bucket === "hour" ? p.label + ":00" : p.label,
    p.calls,
    when(p.time),
  ]);
  const chart = panel(
    tr("请求趋势"),
    plot(plotData),
    `<small>${esc(tr("节点时间 · 次"))}</small>`,
  );
  const models = panel(tr("模型调用"), ranks(d.model, d.calls, current));
  return (
    title(getPages()[current], tabs()) +
    usageFilters(d) +
    `<div class="summary">${summary}</div><div class="grid">${chart + models}</div>` +
    (panel(
      tr("按密钥统计"),
      table(
        [
          tr("用户"),
          tr("密钥"),
          tr("请求"),
          tr("错误"),
          tr("输入"),
          tr("输出"),
          tr("缓存读取"),
          tr("估算费用"),
        ],
        d.callerKey.map((r) => [
          esc(keys.find((k) => k.id === r.id)?.userName || "—"),
          esc(r.callerKeyName || r.name || r.id),
          fmt(r.calls),
          fmt(r.errors),
          fmt(r.input),
          fmt(r.output),
          fmt(r.cache_read),
          money(r.cost),
        ]),
      ),
    ) +
      panel(tr("客户端调用"), ranks(d.agent, d.calls)))
  );
}
async function nodePage() {
  const results = await Promise.allSettled(
    nodes.map(async (n) => {
      const [info, subs] = await Promise.all([
        call("info", {}, n.id),
        call("subscriptions", {}, n.id),
      ]);
      return [info, subs];
    }),
  );
  const subscriptions = results.flatMap((result, i) =>
    (result.value?.[1] || []).map((account) => [
      button("switch", nodes[i].name, i),
      esc(account.alias || account.label || account.user),
      esc(account.plan?.toUpperCase() || "—"),
      tag(...state(account)),
      windows(account),
      esc(account.balance || "—"),
      when(account.readAt),
    ]),
  );
  return (
    title(
      tr("节点管理"),
      button("add-node", tr("＋ 添加节点"), "", "primary"),
    ) +
    panel(
      tr("已接入节点"),
      table(
        [
          tr("节点"),
          tr("状态"),
          "Magpie",
          tr("控制台"),
          tr("已启用 / 订阅"),
          tr("操作"),
        ],
        nodes.map((n, i) => {
          const [v, subs] = results[i].value || [{}, []];
          return [
            esc(n.name) + "<small>" + esc(n.url || tr("本机")) + "</small>",
            v.version ? tag(tr("在线")) : tag(tr("离线"), "fail"),
            esc(v.magpie || "—"),
            esc(v.version || "—"),
            v.version
              ? subs.filter((a) => a.on !== false).length + " / " + subs.length
              : "—",
            button("switch", tr("查看"), i) +
              (n.url
                ? button("remove-node", tr("移除"), i, "link danger")
                : ""),
          ];
        }),
      ),
    ) +
    panel(
      tr("各节点订阅额度"),
      table(
        [
          tr("节点"),
          tr("账号"),
          tr("套餐"),
          tr("状态"),
          tr("剩余额度"),
          tr("余额"),
          tr("采样时间"),
        ],
        subscriptions,
      ),
    )
  );
}
// Compare reported stable releases only. A preview or a vendor build is ambiguous.
function releaseNumber(value) {
  if (typeof value !== "string") return "";
  const n = value.trim().replace(/^v/i, "");
  return /^(0|[1-9]\d{0,4})\.(0|[1-9]\d{0,4})\.(0|[1-9]\d{0,7})$/.test(n)
    ? n
    : "";
}
function compareRelease(left, right) {
  const a = releaseNumber(left), b = releaseNumber(right);
  if (!a || !b) return null;
  const target = b.split(".");
  for (const [i, part] of a.split(".").entries()) {
    const diff = Number(part) - Number(target[i]);
    if (diff) return Math.sign(diff);
  }
  return 0;
}
function releaseLink(version) {
  return projectLink(
    "https://github.com/yetone/magpie-releases/releases/tag/v" + version,
    "v" + version,
  );
}
function gatewayNotices(version) {
  // Only reviewed release notes. Never render upstream HTML or infer affected builds.
  const fixes = [
    ["0.1.8055", tr("Magpie 通过 HTTPS 获取 OIDC 签名公钥。")],
    ["0.1.8052", tr("修复 ChatGPT 额度重置后可能回到旧读数的问题。")],
    ["0.1.8045", tr("紧急修复：开启脱敏时，防止回复中的自动加载地址泄露受保护的值。")],
    ["0.1.8029", tr("隔离不同请求的图片引用，避免路由分类器误用其他请求的图片。")],
    ["0.1.8028", tr("对续接的完整对话执行资源限制，超限时返回 HTTP 413。")],
    ["0.1.7985", tr("禁止临时网关密钥消耗 Codex 重置次数或更新网关。")],
    ["0.1.7940", tr("修复大请求可能导致网关退出的问题。")],
    ["0.1.7936", tr("限制流式响应的内存占用。")],
    ["0.1.7933", tr("限制拒绝消息中透露的账号、邮箱和密钥名称。")],
    ["0.1.7932", tr("隔离供应商和 MCP 响应，防止网页借用网关权限。")],
    ["0.1.7928", tr("加强 MCP 工具可见范围和禁用设置的保护。")],
    ["0.1.7892", tr("轮换时撤销旧值签发的临时密钥，并修正小额限额。")],
  ];
  const known = releaseNumber(version);
  const rows = fixes.filter(([v]) => !known || compareRelease(known, v) < 0);
  const summary = !known
    ? tr("无法确定节点版本。请核实实际版本后对照以下修复。")
    : rows.length
      ? tr("以下修复发布晚于节点上报版本。请核对适用范围和回补情况。")
      : tr("节点上报版本已达到所列修复版本。请继续检查官方更新。");
  return `<div class="release-notes project-info">
    ${tag(tr("安全与稳定性"), rows.length ? "warn" : "off")}
    <p>${esc(summary)}</p>
    ${rows.length ? "<ul>" + rows.map(([v, note]) =>
      `<li>${releaseLink(v)} ${esc(note)}</li>`).join("") + "</ul>" : ""}
    <small>${esc(tr("精选发布说明，核对至 v0.1.8055。版本比较不能确认修复已生效。"))}</small>
  </div>`;
}
function updates(v) {
  const reported = v.pending ? tr("未知") : v.magpie || tr("未知");
  const controls = v.externalUpdates || v.pending ? "" :
    button("upgrade", tr("升级网关"), "", "primary") +
    (v.previousMagpie ? button("rollback", tr("回退网关"), "magpie") : "");
  const magpie = `<div class="pad">
    <h2>Magpie · ${esc(reported)}</h2>
    <p>${esc(v.externalUpdates
      ? tr("请使用部署工具升级网关及控制台镜像。当前节点未启用在线升级服务。")
      : tr("从官方镜像仓库拉取指定版本，重建网关容器。"))}</p>
    <div id="release" role="status" class="project-info"></div>
    <div class="actions">${button("latest", tr("检查更新"), reported, "")}${controls}</div>
    ${gatewayNotices(reported)}
  </div>`;
  if (v.externalUpdates)
    return title(tr("版本升级")) + panel(tr("外部部署 · v") + esc(v.version), magpie);
  const self = v.pending ? "" : `<div class="pad"><h2>Magpie Console · ${esc(v.version)}</h2><p>${esc(tr("填写签名更新包的 HTTPS 地址，或上传 update.json。"))}</p><div class="actions">${button("install", tr("更新控制台"), "", "primary")}${v.previousConsole ? button("rollback", tr("回退控制台"), "console") : ""}</div></div>`;
  return (
    title(tr("版本升级")) +
    panel("", magpie) +
    (self ? panel("", self) : "") +
    panel(
      tr("任务状态"),
      `<div class="pad">${v.pending ? tr("正在处理，请稍候") : esc(localizedStatus(v.message) || tr("暂无记录"))} <small>${when(v.updated * 1000)}</small></div>`,
    )
  );
}
async function load() {
  const g = ++generation;
  clearTimeout(pollTimer);
  document.querySelectorAll("nav button").forEach((b) => {
    const active = b.dataset.i === systemGroup(current)[0];
    b.classList.toggle("active", active);
    if (active) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
  });
  $("#node").parentElement.hidden = [
    "personal",
    "managed",
    "security",
    "fleet",
  ].includes(current);
  $("#sync").textContent = tr("同步中…");
  page.innerHTML = empty(tr("正在读取节点数据…"));
  try {
    let html;
    if (
      ["live", "costs", "pools", "fleet", "backups", "security"].includes(
        current,
      )
    ) {
      html = await workspacePage(g);
    } else if (current === "managed") {
      const data = await call("managed-groups", {}, "local");
      if (g !== generation) return;
      html = managedPage(data);
    } else if (current === "personal") {
      const data = await call(
        "personal",
        {
          period,
          offset,
          callerKey: query.callerKey || "",
          model: query.model || "",
          failed: status,
        },
        "local",
      );
      if (g !== generation) return;
      html = personalPage(data);
    } else if (current === "alerts") {
      const events = await call(
        "alerts",
        timedQuery({ ...query, offset, limit: 25 }),
      );
      if (g !== generation) return;
      html = alertPage(events);
    } else if (current === "dailyHistory") {
      const settings = await call("daily");
      if (g !== generation) return;
      if (settings.options) {
        html = historyPage(await call("daily-history", { ...query, offset }));
      } else {
        current = "daily";
        html = dailyPage(settings);
      }
    } else if (current === "daily") {
      html = dailyPage(await call("daily"));
    } else if (current === "overview") {
      const [a, d, c] = await Promise.all([
        call("subscriptions"),
        call("dashboard", { period }),
        call("concurrency"),
      ]);
      if (g !== generation) return;
      accounts = a;
      html = overviewPage(d, c);
    } else if (current !== "nodes" && current !== "updates")
      html = await managementPage(g);
    else if (current === "nodes") html = await nodePage();
    else {
      const v = await call("info");
      html = updates(v);
      if (v.pending && g === generation) pollTimer = setTimeout(load, 3000);
    }
    if (g !== generation) return;
    page.innerHTML = systemTabs() + html;
    page.querySelectorAll(".system-tabs .active").forEach((tab) => {
      tab.parentElement.scrollLeft = Math.max(0, tab.offsetLeft - tab.parentElement.clientWidth + tab.offsetWidth + 12);
    });
    charts();
    $("#sync").textContent = time(Date.now()) + tr(" 已同步");
  } catch (e) {
    if (g !== generation) return;
    page.innerHTML = systemTabs() + empty(e.message) + button("reload", tr("重新连接"));
    $("#sync").textContent = tr("同步失败");
  }
}
function renderIdentity() {
  const admin = viewer.role === "admin",
    groupAdmin = viewer.role === "group_admin";
  $("#identity").textContent = viewer.id
    ? viewer.name +
      " · " +
      (admin ? tr("管理员") : groupAdmin ? tr("组管理员") : tr("普通用户"))
    : viewer.name;
}
async function start() {
  viewer = await call("me", {}, "local");
  const admin = viewer.role === "admin";
  renderNavigation(admin);
  const groupAdmin = viewer.role === "group_admin";
  if (!admin && !["security", "personal"].includes(current))
    current = groupAdmin ? "managed" : "personal";
  renderIdentity();
  $("#node").parentElement.hidden = !admin;
  nodes = admin ? await call("nodes") : [];
  if (!nodes.some((n) => n.id === node)) node = "local";
  $("#node").innerHTML = nodes
    .map((n) => `<option value="${esc(n.id)}">${esc(n.name)}</option>`)
    .join("");
  $("#node").value = node;
  $("#login").hidden = true;
  $("#shell").hidden = false;
  $("#version").textContent = "v" + viewer.version;
  await load();
}
const field = (text, key, val = "", type = "text", required = true) =>
  `<label>${esc(text)}<input name="${key}" type="${type}" value="${esc(val)}" ${required ? "required" : ""} autocomplete="off"></label>`;
function show(name, html, submit, ok = tr("确认")) {
  modal.innerHTML = `<form><div class="row"><h2>${esc(name)}</h2><button type="button" data-action="close" class="link" aria-label="${esc(tr("关闭"))}">✕</button></div>${html}<p class="bad" id="notice" role="alert" hidden></p>${submit ? `<div class="actions"><button type="button" data-action="close">${esc(tr("取消"))}</button><button class="primary">${ok}</button></div>` : ""}</form>`;
  if (!modal.open) modal.showModal();
  modal.scrollTop = 0;
  charts();
  modal.querySelector("form").onsubmit = async (e) => {
    e.preventDefault();
    if (!submit) return;
    const btn = e.submitter || e.target.querySelector(".primary");
    if (btn.disabled) return;
    btn.disabled = true;
    try {
      const res = await submit(Object.fromEntries(new FormData(e.target)));
      if (res === false) return;
      modal.close();
      if (res?.secret) {
        show(
          tr("请保存新密钥"),
          (res.groupId
            ? `<p>${esc(tr("已固定到当前账号组。"))}` +
              (res.off
                ? tr("受配额或策略限制，密钥当前暂停。")
                : tr("可在「我的用量」查看密钥和归属。")) +
              "</p>"
            : "") +
            esc(localizedStatus(res.warning) || "") +
            `<p>${esc(tr("完整密钥仅在这里显示。请复制并安全保存，关闭后无法再次读取。"))}</p>` +
            `<textarea id="gatewaySecret" aria-label="${esc(tr("完整网关密钥"))}" readonly autocomplete="off" spellcheck="false" rows="4"></textarea>` +
            '<div class="actions">' +
            button("copy-secret", tr("复制完整密钥"), "", "primary") +
            button("close", tr("关闭"), "", "") +
            '</div><p role="status" id="copyResult"></p>',
        );
        $("#gatewaySecret").value = res.secret;
        await load();
      } else {
        await start();
        toast(
          localizedStatus(res?.warning) ||
            (res?.pending ? tr("升级任务已提交") : tr("操作成功")),
        );
      }
    } catch (err) {
      toast(err.message);
    } finally {
      btn.disabled = false;
    }
  };
}
modal.onclose = () => {
  if (!modal.open) modal.innerHTML = "";
};
function oauth(r) {
  if (r.state === "done") {
    modal.close();
    load();
    toast(tr("授权完成"));
    return;
  }
  if (["failed", "canceled"].includes(r.state))
    throw Error(tr("授权已结束，请重新添加"));
  const link = r.url?.startsWith("https://")
    ? `<p><a href="${esc(r.url)}" rel="noreferrer" target="_blank">${esc(tr("打开官方授权页 ↗"))}</a></p>`
    : `<p>${esc(tr("正在准备授权链接"))}</p>`;
  const input = r.pasteCode
    ? field(tr("粘贴授权码"), "url", "", "text", false)
    : r.pasteCallback
      ? field(tr("浏览器跳转后，粘贴完整回调网址"), "url", "", "url", false)
      : "";
  show(
    tr("授权 · ") + (r.agent || tr("订阅")),
    link +
      (r.code ? `<p>${esc(tr("设备码"))} ` + esc(r.code) + "</p>" : "") +
      input +
      button("cancel", tr("终止授权"), r.id),
    async (data) => {
      if (data.url) await call("callback", { id: r.id, url: data.url });
      oauth(await call("check-signin", { id: r.id }));
      return false;
    },
    tr("检查授权结果"),
  );
}
async function copyGatewaySecret() {
  const field = $("#gatewaySecret"),
    feedback = $("#copyResult");
  if (!modal.open || !field?.value) return;
  try {
    await navigator.clipboard.writeText(field.value);
    feedback.textContent = tr("完整密钥已复制");
  } catch {
    if (!modal.open || !field.isConnected) return;
    field.focus();
    field.select();
    feedback.textContent = tr(
      "浏览器未允许自动复制。已选中完整密钥，请按 ⌘C、Ctrl+C 或长按复制。",
    );
  }
}
const projectHome = "https://github.com/myradish/magpie-console";
// Keep destinations out of language packs.
const patreonPublished = true;
function projectLink(url, label) {
  return `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">${esc(label)} ${icon("external")}</a>`;
}
function communityLinks() {
  return `<div class="project-links">
    ${projectLink(projectHome, tr("在 GitHub 上加星"))}
    ${projectLink(projectHome + "/issues", tr("提交反馈"))}
  </div>`;
}
function showSupport() {
  if (!viewer?.supportVisible) return;
  const platforms = [projectLink("https://afdian.com/a/myradish", tr("爱发电"))];
  if (patreonPublished) {
    platforms.push(projectLink("https://www.patreon.com/c/myradish", "Patreon"));
    if (!languages.locale.startsWith("zh")) platforms.reverse();
  }
  const qr = (name, label) =>
    `<a class="project-code" href="${name}.png" target="_blank" rel="noopener noreferrer">
      <img src="${name}.png" alt="${esc(label)}" width="192" height="192">
      <span>${esc(label)} ${icon("external")}</span>
    </a>`;
  show(
    tr("支持 Magpie Console"),
    `<div class="project-info">
      <p>${esc(tr("感谢你使用 Magpie Console。你的赞助将帮助 myradish 持续维护项目、修复问题和完善文档。"))}</p>
      <div class="project-platforms">${platforms.join("")}</div>
      <p>${esc(tr("点击收款码可查看大图。请在付款前核对收款人。赞助完全自愿，不影响任何功能。"))}</p>
      <div class="project-codes">
        ${qr("wxpay", tr("微信支付"))}
        ${qr("alipay", tr("支付宝"))}
      </div>
      ${communityLinks()}
    </div>`,
  );
}
function showAbout() {
  const admin = viewer.role === "admin";
  const row = (title, value) =>
    `<div><dt>${esc(title)}</dt><dd>${value}</dd></div>`;
  show(
    tr("关于项目"),
    `<div class="project-info">
      <dl>
        ${row("Magpie Console", "v" + esc(viewer.version))}
        ${row(tr("维护者"), projectLink("https://github.com/myradish", "myradish"))}
        ${row(tr("开源协议"), projectLink(projectHome + "/blob/main/LICENSE", "MIT"))}
        ${row(tr("上游项目"), projectLink("https://github.com/yetone/magpie", "Magpie"))}
        ${row(tr("项目主页"), projectLink(projectHome, "GitHub"))}
        ${row(tr("更新记录"), projectLink(projectHome + "/blob/main/CHANGELOG.md", "CHANGELOG"))}
      </dl>
      <div class="project-links">
        ${projectLink(projectHome + "/issues", tr("提交反馈"))}
        ${viewer.supportVisible ? button("support", tr("支持项目")) : ""}
      </div>
      ${admin ? `<label class="check"><input type="checkbox" name="visible" ${viewer.supportVisible ? "checked" : ""}>${esc(tr("向本控制台的所有用户显示赞助入口"))}</label>` : ""}
    </div>`,
    admin ? (form) => call("support-visibility", { visible: form.visible === "on" }, "local") : null,
    tr("保存设置"),
  );
}

async function checkGatewayRelease(reported) {
  const g = generation, target = node;
  let latest = "";
  try {
    const result = await call("latest", {}, target);
    latest = releaseNumber(result?.version);
  } catch {
    // Keep manual controls and the reviewed notes available offline.
  }
  if (g !== generation || target !== node) return;
  const state = $("#release");
  const upgrade = page.querySelector('[data-action="upgrade"]');
  const diff = compareRelease(reported, latest);
  const message = !latest
    ? tr("无法确认官方稳定版，请稍后重试。")
    : diff === null
      ? tr("请核实节点版本后再选择升级目标。")
      : diff > 0
        ? tr("节点版本高于官方稳定版，未推荐降级。")
        : diff === 0 ? tr("已是最新版本") : tr("有新版本可用");
  state.innerHTML = (latest
    ? esc(tr("官方发布版本 · ")) + releaseLink(latest) + " · "
    : "") + esc(message);
  if (!upgrade) return;
  upgrade.dataset.i = diff === -1 ? latest : "";
  upgrade.disabled = diff === 0 || diff === 1;
  upgrade.className = upgrade.disabled ? "up-to-date" : "primary";
  upgrade.textContent = diff === 0 ? tr("已是最新版本") : tr("升级网关");
}
function submitOnNode(g, target, op, args) {
  if (g !== generation || node !== target)
    throw Error(tr("节点或页面已变化，请重新确认。"));
  return call(op, args, target);
}
async function confirmRotation(key) {
  const g = generation, target = node, id = key.id;
  let version = "";
  try {
    const info = await call("info", {}, target);
    if (!info.pending) version = releaseNumber(info.magpie);
  } catch {
    // An older peer may be unable to report a version.
  }
  if (g !== generation || node !== target || modal.open) return;
  const diff = compareRelease(version, "0.1.7892");
  const note = diff === null
    ? tr("无法确认网关版本。请手动核对临时密钥和路由、用量实时连接。")
    : diff < 0
      ? tr("此版本轮换后，旧值签发的临时密钥可能有效至到期。请手动核对并撤销，检查路由、用量实时连接。")
      : tr("按此版本的规则，旧值签发的临时密钥将失效，路由和用量实时连接将断开。升级前已轮换的历史密钥仍需手动核查。");
  show(
    tr("轮换网关密钥"),
    nameCell(key.name, key.masked) +
      `<p>${esc(tr("已有密钥无法再次读取。轮换后可复制新密钥，旧密钥会立即失效，所有使用它的客户端都需要更新。"))}</p>
       <div class="release-notes project-info">
         ${tag("Magpie · " + (version || tr("未知")), "warn")}
         <p>${esc(note)}</p>${releaseLink("0.1.7892")}
       </div>`,
    () => submitOnNode(g, target, "rotate-key", { id }),
    tr("确认轮换"),
  );
}

async function action(a, i) {
  if (a === "support") return showSupport();
  if (a === "about") return showAbout();
  if (a === "theme") {
    preferredTheme = i;
    try {
      localStorage.setItem(themeKey, i);
    } catch {}
    applyTheme();
    charts();
    return;
  }
  if (a === "copy-secret") return copyGatewaySecret();
  if (a.startsWith("ws-")) return workspaceAction(a.slice(3), i);
  if (a.startsWith("p-")) return portalAction(a, i);
  if (a.startsWith("m-")) return managementAction(a.slice(2), i);
  if (a === "go") go(i);
  else if (a === "reload") await load();
  else if (a === "logout") {
    await call("logout");
    loggedOut();
    renderSSO(await call("auth-options", {}, "local"));
  } else if (a === "close") modal.close();
  else if (a === "period") {
    period = i;
    offset = 0;
    await load();
  } else if (a === "prev" || a === "next") {
    offset += a === "prev" ? -25 : 25;
    await load();
  } else if (a === "switch") {
    node = nodes[i].id;
    $("#node").value = node;
    go("overview");
  } else if (a === "refresh") {
    await call("refresh");
    await load();
    toast(tr("已读取最新额度"));
  } else if (a === "detail") {
    const r = accounts[i],
      g = generation;
    const lines = await call("history", { provider: r.provider, user: r.user });
    if (g !== generation) return;
    const info = [
      [tr("账号"), r.user],
      [tr("订阅套餐"), r.plan],
      [tr("本期截止"), when(r.until)],
      [tr("余额"), r.balance],
      [tr("最近调用"), when(r.lastServedAt)],
      [tr("额度采样"), when(r.readAt)],
    ];
    show(
      tr("订阅详情"),
      "<dl>" +
        info
          .map(([k, v]) => `<dt>${k}</dt><dd>${esc(v || "—")}</dd>`)
          .join("") +
        "</dl>" +
        windows(r) +
        lines
          .map(
            (l) =>
              "<p>" +
              esc(l.name) +
              ` ${esc(tr("· 剩余额度历史"))}</p>` +
              plot(
                l.points.map((p) => [
                  time(p.at).slice(0, 5),
                  p.left,
                  when(p.at),
                ]),
                true,
              ),
          )
          .join(""),
    );
  } else if (a === "cancel") {
    await call(a, { id: i });
    modal.close();
  } else if (a === "alias")
    show(
      tr("账号备注"),
      field(tr("名称，留空恢复默认"), "name", accounts[i].alias, "text", false),
      (data) => call(a, { ...data, pin: accounts[i].pin }),
    );
  else if (a === "disable" || a === "enable")
    show(
      a === "disable" ? tr("停用订阅") : tr("启用订阅"),
      "<p>" +
        esc(accounts[i].user) +
        ` ${esc(tr("· 将改变该账号参与请求路由的状态。"))}</p>`,
      () => call(a, { pin: accounts[i].pin }),
    );
  else if (a === "rename-key")
    show(tr("修改名称"), field(tr("名称"), "name", keys[i]?.name), (data) =>
      call(a, { ...data, id: keys[i]?.id }),
    );
  else if (a === "rotate-key") return confirmRotation(keys[i]);
  else if (a.endsWith("-key"))
    show(
      {
        "on-key": tr("启用"),
        "off-key": tr("停用"),
        "remove-key": tr("删除"),
      }[a] +
        " · " +
        tr("密钥"),
      "<p>" +
        esc(keys[i].name) +
        (a === "on-key" ? tr(" 将恢复访问。") : tr(" 的当前密钥将停止使用。")) +
        "</p>",
      () => call(a, { id: keys[i].id }),
    );
  else if (a === "add-node")
    show(
      tr("添加节点"),
      field(tr("节点名称"), "name") +
        field(tr("远端控制台地址，含 /magpie-console/"), "url", "", "url") +
        field(tr("节点令牌 PEER_TOKEN"), "token", "", "password"),
      (data) => call(a, data),
      tr("验证并添加"),
    );
  else if (a === "remove-node")
    show(
      tr("移除节点"),
      `<p>${esc(tr("从列表移除"))} ` +
        esc(nodes[i].name) +
        ` ${esc(tr("的连接配置。"))}</p>`,
      () => call(a, { id: nodes[i].id }),
    );
  else if (a === "latest") return checkGatewayRelease(i);
  else if (a === "upgrade") {
    const g = generation, target = node;
    show(
      tr("升级 Magpie"),
      `<p>${esc(tr("升级期间网关会短暂中断，请避开正在执行的请求。"))}</p>` +
        field(tr("官方版本号"), "version", i),
      (data) => submitOnNode(g, target, a, data),
      tr("开始升级"),
    );
  } else if (a === "install")
    show(
      tr("更新控制台"),
      field(tr("签名更新包 HTTPS 地址"), "url", "", "url", false) +
        field(tr("或上传签名包"), "file", "", "file", false) +
        `<p>${esc(tr("更新完成后需重新登录。"))}</p>`,
      async (data) => {
        if (data.file.size > 2 * 1024 * 1024) throw Error(tr("文件超过 2 MB"));
        if (data.file.size)
          return call(a, { package: JSON.parse(await data.file.text()) });
        return call(a, { url: data.url });
      },
      tr("校验并安装"),
    );
  else if (a === "rollback")
    show(
      tr("回退版本"),
      `<p>${esc(tr("恢复上一个版本并重启对应服务。"))}</p>`,
      () => call(a, { target: i }),
    );
}
const getSections = () => [
  [
    tr("工作台"),
    ["overview", "live", "usage", "costs", "logs", "managed", "personal"],
  ],
  [tr("资源接入"), ["accounts", "providers", "groups", "pools"]],
  [tr("访问管理"), ["users", "keys"]],
  [tr("系统"), ["alerts", "nodes", "security", "audit", "updates"]],
];
const icons = {
  support: "M12 21 3.5 12.5a5.7 5.7 0 0 1 8-8l.5.5.5-.5a5.7 5.7 0 0 1 8 8Z",
  about: "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M12 11v6m0-10v.2",
  external: "M7 17 18 6M7 6h11v11",
  live: "M2 12h5l3-8 4 16 3-8h5",
  costs: "M12 2v20M18 6H9a4 4 0 0 0 0 8h6a3 3 0 0 1 0 6H6",
  pools: "M3 6l9-4 9 4-9 4zM3 12l9 4 9-4M3 18l9 4 9-4",
  fleet: "M2 3h8v6H2zM14 3h8v6h-8zM6 9v5h12V9M12 14v7M8 21h8",
  security: "M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3M12 14v3",
  backups: "M3 7h18v14H3zM2 3h20v4H2zM9 12h6",
  overview: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  usage: "M3 3v18h18M8 16v-5m5 5V6m5 10V9",
  logs: "M5 3h14v18H5zM9 8h6m-6 4h6m-6 4h4",
  personal: "M4 21a8 8 0 0 1 16 0M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0",
  accounts: "M3 5h18v14H3zM3 10h18M7 15h4",
  providers: "M12 2 3 7v10l9 5 9-5V7ZM3 7l9 5 9-5M12 12v10",
  managed: "M3 4h18v16H3zM3 9h18M8 9v11M12 13h5M12 16h3",
  groups: "M9 3h6v5H9zM2 16h6v5H2zM16 16h6v5h-6zM12 8v4M5 16v-4h14v4",
  users:
    "M2 20a7 7 0 0 1 14 0M13 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M17 4a4 4 0 0 1 0 7m1 3q4 1 4 6",
  keys: "M11 13a6 6 0 1 1 3 3l-2 2H9v3H3v-4zM16 8h.1",
  alerts: "M4 17h16l-2-4V9a6 6 0 0 0-12 0v4zM10 21h4M12 2v1",
  daily: "M3 6h18v14H3zM7 3v5m10-5v5M3 11h18m-13 4h5",
  nodes: "M3 4h18v6H3zM3 14h18v6H3zM7 7h1M7 17h1",
  audit: "M12 2 4 5v6q0 7 8 11 8-4 8-11V5zM8 12l3 3 5-6",
  updates: "M12 16V3M6 9l6-6 6 6M4 16v5h16v-5",
  sun: "M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5",
  moon: "M21 14A9 9 0 0 1 10 3a9.1 9.1 0 1 0 11 11Z",
  clock: "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M12 7v5l3 2",
  pulse: "M2 12h5l3-8 4 16 3-8h5",
};
const icon = (key) =>
  `<svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path d="${icons[key]}"/></svg>`;
function systemGroup(id) {
  if (viewer?.role === "admin") {
    if (["alerts", "daily", "dailyHistory"].includes(id)) return ["alerts", "daily"];
    if (["nodes", "fleet", "security", "backups"].includes(id))
      return ["nodes", "fleet", "security", "backups"];
  }
  return [id];
}
function systemTabs() {
  const group = systemGroup(current);
  if (group.length === 1) return "";
  const labels = getPages();
  const active = current === "dailyHistory" ? "daily" : current;
  return horizontalTabs(group.map(id => [id, labels[id]]), active,
    group[0] === "nodes" ? tr("系统配置") : tr("通知告警"));
}
function horizontalTabs(items, active, label) {
  return '<div class="tabs system-tabs" role="group" aria-label="' + esc(label) + '">' +
    items.map(([id, name]) => '<button type="button" data-action="go" data-i="' + id +
      '" aria-pressed="' + (id === active) + '" class="' + (id === active ? "active" : "") +
      '">' + esc(name) + '</button>').join("") + '</div>';
}
function renderNavigation(admin) {
  const available = admin ? { ...getPages() } : {};
  if (viewer.role === "group_admin") available.managed = tr("我的账号组");
  if (viewer.id) available.personal = tr("我的用量");
  if (admin) {
    available.alerts = tr("通知告警");
    available.nodes = tr("系统配置");
    delete available.security;
  } else available.security = tr("登录安全");
  const projectItems = [
    ...(viewer.supportVisible ? [["support", tr("支持项目")]] : []),
    ["about", tr("关于项目")],
  ];
  $("nav").innerHTML = getSections()
    .map(([title, ids]) => {
      const items = ids
        .filter((id) => available[id])
        .map(
          (id) =>
            `<button data-action="go" data-i="${id}">${icon(id)}${available[id]}</button>`,
        )
        .join("");
      return items
        ? `<section aria-label="${esc(title)}"><small>${title}</small>${items}</section>`
        : "";
    })
    .join("") + '<section class="project-nav">' +
    projectItems.map(([id, label]) =>
      `<button data-action="${id}" aria-haspopup="dialog">${icon(id)}${esc(label)}</button>`
    ).join("") + "</section>";
}
const themeKey = "magpie.console.theme";
const systemDark = matchMedia("(prefers-color-scheme: dark)");
let preferredTheme;
try {
  preferredTheme = localStorage.getItem(themeKey);
} catch {}
function applyTheme() {
  const mode = preferredTheme || (systemDark.matches ? "dark" : "light");
  document.documentElement.dataset.theme = mode;
  document.querySelectorAll(".appearance").forEach((el) => {
    el.querySelectorAll("button").forEach((b) =>
      b.setAttribute("aria-pressed", String(b.dataset.i === mode)),
    );
  });
}
function renderThemes() {
  document.querySelectorAll(".appearance").forEach((el) => {
    el.innerHTML = [
      ["light", "sun", tr("明亮")],
      ["dark", "moon", tr("深色")],
    ]
      .map(
        ([id, glyph, name]) =>
          `<button type="button" data-action="theme" data-i="${id}" title="${esc(name + tr("模式"))}" aria-label="${esc(name + tr("模式"))}">${icon(glyph)}<span>${esc(name)}</span></button>`,
      )
      .join("");
  });
}
languages.apply();
systemDark.addEventListener("change", () => {
  if (!preferredTheme) {
    applyTheme();
    charts();
  }
});
const chartColors = () => {
  const css = getComputedStyle(document.documentElement);
  return (key) => css.getPropertyValue("--" + key).trim();
};
$("#node").onchange = (e) => {
  node = e.target.value;
  offset = 0;
  filter = status = "";
  query = {};
  load();
};
let passwordTicket = null;
function resetChallenge() {
  passwordTicket = null;
  $("#auth [name=password]").value = "";
  $("#auth").hidden = false;
  $("#secondFactor").hidden = true;
  $("#secondFactor").reset();
  $("#factorError").dataset.source = $("#factorError").textContent = "";
}
$("#backLogin").onclick = () => {
  resetChallenge();
  $("#auth [name=password]").focus();
};
$("#auth").onsubmit = async (e) => {
  e.preventDefault();
  const form = e.target,
    submit = form.querySelector(".primary");
  if (submit.disabled) return;
  submit.disabled = true;
  $("#error").dataset.source = $("#error").textContent = "";
  try {
    const result = await call(
      "login-start",
      {
        name: form.username.value.trim(),
        password: form.password.value,
      },
      "local",
    );
    form.password.value = "";
    if (result.ticket) {
      passwordTicket = result.ticket;
      form.hidden = true;
      $("#secondFactor").hidden = false;
      $("#secondFactor [name=otp]").focus();
      return;
    }
    form.reset();
    await start();
  } catch (err) {
    $("#error").dataset.source = err.source || "";
    $("#error").textContent = err.message;
  } finally {
    submit.disabled = false;
  }
};
$("#secondFactor").onsubmit = async (e) => {
  e.preventDefault();
  const form = e.target,
    submit = form.querySelector(".primary");
  if (!passwordTicket || submit.disabled) return;
  submit.disabled = $("#backLogin").disabled = true;
  $("#factorError").dataset.source = $("#factorError").textContent = "";
  try {
    await call(
      "login-otp",
      { ticket: passwordTicket, otp: form.otp.value.trim() },
      "local",
    );
    resetChallenge();
    $("#auth").reset();
    await start();
  } catch (err) {
    if (passwordTicket && err.status === 401) {
      $("#factorError").dataset.source = err.source || "";
      $("#factorError").textContent = err.message;
      form.reset();
      form.otp.focus();
    } else {
      resetChallenge();
      $("#error").dataset.source = err.source || "";
      $("#error").textContent = err.message;
    }
  } finally {
    submit.disabled = $("#backLogin").disabled = false;
  }
};
page.onsubmit = (e) => {
  e.preventDefault();
  if (e.target.id === "dailyForm") return saveDaily(e.target);
  const data = new FormData(e.target);
  if (current === "alerts" || current === "audit" || current === "dailyHistory") {
    const batch = data.get("batchId")?.trim();
    if (batch && !/^[0-9a-f]{16,32}$/.test(batch))
      return toast(tr("批次 ID 应为 16 至 32 位小写十六进制字符"));
    const from = data.get("from"),
      to = data.get("to");
    if (from && to && Date.parse(from) > Date.parse(to))
      return toast(tr("开始时间不能晚于结束时间"));
  }
  query = Object.fromEntries(data);
  filter = (query.q || "").trim();
  status = query.status || "";
  offset = 0;
  load();
};
document.onclick = async (e) => {
  const b = e.target.closest("[data-action]");
  if (!b) return;
  e.preventDefault();
  b.disabled = true;
  try {
    await action(b.dataset.action, b.dataset.i);
  } catch (err) {
    toast(err.message);
  } finally {
    b.disabled = false;
  }
};
setInterval(
  () =>
    document
      .querySelectorAll("[data-until]")
      .forEach((el) => (el.textContent = remaining(el.dataset.until))),
  30000,
);
window.addEventListener("DOMContentLoaded", () =>
  workspaceStart().catch((e) => {
    loggedOut();
    if (e.message !== tr("请登录")) $("#error").textContent = e.message;
  }),
);
