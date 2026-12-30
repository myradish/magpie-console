"""Static language coverage and browser-independent language pack checks."""

import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest

APP = Path(__file__).resolve().parents[1] / "app"


class Languages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = (APP / "en.js").read_text()
        cls.messages = json.loads(source[source.index("{") : source.rindex("}") + 1])

    def test_catalog_and_asset_order(self):
        index = (APP / "index.html").read_text()
        assets = re.findall(r'<script defer src="([^"]+)"', index)
        self.assertEqual(assets[:3], ["en.js", "i18n.js", "app.js"])
        handler = (APP / "__main__.py").read_text()
        for asset in assets:
            self.assertIn(f'"{asset}"', handler)
            self.assertTrue((APP / asset).is_file())
        for text in re.split('[<>"]', index):
            if re.search("[一-龥]", text) and text != "简体中文":
                self.assertIn(text.strip(), self.messages)

    def test_example_pack(self):
        pack = json.loads((APP.parent / "docs/ja.example.json").read_text())
        self.assertEqual(pack["version"], 1)
        self.assertEqual(pack["locale"], "ja")
        self.assertTrue(pack["messages"])
        self.assertTrue(pack["messages"].keys() <= self.messages.keys())

    def test_english_coverage(self):
        keys = {
            text.strip()
            for text in re.split('[<>"]', (APP / "index.html").read_text())
            if re.search("[一-龥]", text) and text != "简体中文"
        }
        actions = (
            (APP / "management.js")
            .read_text()
            .split("const actions = {", 1)[1]
            .split("};", 1)[0]
        )
        keys.update(re.findall(r': "([^"]+)"', actions))
        for file in APP.glob("*.js"):
            if file.name == "en.js":
                continue
            keys.update(
                re.findall(
                    r'\b(?:tr|t|translate|Error)\(\s*"([^"\n]*[一-龥][^"\n]*)"',
                    file.read_text(),
                )
            )
        self.assertTrue(
            {"登录", "动态口令", "用户管理", "创建网关密钥", "语言设置"} <= keys
        )
        self.assertGreater(len(keys), 900)
        self.assertFalse(keys - self.messages.keys(), keys - self.messages.keys())
        for key, value in self.messages.items():
            self.assertNotRegex(value, "[一-龥<>]", key)
            self.assertEqual(key.count("%d"), value.count("%d"), key)

    @unittest.skipUnless(shutil.which("node"), "Node.js required for JS validation")
    def test_routing_group_editor(self):
        app = (APP / "app.js").read_text()
        js = "\n".join([
            (APP / "en.js").read_text(),
            app[app.index("const esc ="):app.index("const fmt =")],
            app[app.index("const tag ="):app.index("const empty =")],
            app[app.index("function submitOnNode("):app.index("async function confirmRotation(")],
            (APP / "management.js").read_text(),
        ])
        harness = r"""
const assert = require("node:assert/strict")
const tr = s => englishMessages[s] || s, accounts = [], keys = []
let node = "one", generation = 1, form, sent
const field = () => "", show = (title, html, submit) => {form = {html, submit}}
const call = (op, args, target) => {sent = {op,args,target}}
const modal = {querySelectorAll: () => routes[0].members.map(value => ({value}))}
async function checkRoutes() {
  const r = {id:"demo", name:"Test", members:["p/a","p/<b>","p/c"], off:["p/c"],
    ruleOnly:["p/<b>"], ruleTargets:["p/<b>"], protectedMembers:["p/<b>","p/c"],
    editable:true, deletable:false, revision:"one"}
  routes = [r]
  catalog = {routeGuard:true,models:[{id:"p/d"},{id:"group/nested"}]}
  assert.match(routeMembers(r), /Regular.*Rule only.*Rule target.*&lt;b&gt;.*Disabled/)
  assert.doesNotMatch(routeMembers({...r,routing:"manual"}), /Rule only/)
  assert.doesNotMatch(routeActions(r,0), /m-remove-route/)
  await managementAction("route","0")
  assert.equal((form.html.match(/checked disabled/g) || []).length, 2)
  assert.doesNotMatch(form.html, /<b>|nested/)
  node = "other"
  assert.throws(() => form.submit({name:"New"}))
  assert.equal(sent, undefined)
  node = "one"
  form.submit({name:"New"})
  assert.equal(sent.target, "one")
  assert.equal(sent.args.expected, r.revision)
  assert.deepEqual(sent.args.members, r.members)
  await assert.rejects(managementAction("remove-route","0"))
  catalog.routeGuard = false
  assert.doesNotMatch(routeActions(r,0), /m-route/)
  await assert.rejects(managementAction("route",""))
}
checkRoutes().catch(e => { console.error(e); process.exitCode = 1 })
"""
        subprocess.run(["node"], input="const page = {addEventListener(){}}\n" + js + "\n" + harness,
                       text=True, check=True)

    @unittest.skipUnless(shutil.which("node"), "Node.js required for JS validation")
    def test_node_notices_and_personal_limits(self):
        def section(file, start, end):
            source = (APP / file).read_text()
            offset = source.index(start)
            return source[offset:source.index(end, offset)]

        js = "\n".join([
            (APP / "en.js").read_text(),
            section("app.js", "const esc =", "const fmt ="),
            section("app.js", "const tag =", "const empty ="),
            section("app.js", "function projectLink(", "function communityLinks("),
            section("app.js", "function releaseNumber(", "async function load("),
            section("app.js", "async function checkGatewayRelease(", "async function action("),
            section("management.js", "const sub =", "const act ="),
            section("management.js", "const limits =", "function simpleLimit("),
            section("portal.js", "function personalLimit(", "function personalPage("),
        ])
        harness = r"""
const assert = require("node:assert/strict")
const tr = s => englishMessages[s] || s, icon = () => "", when = String
const title = String, panel = (t, s) => t + s, localizedStatus = String
const progress = (title, l, used) => title + "/" + used.tokens
const state = {}, $ = () => state, modal = {open:false}, calls = []
let node = "a", generation = 1, dialog, result, upgrade = {dataset:{}}
const page = {querySelector: () => upgrade}
function show(t, html, submit) { dialog = {html, submit} }
async function call(op, args, target) {
  calls.push([op, args, target])
  if (!result) throw Error("offline")
  return result
}
async function check() {
  assert.equal(compareRelease("v0.1.999", "0.1.1000"), -1)
  assert.equal(compareRelease("1.0.0", "0.99.9999"), 1)
  for (const bad of ["", "1", null, "v0.1.7941-rc", "1.2.3/<bad>", "01.2.3"])
    assert.equal(compareRelease(bad, "1.2.3"), null)
  for (const version of ["0.1.7985", "0.1.8028", "0.1.8029", "0.1.8045", "0.1.8052", "0.1.8055"]) {
    const link = "tag/v" + version
    assert.ok(gatewayNotices("0.1.7941").includes(link))
    assert.ok(gatewayNotices("unknown").includes(link))
    assert.ok(!gatewayNotices(version).includes(link))
  }
  const external = updates({externalUpdates:true, magpie:"v0.1.7932", previousMagpie:"old"})
  assert.match(external, /data-action="latest"/)
  assert.match(external, /github.com\/yetone\/magpie-releases\/releases\/tag\/v0.1.7933/)
  assert.doesNotMatch(external, /data-action="(upgrade|install|rollback)"|tag\/v0.1.7932/)
  assert.doesNotMatch(updates({pending:true}), /data-action="(upgrade|install|rollback)"/)
  assert.doesNotMatch(updates({magpie:"<bad>"}), /<bad>/)
  result = {version:"v0.1.7941"}
  for (const [current, disabled, target] of [
    ["0.1.7941", true, ""], ["0.1.9000", true, ""],
    ["unknown", false, ""], ["0.1.7562", false, "0.1.7941"]
  ]) {
    await checkGatewayRelease(current)
    assert.equal(upgrade.disabled, disabled)
    assert.equal(upgrade.dataset.i, target)
  }
  result = null
  await checkGatewayRelease("0.1.7562")
  assert.equal(upgrade.dataset.i, "")
  assert.match(state.innerHTML, /Could not verify/)
  upgrade = null
  result = {version:"1.2.3/<bad>"}
  await checkGatewayRelease("0.1.7562")
  assert.doesNotMatch(state.innerHTML, /bad|href/)
  state.innerHTML = "other node"
  const key = {id:"k", name:"<key>", masked:"***", secret:"private"}
  result = {magpie:"0.1.7941", version:"0.1.7941"}
  const stale = [checkGatewayRelease("0.1.7562"), confirmRotation(key)]
  node = "b"
  await Promise.all(stale)
  assert.equal(state.innerHTML, "other node")
  assert.equal(dialog, undefined)
  for (const [info, pattern] of [
    [{magpie:"0.1.7891"}, /may stay valid/], [null, /Unknown/i],
    [{magpie:"0.1.7941",pending:true}, /Unknown/i],
    [{magpie:"v0.1.7892"}, /revokes temporary keys/]
  ]) {
    result = info
    await confirmRotation(key)
    assert.match(dialog.html, pattern)
    assert.doesNotMatch(dialog.html, /private|<key>/)
  }
  node = "c"
  assert.throws(dialog.submit)
  node = "b"
  generation++
  assert.throws(dialog.submit)
  assert.ok(calls.every(([op]) => ["info","latest"].includes(op)))
  await confirmRotation(key)
  key.id = "changed"
  await dialog.submit()
  assert.deepEqual(calls.pop(), ["rotate-key", {id:"k"}, "b"])
  const rules = limits({limit:{period:"account",usedPct:85,modelScoped:true},
    moreLimits:[{}, {period:"hours",hours:5,tokens:20}]})
  const rows = rules.map((l,i) => personalKeyLimit(l,{tokens:i}))
  assert.match(rows[0], /Subscription window.*selected models.*85%/)
  assert.doesNotMatch(rows[0], /\/0|0%/)
  assert.match(rows[1], /Unknown period/)
  assert.equal(rows[2], "5H/2")
}
check().catch(e => { console.error(e); process.exitCode = 1 })
"""
        subprocess.run(["node"], input=js + "\n" + harness, text=True, check=True)

    @unittest.skipUnless(shutil.which("node"), "Node.js required for JS validation")
    def test_native_limit_dialog(self):
        source = (APP / "en.js").read_text() + "\n" + (APP / "management.js").read_text()
        harness = r"""
const assert = require("node:assert/strict")
const tr = text => englishMessages[text] || text
const keys = [{name:"K",limit:{period:"hours",hours:5,tokens:9}}]
const accounts = [], generation = 1, languages = {locale:"en"}
const fmt = String, meter = () => "", when = () => "-"
const esc = s => String(s).replaceAll("<", "&lt;")
const button = (op, label, index) => "[" + op + "/" + index + "]"
const show = (title, html) => html
async function checkLimits() {
  const dialog = () => managementAction("limits","0")
  assert.match(await dialog(), /\[m-limit-key\/0:0\]/)
  assert.match(budgetFields({},false), /step="0.0001"/)
  assert.match(budgetFields({},true), /step="any"/)
  keys[0].limit.models = ["<test>"]
  const scoped = await dialog()
  assert.match(scoped, /Limited models.*&lt;test/)
  assert.doesNotMatch(scoped, /<test>|\[m-limit-key\/0:0\]/)
  keys[0].limit = {period:"account",accountWindow:"Weekly",usedPct:80}
  assert.match(await dialog(), /Weekly.*80%/)
  keys[0].group = "<native>"
  const shared = await dialog()
  assert.match(shared, /&lt;native>/)
  assert.match(shared, /m-reset-limit-key/)
  assert.doesNotMatch(shared, /m-remove-limit|m-limit-key|<native>/)
  assert.doesNotMatch(await managementAction("settings","0"), /m-accounts-key|m-access-key/)
}
checkLimits().catch(e => { console.error(e); process.exitCode = 1 })
"""
        subprocess.run(["node"], input="const page = {addEventListener(){}}\n" + source + "\n" + harness, text=True, check=True)

    @unittest.skipUnless(shutil.which("node"), "Node.js required for JS validation")
    def test_local_storage_and_validation(self):
        # The live code validates both imported files and previously stored data.
        js = (APP / "en.js").read_text() + "\n" + (APP / "i18n.js").read_text()
        harness = r"""
const assert=require('node:assert/strict')
const NodeFilter={SHOW_TEXT:4}
const document={querySelector(){return {}},querySelectorAll(){return []},createTreeWalker(){return {nextNode(){return null}}}}
const valid = {version:1,name:'Français',locale:'fr-fr',messages:{登录:'Connexion',刷新:'',extra:'ignored'}}
function run(active,packs) {
 const localStorage={getItem(){return JSON.stringify({active,packs})}}
 return Function("localStorage","document","NodeFilter",source+"\nreturn {languages,tr,localizedStatus,localizedScope,localizedEvent,resetUnit}")(localStorage,document,NodeFilter)
}
let fr=run('fr-FR',[valid])
assert.equal(fr.languages.locale,"fr-FR")
assert.equal(fr.tr('登录'),'Connexion')
assert.equal(fr.resetUnit(2),' resets')
assert.equal(fr.resetUnit(1),' reset')
assert.equal(fr.localizedEvent({kind:"用户",detail:"5H 已用 91% · 阈值 ≥ 80%"}),"5H Used 91% · Threshold ≥ 80%")
assert.equal(fr.tr('刷新'),'Refresh')
assert.equal(fr.tr('extra'),'extra')
assert.equal(fr.tr('constructor'),'constructor')
assert.equal(fr.tr('Dev 测试'),'Dev 测试')
assert.equal(fr.localizedScope('固定组 · 账号组 · 开发'), 'Fixed group · Account group · 开发')
assert.equal(fr.localizedStatus('5H 已达限额'),'5H quota reached')
assert.equal(fr.localizedStatus('组配额 dev · 5H 已达限额'),'Group quota dev · 5H quota reached')
assert.equal(fr.localizedStatus('上游返回 HTTP 404，请检查权限与参数'),'Upstream returned HTTP 404. Check permissions and parameters.')
assert.equal(run('en',[]).tr('登录'),'Sign in')
assert.equal(run('zh-CN',[]).tr('登录'),'登录')
assert.equal(run('zh-CN',[]).resetUnit(2),' 次')
assert.equal(run('en',[{...valid,locale:'en'}]).tr('登录'),'Sign in')
for(const bad of [null,[],{}, {version:2},{name:'English'},{name:'<b>x</b>'},{locale:'!'},
 {messages:[]},{messages:{登录:1}},{messages:{登录:'<img src=x>'}},
 {messages:{登录:'a'.repeat(1201)}},{messages:{登录:'bad\u202e'}},
 {messages:{登录:'ok',constructor:'bad'}},{messages:JSON.parse('{"登录":"ok","__proto__":{}}')},
 {messages:{other:'ignored'}},{messages:{'指定账号 %d 个':'bad'}},{url:'https://example.org'}]){
 const result=run('fr-FR',[bad && Object.keys(bad).length?{...valid,...bad}:bad])
 assert.equal(result.languages.locale,'zh-CN',JSON.stringify(bad))
}
"""
        subprocess.run(
            ["node", "-"],
            input="const source=" + json.dumps(js) + ";\n" + harness,
            text=True,
            check=True,
            timeout=15,
        )
