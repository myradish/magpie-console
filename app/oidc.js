// Login security is always scoped to the node that owns this browser session.
function renderSSO(opts) {
  $("#sso").hidden = !opts.sso;
  $("#sso").dataset.label = opts.label || "";
  $("#sso").textContent = opts.label || tr("单点登录 · SSO");
}

async function saveIdentity(local, op, data) {
  const result = await local(op, data);
  if (result.relogin) {
    loggedOut();
    $("#error").textContent = tr("登录设置已保存，请重新登录");
    return false;
  }
  return result;
}

function oidcPanel(cfg) {
  const bound = cfg.users.filter((u) => u.subject).length;
  const source = cfg.revision !== "env" ? tr("网页配置")
    : cfg.issuer ? tr("环境变量") : tr("未配置");
  return panel(
    tr("单点登录 · OIDC"),
    '<div class="pad oidc-info">' +
      '<div class="actions">' +
      tag(cfg.enabled ? tr("已开启") : tr("未开启"), cfg.enabled ? "" : "off") +
      tag(source, "off") +
      (cfg.issuer ? tag(cfg.hasSecret ? tr("已设置密钥") : tr("公共客户端"), "off") : "") +
      "</div>" +
      (cfg.diagnostic ? '<p class="bad">' + esc(localizedStatus(cfg.diagnostic)) + "</p>" : "") +
      "<p>Issuer · " + esc(cfg.issuer || "—") + "</p>" +
      "<p>Redirect URI · " + esc(cfg.redirect || "—") + "</p>" +
      '<div class="rule">' + esc(tr("仅管理当前登录节点")) +
      wb("oidc-users", tr("用户绑定") + " · " + bound + "/" + cfg.users.length) +
      "</div></div>",
    wb("oidc-config", tr("配置 OIDC"), "", "primary"),
  );
}

function oidcUsers(cfg) {
  show(tr("用户绑定"),
    (cfg.revision === "env" || !cfg.issuer || !cfg.client
      ? "<p>" + esc(tr("请先保存本机 OIDC 配置")) + "</p>" : "") +
    field(tr("搜索用户名、邮箱、Subject 或用户 ID"), "search", "", "search", false) +
    '<div id="oidcUsers"></div>');
  const search = $('#modal [name="search"]');
  const render = () => {
    const q = search.value.trim().toLowerCase();
    $("#oidcUsers").innerHTML = table(
      [tr("用户"), "Subject", tr("密码登录"), tr("操作")],
      cfg.users.flatMap((u, i) => {
        if (![u.name, u.id, u.subject, u.email].some((s) => s?.toLowerCase().includes(q))) return [];
        return [[
          nameCell(u.name, u.email || u.id) + (!u.enabled || !u.role ? tag(tr("停用"), "off") : ""),
          '<span class="wrap">' + esc(u.subject || "—") + "</span>",
          tag(u.passwordDisabled ? tr("停用") : tr("启用"), u.passwordDisabled ? "off" : ""),
          u.role && cfg.revision !== "env" && ((cfg.issuer && cfg.client) || u.passwordDisabled)
            ? wb("oidc-edit", tr("编辑"), i) : "—",
        ]];
      }),
    );
  };
  search.oninput = render;
  render();
}

function oidcBinding(cfg, u, local) {
  const regular = u.role === "user";
  show(tr("调整 OIDC 绑定"),
    "<p>" + esc(u.name) + " · " + esc(u.id) + "</p>" +
    field("Subject (sub)", "subject", u.subject || "", "text", false) +
    (u.subject ? wb("oidc-unbind", tr("解除绑定"), "", "link danger") : "") +
    (regular ? field(tr("用于自动匹配的邮箱"), "email", u.email || "", "email", false)
      : "<p>" + esc(tr("管理员仅支持手动绑定 Subject")) + "</p>") +
    check(tr("禁用此用户的密码登录"), "passwordDisabled", u.passwordDisabled) +
    "<p>" + esc(tr("保存将结束该用户的会话。解绑后此身份只能手动重新绑定。")) + "</p>" +
    (!u.hasPassword ? "<p>" + esc(tr("恢复密码登录前，需在用户管理设置本地密码。")) + "</p>" : "") +
    field(tr("当前管理员密码"), "password", "", "password"),
    (d) => saveIdentity(local, "oidc-bind", {
      id: u.id, revision: cfg.revision, loginRevision: u.loginRevision,
      subject: d.subject.trim(), email: d.email?.trim() || "",
      passwordDisabled: !!d.passwordDisabled, password: d.password,
    }), tr("确认保存"));
}

function oidcValues(d, cfg) {
  return {
    revision: cfg.revision, enabled: !!d.enabled, label: d.label, issuer: d.issuer.trim(),
    client: d.client.trim(), scopes: d.scopes, secretMode: d.secret ? "replace" : d.clear ? "clear" : "keep",
    matchEmail: !!d.matchEmail, createUser: !!d.createUser, domains: d.domains,
    orgClaim: d.orgClaim, organizations: d.organizations,
  };
}

function oidcConfig(cfg, local) {
  const note = (s) => "<p>" + esc(s) + "</p>";
  const address = (label, id) => '<div class="oidc-address"><strong>' + label +
    '</strong>' + wb("oidc-copy", tr("复制"), id) + '<code id="' + id + '"></code></div>';
  show(tr("配置 OIDC"),
    check(tr("启用单点登录"), "enabled", cfg.enabled) +
    field(tr("登录按钮名称（可选）"), "label", cfg.label, "text", false) +
    field("Issuer", "issuer", cfg.issuer, "url", false) +
    address("Discovery URL", "oidcDiscovery") + address("Redirect URI", "oidcRedirect") +
    field("Client ID", "client", cfg.client, "text", false) +
    field(cfg.hasSecret ? tr("Client Secret（留空保留）") : tr("Client Secret（公共客户端留空）"),
      "secret", "", "password", false) +
    (cfg.hasSecret ? check(tr("清除密钥，改用公共客户端"), "clear", false) : "") +
    field("Scopes", "scopes", cfg.scopes) +
    '<div class="rule">' + wb("oidc-test", tr("测试连接"), "", "secondary") +
    '<span id="oidcResult" role="status"></span></div>' +
    note(tr("仅检查组件、HTTPS 发现文档、端点和公钥。客户端凭据及回调需实际登录验证。")) +
    "<h3>" + esc(tr("身份匹配与访问限制")) + "</h3>" +
    check(tr("按已验证邮箱绑定普通用户"), "matchEmail", cfg.matchEmail) +
    check(tr("首次登录自动创建普通用户"), "createUser", cfg.createUser) +
    note(tr("自动开户需要已验证邮箱及域名或组织限制。限制适用于所有单点登录，同时填写时须全部满足。")) +
    field(tr("允许的邮箱域名（逗号分隔）"), "domains", cfg.domains, "text", false) +
    field(tr("组织声明名称"), "orgClaim", cfg.orgClaim, "text", false) +
    field(tr("允许的组织 ID（逗号分隔）"), "organizations", cfg.organizations, "text", false) +
    '<div id="oidcReset" hidden>' +
    check(tr("确认更换平台或客户端并清除原有绑定和匹配邮箱"), "confirmReset", false) + "</div>" +
    note(tr("网页配置优先于环境变量。保存后立即生效，所有单点登录会话将结束。")) +
    field(tr("当前管理员密码"), "password", "", "password"),
    async (d) => {
      if (d.secret && d.clear) throw Error(tr("清除密钥时请将密钥输入框留空"));
      const payload = oidcValues(d, cfg);
      const result = await saveIdentity(local, "oidc-save", {
        ...payload, confirmReset: !!d.confirmReset, secret: d.secret, password: d.password,
      });
      renderSSO({ sso: payload.enabled, label: payload.label.trim() });
      return result;
    }, tr("确认保存"));
  const form = $("#modal form"), f = form.elements;
  $("#oidcRedirect").textContent = cfg.redirect;
  function refresh() {
    const issuer = f.issuer.value.trim();
    $("#oidcDiscovery").textContent = issuer ? issuer.replace(/\/+$/, "") + "/.well-known/openid-configuration" : "";
    $("#oidcReset").hidden = !(cfg.issuer || cfg.client) ||
      (cfg.issuer === issuer && cfg.client === f.client.value.trim());
    f.confirmReset.checked = false;
  }
  refresh();
  $("#oidcResult").textContent = localizedStatus(cfg.diagnostic || "");
  form.oninput = (e) => {
    if (["issuer", "client"].includes(e.target.name)) refresh();
    if (["issuer", "client", "secret", "clear", "scopes", "domains", "organizations", "orgClaim", "createUser", "matchEmail"].includes(e.target.name)) {
      $("#oidcResult").textContent = "";
      form.dataset.check = "";
    }
  };
}

async function oidcAction(op, index, local) {
  const cfg = wsData.oidc;
  if (op === "oidc-config") return oidcConfig(cfg, local);
  if (op === "oidc-users") return oidcUsers(cfg);
  if (op === "oidc-edit") return oidcBinding(cfg, cfg.users[index], local);
  const form = $("#modal form");
  if (op === "oidc-unbind") {
    form.elements.subject.value = "";
    if (form.elements.email) form.elements.email.value = "";
    form.elements.subject.focus();
    return;
  }
  if (op === "oidc-copy") {
    const value = document.getElementById(index).textContent;
    if (!value) return;
    try {
      await navigator.clipboard.writeText(value);
      toast(tr("已复制"));
    } catch {
      toast(tr("请手动复制地址"));
    }
    return;
  }
  if (op === "oidc-test") {
    const output = $("#oidcResult");
    const d = Object.fromEntries(new FormData(form));
    const checkId = String(Number(form.dataset.sequence || 0) + 1);
    form.dataset.sequence = checkId;
    form.dataset.check = checkId;
    output.className = "";
    output.textContent = tr("检查中…");
    try {
      const result = await local("oidc-test", oidcValues(d, cfg));
      if (form.dataset.check === checkId)
        output.textContent = tr("连接检查通过，签名公钥数") + " · " + result.keyCount;
    } catch (err) {
      if (form.dataset.check === checkId) {
        output.className = "bad";
        output.textContent = err.message;
      }
    }
  }
}
