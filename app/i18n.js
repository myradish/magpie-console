// All language files are data. Never load third-party scripts or markup.
const languages = (() => {
  const storageKey = "magpie.console.languages.v1";
  const builtin = new Map([
    ["zh-CN", "简体中文"],
    ["en", "English"],
  ]);
  const limit = 512 * 1024;
  const maxPacks = 10;
  const has = (obj, key) => Object.prototype.hasOwnProperty.call(obj, key);
  const object = (v) =>
    v !== null && typeof v === "object" && !Array.isArray(v);
  const plain = (s, size) =>
    typeof s === "string" &&
    s.length <= size &&
    !/[<>\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/u.test(s);
  let active = "zh-CN",
    packs = new Map(),
    warning = "";
  const translate = (key, source = key) => {
    if (active === "zh-CN" || !has(englishMessages, key)) return source;
    return packs.get(active)?.messages[key] ?? englishMessages[key];
  };

  function parse(data) {
    const invalid = () => {
      throw Error("语言包无效，请检查格式、语言代码和译文。");
    };
    if (
      !object(data) ||
      data.version !== 1 ||
      !object(data.messages) ||
      !plain(data.name, 40) ||
      !data.name.trim() ||
      typeof data.locale !== "string" ||
      !/^[a-z]{2,3}(-[a-z]{4})?(-[a-z]{2}|\-\d{3})?$/i.test(data.locale) ||
      Object.keys(data).some(
        (k) => !["version", "locale", "name", "messages"].includes(k),
      )
    )
      invalid();
    let locale;
    try {
      [locale] = Intl.getCanonicalLocales(data.locale);
    } catch {
      invalid();
    }
    const name = data.name.trim();
    if (
      builtin.has(locale) ||
      [...builtin.values()].some((v) => v.toLowerCase() === name.toLowerCase())
    )
      throw Error("不能覆盖内置语言。");
    const messages = Object.create(null);
    let ignored = 0;
    for (const [key, value] of Object.entries(data.messages)) {
      if (
        ["__proto__", "prototype", "constructor"].includes(key) ||
        !plain(value, 1200)
      )
        invalid();
      if (!has(englishMessages, key) || value === "") {
        ignored++;
        continue;
      }
      if (key.split("%d").length !== value.split("%d").length) invalid();
      messages[key] = value;
    }
    if (!Object.keys(messages).length) throw Error("至少需要一条有效翻译。");
    return { pack: { version: 1, locale, name, messages }, ignored };
  }

  function restore() {
    try {
      const raw = localStorage.getItem(storageKey);
      if (!raw) return;
      const data = JSON.parse(raw);
      if (!Array.isArray(data.packs) || data.packs.length > maxPacks)
        throw Error();
      for (const entry of data.packs) {
        try {
          const { pack } = parse(entry);
          packs.set(pack.locale, pack);
        } catch {
          warning = "浏览器未能读取语言设置，已使用内置语言。";
        }
      }
      if (builtin.has(data.active) || packs.has(data.active))
        active = data.active;
    } catch {
      warning = "浏览器未能读取语言设置，已使用内置语言。";
    }
  }
  restore();

  function save(locale, next = packs) {
    warning = "";
    try {
      localStorage.setItem(
        storageKey,
        JSON.stringify({ active: locale, packs: [...next.values()] }),
      );
    } catch {
      warning = "仅本次有效，浏览器未能保存语言设置。";
    }
    active = locale;
    packs = next;
    apply();
    if (viewer && !document.querySelector("#shell").hidden) {
      renderNavigation(viewer.role === "admin");
      renderIdentity();
      load();
    }
    if (!warning) dialog.close();
    else open();
  }

  // Capture only authored static labels before any user or node data is rendered.
  const renderers = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let text = walker.nextNode(); text; text = walker.nextNode()) {
    const original = text.data,
      key = original.trim();
    if (has(englishMessages, key))
      renderers.push(() => {
        text.data = original.replace(key, () => translate(key));
      });
  }
  for (const el of document.querySelectorAll("[aria-label],[placeholder]")) {
    for (const attr of ["aria-label", "placeholder"]) {
      const key = el.getAttribute(attr);
      if (key) renderers.push(() => el.setAttribute(attr, translate(key)));
    }
  }
  const dialog = document.querySelector("#languages");
  const buttons = document.querySelectorAll(".language");
  function apply() {
    document.documentElement.lang = active;
    for (const render of renderers) render();
    const sso = document.getElementById("sso");
    if (sso?.dataset) sso.textContent = sso.dataset.label || translate("单点登录 · SSO");
    buttons.forEach((b) => {
      b.title = translate("语言设置");
      b.setAttribute("aria-label", b.title);
      b.querySelector("span").textContent =
        builtin.get(active) || packs.get(active).name;
    });
    renderThemes();
    applyTheme();
    for (const id of ["error", "factorError"]) {
      const el = document.getElementById(id);
      if (el.dataset.source)
        el.textContent = localizedStatus(el.dataset.source);
    }
  }
  function open() {
    const t = (key) => esc(translate(key));
    dialog.innerHTML =
      '<div class="row"><h2 id="languageHeading">' +
      t("语言设置") +
      "</h2>" +
      '<button type="button" class="link" id="languageClose" aria-label="' +
      t("关闭") +
      '">✕</button></div>' +
      '<div class="language-list"></div>' +
      "<h3>" +
      t("语言包") +
      '</h3><p class="muted">' +
      t("仅应用于此浏览器。请只导入可信的 JSON 文件，未翻译的项目显示英文。") +
      "</p>" +
      '<div class="actions"><button type="button" id="languageTemplate">' +
      t("下载模板") +
      "</button>" +
      '<button type="button" id="languageChoose">' +
      t("导入语言包") +
      "</button></div>" +
      '<input hidden type="file" id="languageFile" accept=".json,application/json">' +
      '<p role="status" id="languagePreview">' +
      t("导入前请将模板中的 locale 和 name 改为目标语言代码和名称。") +
      '</p><p role="alert" class="bad" id="languageError"></p>' +
      '<button type="button" id="languageImport" class="primary" hidden>' +
      t("导入并使用") +
      "</button>";
    const byId = (id) => dialog.querySelector("#language" + id);
    byId("Close").onclick = () => dialog.close();
    const error = byId("Error"),
      preview = byId("Preview"),
      submit = byId("Import");
    error.textContent = translate(warning);
    for (const [locale, name] of [
      ...builtin,
      ...Array.from(packs, ([id, p]) => [id, p.name]),
    ]) {
      const row = document.createElement("div"),
        button = document.createElement("button");
      button.textContent = name + " · " + locale;
      button.lang = locale;
      button.setAttribute("aria-pressed", String(locale === active));
      button.onclick = () => save(locale);
      row.append(button);
      if (!builtin.has(locale)) {
        const remove = document.createElement("button");
        remove.className = "link danger";
        remove.textContent = translate("移除");
        remove.onclick = () => {
          if (
            !confirm(translate("移除此语言包？") + " " + name + " · " + locale)
          )
            return;
          const next = new Map(packs);
          next.delete(locale);
          save(active === locale ? "zh-CN" : active, next);
        };
        row.append(remove);
      }
      dialog.querySelector(".language-list").append(row);
    }
    byId("Template").onclick = () =>
      download(
        "magpie-en.json",
        JSON.stringify(
          {
            version: 1,
            locale: "en",
            name: "English",
            messages: englishMessages,
          },
          null,
          2,
        ),
        "application/json",
      );
    const input = byId("File");
    byId("Choose").onclick = () => input.click();
    input.onchange = async () => {
      const file = input.files[0];
      error.textContent = preview.textContent = "";
      submit.hidden = true;
      submit.onclick = null;
      if (!file) return;
      try {
        if (!/\.json$/i.test(file.name) || file.size > limit)
          throw Error("文件须为不超过 512 KB 的 JSON。");
        const content = await file.arrayBuffer();
        if (input.files[0] !== file) return;
        let data;
        try {
          data = JSON.parse(
            new TextDecoder("utf-8", { fatal: true }).decode(content),
          );
        } catch {
          throw Error("语言包无效，请检查格式、语言代码和译文。");
        }
        const { pack, ignored } = parse(data);
        if (!packs.has(pack.locale) && packs.size >= maxPacks)
          throw Error("最多可安装 10 个语言包，请先移除不再使用的语言。");
        preview.textContent = [
          pack.name + " · " + pack.locale,
          translate("已翻译") +
            " " +
            Object.keys(pack.messages).length +
            "/" +
            Object.keys(englishMessages).length,
          translate("已忽略") + " " + ignored,
          packs.has(pack.locale)
            ? translate("语言包已存在，导入将替换当前版本。")
            : "",
          translate("请选择可信的语言包。语言包可更改登录和操作提示。"),
        ]
          .filter(Boolean)
          .join("\n");
        submit.hidden = false;
        submit.onclick = () =>
          save(pack.locale, new Map(packs).set(pack.locale, pack));
      } catch (e) {
        if (input.files[0] !== file) return;
        error.textContent = translate(
          has(englishMessages, e.message)
            ? e.message
            : "语言包无效，请检查格式、语言代码和译文。",
        );
      }
    };
    if (!dialog.open) dialog.showModal();
  }
  buttons.forEach((b) => (b.onclick = open));
  return {
    translate,
    apply,
    get locale() {
      return active;
    },
  };
})();
const tr = languages.translate;

// Only translate known server labels. Keep names, upstream text and audit data intact.
function localizedStatus(value) {
  if (!value || typeof value !== "string") return value;
  const delivery = /^(.+) · (HTTP \d{3}|\d{1,9}|DNS|TCP|TLS|TIMEOUT|UNKNOWN|STATS)$/.exec(value);
  if (delivery) return tr(delivery[1]) + " · " + delivery[2];
  const http = /^上游返回 HTTP (\d+)，请检查权限与参数$/.exec(value);
  if (http)
    return tr("上游返回 HTTP %d，请检查权限与参数").replace("%d", http[1]);
  const scope = /^密钥 (.+) · (.+)$/.exec(value);
  if (scope) return tr("密钥") + " " + scope[1] + " · " + tr(scope[2]);
  if (value.startsWith("操作失败，请核对版本、签名与服务状态 · "))
    return value.replace(/^操作失败，请核对版本、签名与服务状态 · /, () =>
      tr("操作失败，请核对版本、签名与服务状态 · "),
    );
  if (/^(5H|24H|7D) 已达限额$/.test(value))
    return value.split(" ")[0] + tr(" 已达限额");
  const group = /^组配额 (.+?) · (.+)$/.exec(value);
  if (group)
    return (
      tr("组配额 ") +
      group[1] +
      " · " +
      group[2]
        .replace(/ 已达限额$/, () => tr(" 已达限额"))
        .replace(/^(组已失效|成员用量不完整)$/, (x) => tr(x))
    );
  return tr(value);
}
function localizedScope(value) {
  if (!value) return "";
  if (value.startsWith("固定组 · "))
    return tr("固定组 · ") + localizedScope(value.slice(6));
  if (value.startsWith("账号组 · ") || value.startsWith("指定账号 ")) {
    return value
      .replace(/^账号组 · /, () => tr("账号组 · "))
      .replace(/指定账号 (\d+) 个$/, (_, n) =>
        tr("指定账号 %d 个").replace("%d", n),
      );
  }
  return tr(value);
}

function resetUnit(n) {
  return n === 1 ? tr("一次重置", " 次") : tr("次重置", " 次");
}

function localizedEvent(event) {
  const value = event.detail;
  if (!value || languages.locale === "zh-CN") return value;
  if (event.kind === "本期截止")
    return value
      .replace(/^本期截止 /, () => tr("本期截止") + " ")
      .replace("（北京时间）", () => " (" + tr("北京时间") + ")")
      .replace(/提前 (\d+) 天提醒$/, (_, n) =>
        tr("提前 %d 天提醒").replace("%d", n),
      );
  if (!["用户", "密钥", "订阅"].includes(event.kind))
    return localizedStatus(value);
  // Match known metric labels, leaving provider names and plans untouched.
  const label =
    /^(规则)(?= \d)|(?<=\d )(每月|每天|每周)(?= 已用)|(?<= · )(5 小时（5H）|7 天（7D）)(?= 剩余 )|(?<=\n)(调用次数)(?= \d)|(?<=\n| )(已用|剩余)(?= \d)|(?<= · )(阈值|重置|账号重置次数)(?= )|未知$/gu;
  return value.replace(label, (key) => tr(key));
}
