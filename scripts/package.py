"""Build a stand-alone source tree from reviewed inputs, never the parent workspace."""

import hashlib
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = [
    ".gitignore",
    ".dockerignore",
    ".github/workflows/release.yml",
    ".github/FUNDING.yml",
    ".github/ISSUE_TEMPLATE/bug_report.yml",
    ".github/ISSUE_TEMPLATE/feature_request.yml",
    ".github/ISSUE_TEMPLATE/config.yml",
    ".github/PULL_REQUEST_TEMPLATE.md",
    ".github/dependabot.yml",
    "CODE_OF_CONDUCT.md",
    "ROADMAP.md",
    "README.md",
    "README.en.md",
    "README.zh-CN.md",
    "install.sh",
    "CHANGELOG.md",
    "LICENSE",
    "SECURITY.md",
    "CONTRIBUTING.md",
    "Dockerfile",
    "compose.yaml",
    "requirements-sso.txt",
    "build.py",
    "scripts/package.py",
    "deploy/console.env.example",
    "deploy/console.inc",
    "deploy/install.sh",
    "deploy/standalone.sh",
    "deploy/configure.py",
    "deploy/magpie-console-update.path",
    "deploy/magpie-console-update.service",
    "deploy/magpie-console.service",
    "deploy/update.py",
    "docs/api-guide.md",
    "docs/deployment.md",
    "docs/deployment.zh-CN.md",
    "docs/operations.zh-CN.md",
    "docs/user-guide.zh-CN.md",
    "docs/reference.zh-CN.md",
    "docs/screenshots.md",
    "docs/screenshots/SHA256SUMS",
    "docs/user-guide.md",
    "docs/language-packs.md",
    "docs/ja.example.json",
    "docs/releasing.md",
    "tests/test_console.py",
    "tests/test_install.py",
    "tests/test_event_history.py",
    "tests/test_feishu.py",
    "tests/test_policies.py",
    "tests/test_portal.py",
    "tests/test_scopes.py",
    "tests/test_oidc.py",
    "tests/test_v090.py",
    "tests/test_group_admin.py",
    "tests/test_v011.py",
    "tests/test_i18n.py",
]
BLOCKED = re.compile(
    r"-----BEGIN [\w ]*PRIVATE KEY-----|(?:gh[pousr]_|github_pat_|sk-)[A-Za-z0-9_-]{20,}"
    r"|/(?:Users|home)/[^/ \n]{2,}/|/bot/v2/hook/[0-9a-f-]{32,}"
    r"|^(?:PEER_TOKEN|PASSWORD_HASH|GATEWAY_KEY|OIDC_CLIENT_SECRET)[ \t]*=[ \t]*\S{8,}",
    re.MULTILINE,
)


def check(path):
    p = ROOT / path
    if not p.is_file() or p.resolve() != p:
        raise SystemExit(f"缺少文件或存在符号链接 {path}")
    text = p.read_text()
    if BLOCKED.search(text):
        raise SystemExit(f"发现疑似凭据或本地路径，请人工检查 {path}")
    return text.encode()


def screenshots(manifest):
    images = {}
    for line in manifest.decode("ascii").splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  ([a-z0-9-]+[.]png)", line)
        if not match:
            raise SystemExit("截图校验清单格式错误")
        digest, name = match.groups()
        path = "docs/screenshots/" + name
        p = ROOT / path
        if path in images or not p.is_file() or p.resolve() != p:
            raise SystemExit(f"截图缺失、重复或存在符号链接 {path}")
        raw = p.read_bytes()
        if not raw.startswith(b"\x89PNG\r\n\x1a\n") or hashlib.sha256(raw).hexdigest() != digest:
            raise SystemExit(f"截图格式或摘要不匹配 {path}")
        images[path] = raw
    if not images:
        raise SystemExit("缺少截图清单")
    return images


def payment_codes():
    # Only the two reviewed, metadata-free crops belong in a release.
    images = {}
    for name, digest in {
        "wxpay.png": "1b75cc68568153b7a610aa1875a9b9097f783b377195339475f23a7090c34e36",
        "alipay.png": "5057ad42e6a7b66ea910f2612e7ba8ffa7837dad424b4b0ec3d8a3427ff9806a",
    }.items():
        path = ROOT / "app" / name
        if not path.is_file() or path.resolve() != path:
            raise SystemExit(f"收款码缺失或存在符号链接 {name}")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise SystemExit(f"收款码校验失败 {name}")
        images["app/" + name] = raw
    return images


def main():
    version = (ROOT / "app/VERSION").read_text().strip()
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise SystemExit("版本无效")
    app = ["app/" + f for f in (
        "VERSION __main__.py accounts.py admin_password.py alerts.py app.css app.js backups.py cards.py "
        "controls.js delivery.py en.js i18n.js gateway.py index.html insights.py management.js management.py "
        "oidc.js oidc.py operations.py pools.py portal.js reporting.py scopes.js scopes.py security.py workspace.js"
    ).split()]
    source = FILES + app
    data = {name: check(name) for name in source}
    codes = payment_codes()
    app.extend(codes)
    data.update(codes)
    data.update(screenshots(data["docs/screenshots/SHA256SUMS"]))
    subprocess.run([sys.executable, "-I", str(ROOT / "build.py")], check=True)
    out = ROOT / "dist"
    binary = out / "console.pyz"
    with zipfile.ZipFile(binary) as bundle:
        if {"app/" + n: bundle.read(n) for n in bundle.namelist()} != {p: data[p] for p in app}:
            raise SystemExit("应用包和公开源码不一致")
    prefix = "magpie-console-" + version
    archive = out / (prefix + "-source.zip")
    with zipfile.ZipFile(archive, "w") as z:
        for name, raw in sorted(data.items()):
            entry = zipfile.ZipInfo(prefix + "/" + name)
            entry.external_attr = (0o100755 if name.endswith(".sh") else 0o100644) << 16
            z.writestr(entry, raw, zipfile.ZIP_DEFLATED)
    checksums = "".join(
        hashlib.sha256(p.read_bytes()).hexdigest() + "  " + p.name + "\n" for p in [archive, binary]
    )
    (out / "SHA256SUMS").write_text(checksums)
    print(checksums, end="")


if __name__ == "__main__":
    main()
